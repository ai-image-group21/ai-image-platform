"""Explicit real-model benchmark; downloads model weights on first run."""
import json
import multiprocessing as mp
import os
import time
import uuid
from pathlib import Path

def main():
    os.environ['DATA_DIR']=str(Path('reports/benchmark').resolve())
    import psutil
    from app.store import init,MODEL,REVISION,DATA
    from app.worker import inference
    init()
    parent,child=mp.get_context('spawn').Pipe()
    worker=mp.get_context('spawn').Process(target=inference,args=(child,))
    start=time.monotonic();worker.start();peak=0
    def wait(seconds):
        nonlocal peak
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            try: peak=max(peak,psutil.Process(worker.pid).memory_info().rss)
            except psutil.Error: pass
            if parent.poll(.25):return parent.recv()
            if not worker.is_alive():raise RuntimeError('模型程序已結束')
        raise TimeoutError('測試超時')
    report={'model':MODEL,'revision':REVISION,'cpu':True,'size':512,'steps':1,'results':[]}
    try:
        status,detail=wait(1800)
        if status!='ready':raise RuntimeError(str(detail))
        report['coldLoadSeconds']=time.monotonic()-start
        for seed in range(10):
            job={'id':str(uuid.uuid4()),'attempt':1,'seed':seed,'prompt':'A watercolor painting of a mountain tea house, morning sunlight'}
            parent.send(job)
            status,detail=wait(900)
            report['results'].append({'seed':seed,'status':status,'seconds':detail if status=='succeeded' else None,'file':job['id']+'.1.png'})
        times=[r['seconds'] for r in report['results'] if r['seconds'] is not None]
        report['peakRssBytes']=peak
        report['systemMemoryBytes']=psutil.virtual_memory().total
        report['p95Seconds']=max(times) if len(times)==10 else None
        report['passed']=len(times)==10 and max(times)<=600 and peak<=report['systemMemoryBytes']*.8
    finally:
        if worker.is_alive():worker.terminate()
        worker.join()
        (DATA/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report,indent=2))
    return 0 if report.get('passed') else 1

if __name__=='__main__':
    raise SystemExit(main())
