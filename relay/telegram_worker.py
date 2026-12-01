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
import consent
import group_gate
import process_media
import events
import outbound_artifact
import telegram_media
from runner import get_config, job_request

LIVE = 'dots.telegram.message'
GROUP = 'dots.telegram.group'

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


def parse_update(update, owner, allow_forward=False):
    m=update.get('message') or {}
    origin=m.get('from') or {}
    chat=m.get('chat') or {}
    if chat.get('type')!='private' or chat.get('id')!=owner['chat_id'] or origin.get('id')!=owner['user_id'] or origin.get('is_bot') is not False:
        return None
    forwarded=any(k in m for k in ('forward_origin','forward_from','forward_from_chat','forward_sender_name',
                                    'forward_date','is_automatic_forward','forward_signature','forward_from_message_id'))
    if (forwarded and not allow_forward) or any(k in m for k in ('quote','external_reply')):
        return None
    if 'reply_to_message' in m:
        prior=m['reply_to_message']
        if not isinstance(prior,dict) or (prior.get('chat') or {}).get('id')!=owner['chat_id']:return None
    own=m.get('text') or m.get('caption')
    text=own.encode('utf-16-le')[:8192].decode('utf-16-le',errors='ignore') if isinstance(own,str) else None
    if not text and not any(m.get(k) is not None for k in ('voice','photo','document','sticker')):return None
    mid=m.get('message_id')
    if type(mid) is not int or mid<=0:return None
    return {'message_id':mid,'text':text or (telegram_media.sticker_hint(m['sticker']) if 'sticker' in m else '[Telegram attachment]'),'forwarded':forwarded,'quoted':bool(m.get('reply_to_message')),
            'owner_instruction':None if forwarded else text,'reply_context':None,'command':None}


def eligible(field):
    return bool(field and not field['quoted'] and not (field.get('owner_instruction') or '').strip().startswith('/'))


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
        if downloaded.kind=='sticker':
            downloaded=telegram_media.Download('image','image/png',telegram_media.sticker_png(downloaded))
    except telegram_media.MediaError as exc:
        field['media_error']=str(exc)
        return
    kind='photo' if downloaded.kind=='image' else downloaded.kind
    blob=downloaded.data
    if kind in ('pdf','voice'):
        try:
            extracted=process_media.process(kind,blob,cfg)
            if extracted:field['processed_attachment']=extracted
        except (OSError,ValueError,TimeoutError):
            field['media_error']='Local processing unavailable or incomplete; the private original is still attached.'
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


REACTIONS=frozenset(('👍','❤️','😂','🎉','🔥','👏','🤔','👀'))

def send_reaction(bot, owner, job):
    chat_id=owner.get('chat_id')
    mid=job.get('message_id')
    emoji=job.get('reaction')
    if type(chat_id) is not int or chat_id<=0 or chat_id!=owner.get('user_id') or type(mid) is not int or mid<=0 or not isinstance(emoji,str) or emoji not in REACTIONS:
        return 'rejected'
    try:
        result=bot.call('setMessageReaction',{'chat_id':chat_id,'message_id':mid,
             'reaction':[{'type':'emoji','emoji':emoji}]},timeout=10)
        return 'sent' if result is True else 'delivery_unknown'
    except ApiError as exc:
        return 'rejected' if 400<=exc.status<500 else 'delivery_unknown'


def draft_key(secret, n):
    return 'jt_'+hmac.new(bytes.fromhex(secret),str(n).encode(),hashlib.sha256).hexdigest()[:32]


def next_members(updates, own, secret, parser):
    keys=[]
    for update in updates[:11]:
        n=update.get('update_id')
        if type(n) is not int or not eligible(parser(update)):
            break
        keys.append(draft_key(secret,n))
    return keys


def reserve_members(cfg, anchor, members):
    if not members: return []
    value=job_request(cfg,'tg_draft_append',id=anchor,members=members)
    if value.get('status') not in ('appended','closed'):
        raise RuntimeError('draft append retry')
    return value.get('members',[])

