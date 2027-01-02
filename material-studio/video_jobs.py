"""Private, durable free-generation queue. No provider credentials or automatic billable calls."""
import hashlib, json, os, re, secrets, shutil, subprocess, tempfile, threading, time, uuid
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit, unquote

MAX_UPLOAD = 80*1024*1024
VIDEO_QUOTA = 3*1024**3
ACTIVE = {'submitting','generating','blocked'}
ID = r'[a-f0-9]{32}'
LEGACY_DEFAULT_PROMPT = '仅替换原片主角为同一只真实浅奶橘炸毛幼猫芒果，保留原片构图、背景、动作、节奏及自然随手拍质感。头大身小、圆润、粉鼻、奶油白圆嘴套、大眼、短圆猫爪、全程自然炸毛，露出两耳；不出现人体、人手或套人脸。只用用户提供的原片音轨，画面与声音同步。'
class Conflict(ValueError): pass

def init(c):
    c.execute('CREATE TABLE IF NOT EXISTS mi_video_jobs (id TEXT PRIMARY KEY, payload TEXT NOT NULL, updated INTEGER NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS mi_video_worker_tokens (digest TEXT PRIMARY KEY, expires INTEGER NOT NULL, revoked INTEGER NOT NULL DEFAULT 0)')
    c.execute('CREATE TABLE IF NOT EXISTS mi_video_import_grants (digest TEXT PRIMARY KEY, expires INTEGER NOT NULL, job_id TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS mi_video_replace_grants (job_id TEXT NOT NULL, revision INTEGER NOT NULL, digest TEXT NOT NULL, bytes INTEGER NOT NULL, expires INTEGER NOT NULL, consumed_version INTEGER, PRIMARY KEY(job_id, revision, digest))')

def now(): return int(time.time())
def worker_authorized_in(h,c):
    match=re.fullmatch(r'Bearer ([A-Za-z0-9_-]{43})',h.headers.get('Authorization',''))
    if not match:return False
    digest=hashlib.sha256(match[1].encode('ascii')).hexdigest()
    return bool(c.execute('SELECT 1 FROM mi_video_worker_tokens WHERE digest=? AND expires>? AND revoked=0',(digest,now())).fetchone())
def worker_authorized(h,db):
    with db() as c:return worker_authorized_in(h,c)
def worker_access(c):
    row=c.execute('SELECT count(*),max(expires) FROM mi_video_worker_tokens WHERE expires>? AND revoked=0',(now(),)).fetchone()
    return {'enabled':bool(row[0]),'expires':row[1]}
def revoke_worker(c):
    c.execute('UPDATE mi_video_worker_tokens SET revoked=1 WHERE revoked=0')
    return {'ok':True}

def all_jobs(c):
    return [json.loads(r[0]) for r in c.execute('SELECT payload FROM mi_video_jobs ORDER BY rowid DESC')]
def get(c,key):
    row=c.execute('SELECT payload FROM mi_video_jobs WHERE id=?',(key,)).fetchone()
    if not row: raise KeyError('视频任务不存在')
    return json.loads(row[0])
def write(c,j,new=False):
    j['updated']=now()
    if not new:j['revision']+=1
    payload=json.dumps(j,ensure_ascii=False)
    if new:c.execute('INSERT INTO mi_video_jobs VALUES(?,?,?)',(j['id'],payload,j['updated']))
    else:c.execute('UPDATE mi_video_jobs SET payload=?,updated=? WHERE id=?',(payload,j['updated'],j['id']))
    return j
def txt(v,n,required=False):
    if not isinstance(v,str) or len(v)>n or (required and not v.strip()):raise ValueError('请填写有效内容')
    return v.strip()
def create(c,d):
    if len(all_jobs(c))>=500:raise ValueError('任务数已达上限')
    seconds=d.get('seconds',0)
    if type(seconds) is not int or not 0<=seconds<=15 or seconds in (1,2,3):raise ValueError('选择自动或4–15秒')
    prompt=txt(d.get('prompt',''),12000)
    j={'id':uuid.uuid4().hex,'revision':0,'title':txt(d.get('title',''),120,True),
       'prompt':prompt,'promptOrigin':'user' if prompt else 'none','seconds':seconds,
       'status':'draft','source':None,'reference':None,'results':[],'attempt':0,'providerRef':'',
       'feedback':'','message':'','created':now(),'updated':now(),'quality':None,
       'history':[]}
    return write(c,j,True)
