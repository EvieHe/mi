import subprocess, os, tempfile, time, json, urllib.request,urllib.error, http.cookies,sys,base64,io,zipfile,sqlite3,hashlib,secrets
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
        assert req('/api/items/trash')[0]==401
        recycled=json.loads(req('/api/items/trash',cookie=c3)[1])['items'];assert len(recycled)==1 and recycled[0]['id']=='screenshot-test' and recycled[0]['cover'] is True
        assert req('/api/items',items,c3,method='PUT')[0]==409
        assert req('/api/items/restore',{'ids':['screenshot-test']},c3)[0]==200
        restored=json.loads(req('/api/items',cookie=c3)[1]);assert any(i['id']=='screenshot-test' and i['cover'] and i['status']=='favorite' for i in restored)
        assert req('/api/items/delete',{'ids':['screenshot-test','screenshot-duplicate']},c3)[0]==200
        assert req(image,cookie=c3)[0]==200
        assert req('/api/items/purge',{'ids':['screenshot-test']},c3)[0]==200 and req(image,cookie=c3)[0]==200
        assert req('/api/items/purge',{'ids':['screenshot-duplicate']},c3)[0]==200 and req(image,cookie=c3)[0]==404
        assert json.loads(req('/api/catalog?cover=1',cookie=c3)[1])['count']==0
        print('PASS: recycle bin, original metadata restore, shared-image preservation, permanent purge and stale-write rejection')
        # Browser-created post and image-group ZIP.
        raw=urllib.request.Request(base+'/api/images',data=png,headers={'Content-Type':'image/png','Origin':base,'X-Mi-Request':'1','Cookie':c3})
        with urllib.request.urlopen(raw) as rr: image=json.loads(rr.read())['image']
        r=req('/api/posts',{'title':'测试帖子','body':'原创正文','tags':['咪','素材'],'images':[image,image]},c3);assert r[0]==201;post=json.loads(r[1])['item']
        assert req('/api/posts')[0]==401 and req('/api/posts/'+post['id']+'/download')[0]==401
        archive=req('/api/posts/'+post['id']+'/download',cookie=c3);assert archive[0]==200
        with zipfile.ZipFile(io.BytesIO(archive[1])) as z:
            assert z.namelist()==['01.png','02.png','caption.txt'] and z.read('01.png')==png and '原创正文' in z.read('caption.txt').decode()
        remaining=json.loads(req('/api/items',cookie=c3)[1]);remaining.append({'id':'same-post-image','text':'共享图','image':image})
        assert req('/api/items',remaining,c3,method='PUT')[0]==200
        assert req('/api/items/delete',{'ids':['same-post-image']},c3)[0]==200 and req(image,cookie=c3)[0]==200
        assert req('/api/posts/delete',{'id':post['id']},c3)[0]==200 and req(image,cookie=c3)[0]==200
        assert req('/api/items/purge',{'ids':['same-post-image']},c3)[0]==200 and req(image,cookie=c3)[0]==404
        # A single-use scoped agent ZIP ingest, authorized outside the app by the server owner.
        token=secrets.token_urlsafe(32)
        with sqlite3.connect(env['MI_DB']) as c:c.execute('INSERT INTO mi_ingest_tokens VALUES (?,?)',(hashlib.sha256(token.encode()).hexdigest(),int(time.time())+900))
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as z:
            z.writestr('post.json',json.dumps({'title':'自动上传测试','body':'成品正文','tags':['测试'],'images':['01.png']}));z.writestr('01.png',png)
        def agent(t):
            r=urllib.request.Request(base+'/api/agent/posts',data=buf.getvalue(),headers={'Authorization':'Bearer '+t,'Content-Type':'application/zip'})
            try:resp=urllib.request.urlopen(r,timeout=10)
            except urllib.error.HTTPError as e:resp=e
            return resp.code,json.loads(resp.read())
        assert agent('bad')[0]==401
        code,record=agent(token);assert code==201 and record['count']==1
        assert agent(token)[0]==401
        assert any(i['id']==record['id'] for i in json.loads(req('/api/posts',cookie=c3)[1])['items'])
        assert req('/api/posts/delete',{'id':record['id']},c3)[0]==200
        print('PASS: grouped posts, authenticated ZIP download, shared-image cleanup and one-time agent ingest')

        # Review table: explicit decisions, final snapshot, auth and concurrent edits.
        import uuid
        draft={'id':str(uuid.uuid4()),'revision':0,'title':'审核测试','body':'正文','tags':'#咪','rows':[{'text':'保留此条','status':'pending','visual':'叉腰','source':'参考素材'},{'text':'舍弃此条','status':'discard'}]}
        assert req('/api/reviews')[0]==401
        assert req('/api/reviews',draft)[0]==401
        assert req('/api/reviews',draft,c3,origin='https://evil.example')[0]==403
        r=req('/api/reviews',draft,c3);assert r[0]==200
        saved=json.loads(r[1])['item'];assert saved['revision']==1 and saved['status']=='draft'
        assert req('/api/reviews',draft,c3)[0]==409
        assert saved['rows'][0]['status']=='adopt' and saved['rows'][1]['status']=='discard'
        saved['submit']=True;assert req('/api/reviews',dict(saved,rows=[{'text':'','status':'pending'}]),c3)[0]==400
        assert req('/api/reviews',dict(saved,rows=[{'text':'不留','status':'discard'}]),c3)[0]==400
        saved['rows'][0]['status']='adopt';saved['rows'][0]['text']='修改后保留';saved['titleOptions']=['原题','候选标题'];saved['bodyOptions']=['正文候选'];saved['title']='用户自定义标题'
        r=req('/api/reviews',saved,c3);assert r[0]==200
        final=json.loads(r[1])['item'];assert final['status']=='submitted' and final['revision']==2 and len(final['final']['rows'])==1 and final['final']['rows'][0]['text']=='修改后保留'
        p.terminate();p.wait();start();assert req('/api/items',cookie=c3)[0]==200
        assert json.loads(req('/api/reviews',cookie=c3)[1])['items'][0]==final
        assert final['titleOptions']==['原题','候选标题'] and final['bodyOptions']==['正文候选']
        assert final['final']['title']=='用户自定义标题' and 'titleOptions' not in final['final'] and 'bodyOptions' not in final['final']
        assert final['final']['coverIndex']==0 and final['final']['coverSourceIndex']==0
        cov={'id':str(uuid.uuid4()),'title':'首图测试','rows':[{'text':'第一条','status':'pending'},{'text':'弃用','status':'discard'},{'text':'指定首图','status':'pending'}],'coverIndex':2,'approvalNotes':'首图表情夸张，正文不要说教'}
        assert req('/api/reviews',dict(cov,coverIndex=1),c3)[0]==400
        cv=json.loads(req('/api/reviews',cov,c3)[1])['item']
        assert cv['coverIndex']==2 and cv['approvalNotes']==cov['approvalNotes']
        cv['rows'][0]['status']='pending';cv['rows'][2]['status']='pending'
        cv=json.loads(req('/api/reviews',dict(cv,submit=True),c3)[1])['item']
        assert [r['text'] for r in cv['final']['rows']]==['指定首图','第一条']
        assert cv['final']['coverSourceIndex']==2 and cv['final']['approvalNotes']==cov['approvalNotes']
        # Scoped direct agent API: batch creation, all-or-nothing conflict, image linkage and review preservation.
        def ar(path,data=None,token=None):
            headers={'Authorization':'Bearer '+(token or 'x'*43)}
            if data is not None:headers['Content-Type']='application/json'
            try:r=urllib.request.urlopen(urllib.request.Request(base+path,headers=headers,data=json.dumps(data).encode() if data is not None else None),timeout=6)
            except urllib.error.HTTPError as e:r=e
            return r.code,r.read()
        assert ar('/api/agent/reviews')[0]==401
        assert req('/api/review-token',{},c3,origin='https://evil.example')[0]==403
        token=json.loads(req('/api/review-token',{},c3)[1])['token']
        readback=next(x for x in json.loads(ar('/api/agent/reviews',token=token)[1])['items'] if x['id']==cv['id'])
        assert readback['final']==cv['final']
        assert ar('/api/agent/reviews',{'items':[{'id':str(uuid.uuid4()),'title':'不可代理审批','rows':[{'text':'候选'}],'approvalNotes':'冒充用户'}]},token)[0]==409
        assert ar('/api/agent/catalog',token=token)[0]==200
        cat=json.loads(ar('/api/agent/catalog',token=token)[1])['items']; ref=next(x for x in cat if x['hasImage'])
        assert ar(ref['imageRef'],token=token)[0]==200
        assert ar('/api/items',token=token)[0]==401
        a={'id':str(uuid.uuid4()),'title':'agent 1','rows':[{'text':'reference','materialId':ref['id']}]}
        b={'id':str(uuid.uuid4()),'title':'agent 2','rows':[{'text':'upload','imageUpload':{'mime':'image/png','base64':base64.b64encode(png).decode()}}]}
        result=ar('/api/agent/reviews',{'items':[a,b]},token);assert result[0]==200,result
        aa,bb=json.loads(result[1])['items']
        assert aa['rows'][0]['image'].startswith('/api/images/') and aa['rows'][0]['materialId']==ref['id']
        assert next(i for i in json.loads(req('/api/items',cookie=c3)[1]) if i['id']==ref['id']).get('status')!='adopted'
        assert ar('/api/agent/reviews/image/'+bb['rows'][0]['image'].rsplit('/',1)[1],token=token)[1]==png
        assert req(aa['rows'][0]['image'],cookie=c3)[0]==200
        cnew={'id':str(uuid.uuid4()),'title':'rollback','rows':[{'text':'x'}]}
        assert ar('/api/agent/reviews',{'items':[cnew,a]},token)[0]==409
        assert cnew['id'] not in [x['id'] for x in json.loads(ar('/api/agent/reviews',token=token)[1])['items']]
        aa['coverIndex']=0;aa['approvalNotes']='保留炸毛感'
        aa=json.loads(req('/api/reviews',aa,c3)[1])['item']
        assert ar('/api/agent/reviews',{'items':[dict(aa,coverIndex=None,approvalNotes='',rows=[dict(aa['rows'][0],status='pending')])]},token)[0]==409
        aa['rows'][0]['status']='adopt'
        aa=json.loads(req('/api/reviews',aa,c3)[1])['item']
        assert ar('/api/agent/reviews',{'items':[aa]},token)[0]==400
        patch={'id':aa['id'],'revision':aa['revision'],'rows':[{'index':0,'image':bb['rows'][0]['image']}]}
        updated=json.loads(ar('/api/agent/reviews/images',{'items':[patch]},token)[1])['items'][0]
        assert updated['rows'][0]['status']=='adopt' and updated['rows'][0]['image']==bb['rows'][0]['image']
        assert ar('/api/agent/reviews/images',{'items':[patch]},token)[0]==409
        # Agent may supplement choices even after human row review; selected text and final state stay unchanged.
        assert ar('/api/agent/reviews/options',{'items':[]})[0]==401
        options={'id':updated['id'],'revision':updated['revision'],'titleOptions':['备选A','备选A','备选B'],'bodyOptions':['正文候选1']}
        status,raw=ar('/api/agent/reviews/options',{'items':[options]},token);assert status==200,(status,raw)
        newer=json.loads(raw)['items'][0]
        assert newer['titleOptions']==['备选A','备选B'] and newer['bodyOptions']==['正文候选1']
        assert newer['coverIndex']==0 and newer['approvalNotes']=='保留炸毛感'
        assert newer['title']==updated['title'] and newer['body']==updated['body'] and newer['rows']==updated['rows']
        assert ar('/api/agent/reviews/options',{'items':[options]},token)[0]==409
        invalid=dict(options,revision=newer['revision'],title='覆盖标题')
        assert ar('/api/agent/reviews/options',{'items':[invalid]},token)[0]==400
        invalid=dict(options,revision=newer['revision'],titleOptions=['x'*301])
        assert ar('/api/agent/reviews/options',{'items':[invalid]},token)[0]==400
        append=dict(options,revision=newer['revision'],titleOptions=['备选B','备选C'])
        updated=json.loads(ar('/api/agent/reviews/options',{'items':[append]},token)[1])['items'][0]
        assert updated['titleOptions']==['备选A','备选B','备选C']
        assert ar('/api/agent/reviews/options',{'items':[{'id':final['id'],'revision':final['revision'],'titleOptions':['不允许修改']}]},token)[0]==409
        print('PASS: review copy options, append-only Agent patches, user selection preservation and submitted protection')
        updated['submit']=True
        assert ar('/api/agent/reviews',{'items':[updated]},token)[0]==409
        # Human submission promotes linked rows, never discarded rows; generation state is not downgraded.
        catalog_before=json.loads(req('/api/items',cookie=c3)[1])
        other=[i for i in catalog_before if i['id']!=ref['id']]
        discarded,generated,legacy=other[:3]
        assert req('/api/items/mark',{'id':generated['id'],'status':'done'},c3)[0]==200
        updated['rows'] += [{'text':'弃用','status':'discard','materialId':discarded['id']},{'text':'已生成','status':'adopt','materialId':generated['id']}]
        approved=json.loads(req('/api/reviews',updated,c3)[1])['item']
        assert approved['status']=='submitted' and approved['final']['rows'][0]['materialId']==ref['id']
        state={i['id']:i.get('status') for i in json.loads(req('/api/items',cookie=c3)[1])}
        assert state[ref['id']]=='adopted' and state[generated['id']]=='done' and state[discarded['id']]==discarded.get('status')
        assert json.loads(ar('/api/agent/catalog?status=adopted',token=token)[1])['count']>=1
        # Simulate a legacy approved review where materialId was stripped by the old server.
        oldreview={'id':str(uuid.uuid4()),'title':'历史审核','rows':[{'text':'旧稿已采用','materialId':legacy['id']}]}
        oldreview=json.loads(req('/api/reviews',dict(oldreview,submit=True),c3)[1])['item']
        with sqlite3.connect(env['MI_DB']) as conn:
            for r in oldreview['rows']+oldreview['final']['rows']:r.pop('materialId',None)
            conn.execute('UPDATE mi_reviews SET payload=? WHERE id=?',(json.dumps(oldreview),oldreview['id']))
            raw=json.loads(conn.execute('SELECT payload FROM storage WHERE id=1').fetchone()[0])
            next(i for i in raw if i['id']==legacy['id'])['status']='pending'
            conn.execute('UPDATE storage SET payload=? WHERE id=1',(json.dumps(raw),))
        p.terminate();p.wait();start()
        assert next(i for i in json.loads(req('/api/items',cookie=c3)[1]) if i['id']==legacy['id'])['status']=='adopted'
        print('PASS: approved material status, discarded preservation, generated protection and legacy backfill')
        assert req('/api/review-token',{'revoke':True},c3)[0]==200
        assert ar('/api/agent/reviews',token=token)[0]==401
        print('PASS: scoped agent batch reads/writes, library original, inline thumbnail, atomic rollback, image patch, decision protection, token revocation')
        # Legacy inline images must be read on demand, without changing stored bytes.
        original=json.loads(req('/api/items',cookie=c3)[1])
        legacy={'id':'legacy-inline','text':'legacy screenshot','image':'data:image/png;base64,'+base64.b64encode(png).decode()}
        assert req('/api/items',original+[legacy],c3,method='PUT')[0]==200
        compact=json.loads(req('/api/items?compact=1',cookie=c3)[1]);ref=compact[-1]['image']
        assert ref.startswith('/api/legacy-image/') and len(ref)<160 and req(ref)[0]==401
        assert req(ref,cookie=c3)[1]==png
        compact[-1]['notes']='edited'
        assert req('/api/items',compact,c3,method='PUT')[0]==200
        assert json.loads(req('/api/items',cookie=c3)[1])[-1]['image']==legacy['image']
        bad=json.loads(req('/api/items?compact=1',cookie=c3)[1])
        bad[-1]['image']=ref.replace(ref.split('/')[3],'0'*64)
        assert req('/api/items',bad,c3,method='PUT')[0]==409
        assert req('/api/items/delete',{'ids':['legacy-inline'],'compactData':True},c3)[0]==200
        assert req(ref,cookie=c3)[1]==png
        trs=json.loads(req('/api/items/trash?compact=1',cookie=c3)[1])['items']
        assert next(i for i in trs if i['id']=='legacy-inline')['image']==ref
        assert req('/api/items/restore',{'ids':['legacy-inline'],'compactData':True},c3)[0]==200
        assert req(ref,cookie=c3)[1]==png
        assert req('/api/items',original,c3,method='PUT')[0]==200
        print('PASS: compact catalog, authenticated legacy image on demand, original image bytes preserved, stale refs rejected')
        from PIL import Image
        large=io.BytesIO();Image.new('RGB',(1500,1100),'#bd8a62').save(large,format='PNG');full=large.getvalue()
        raw=urllib.request.Request(base+'/api/images',data=full,headers={'Content-Type':'image/png','Origin':base,'X-Mi-Request':'1','Cookie':c3})
        with urllib.request.urlopen(raw) as rr:large_ref=json.loads(rr.read())['image']
        assert req(large_ref+'?thumb=1')[0]==401
        result=req(large_ref+'?thumb=1',cookie=c3)
        assert result[0]==200 and result[2]['Content-Type']=='image/webp'
        preview=result[1]
        assert max(Image.open(io.BytesIO(preview)).size)==420 and len(preview)<len(full)
        assert req(large_ref+'?thumb=1',cookie=c3)[1]==preview
        assert req(large_ref,cookie=c3)[1]==full
        with sqlite3.connect(env['MI_DB']) as conn:assert conn.execute('SELECT count(*) FROM mi_thumbnails WHERE id=?',(large_ref.rsplit('/',1)[1],)).fetchone()[0]==1
        print('PASS: authenticated 420px thumbnail, cache reuse and byte-exact original')

        print('PASS: authenticated review drafts, validation, revision conflicts, edited final snapshot, and restart persistence')
        assert login('oldshort')[0]==401;assert login('newverystrongpassword')[0]==200
        assert req('/api/auth/logout',{},c3)[0]==200;assert req('/api/items',cookie=c3)[0]==401
        print('PASS: migration, password change, cookie attributes, session revocation, persistent login and data save, origin rejection and logout')
    finally:
        if p and p.poll() is None:p.terminate();p.wait()

