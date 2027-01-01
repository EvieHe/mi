"""Offline queue & file test: no real provider/credits or production data."""
import json, os, subprocess, sys, tempfile, time, urllib.request, urllib.error, concurrent.futures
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
        print('VIDEO QUEUE PASS: authentication, CSRF, upload, private Range download, atomic single claim, uncertain-submit block/resume, first and second attempt, bounded auto retry, saved versions, durable restart, existing catalog')
    finally:p.terminate();p.wait()
