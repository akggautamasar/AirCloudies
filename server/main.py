import os, secrets, sqlite3, tempfile, time, uuid, asyncio, logging, hashlib, re, json
from datetime import datetime, timezone
from pathlib import Path
import shutil
from contextlib import asynccontextmanager
from contextvars import ContextVar
from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from telethon import TelegramClient, utils, errors, types

os.umask(0o077)
DATA = Path(os.environ.get('DATA_DIR', './data')).resolve(); DATA.mkdir(parents=True, exist_ok=True)
STAGE = DATA/'stage'; STAGE.mkdir(exist_ok=True)
SPOOL = DATA/'recordings'; SPOOL.mkdir(exist_ok=True)
CHUNK_MAX=1024*1024
SPOOL_MAX=8*1024**3
KEY = os.environ['AIR_ACCESS_KEY']; assert len(KEY)>=32, 'AIR_ACCESS_KEY must have 32+ characters'
MAX = int(os.environ.get('MAX_BYTES', 1900*1024*1024))
DB = sqlite3.connect(DATA/'index.sqlite', check_same_thread=False); DB.row_factory = sqlite3.Row
DB.executescript('''CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT);
CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY,parent TEXT,name TEXT,mime TEXT,size INTEGER DEFAULT 0,status TEXT,channel INTEGER,message INTEGER,updated INTEGER,error TEXT DEFAULT '');
UPDATE files SET status='failed',error='Server restarted before confirmation' WHERE status='uploading';'''); DB.commit()
if 'captured_at' not in {r[1] for r in DB.execute('PRAGMA table_info(files)')}:
    DB.execute('ALTER TABLE files ADD COLUMN captured_at TEXT'); DB.commit()
DB.executescript("""CREATE TABLE IF NOT EXISTS recordings(id TEXT PRIMARY KEY, count INTEGER, rotation INTEGER, state TEXT NOT NULL, retry_at INTEGER DEFAULT 0, attempts INTEGER DEFAULT 0);
UPDATE recordings SET state='queued' WHERE state='processing';"""); DB.commit()
if 'owner' not in {r[1] for r in DB.execute('PRAGMA table_info(files)')}:
    DB.execute("ALTER TABLE files ADD COLUMN owner TEXT NOT NULL DEFAULT 'owner'"); DB.commit()
DB.executescript("""CREATE TABLE IF NOT EXISTS accounts(id TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL, created INTEGER NOT NULL, state TEXT NOT NULL, telegram_id INTEGER);
CREATE INDEX IF NOT EXISTS files_owner_parent ON files(owner,parent);
CREATE TABLE IF NOT EXISTS login_rate(k TEXT PRIMARY KEY, until INTEGER NOT NULL);"""); DB.commit()
if 'imported_session' not in {r[1] for r in DB.execute('PRAGMA table_info(accounts)')}:
    DB.execute("ALTER TABLE accounts ADD COLUMN imported_session INTEGER NOT NULL DEFAULT 0"); DB.commit()
if 'session_fingerprint' not in {r[1] for r in DB.execute('PRAGMA table_info(accounts)')}:
    DB.execute("ALTER TABLE accounts ADD COLUMN session_fingerprint TEXT"); DB.commit()
DB.execute("CREATE UNIQUE INDEX IF NOT EXISTS imported_auth_key ON accounts(session_fingerprint) WHERE session_fingerprint IS NOT NULL"); DB.commit()
TENANT=ContextVar('tenant',default='owner')
ACCOUNTS=DATA/'accounts'; ACCOUNTS.mkdir(exist_ok=True)
PUBLIC_LOGIN=os.environ.get('AIR_PUBLIC_LOGIN','0')=='1'
ACCOUNT_LIMIT=max(1,min(100,int(os.environ.get('AIR_ACCOUNT_LIMIT','20'))))
client=None; auth_lock=asyncio.Lock(); pending={}; upload_slots=asyncio.Semaphore(2)
clients={}; locks={}; logins={}; qr_tasks={}; connect_locks={}
def tenant(): return TENANT.get()
def login_lock(): return auth_lock if tenant()=='owner' else locks.setdefault(tenant(),asyncio.Lock())
def login_pending(): return pending if tenant()=='owner' else logins.setdefault(tenant(),{})
def account_row(): return DB.execute('SELECT * FROM accounts WHERE id=?',(tenant(),)).fetchone()
def account_active(): return tenant()=='owner' or bool(account_row() and account_row()['state']=='active')
def namespaced(k): return k if tenant()=='owner' else tenant()+':'+k
def rate(k,seconds):
    now=int(time.time())
    DB.execute('DELETE FROM login_rate WHERE until<=?',(now,)); DB.commit()
    try: DB.execute('INSERT INTO login_rate VALUES(?,?)',(k,now+seconds)); DB.commit()
    except sqlite3.IntegrityError: raise HTTPException(429,'Please wait before requesting another login')


