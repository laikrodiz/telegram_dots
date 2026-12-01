"""Install only the pinned public multilingual model, before processing user audio."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import urllib.parse
import urllib.request

BASE='https://huggingface.co/Systran/faster-whisper-tiny/resolve/d90ca5fe260221311c53c58e660288d3deb8d356/'
MANIFEST=Path(__file__).with_name('whisper-model.json')

class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        u=urllib.parse.urlsplit(newurl);host=u.hostname or ''
        if u.scheme!='https' or u.username or u.password or u.port or not (host=='huggingface.co' or host.endswith('.hf.co') or host.endswith('.huggingface.co')):
            raise ValueError('unexpected model download destination')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def verify(file,expected):
    if file.is_symlink() or not file.is_file() or file.stat().st_size!=expected['bytes']:return False
    with file.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()==expected['sha256']

def install(directory,verify_only=False):
    if not verify_only:directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    opener=urllib.request.build_opener(HTTPSRedirect())
    for name,value in json.loads(MANIFEST.read_text()).items():
        target=directory/name
        if verify(target,value):continue
        if verify_only:raise ValueError('signed-off model files are missing or changed')
        with tempfile.NamedTemporaryFile(dir=directory,delete=False) as t:
            tmp=Path(t.name)
            try:
                with opener.open(BASE+name,timeout=30) as f:
                    rest=value['bytes']
                    while rest:
                        data=f.read(min(rest,1024*1024))
                        if not data:raise ValueError('truncated model download')
                        rest-=len(data);t.write(data)
                    if f.read(1):raise ValueError('model exceeded verified size')
                t.flush()
                if not verify(tmp,value):raise ValueError('model checksum mismatch')
                tmp.replace(target)
            finally:tmp.unlink(missing_ok=True)
    print('Local offline model files verified.')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path);p.add_argument('--verify-only',action='store_true');a=p.parse_args()
    install(a.directory,a.verify_only)