def present(j):
    """Expose effective user notes without ever rewriting historical payloads."""
    prompt=j.get('prompt','')
    origin=j.get('promptOrigin') or ('legacy_default' if prompt==LEGACY_DEFAULT_PROMPT else ('user' if prompt else 'none'))
    return dict(j,creativeNotes='' if origin=='legacy_default' else prompt,promptOrigin=origin)
def event(j,status,msg='',detail=None):
    j['status']=status;j['message']=msg
    j['history'].append({'at':now(),'status':status,'message':msg,'attempt':j['attempt'],**(detail or {})})
def creative_trace(j,d,confirmed=False,submitted_ref=None):
    """Plan is preparatory; an actual prompt requires a confirmed provider submission."""
    trace={}
    if 'creativePlan' in d:trace['creativePlan']=txt(d['creativePlan'],12000,True)
    if 'actualPrompt' in d:
        if not confirmed or not j.get('providerRef'):raise Conflict('尚未确认提交，不能记录实际提交提示词')
        ref=txt(d.get('promptProviderRef',submitted_ref or ''),500,True)
        if submitted_ref and ref!=submitted_ref:raise Conflict('实际提示词的提交回执不匹配')
        txt(d['actualPrompt'],12000,True)  # Validate without stripping the submitted text.
        trace.update(actualPrompt=d['actualPrompt'],promptProviderRef=ref)
    elif 'promptProviderRef' in d:raise ValueError('请同时记录实际提交提示词')
    return trace
def revision(j,d):
    if type(d.get('revision')) is not int or j['revision']!=d['revision']:raise Conflict('任务状态已变化，请刷新')
def transition(c,j,d,agent=False):
    revision(j,d);a=d.get('action');s=j['status']
    if agent and a not in ('claim','submitted','progress','block','resume','review','auto_retry','notify','provider_failed'):
        raise Conflict('Agent 无权审批、取消或新增用户任务')
    if a=='notify':
        if not agent or s not in ('awaiting_review','accepted','blocked','provider_failed'):raise Conflict('当前状态不允许通知回执')
        marker=f"{j['attempt']}:{'blocked' if s=='blocked' else ('provider_failed' if s=='provider_failed' else 'result')}"
        notices=j.setdefault('notices',[])
        if marker not in notices:notices.append(marker)
        return write(c,j)

    if a=='queue' and s=='draft' and j['source']:
        event(j,'queued')
    elif a=='claim' and s=='queued':
        if any(x['id']!=j['id'] and x['status'] in ACTIVE for x in all_jobs(c)):raise Conflict('已经有其他生成任务在途，请先处理')
        j['attempt']+=1;j['providerRef']='';j['quality']=None
        event(j,'submitting','唯一标识 MI-'+j['id']+'-A'+str(j['attempt'])+'；先核对即梦历史，再提交')
    elif a=='submitted' and s=='submitting':
        j['providerRef']=txt(d.get('providerRef',''),500,True)
        event(j,'generating',txt(d.get('message',''),2000),creative_trace(j,d,True,j['providerRef']))
    elif a=='progress' and s in ('submitting','generating'):
        message=txt(d.get('message',''),2000,True)
        detail=creative_trace(j,d,s=='generating')
        prev=j['history'][-1] if j['history'] else {}
        if j['message']==message and all(prev.get(k)==v for k,v in detail.items()):return j
        event(j,s,message,detail)
    elif a=='block' and s in ('submitting','generating'):
        j['blockedFrom']=s;event(j,'blocked',txt(d.get('message',''),2000,True))
    elif a=='provider_failed':
        if s!='generating' and not (s=='blocked' and j.get('blockedFrom')=='generating'):
            raise Conflict('提交尚不确定或任务不在途，不能释放生成占位')
        if not j['providerRef'] or txt(d.get('providerRef',''),500,True)!=j['providerRef']:
            raise Conflict('必须匹配已确认的供应商回执')
        if type(d.get('attempt')) is not int or d['attempt']!=j['attempt']:
            raise Conflict('必须匹配当前尝试')
        terminal=d.get('providerStatus')
        if terminal not in ('rejected','failed'):raise ValueError('只能记录供应商明确拒绝或终止失败')
        if any(x['attempt']==j['attempt'] for x in j['results']):raise Conflict('已有本轮成品，请走验收流程')
        evidence=txt(d.get('message',''),4000,True)
        j.pop('blockedFrom',None)
        event(j,'provider_failed',evidence,{'providerStatus':terminal,'providerRef':j['providerRef']})
    elif a=='resume' and s=='blocked':
        if j.get('blockedFrom') not in ('submitting','generating'):raise Conflict('无法恢复，请人工核验')
        event(j,j.pop('blockedFrom'),'恢复原尝试，禁止重复提交')
    elif a=='review' and s=='generating' and j['results'] and j['results'][-1]['attempt']==j['attempt']:
        q=d.get('quality')
        if q not in ('pass','needs_changes'):raise ValueError('请选择验收结论')
        j['quality']=q;event(j,'awaiting_review',txt(d.get('message',''),4000,True),creative_trace(j,d,True))
    elif a=='accept' and s=='awaiting_review':
        event(j,'accepted','用户确认满意')
    elif a=='retry' and s in ('awaiting_review','provider_failed'):
        j['feedback']=txt(d.get('message',''),4000,True)
        event(j,'queued','按反馈重新免费生成，历史成品保留')
    elif a=='auto_retry' and s=='awaiting_review' and j['quality']=='needs_changes' and j['attempt']<2:
        j['feedback']=txt(d.get('message',''),4000,True);event(j,'queued','仅一次免费质量重试')
    elif a=='cancel' and s in ('draft','queued'):
        event(j,'cancelled','未提交的任务已停止')
    else:raise Conflict('当前状态不允许此操作')
    return write(c,j)