def setting(k):
    row=DB.execute('SELECT v FROM settings WHERE k=?',(namespaced(k),)).fetchone(); return row[0] if row else None

def set_setting(k,v):
    DB.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(namespaced(k),str(v))); DB.commit()

def record(id):
    r=DB.execute('SELECT * FROM files WHERE id=? AND owner=?',(id,tenant())).fetchone()
    if not r: raise HTTPException(404,'Not found')
    return dict(r)

def change(id, **kw):
    kw['updated']=int(time.time()*1000)
    DB.execute('UPDATE files SET '+','.join(k+'=?' for k in kw)+' WHERE id=? AND owner=?',(*kw.values(),id,tenant())); DB.commit()

async def check(req: Request):
    path=req.url.path
    if req.method=='POST' and path in ('/pair','/accounts/start'):
        token=TENANT.set('owner')
    else:
        auth=req.headers.get('Authorization','')
        if secrets.compare_digest(auth.encode(),('Bearer '+KEY).encode()): token=TENANT.set('owner')
        else:
            if not auth.startswith('Bearer ') or len(auth)>160: raise HTTPException(401,'Invalid access key')
            digest=hashlib.sha256(auth[7:].encode()).hexdigest()
            row=DB.execute('SELECT * FROM accounts WHERE token_hash=?',(digest,)).fetchone()
            if not row or row['state']=='revoked': raise HTTPException(401,'Invalid access key')
            if row['state']=='pending':
                if int(time.time())-row['created']>600: raise HTTPException(401,'Login expired; start again')
                if path not in ('/auth/phone','/auth/code','/auth/password','/auth/qr','/auth/qr/status','/auth/session','/auth/cancel','/status'): raise HTTPException(403,'Complete Telegram login first')
            token=TENANT.set(row['id'])
    try: yield
    finally: TENANT.reset(token)

async def retry_file_part(call, request):
    """Honor Telegram's cooldown and retry the SAME part, not the entire upload."""
    started=time.monotonic()
    for attempt in range(21):
        try:
            return await call(request)
        except Exception as exc:
            if type(exc).__name__ not in ('FloodPremiumWaitError','FloodWaitError'):
                raise
            delay=max(1,int(getattr(exc,'seconds',0)))+1
            if attempt==20 or time.monotonic()-started+delay>1200:
                raise
            logging.warning('Telegram upload cooldown: waiting %s seconds before retrying file part',delay)
            await asyncio.sleep(delay)

class PatientTelegramClient(TelegramClient):
    async def __call__(self, request, *args, **kwargs):
        if type(request).__name__ in ('SaveFilePartRequest','SaveBigFilePartRequest'):
            return await retry_file_part(lambda part: super(PatientTelegramClient,self).__call__(part,*args,**kwargs),request)
        return await super().__call__(request,*args,**kwargs)

async def tg():
    global client
    who=tenant()
    async with connect_locks.setdefault(who,asyncio.Lock()):
        if who=='owner':
            if client is None: client=PatientTelegramClient(str(DATA/'telegram'),int(os.environ['TG_API_ID']),os.environ['TG_API_HASH'],flood_sleep_threshold=0)
            c=client
        else:
            row=account_row()
            if not row or row['state']=='revoked': raise HTTPException(401,'Account disconnected')
            if who not in clients:
                folder=ACCOUNTS/who;folder.mkdir(exist_ok=True)
                clients[who]=PatientTelegramClient(str(folder/'telegram'),int(os.environ['TG_API_ID']),os.environ['TG_API_HASH'],flood_sleep_threshold=0,device_model='AirCloudies Oracle bridge',app_version='0.8')
            c=clients[who]
        if not c.is_connected(): await c.connect()
        return c

async def authorized():
    if not account_active(): raise HTTPException(403,'Complete Telegram login first')
    c=await tg()
    if not await c.is_user_authorized(): raise HTTPException(409,'Sign in to Telegram first')
    return c

async def activate(c):
    if tenant()=='owner': return
    row=account_row()
    if not row or row['state']!='pending' or int(time.time())-row['created']>600: raise HTTPException(409,'Login expired')
    me=await c.get_me()
    if not me: raise HTTPException(409,'Telegram login not complete')
    DB.execute("UPDATE accounts SET state='active',telegram_id=? WHERE id=? AND state='pending'",(me.id,tenant())); DB.commit()

