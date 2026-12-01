"""Read-only readiness checks. No secrets, message bodies, or IDs are emitted."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import sys
from process_media import executable

from runner import get_config, job_request

def is_private(path):
    try:
        s=path.lstat()
        return stat.S_ISREG(s.st_mode) and not s.st_mode&0o077 and s.st_size>0
    except OSError:return False

def report(check, **extra):return {'check':check,**extra}

def main():
    directory=Path(os.environ.get('BRIDGE_STATE_DIR','./state'))
    out=[report('python',ok=sys.version_info>=(3,11)),
         report('docker_available',ok=bool(shutil.which('docker')),optional=True),
         report('pdf_text',ok=bool(executable('pdftotext'))),
         report('pdf_ocr',ok=bool(executable('pdftoppm') and executable('tesseract'))),
         report('voice_and_sticker_converter',ok=bool(executable('ffmpeg')))]
    names=('relay-private.json','owner-private.json','bot-private.txt')
    good=all(is_private(directory/x) for x in names)
    out.append(report('private_pairing_files',ok=good))
    if good:
        try:
            with (directory/names[0]).open() as f:cfg=get_config(f)
            model=cfg.get('asr_model') or os.environ.get('BRIDGE_ASR_MODEL')
            py=cfg.get('asr_python') or os.environ.get('BRIDGE_ASR_PYTHON')
            out.append(report('voice_model_configured',ok=bool(model and py and (Path(model)/'model.bin').is_file() and Path(py).is_file())))
            result=job_request(cfg,'get_verified',kind='dots.telegram.message')
            out.append(report('site_authenticated',ok='job' in result))
            out.append(report('dot_callback_verified',ok=bool(result.get('job'))))
        except (ValueError,OSError,RuntimeError) as e:
            out.append(report('site_authenticated',ok=False,error=type(e).__name__))
        db=directory/'bridge.sqlite'
        if db.is_file():
            try:
                with sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True) as conn:
                    totals=dict(conn.execute('SELECT state, COUNT(*) FROM event_outbox GROUP BY state'))
                out.append(report('callback_counts',states={x:totals.get(x,0) for x in ('pending','sent','failed')}))
            except sqlite3.Error:
                out.append(report('callback_counts',state='not_yet_available'))
    print(json.dumps({'checks':out,'delivery':'Verify one actual Telegram reply; no probe is sent here.'},indent=2))

if __name__=='__main__':main()