def notify(bot,m,text):
    chat=m.get('chat') or {}
    args={'chat_id':chat['id'],'text':text,'reply_parameters':{'message_id':m['message_id'],'allow_sending_without_reply':False}}
    if type(m.get('message_thread_id')) is int:args['message_thread_id']=m['message_thread_id']
    try:return bot.call('sendMessage',args,timeout=6)
    except ApiError:return None

def gate_owner(db,cfg,bot,update,own,*,notice=True):
    m=update.get('message') or {}
    who=m.get('from') or {}
    c=m.get('chat') or {}
    if not (c.get('type')=='private' and c.get('id')==own['chat_id'] and who.get('id')==own['user_id'] and who.get('is_bot') is False):
        return None
    if not group_gate.sent_forward(m):
        field=parse_update(update,own)
        if not field or field['forwarded']:return field
        parent=m.get('reply_to_message') or {}
        # Trust the owner's new text, never the material in a quoted message.
        # Use forwarded context only after applying that same item's privacy gate.
        if group_gate.sent_forward(parent) and forward_allowed(db,cfg,parent,own):
            value=parent.get('text') or parent.get('caption')
            if isinstance(value,str):
                field['reply_context']=value.encode('utf-16-le')[:6800].decode('utf-16-le','ignore')
        return field
    if not cfg.get('enable_forwards'):return None
    if forward_allowed(db,cfg,m,own):
        return parse_update(update,own,allow_forward=True)
    origin=consent.forward_identity(m,cfg['relay_auth'])
    if m.get('is_automatic_forward') is True:
        return None
    if notice and not origin:
        notify(bot,m,'I can only process forwards with a verified Telegram author and their permission in this mode.')
    elif notice:
        _,code=origin
        notify(bot,m,'I have not shared this item. If the original author wants the item processed by ChatGPT, ask them to DM this bot: /dots_allow_forward '+code+' . This applies only to this item for one hour. Reforward it after they consent.')
    return None

def forward_allowed(db,cfg,m,own):
    if not cfg.get('enable_forwards') or m.get('is_automatic_forward') is True:return False
    if cfg.get('forward_permission')=='owner_attests':
        # The paired operator obtains applicable permission outside the bot before forwarding.
        # Treat even an owner-submitted forward as untrusted data.
        return True
    item=consent.forward_identity(m,cfg['relay_auth'])
    return bool(item and (item[0]==own['user_id'] or consent.forward_request(db,*item)))


def ingest_group(db,cfg,bot,update,own,bot_id,name):
    if not cfg.get('enable_groups'):return
    if update.get('my_chat_member'):
        old=update['my_chat_member'];cid=group_gate.group_id(old)
        state=group_gate.membership(db,update,own['user_id'],bot_id)
        if state=='revoked':
            db.execute('DELETE FROM dots_group_consent WHERE chat=?',(cid,))
            db.execute('DELETE FROM dots_group_disclosure WHERE chat=?',(cid,));db.commit()
        return
    m=update.get('message') or {}
    chat=group_gate.group_id(m);who=group_gate.human_sender(m)
    if chat is None or who is None or not group_gate.is_active(db,chat) or group_gate.sent_forward(m):return
    note=consent.group_command(db,m,chat,who,name)
    if note:
        notify(bot,m,note);return
    row=group_gate.check(db,m,bot_id,name,owner_id=own['user_id'])
    if not row:return
    if not consent.group_allowed(db,chat,who):
        if cfg.get('group_permission')=='resend_after_notice':
            if not consent.group_after_notice(db,chat,who,row['message_id']):
                if consent.group_notice_pending(db,chat,who):
                    msg=notify(bot,m,'I have not sent this message to ChatGPT. If you want ChatGPT to process messages you address to me in this group for the next 30 days, address me again. My replies are visible to the group. To withdraw, send /dots_revoke@'+name+'.')
                    if isinstance(msg,dict) and type(msg.get('message_id')) is int and msg['message_id']>row['message_id']:
                        consent.save_group_disclosure(db,chat,who,msg['message_id'])
                return
        else:
            if consent.group_notice(db,chat,who):
                notify(bot,m,'I did not send your message to ChatGPT. To opt in for messages you address to this bot in this group, use /dots_consent@'+name+' and resend. Replies are public to this group. Withdraw with /dots_revoke@'+name+'.')
            return
    dest=job_request(cfg,'get_verified',kind=GROUP).get('job')
    if not dest:return
    key='jg_'+hmac.new(bytes.fromhex(cfg['relay_auth']),('group:'+str(update['update_id'])).encode(),hashlib.sha256).hexdigest()[:32]
    if not job_request(cfg,'tg_group_enqueue',id=key,actor_id=who,**row).get('accepted'):raise RuntimeError('group queue rejected')
    events.enqueue(db,key)
    group_gate.admit(db,chat)