async def discard_pending(who):
    task=qr_tasks.pop(who,None)
    if task and not task.done():
        task.cancel()
        try: await task
        except asyncio.CancelledError: pass
    row=DB.execute('SELECT imported_session FROM accounts WHERE id=?',(who,)).fetchone()
    imported=bool(row and row['imported_session'])
    c=clients.pop(who,None)
    if not c and (ACCOUNTS/who/'telegram.session').exists():
        try:
            token=TENANT.set(who)
            try: c=await tg()
            finally: TENANT.reset(token)
            clients.pop(who,None)
        except Exception: c=None
    if c:
        try:
            if not imported and await c.is_user_authorized(): await c.log_out()
            else: await c.disconnect()
        except Exception:
            try: await c.disconnect()
            except Exception: pass
    logins.pop(who,None); locks.pop(who,None);connect_locks.pop(who,None)
    shutil.rmtree(ACCOUNTS/who,ignore_errors=True)
    DB.execute("DELETE FROM accounts WHERE id=? AND state='pending'",(who,)); DB.commit()

async def cleanup_logins():
    while True:
        await asyncio.sleep(30)
        for row in DB.execute("SELECT id FROM accounts WHERE state='pending' AND created<?",(int(time.time())-600,)).fetchall():
            who=row['id']
            async with locks.setdefault(who,asyncio.Lock()):
                r=DB.execute('SELECT state FROM accounts WHERE id=?',(who,)).fetchone()
                if r and r['state']=='pending': await discard_pending(who)

@asynccontextmanager
async def life(app):
    for f in STAGE.iterdir():
        if f.is_file(): f.unlink()
    worker=asyncio.create_task(recording_worker()); janitor=asyncio.create_task(cleanup_logins())
    try: yield
    finally:
        worker.cancel(); janitor.cancel()
        await asyncio.gather(worker,janitor,return_exceptions=True)
        for task in qr_tasks.values(): task.cancel()
        await asyncio.gather(*qr_tasks.values(),return_exceptions=True);qr_tasks.clear()
        for c in clients.values(): await c.disconnect()
        clients.clear();logins.clear();locks.clear();connect_locks.clear()
        if client: await client.disconnect()

app=FastAPI(title='AirCloudies', lifespan=life, dependencies=[Depends(check)], docs_url=None, redoc_url=None, openapi_url=None)
class Pair(BaseModel): code:str

@app.post('/pair')
async def pair(b:Pair):
    if not re.fullmatch(r'[a-f0-9]{64}',b.code): raise HTTPException(403,'Invalid or expired pairing code')
    digest=hashlib.sha256(b.code.encode()).hexdigest()
    # One successful exchange only; the conditional DELETE is atomic, even across CLI processes.
    with DB:
        count=DB.execute("DELETE FROM settings WHERE k='pair_code' AND v=? AND EXISTS (SELECT 1 FROM settings WHERE k='pair_until' AND CAST(v AS INTEGER)>?)",(digest,int(time.time()))).rowcount
        if count!=1: raise HTTPException(403,'Invalid or expired pairing code')
        DB.execute("DELETE FROM settings WHERE k='pair_until'")
    return {'key':KEY}

@app.post('/accounts/start')
async def start_account(req:Request):
    if not PUBLIC_LOGIN: raise HTTPException(403,'New account registration is disabled')
    # Use transport peer, not arbitrary client-controlled forwarding headers.
    rate('signup:'+(req.client.host if req.client else 'unknown'),3)
    if DB.execute("SELECT COUNT(*) FROM accounts WHERE state IN ('pending','active')").fetchone()[0]>=ACCOUNT_LIMIT: raise HTTPException(503,'Registration capacity reached')
    who=uuid.uuid4().hex; key=secrets.token_urlsafe(48)
    DB.execute('INSERT INTO accounts(id,token_hash,created,state) VALUES(?,?,?,?)',(who,hashlib.sha256(key.encode()).hexdigest(),int(time.time()),'pending'));DB.commit()
    return {'key':key,'expires_in':600}

@app.post('/auth/qr')
async def start_qr():
    if tenant()=='owner' or account_active(): raise HTTPException(409,'Start a new account first')
    async with login_lock():
        who=tenant();p=login_pending()
        if p.get('method') in ('phone','session'): raise HTTPException(409,'Start a fresh login to change method')
        existing=qr_tasks.get(who)
        if existing and not existing.done(): raise HTTPException(409,'QR login already pending')
        if p.get('sent',0)>time.monotonic()-5: raise HTTPException(429,'Wait before refreshing QR')
        try:
            c=await tg();qr=await c.qr_login()
            p.clear();p.update(method='qr',state='waiting',sent=time.monotonic(),tries=0)
            async def wait():
                try:
                    await qr.wait()
                    await activate(c);p.clear();p['state']='ready'
                except errors.SessionPasswordNeededError: p.update(state='password',password=True)
                except asyncio.TimeoutError: p['state']='expired'
                except asyncio.CancelledError: raise
                except Exception: p['state']='failed'
            qr_tasks[who]=asyncio.create_task(wait())
            return {'url':qr.url,'expires_at':qr.expires.isoformat()}
        except Exception: raise HTTPException(400,'Telegram could not start QR login')