def file_dir(db_path):return Path(db_path).parent/'video-files'
def mime_of(kind,header):
    if kind=='reference':
        if header.startswith(b'\xff\xd8\xff'):return 'image/jpeg','jpg'
        if header.startswith(b'\x89PNG\r\n\x1a\n'):return 'image/png','png'
        raise ValueError('参考图必须为 JPG 或 PNG')
    if len(header)<12 or header[4:8]!=b'ftyp':raise ValueError('请选择 MP4 或 MOV 视频')
    if kind=='result' and header[8:12]==b'qt  ':raise ValueError('成品必须为 MP4')
    return ('video/quicktime','mov') if header[8:12]==b'qt  ' else ('video/mp4','mp4')

def allowed_upload(j,kind):
    if kind in ('source','reference'):return j['status']=='draft' and not j[kind]
    return j['status']=='generating' and not any(x['attempt']==j['attempt'] for x in j['results'])

def upload(h,db,db_path,min_disk,key,kind):
    """Stage bytes, validate, then commit metadata under a CAS and rename. No external URL fetch."""
    n=int(h.headers.get('Content-Length','0'))
    cap=8*1024*1024 if kind=='reference' else MAX_UPLOAD
    if not 12<=n<=cap:raise ValueError('文件大小无效（视频最多80MB，参考图8MB）')
    rev=int(h.headers.get('X-Mi-Revision','-1'))
    root=file_dir(db_path);root.mkdir(parents=True,exist_ok=True)
    with db() as c:
        j=get(c,key);revision(j,{'revision':rev})
        if not allowed_upload(j,kind):raise Conflict('任务状态不允许上传')
    used=sum(p.stat().st_size for p in root.iterdir() if p.is_file())
    if used+n>VIDEO_QUOTA or shutil.disk_usage(root).free-n<min_disk:raise OSError('视频空间不足')
    final=None;tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=root,delete=False) as out:
            tmp=Path(out.name);head=h.rfile.read(min(n,32))
            mime,ext=mime_of(kind,head);out.write(head);left=n-len(head)
            while left:
                data=h.rfile.read(min(left,1024*1024))
                if not data:raise ValueError('上传不完整')
                out.write(data);left-=len(data)
            out.flush();os.fsync(out.fileno())
        with db() as c:
            c.execute('BEGIN IMMEDIATE');j=get(c,key);revision(j,{'revision':rev})
            if not allowed_upload(j,kind):raise Conflict('任务状态不允许上传')
            # Recheck quota after upload to catch races. Account for this staged blob once.
            if sum(p.stat().st_size for p in root.iterdir() if p.is_file())>VIDEO_QUOTA:raise OSError('视频空间不足')
            filename=key+'-'+kind+'-'+secrets.token_hex(12)+'.'+ext;final=root/filename
            os.replace(tmp,final);tmp=None
            meta={'file':filename,'mime':mime,'bytes':n,'at':now()}
            if kind=='result':
                meta['attempt']=j['attempt'];j['results'].append(meta)
            else:j[kind]=meta
            ans=write(c,j);c.commit();final=None
            return ans
    finally:
        if tmp:tmp.unlink(missing_ok=True)
        if final:final.unlink(missing_ok=True)

