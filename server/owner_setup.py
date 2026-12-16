"""Interactive owner setup; run as the service user, with service stopped."""
import asyncio, os, getpass, sqlite3, hashlib, secrets, time, sys
from pathlib import Path
from urllib.parse import urlsplit
from telethon import TelegramClient, functions, types, utils

os.umask(0o077)
DATA=Path(os.environ['DATA_DIR'])
DATA.mkdir(parents=True,exist_ok=True)

async def setup():
    from main import setting, set_setting, private_writable
    c=TelegramClient(str(DATA/'telegram'),int(os.environ['TG_API_ID']),os.environ['TG_API_HASH'])
    try:
        await c.connect()
        if not await c.is_user_authorized():
            await c.start(phone=lambda: input('Telegram phone (+country code): ').strip(),code_callback=lambda: getpass.getpass('Telegram verification code: '),password=lambda: getpass.getpass('Telegram two-step password: '))
        previous=setting('channel')
        if previous:
            entity=await c.get_entity(int(previous))
            if not private_writable(entity): raise RuntimeError('Existing channel is not private and writable; restore its permissions before continuing')
        else:
            result=await c(functions.channels.CreateChannelRequest(title='AirCloudies Private Drive',about='Personal cloud files',broadcast=True,megagroup=False))
            entity=next(x for x in result.chats if isinstance(x,types.Channel))
            if not private_writable(entity): raise RuntimeError('New channel is not private and writable')
            set_setting('channel',utils.get_peer_id(entity))
        print('Telegram ready. Private storage channel:',entity.title)
    finally: await c.disconnect()

def pair(url):
    u=urlsplit(url)
    if u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment: raise ValueError('Use your HTTPS server URL')
    code=secrets.token_hex(32)
    with sqlite3.connect(DATA/'index.sqlite',timeout=10) as db:
        db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('pair_code',hashlib.sha256(code.encode()).hexdigest()))
        db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('pair_until',str(int(time.time())+900)))
    print('One-time pairing link (valid for 15 minutes; keep private):')
    print(url.rstrip('/')+'#'+code)

if __name__=='__main__':
    if sys.argv[1:]==['setup']: asyncio.run(setup())
    elif len(sys.argv)==3 and sys.argv[1]=='pair': pair(sys.argv[2])
    else: raise SystemExit('Usage: owner_setup.py setup | pair https://your-host')