@app.get('/auth/qr/status')
async def qr_status():
    if account_active(): return {'state':'ready'}
    return {'state':login_pending().get('state','expired')}

@app.post('/auth/cancel')
async def cancel_login():
    if tenant()=='owner' or account_active(): raise HTTPException(409,'Only unfinished logins can be cancelled')
    async with login_lock():
        if account_active(): raise HTTPException(409,'Already authorized')
        await discard_pending(tenant())
    return {'ok':True}


# Known production Telegram endpoints. Never connect to a host or port supplied by a session string.
TELEGRAM_DCS={1:'149.154.175.53',2:'149.154.167.51',3:'149.154.175.100',4:'149.154.167.91',5:'91.108.56.130'}

def parse_imported_session(value):
    from telethon.sessions import StringSession
    if not isinstance(value,str) or not re.fullmatch(r'1[A-Za-z0-9_-]{340,420}={0,2}',value.strip()):
        raise ValueError('Invalid session format')
    session=StringSession(value.strip())
    if session.dc_id not in TELEGRAM_DCS or not session.auth_key or len(session.auth_key.key)!=256:
        raise ValueError('Invalid session data')
    return session

def existing_auth_fingerprint(path):
    # Read only an existing local authorization, without connecting or exposing it.
    if not path.is_file(): return None
    try:
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=1) as db:
            row=db.execute('SELECT auth_key FROM sessions LIMIT 1').fetchone()
            return hashlib.sha256(row[0]).hexdigest() if row and row[0] else None
    except sqlite3.Error:
        raise HTTPException(503,'Session storage is busy; retry later')

async def open_imported_session(session,who):
    from telethon.sessions import SQLiteSession
    folder=ACCOUNTS/who;folder.mkdir(exist_ok=True)
    disk=SQLiteSession(str(folder/'telegram'))
    try:
        disk.set_dc(session.dc_id,TELEGRAM_DCS[session.dc_id],443)
        disk.auth_key=session.auth_key;disk.save()
    finally: disk.close()
    c=await tg()
    if not await c.is_user_authorized(): raise HTTPException(400,'Session is invalid or revoked')
    me=await c.get_me()
    if not me or getattr(me,'bot',False): raise HTTPException(400,'A personal Telegram user session is required')
    return c

@app.post('/auth/session')
async def import_session(req:Request):
    if tenant()=='owner' or account_active(): raise HTTPException(409,'Start a new account first')
    if not PUBLIC_LOGIN: raise HTTPException(403,'New account registration is disabled')
    # Parse without Pydantic input echo or any secret-bearing error.
    body=bytearray()
    async for chunk in req.stream():
        if len(body)+len(chunk)>2048: raise HTTPException(413,'Session request too large')
        body.extend(chunk)
    try:
        payload=json.loads(body)
        if not isinstance(payload,dict) or payload.get('consent') is not True:
            raise ValueError('Consent required')
        session=parse_imported_session(payload.get('session'))
    except Exception: raise HTTPException(400,'Provide your own valid Telethon StringSession and confirm consent')
    finally: body.clear()
    who=tenant()
    async with login_lock():
        row=account_row()
        if not row or row['state']!='pending' or int(time.time())-row['created']>600: raise HTTPException(409,'Login expired')
        p=login_pending()
        if p.get('method'): raise HTTPException(409,'Start a fresh login attempt')
        rate('session-import:'+who,10)
        fingerprint=hashlib.sha256(session.auth_key.key).hexdigest()
        # Reserve imported keys atomically and avoid copying a session already used by this server.
        if existing_auth_fingerprint(DATA/'telegram.session')==fingerprint:
            raise HTTPException(409,'Session already connected; use your AirCloudies device key')
        for path in ACCOUNTS.glob('*/telegram.session'):
            if path.parent.name!=who and existing_auth_fingerprint(path)==fingerprint:
                raise HTTPException(409,'Session already connected; use your AirCloudies device key')
        try:
            DB.execute("UPDATE accounts SET imported_session=1,session_fingerprint=? WHERE id=? AND state='pending'",(fingerprint,who)); DB.commit()
        except sqlite3.IntegrityError: raise HTTPException(409,'Session already connected; use your AirCloudies device key')
        p['method']='session'
        try:
            old=clients.pop(who,None)
            if old: await old.disconnect()
            shutil.rmtree(ACCOUNTS/who,ignore_errors=True)
            c=await asyncio.wait_for(open_imported_session(session,who),timeout=25)
            await activate(c)
            p.clear()
            return {'state':'ready'}
        except asyncio.CancelledError:
            await discard_pending(who);raise
        except Exception:
            # Never revoke the caller's pre-existing Telegram authorization on an import failure.
            await discard_pending(who)
            raise HTTPException(400,'Session could not be connected. Check that it is valid and not in use elsewhere.')