def import_existing(h,db,db_path,min_disk,agent=False):
    """Save an existing MP4 directly as a private result, never as a generation job.
    Workers require a one-file, expiring grant registered out of band by the owner/deployer."""
    title=txt(unquote(h.headers.get('X-Mi-Title',''),errors='strict'),120,True)
    n=int(h.headers.get('Content-Length','0'))
    if not 12<=n<=MAX_UPLOAD:raise ValueError('成品必须为不超过80MB的MP4')
    digest=h.headers.get('X-Mi-Content-SHA256','')
    if agent:
        if not re.fullmatch(r'[a-f0-9]{64}',digest):raise PermissionError('缺少单文件导入授权')
        with db() as c:
            grant=c.execute('SELECT expires,job_id FROM mi_video_import_grants WHERE digest=?',(digest,)).fetchone()
            if not grant or grant[0]<=now() or grant[1]:raise PermissionError('单文件导入授权已使用或无效')
    root=file_dir(db_path);root.mkdir(parents=True,exist_ok=True)
    if sum(p.stat().st_size for p in root.iterdir() if p.is_file())+n>VIDEO_QUOTA or shutil.disk_usage(root).free-n<min_disk:raise OSError('视频空间不足')
    final=None;tmp=None
    try:
        filehash=hashlib.sha256()
        with tempfile.NamedTemporaryFile(dir=root,delete=False) as out:
            tmp=Path(out.name);head=h.rfile.read(min(n,32));mime,ext=mime_of('result',head)
            out.write(head);filehash.update(head);left=n-len(head)
            while left:
                data=h.rfile.read(min(left,1024*1024))
                if not data:raise ValueError('上传不完整')
                out.write(data);filehash.update(data);left-=len(data)
            out.flush();os.fsync(out.fileno())
        actual=filehash.hexdigest()
        if agent and actual!=digest:raise PermissionError('成品与单文件授权不匹配')
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if agent:
                grant=c.execute('SELECT expires,job_id FROM mi_video_import_grants WHERE digest=?',(actual,)).fetchone()
                if not grant or grant[0]<=now() or grant[1]:raise PermissionError('单文件导入授权已使用或无效')
            jobs=all_jobs(c)
            prior=next((j for j in jobs if j['status']=='imported' and j.get('importDigest')==actual),None)
            if prior:
                if agent:c.execute('UPDATE mi_video_import_grants SET job_id=? WHERE digest=?',(prior['id'],actual))
                c.commit();return prior
            if len(jobs)>=500:raise ValueError('视频条数已达上限')
            if sum(p.stat().st_size for p in root.iterdir() if p.is_file())>VIDEO_QUOTA:raise OSError('视频空间不足')
            key=uuid.uuid4().hex;filename=key+'-result-'+secrets.token_hex(12)+'.'+ext;final=root/filename
            os.replace(tmp,final);tmp=None
            j={'id':key,'revision':0,'title':title,'prompt':'','seconds':0,
               'status':'imported','source':None,'reference':None,'results':[{'file':filename,'mime':mime,'bytes':n,'at':now(),'attempt':1}],
               'attempt':0,'providerRef':'','feedback':'','message':'已有成片，原文件导入；未加入生成队列。','created':now(),'updated':now(),'quality':None,
               'history':[],'importDigest':actual}
            event(j,'imported',j['message']);ans=write(c,j,True)
            if agent:c.execute('UPDATE mi_video_import_grants SET job_id=? WHERE digest=?',(key,actual))
            c.commit();final=None;return ans
    finally:
        if tmp:tmp.unlink(missing_ok=True)
        if final:final.unlink(missing_ok=True)

