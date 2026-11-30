"""Owner-only Telegram transport for the private Dot connector."""
import base64
import datetime
import hashlib
import hmac
import http.client
import json
import os
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path

import callback
import events
import outbound_artifact
import telegram_media
from runner import get_config, job_request

LIVE = 'dots.telegram.message'

class ApiError(Exception):
    def __init__(self, status=0):
        self.status = status
        super().__init__('bot transport error')


class Bot:
    def __init__(self, token):
        if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]+',token):
            raise ValueError('invalid bot credential')
        self.token=token

    def call(self, method, data=None, timeout=30):
        conn=http.client.HTTPSConnection('api.telegram.org',timeout=timeout)
        status=0
        try:
            conn.request('POST','/bot'+self.token+'/'+method,json.dumps(data or {}),{'Content-Type':'application/json'})
            response=conn.getresponse(); status=response.status
            raw=response.read(2_000_001)
            if status!=200 or len(raw)>2_000_000: raise ApiError(status)
            reply=json.loads(raw)
            if reply.get('ok') is not True: raise ApiError(int(reply.get('error_code',status)))
            return reply['result']
        except ApiError: raise
        except Exception: raise ApiError(status) from None
        finally: conn.close()

    def verify(self, username):
        me=self.call('getMe')
        if not me.get('is_bot') or str(me.get('username','')).lower()!=username.casefold():
            raise ValueError('wrong bot; refusing changes')
        if self.call('getWebhookInfo').get('url'):
            raise ValueError('active webhook exists; refusing to replace it')
        return me


def read_state(path):
    o=json.loads(path.read_text())
    owner=o.get('owner',{})
    if not all(type(owner.get(k)) is int and owner[k]>0 for k in ('user_id','chat_id')):
        raise RuntimeError('invalid verified owner')
    if owner['user_id']!=owner['chat_id']:
        raise RuntimeError('only the verified owner private chat is allowed')
    return o,owner


def parse_update(update, owner):
    m=update.get('message') or {}
    origin=m.get('from') or {}
    chat=m.get('chat') or {}
    if chat.get('type')!='private' or chat.get('id')!=owner['chat_id'] or origin.get('id')!=owner['user_id'] or origin.get('is_bot') is not False:
        return None
    # Only content the verified owner sends directly. Forwards and quotes can contain others' data.
    if any(k in m for k in ('forward_origin','forward_from','forward_from_chat','forward_sender_name','forward_date',
                             'is_automatic_forward','forward_signature','forward_from_message_id','quote','external_reply','reply_to_message')):
        return None
    own=m.get('text') or m.get('caption')
    text=own.encode('utf-16-le')[:8192].decode('utf-16-le',errors='ignore') if isinstance(own,str) else None
    if not text and not any(m.get(k) is not None for k in ('voice','photo','document')):return None
    mid=m.get('message_id')
    if type(mid) is not int or mid<=0:return None
    return {'message_id':mid,'text':text or '[Telegram attachment]','forwarded':False,'quoted':False,
            'owner_instruction':text,'reply_context':None,'command':None}


def eligible(field):
    return bool(field and not (field.get('owner_instruction') or '').strip().startswith('/'))


def outer(cfg, event, eid, data, expiry, created):
    if expiry<=int(time.time()*1000): raise ConnectionError('subscription expired')
    if not re.fullmatch(r'jt_[0-9a-f]{32}',data.get('message_key','')):
        raise ValueError('unexpected event key')
    callback.post(event['url'],{cfg['callback_host']},event['secret'],event['id'],eid,
        {'eventId':eid,'name':LIVE,'timestamp':datetime.datetime.fromtimestamp(created,datetime.timezone.utc).isoformat(),'data':data,'cursor':None})


def stage_attachment(cfg,bot,update,owner,key,field):
    try:
        m=telegram_media.select(update,owner)
        if not m:return
        try: bot.call('sendChatAction',{'chat_id':owner['chat_id'],'action':'typing'},timeout=3)
        except ApiError: pass
        downloaded=telegram_media.download(bot,m)
    except telegram_media.MediaError as exc:
        field['media_error']=str(exc)
        return
    kind='photo' if downloaded.kind=='image' else downloaded.kind
    blob=downloaded.data
    if kind=='photo' and len(blob)<=220*1024:
        field['media']={'kind':kind,'mime':downloaded.mime,'data':base64.b64encode(blob).decode()}
        return
    parts=[]
    size=128*1024
    for at in range(0,len(blob),size):
        data=base64.b64encode(blob[at:at+size]).decode()
        ret=job_request(cfg,'tg_media_part',id=key,index=len(parts),data=data)
        if ret.get('accepted') is not True: raise RuntimeError('attachment staging rejected')
        parts.append(at)
    field['raw_media']={'kind':kind,'mime':downloaded.mime,'bytes':len(blob),'parts':len(parts),
                        'sha256':hashlib.sha256(blob).hexdigest()}