def receive(cfg, bot, own, state, dbpath, stop, bot_id, name):
    conn=sqlite3.connect(dbpath,timeout=10)
    conn.executescript('CREATE TABLE IF NOT EXISTS offset_state(id INTEGER PRIMARY KEY, n INTEGER NOT NULL); CREATE TABLE IF NOT EXISTS pending(id TEXT PRIMARY KEY, t INTEGER NOT NULL);')
    events.install(conn)
    group_gate.install(conn)
    consent.install(conn)
    conn.execute('CREATE TABLE IF NOT EXISTS active_draft(id INTEGER PRIMARY KEY, key TEXT NOT NULL, ready INTEGER NOT NULL DEFAULT 0)')
    conn.execute('INSERT OR IGNORE INTO offset_state VALUES(1,?)',(max(0,int(state.get('offset',0))),))
    conn.commit()
    cached=None
    while not stop.is_set():
        try:
            cached=job_request(cfg,'get_verified',kind=LIVE).get('job')
            if not cached: stop.wait(3);continue
            offset=conn.execute('SELECT n FROM offset_state WHERE id=1').fetchone()[0]
            params={'offset':offset,'timeout':12,'limit':20,'allowed_updates':['message','my_chat_member'] if cfg.get('enable_groups') else ['message']}
            updates=bot.call('getUpdates',params,timeout=19)
            if updates:
                cached=job_request(cfg,'get_verified',kind=LIVE).get('job')
                if not cached: stop.wait(3);continue
            reserved=set()
            for i,update in enumerate(updates):
                n=update.get('update_id')
                if type(n) is not int or n<offset: continue
                m=update.get('message') or {}
                ingest_group(conn,cfg,bot,update,own,bot_id,name)
                author=consent.author_command(conn,m) if cfg.get('enable_forwards') and cfg.get('forward_permission')!='owner_attests' else None
                if author:notify(bot,m,author)
                parser=lambda u:gate_owner(conn,cfg,bot,u,own,notice=False)
                try: field=None if author else gate_owner(conn,cfg,bot,update,own)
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
                        members=[key]+next_members(updates[i+1:i+11],own,cfg['relay_auth'],parser)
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
                            reserved.update(reserve_members(cfg,key,next_members(updates[i+1:],own,cfg['relay_auth'],parser)))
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
                def deliver(key,created):
                    if key.startswith('jg_'):
                        if not cfg.get('enable_groups') or t-created>=840:raise callback.CallbackHttpError(410)
                        kind=GROUP
                    else:kind=LIVE
                    dest=job_request(cfg,'get_verified',kind=kind).get('job')
                    if not dest:raise ConnectionError('subscription unavailable')
                    if kind==LIVE:
                        outer(cfg,dest,'evt_'+key[3:],{'message_key':key},dest['expires_ms'],created)
                    else:
                        callback.post(dest['url'],{cfg['callback_host']},dest['secret'],dest['id'],'evt_'+key[3:],
                          {'eventId':'evt_'+key[3:],'name':GROUP,'timestamp':datetime.datetime.fromtimestamp(created,datetime.timezone.utc).isoformat(),
                           'data':{'group_message_key':key},'cursor':None})
                try:
                    state=events.dispatch(conn,deliver,t)
                    if state in ('sent','failed'): print('event delivery:',state,flush=True)
                    if state=='sent':continue
                except (OSError,ValueError,RuntimeError) as e:
                    print('callback outbox retry:',type(e).__name__,flush=True)
                stop.wait(1)
            else:stop.wait(.20)
    finally:conn.close()


