"""Offline tests with a fake Telegram transport; no real account or network needed."""
import os, sys, tempfile, types, unittest, subprocess, pathlib
from unittest.mock import patch
from fastapi.testclient import TestClient

folder=tempfile.TemporaryDirectory()
os.environ.update(DATA_DIR=folder.name,AIR_ACCESS_KEY='x'*40,TG_API_ID='1',TG_API_HASH='dummy')
class Channel:
    broadcast=True; username=None; usernames=[]; creator=True
class Fake:
    messages={}; captions={}; sent=0
    def __init__(self,*a,**kw): pass
    def is_connected(self): return True
    async def is_user_authorized(self): return True
    async def disconnect(self): pass
    async def get_entity(self,ch): return Channel()
    async def upload_file(self,path,file_name): return pathlib.Path(path).read_bytes()
    async def send_file(self,e,handle,**kwargs):
        self.sent+=1;self.messages[self.sent]=handle;self.captions[self.sent]=kwargs.get('caption');return types.SimpleNamespace(id=self.sent)
    async def get_messages(self,ch,ids):return types.SimpleNamespace(media=self.messages[ids])
    async def delete_messages(self,ch,ids,revoke):
        for id in ids:self.messages.pop(id,None)
    async def iter_download(self,media): yield media
fake=types.ModuleType('telethon');fake.TelegramClient=Fake;fake.utils=types.SimpleNamespace();fake.errors=types.SimpleNamespace();fake.types=types.SimpleNamespace(Channel=Channel,DocumentAttributeFilename=lambda x:x)
with patch.dict(sys.modules,{'telethon':fake}): import main

