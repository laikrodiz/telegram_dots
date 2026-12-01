import http.client
import json
import os
from pathlib import Path
import re




def get_config(f):
    cfg = json.load(f)
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}\.chatgpt\.site|[a-z0-9][a-z0-9-]{0,62}\.[a-z0-9][a-z0-9-]{0,62}\.chatgpt\.site',cfg.get('site_host','')):
        raise ValueError('expected your private ChatGPT Sites hostname')
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{3,254}", cfg.get('callback_host', '')):
        raise ValueError("invalid verified callback host")
    if not re.fullmatch(r"[0-9a-f]{64}", cfg.get('relay_auth', '')):
        raise ValueError("invalid relay authentication")
    if not isinstance(cfg.get('site_auth'), str) or not cfg['site_auth'] or len(cfg['site_auth']) > 4096:
        raise ValueError("invalid Site authentication")
    for key in ('enable_forwards','enable_groups'):
        if type(cfg.get(key,False)) is not bool:raise ValueError('privacy setting must be a boolean')
    for key,options in (('group_permission',('command','resend_after_notice')),
                        ('forward_permission',('author_code','owner_attests'))):
        if cfg.get(key,options[0]) not in options:raise ValueError('unknown privacy mode')
    for key,env in (('asr_python','BRIDGE_ASR_PYTHON'),('asr_model','BRIDGE_ASR_MODEL')):
        value=cfg.get(key) or os.environ.get(env)
        if value is not None and (not isinstance(value,str) or not Path(value).is_absolute()):raise ValueError('speech tools need absolute local paths')
        if value:cfg[key]=value
    return cfg

def job_request(cfg, op, **options):
    body = json.dumps({'auth': cfg['relay_auth'], 'op':op, **options}, separators=(',', ':'))
    conn = http.client.HTTPSConnection(cfg['site_host'], timeout=5)
    try:
        conn.request('POST','/api/relay', body, {'Content-Type':'application/json',
            'OAI-Sites-Authorization':'Bearer '+cfg['site_auth']})
        res=conn.getresponse()
        if res.status != 200: raise RuntimeError(f"private_site_http_{res.status}")
        cap=180_000 if op=='tg_artifact_get' else 24_576
        raw=res.read(cap+1)
        if len(raw)>cap: raise RuntimeError("private_site_response_too_large")
        return json.loads(raw)
    finally:
        conn.close()