class Phone(BaseModel): phone:str
class Code(BaseModel): code:str
class Password(BaseModel): password:str
class Channel(BaseModel): channel:int
class New(BaseModel): name:str; mime:str='application/octet-stream'; parent:str='root'; captured_at:str|None=None
class Name(BaseModel): name:str

@app.get('/status')
async def status():
    c=await tg(); return {'authorized':account_active() and await c.is_user_authorized(),'channel':setting('channel'),'max_bytes':MAX,'recording_chunks':True,'multi_account':PUBLIC_LOGIN,'account_kind':'owner' if tenant()=='owner' else 'personal'}

@app.post('/auth/phone')
async def phone(b:Phone):
    async with login_lock():
        pending=login_pending()
        if pending.get('method') in ('qr','session'): raise HTTPException(409,'Start a fresh login to change method')
        if not re.fullmatch(r'\+[1-9][0-9]{6,14}',b.phone): raise HTTPException(400,'Use international phone format')
        c=await tg()
        if await c.is_user_authorized(): raise HTTPException(409,'Already signed in')
        if pending.get('sent',0)>time.monotonic()-60: raise HTTPException(429,'Wait 60 seconds before requesting another code')
        try:
            rate('phone:'+hashlib.sha256(b.phone.encode()).hexdigest(),60)
            sent=await c.send_code_request(b.phone); pending.clear(); pending.update(method='phone',phone=b.phone,hash=sent.phone_code_hash,sent=time.monotonic(),tries=0)
            return {'state':'code'}
        except errors.RPCError as e: raise HTTPException(400,type(e).__name__)

@app.post('/auth/code')
async def code(b:Code):
    async with login_lock():
        pending=login_pending()
        if not pending.get('phone') or time.monotonic()-pending['sent']>600 or pending['tries']>=5: raise HTTPException(409,'Request a new code')
        pending['tries']+=1
        try:
            c=await tg();await c.sign_in(pending['phone'],b.code,phone_code_hash=pending['hash']); await activate(c);pending.clear(); return {'state':'ready'}
        except errors.SessionPasswordNeededError:
            pending['password']=True; return {'state':'password'}
        except errors.RPCError as e: raise HTTPException(400,type(e).__name__)

@app.post('/auth/password')
async def password(b:Password):
    async with login_lock():
        pending=login_pending()
        if not pending.get('password') or time.monotonic()-pending['sent']>600 or pending['tries']>=5: raise HTTPException(409,'Request a new code')
        pending['tries']+=1
        try:
            c=await tg();await c.sign_in(password=b.password);await activate(c);pending.clear(); return {'state':'ready'}
        except errors.RPCError as e: raise HTTPException(400,type(e).__name__)

def private_writable(e):
    return isinstance(e,types.Channel) and e.broadcast and not e.username and not any(u.active for u in (getattr(e,'usernames',None) or [])) and (e.creator or (e.admin_rights and e.admin_rights.post_messages))

@app.get('/channels')
async def channels():
    c=await authorized(); out=[]
    async for d in c.iter_dialogs():
        if private_writable(d.entity): out.append({'id':str(d.id),'name':d.name})
    return {'channels':out}

@app.post('/channel')
async def select(b:Channel):
    c=await authorized(); e=await c.get_entity(b.channel)
    if not private_writable(e): raise HTTPException(400,'Choose a private broadcast channel where you can post')
    set_setting('channel',b.channel); return {'ok':True}

@app.post('/channel/create')
async def create_private_channel():
    async with login_lock():
        c=await authorized()
        if setting('channel'): return {'channel':setting('channel')}
        from telethon.tl.functions.channels import CreateChannelRequest
        try:
            result=await c(CreateChannelRequest(title='AirCloudies Private Drive',about='Personal AirCloudies cloud media storage',broadcast=True,megagroup=False))
            e=result.chats[0]
            if not private_writable(e): raise HTTPException(409,'Private channel could not be verified')
            ch=utils.get_peer_id(e);set_setting('channel',ch)
            return {'channel':str(ch)}
        except errors.RPCError as e: raise HTTPException(400,type(e).__name__)

def validate_name(n):
    if not n.strip() or len(n)>240 or '/' in n or '\\' in n or any(ord(x)<32 for x in n) or n in ('.','..'): raise HTTPException(400,'Invalid name')
    return n

@app.post('/files')
async def create(b:New):
    await authorized(); ch=setting('channel')
    if not ch: raise HTTPException(409,'Select a private channel first')
    if b.parent!='root' and record(b.parent)['status']!='folder': raise HTTPException(400,'Not a folder')
    name=validate_name(b.name); id=uuid.uuid4().hex
    state='folder' if b.mime=='vnd.android.document/directory' else 'pending'
    captured=None
    if b.captured_at:
        try:
            dt=datetime.fromisoformat(b.captured_at)
            if dt.tzinfo is None: raise ValueError()
            captured=dt.isoformat(timespec='milliseconds')
        except (ValueError,OverflowError): raise HTTPException(400,'Invalid capture timestamp')
    DB.execute('INSERT INTO files(id,parent,name,mime,status,channel,updated,captured_at,owner) VALUES(?,?,?,?,?,?,?,?,?)',(id,b.parent,name,b.mime,state,int(ch),int(time.time()*1000),captured,tenant())); DB.commit(); return record(id)