def result_version(meta):return meta.get('version',meta['attempt'])

def replacement_target(c,key,rev,digest,n,agent):
    """Resolve a signed-in owner request or the worker's exact out-of-band grant.
    An identical current result may be returned after response loss, with no write."""
    if agent:
        grant=c.execute('SELECT bytes,expires,consumed_version FROM mi_video_replace_grants WHERE job_id=? AND revision=? AND digest=?',(key,rev,digest)).fetchone()
        if not grant or grant[0]!=n or grant[1]<=now():raise PermissionError('单次替换授权缺失、已过期或文件大小不匹配')
    j=get(c,key)
    if j['status']!='accepted' or not j['results']:raise Conflict('仅可替换已验收成片')
    current=next((m for m in j['results'] if result_version(m)==j.get('currentResultVersion')),None)
    if agent and grant[2] is not None:
        if not current or result_version(current)!=grant[2] or current.get('sha256')!=digest or current['bytes']!=n:
            raise Conflict('替换授权已使用，当前成片已变化')
        return j,True
    if not agent and current and current.get('replacement') is True and current.get('basedOnRevision')==rev and current.get('sha256')==digest and current['bytes']==n:
        return j,True
    revision(j,{'revision':rev})
    return j,False

def read_replacement(h,n,out=None):
    filehash=hashlib.sha256();head=h.rfile.read(min(n,32));mime,ext=mime_of('result',head)
    left=n-len(head);filehash.update(head)
    if out:out.write(head)
    while left:
        data=h.rfile.read(min(left,1024*1024))
        if not data:raise ValueError('上传不完整')
        if out:out.write(data)
        filehash.update(data);left-=len(data)
    return mime,ext,filehash.hexdigest()

def replace_accepted(h,db,db_path,min_disk,key,agent=False):
    """Append the exact approved MP4 as the current result; retain all old result bytes.
    This is not another generation attempt and does not reopen an accepted job."""
    n=int(h.headers.get('Content-Length','0'))
    rev=int(h.headers.get('X-Mi-Revision','-1'))
    digest=h.headers.get('X-Mi-Content-SHA256','')
    if not 12<=n<=MAX_UPLOAD or rev<0:raise ValueError('成品大小或任务版本无效')
    if not re.fullmatch(r'[a-f0-9]{64}',digest):raise PermissionError('缺少成品校验摘要')
    with db() as c:_,replayed=replacement_target(c,key,rev,digest,n,agent)
    if replayed:
        # An exact response-loss retry consumes no additional disk or revision.
        if read_replacement(h,n)[2]!=digest:raise PermissionError('成品与校验摘要不匹配')
        with db() as c:
            if agent and not worker_authorized_in(h,c):raise PermissionError('视频执行授权无效或过期')
            j,replayed=replacement_target(c,key,rev,digest,n,agent)
            if not replayed:raise Conflict('替换授权已变化')
            return j
    root=file_dir(db_path);root.mkdir(parents=True,exist_ok=True)
    if sum(p.stat().st_size for p in root.iterdir() if p.is_file())+n>VIDEO_QUOTA or shutil.disk_usage(root).free-n<min_disk:raise OSError('视频空间不足')
    tmp=None;final=None
    try:
        with tempfile.NamedTemporaryFile(dir=root,delete=False) as out:
            tmp=Path(out.name);mime,ext,actual=read_replacement(h,n,out)
            out.flush();os.fsync(out.fileno())
        if actual!=digest:raise PermissionError('成品与校验摘要不匹配')
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if agent and not worker_authorized_in(h,c):raise PermissionError('视频执行授权无效或过期')
            j,replayed=replacement_target(c,key,rev,digest,n,agent)
            if replayed:return j
            if sum(p.stat().st_size for p in root.iterdir() if p.is_file())>VIDEO_QUOTA:raise OSError('视频空间不足')
            version=max(result_version(m) for m in j['results'])+1
            filename=key+'-result-'+secrets.token_hex(12)+'.'+ext;final=root/filename
            os.replace(tmp,final);tmp=None
            j['results'].append({'file':filename,'mime':mime,'bytes':n,'at':now(),'attempt':j['attempt'],'version':version,'sha256':digest,'replacement':True,'basedOnRevision':rev})
            j['currentResultVersion']=version
            event(j,'accepted','用户确认替换为第'+str(version)+'版成片；历史版本与原片保留，未新增生成任务。')
            ans=write(c,j)
            if agent:
                consumed=c.execute('UPDATE mi_video_replace_grants SET consumed_version=? WHERE job_id=? AND revision=? AND digest=? AND consumed_version IS NULL',(version,key,rev,digest))
                if consumed.rowcount!=1:raise Conflict('替换授权已使用')
            c.commit();final=None;return ans
    finally:
        if tmp:tmp.unlink(missing_ok=True)
        if final:final.unlink(missing_ok=True)

