"""Read-only creator data import and historical snapshots (no platform login)."""
import csv, io, json, re, time, math
from datetime import datetime, timezone, timedelta

METRICS = ('impressions','views','likes','saves','comments','shares','follows','ctr','avg_view_seconds','danmaku')
ALIASES = {'曝光':'impressions','曝光量':'impressions','展现量':'impressions','观看':'views','观看量':'views','阅读量':'views','点赞':'likes','点赞量':'likes','收藏':'saves','收藏量':'saves','评论':'comments','评论量':'comments','分享':'shares','分享量':'shares','涨粉':'follows','涨粉数':'follows','封面点击率':'ctr','人均观看时长':'avg_view_seconds','弹幕':'danmaku'}
# Accept official CSV column variants without changing the Skill schema.
ALIASES.update({'曝光数':'impressions','观看数':'views','点赞数':'likes','收藏数':'saves','评论数':'comments','分享数':'shares','笔记涨粉':'follows','平均观看时长':'avg_view_seconds','点击率':'ctr'})
SCOPES = ('lifetime','7d','30d','unknown')
TZ = timezone(timedelta(hours=8))
def init(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS mi_analytics_tokens(token_hash TEXT PRIMARY KEY, expires INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS mi_analytics_notes(note_id TEXT PRIMARY KEY, title TEXT NOT NULL, published_at INTEGER, post_id TEXT, category TEXT NOT NULL DEFAULT '', updated_at INTEGER NOT NULL);
    CREATE UNIQUE INDEX IF NOT EXISTS mi_analytics_post_binding ON mi_analytics_notes(post_id) WHERE post_id IS NOT NULL;
    CREATE TABLE IF NOT EXISTS mi_analytics_snapshots(note_id TEXT NOT NULL, observed_at INTEGER NOT NULL, scope TEXT NOT NULL, source TEXT NOT NULL, metrics TEXT NOT NULL, PRIMARY KEY(note_id,observed_at,scope,source));
    CREATE INDEX IF NOT EXISTS mi_analytics_recent ON mi_analytics_snapshots(note_id,scope,observed_at DESC);
    CREATE TABLE IF NOT EXISTS mi_analytics_account(observed_at INTEGER PRIMARY KEY, followers INTEGER NOT NULL, source TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS mi_analytics_experiments(id INTEGER PRIMARY KEY, note_id TEXT NOT NULL, changed_at INTEGER NOT NULL, change_summary TEXT NOT NULL, before_metrics TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS mi_analytics_experiments_note ON mi_analytics_experiments(note_id,changed_at);
    CREATE TABLE IF NOT EXISTS mi_analytics_runs(id INTEGER PRIMARY KEY, received_at INTEGER NOT NULL, observed_at INTEGER NOT NULL, source TEXT NOT NULL, note_count INTEGER NOT NULL, scope TEXT NOT NULL);
    """)
def timestamp(v, default=None):
    if v is None or v in ('','-','--','—'):return default
    if isinstance(v,bool):raise ValueError('时间格式不正确')
    if isinstance(v,(int,float)) or (isinstance(v,str) and v.isdigit()):
        n=int(v)
        if n>10**12:n//=1000
    elif isinstance(v,str):
        s=v.strip().replace('/','-').replace('年','-').replace('月','-').replace('日','')
        try:
            dt=datetime.fromisoformat(s.replace('Z','+00:00'));n=int((dt if dt.tzinfo else dt.replace(tzinfo=TZ)).timestamp())
        except ValueError:raise ValueError('时间格式不正确: '+s[:60])
    else:raise ValueError('时间格式不正确')
    if not 946684800<=n<=int(time.time())+86400:raise ValueError('时间超出合理范围')
    return n
def number(v,key):
    if v is None or v in ('','-','--','—','N/A',-1,'-1'):return None
    if isinstance(v,bool):raise ValueError(key+' 格式不正确')
    if isinstance(v,str):
        v=v.strip().replace(',','').replace('，','')
        if key=='ctr' and v.endswith('%'):v=float(v[:-1])/100
        elif key=='avg_view_seconds' and (v.endswith('s') or v.endswith('秒')):v=v[:-1]
    n=float(v)
    if not math.isfinite(n) or n<0 or n>1e12:raise ValueError(key+' 数值不正确')
    if key=='ctr':
        if n>1:raise ValueError('ctr 请用 0—1 小数或百分号')
        return n
    if key=='avg_view_seconds':return n
    if not n.is_integer():raise ValueError(key+' 必须是整数')
    return int(n)
def text(v,limit):
    if not isinstance(v,str) or len(v)>limit:raise ValueError('文本格式或长度不正确')
    return v.strip()
def parse_csv(s):
    reader=csv.DictReader(io.StringIO(s.lstrip('\ufeff')))
    if not reader.fieldnames or not ({'_id','note_id','笔记ID','笔记id'} & set(reader.fieldnames)):raise ValueError('CSV 必须包含笔记 ID（如 Skill 的 _id 列）')
    out=[]
    for row in reader:
        if not any(row.values()):continue
        if len(out)>=1000:raise ValueError('每批最多1000篇')
        out.append({'note_id':row.get('_id') or row.get('note_id') or row.get('笔记ID') or row.get('笔记id'),'title':row.get('标题') or row.get('笔记标题') or row.get('title') or '', 'published_at':row.get('发布时间') or row.get('笔记首发时间') or row.get('published_at'), 'metrics':{ALIASES.get(k,k):v for k,v in row.items() if k in ALIASES or k in METRICS}})
    return out
def ingest(c,data):
    if not isinstance(data,dict):raise ValueError('上报格式错误')
    observed=timestamp(data.get('observed_at'))
    if observed is None:raise ValueError('必须提供数据采集时间')
    scope=data.get('scope','unknown')
    if scope not in SCOPES:raise ValueError('统计口径错误')
    source=text(data.get('source','agent'),60)
    if not source:raise ValueError('必须标记数据来源')
    rows=parse_csv(data['csv']) if isinstance(data.get('csv'),str) else data.get('items',[])
    if not isinstance(rows,list) or len(rows)>1000 or (not rows and data.get('followers') is None):raise ValueError('每批最多1000篇；至少提供一篇笔记或账号粉丝数')
    now=int(time.time());seen=set()
    for row in rows:
        if not isinstance(row,dict):raise ValueError('笔记格式错误')
        # Native ID is required; no guesses based on title.
        nid=row.get('note_id') or row.get('_id')
        if not isinstance(nid,str) or not re.fullmatch('[A-Za-z0-9_-]{1,128}',nid) or nid in seen:raise ValueError('笔记 ID 无效或本批重复')
        seen.add(nid)
        old=c.execute('SELECT title,published_at,post_id,category FROM mi_analytics_notes WHERE note_id=?',(nid,)).fetchone()
        title=text(row.get('title') or (old[0] if old else nid),500)
        published=timestamp(row.get('published_at'),old[1] if old else None)
        if published and published>observed:raise ValueError('发布时间晚于采集时间')
        if not isinstance(row.get('metrics'),dict):raise ValueError('缺少 metrics')
        m={k:number(v,k) for k,v in row['metrics'].items() if k in METRICS}
        if not any(v is not None for v in m.values()):raise ValueError('必须提供至少一个有效指标：'+nid)
        # Partial retries preserve previously known values from the same observation.
        prev=c.execute('SELECT metrics FROM mi_analytics_snapshots WHERE note_id=? AND observed_at=? AND scope=? AND source=?',(nid,observed,scope,source)).fetchone()
        combined=json.loads(prev[0]) if prev else {}
        combined.update({k:v for k,v in m.items() if v is not None or k not in combined})
        c.execute('INSERT INTO mi_analytics_notes(note_id,title,published_at,updated_at) VALUES(?,?,?,?) ON CONFLICT(note_id) DO UPDATE SET title=CASE WHEN excluded.updated_at>=updated_at THEN excluded.title ELSE title END,published_at=COALESCE(excluded.published_at,published_at),updated_at=max(updated_at,excluded.updated_at)',(nid,title,published,observed))
        c.execute('INSERT OR REPLACE INTO mi_analytics_snapshots VALUES(?,?,?,?,?)',(nid,observed,scope,source,json.dumps(combined)))
    followers=number(data.get('followers'),'followers')
    if followers is not None:c.execute('INSERT OR REPLACE INTO mi_analytics_account VALUES(?,?,?)',(observed,followers,source))
    c.execute('INSERT INTO mi_analytics_runs(received_at,observed_at,source,note_count,scope) VALUES(?,?,?,?,?)',(now,observed,source,len(rows),scope))
    return {'count':len(rows),'observed_at':observed,'scope':scope}
def bind(c,data):
    nid=data.get('note_id');pid=data.get('post_id')
    if not isinstance(nid,str) or not c.execute('SELECT 1 FROM mi_analytics_notes WHERE note_id=?',(nid,)).fetchone():raise ValueError('找不到笔记')
    if pid is not None and (not isinstance(pid,str) or not c.execute('SELECT 1 FROM mi_posts WHERE id=?',(pid,)).fetchone()):raise ValueError('找不到工作台成品')
    if pid and c.execute('SELECT 1 FROM mi_analytics_notes WHERE post_id=? AND note_id<>?',(pid,nid)).fetchone():raise ValueError('该成品已经绑定其他笔记')
    category=text(data.get('category',''),80)
    c.execute('UPDATE mi_analytics_notes SET post_id=?,category=? WHERE note_id=?',(pid,category,nid))
def overview(c,scope):
    if scope not in SCOPES:raise ValueError('统计口径错误')
    notes=[]
    posts={id:json.loads(raw) for id,raw in c.execute('SELECT id,payload FROM mi_posts')}
    query="""SELECT n.note_id,n.title,n.published_at,n.post_id,n.category,s.observed_at,s.source,s.metrics
    FROM mi_analytics_notes n JOIN mi_analytics_snapshots s ON s.rowid=(SELECT rowid FROM mi_analytics_snapshots x WHERE x.note_id=n.note_id AND x.scope=? ORDER BY observed_at DESC,rowid DESC LIMIT 1) ORDER BY n.published_at DESC,n.note_id"""
    # Merge non-null fields only within the selected scope. Raw snapshots remain
    # immutable. Rates use pairs from the same observation (not cross-source).
    snapshots={}
    for nid,at,source,raw in c.execute('SELECT note_id,observed_at,source,metrics FROM mi_analytics_snapshots WHERE scope=? ORDER BY observed_at DESC,rowid DESC',(scope,)):
        snapshots.setdefault(nid,[]).append(dict(observed_at=at,source=source,metrics=json.loads(raw)))
    for nid,title,published,pid,category,at,source,metrics in c.execute(query,(scope,)):
        post=posts.get(pid,{})
        rows=snapshots[nid]
        merged,provenance,deltas,rates,rate_provenance={},{},{},{},{}
        for key in METRICS:
            matching=[r for r in rows if r['metrics'].get(key) is not None]
            if not matching:continue
            latest=matching[0]
            merged[key]=latest['metrics'][key]
            provenance[key]=dict(observed_at=latest['observed_at'],source=latest['source'])
            if scope=='lifetime' and key not in ('ctr','avg_view_seconds'):
                prev=next((r for r in matching[1:] if r['source']==latest['source'] and r['observed_at']<latest['observed_at']),None)
                if prev:deltas[key]=merged[key]-prev['metrics'][key]
        for key in METRICS:merged.setdefault(key,None)
        for key in ('likes','saves','comments','shares','follows'):
            pair=next((r for r in rows if r['metrics'].get(key) is not None and (r['metrics'].get('views') or 0)>0),None)
            if pair:
                rates[key]=pair['metrics'][key]/pair['metrics']['views']
                rate_provenance[key]=dict(observed_at=pair['observed_at'],source=pair['source'])
        lifecycle={}
        if scope=='lifetime' and published:
            for hours,tol in ((2,1),(6,2),(24,4),(72,8),(168,12)):
                target=published+hours*3600
                candidates=[r for r in rows if abs(r['observed_at']-target)<=tol*3600 and r['observed_at']>=published and r['metrics'].get('views') is not None]
                if not candidates:continue
                nearest=min(candidates,key=lambda r:(abs(r['observed_at']-target),-sum(v is not None for v in r['metrics'].values())))
                m=nearest['metrics']
                lifecycle[str(hours)]=dict(**nearest,age_hours=round((nearest['observed_at']-published)/3600,2),rates={k:m[k]/m['views'] for k in ('likes','saves','comments','shares','follows') if m.get(k) is not None and m['views']>0})
        notes.append(dict(note_id=nid,title=title,published_at=published,post_id=pid,category=category,observed_at=at,source=source,metrics=merged,provenance=provenance,rates=rates,rate_provenance=rate_provenance,delta=dict(metrics=deltas) if deltas else None,lifecycle=lifecycle,cover=(post.get('images') or [None])[0],tags=post.get('tags',[])))
    followers=c.execute('SELECT observed_at,followers,source FROM mi_analytics_account ORDER BY observed_at DESC LIMIT 1').fetchone()
    history=[dict(observed_at=a,followers=f) for a,f in c.execute('SELECT observed_at,followers FROM mi_analytics_account ORDER BY observed_at DESC LIMIT 365')][::-1]
    last=c.execute('SELECT received_at,observed_at,source,note_count,scope FROM mi_analytics_runs ORDER BY id DESC LIMIT 1').fetchone()
    return dict(items=notes,scope=scope,total_notes=c.execute('SELECT count(*) FROM mi_analytics_notes').fetchone()[0],followers=dict(observed_at=followers[0],value=followers[1],source=followers[2]) if followers else None,account_history=history,last_sync=dict(received_at=last[0],observed_at=last[1],source=last[2],count=last[3],scope=last[4]) if last else None)
def history(c,nid,scope):
    if scope not in SCOPES:raise ValueError('统计口径错误')
    return [dict(observed_at=a,source=s,metrics=json.loads(m)) for a,s,m in c.execute('SELECT observed_at,source,metrics FROM mi_analytics_snapshots WHERE note_id=? AND scope=? ORDER BY observed_at DESC,rowid DESC LIMIT 500',(nid,scope))][::-1]


def add_experiment(c,data):
    nid=data.get('note_id')
    if not c.execute('SELECT 1 FROM mi_analytics_notes WHERE note_id=?',(nid,)).fetchone():raise ValueError('找不到笔记')
    at=timestamp(data.get('changed_at'))
    if at is None or at>int(time.time()):raise ValueError('不得记录未来或未知的修改时间')
    summary=text(data.get('change_summary',''),2000)
    if not summary:raise ValueError('请填写实际修改内容')
    # Capture the actual recorded pre-edit snapshot, not made-up baseline values.
    before=c.execute("SELECT observed_at,source,metrics FROM mi_analytics_snapshots WHERE note_id=? AND scope='lifetime' AND observed_at<=? ORDER BY observed_at DESC,rowid DESC LIMIT 1",(nid,at)).fetchone()
    if not before:raise ValueError('缺少修改前发布以来快照')
    if c.execute('SELECT 1 FROM mi_analytics_experiments WHERE note_id=? AND changed_at=? AND change_summary=?',(nid,at,summary)).fetchone():return {'ok':True}
    c.execute('INSERT INTO mi_analytics_experiments(note_id,changed_at,change_summary,before_metrics) VALUES(?,?,?,?)',(nid,at,summary,json.dumps(dict(observed_at=before[0],source=before[1],metrics=json.loads(before[2])))))
    return {'ok':True}
def experiments(c,nid):
    out=[]
    history_rows=history(c,nid,'lifetime')
    for ident,at,summary,raw in c.execute('SELECT id,changed_at,change_summary,before_metrics FROM mi_analytics_experiments WHERE note_id=? ORDER BY changed_at DESC',(nid,)):
        before=json.loads(raw);checkpoints={}
        for hours,tol in ((6,2),(24,4),(48,6)):
            candidates=[r for r in history_rows if r['source']==before['source'] and r['observed_at']>at and abs(r['observed_at']-(at+hours*3600))<=tol*3600]
            if candidates:
                r=min(candidates,key=lambda r:abs(r['observed_at']-(at+hours*3600)))
                checkpoints[str(hours)]=dict(observed_at=r['observed_at'],delta={k:r['metrics'][k]-v for k,v in before['metrics'].items() if k in METRICS and k not in ('ctr','avg_view_seconds') and v is not None and r['metrics'].get(k) is not None})
        out.append(dict(id=ident,changed_at=at,change_summary=summary,before=before,checkpoints=checkpoints))
    return out
