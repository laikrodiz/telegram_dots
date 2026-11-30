"""One private attachment bound to the exact owner reply."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import io
import json
import re
import sys
import uuid
import zipfile

from runner import get_config, job_request
from telegram_media import _sniff

LIMIT=8*1024*1024
CHUNK=128*1024
MIMES={
 'png':'image/png','jpg':'image/jpeg','jpeg':'image/jpeg','pdf':'application/pdf',
 'txt':'text/plain','md':'text/markdown','csv':'text/csv','json':'application/json',
 'docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
 'xlsx':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
 'pptx':'application/vnd.openxmlformats-officedocument.presentationml.presentation',
}
OFFICE={'docx':'word/document.xml','xlsx':'xl/workbook.xml','pptx':'ppt/presentation.xml'}


def validate(name,data):
    if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 ._-]{0,89}',name):
        raise ValueError('artifact name rejected')
    ext=name.rsplit('.',1)[-1].lower()
    if ext not in MIMES or not 1<=len(data)<=LIMIT: raise ValueError('artifact type or size rejected')
    mime=MIMES[ext]
    method='sendDocument'
    if ext in ('png','jpg','jpeg'):
        if _sniff('image',data)!=mime:raise ValueError('image signature rejected')
        method='sendPhoto'
    elif ext=='pdf':
        if _sniff('pdf',data)!=mime:raise ValueError('PDF signature rejected')
    elif ext in OFFICE:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos=z.infolist()
            if len(infos)>10000 or sum(i.file_size for i in infos)>96*1024*1024 or any(
                n.lower().endswith('vbaproject.bin') or n.startswith('/') or '..' in n.split('/') or '\\' in n
                for n in z.namelist()
            ) or not {'[Content_Types].xml',OFFICE[ext]}.issubset(z.namelist()):
                raise ValueError('Office artifact rejected')
    else:
        text=data.decode('utf-8-sig')
        if '\x00' in text:raise ValueError('invalid text artifact')
        if ext=='json':json.loads(text)
    return method,mime


def stage(cfg,anchor,name,data):
    if not re.fullmatch(r'jt_[0-9a-f]{32}',anchor):raise ValueError('invalid owner message key')
    validate(name,data)
    aid='jf_'+uuid.uuid4().hex
    parts=[data[k:k+CHUNK] for k in range(0,len(data),CHUNK)]
    def write(item):
        i,body=item
        if not job_request(cfg,'tg_artifact_part',id=aid,index=i,data=base64.b64encode(body).decode()).get('accepted'):
            raise RuntimeError('private attachment staging failed')
    with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(write,enumerate(parts)))
    digest=hashlib.sha256(data).hexdigest()
    if not job_request(cfg,'tg_artifact_commit',id=aid,anchor=anchor,name=name,bytes=len(data),sha256=digest).get('accepted'):
        raise RuntimeError('private attachment could not be bound to the message')
    return aid


def fetch(cfg,a,anchor):
    if not isinstance(a,dict) or not re.fullmatch(r'jf_[0-9a-f]{32}',a.get('id','')) or a.get('anchor')!=anchor or type(a.get('bytes')) is not int or not 1<=a['bytes']<=LIMIT or a.get('parts')!=(a['bytes']+CHUNK-1)//CHUNK:
        raise ValueError('invalid artifact descriptor')
    def part(i):
        d=job_request(cfg,'tg_artifact_get',id=a['id'],index=i).get('data')
        b=base64.b64decode(d,validate=True)
        if len(b)!=min(CHUNK,a['bytes']-i*CHUNK):raise ValueError('invalid attachment length')
        return b
    with ThreadPoolExecutor(max_workers=4) as pool:data=b''.join(pool.map(part,range(a['parts'])))
    if hashlib.sha256(data).hexdigest()!=a['sha256']:raise ValueError('invalid attachment hash')
    return data


def send(bot,chat_id,message_id,name,data,caption,*,connection=http.client.HTTPSConnection):
    method,mime=validate(name,data)
    field='photo' if method=='sendPhoto' else 'document'
    boundary='Dots'+uuid.uuid4().hex
    values={'chat_id':str(chat_id),'caption':caption,'reply_parameters':json.dumps(
        {'message_id':message_id,'allow_sending_without_reply':False})}
    body=b''.join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k,v in values.items())
    body+=f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\nContent-Type: {mime}\r\n\r\n'.encode()+data+f'\r\n--{boundary}--\r\n'.encode()
    c=connection('api.telegram.org',timeout=35)
    try:
        c.request('POST','/bot'+bot.token+'/'+method,body,{'Content-Type':'multipart/form-data; boundary='+boundary})
        reply=c.getresponse()
        if 400<=reply.status<500:return 'rejected'
        if reply.status!=200:return 'delivery_unknown'
        result=json.loads(reply.read(500_001))
        m=result.get('result',{})
        return 'sent' if result.get('ok') is True and m.get('chat',{}).get('id')==chat_id and m.get('reply_to_message',{}).get('message_id')==message_id and m.get(field) else 'delivery_unknown'
    except Exception:
        return 'delivery_unknown'
    finally:c.close()


if __name__=='__main__':
    try:
        if len(sys.argv)!=4:raise ValueError('expected config, anchor and filename')
        with open(sys.argv[1]) as f:cfg=get_config(f)
        print(stage(cfg,sys.argv[2],sys.argv[3],sys.stdin.buffer.read(LIMIT+1)),flush=True)
    except Exception as e:
        print(type(e).__name__,file=sys.stderr)
        sys.exit(1)