@app.get('/files')
async def listing(parent:str='root'):
    return {'files':[dict(r) for r in DB.execute('SELECT * FROM files WHERE parent=? AND owner=? ORDER BY updated DESC',(parent,tenant()))]}

@app.get('/files/{id}')
async def get(id:str): return record(id)

@app.post('/files/{id}/rename')
async def rename(id:str,b:Name):
    record(id); change(id,name=validate_name(b.name)); return record(id)

@app.delete('/files/{id}')
async def remove(id:str):
    r=record(id)
    if r['status']=='uploading' or DB.execute("SELECT 1 FROM recordings WHERE id=? AND state IN ('receiving','queued','processing')",(id,)).fetchone(): raise HTTPException(409,'Upload in progress')
    if DB.execute('SELECT 1 FROM recordings WHERE id=?',(id,)).fetchone():
        shutil.rmtree(SPOOL/id,ignore_errors=True); DB.execute('DELETE FROM recordings WHERE id=?',(id,)); DB.commit()
    if DB.execute('SELECT 1 FROM files WHERE parent=? AND owner=?',(id,tenant())).fetchone(): raise HTTPException(409,'Folder is not empty')
    if r['message']:
        c=await authorized(); await c.delete_messages(r['channel'],[r['message']],revoke=True)
    DB.execute('DELETE FROM files WHERE id=? AND owner=?',(id,tenant())); DB.commit(); return {'ok':True}

