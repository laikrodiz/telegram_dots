"""Generate deployment settings and pair one private bot without printing its token."""
from getpass import getpass
import io
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time

from runner import get_config, job_request
from telegram_worker import Bot


def save(path,data):
    with path.open('x') as f:f.write(data)
    path.chmod(0o600)


def configure():
    os.umask(0o077)
    state=Path(os.environ.get('BRIDGE_STATE_DIR','./state'))
    state.mkdir(mode=0o700,parents=True,exist_ok=True)
    state.chmod(0o700)
    for name in ('relay-private.json','owner-private.json','bot-private.txt'):
        if (state/name).exists():raise RuntimeError('state already configured; never overwrite a paired bot')
    token=getpass('Telegram bot token: ').strip()
    username=input('Bot username (without @): ').strip().lstrip('@')
    if not re.fullmatch(r'[A-Za-z0-9_]{5,32}',username):raise ValueError('invalid bot username')
    bot=Bot(token)
    bot.verify(username)
    group=input('Enable replies to directed messages in groups you add the bot to? [y/N]: ').strip().lower()=='y'
    forward=input('Enable forwards in your private bot chat? [y/N]: ').strip().lower()=='y'
    forward_permission='author_code'
    if forward and input('Handle sharing permission yourself? Only forward material you may share with ChatGPT. Type I AGREE for this mode, or press Enter for author codes: ').strip()=='I AGREE':
        forward_permission='owner_attests'
    cfg=get_config(io.StringIO(json.dumps({
        'enable_groups':group,'enable_forwards':forward,
        'group_permission':'resend_after_notice','forward_permission':forward_permission,
        'site_host':input('Private Sites hostname (no https:// or path): ').strip(),
        'callback_host':input('Verified OpenAI webhook hostname: ').strip(),
        'site_auth':getpass('Private Sites service bearer: ').strip(),
        'relay_auth':getpass('BRIDGE_RELAY_TOKEN: ').strip(),
    })))
    if 'job' not in job_request(cfg,'get_verified',kind='dots.telegram.message'):
        raise RuntimeError('private Site check failed')
    phrase='/pair '+secrets.token_urlsafe(15)
    print('By pairing, you agree that the bot will send what you type or attach in its private chat to your chosen Dot.')
    print('DM this code only to the configured bot within 90 seconds to pair:',phrase,flush=True)
    end=time.monotonic()+90
    while time.monotonic()<end:
        updates=bot.call('getUpdates',{'timeout':0,'limit':100,'allowed_updates':['message']},timeout=8)
        for u in updates:
            m=u.get('message') or {};c=m.get('chat') or {}; sender=m.get('from') or {}
            uid=sender.get('id');cid=c.get('id');up=u.get('update_id')
            if m.get('text')==phrase and c.get('type')=='private' and uid==cid and type(uid) is int and uid>0 and sender.get('is_bot') is False and type(up) is int:
                save(state/'owner-private.json',json.dumps({'owner':{'user_id':uid,'chat_id':cid},'bot_username':username,'offset':up+1}))
                save(state/'bot-private.txt',token+'\n')
                save(state/'relay-private.json',json.dumps(cfg))
                print('Paired. Private state saved.');return
        time.sleep(1.0)
    raise RuntimeError('pairing expired; use a new dedicated bot if its update queue is already full')


if __name__=='__main__':
    try:configure()
    except Exception as e:
        print('Setup stopped:',e if isinstance(e,(ValueError,RuntimeError)) else type(e).__name__,file=sys.stderr)
        sys.exit(1)
