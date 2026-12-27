import json, os, sqlite3, subprocess, tempfile, time, urllib.request, urllib.error, sys
from pathlib import Path
import analytics

def unit():
    c=sqlite3.connect(':memory:');analytics.init(c)
    c.execute('create table mi_posts(id text primary key,payload text)')
    t=int(time.time())-20
    csv='_id,标题,发布时间,曝光,观看,封面点击率,点赞,收藏,评论,分享,涨粉\nnote1,咪的标题,,1000,500,50%,5,8,0,2,-\n'
    payload=dict(csv=csv,scope='lifetime',source='skill',observed_at=t,followers=120)
    analytics.ingest(c,payload);analytics.ingest(c,payload)
    assert c.execute('select count(*) from mi_analytics_snapshots').fetchone()[0]==1
    a=analytics.overview(c,'lifetime')
    assert a['items'][0]['metrics']['ctr']==.5 and a['items'][0]['metrics']['follows'] is None
    assert a['items'][0]['metrics']['comments']==0 and a['followers']['value']==120
    analytics.ingest(c,dict(items=[dict(note_id='note1',title='咪的标题',metrics=dict(likes=10))],scope='lifetime',source='skill',observed_at=t+1))
    assert len(analytics.history(c,'note1','lifetime'))==2
    # Incomplete newer source preserves previous official fields and same-snapshot rates.
    a=analytics.overview(c,'lifetime')['items'][0]
    assert a['metrics']['impressions']==1000 and a['metrics']['likes']==10
    assert a['rates']['likes']==.01 and a['rate_provenance']['likes']['observed_at']==t
    assert a['provenance']['impressions']['observed_at']==t
    analytics.ingest(c,dict(items=[dict(note_id='life',title='生命周期',published_at=t-86400,metrics=dict(views=100,shares=6))],scope='lifetime',source='official',observed_at=t))
    life=next(x for x in analytics.overview(c,'lifetime')['items'] if x['note_id']=='life')
    assert life['lifecycle']['24']['rates']['shares']==.06 and '6' not in life['lifecycle']
    assert analytics.parse_csv('笔记ID,标题,曝光数,观看数,涨粉数\nA,标题,100,10,1\n')[0]['metrics']=={'impressions':'100','views':'10','follows':'1'}
    analytics.add_experiment(c,dict(note_id='note1',changed_at=t+2,change_summary='标题更新'))
    e=analytics.experiments(c,'note1')[0]
    assert e['before']['metrics']['likes']==10 and not e['checkpoints']
    assert analytics.overview(c,'unknown')['items']==[]
    try:analytics.ingest(c,dict(items=[dict(note_id='bad',metrics=dict(likes=-2))],observed_at=t))
    except ValueError:pass
    else:raise AssertionError('negative count accepted')
    c.execute('insert into mi_posts values(?,?)',('p1',json.dumps({'images':['/api/images/abc'],'tags':['打工']})))
    analytics.bind(c,dict(note_id='note1',post_id='p1',category='打工'))
    assert next(x for x in analytics.overview(c,'lifetime')['items'] if x['note_id']=='note1')['category']=='打工'
def http():
    root=Path(__file__).parent
    with tempfile.TemporaryDirectory() as t:
        base='http://127.0.0.1:18766';env=dict(os.environ,MI_DB=t+'/db',MI_PASSWORD='strong-test-password',PORT='18766',MI_ORIGIN=base,MI_MIN_DISK_FREE='0')
        proc=subprocess.Popen([sys.executable,str(root/'server.py')],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        def req(path,data=None,cookie=None,token=None,origin=base):
            h={}
            if data is not None:h.update({'Content-Type':'application/json','X-Mi-Request':'1','Origin':origin})
            if cookie:h['Cookie']=cookie
            if token:h['Authorization']='Bearer '+token
            try:r=urllib.request.urlopen(urllib.request.Request(base+path,data=None if data is None else json.dumps(data).encode(),headers=h),timeout=4)
            except urllib.error.HTTPError as e:r=e
            return r.code,json.loads(r.read()),r.headers
        try:
            for _ in range(60):
                try:
                    if req('/healthz')[0]==200:break
                except Exception:time.sleep(.1)
            else:raise AssertionError('server failed')
            assert req('/api/analytics/overview')[0]==401
            r=req('/api/auth/login',{'username':'mi','password':'strong-test-password','remember':True});assert r[0]==200;cookie=r[2]['Set-Cookie'].split(';')[0]
            assert req('/api/analytics/token',{},cookie,origin='https://evil.example')[0]==403
            token=req('/api/analytics/token',{},cookie)[1]['token']
            t=int(time.time())-10;data=dict(items=[dict(note_id='abc',title='小猫',metrics={'likes':4,'views':20})],observed_at=t,scope='lifetime')
            assert req('/api/agent/analytics/ingest',data)[0]==401
            assert req('/api/agent/analytics/ingest',data,token=token)[0]==200
            assert req('/api/agent/analytics/ingest',data,token=token)[0]==200
            assert req('/api/agent/analytics/history?scope=lifetime&note_id=abc',token=token)[1]['items'][0]['metrics']['likes']==4
            assert len(req('/api/analytics/history?scope=lifetime&note_id=abc',cookie=cookie)[1]['items'])==1
            assert req('/api/analytics/overview?scope=lifetime',cookie=cookie)[1]['items'][0]['title']=='小猫'
            assert req('/api/agent/analytics/bind',{},token=token)[0]==404
            assert req('/api/agent/analytics/experiments',{},token=token)[0]==404
            assert req('/api/analytics/experiments',{'note_id':'abc','changed_at':t,'change_summary':'标题更新'},cookie=cookie)[0]==200
            assert len(req('/api/analytics/experiments?note_id=abc',cookie=cookie)[1]['items'])==1
            assert req('/api/agent/reviews',token=token)[0]==401
            bad=dict(data,items=[dict(note_id='new',metrics={'likes':1}),dict(note_id='bad',metrics={'likes':-2})]);assert req('/api/agent/analytics/ingest',bad,token=token)[0]==400
            assert req('/api/analytics/overview?scope=lifetime',cookie=cookie)[1]['total_notes']==1
            assert req('/api/analytics/token',{'revoke':True},cookie)[0]==200
            assert req('/api/agent/analytics/overview',token=token)[0]==401
        finally:proc.terminate();proc.wait()
if __name__=='__main__':unit();http();print('analytics unit and HTTP tests passed')

