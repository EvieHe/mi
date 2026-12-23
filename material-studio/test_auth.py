import subprocess, os, tempfile, time, json, urllib.request,urllib.error, http.cookies,sys,base64
from pathlib import Path
root=Path(__file__).parent
with tempfile.TemporaryDirectory() as t:
    env=dict(os.environ,MI_MIN_DISK_FREE='0',MI_DB=t+'/db.sqlite',MI_PASSWORD='oldshort',MI_USER='mi',PORT='18765',MI_ORIGIN='http://127.0.0.1:18765')
    base=env['MI_ORIGIN'];p=None
    def start():
        global p
        p=subprocess.Popen([sys.executable,str(root/'server.py')],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for i in range(50):
            try:
                if req('/healthz')[0]==200:return
            except Exception:time.sleep(.1)
        raise RuntimeError('startup failed')
    def req(path,data=None,cookie=None,origin=None,method=None):
        headers={}
        if cookie:headers['Cookie']=cookie
        if data is not None:headers.update({'Content-Type':'application/json','Origin':origin or base,'X-Mi-Request':'1'})
        request=urllib.request.Request(base+path,data=json.dumps(data).encode() if data is not None else None,headers=headers,method=method)
        try:r=urllib.request.urlopen(request,timeout=6)
        except urllib.error.HTTPError as e:r=e
        return r.code,r.read(),r.headers
    def login(password,remember=True):return req('/api/auth/login',{'username':'mi','password':password,'remember':remember})
    def ck(r):return r[2]['Set-Cookie'].split(';')[0]
    try:
        start();assert req('/')[0]==200 and b'login' in req('/')[1];assert req('/api/items')[0]==401
        assert login('bad')[0]==401
        l=login('oldshort');assert l[0]==200 and json.loads(l[1])['mustChange'];c=ck(l);assert 'Max-Age=2592000' in l[2]['Set-Cookie'];assert all(x in l[2]['Set-Cookie'] for x in ['Secure','HttpOnly','SameSite=Strict']);assert req('/api/items',cookie=c)[0]==403
        l2=login('oldshort');c2=ck(l2)
        assert req('/api/auth/change-password',{'currentPassword':'oldshort','newPassword':'newverystrongpassword'},c,origin='https://evil.example')[0]==403
        r=req('/api/auth/change-password',{'currentPassword':'oldshort','newPassword':'newverystrongpassword'},c);assert r[0]==200;c3=ck(r)
        assert req('/api/items',cookie=c2)[0]==401;assert req('/api/items',cookie=c)[0]==401
        r=req('/api/items',cookie=c3);assert r[0]==200;items=json.loads(r[1]);assert len(items)==6
        items[0]['status']='favorite';assert req('/api/items',items,c3,method='PUT')[0]==200;assert json.loads(req('/api/items',cookie=c3)[1])[0]['status']=='favorite'
        assert req('/api/items',items,c3,origin='https://evil.example',method='PUT')[0]==403
        png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jkBcAAAAASUVORK5CYII=')
        raw=urllib.request.Request(base+'/api/images',data=png,headers={'Content-Type':'image/png','Origin':base,'X-Mi-Request':'1','Cookie':c3})
        with urllib.request.urlopen(raw) as rr: image=json.loads(rr.read())['image']
        assert req(image)[0]==401 and req(image,cookie=c3)[1]==png
        items.append({'id':'screenshot-test','text':'测试截图','category':'封面灵感','cover':True,'status':'favorite','image':image})
        assert req('/api/items',items,c3,method='PUT')[0]==200
        catalog=json.loads(req('/api/catalog?cover=1&limit=5',cookie=c3)[1]);assert catalog['count']==1 and catalog['items'][0]['id']=='screenshot-test' and 'image' not in catalog['items'][0]
        assert req(catalog['items'][0]['imageRef'],cookie=c3)[1]==png
        assert req('/api/catalog')[0]==401
        assert req('/api/storage')[0]==401;stats=json.loads(req('/api/storage',cookie=c3)[1]);assert stats['diskTotal']>0 and stats['uploadedImages']==1
        items.append({'id':'screenshot-duplicate','text':'另一张截图','category':'封面灵感','cover':True,'image':image})
        assert req('/api/items',items,c3,method='PUT')[0]==200
        assert req('/api/items/delete',{'ids':['screenshot-test']},c3,origin='https://evil.example')[0]==403
        assert req('/api/items/delete',{'ids':['screenshot-test']},c3)[0]==200
        assert req(image,cookie=c3)[0]==200
        assert req('/api/items',items,c3,method='PUT')[0]==409
        assert req('/api/items/delete',{'ids':['screenshot-duplicate']},c3)[0]==200
        assert req(image,cookie=c3)[0]==404
        assert json.loads(req('/api/catalog?cover=1',cookie=c3)[1])['count']==0
        print('PASS: private storage metrics, permanent delete, shared-image preservation, orphan cleanup and stale-write rejection')
        p.terminate();p.wait();start();assert req('/api/items',cookie=c3)[0]==200
        assert login('oldshort')[0]==401;assert login('newverystrongpassword')[0]==200
        assert req('/api/auth/logout',{},c3)[0]==200;assert req('/api/items',cookie=c3)[0]==401
        print('PASS: migration, password change, cookie attributes, session revocation, persistent login and data save, origin rejection and logout')
    finally:
        if p and p.poll() is None:p.terminate();p.wait()
