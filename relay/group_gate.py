"""Owner-admitted Telegram groups, determined only from Telegram membership events."""
import re
import time

MAX_TEXT=1600
RATE=20

def install(db):
    db.execute('CREATE TABLE IF NOT EXISTS dots_owner_groups(chat INTEGER PRIMARY KEY,allowed INTEGER NOT NULL,last_update INTEGER NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS dots_group_rate(chat INTEGER PRIMARY KEY,last INTEGER NOT NULL)')

def group_id(m):
    chat=m.get('chat') or {}
    cid=chat.get('id')
    if chat.get('type') not in ('group','supergroup') or type(cid)is not int or cid>=0:return None
    return cid

def human_sender(m):
    person=m.get('from') or {}
    sid=person.get('id')
    return sid if type(sid)is int and sid>0 and person.get('is_bot') is False and not m.get('sender_chat') else None

def sent_forward(m):
    return any(k in m for k in ('forward_origin','forward_from','forward_from_chat','forward_sender_name',
                                    'forward_date','is_automatic_forward','forward_signature','forward_from_message_id'))

def is_active(db,cid):
    row=db.execute('SELECT allowed FROM dots_owner_groups WHERE chat=?',(cid,)).fetchone()
    return row is not None and row[0]==1

def _member(x):
    return x.get('status') in ('member','administrator','creator') or (
        x.get('status')=='restricted' and x.get('is_member')is True)

def membership(db,update,owner,bot_id):
    # No allowlisting via a message, display name, entity, invitation link or config guess.
    m=update.get('my_chat_member')
    if not isinstance(m,dict):return None
    cid=group_id(m)
    n=update.get('update_id')
    if cid is None or type(n)is not int or n<0:return None
    a=m.get('old_chat_member') or {}
    b=m.get('new_chat_member') or {}
    if (a.get('user') or {}).get('id')!=bot_id or (b.get('user') or {}).get('id')!=bot_id:return None
    prev=db.execute('SELECT allowed,last_update FROM dots_owner_groups WHERE chat=?',(cid,)).fetchone()
    if prev and n<=prev[1]:return None
    src=m.get('from') or {}
    joined=not _member(a) and _member(b)
    if not _member(b):
        allowed=False
    elif joined:
        # Accept a directly verifiable owner membership action, never guessed invite link ownership.
        allowed=(src.get('id')==owner and src.get('is_bot') is False and
                 not m.get('via_chat_folder_invite_link') and not m.get('via_join_request') and
                 b.get('status')=='member')
    else:
        # Do not backfill a missing invitation record from a promotion or a rename.
        allowed=bool(prev and prev[0])
    db.execute('INSERT INTO dots_owner_groups VALUES(?,?,?) ON CONFLICT(chat) DO UPDATE SET allowed=excluded.allowed,last_update=excluded.last_update WHERE excluded.last_update>dots_owner_groups.last_update',
               (cid,int(allowed),n))
    db.commit()
    return 'admitted' if joined and allowed else ('revoked' if not allowed and prev and prev[0] else None)

def token(text, ent):
    if not isinstance(ent,dict):return None
    o,n=ent.get('offset'),ent.get('length')
    if type(o)is not int or type(n)is not int or o<0 or n<1:return None
    try:
        b=text.encode('utf-16-le')
        if (o+n)*2>len(b): return None
        return b[o*2:(o+n)*2].decode('utf-16-le').lower()
    except UnicodeError:return None

def check(db,m,bot_id,name,now=None,*,owner_id=None):
    """Return sanitized group-local input, or None without a model call."""
    cid=group_id(m)
    sender=human_sender(m)
    if cid is None or not is_active(db,cid) or sender is None or sent_forward(m) or m.get('quote') or m.get('external_reply'):return None
    mid=m.get('message_id'); text=m.get('text')
    if type(mid)is not int or mid<=0 or not isinstance(text,str) or not text.strip():return None
    try:
        if len(text.encode('utf-16-le'))>MAX_TEXT*2:return None
    except UnicodeError:return None
    ents=m.get('entities')
    ents=ents if isinstance(ents,list) else []
    by_command=False
    by_mention=False
    for e in ents[:50]:
        if not isinstance(e,dict):continue
        t=token(text,e)
        if e.get('type')=='mention' and t=='@'+name:by_mention=True
        if e.get('type')=='bot_command' and e.get('offset')==0 and t=='/dots@'+name:by_command=True
    replied=m.get('reply_to_message') or {}
    person=replied.get('from') or {}
    from_bot=(person.get('id')==bot_id and person.get('is_bot')is True and group_id(replied)==cid and not replied.get('sender_chat'))
    if not (by_command or by_mention or from_bot):return None
    if text.strip().lower() in {'/dots_consent@'+name,'/dots_revoke@'+name}:return None
    thread=m.get('message_thread_id')
    if type(thread)is not int or thread<=0:thread=None
    t=int(time.time()) if now is None else now
    prev=db.execute('SELECT last FROM dots_group_rate WHERE chat=?',(cid,)).fetchone()
    if prev and t-prev[0]<RATE:return None
    addressed_via='direct_reply' if from_bot else 'explicit_mention' if by_mention else 'addressed_command'
    return {'chat_id':cid,'message_id':mid,'thread_id':thread,'text':text.strip(),'addressed_via':addressed_via,'verified_owner':type(owner_id) is int and sender==owner_id}

def admit(db,cid,t=None):
    now=int(time.time()) if t is None else t
    db.execute('INSERT INTO dots_group_rate VALUES(?,?) ON CONFLICT(chat) DO UPDATE SET last=excluded.last',(cid,now))
    db.commit()