class Tests(unittest.TestCase):
    def setUp(self):
        self.c=TestClient(main.app);self.c.__enter__();self.h={'Authorization':'Bearer '+'x'*40};main.set_setting('channel',-1001)
    def tearDown(self):self.c.__exit__(None,None,None)
    def create(self,name='file.txt',mime='text/plain',parent='root'):
        r=self.c.post('/files',json=dict(name=name,mime=mime,parent=parent),headers=self.h);self.assertEqual(r.status_code,200,r.text);return r.json()['id']
    def test_chunk_upload_and_merge(self):
        import hashlib,time
        path=pathlib.Path(folder.name)/'chunks.ts'
        subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i','color=c=black:s=160x120:r=10','-t','1','-c:v','libx264','-f','mpegts',str(path)],check=True)
        data=path.read_bytes();parts=[data[:len(data)//2],data[len(data)//2:]]
        id=self.create('chunks.mp4','video/mp4')
        for i,b in enumerate(parts):
            h={**self.h,'X-Chunk-SHA256':hashlib.sha256(b).hexdigest()}
            for _ in range(2):
                r=self.c.put(f'/recordings/{id}/chunks/{i}',headers=h,content=b);self.assertEqual(r.status_code,200,r.text)
        r=self.c.post(f'/recordings/{id}/finish',headers=self.h,json={'count':3,'rotation':0});self.assertEqual(r.status_code,409)
        r=self.c.post(f'/recordings/{id}/finish',headers=self.h,json={'count':2,'rotation':0});self.assertEqual(r.status_code,200,r.text)
        for _ in range(50):
            state=self.c.get(f'/files/{id}',headers=self.h).json()
            if state['status']=='ready':break
            time.sleep(.2)
        self.assertEqual(state['status'],'ready',str(state))
        self.assertEqual(self.c.get(f'/files/{id}/content',headers=self.h).content[4:8],b'ftyp')
    def test_retry_same_file_part(self):
        import asyncio
        from unittest.mock import AsyncMock
        class FloodPremiumWaitError(Exception):
            seconds=13
        class SaveFilePartRequest: pass
        request=SaveFilePartRequest()
        call=AsyncMock(side_effect=[FloodPremiumWaitError(),True])
        with patch.object(main.asyncio,'sleep',new_callable=AsyncMock) as sleep:
            self.assertTrue(asyncio.run(main.retry_file_part(call,request)))
            sleep.assert_awaited_once_with(14)
        self.assertEqual(call.await_count,2)
        self.assertIs(call.await_args_list[0].args[0],request)
        self.assertIs(call.await_args_list[1].args[0],request)
    def test_retry_large_wait_bounded(self):
        import asyncio
        from unittest.mock import AsyncMock
        class FloodWaitError(Exception):
            seconds=3600
        call=AsyncMock(side_effect=FloodWaitError())
        with patch.object(main.asyncio,'sleep',new_callable=AsyncMock) as sleep:
            with self.assertRaises(FloodWaitError): asyncio.run(main.retry_file_part(call,object()))
            sleep.assert_not_awaited()
    def test_metadata_failure_does_not_block_upload(self):
        from unittest.mock import AsyncMock
        id=self.create()
        with patch.object(main,'media_caption',new=AsyncMock(side_effect=ValueError('probe failed'))):
            r=self.c.put('/files/'+id+'/content',content=b'hello'+b'AIR-TGDRIVE-END-1',headers=self.h)
        self.assertEqual(r.status_code,200,r.text)
        self.assertIn('Reference: '+id,main.client.captions[r.json()['message']])
    def test_pair_once(self):
        import hashlib,time
        token='a'*64
        main.set_setting('pair_code',hashlib.sha256(token.encode()).hexdigest());main.set_setting('pair_until',int(time.time())+60)
        self.assertEqual(self.c.post('/pair',json={'code':'b'*64}).status_code,403)
        self.assertEqual(self.c.post('/pair',json={'code':token}).json()['key'],'x'*40)
        self.assertEqual(self.c.post('/pair',json={'code':token}).status_code,403)
        main.set_setting('pair_code',hashlib.sha256(token.encode()).hexdigest());main.set_setting('pair_until',int(time.time())-1)
        self.assertEqual(self.c.post('/pair',json={'code':token}).status_code,403)
    def test_tenant_isolation(self):
        import hashlib,uuid,time
        owner_id=self.create('owner-secret.txt')
        who=uuid.uuid4().hex;key='test-'+uuid.uuid4().hex
        main.DB.execute("INSERT INTO accounts(id,token_hash,created,state) VALUES(?,?,?,?)",(who,hashlib.sha256(key.encode()).hexdigest(),int(time.time()),'active'));main.DB.commit()
        token=main.TENANT.set(who)
        try: main.set_setting('channel',-1002)
        finally: main.TENANT.reset(token)
        h={'Authorization':'Bearer '+key}
        r=self.c.post('/files',headers=h,json={'name':'tenant.txt'});self.assertEqual(r.status_code,200,r.text);id=r.json()['id']
        self.assertEqual(r.json()['channel'],-1002)
        self.assertNotIn(owner_id,[f['id'] for f in self.c.get('/files',headers=h).json()['files']])
        self.assertNotIn(id,[f['id'] for f in self.c.get('/files',headers=self.h).json()['files']])
        for method,path,body in [('GET','/files/'+owner_id,None),('DELETE','/files/'+owner_id,None),('POST','/files/'+owner_id+'/rename',{'name':'stolen'}),('GET','/files/'+owner_id+'/content',None),('GET','/recordings/'+owner_id,None),('POST','/recordings/'+owner_id+'/retry',{}),('PUT','/recordings/'+owner_id+'/chunks/0',None)]:
            r=self.c.request(method,path,headers=h,json=body);self.assertEqual(r.status_code,404,(method,path,r.text))
        self.assertEqual(self.c.get('/files/'+id,headers=self.h).status_code,404)
        self.assertEqual(main.setting('channel'),'-1001')
    def test_worker_uses_recording_owner(self):
        import hashlib,uuid,time
        who=uuid.uuid4().hex;key='test-'+uuid.uuid4().hex
        main.DB.execute("INSERT INTO accounts(id,token_hash,created,state) VALUES(?,?,?,?)",(who,hashlib.sha256(key.encode()).hexdigest(),int(time.time()),'active'));main.DB.commit()
        token=main.TENANT.set(who)
        try: main.set_setting('channel',-1003)
        finally: main.TENANT.reset(token)
        h={'Authorization':'Bearer '+key}
        id=self.c.post('/files',headers=h,json={'name':'tenant-video.mp4','mime':'video/mp4'}).json()['id']
        path=pathlib.Path(folder.name)/'tenant.ts'
        subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i','color=c=black:s=160x120:r=10','-t','1','-c:v','libx264','-f','mpegts',str(path)],check=True)
        data=path.read_bytes()
        r=self.c.put('/recordings/'+id+'/chunks/0',headers={**h,'X-Chunk-SHA256':hashlib.sha256(data).hexdigest()},content=data);self.assertEqual(r.status_code,200,r.text)
        r=self.c.post('/recordings/'+id+'/finish',headers=h,json={'count':1,'rotation':0});self.assertEqual(r.status_code,200,r.text)
        for _ in range(50):
            state=self.c.get('/files/'+id,headers=h).json()
            if state['status']=='ready': break
            time.sleep(.2)
        self.assertEqual(state['status'],'ready',str(state));self.assertEqual(state['channel'],-1003)
        self.assertEqual(self.c.get('/files/'+id+'/content',headers=self.h).status_code,404)
    def test_session_import_access_and_consent(self):
        import hashlib,uuid,time
        key='pending-'+uuid.uuid4().hex;who=uuid.uuid4().hex
        main.DB.execute("INSERT INTO accounts(id,token_hash,created,state) VALUES(?,?,?,?)",(who,hashlib.sha256(key.encode()).hexdigest(),int(time.time()),'pending'));main.DB.commit()
        h={'Authorization':'Bearer '+key}
        with patch.object(main,'PUBLIC_LOGIN',True):
            self.assertEqual(self.c.post('/auth/session',json={}).status_code,401)
            self.assertEqual(self.c.post('/auth/session',headers=self.h,json={}).status_code,409)
            secret='not-a-real-session'
            r=self.c.post('/auth/session',headers=h,json={'session':secret,'consent':False})
            self.assertEqual(r.status_code,400);self.assertNotIn(secret,r.text)
            r=self.c.post('/auth/session',headers=h,json={'session':secret,'consent':True})
            self.assertEqual(r.status_code,400);self.assertNotIn(secret,r.text)
            self.assertEqual(self.c.get('/files',headers=h).status_code,403)
            from unittest.mock import AsyncMock
            session=types.SimpleNamespace(auth_key=types.SimpleNamespace(key=b'a'*256),dc_id=2)
            client=types.SimpleNamespace(get_me=AsyncMock(return_value=types.SimpleNamespace(id=100,bot=False)))
            with patch.object(main,'parse_imported_session',return_value=session),patch.object(main,'open_imported_session',new=AsyncMock(return_value=client)):
                r=self.c.post('/auth/session',headers=h,json={'session':'fake','consent':True})
                self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json(),{'state':'ready'})
            self.assertEqual(main.DB.execute('SELECT state FROM accounts WHERE id=?',(who,)).fetchone()[0],'active')
            self.assertEqual(self.c.post('/auth/session',headers=h,json={}).status_code,409)
    def test_pending_account_restricted(self):
        import hashlib,uuid,time
        key='pending-'+uuid.uuid4().hex;who=uuid.uuid4().hex
        main.DB.execute("INSERT INTO accounts(id,token_hash,created,state) VALUES(?,?,?,?)",(who,hashlib.sha256(key.encode()).hexdigest(),int(time.time()),'pending'));main.DB.commit()
        h={'Authorization':'Bearer '+key}
        self.assertEqual(self.c.get('/files',headers=h).status_code,403)
        self.assertEqual(self.c.post('/channel/create',headers=h).status_code,403)
        self.assertEqual(self.c.get('/status',headers=h).json()['authorized'],False)
    def test_public_registration_disabled(self):
        with patch.object(main,'PUBLIC_LOGIN',False): self.assertEqual(self.c.post('/accounts/start').status_code,403)
    def test_access_control(self):self.assertEqual(self.c.get('/status').status_code,401)
    def test_roundtrip(self):
        parent=self.create('Docs','vnd.android.document/directory');id=self.create(parent=parent); data=b'Hello world\x00'
        r=self.c.put('/files/'+id+'/content',content=data+b'AIR-TGDRIVE-END-1',headers=self.h);self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['size'],len(data));self.assertEqual(self.c.get('/files/'+id+'/content',headers=self.h).content,data)
        self.assertEqual(self.c.post('/files/'+id+'/rename',json={'name':'renamed.txt'},headers=self.h).json()['name'],'renamed.txt')
        self.assertEqual(self.c.delete('/files/'+parent,headers=self.h).status_code,409);self.assertEqual(self.c.delete('/files/'+id,headers=self.h).status_code,200);self.assertEqual(self.c.delete('/files/'+parent,headers=self.h).status_code,200)
    def test_incomplete(self):
        id=self.create();r=self.c.put('/files/'+id+'/content',content=b'partial data without marker',headers=self.h);self.assertEqual(r.status_code,422);self.assertEqual(self.c.get('/files/'+id,headers=self.h).json()['status'],'failed');self.assertFalse(list(main.STAGE.iterdir()))
    def test_capture_caption(self):
        response=self.c.post('/files',json={'name':'PHOTO_2026-12-16_10-57-00-000.jpg','mime':'image/jpeg','captured_at':'2026-12-16T10:57:00+05:30'},headers=self.h)
        self.assertEqual(response.status_code,200,response.text);id=response.json()['id']
        r=self.c.put('/files/'+id+'/content',content=b'fake photo'+b'AIR-TGDRIVE-END-1',headers=self.h);self.assertEqual(r.status_code,200,r.text)
        caption=main.client.captions[r.json()['message']]
        self.assertIn('16 Dec 2026, 10:57:00 AM UTC+0530',caption);self.assertIn('AirCloudies | Photo',caption);self.assertIn('Size:',caption)
    def test_video(self):
        path=pathlib.Path(folder.name)/'test.ts'
        subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i','color=c=black:s=160x120:r=10','-t','1','-c:v','libx264','-f','mpegts',str(path)],check=True)
        id=self.create('test.mp4','video/mp4');r=self.c.put('/files/'+id+'/content?transport=mpegts',content=path.read_bytes()+b'AIR-TGDRIVE-END-1',headers=self.h);self.assertEqual(r.status_code,200,r.text);data=self.c.get('/files/'+id+'/content',headers=self.h).content;self.assertEqual(data[4:8],b'ftyp');self.assertFalse(list(main.STAGE.iterdir()))
        id=self.create('portrait.mp4','video/mp4');r=self.c.put('/files/'+id+'/content?transport=mpegts&rotation=90',content=path.read_bytes()+b'AIR-TGDRIVE-END-1',headers=self.h);self.assertEqual(r.status_code,200,r.text)
        out=pathlib.Path(folder.name)/'portrait.mp4';out.write_bytes(self.c.get('/files/'+id+'/content',headers=self.h).content)
        result=subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream_side_data=rotation','-of','json',str(out)]).decode();self.assertIn('-90',result);self.assertIn('120 × 160',main.client.captions[r.json()['message']])
if __name__=='__main__':unittest.main()