# Derived media is a private, disposable cache separate from immutable result files.
# One CPU-bounded encoder prevents concurrent uploads/preview requests from starving the service.
PREVIEW_CACHE_LIMIT = 256*1024**2
PREVIEW_FILE_LIMIT = 16*1024**2
PREVIEW_VERSION = 'h264-640-v1'
_preview_cv = threading.Condition()
_preview_pending = OrderedDict()
_preview_active = None
_preview_failures = {}
_preview_started = False
_preview_min_disk = 10*1024**3

def video_file(db_path,j,key):
    if key in ('source','reference'):meta=j.get(key)
    elif re.fullmatch(r'result-[1-9][0-9]*',key):
        version=int(key.split('-')[1]);meta=next((m for m in j['results'] if result_version(m)==version),None)
    else:meta=None
    if not meta:return None,None
    root=file_dir(db_path).resolve();p=(root/meta['file']).resolve()
    if p.parent!=root or not p.is_file():return None,None
    return p,meta

def preview_file(db_path,source):
    stat=source.stat()
    version=hashlib.sha256(f'{PREVIEW_VERSION}:{source.name}:{stat.st_size}:{stat.st_mtime_ns}'.encode()).hexdigest()
    return Path(db_path).parent/'video-previews'/(version+'.mp4')

def preview_encoder():
    bundled=Path(__file__).parent/'ffmpeg-preview'
    return str(bundled) if bundled.is_file() and os.access(bundled,os.X_OK) else shutil.which('ffmpeg')

def prune_previews(root,reserve):
    # Never remove originals or the file currently being encoded. Only this cache is disposable.
    files=sorted((x for x in root.glob('*.mp4') if re.fullmatch(r'[a-f0-9]{64}\.mp4',x.name) and x.is_file()),key=lambda x:x.stat().st_mtime)
    used=sum(x.stat().st_size for x in files)
    for x in files:
        if used+reserve<=PREVIEW_CACHE_LIMIT and shutil.disk_usage(root).free-reserve>=_preview_min_disk:break
        try:
            size=x.stat().st_size;x.unlink();used-=size
        except FileNotFoundError:pass
    if used+reserve>PREVIEW_CACHE_LIMIT or shutil.disk_usage(root).free-reserve<_preview_min_disk:raise OSError('预览缓存空间不足')

