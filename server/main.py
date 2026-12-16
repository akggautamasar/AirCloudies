import os, secrets, sqlite3, tempfile, time, uuid, asyncio, logging, hashlib, re, json
from datetime import datetime, timezone
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from telethon import TelegramClient, utils, errors, types

os.umask(0o077)
DATA = Path(os.environ.get('DATA_DIR', './data')).resolve(); DATA.mkdir(parents=True, exist_ok=True)
STAGE = DATA/'stage'; STAGE.mkdir(exist_ok=True)
KEY = os.environ['AIR_ACCESS_KEY']; assert len(KEY)>=32, 'AIR_ACCESS_KEY must have 32+ characters'
MAX = int(os.environ.get('MAX_BYTES', 1900*1024*1024))
DB = sqlite3.connect(DATA/'index.sqlite', check_same_thread=False); DB.row_factory = sqlite3.Row
DB.executescript('''CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT);
CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY,parent TEXT,name TEXT,mime TEXT,size INTEGER DEFAULT 0,status TEXT,channel INTEGER,message INTEGER,updated INTEGER,error TEXT DEFAULT '');
UPDATE files SET status='failed',error='Server restarted before confirmation' WHERE status='uploading';'''); DB.commit()
if 'captured_at' not in {r[1] for r in DB.execute('PRAGMA table_info(files)')}:
    DB.execute('ALTER TABLE files ADD COLUMN captured_at TEXT'); DB.commit()
client = None; auth_lock=asyncio.Lock(); pending={}; upload_slots=asyncio.Semaphore(2)

def setting(k):
    row=DB.execute('SELECT v FROM settings WHERE k=?',(k,)).fetchone(); return row[0] if row else None

def set_setting(k,v):
    DB.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(k,str(v))); DB.commit()

def record(id):
    r=DB.execute('SELECT * FROM files WHERE id=?',(id,)).fetchone()
    if not r: raise HTTPException(404,'Not found')
    return dict(r)

def change(id, **kw):
    kw['updated']=int(time.time()*1000)
    DB.execute('UPDATE files SET '+','.join(k+'=?' for k in kw)+' WHERE id=?',(*kw.values(),id)); DB.commit()

def check(req: Request):
    if req.method=='POST' and req.url.path=='/pair': return
    if not secrets.compare_digest(req.headers.get('Authorization','').encode(),('Bearer '+KEY).encode()): raise HTTPException(401,'Invalid access key')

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
    if client is None:
        client=PatientTelegramClient(str(DATA/'telegram'),int(os.environ['TG_API_ID']),os.environ['TG_API_HASH'], flood_sleep_threshold=0)
    if not client.is_connected(): await client.connect()
    return client

async def authorized():
    c=await tg()
    if not await c.is_user_authorized(): raise HTTPException(409,'Sign in to Telegram first')
    return c

@asynccontextmanager
async def life(app):
    for f in STAGE.iterdir():
        if f.is_file(): f.unlink()
    yield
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

class Phone(BaseModel): phone:str
class Code(BaseModel): code:str
class Password(BaseModel): password:str
class Channel(BaseModel): channel:int
class New(BaseModel): name:str; mime:str='application/octet-stream'; parent:str='root'; captured_at:str|None=None
class Name(BaseModel): name:str

@app.get('/status')
async def status():
    c=await tg(); return {'authorized':await c.is_user_authorized(),'channel':setting('channel'),'max_bytes':MAX}

@app.post('/auth/phone')
async def phone(b:Phone):
    async with auth_lock:
        c=await tg()
        if await c.is_user_authorized(): raise HTTPException(409,'Already signed in')
        if pending.get('sent',0)>time.monotonic()-60: raise HTTPException(429,'Wait 60 seconds before requesting another code')
        try:
            sent=await c.send_code_request(b.phone); pending.clear(); pending.update(phone=b.phone,hash=sent.phone_code_hash,sent=time.monotonic(),tries=0)
            return {'state':'code'}
        except errors.RPCError as e: raise HTTPException(400,type(e).__name__)

@app.post('/auth/code')
async def code(b:Code):
    async with auth_lock:
        if not pending.get('phone') or time.monotonic()-pending['sent']>600 or pending['tries']>=5: raise HTTPException(409,'Request a new code')
        pending['tries']+=1
        try:
            await (await tg()).sign_in(pending['phone'],b.code,phone_code_hash=pending['hash']); pending.clear(); return {'state':'ready'}
        except errors.SessionPasswordNeededError:
            pending['password']=True; return {'state':'password'}
        except errors.RPCError as e: raise HTTPException(400,type(e).__name__)

@app.post('/auth/password')
async def password(b:Password):
    async with auth_lock:
        if not pending.get('password') or time.monotonic()-pending['sent']>600 or pending['tries']>=5: raise HTTPException(409,'Request a new code')
        pending['tries']+=1
        try:
            await (await tg()).sign_in(password=b.password); pending.clear(); return {'state':'ready'}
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
    DB.execute('INSERT INTO files(id,parent,name,mime,status,channel,updated,captured_at) VALUES(?,?,?,?,?,?,?,?)',(id,b.parent,name,b.mime,state,int(ch),int(time.time()*1000),captured)); DB.commit(); return record(id)

@app.get('/files')
async def listing(parent:str='root'):
    return {'files':[dict(r) for r in DB.execute('SELECT * FROM files WHERE parent=? ORDER BY updated DESC',(parent,))]}

@app.get('/files/{id}')
async def get(id:str): return record(id)

@app.post('/files/{id}/rename')
async def rename(id:str,b:Name):
    record(id); change(id,name=validate_name(b.name)); return record(id)

@app.delete('/files/{id}')
async def remove(id:str):
    r=record(id)
    if r['status']=='uploading': raise HTTPException(409,'Upload in progress')
    if DB.execute('SELECT 1 FROM files WHERE parent=?',(id,)).fetchone(): raise HTTPException(409,'Folder is not empty')
    if r['message']:
        c=await authorized(); await c.delete_messages(r['channel'],[r['message']],revoke=True)
    DB.execute('DELETE FROM files WHERE id=?',(id,)); DB.commit(); return {'ok':True}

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

@app.put('/files/{id}/content')
async def upload(id:str, req:Request, transport:str='raw', rotation:int=0):
    if rotation not in (0,90,180,270): raise HTTPException(400,'Invalid video rotation')
    if transport not in ('raw','mpegts'): raise HTTPException(400,'Unknown transport')
    c=await authorized(); r=record(id)
    if r['status'] not in ('pending','failed'): raise HTTPException(409,'File not writable')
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

@app.get('/files/{id}/content')
async def download(id:str):
    r=record(id)
    if r['status']!='ready': raise HTTPException(409,'File not ready')
    c=await authorized(); msg=await c.get_messages(r['channel'],ids=r['message'])
    if not msg or not msg.media: raise HTTPException(404,'Telegram message missing')
    async def stream():
        async for chunk in c.iter_download(msg.media): yield bytes(chunk)
    return StreamingResponse(stream(),media_type=r['mime'],headers={'Content-Length':str(r['size'])})
