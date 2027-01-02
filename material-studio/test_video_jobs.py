"""Offline queue & file test: no real provider/credits or production data."""
import json, os, subprocess, sys, tempfile, time, urllib.request, urllib.error, concurrent.futures, sqlite3, secrets, hashlib
from pathlib import Path
ROOT=Path(__file__).parent
BASE='http://127.0.0.1:18768'
# Container signature fixture, not a valid playable video; media is separately tested by the UI smoke.
MP4=b'\x00\x00\x00\x18ftypisom'+b'\x00'*64
with tempfile.TemporaryDirectory() as t:
    env=dict(os.environ,MI_DB=t+'/db.sqlite',MI_PASSWORD='test-private-password',MI_MIN_DISK_FREE='0',PORT='18768',MI_ORIGIN=BASE)
    def req(path,data=None,cookie=None,headers=None):
        hs=dict(headers or {})
        if cookie:hs['Cookie']=cookie
        if data is not None:
            hs.setdefault('Origin',BASE);hs.setdefault('X-Mi-Request','1')
            if not isinstance(data,bytes):hs['Content-Type']='application/json';data=json.dumps(data).encode()
        try:r=urllib.request.urlopen(urllib.request.Request(BASE+path,data=data,headers=hs),timeout=6)
        except urllib.error.HTTPError as e:r=e
        return r.code,r.read(),r.headers
    def start():
        p=subprocess.Popen([sys.executable,str(ROOT/'server.py')],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(70):
            try:
                if req('/healthz')[0]==200:return p
            except OSError:time.sleep(.1)
        p.terminate();raise RuntimeError('startup')
    p=start()
    try:
        status,_,hs=req('/api/auth/login',{'username':'mi','password':'test-private-password','remember':True});assert status==200
        ck=hs['Set-Cookie'].split(';')[0]
        def api(path,data=None,headers=None,want=200):
            s,b,_=req(path,data,ck,headers);assert s==want,(path,s,b);return json.loads(b)
        def create(name):return api('/api/videos/create',{'title':name,'seconds':9})['item']
        def tr(j,a,want=200,**kw):return api('/api/videos/'+j['id']+'/transition',{'revision':j['revision'],'action':a,**kw},want=want).get('item')
        def upload(j,k,content=MP4,want=200):return api('/api/videos/'+j['id']+'/upload/'+k,content,{'X-Mi-Revision':str(j['revision']),'Content-Type':'video/mp4'},want).get('item')
        assert req('/api/videos')[0]==401
        assert req('/api/videos/create',{'title':'unauth'})[0]==401
        assert req('/api/videos/create',{'title':'CSRF'},ck,{'Origin':'https://evil.example'})[0]==403
        a=create('甲');b=create('乙')
        tr(a,'queue',want=409);upload(a,'source',b'invalid-media-bytes',want=400)
        a=upload(a,'source');assert a['source']['bytes']==len(MP4)
        src='/api/videos/'+a['id']+'/file/source'
        assert req(src)[0]==401 and req(src,cookie=ck)[1]==MP4
        assert req(src,cookie=ck,headers={'Range':'bytes=4-9'})[:2]==(206,MP4[4:10])
        assert req(src,cookie=ck,headers={'Range':'bytes=999999-'})[0]==416
        b=upload(b,'source');a=tr(a,'queue');b=tr(b,'queue')
        # Concurrent claims yield exactly one winner; SQLite BEGIN IMMEDIATE serializes the state.
        with concurrent.futures.ThreadPoolExecutor(2) as e:
            out=list(e.map(lambda j:req('/api/videos/'+j['id']+'/transition',{'revision':j['revision'],'action':'claim'},ck),(a,b)))
        assert sorted(x[0] for x in out)==[200,409],out
        active=json.loads(next(x[1] for x in out if x[0]==200))['item']
        a,b=(active,b) if active['id']==a['id'] else (active,a)
        tr(a,'claim',want=409)
        a=tr(a,'block',message='提交状态需核查')
        tr(b,'claim',want=409);a=tr(a,'resume');assert a['attempt']==1 and a['status']=='submitting'
        a=tr(a,'submitted',providerRef='MI-'+a['id']+'-A1')
        tr(a,'review',want=409,quality='pass',message='无成品不得验收')
        a=upload(a,'result');upload(a,'result',want=409)
        a=tr(a,'review',quality='needs_changes',message='卡点需要改善')
        a=tr(a,'auto_retry',message='加强第二拍，不要改变其他')
        a=tr(a,'claim');assert a['attempt']==2 and len(a['results'])==1
        a=tr(a,'submitted',providerRef='MI-'+a['id']+'-A2')
        a=upload(a,'result');a=tr(a,'review',quality='needs_changes',message='第二版仍需用户选择')
        tr(a,'auto_retry',want=409,message='禁止第三次自动重试')
        a=tr(a,'accept');assert len(a['results'])==2 and a['status']=='accepted'
        b=tr(b,'claim');assert b['attempt']==1
        p.terminate();p.wait();p=start()
        jobs=api('/api/videos')['items'];assert len(jobs)==2
        assert next(x for x in jobs if x['id']==a['id'])['status']=='accepted'
        for n in (1,2):assert req('/api/videos/'+a['id']+'/file/result-'+str(n)+'?download=1',cookie=ck)[1]==MP4
        assert next(x for x in jobs if x['id']==b['id'])['status']=='submitting'
        assert req('/api/items',cookie=ck)[0]==200
        token=secrets.token_urlsafe(32);digest=hashlib.sha256(token.encode()).hexdigest()
        with sqlite3.connect(env['MI_DB']) as c:c.execute('INSERT INTO mi_video_worker_tokens VALUES(?,?,0)',(digest,int(time.time())+3600))
        auth={'Authorization':'Bearer '+token}
        assert req('/api/agent/videos')[0]==401 and req('/api/agent/videos',headers=auth)[0]==200
        assert req('/api/items',headers=auth)[0]==401
        assert req('/api/agent/videos/create',{'title':'forbidden'},headers=auth)[0]==403
        resultpath='/api/agent/videos/'+a['id']+'/file/result-2'
        assert req(resultpath,headers=auth)[1]==MP4
        d=create('甲 未来');assert req('/api/agent/videos/'+d['id']+'/upload/source',MP4,headers=dict(auth,**{'X-Mi-Revision':str(d['revision'])}))[0]==403
        assert req('/api/agent/videos/'+d['id']+'/transition',{'revision':d['revision'],'action':'cancel'},headers=auth)[0]==409
        assert req('/api/agent/videos/'+a['id']+'/transition',{'revision':a['revision'],'action':'accept'},headers=auth)[0]==409
        s,body,_=req('/api/agent/videos/'+a['id']+'/transition',{'revision':a['revision'],'action':'notify'},headers=auth);assert s==200 and '2:result' in json.loads(body)['item']['notices']
        # Imported finished files are distinct from jobs and never participate in generation.
        owner_clip=MP4+b'owner finished'
        h={'X-Mi-Title':'Existing%20film','Content-Type':'video/mp4'}
        import_path='/api/videos/import-existing'
        agent_import='/api/agent/videos/import-existing'
        assert req(import_path,owner_clip,headers=h)[0]==401
        imported=api(import_path,owner_clip,h)['item'];assert imported['status']=='imported' and imported['attempt']==0 and imported['source'] is None
        assert api(import_path,owner_clip,h)['item']['id']==imported['id']
        assert req('/api/videos/'+imported['id']+'/file/result-1?download=1',cookie=ck)[1]==owner_clip
        tr(imported,'claim',want=409);tr(imported,'queue',want=409);tr(imported,'retry',want=409,message='not a job')
        agent_clip=MP4+b'specific allowed finished file'
        hd=hashlib.sha256(agent_clip).hexdigest();ah=dict(h,**auth,**{'X-Mi-Content-SHA256':hd})
        assert req(agent_import,agent_clip,headers=ah)[0]==403
        with sqlite3.connect(env['MI_DB']) as c:c.execute('INSERT INTO mi_video_import_grants VALUES(?,?,NULL)',(hd,int(time.time())+600))
        assert req(agent_import,MP4+b'wrong',headers=ah)[0]==403
        code,body,_=req(agent_import,agent_clip,headers=ah);assert code==200,(code,body)
        received=json.loads(body)['item'];assert received['status']=='imported' and received['providerRef']=='' and received['attempt']==0
        assert req('/api/agent/videos/'+received['id']+'/file/result-1',headers=auth)[1]==agent_clip
        assert req('/api/videos/'+received['id']+'/file/result-1',cookie=ck)[1]==agent_clip
        assert req(agent_import,agent_clip,headers=ah)[0]==403
        assert next(x for x in api('/api/videos')['items'] if x['id']==b['id'])==b
        # Replacement can mutate only an exact accepted job/revision and one approved file.
        a=next(x for x in api('/api/videos')['items'] if x['id']==a['id'])
        original=a.copy();before={x['id']:x for x in api('/api/videos')['items'] if x['id']!=a['id']}
        catalog=api('/api/items');replacement=MP4+b'approved current V3';rh=hashlib.sha256(replacement).hexdigest()
        rep='/api/agent/videos/'+a['id']+'/replace-accepted';owner_rep='/api/videos/'+a['id']+'/replace-accepted'
        hdr=dict(auth,**{'X-Mi-Revision':str(a['revision']),'X-Mi-Content-SHA256':rh,'Content-Type':'video/mp4'})
        assert req(rep,replacement,headers={k:v for k,v in hdr.items() if k!='Authorization'})[0]==401
        assert req(owner_rep,replacement,headers=hdr)[0]==401
        assert req(owner_rep,replacement,cookie=ck,headers=dict(hdr,Origin='https://evil.example'))[0]==403
        assert req(owner_rep,replacement,cookie=ck,headers=dict(hdr,**{'X-Mi-Revision':str(a['revision']-1)}))[0]==409
        assert req(owner_rep,replacement[:-1]+b'x',cookie=ck,headers=hdr)[0]==403
        assert req('/api/videos/'+b['id']+'/replace-accepted',replacement,cookie=ck,headers=hdr)[0]==409
        assert req('/api/agent/videos/'+a['id']+'/upload/result',replacement,headers=hdr)[0]==409
        assert req(rep,replacement,headers=hdr)[0]==403
        with sqlite3.connect(env['MI_DB']) as c:
            c.execute('INSERT INTO mi_video_replace_grants VALUES(?,?,?,?,?,NULL)',(a['id'],a['revision'],rh,len(replacement),int(time.time())-1))
        assert req(rep,replacement,headers=hdr)[0]==403
        with sqlite3.connect(env['MI_DB']) as c:
            c.execute('UPDATE mi_video_replace_grants SET expires=? WHERE job_id=?',(int(time.time())+600,a['id']))
            c.execute('INSERT INTO mi_video_replace_grants VALUES(?,?,?,?,?,NULL)',(a['id'],a['revision']-1,rh,len(replacement),int(time.time())+600))
            c.execute('INSERT INTO mi_video_replace_grants VALUES(?,?,?,?,?,NULL)',(received['id'],received['revision'],rh,len(replacement),int(time.time())+600))
        assert req(rep,replacement,headers=dict(hdr,**{'X-Mi-Revision':str(a['revision']-1)}))[0]==409
        assert req('/api/agent/videos/'+b['id']+'/replace-accepted',replacement,headers=hdr)[0]==403
        assert req('/api/agent/videos/'+received['id']+'/replace-accepted',replacement,headers=dict(hdr,**{'X-Mi-Revision':str(received['revision'])}))[0]==409
        assert req(rep,replacement+b'x',headers=hdr)[0]==403
        assert req(rep,replacement[:-1]+b'x',headers=hdr)[0]==403
        assert req(rep,replacement,headers=dict(hdr,**{'X-Mi-Content-SHA256':'0'*64}))[0]==403
        # Two exact requests (response-loss retry or race) consume one grant and add one version.
        with concurrent.futures.ThreadPoolExecutor(2) as e:
            responses=list(e.map(lambda _:req(rep,replacement,headers=hdr),range(2)))
        assert [x[0] for x in responses]==[200,200],responses
        a=json.loads(responses[0][1])['item'];assert a==json.loads(responses[1][1])['item'];assert a['status']=='accepted' and a['attempt']==original['attempt'] and a['revision']==original['revision']+1
        assert a['currentResultVersion']==3 and a['results'][:-1]==original['results'] and a['source']==original['source'] and a['reference']==original['reference'] and a['providerRef']==original['providerRef']
        assert a['history'][:-1]==original['history'] and a['results'][-1]['sha256']==rh and a['results'][-1]['replacement'] is True
        for n in (1,2):assert req('/api/videos/'+a['id']+'/file/result-'+str(n),cookie=ck)[1]==MP4
        assert req('/api/videos/'+a['id']+'/file/source',cookie=ck)[1]==MP4
        assert req('/api/agent/videos/'+a['id']+'/file/result-3',headers=auth)[1]==replacement
        assert req('/api/videos/'+a['id']+'/file/result-3',cookie=ck)[1]==replacement
        assert req(rep,replacement[:-1]+b'x',headers=hdr)[0]==403
        assert req(rep,replacement,headers=dict(hdr,**{'X-Mi-Revision':str(a['revision'])}))[0]==403
        with sqlite3.connect(env['MI_DB']) as c:
            assert c.execute('SELECT consumed_version FROM mi_video_replace_grants WHERE job_id=? AND revision=? AND digest=?',(a['id'],original['revision'],rh)).fetchone()==(3,)
            assert c.execute('SELECT consumed_version FROM mi_video_replace_grants WHERE job_id=? AND revision=? AND digest=?',(a['id'],original['revision']-1,rh)).fetchone()==(None,)
        p.terminate();p.wait();p=start()
        assert next(x for x in api('/api/videos')['items'] if x['id']==a['id'])==a
        assert json.loads(req(rep,replacement,headers=hdr)[1])['item']==a
        assert {x['id']:x for x in api('/api/videos')['items'] if x['id']!=a['id']}==before
        assert api('/api/items')==catalog
        print('ACCEPTED GRANTED REPLACEMENT PASS: exact job/revision/hash/size/expiry, worker cannot bypass grant, stale/mismatched requests denied, concurrent idempotent replay, preserved prior files/source/provider/attempt and all unrelated jobs/catalog, durable restart')
        # The authenticated owner can explicitly select a replacement without creating a worker grant.
        prior=a.copy();new_clip=MP4+b'owner selected current V4';new_hash=hashlib.sha256(new_clip).hexdigest()
        owner_headers={'X-Mi-Revision':str(a['revision']),'X-Mi-Content-SHA256':new_hash,'Content-Type':'video/mp4'}
        assert req(rep,new_clip,headers=dict(auth,**owner_headers))[0]==403
        with concurrent.futures.ThreadPoolExecutor(2) as e:
            owner_res=list(e.map(lambda _:req(owner_rep,new_clip,cookie=ck,headers=owner_headers),range(2)))
        assert [x[0] for x in owner_res]==[200,200],owner_res
        a=json.loads(owner_res[0][1])['item'];assert a==json.loads(owner_res[1][1])['item'] and a['revision']==prior['revision']+1
        assert a['status']=='accepted' and a['currentResultVersion']==4 and a['attempt']==prior['attempt'] and a['results'][:-1]==prior['results'] and a['source']==prior['source'] and a['providerRef']==prior['providerRef']
        assert req(owner_rep,new_clip,cookie=ck,headers=owner_headers)[0]==200
        assert req(rep,replacement,headers=hdr)[0]==409  # consumed worker approval cannot replace new current owner choice
        assert req(owner_rep,new_clip[:-1]+b'x',cookie=ck,headers=owner_headers)[0]==403
        assert req('/api/videos/'+a['id']+'/file/result-4',cookie=ck)[1]==new_clip
        assert req('/api/videos/'+a['id']+'/file/result-3',cookie=ck)[1]==replacement
        for n in (1,2):assert req('/api/videos/'+a['id']+'/file/result-'+str(n),cookie=ck)[1]==MP4
        assert req('/api/videos/'+a['id']+'/file/source',cookie=ck)[1]==MP4
        assert {x['id']:x for x in api('/api/videos')['items'] if x['id']!=a['id']}==before and api('/api/items')==catalog
        with sqlite3.connect(env['MI_DB']) as c:assert c.execute('SELECT 1 FROM mi_video_replace_grants WHERE digest=?',(new_hash,)).fetchone() is None
        print('ACCEPTED OWNER REPLACEMENT PASS: authenticated explicit upload, CSRF/stale/hash/active-state denial, no grant issuance, exact idempotent replay, original and all prior versions downloadable, consumed older grant cannot supersede it')
        # New user notes remain optional, legacy default is derived read-only, explicit text is preserved.
        from video_jobs import LEGACY_DEFAULT_PROMPT
        no_notes=create('仅标题原片');assert no_notes['prompt']=='' and no_notes['creativeNotes']=='' and no_notes['promptOrigin']=='none'
        explicit=api('/api/videos/create',{'title':'真实备注','prompt':LEGACY_DEFAULT_PROMPT})['item']
        assert explicit['creativeNotes']==LEGACY_DEFAULT_PROMPT and explicit['promptOrigin']=='user'
        distinct=api('/api/videos/create',{'title':'不同备注','prompt':'只调整台词'})['item'];assert distinct['creativeNotes']=='只调整台词'
        legacy=create('旧系统默认')
        with sqlite3.connect(env['MI_DB']) as c:
            data=json.loads(c.execute('SELECT payload FROM mi_video_jobs WHERE id=?',(legacy['id'],)).fetchone()[0]);data.pop('promptOrigin');data['prompt']=LEGACY_DEFAULT_PROMPT
            old_payload=json.dumps(data,ensure_ascii=False);c.execute('UPDATE mi_video_jobs SET payload=? WHERE id=?',(old_payload,legacy['id']))
        legacy_view=next(x for x in api('/api/videos')['items'] if x['id']==legacy['id'])
        assert legacy_view['creativeNotes']=='' and legacy_view['promptOrigin']=='legacy_default' and legacy_view['prompt']==LEGACY_DEFAULT_PROMPT
        with sqlite3.connect(env['MI_DB']) as c:assert c.execute('SELECT payload FROM mi_video_jobs WHERE id=?',(legacy['id'],)).fetchone()[0]==old_payload
        # A blocked submission (no provider acknowledgement) must never release the sole slot.
        b=next(x for x in api('/api/videos')['items'] if x['id']==b['id']);assert b['status']=='submitting'
        goal=upload(no_notes,'source');goal=tr(goal,'queue')
        tr(goal,'claim',want=409)
        terminal={'attempt':b['attempt'],'providerRef':'uncertain','providerStatus':'failed','message':'not enough evidence'}
        tr(b,'provider_failed',want=409,**terminal)
        b=tr(b,'block',message='提交结果未知')
        tr(b,'provider_failed',want=409,**terminal);tr(goal,'claim',want=409)
        b=tr(b,'resume');assert b['status']=='submitting' and b['attempt']==1
        b=tr(b,'progress',message='原创策划已完成',creativePlan='原创剧情；标题候选；字幕策略')
        assert b['history'][-1]['creativePlan']=='原创剧情；标题候选；字幕策略'
        tr(b,'progress',want=409,message='未提交不能记录实际提示词',actualPrompt='未提交',promptProviderRef='unknown')
        ref='MI-'+b['id']+'-A1'
        tr(b,'submitted',want=409,providerRef=ref,actualPrompt='不匹配',promptProviderRef='wrong')
        b=tr(b,'submitted',providerRef=ref,message='确认供应商已提交',actualPrompt='  实际第一段提示词\n',creativePlan='分段方案')
        assert b['history'][-1]['actualPrompt']=='  实际第一段提示词\n' and b['history'][-1]['promptProviderRef']==ref
        b=tr(b,'progress',message='第二段',actualPrompt='实际第二段提示词',promptProviderRef=ref+'-S2')
        assert b['history'][-1]['promptProviderRef']==ref+'-S2'
        prior_length=len(b['history']);p0=b
        b=tr(b,'progress',message='第二段',actualPrompt='实际第二段提示词',promptProviderRef=ref+'-S2');assert b==p0
        b=tr(b,'progress',message='第二段',actualPrompt='更正后实际提示词',promptProviderRef=ref+'-S2');assert len(b['history'])==prior_length+1
        b=tr(b,'block',message='等待明确的终止凭据');tr(goal,'claim',want=409)
        old_b=b.copy()
        tr(b,'provider_failed',want=409,attempt=b['attempt'],providerRef='other',providerStatus='rejected',message='不匹配')
        tr(b,'provider_failed',want=409,attempt=b['attempt']+1,providerRef=ref,providerStatus='rejected',message='不匹配')
        tr(b,'provider_failed',want=400,attempt=b['attempt'],providerRef=ref,providerStatus='unknown',message='不确定')
        tr(b,'provider_failed',want=400,attempt=b['attempt'],providerRef=ref,providerStatus='rejected',message='')
        # Actual worker transition requires exact confirmed receipt, current attempt and terminal evidence.
        code,body,_=req('/api/agent/videos/'+b['id']+'/transition',{'revision':b['revision'],'action':'provider_failed','attempt':b['attempt'],'providerRef':ref,'providerStatus':'rejected','message':'供应商明确终止，未产生本轮成品'},headers=auth)
        assert code==200,(code,body);b=json.loads(body)['item'];assert b['status']=='provider_failed' and 'blockedFrom' not in b and b['attempt']==old_b['attempt']
        assert b['history'][:-1]==old_b['history'] and b['history'][-1]['providerStatus']=='rejected' and b['history'][-1]['providerRef']==ref
        assert b['source']==old_b['source'] and b['results']==old_b['results'] and b['providerRef']==old_b['providerRef']
        tr(b,'resume',want=409);assert req('/api/agent/videos/'+b['id']+'/transition',{'revision':b['revision'],'action':'retry','message':'unauthorized automatic retry'},headers=auth)[0]==409
        goal=tr(goal,'claim');goal=tr(goal,'submitted',providerRef='MI-'+goal['id']+'-A1');goal=upload(goal,'result')
        tr(goal,'provider_failed',want=409,attempt=goal['attempt'],providerRef=goal['providerRef'],providerStatus='failed',message='已有本轮成品不可释放')
        p.terminate();p.wait();p=start()
        observed=api('/api/videos')['items'];assert next(x for x in observed if x['id']==b['id'])==b and next(x for x in observed if x['id']==goal['id'])==goal
        assert req('/api/videos/'+b['id']+'/file/source',cookie=ck)[1]==MP4
        assert api('/api/items')==catalog
        print('PROVIDER TERMINAL PASS: uncertain submissions keep slot, exact receipt/attempt/terminal evidence required, no current result, retained source/history, next claim serialized, no worker retry, restart')
        print('CREATIVE NOTES AND TRACE PASS: empty default, historical default derived without writes, real user notes preserved, plans and confirmed exact submitted prompts recorded per attempt/segment, idempotent progress')
        assert api('/api/videos')['worker']['enabled']
        api('/api/videos/revoke-worker',{})
        assert req('/api/agent/videos',headers=auth)[0]==401 and not api('/api/videos')['worker']['enabled']
        assert req(rep,replacement,headers=hdr)[0]==401
        print('SCOPED WORKER PASS: private queue read, file download, notification receipt, denied owner actions and unrelated endpoints, immediate revocation')
        # Real test pattern + tone, never production media: verify compact preview and exact original.
        testfile=Path(t)/'preview-test.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','testsrc2=size=720x1280:rate=24','-f','lavfi','-i','sine=frequency=440:sample_rate=44100','-t','2','-c:v','libx264','-threads','1','-preset','ultrafast','-crf','14','-c:a','aac',str(testfile)],check=True)
        data=testfile.read_bytes()
        j=api('/api/videos/import-existing',data,headers={'Content-Type':'video/mp4','X-Mi-Title':'preview-fixture'})['item']
        key='/api/videos/'+j['id'];url=key+'/preview/result-1'
        assert req(url+'?status=1')[0]==401 and req(url)[0]==401
        for _ in range(90):
            status=api(url+'?status=1')
            if status['state']=='ready':break
            assert status['state']=='preparing',status
            time.sleep(.2)
        assert status['state']=='ready',status
        code,compact,heads=req(url,cookie=ck)
        assert code==200 and heads['Content-Type']=='video/mp4' and len(compact)<len(data)*.6
        assert compact.index(b'moov')<compact.index(b'mdat') and req(url,cookie=ck,headers={'Range':'bytes=0-31'})[:2]==(206,compact[:32])
        with urllib.request.urlopen(urllib.request.Request(BASE+url,method='HEAD',headers={'Cookie':ck}),timeout=5) as h:
            assert h.status==200 and int(h.headers['Content-Length'])==len(compact) and h.read()==b''
        assert req(key+'/file/result-1?download=1',cookie=ck)[1]==data
        out=Path(t)/'preview-out.mp4';out.write_bytes(compact)
        probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','stream=codec_name,width,height:format=duration','-of','json',str(out)]))
        assert probe['streams'][0]['codec_name']=='h264' and probe['streams'][0]['width']==360 and probe['streams'][0]['height']==640
        assert probe['streams'][1]['codec_name']=='aac' and abs(float(probe['format']['duration'])-2)<.12
        assert next(x for x in api('/api/videos')['items'] if x['id']==j['id'])==j
        assert req(url.replace('result-1','result-9')+'?status=1',cookie=ck)[0]==404
        print('PREVIEW PASS: private derived 360x640 faststart AAC/H264, Range, exact original, immutable job metadata')
        print('VIDEO QUEUE PASS: authentication, CSRF, upload, private Range download, atomic single claim, uncertain-submit block/resume, first and second attempt, bounded auto retry, saved versions, durable restart, existing catalog')
    finally:p.terminate();p.wait()