def encode_preview(source,target):
    encoder=preview_encoder()
    if not encoder:raise OSError('预览编码器不可用')
    root=target.parent;root.mkdir(mode=0o700,parents=True,exist_ok=True)
    prune_previews(root,PREVIEW_FILE_LIMIT)
    with tempfile.NamedTemporaryFile(dir=root,prefix='.preview-',suffix='.tmp',delete=False) as f:tmp=Path(f.name)
    try:
        cmd=[encoder,'-nostdin','-hide_banner','-v','error','-y','-threads','1','-protocol_whitelist','file,pipe','-f','mov','-enable_drefs','0','-use_absolute_path','0','-i',str(source),
             '-map','0:v:0','-map','0:a:0?','-sn','-dn','-map_metadata','-1','-map_chapters','-1',
             '-vf',"scale=min(640\\,iw):min(640\\,ih):force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1",
             '-filter_threads','1','-r','24','-c:v','libx264','-threads','1','-preset','veryfast','-profile:v','baseline','-pix_fmt','yuv420p',
             '-crf','27','-maxrate','420k','-bufsize','840k','-g','24','-c:a','aac','-ac','1','-b:a','48k','-ar','44100',
             '-movflags','+faststart','-f','mp4',str(tmp)]
        subprocess.run(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=180,check=True)
        if not tmp.is_file() or not 32<tmp.stat().st_size<=PREVIEW_FILE_LIMIT:raise OSError('预览文件无效或过大')
        os.replace(tmp,target)
    finally:tmp.unlink(missing_ok=True)

def _preview_loop():
    global _preview_active
    while True:
        with _preview_cv:
            while not _preview_pending:_preview_cv.wait()
            target,source=_preview_pending.popitem(last=False);_preview_active=target
        try:
            if not target.is_file():encode_preview(source,target)
        except (OSError,subprocess.SubprocessError,ValueError):
            with _preview_cv:_preview_failures[target]=time.monotonic()
        finally:
            with _preview_cv:_preview_active=None;_preview_cv.notify_all()

def preview_request(db_path,source,priority=True):
    global _preview_started
    target=preview_file(db_path,source)
    if target.is_file():
        try:os.utime(target,None)
        except OSError:pass
        return 'ready',target
    with _preview_cv:
        expires=time.monotonic()-300
        for k,v in list(_preview_failures.items()):
            if v<expires:_preview_failures.pop(k,None)
        if target in _preview_failures:return 'unavailable',target
        if not _preview_started:
            _preview_started=True
            threading.Thread(target=_preview_loop,name='mi-video-preview',daemon=True).start()
        if target!=_preview_active:
            if target not in _preview_pending:
                if len(_preview_pending)>=64:
                    if not priority:return 'preparing',target
                    _preview_pending.popitem(last=True)
                _preview_pending[target]=source
            if priority:_preview_pending.move_to_end(target,last=False)
            _preview_cv.notify()
    return 'preparing',target

def warm_preview(db_path,j):
    if not j.get('results'):return
    meta=j['results'][-1];p,_=video_file(db_path,j,'result-'+str(result_version(meta)))
    if p:
        try:preview_request(db_path,p,priority=False)
        except OSError:pass

def initialize_previews(db,db_path,min_disk):
    global _preview_min_disk
    _preview_min_disk=min_disk
    # Start with recent results; historical versions generate on demand without mutation.
    with db() as c:jobs=all_jobs(c)
    for j in jobs[:16]:warm_preview(db_path,j)

def serve_preview(h,db_path,j,key):
    source,meta=video_file(db_path,j,key)
    if not source or not meta['mime'].startswith('video/'):return h.error(404,'视频不存在')
    state,p=preview_request(db_path,source)
    if urlsplit(h.path).query=='status=1':
        return h.reply(200,{'state':state,'bytes':p.stat().st_size if state=='ready' and p.is_file() else None})
    if state!='ready':return h.error(503,'轻量预览暂未就绪，请稍后重试')
    try:return stream_file(h,p,key,'video/mp4')
    except FileNotFoundError:return h.error(503,'预览已清理，请重试')

def serve_file(h,db_path,j,key,download=False):
    p,meta=video_file(db_path,j,key)
    if not p:return h.error(404,'文件不存在')
    return stream_file(h,p,key,meta['mime'],download)