def draft_key(secret, n):
    return 'jt_'+hmac.new(bytes.fromhex(secret),str(n).encode(),hashlib.sha256).hexdigest()[:32]


def next_members(updates, own, secret):
    keys=[]
    for update in updates[:11]:
        n=update.get('update_id')
        if type(n) is not int or not eligible(parse_update(update,own)):
            break
        keys.append(draft_key(secret,n))
    return keys


def reserve_members(cfg, anchor, members):
    if not members: return []
    value=job_request(cfg,'tg_draft_append',id=anchor,members=members)
    if value.get('status') not in ('appended','closed'):
        raise RuntimeError('draft append retry')
    return value.get('members',[])

def receive(cfg, bot, own, state, dbpath, stop):
    conn=sqlite3.connect(dbpath,timeout=10)
    conn.executescript('CREATE TABLE IF NOT EXISTS offset_state(id INTEGER PRIMARY KEY, n INTEGER NOT NULL); CREATE TABLE IF NOT EXISTS pending(id TEXT PRIMARY KEY, t INTEGER NOT NULL);')
    events.install(conn)
    conn.execute('CREATE TABLE IF NOT EXISTS active_draft(id INTEGER PRIMARY KEY, key TEXT NOT NULL, ready INTEGER NOT NULL DEFAULT 0)')
    conn.execute('INSERT OR IGNORE INTO offset_state VALUES(1,?)',(max(0,int(state.get('offset',0))),))
    conn.commit()
    cached=None
    while not stop.is_set():
        try:
            cached=job_request(cfg,'get_verified',kind=LIVE).get('job')
            if not cached: stop.wait(3);continue
            offset=conn.execute('SELECT n FROM offset_state WHERE id=1').fetchone()[0]
            params={'offset':offset,'timeout':12,'limit':20,'allowed_updates':['message']}
            updates=bot.call('getUpdates',params,timeout=19)
            if updates:
                cached=job_request(cfg,'get_verified',kind=LIVE).get('job')
                if not cached: stop.wait(3);continue
            reserved=set()
            for i,update in enumerate(updates):
                n=update.get('update_id')
                if type(n) is not int or n<offset: continue
                try: field=parse_update(update,own)
                except UnicodeError: field=None
                if field:
                    key=draft_key(cfg['relay_auth'],n)
                    can_append=eligible(field)
                    if not can_append:
                        # Only owner control/explicit routing is a draft boundary.
                        conn.execute('DELETE FROM active_draft WHERE id=1');conn.commit()
                        reserved.clear()
                    existing=conn.execute('SELECT key,ready FROM active_draft WHERE id=1').fetchone() if can_append else None
                    if existing and existing[1] and existing[0]!=key and key not in reserved:
                        members=[key]+next_members(updates[i+1:i+11],own,cfg['relay_auth'])
                        reserved.update(reserve_members(cfg,existing[0],members))
                    companion=key in reserved
                    if companion:
                        field['bundle_companion']=True
                    elif can_append:
                        # Persist anchor before network calls; replay keeps the same wake key.
                        conn.execute('INSERT OR REPLACE INTO active_draft VALUES(1,?,0)',(key,));conn.commit()
                        field['live_draft']=True
                    stage_attachment(cfg,bot,update,own,key,field)
                    if job_request(cfg,'tg_enqueue',id=key,**field).get('accepted') is not True:
                        raise RuntimeError('queue failure')
                    if not companion:
                        if can_append:
                            reserved.update(reserve_members(cfg,key,next_members(updates[i+1:],own,cfg['relay_auth'])))
                        conn.execute('INSERT OR IGNORE INTO pending VALUES(?,?)',(key,int(time.time())))
                        events.enqueue(conn,key)
                        if can_append:
                            conn.execute('UPDATE active_draft SET ready=1 WHERE id=1 AND key=?',(key,))
                        print('owner event staged',flush=True)
                    else:
                        print('owner message appended to open draft',flush=True)
                conn.execute('UPDATE offset_state SET n=? WHERE id=1',(n+1,))
                conn.commit();offset=n+1
        except ApiError as e:
            if e.status in (401,403,409):
                print('Bot API stopped with status',e.status,flush=True)
                stop.set();return
            stop.wait(3)
        except Exception as e:
            print('input path retry:',type(e).__name__,flush=True)
            cached=None;stop.wait(3)


