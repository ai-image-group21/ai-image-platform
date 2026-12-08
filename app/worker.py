"""One durable worker. Model runs in a reusable, killable CPU-only subprocess."""
import multiprocessing as mp
import json
import os
import time
from filelock import FileLock
from .store import DATA, MODEL, REVISION, db, init

def inference(pipe):
    try:
        import torch
        from diffusers import AutoPipelineForText2Image
        torch.set_num_threads(max(1,int(os.getenv('CPU_THREADS','2'))))
        model = AutoPipelineForText2Image.from_pretrained(MODEL, revision=REVISION, torch_dtype=torch.float32, use_safetensors=True).to('cpu')
        model.enable_attention_slicing()
        model.enable_vae_slicing()
        pipe.send(('ready', None))
        while True:
            job = pipe.recv()
            started = time.monotonic()
            generator = torch.Generator(device='cpu').manual_seed(job['seed'])
            params = json.loads(job.get('payload','[]'))
            options = params[2] if len(params)>2 else {}
            width,height = {'portrait':(384,512),'landscape':(512,384),'square':(512,512)}[options.get('shape','square')]
            suffix = {'natural':'','cinematic':', cinematic lighting, film still','woodcut':', woodcut print, engraved lines','watercolor':', watercolor on textured paper'}[options.get('style','natural')]
            with torch.inference_mode():
                result = model(prompt=job['prompt']+suffix, generator=generator, num_inference_steps=options.get('steps',1), guidance_scale=0.0, width=width, height=height)
            if getattr(result, 'nsfw_content_detected', None) and any(result.nsfw_content_detected):
                pipe.send(('failed', '內容未通過模型檢查'))
                continue
            output = DATA/'images'/f'{job["id"]}.{job["attempt"]}.png'
            result.images[0].save(output)
            pipe.send(('succeeded', time.monotonic()-started))
    except Exception as exc:
        # Do not log prompt or credentials. Full diagnosis belongs to local operator.
        pipe.send(('failed', type(exc).__name__))

def heartbeat(ready):
    with db() as c:
        c.execute('INSERT OR REPLACE INTO worker VALUES(1,?,?)', (time.time(),int(ready)))

def recover():
    with db() as c:
        c.execute("UPDATE jobs SET status=CASE WHEN attempt>=3 THEN 'failed' ELSE 'queued' END, error='工作者中斷，已恢復排程', updated=? WHERE status='running'", (time.time(),))

def claim():
    with db() as c:
        row = c.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created LIMIT 1").fetchone()
        if not row:
            return None
        c.execute("UPDATE jobs SET status='running',attempt=attempt+1,updated=? WHERE id=?", (time.time(),row['id']))
        return dict(c.execute('SELECT * FROM jobs WHERE id=?', (row['id'],)).fetchone())

def finish(job, status, detail):
    with db() as c:
        current = c.execute('SELECT status,attempt FROM jobs WHERE id=?', (job['id'],)).fetchone()
        if not current or current['status'] != 'running' or current['attempt'] != job['attempt']:
            return
        if status == 'succeeded':
            (DATA/'images'/f'{job["id"]}.{job["attempt"]}.png').replace(DATA/'images'/f'{job["id"]}.png')
        c.execute('UPDATE jobs SET status=?,error=?,updated=? WHERE id=?', (status,None if status=='succeeded' else str(detail),time.time(),job['id']))

def cleanup():
    with db() as c:
        c.execute("UPDATE jobs SET status='deleted' WHERE status IN ('succeeded','failed') AND created<?", (time.time()-604800,))
        rows = c.execute("SELECT id FROM jobs WHERE status='deleted'").fetchall()
        c.execute('DELETE FROM shares WHERE expires<? OR job IN (SELECT id FROM jobs WHERE status=\'deleted\')', (time.time(),))
    for row in rows:
        for path in (DATA/'images').glob(row['id']+'*.png'):
            path.unlink(missing_ok=True)

def main():
    init()
    # OS lock is released even after process crash; never run two models at once.
    with FileLock(str(DATA/'worker.lock'), timeout=0):
        recover()
        process = None
        try:
            while True:
                heartbeat(False)
                parent, child = mp.get_context('spawn').Pipe()
                process = mp.get_context('spawn').Process(target=inference, args=(child,))
                process.start()
                deadline = time.monotonic()+1800
                while not parent.poll(2) and process.is_alive() and time.monotonic()<deadline:
                    heartbeat(False)
                if not parent.poll() or parent.recv()[0] != 'ready':
                    process.terminate(); process.join()
                    print('模型載入失敗，30 秒後重試；檢查記憶體、模型授權、網路與套件。', flush=True)
                    time.sleep(30)
                    continue
                while process.is_alive():
                    heartbeat(True)
                    cleanup()
                    job = claim()
                    if not job:
                        time.sleep(2)
                        continue
                    parent.send(job)
                    deadline = time.monotonic()+900
                    while not parent.poll(2) and process.is_alive() and time.monotonic()<deadline:
                        heartbeat(True)
                    if parent.poll():
                        status, detail = parent.recv()
                        finish(job,status,detail)
                    else:
                        finish(job,'failed','CPU 推論超時或工作程序中斷')
                        process.terminate(); process.join()
                process.join()
        finally:
            heartbeat(False)
            if process and process.is_alive():
                process.terminate(); process.join()

if __name__ == '__main__':
    main()
