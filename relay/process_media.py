"""Bounded local processing for explicitly submitted private attachments."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

def run(args,work,timeout=20,limit=200_000):
    env={'PATH':'/usr/bin:/bin:/usr/local/bin','HOME':str(work),'LANG':'C.UTF-8','OMP_NUM_THREADS':'2',
         'HF_HUB_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','TRANSFORMERS_OFFLINE':'1','UCX_VFS_ENABLE':'n',
         'TOKENIZERS_PARALLELISM':'false','OPENBLAS_NUM_THREADS':'2'}
    # Limit parser output without buffering an unbounded pipe in the relay.
    outfile=work/'process-output.txt'
    with outfile.open('wb') as out:
        p=subprocess.Popen(args,cwd=work,env=env,stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL,stdout=out)
        try:
            import time
            until=time.monotonic()+timeout
            while p.poll() is None:
                if time.monotonic()>=until or outfile.stat().st_size>limit:raise TimeoutError()
                time.sleep(.05)
            if p.returncode or outfile.stat().st_size>limit:raise ValueError('local media process failed')
        finally:
            if p.poll() is None:p.kill();p.wait()
    return outfile.read_text(encoding='utf-8',errors='replace')

def executable(command):
    return shutil.which(command,path='/usr/bin:/bin:/usr/local/bin')

def process(kind,blob,options):
    if kind not in ('voice','pdf'):return None
    with tempfile.TemporaryDirectory(prefix='dots-media-') as name:
        work=Path(name)
        src=work/('message.pdf' if kind=='pdf' else 'message.ogg')
        src.write_bytes(blob)
        if kind=='pdf':
            tool=executable('pdftotext')
            if not tool:raise ValueError('local PDF tools unavailable')
            result=run([tool,'-f','1','-l','20','-layout','-nopgbrk',str(src),'-'],work,20)
            label='pdf_text'
            if not result.strip():
                ppm=executable('pdftoppm');ocr=executable('tesseract')
                if ppm and ocr:
                    run([ppm,'-f','1','-l','3','-scale-to','1600','-png',str(src),str(work/'scan')],work,22)
                    result='\n'.join(run([ocr,str(x),'stdout'],work,20) for x in sorted(work.glob('scan-*.png'))[:3])
                    label='pdf_ocr'
            if not result.strip():raise ValueError('no text extracted')
            return {'kind':label,'text':result.strip()[:5500]}
        py=options.get('asr_python')
        model=options.get('asr_model')
        ffmpeg=executable('ffmpeg')
        if not (py and model and ffmpeg):raise ValueError('local speech tools unavailable')
        wav=work/'speech.wav'
        run([ffmpeg,'-nostdin','-v','error','-protocol_whitelist','file,pipe','-f','ogg','-i',str(src),
             '-vn','-t','300','-ac','1','-ar','16000','-c:a','pcm_s16le',str(wav)],work,22)
        worker=Path(__file__).with_name('asr_worker.py').resolve()
        result=run([str(Path(py).absolute()),'-I',str(worker),str(Path(model).resolve()),str(wav)],work,85)
        if not result.strip():raise ValueError('no speech recognized')
        return {'kind':'transcript','text':result.strip()[:5000]}