def stream_file(h,p,key,mime,download=False,cache_control='private, no-store'):
    size=p.stat().st_size;start,end=0,size-1;status=200
    rang=h.headers.get('Range')
    if rang:
        match=re.fullmatch(r'bytes=(\d*)-(\d*)',rang)
        if match and (match[1] or match[2]):
            if match[1]:start=int(match[1]);end=min(end,int(match[2])) if match[2] else end
            else:start=max(0,size-int(match[2]))
        else:start=size
        if start>=size or end<start:
            h.send_response(416);h.send_header('Content-Range',f'bytes */{size}');h.send_header('Content-Length','0');h.end_headers();return
        status=206
    h.send_response(status);h.send_header('Content-Type',mime);h.send_header('Content-Length',str(end-start+1))
    h.send_header('Accept-Ranges','bytes');h.send_header('Cache-Control',cache_control);h.send_header('X-Content-Type-Options','nosniff')
    if status==206:h.send_header('Content-Range',f'bytes {start}-{end}/{size}')
    if download:h.send_header('Content-Disposition','attachment; filename="'+key+ p.suffix+'"')
    h.end_headers()
    if h.command=='HEAD':return
    with p.open('rb') as f:
        f.seek(start);left=end-start+1
        try:
            while left:
                b=f.read(min(left,1024*1024))
                if not b:break
                h.wfile.write(b);left-=len(b)
        except (BrokenPipeError,ConnectionResetError):pass

def handle_get(h,db,db_path,path,agent=False):
    try:
        with db() as c:
            if path=='/api/videos':return h.reply(200,{'items':[present(j) for j in all_jobs(c)],**({} if agent else {'worker':worker_access(c)})})
            m=re.fullmatch(r'/api/videos/('+ID+r')/preview/(source|result-[1-9][0-9]*)',path)
            if m:return serve_preview(h,db_path,get(c,m[1]),m[2])
            m=re.fullmatch(r'/api/videos/('+ID+r')/file/(source|reference|result-[1-9][0-9]*)',path)
            if m:return serve_file(h,db_path,get(c,m[1]),m[2],urlsplit(h.path).query=='download=1')
        return h.error(404,'not found')
    except KeyError:return h.error(404,'任务不存在')

def handle_post(h,db,db_path,min_disk,path,agent=False):
    try:
        if path=='/api/videos/import-existing':
            j=import_existing(h,db,db_path,min_disk,agent);warm_preview(db_path,j);return h.reply(200,{'item':present(j)})
        m=re.fullmatch(r'/api/videos/('+ID+r')/replace-accepted',path)
        if m:
            j=replace_accepted(h,db,db_path,min_disk,m[1],agent);warm_preview(db_path,j);return h.reply(200,{'item':present(j)})
        m=re.fullmatch(r'/api/videos/('+ID+r')/upload/(source|reference|result)',path)
        if m:
            if agent and m[2]!='result':return h.error(403,'Agent 仅能上传成品')
            j=upload(h,db,db_path,min_disk,m[1],m[2])
            if m[2]=='result':warm_preview(db_path,j)
            return h.reply(200,{'item':present(j)})
        d=h.payload(384*1024 if re.fullmatch(r'/api/videos/('+ID+r')/transition',path) else 32*1024)
        if not isinstance(d,dict):raise ValueError('请求格式错误')
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if path=='/api/videos/revoke-worker':
                if agent:return h.error(403,'Agent 无权撤销授权')
                return h.reply(200,revoke_worker(c))
            if path=='/api/videos/create':
                if agent:return h.error(403,'Agent 无权创建任务')
                j=create(c,d)
            else:
                m=re.fullmatch(r'/api/videos/('+ID+r')/transition',path)
                if not m:return h.error(404,'not found')
                j=transition(c,get(c,m[1]),d,agent=agent)
            c.commit()
        return h.reply(200,{'item':present(j)})
    except Conflict as e:return h.error(409,str(e))
    except KeyError:return h.error(404,'任务不存在')
    except (ValueError,TypeError,UnicodeError) as e:return h.error(400,str(e))
    except PermissionError as e:return h.error(403,str(e))
    except OSError:return h.error(507,'视频存储空间或上传异常')