async def media_caption(r,path,size,rotation=0):
    mime=r['mime']; kind='Photo' if mime.startswith('image/') else 'Video' if mime.startswith('video/') else 'File'
    lines=['AirCloudies | '+kind, r['name']]
    if r.get('captured_at'):
        dt=datetime.fromisoformat(r['captured_at'])
        lines.append('Captured: '+dt.strftime('%d %b %Y, %I:%M:%S %p UTC%z'))
    else:
        lines.append('Uploaded: '+datetime.now(timezone.utc).strftime('%d %b %Y, %H:%M:%S UTC'))
    lines.extend(['Size: '+(f'{size/1048576:.2f} MiB' if size>=1048576 else f'{size/1024:.1f} KiB'),'Type: '+mime])
    if kind in ('Photo','Video'):
        try:
            p=await asyncio.create_subprocess_exec('ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=width,height:format=duration','-of','json',str(path),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
            try: out,_=await asyncio.wait_for(p.communicate(),timeout=10)
            except asyncio.TimeoutError:
                p.kill();await p.wait();raise
            if p.returncode==0:
                info=json.loads(out); stream=(info.get('streams') or [{}])[0];w,h=stream.get('width'),stream.get('height')
                if w and h:
                    if rotation in (90,270): w,h=h,w
                    lines.append(('Display resolution: ' if kind=='Video' else 'Image dimensions: ')+f'{w} × {h}')
                if kind=='Video' and info.get('format',{}).get('duration') not in (None,'N/A'):
                    seconds=round(float(info['format']['duration'])); lines.append(f'Duration: {seconds//60}:{seconds%60:02d}')
        except (OSError,ValueError,OverflowError,asyncio.TimeoutError): pass
    lines.append('Reference: '+r['id'])
    return '\n'.join(lines)

async def publish_staged(id,r,c,src,dest,size,transport,rotation):
    path=src
    if transport=='mpegts':
        rotation_args=['-display_rotation:v:0',str(-rotation)] if rotation else []
        p=await asyncio.create_subprocess_exec('ffmpeg','-nostdin','-v','error','-y','-f','mpegts',*rotation_args,'-i',str(src),'-map','0:v:0','-map','0:a:0?','-c','copy','-movflags','+faststart',str(dest),stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
        try: result=await asyncio.wait_for(p.wait(),timeout=300)
        except asyncio.TimeoutError:
            p.kill(); await p.wait(); raise HTTPException(422,'Video conversion timed out')
        if result or not dest.exists(): raise HTTPException(422,'Invalid camera stream')
        path=dest; size=dest.stat().st_size
        if size>MAX: raise HTTPException(413,'Converted file too large')
    e=await c.get_entity(r['channel'])
    if not private_writable(e): raise HTTPException(409,'Destination is no longer private or writable')
    handle=await c.upload_file(str(path),file_name=r['name'])
    try:
        caption=await media_caption(r,path,size,rotation)
    except Exception:
        logging.exception('Optional media metadata failed for %s',id)
        caption='AirCloudies | '+r['name']+'\nReference: '+id
    msg=await c.send_file(e,handle,force_document=True,mime_type=r['mime'],caption=caption,parse_mode=None,attributes=[types.DocumentAttributeFilename(r['name'])])
    change(id,status='ready',size=size,message=msg.id,error=''); return record(id)


@app.put('/files/{id}/content')
async def upload(id:str, req:Request, transport:str='raw', rotation:int=0):
    if rotation not in (0,90,180,270): raise HTTPException(400,'Invalid video rotation')
    if transport not in ('raw','mpegts'): raise HTTPException(400,'Unknown transport')
    c=await authorized(); r=record(id)
    if r['status'] not in ('pending','failed') or DB.execute('SELECT 1 FROM recordings WHERE id=?',(id,)).fetchone(): raise HTTPException(409,'File not writable')
    if upload_slots.locked(): raise HTTPException(429,'Two uploads already active')
    await upload_slots.acquire(); change(id,status='uploading',error='')
    src=STAGE/(id+'.part'); dest=STAGE/(id+'.mp4'); size=0
    try:
        with src.open('wb') as f:
            async for chunk in req.stream():
                size+=len(chunk)
                if size>MAX+len(b'AIR-TGDRIVE-END-1'): raise HTTPException(413,'File too large')
                f.write(chunk)
        marker=b'AIR-TGDRIVE-END-1'
        if size<=len(marker): raise HTTPException(422,'Empty or incomplete upload')
        with src.open('r+b') as f:
            f.seek(-len(marker),2)
            if f.read()!=marker: raise HTTPException(422,'Transfer not finalized')
            f.truncate(size-len(marker))
        size-=len(marker)
        return await publish_staged(id,r,c,src,dest,size,transport,rotation)
    except BaseException as e:
        change(id,status='failed',error=str(e.detail) if isinstance(e,HTTPException) else type(e).__name__)
        if isinstance(e,(HTTPException,asyncio.CancelledError)): raise
        logging.exception('Upload failed: %s',id)
        if type(e).__name__ in ('FloodPremiumWaitError','FloodWaitError'):
            delay=max(1,int(getattr(e,'seconds',0)))
            raise HTTPException(429,f'Telegram cooldown: retry after {delay} seconds',headers={'Retry-After':str(delay)})
        raise HTTPException(502,'Upload failed; check server logs')
    finally:
        src.unlink(missing_ok=True); dest.unlink(missing_ok=True); upload_slots.release()


class FinishRecording(BaseModel):
    count:int
    rotation:int=0

def recording_dir(id):
    if not re.fullmatch(r'[a-f0-9]{32}',id): raise HTTPException(404,'Invalid recording')
    return SPOOL/id

def recording_state(id):
    row=DB.execute('SELECT * FROM recordings WHERE id=?',(id,)).fetchone()
    return dict(row) if row else None

def chunks(path):
    return sorted(path.glob('*.chunk')) if path.exists() else []

@app.put('/recordings/{id}/chunks/{seq}')
async def receive_chunk(id:str,seq:int,req:Request):
    r=record(id); path=recording_dir(id)
    if r['mime']!='video/mp4' or seq<0 or seq>=8192: raise HTTPException(400,'Invalid chunk')
    data=bytearray()
    async for part in req.stream():
        if len(data)+len(part)>CHUNK_MAX: raise HTTPException(413,'Chunk exceeds 1 MiB')
        data.extend(part)
    r=record(id)
    if not data: raise HTTPException(422,'Empty chunk')
    digest=hashlib.sha256(data).hexdigest()
    if not secrets.compare_digest(req.headers.get('X-Chunk-SHA256',''),digest): raise HTTPException(422,'Chunk checksum mismatch')
    target=path/f'{seq:08d}.chunk'
    state=recording_state(id)
    if target.exists():
        if hashlib.sha256(target.read_bytes()).hexdigest()!=digest: raise HTTPException(409,'Chunk content conflict')
        return {'seq':seq,'bytes':len(data)}
    if r['status']=='ready' or (state and state['state']!='receiving') or (not state and r['status']!='pending'): raise HTTPException(409,'Recording is closed')
    old=chunks(path)
    if seq!=len(old): raise HTTPException(409,'Expected next sequential chunk')
    if sum(x.stat().st_size for x in old)+len(data)>MAX: raise HTTPException(413,'Recording exceeds file limit')
    if sum(x.stat().st_size for x in SPOOL.glob('*/*.chunk'))+len(data)>SPOOL_MAX or shutil.disk_usage(SPOOL).free<3*1024**3: raise HTTPException(507,'Oracle recording spool full')
    path.mkdir(exist_ok=True)
    temp=path/f'{seq:08d}.tmp'
    with temp.open('wb') as out:
        out.write(data);out.flush();os.fsync(out.fileno())
    os.replace(temp,target)
    fd=os.open(path,os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)
    DB.execute("INSERT OR IGNORE INTO recordings(id,state) VALUES(?,'receiving')",(id,));DB.commit()
    return {'seq':seq,'bytes':len(data)}

@app.post('/recordings/{id}/finish')
async def finish_recording(id:str,b:FinishRecording):
    r=record(id);path=recording_dir(id);state=recording_state(id)
    if b.rotation not in (0,90,180,270) or b.count<1 or b.count>8192: raise HTTPException(400,'Invalid finalization')
    if r['status']=='ready': return r
    if state and state['state'] in ('queued','processing'):
        if state['count']!=b.count or state['rotation']!=b.rotation: raise HTTPException(409,'Finalization mismatch')
        return r
    expected=[f'{i:08d}.chunk' for i in range(b.count)]
    if [x.name for x in chunks(path)]!=expected: raise HTTPException(409,'Missing recording chunks')
    DB.execute("UPDATE recordings SET count=?,rotation=?,state='queued',retry_at=0,attempts=0 WHERE id=?",(b.count,b.rotation,id));DB.commit()
    change(id,status='queued',error='')
    return record(id)

@app.get('/recordings/{id}')
async def get_recording(id:str):
    r=record(id); state=recording_state(id)
    return {'file':r,'recording':state,'received':len(chunks(recording_dir(id)))}

@app.post('/recordings/{id}/retry')
async def retry_recording(id:str):
    r=record(id);state=recording_state(id)
    if not state or state['state']!='failed' or not state['count']: raise HTTPException(409,'No finalized recording to retry')
    DB.execute("UPDATE recordings SET state='queued',retry_at=0,attempts=0 WHERE id=?",(id,));DB.commit();change(id,status='queued',error='')
    return record(id)

async def recording_worker():
    while True:
        try:
            row=DB.execute("SELECT recordings.*,files.owner AS owner FROM recordings JOIN files ON recordings.id=files.id WHERE recordings.state='queued' AND retry_at<=? ORDER BY retry_at,recordings.id LIMIT 1",(int(time.time()),)).fetchone()
            if not row:
                TENANT.set('owner');await asyncio.sleep(2);continue
            job=dict(row);TENANT.set(job['owner']);id=job['id'];path=recording_dir(id)
            if record(id)['status']=='ready':
                DB.execute("UPDATE recordings SET state='ready' WHERE id=?",(id,));DB.commit();shutil.rmtree(path,ignore_errors=True);continue
            async with upload_slots:
                DB.execute("UPDATE recordings SET state='processing' WHERE id=?",(id,));DB.commit();change(id,status='uploading',error='')
                src=STAGE/(id+'.part');dest=STAGE/(id+'.mp4')
                try:
                    expected=[f'{i:08d}.chunk' for i in range(job['count'])]
                    parts=chunks(path)
                    if [p.name for p in parts]!=expected: raise RuntimeError('Missing chunks')
                    def join():
                        with src.open('wb') as out:
                            for part in parts:
                                with part.open('rb') as inp: shutil.copyfileobj(inp,out)
                        return src.stat().st_size
                    size=await asyncio.to_thread(join)
                    await publish_staged(id,record(id),await authorized(),src,dest,size,'mpegts',job['rotation'])
                    DB.execute("UPDATE recordings SET state='ready' WHERE id=?",(id,));DB.commit();shutil.rmtree(path,ignore_errors=True)
                except asyncio.CancelledError: raise
                except Exception as exc:
                    attempts=job['attempts']+1
                    retryable=not isinstance(exc,HTTPException) or exc.status_code>=500
                    retryable=retryable and attempts<5
                    delay=max(min(300,15*2**attempts),int(getattr(exc,'seconds',0))+1)
                    state='queued' if retryable else 'failed'
                    DB.execute('UPDATE recordings SET state=?,retry_at=?,attempts=? WHERE id=?',(state,int(time.time())+delay,attempts,id));DB.commit()
                    change(id,status=state,error='Retained on Oracle: '+type(exc).__name__)
                    logging.exception('Recording processing failed %s; chunks retained',id)
                finally:
                    src.unlink(missing_ok=True);dest.unlink(missing_ok=True)
        except asyncio.CancelledError: raise
        except Exception:
            logging.exception('Recording worker error');await asyncio.sleep(5)

@app.get('/files/{id}/content')
async def download(id:str):
    r=record(id)
    if r['status']!='ready': raise HTTPException(409,'File not ready')
    c=await authorized(); msg=await c.get_messages(r['channel'],ids=r['message'])
    if not msg or not msg.media: raise HTTPException(404,'Telegram message missing')
    async def stream():
        async for chunk in c.iter_download(msg.media): yield bytes(chunk)
    return StreamingResponse(stream(),media_type=r['mime'],headers={'Content-Length':str(r['size'])})