def callback_delivery(cfg,dbpath,stop):
    conn=sqlite3.connect(dbpath,timeout=10)
    events.install(conn)
    conn.commit()
    last_cleanup=0
    try:
        while not stop.is_set():
            t=int(time.time())
            if t-last_cleanup>=60:
                conn.execute("DELETE FROM event_outbox WHERE created<?",(t-86400,))
                conn.execute("UPDATE event_outbox SET state='failed' WHERE state='pending' AND created<=?",(t-3600,))
                conn.commit();last_cleanup=t
            if conn.execute("SELECT 1 FROM event_outbox WHERE state='pending' AND due<=? LIMIT 1",(t,)).fetchone():
                try:
                    dest=job_request(cfg,'get_verified',kind=LIVE).get('job')
                    if dest:
                        state=events.dispatch(conn,lambda key,created:outer(cfg,dest,'evt_'+key[3:],
                          {'message_key':key},dest['expires_ms'],created),t)
                        if state in ('sent','failed'): print('owner event delivery:',state,flush=True)
                        if state=='sent':continue
                except (OSError,ValueError,RuntimeError) as e:
                    print('callback outbox retry:',type(e).__name__,flush=True)
                stop.wait(1)
            else:stop.wait(.20)
    finally:conn.close()


def maintain(cfg, bot, owner, dbpath, stop):
    conn=sqlite3.connect(dbpath,timeout=10)
    conn.execute('CREATE TABLE IF NOT EXISTS pending(id TEXT PRIMARY KEY, t INTEGER NOT NULL)')
    conn.commit()
    typing_last=-10.0
    while not stop.is_set():
        try:
            job=job_request(cfg,'claim',kind=LIVE).get('job')
            if job:
                good=False
                try:
                    callback.verify(job['url'],{cfg['callback_host']},job['secret'],job['id'])
                    good=True
                except (ValueError,RuntimeError,OSError) as exc:
                    print('live subscription rejected:',type(exc).__name__,flush=True)
                if job_request(cfg,'finish',id=job['id'],ok=good).get('accepted') and good:
                    print('live subscription verified',flush=True)
            cutoff=int(time.time())-3600
            conn.execute('DELETE FROM pending WHERE t<?',(cutoff,))
            conn.commit()
            if conn.execute('SELECT 1 FROM pending LIMIT 1').fetchone():
                reply=job_request(cfg,'tg_claim_reply').get('job')
                if reply:
                    if reply.get('artifact'):
                        a=reply['artifact']
                        try:
                            data=outbound_artifact.fetch(cfg,a,reply['id'])
                            state=outbound_artifact.send(bot,owner['chat_id'],reply['message_id'],a['name'],data,reply['text'])
                        except Exception:
                            state='rejected'
                        print('owner artifact delivery state:',state,flush=True)
                    else:
                        try:
                            bot.call('sendMessage',{'chat_id':owner['chat_id'],'text':reply['text'],
                              'reply_parameters':{'message_id':reply['message_id'],'allow_sending_without_reply':False},
                              'link_preview_options':{'is_disabled':True}},timeout=10)
                            state='sent'
                            print('reply confirmed by Telegram',flush=True)
                        except ApiError as e:
                            state='rejected' if 400<=e.status<500 else 'delivery_unknown'
                            print('reply status:',state,flush=True)
                    job_request(cfg,'tg_finish_reply',id=reply['id'],state=state)
                    conn.execute('DELETE FROM pending WHERE id=?',(reply['id'],));conn.commit()
                elif (time.monotonic()-typing_last>=4 and
                      conn.execute('SELECT 1 FROM pending WHERE t>? LIMIT 1',(int(time.time())-90,)).fetchone()):
                    typing_last=time.monotonic()
                    try:
                        bot.call('sendChatAction',{'chat_id':owner['chat_id'],'action':'typing'},timeout=3)
                        print('typing action accepted',flush=True)
                    except ApiError: pass
            stop.wait(.65 if job else 1.15)
        except Exception as e:
            print('relay retry:',type(e).__name__,flush=True);stop.wait(3)


def main():
    os.umask(0o077)
    cwd=Path(os.environ.get('BRIDGE_STATE_DIR','./state')).resolve()
    if not cwd.is_dir():raise ValueError('initialize the state directory first')
    with (cwd/'relay-private.json').open() as f: cfg=get_config(f)
    state, owner=read_state(cwd/'owner-private.json')
    bot=Bot((cwd/'bot-private.txt').read_text().strip())
    bot.verify(state['bot_username'])
    print('Configured bot verified; no webhook changed',flush=True)
    if sys.argv[1:] == ['preflight']: return
    dp=cwd/'bridge.sqlite'
    stop=threading.Event()
    a=threading.Thread(target=receive,args=(cfg,bot,owner,state,dp,stop),daemon=True)
    b=threading.Thread(target=maintain,args=(cfg,bot,owner,dp,stop),daemon=True)
    c=threading.Thread(target=callback_delivery,args=(cfg,dp,stop),daemon=True)
    a.start();b.start();c.start()
    while not stop.wait(1):
        if not all(t.is_alive() for t in (a,b,c)):break
    stop.set()
    raise SystemExit(1)


if __name__=='__main__':
    try: main()
    except Exception as exc:
        print(type(exc).__name__,file=sys.stderr)
        sys.exit(1)
