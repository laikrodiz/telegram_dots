"""Owner opt-in does not grant another Telegram user's consent."""
import hashlib
import hmac
import json
import re
import time

def install(db):
    db.execute('CREATE TABLE IF NOT EXISTS dots_group_consent(chat INTEGER,user INTEGER,expires INTEGER,PRIMARY KEY(chat,user))')
    db.execute('CREATE TABLE IF NOT EXISTS dots_forward_consent(code TEXT PRIMARY KEY, author INTEGER, expires INTEGER, allowed INTEGER NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS dots_consent_notice(chat INTEGER,user INTEGER,at INTEGER,PRIMARY KEY(chat,user))')

    db.execute('CREATE TABLE IF NOT EXISTS dots_group_disclosure(chat INTEGER,user INTEGER,notice INTEGER,expires INTEGER,PRIMARY KEY(chat,user))')

def save_group_disclosure(db,chat,who,notice,now=None):
    t=int(time.time()) if now is None else now
    db.execute('INSERT OR REPLACE INTO dots_group_disclosure VALUES(?,?,?,?)',(chat,who,notice,t+86400));db.commit()

def group_notice_pending(db,chat,who,now=None):
    t=int(time.time()) if now is None else now
    return not db.execute('SELECT 1 FROM dots_group_disclosure WHERE chat=? AND user=? AND expires>?',(chat,who,t)).fetchone()

def group_after_notice(db,chat,who,message,now=None):
    t=int(time.time()) if now is None else now
    if db.execute('DELETE FROM dots_group_disclosure WHERE chat=? AND user=? AND notice<? AND expires>?',(chat,who,message,t)).rowcount!=1:
        return False
    db.execute('INSERT OR REPLACE INTO dots_group_consent VALUES(?,?,?)',(chat,who,t+30*86400));db.commit()
    return True

def group_allowed(db,chat,who,now=None):
    now=int(time.time()) if now is None else now
    return bool(db.execute('SELECT 1 FROM dots_group_consent WHERE chat=? AND user=? AND expires>?',(chat,who,now)).fetchone())

def group_command(db,m,chat,who,botname,now=None):
    text=(m.get('text') or '').strip().lower()
    if text not in (f'/dots_consent@{botname}',f'/dots_revoke@{botname}'):return None
    if text.startswith('/dots_revoke'):
        db.execute('DELETE FROM dots_group_consent WHERE chat=? AND user=?',(chat,who))
        db.execute('DELETE FROM dots_group_disclosure WHERE chat=? AND user=?',(chat,who));db.commit()
        return 'Consent withdrawn. Future group messages will not go to ChatGPT.'
    t=int(time.time()) if now is None else now
    db.execute('INSERT OR REPLACE INTO dots_group_consent VALUES(?,?,?)',(chat,who,t+30*86400));db.commit()
    return 'Consent saved for this group for 30 days. Only messages you explicitly direct to me are processed. Use /dots_revoke to withdraw.'

def group_notice(db,chat,who,now=None):
    now=int(time.time()) if now is None else now
    old=db.execute('SELECT at FROM dots_consent_notice WHERE chat=? AND user=?',(chat,who)).fetchone()
    if old and old[0]>now-86400:return False
    db.execute('INSERT OR REPLACE INTO dots_consent_notice VALUES(?,?,?)',(chat,who,now));db.commit();return True

def forward_identity(m,secret):
    src=m.get('forward_origin') or {};sender=src.get('sender_user') or {}
    who=sender.get('id');when=src.get('date')
    if src.get('type')!='user' or type(who)is not int or who<=0 or type(when)is not int or sender.get('is_bot') is not False:return None
    files=[]
    for name in ('photo','voice','document','sticker'):
        x=m.get(name)
        if isinstance(x,list): files+=[i.get('file_unique_id') for i in x if isinstance(i,dict)]
        elif isinstance(x,dict): files.append(x.get('file_unique_id'))
    if len(files)>20 or any(not isinstance(x,str) or len(x)>128 for x in files):return None
    s=json.dumps([who,when,m.get('text'),m.get('caption'),files],ensure_ascii=True,separators=(',',':')).encode()
    return who,hmac.new(bytes.fromhex(secret),s,hashlib.sha256).hexdigest()[:24]

def forward_request(db,who,code,now=None):
    t=int(time.time()) if now is None else now
    db.execute('DELETE FROM dots_forward_consent WHERE expires<=?',(t,))
    r=db.execute('SELECT allowed FROM dots_forward_consent WHERE code=? AND author=?',(code,who)).fetchone()
    if r:return r[0]==1
    db.execute('INSERT OR IGNORE INTO dots_forward_consent VALUES(?,?,?,0)',(code,who,t+3600));db.commit();return False

def author_command(db,m,now=None):
    c=m.get('chat') or {};person=m.get('from') or {}
    who=person.get('id')
    if c.get('type')!='private' or type(who)is not int or who<=0 or who!=c.get('id') or person.get('is_bot') is not False:return None
    if any(k in m for k in ('forward_origin','forward_from','forward_from_chat','forward_sender_name','forward_date','is_automatic_forward','quote','external_reply','reply_to_message')):return None
    x=re.fullmatch(r'/dots_(allow|confirm|revoke)_forward ([a-f0-9]{24})',(m.get('text') or '').strip())
    if not x:return None
    t=int(time.time()) if now is None else now
    action,code=x.groups()
    if action=='revoke':
        db.execute('DELETE FROM dots_forward_consent WHERE code=? AND author=?',(code,who));db.commit()
        return 'Future forwarding permission for this item was removed.'
    if action=='allow':
        row=db.execute('SELECT 1 FROM dots_forward_consent WHERE code=? AND author=? AND expires>?',(code,who,t)).fetchone()
        if not row:return 'No matching consent request. Nothing was shared.'
        db.execute('UPDATE dots_forward_consent SET allowed=2 WHERE code=? AND author=? AND allowed=0',(code,who));db.commit()
        return ('Nothing was shared. Confirm only if you allow the specific item discussed with this bot’s owner to go to ChatGPT '
                'for processing. The permission expires after one hour. To agree, send /dots_confirm_forward '+code+' .')
    n=db.execute('UPDATE dots_forward_consent SET allowed=1 WHERE code=? AND author=? AND expires>? AND allowed IN (1,2)',(code,who,t)).rowcount
    db.commit()
    return 'Consent saved for this specific item. It can be sent to the owner’s Dot for processing.' if n else 'No matching consent request. Nothing was shared.'