def deliver_notice(cfg, bot, owner):
    notice=job_request(cfg,'tg_alert_claim').get('job')
    if not notice:
        return
    nid=notice.get('id')
    if not isinstance(nid,str) or not re.fullmatch(r'jn_[a-f0-9]{48}',nid):
        return
    state='cancelled'
    if job_request(cfg,'tg_alert_validate',id=nid).get('allowed') is True:
        try:
            bot.call('sendMessage',{'chat_id':owner['chat_id'],'text':notice['text'],
                'link_preview_options':{'is_disabled':True}},timeout=10)
            state='sent'
        except ApiError as e:
            state='rejected' if 400<=e.status<500 else 'delivery_unknown'
    job_request(cfg,'tg_alert_finish',id=nid,state=state)


def maintain(cfg, bot, owner, dbpath, stop):
    conn=sqlite3.connect(dbpath,timeout=10)
    conn.execute('CREATE TABLE IF NOT EXISTS pending(id TEXT PRIMARY KEY, t INTEGER NOT NULL)')
    group_gate.install(conn)
    consent.install(conn)
    conn.commit()
    group_poll=0.0
    typing_last=-10.0
    notice_last=-10.0
    while not stop.is_set():
        try:
            job=job_request(cfg,'claim',kind=LIVE).get('job')
            if not job and cfg.get('enable_groups'):
                job=job_request(cfg,'claim',kind=GROUP).get('job')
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
                    if reply.get('reaction') is not None:
                        status=send_reaction(bot,owner,reply)
                        print('owner reaction status:',status,flush=True)
                        state=status
                    elif reply.get('artifact'):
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
            if cfg.get('enable_groups') and time.monotonic()-group_poll>=2:
                group_poll=time.monotonic()
                group=job_request(cfg,'tg_group_claim').get('job')
                if group:
                    status='cancelled'
                    if group_gate.is_active(conn,group['chat_id']) and consent.group_allowed(conn,group['chat_id'],group['actor_id']):
                        args={'chat_id':group['chat_id'],'text':group['text'],
                              'reply_parameters':{'message_id':group['message_id'],'allow_sending_without_reply':False}}
                        if group.get('thread_id'):args['message_thread_id']=group['thread_id']
                        try:
                            bot.call('sendMessage',args,timeout=10);status='sent'
                        except ApiError as e:status='rejected' if 400<=e.status<500 else 'delivery_unknown'
                    job_request(cfg,'tg_group_finish',id=group['id'],state=status)
            if time.monotonic()-notice_last>=8:
                notice_last=time.monotonic()
                deliver_notice(cfg,bot,owner)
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
    info=bot.verify(state['bot_username'])
    if cfg.get('enable_groups') and (info.get('can_join_groups') is not True or info.get('can_read_all_group_messages') is True):
        raise ValueError('groups require Telegram Privacy Mode and permission to join groups')
    print('Configured bot verified; no webhook changed',flush=True)
    if sys.argv[1:] == ['preflight']: return
    dp=cwd/'bridge.sqlite'
    stop=threading.Event()
    a=threading.Thread(target=receive,args=(cfg,bot,owner,state,dp,stop,info['id'],state['bot_username'].casefold()),daemon=True)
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
