"""SQS CPU worker: no database credentials or DB connections."""
import json
import multiprocessing as mp
import os
import time
import urllib.request
from .cloud import client
from .store import DATA
from .worker import inference

def callback(path,body):
    request=urllib.request.Request(os.environ['BACKEND_URL']+'/internal/'+path,
        data=json.dumps(body).encode(),headers={'Content-Type':'application/json',
        'Authorization':'Bearer '+os.environ['WORKER_TOKEN'],'X-Studio-Request':'1'})
    with urllib.request.urlopen(request,timeout=20) as response: return json.load(response)

def main():
    (DATA/'images').mkdir(parents=True,exist_ok=True)
    parent,child=mp.get_context('spawn').Pipe()
    process=mp.get_context('spawn').Process(target=inference,args=(child,))
    # Docker retries if the API is still starting; load weights only once it answers.
    callback('heartbeat',{'ready':False})
    process.start()
    sqs=client('sqs');queue=os.environ['QUEUE_URL']
    try:
        deadline=time.monotonic()+1800
        while not parent.poll(5):
            callback('heartbeat',{'ready':False})
            if not process.is_alive() or time.monotonic()>deadline: raise RuntimeError('Model startup failed')
        if parent.recv()[0]!='ready': raise RuntimeError('Model startup failed')
        while process.is_alive():
            callback('heartbeat',{'ready':True})
            messages=sqs.receive_message(QueueUrl=queue,WaitTimeSeconds=10,VisibilityTimeout=120,MaxNumberOfMessages=1).get('Messages',[])
            for message in messages:
                job=callback('claim',{'job':json.loads(message['Body'])['job']})
                if not job['claimed']:
                    sqs.delete_message(QueueUrl=queue,ReceiptHandle=message['ReceiptHandle']);continue
                parent.send(job)
                lease={'job':job['id'],'token':job['token']}
                deadline=time.monotonic()+900
                while not parent.poll(10):
                    callback('heartbeat',{'ready':True})
                    callback('renew',lease)
                    sqs.change_message_visibility(QueueUrl=queue,ReceiptHandle=message['ReceiptHandle'],VisibilityTimeout=120)
                    if not process.is_alive() or time.monotonic()>deadline: raise TimeoutError('CPU inference interrupted')
                status,detail=parent.recv()
                callback('renew',lease)
                path=DATA/'images'/f'{job["id"]}.{job["attempt"]}.png'
                if status=='succeeded':
                    client('s3').upload_file(str(path),os.environ['STAGING_BUCKET'],job['object_key'],ExtraArgs={'ContentType':'image/png'})
                callback('complete',{**lease,'succeeded':status=='succeeded','error':str(detail)[:200]})
                sqs.delete_message(QueueUrl=queue,ReceiptHandle=message['ReceiptHandle'])
                path.unlink(missing_ok=True)
    finally:
        try: callback('heartbeat',{'ready':False})
        except Exception: pass
        if process.is_alive(): process.terminate()
        process.join()

if __name__=='__main__': main()
