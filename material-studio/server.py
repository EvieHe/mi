from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from http.cookies import SimpleCookie, CookieError
from urllib.parse import urlsplit, unquote, quote, parse_qs
import hashlib, hmac, json, mimetypes, os, secrets, sqlite3, threading, time, base64, re, shutil, tempfile, zipfile, uuid, io, sys
from collections import defaultdict, deque
import analytics
import video_jobs
ROOT=Path(__file__).resolve().parent
STATIC=ROOT/'static'
if (ROOT/'thumb-vendor').is_dir():sys.path.insert(0,str(ROOT/'thumb-vendor'))
from PIL import Image, ImageOps
Image.MAX_IMAGE_PIXELS=40_000_000
THUMB_SIZE=420
THUMB_LOCK=threading.Lock()
DB=Path(os.getenv('MI_DB',str(ROOT/'data'/'mi.sqlite3')))
USER=os.getenv('MI_USER','mi')
PORT=int(os.getenv('PORT','8765'))
ORIGIN=os.getenv('MI_ORIGIN','https://mi.eviehe.cn')
COOKIE='__Host-mi_session'
MIN=12
DAYS=30*86400
STORAGE_LIMIT=10*1024**3
MIN_DISK_FREE=int(os.getenv('MI_MIN_DISK_FREE',str(10*1024**3)))
ROUNDS=600_000
AUTH_LOCK=threading.Lock()
ATTEMPTS=defaultdict(deque)
GLOBAL=deque()

def db(): return sqlite3.connect(DB,timeout=10)
def derive(password,salt): return hashlib.pbkdf2_hmac('sha256',password.encode('utf-8'),salt,ROUNDS)
def digest(token): return hashlib.sha256(token.encode('ascii')).hexdigest()
def password_ok(p): return isinstance(p,str) and 0<len(p)<=256

def init():
    DB.parent.mkdir(parents=True,exist_ok=True)
    with db() as c:
        c.execute('CREATE TABLE IF NOT EXISTS storage (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)')
        c.execute('INSERT OR IGNORE INTO storage VALUES (1, ?)',((ROOT/'seed.json').read_text(encoding='utf8'),))
        # Only catalog edits invalidate the in-memory index, not sessions or thumbnail writes.
        c.execute('CREATE TABLE IF NOT EXISTS mi_catalog_version (id INTEGER PRIMARY KEY, revision INTEGER NOT NULL)')
        c.execute('INSERT OR IGNORE INTO mi_catalog_version VALUES(1,0)')
        for operation in ('INSERT','UPDATE','DELETE'):
            c.execute(f'''CREATE TRIGGER IF NOT EXISTS mi_index_{operation} AFTER {operation} ON storage
                          BEGIN UPDATE mi_catalog_version SET revision=revision+1 WHERE id=1; END''')
        c.execute('CREATE TABLE IF NOT EXISTS mi_auth (id INTEGER PRIMARY KEY CHECK(id=1), salt BLOB NOT NULL, verifier BLOB NOT NULL, must_change INTEGER NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS mi_trash (id TEXT PRIMARY KEY, payload TEXT NOT NULL, trashed_at INTEGER NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS mi_deleted (id TEXT PRIMARY KEY, deleted_at INTEGER NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS mi_images (id TEXT PRIMARY KEY, mime TEXT NOT NULL, image BLOB NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS mi_thumbnails (id TEXT PRIMARY KEY, image BLOB NOT NULL, created INTEGER NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS mi_reviews (id TEXT PRIMARY KEY, payload TEXT NOT NULL, updated INTEGER NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS mi_archive (kind TEXT, entry TEXT, archived INTEGER NOT NULL, PRIMARY KEY(kind,entry))')
        c.execute('CREATE TABLE IF NOT EXISTS mi_posts (id TEXT PRIMARY KEY, payload TEXT NOT NULL, created INTEGER NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS mi_review_tokens (token_hash TEXT PRIMARY KEY, expires INTEGER NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS mi_ingest_tokens (token_hash TEXT PRIMARY KEY, expires INTEGER NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS mi_sessions (token_hash TEXT PRIMARY KEY, expires INTEGER NOT NULL, remembered INTEGER NOT NULL)')
        if not c.execute('SELECT 1 FROM mi_auth WHERE id=1').fetchone():
            p=os.getenv('MI_PASSWORD','')
            if not password_ok(p): raise SystemExit('Set a nonempty private bootstrap password.')
            salt=secrets.token_bytes(24)
            c.execute('INSERT INTO mi_auth VALUES (1,?,?,?)',(salt,derive(p,salt),int(len(p)<MIN)))
        analytics.init(c)
        video_jobs.init(c)
        sync_adopted_materials(c)

INDEX_LOCK=threading.Lock()
_inline_version=None
_inline_images={}

def inline_image(item_id):
    global _inline_images,_inline_version
    with INDEX_LOCK,db() as c:
        c.execute('BEGIN')
        version=(DB,c.execute('SELECT revision FROM mi_catalog_version WHERE id=1').fetchone()[0])
        if version!=_inline_version:
            rows=json.loads(c.execute('SELECT payload FROM storage WHERE id=1').fetchone()[0])
            _inline_images={i['id']:i.get('image','') for i in rows}
            _inline_version=version
        if item_id in _inline_images:return _inline_images[item_id]
        row=c.execute('SELECT payload FROM mi_trash WHERE id=?',(item_id,)).fetchone()
        return json.loads(row[0]).get('image','') if row else ''

def legacy_ref(item):
    image=item.get('image')
    if isinstance(image,str) and image.startswith('data:image/'):
        return '/api/legacy-image/'+hashlib.sha256(image.encode()).hexdigest()+'/'+quote(item['id'],safe='')
    return None

def compact_items(items):
    return [dict(i,image=ref) if (ref:=legacy_ref(i)) else i for i in items]

def image_valid(mime,data):
    return (mime=='image/png' and data.startswith(b'\x89PNG\r\n\x1a\n')) or (mime=='image/jpeg' and data.startswith(b'\xff\xd8\xff')) or (mime=='image/webp' and data[:4]==b'RIFF' and data[8:12]==b'WEBP') or (mime=='image/gif' and data[:6] in (b'GIF87a',b'GIF89a'))
def write_image(c,mime,data):
    if not 10<=len(data)<=8*1024*1024 or not image_valid(mime,data):raise ValueError('图片格式或大小不正确')
    key=hashlib.sha256(data).hexdigest()
    if not c.execute('SELECT 1 FROM mi_images WHERE id=?',(key,)).fetchone():
        page=c.execute('PRAGMA page_size').fetchone()[0];pages=c.execute('PRAGMA page_count').fetchone()[0];free=c.execute('PRAGMA freelist_count').fetchone()[0]
        if (pages-free)*page+len(data)>STORAGE_LIMIT or shutil.disk_usage(DB.parent).free-len(data)<MIN_DISK_FREE:raise OSError('素材库空间不足，请删除不需要的素材后再上传')
        c.execute('INSERT INTO mi_images VALUES (?,?,?)',(key,mime,data))
    return '/api/images/'+key
def used_images(c,items=None):
    if items is None:items=json.loads(c.execute('SELECT payload FROM storage WHERE id=1').fetchone()[0])
    used={i.get('image') for i in items if isinstance(i.get('image'),str)}
    for (payload,) in c.execute('SELECT payload FROM mi_trash'):
        image=json.loads(payload).get('image')
        if isinstance(image,str):used.add(image)
    for (payload,) in c.execute('SELECT payload FROM mi_posts'):
        used.update(json.loads(payload).get('images',[]))
    for (payload,) in c.execute('SELECT payload FROM mi_reviews'):
        draft=json.loads(payload)
        used.update(r.get('image') for r in draft.get('rows',[]) if r.get('image'))
        used.update(r.get('image') for r in draft.get('final',{}).get('rows',[]) if r.get('image'))
    return used
def gc_images(c,images,items=None):
    used=used_images(c,items)
    keys={i.rsplit('/',1)[-1] for i in images if isinstance(i,str) and i not in used and re.fullmatch('/api/images/[a-f0-9]{64}',i)}
    c.executemany('DELETE FROM mi_images WHERE id=?',[(k,) for k in keys])
    c.executemany('DELETE FROM mi_thumbnails WHERE id=?',[(k,) for k in keys])
def thumbnail(data,key=None):
    # Deterministic, bounded lazy derivative. Never modify the original.
    key=key or hashlib.sha256(data).hexdigest()
    # Cached requests never queue behind a large thumbnail conversion.
    with db() as c:
        hit=c.execute('SELECT image FROM mi_thumbnails WHERE id=?',(key,)).fetchone()
    if hit:return hit[0]
    with THUMB_LOCK:
        with db() as c:
            hit=c.execute('SELECT image FROM mi_thumbnails WHERE id=?',(key,)).fetchone()
        if hit:return hit[0]
        with Image.open(io.BytesIO(data)) as im:
            if im.width*im.height>Image.MAX_IMAGE_PIXELS:raise ValueError('图片像素过大')
            im.seek(0)
            im=ImageOps.exif_transpose(im)
            im.thumbnail((THUMB_SIZE,THUMB_SIZE),Image.Resampling.LANCZOS)
            im=im.convert('RGBA' if ('A' in im.getbands() or 'transparency' in im.info) else 'RGB')
            buf=io.BytesIO();im.save(buf,format='WEBP',quality=72,method=4);out=buf.getvalue()
        # Limit cache to 1000 entries and avoid writing on a low-disk server.
        if shutil.disk_usage(DB.parent).free>MIN_DISK_FREE+len(out):
            with db() as c:
                c.execute('INSERT OR IGNORE INTO mi_thumbnails VALUES (?,?,?)',(key,out,int(time.time())))
                c.execute('DELETE FROM mi_thumbnails WHERE id IN (SELECT id FROM mi_thumbnails ORDER BY created DESC,rowid DESC LIMIT -1 OFFSET 1000)')
        return out

def post_fields(data):
    title=data.get('title','');body=data.get('body','');tags=data.get('tags',[])
    if not isinstance(title,str) or not 1<=len(title.strip())<=200 or not isinstance(body,str) or len(body)>12000 or not isinstance(tags,list) or len(tags)>30 or any(not isinstance(t,str) or len(t)>100 for t in tags):raise ValueError('请填写帖子标题，检查正文及标签长度')
    return {'title':title.strip(),'body':body,'tags':[t.strip().lstrip('#') for t in tags if t.strip()]}
def save_post(c,fields,images,post_id=None):
    if not isinstance(images,list) or not 1<=len(images)<=30 or any(not isinstance(x,str) or not re.fullmatch('/api/images/[a-f0-9]{64}',x) for x in images):raise ValueError('每条帖子请选择1—30张图片')
    if any(not c.execute('SELECT 1 FROM mi_images WHERE id=?',(x.rsplit('/',1)[-1],)).fetchone() for x in images):raise ValueError('图片不存在，请重新上传')
    created=int(time.time());item=dict(fields,id=post_id or str(uuid.uuid4()),images=images,created=created)
    c.execute('INSERT INTO mi_posts VALUES (?,?,?)',(item['id'],json.dumps(item,ensure_ascii=False),created))
    return item

class ReviewConflict(ValueError): pass

def material_image_ref(item):
    """Fingerprint original bytes for old reviews that saved only a copied image."""
    image=item.get('image','')
    if not isinstance(image,str):return None
    if re.fullmatch(r'/api/images/[a-f0-9]{64}',image):return image
    try:
        if image.startswith('data:image/'):raw=base64.b64decode(image.split(',',1)[1],validate=True)
        elif image.startswith('ref/'):
            path=(STATIC/image).resolve()
            if STATIC not in path.parents or not path.is_file():return None
            raw=path.read_bytes()
        else:return None
        return '/api/images/'+hashlib.sha256(raw).hexdigest()
    except (ValueError,IndexError,OSError):return None

def sync_adopted_materials(c,final_rows=None):
    """Only approved retained candidates count. Old references must uniquely match."""
    if final_rows is None:
        final_rows=[r for (raw,) in c.execute('SELECT payload FROM mi_reviews')
                    for d in [json.loads(raw)] if d.get('status')=='submitted'
                    for r in d.get('final',{}).get('rows',[])]
    rows=[r for r in final_rows if r.get('status')=='adopt']
    if not rows:return 0
    items=json.loads(c.execute('SELECT payload FROM storage WHERE id=1').fetchone()[0])
    by_id={i['id']:i for i in items}
    unknown=[r for r in rows if not r.get('materialId')]
    by_image=defaultdict(list);by_text_source=defaultdict(list)
    if unknown:
        for i in items:
            ref=material_image_ref(i)
            if ref:by_image[ref].append(i['id'])
            if i.get('text') and i.get('url'):by_text_source[(i['text'].strip(),i['url'])].append(i['id'])
    selected=set()
    for r in rows:
        mid=r.get('materialId')
        if mid:
            if mid in by_id:selected.add(mid)
            continue
        # Identical image bytes or exact original text + source URL; never fuzzy match.
        matches=by_image.get(r.get('image'),[])
        source_matches=by_text_source.get((r.get('text','').strip(),r.get('source','')),[])
        if len(matches)==1 and (not source_matches or matches[0] in source_matches):selected.add(matches[0])
        elif len(source_matches)==1 and (not matches or source_matches[0] in matches):selected.add(source_matches[0])
    changed=0
    for mid in selected:
        i=by_id[mid]
        if i.get('status') not in ('adopted','done'):
            i['status']='adopted';changed+=1
    if changed:c.execute('UPDATE storage SET payload=? WHERE id=1',(json.dumps(items,ensure_ascii=False),))
    return changed

def review_image(c,row):
    # Only local images or explicitly selected library material; no remote URL fetch.
    value=row.get('image','')
    material=row.get('materialId','')
    upload=row.get('imageUpload')
    if not isinstance(value,str) or not isinstance(material,str) or len(material)>128:
        raise ValueError('参考图格式错误')
    if upload is not None:
        if not isinstance(upload,dict):raise ValueError('图片上传格式错误')
        mime=upload.get('mime'); raw=upload.get('base64')
        if not isinstance(raw,str) or len(raw)>700000:raise ValueError('审核小图限制512KB')
        try: data=base64.b64decode(raw,validate=True)
        except (ValueError,TypeError):raise ValueError('图片编码错误')
        if len(data)>512*1024:raise ValueError('审核小图限制512KB')
        return write_image(c,mime,data)
    if material and not value:
        items=json.loads(c.execute('SELECT payload FROM storage WHERE id=1').fetchone()[0])
        item=next((i for i in items if i['id']==material),None)
        if not item:raise ValueError('原图素材不存在')
        image=item.get('image','')
        if not isinstance(image,str) or not image:raise ValueError('此素材没有原图')
        if image.startswith('/api/images/'):value=image
        elif image.startswith('data:image/'):
            head,raw=image.split(',',1);return write_image(c,head[5:].split(';',1)[0],base64.b64decode(raw,validate=True))
        elif image.startswith('ref/'):
            file=(STATIC/image).resolve()
            if STATIC not in file.parents or not file.is_file():raise ValueError('原图文件不存在')
            return write_image(c,mimetypes.guess_type(file.name)[0],file.read_bytes())
        else:raise ValueError('原图未保存在素材库，请先上传小图')
    if not value:return ''
    if not re.fullmatch(r'/api/images/[a-f0-9]{64}',value) or not c.execute('SELECT 1 FROM mi_images WHERE id=?',(value.rsplit('/',1)[-1],)).fetchone():
        raise ValueError('审核原图不存在')
    return value

def review_options(value,field):
    limit=300 if field=='titleOptions' else 3000
    if not isinstance(value,list) or len(value)>12:raise ValueError('标题或正文候选最多12项')
    result=[]
    for v in value:
        if not isinstance(v,str) or not v.strip() or len(v)>limit:raise ValueError('候选内容为空或过长')
        v=v.strip()
        if v not in result:result.append(v)
    return result

def review_option_fields(data,old,merge=False):
    out={}
    for field in ('titleOptions','bodyOptions'):
        prev=old.get(field,[])
        if field not in data:
            if prev:out[field]=prev
            continue
        incoming=review_options(data[field],field)
        out[field]=review_options(list(dict.fromkeys(prev+incoming)),field) if merge else incoming
    return out

def save_review(c,data,agent=False):
    key=data.get('id')
    if not isinstance(key,str) or not re.fullmatch(r'[a-f0-9-]{36}',key):raise ValueError('稿件编号无效')
    revision=data.get('revision',0)
    if type(revision) is not int or revision<0:raise ValueError('版本无效')
    submit=data.get('submit') is True
    title=data.get('title',''); body=data.get('body',''); tags=data.get('tags',''); rows=data.get('rows')
    if any(not isinstance(v,str) or len(v)>limit for v,limit in [(title,300),(body,10000),(tags,2000)]):raise ValueError('稿件文字过长或格式错误')
    if not title.strip():raise ValueError('请填写标题')
    if not isinstance(rows,list) or not 1<=len(rows)<=60:raise ValueError('请保留1—60条候选文案')
    current=c.execute('SELECT payload FROM mi_reviews WHERE id=?',(key,)).fetchone()
    old=json.loads(current[0]) if current else {}
    if old.get('revision',0)!=revision:raise ReviewConflict('稿件已在其他设备修改，请刷新后再编辑')
    if agent and (submit or (old and old.get('status')=='submitted')):raise ReviewConflict('Agent 不能提交或覆盖最终稿')
    if c.execute("SELECT 1 FROM mi_archive WHERE kind='reviews' AND entry=?",(key,)).fetchone():
        raise ReviewConflict('已归档，请先恢复')
    if not current and c.execute('SELECT count(*) FROM mi_reviews').fetchone()[0]>=500:raise ValueError('稿件数量已达上限')
    clean=[]
    existing_ids=None
    old_links={r.get('materialId') for r in old.get('rows',[])}
    for row in rows:
        if not isinstance(row,dict):raise ValueError('文案格式错误')
        text=row.get('text',''); visual=row.get('visual',''); source=row.get('source',''); status=row.get('status','pending')
        if any(not isinstance(v,str) or len(v)>limit for v,limit in [(text,2000),(visual,2000),(source,2000)]):raise ValueError('单条文字过长或格式错误')
        if status not in ('pending','adopt','discard'):raise ValueError('审核状态错误')
        # Agent may supply drafts, but may not make review decisions on behalf of owner.
        if agent and status!='pending':raise ValueError('Agent 候选必须是待审')
        # Pending Agent candidates are retained by default; only an authenticated human save confirms adoption.
        if not agent and status=='pending':status='adopt'
        item={'text':text,'visual':visual,'source':source,'status':status}
        mid=row.get('materialId','')
        if mid:
            if not isinstance(mid,str) or len(mid)>128:raise ValueError('素材编号无效')
            if existing_ids is None:existing_ids={i['id'] for i in json.loads(c.execute('SELECT payload FROM storage WHERE id=1').fetchone()[0])}
            if mid not in existing_ids and mid not in old_links:raise ValueError('原图素材不存在')
            item['materialId']=mid
        image=review_image(c,row)
        if image:item['image']=image
        clean.append(item)
    if agent and any(r['status']!='pending' for r in old.get('rows',[])):raise ReviewConflict('已有人工审核，不允许 Agent 整稿覆盖；请使用补图接口')
    cover=data.get('coverIndex',old.get('coverIndex'))
    notes=data.get('approvalNotes',old.get('approvalNotes',''))
    if cover is not None and (type(cover) is not int or not 0<=cover<len(clean) or clean[cover]['status']=='discard'):raise ValueError('首图必须是未丢弃的候选')
    if not isinstance(notes,str) or len(notes)>10000:raise ValueError('审批意见格式错误或过长')
    if agent and (cover is not None or notes or old.get('coverIndex') is not None or old.get('approvalNotes')):raise ReviewConflict('首图和审批意见仅由用户设置；Agent 请使用补图或补候选接口')
    if submit and (not any(r['status']=='adopt' for r in clean) or any(not r['text'].strip() for r in clean if r['status']=='adopt')):raise ValueError('请至少保留一条非空文案，并补全所有保留文案')
    item={'id':key,'revision':revision+1,'title':title,'body':body,'tags':tags,'rows':clean,'status':'submitted' if submit else 'draft','updated':int(time.time())}
    item.update(review_option_fields(data,old))
    item.update(coverIndex=cover,approvalNotes=notes)
    if submit:
        if cover is None:cover=next(i for i,r in enumerate(clean) if r['status']=='adopt')
        if clean[cover]['status']!='adopt':raise ValueError('提交的首图必须已采用')
        ordered=[clean[cover]]+[r for i,r in enumerate(clean) if i!=cover and r['status']=='adopt']
        item['final']={'title':title,'body':body,'tags':tags,'rows':ordered,'coverIndex':0,'coverSourceIndex':cover,'approvalNotes':notes}
        sync_adopted_materials(c,item['final']['rows'])
    elif old.get('final'):item['final']=old['final']
    c.execute('INSERT INTO mi_reviews VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,updated=excluded.updated',(key,json.dumps(item,ensure_ascii=False),item['updated']))
    return item

class Handler(BaseHTTPRequestHandler):
    def send(self,code,body,mime='application/json; charset=utf-8',cookie=None):
        self.send_response(code);self.send_header('Content-Type',mime);self.send_header('Content-Length',len(body));self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY');self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https: http:; connect-src 'self'; media-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        if cookie: self.send_header('Set-Cookie',cookie)
        self.end_headers()
        if self.command!='HEAD':self.wfile.write(body)
    def reply(self,code,data,cookie=None): return self.send(code,json.dumps(data,ensure_ascii=False).encode(),cookie=cookie)
    def error(self,code,msg): return self.reply(code,{'error':msg})
    def session_token(self):
        try:
            c=SimpleCookie(self.headers.get('Cookie',''));v=c[COOKIE].value if COOKIE in c else ''
            return v if len(v)==43 and all(ch.isascii() and (ch.isalnum() or ch in '-_') for ch in v) else None
        except (CookieError,ValueError): return None
    def identity(self,c=None):
        token=self.session_token()
        if not token:return None
        with db() as conn:
            row=(c or conn).execute('SELECT s.remembered,a.must_change FROM mi_sessions s CROSS JOIN mi_auth a WHERE s.token_hash=? AND s.expires>? AND a.id=1',(digest(token),int(time.time()))).fetchone()
        return row
    def cookie(self,token,remember,clear=False):
        suffix='; Path=/; Secure; HttpOnly; SameSite=Strict'
        return COOKIE+'='+token+suffix+('; Max-Age=0' if clear else '; Max-Age='+str(DAYS) if remember else '')
    def issue(self,c,remember):
        now=int(time.time());c.execute('DELETE FROM mi_sessions WHERE expires<=?',(now,))
        token=secrets.token_urlsafe(32);c.execute('INSERT INTO mi_sessions VALUES (?,?,?)',(digest(token),now+(DAYS if remember else 12*3600),int(remember)))
        # Bound the number of persistent device sessions.
        c.execute('DELETE FROM mi_sessions WHERE token_hash IN (SELECT token_hash FROM mi_sessions ORDER BY expires DESC LIMIT -1 OFFSET 30)')
        return self.cookie(token,remember)
    def require(self):
        identity=self.identity()
        if not identity:self.error(401,'请先登录');return False
        if identity[1]:self.error(403,'请先设置新密码');return False
        return True
    def image_reply(self,mime,data,key=None):
        if parse_qs(urlsplit(self.path).query).get('thumb')==['1']:
            try:return self.send(200,thumbnail(data,key),'image/webp')
            except (OSError,ValueError,Image.DecompressionBombError):return self.error(422,'无法预览原图')
        return self.send(200,data,mime)
    def file(self,path):
        p=(STATIC/path).resolve()
        if STATIC not in p.parents or not p.is_file():return self.error(404,'not found')
        mime=mimetypes.guess_type(p.name)[0] or 'application/octet-stream'
        data=p.read_bytes()
        if mime in ('image/jpeg','image/png','image/webp','image/gif'):return self.image_reply(mime,data)
        return self.send(200,data,mime)
    def same_origin(self):
        # All state-changing browser requests require a same-origin JSON fetch and custom header.
        return self.headers.get('Origin')==ORIGIN and self.headers.get('X-Mi-Request')=='1' and self.headers.get('Sec-Fetch-Site') in (None,'same-origin','none')
    def payload(self,max_size):
        if self.headers.get_content_type()!='application/json':raise ValueError('JSON required')
        n=int(self.headers.get('Content-Length','0'))
        if n<2 or n>max_size:raise ValueError('invalid size')
        return json.loads(self.rfile.read(n))
    def client_key(self):
        ip=self.client_address[0]
        if ip in ('127.0.0.1','::1'):
            x=self.headers.get('X-Forwarded-For','').split(',')[-1].strip()
            if x and len(x)<=64:ip=x
        return ip
    def permitted_attempt(self):
        now=time.monotonic();key=self.client_key()
        while GLOBAL and GLOBAL[0]<now-300:GLOBAL.popleft()
        for k in list(ATTEMPTS):
            q=ATTEMPTS[k]
            while q and q[0]<now-300:q.popleft()
            if not q:ATTEMPTS.pop(k,None)
        q=ATTEMPTS[key]
        if len(q)>=10 or len(GLOBAL)>=40:return False
        q.append(now);GLOBAL.append(now);return True
    def review_token(self,c):
        match=re.fullmatch(r'Bearer ([A-Za-z0-9_-]{43})',self.headers.get('Authorization',''))
        return bool(match and c.execute('SELECT 1 FROM mi_review_tokens WHERE token_hash=? AND expires>?',(digest(match.group(1)),int(time.time()))).fetchone())
    def agent_review(self,path):
        # Scoped credentials; no normal account privileges and no final submission.
        with AUTH_LOCK, db() as c:
            if not self.review_token(c):return self.error(401,'审核授权无效或过期')
            try:
                payload=self.payload(12*1024*1024)
                if not isinstance(payload,dict):raise ValueError('请求格式错误')
                c.execute('BEGIN IMMEDIATE')
                if path=='/api/agent/reviews':
                    rows=payload.get('items')
                    if not isinstance(rows,list) or not 1<=len(rows)<=20 or any(not isinstance(x,dict) for x in rows):raise ValueError('每批1—20份稿件')
                    items=[save_review(c,x,agent=True) for x in rows]
                else:
                    edits=payload.get('items')
                    if not isinstance(edits,list) or not 1<=len(edits)<=20:raise ValueError('每批1—20份稿件')
                    items=[]
                    for entry in edits:
                        if not isinstance(entry,dict):raise ValueError('请求格式错误')
                        row=c.execute('SELECT payload FROM mi_reviews WHERE id=?',(entry.get('id'),)).fetchone()
                        if not row:raise ValueError('稿件不存在')
                        item=json.loads(row[0])
                        if item['revision']!=entry.get('revision') or item['status']=='submitted':raise ReviewConflict('稿件已修改或已提交')
                        if path=='/api/agent/reviews/options':
                            if not {'titleOptions','bodyOptions'} & entry.keys() or set(entry)-{'id','revision','titleOptions','bodyOptions'}:raise ValueError('仅允许补充标题或正文候选')
                            item.update(review_option_fields(entry,item,merge=True))
                            item['revision']+=1;item['updated']=int(time.time())
                            c.execute('UPDATE mi_reviews SET payload=?,updated=? WHERE id=?',(json.dumps(item,ensure_ascii=False),item['updated'],item['id']))
                            items.append(item)
                            continue
                        patches=entry.get('rows')
                        if not isinstance(patches,list) or not 1<=len(patches)<=60:raise ValueError('补图列表格式错误')
                        for patch in patches:
                            if not isinstance(patch,dict):raise ValueError('补图格式错误')
                            idx=patch.get('index')
                            if type(idx) is not int or not 0<=idx<len(item['rows']):raise ValueError('行号无效')
                            image=review_image(c,patch)
                            if not image:raise ValueError('请选择原图')
                            item['rows'][idx]['image']=image
                            if patch.get('materialId') and not item['rows'][idx].get('materialId'):item['rows'][idx]['materialId']=patch['materialId']
                        item['revision']+=1;item['updated']=int(time.time())
                        c.execute('UPDATE mi_reviews SET payload=?,updated=? WHERE id=?',(json.dumps(item,ensure_ascii=False),item['updated'],item['id']))
                        items.append(item)
                c.commit()
                return self.reply(200,{'items':items})
            except ReviewConflict as e:c.rollback();return self.error(409,str(e))
            except (ValueError,TypeError,KeyError,AttributeError) as e:c.rollback();return self.error(400,str(e))
            except OSError as e:c.rollback();return self.error(507,str(e))
    def analytics_token(self,c):
        match=re.fullmatch(r'Bearer ([A-Za-z0-9_-]{43})',self.headers.get('Authorization',''))
        return bool(match and c.execute('SELECT 1 FROM mi_analytics_tokens WHERE token_hash=? AND expires>?',(digest(match.group(1)),int(time.time()))).fetchone())
    def analytics_get(self,path,agent=False):
        with db() as c:
            if agent and not self.analytics_token(c):return self.error(401,'数据授权无效或过期')
            if not agent and not self.require():return
            q=parse_qs(urlsplit(self.path).query);scope=q.get('scope',['unknown'])[0]
            try:
                if path.endswith('/overview'):return self.reply(200,analytics.overview(c,scope))
                if path.endswith('/history'):return self.reply(200,{'items':analytics.history(c,q.get('note_id',[''])[0],scope)})
                if not agent and path.endswith('/experiments'):return self.reply(200,{'items':analytics.experiments(c,q.get('note_id',[''])[0])})
                return self.error(404,'not found')
            except ValueError as e:return self.error(400,str(e))
    def analytics_write(self,path,agent=False):
        with AUTH_LOCK, db() as c:
            if agent:
                if not self.analytics_token(c):return self.error(401,'数据授权无效或过期')
                if not path.endswith('/ingest'):return self.error(404,'not found')
            elif not self.same_origin():return self.error(403,'请求来源不正确')
            elif not self.require():return
            try:
                data=self.payload(2*1024*1024)
                if not isinstance(data,dict):raise ValueError('请求格式错误')
                c.execute('BEGIN IMMEDIATE')
                if path.endswith('/ingest'):result=analytics.ingest(c,data)
                elif path.endswith('/experiments'):result=analytics.add_experiment(c,data)
                elif path.endswith('/bind'):
                    analytics.bind(c,data);result={'ok':True}
                elif path.endswith('/token'):
                    c.execute('DELETE FROM mi_analytics_tokens')
                    result={'ok':True}
                    if data.get('revoke') is not True:
                        token=secrets.token_urlsafe(32);expires=int(time.time())+30*86400
                        c.execute('INSERT INTO mi_analytics_tokens VALUES (?,?)',(digest(token),expires))
                        result={'token':token,'expires':expires}
                else:return self.error(404,'not found')
                c.commit();return self.reply(200,result)
            except (ValueError,TypeError,KeyError,OverflowError) as e:
                c.rollback();return self.error(400,str(e))
    def do_HEAD(self):
        path=unquote(urlsplit(self.path).path)
        if re.fullmatch(r'/api/(?:agent/)?videos/[a-f0-9]{32}/(?:file|preview)/(?:source|reference|result-[1-9][0-9]*)',path):return self.do_GET()
        return self.error(404,'not found')
    def do_GET(self):
        path=unquote(urlsplit(self.path).path)
        if path=='/healthz':return self.reply(200,{'ok':True})
        if path=='/api/auth/session':
            i=self.identity();return self.reply(200,{'authenticated':bool(i),'mustChange':bool(i and i[1])})
        if path in ('/','/index.html','/login','/account'):
            i=self.identity()
            return self.file('index.html' if path in ('/','/index.html') and i and not i[1] else 'login.html')
        if path=='/api/agent/videos' or path.startswith('/api/agent/videos/'):
            if not video_jobs.worker_authorized(self,db):return self.error(401,'视频执行授权无效或过期')
            return video_jobs.handle_get(self,db,DB,path.replace('/api/agent/videos','/api/videos',1),agent=True)
        if path=='/api/videos' or path.startswith('/api/videos/'):
            if not self.require():return
            return video_jobs.handle_get(self,db,DB,path)
        if path.startswith('/api/agent/analytics/'):return self.analytics_get(path,True)
        if path.startswith('/api/analytics/'):return self.analytics_get(path)
        if path.startswith('/api/agent/'):
            with db() as c:
                if not self.review_token(c):return self.error(401,'审核授权无效或过期')
            if path=='/api/agent/reviews':path='/api/reviews'
            elif path=='/api/agent/catalog':path='/api/catalog'
            elif path.startswith('/api/agent/reviews/image/'):
                key=path.rsplit('/',1)[-1]
                ref='/api/images/'+key
                with db() as c:
                    found=any(ref==r.get('image') for (raw,) in c.execute('SELECT payload FROM mi_reviews') for r in json.loads(raw).get('rows',[]))
                    if not found:return self.error(404,'not found')
                path=ref
            elif path.startswith('/api/agent/catalog/image/'):path=path.replace('/api/agent/catalog/','/api/catalog/',1)
            else:return self.error(404,'not found')
        elif not self.require():return
        if path=='/api/reviews':
            with db() as c:
                archived=dict(c.execute("SELECT entry,archived FROM mi_archive WHERE kind=?",("reviews",)))
                rows=[json.loads(r[0]) for r in c.execute('SELECT payload FROM mi_reviews ORDER BY updated DESC,rowid DESC LIMIT 500')]
            for item in rows:
                if item['id'] in archived:item['archivedAt']=archived[item['id']]
            return self.reply(200,{'items':rows})
        if path=='/api/posts':
            with db() as c:
                archived=dict(c.execute("SELECT entry,archived FROM mi_archive WHERE kind=?",("posts",)))
                posts=[json.loads(row[0]) for row in c.execute('SELECT payload FROM mi_posts ORDER BY created DESC,rowid DESC LIMIT 5000')]
            for item in posts:
                if item['id'] in archived:item['archivedAt']=archived[item['id']]
            return self.reply(200,{'items':posts})
        if path.startswith('/api/posts/') and path.endswith('/download'):
            post_id=path[len('/api/posts/'):-len('/download')]
            if not re.fullmatch('[a-f0-9-]{36}',post_id):return self.error(404,'not found')
            with db() as c:
                row=c.execute('SELECT payload FROM mi_posts WHERE id=?',(post_id,)).fetchone()
                if not row:return self.error(404,'not found')
                post=json.loads(row[0])
                with tempfile.TemporaryFile() as tmp:
                    with zipfile.ZipFile(tmp,'w',compression=zipfile.ZIP_STORED) as archive:
                        for n,path in enumerate(post['images'],1):
                            img=c.execute('SELECT mime,image FROM mi_images WHERE id=?',(path.rsplit('/',1)[-1],)).fetchone()
                            if not img:return self.error(404,'帖子图片缺失')
                            ext={'image/jpeg':'jpg','image/png':'png','image/webp':'webp','image/gif':'gif'}.get(img[0],'img')
                            archive.writestr(f'{n:02d}.{ext}',img[1])
                        archive.writestr('caption.txt',post['title']+'\n\n'+post['body']+'\n\n'+' '.join('#'+t for t in post['tags']))
                    size=tmp.tell();tmp.seek(0)
                    self.send_response(200);self.send_header('Content-Type','application/zip');self.send_header('Content-Length',str(size));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Disposition','attachment; filename="mi-post-'+post_id+'.zip"');self.end_headers();shutil.copyfileobj(tmp,self.wfile,65536)
            return
        if path=='/api/items/trash':
            with db() as c:rows=[dict(json.loads(payload),trashedAt=at) for payload,at in c.execute('SELECT payload,trashed_at FROM mi_trash ORDER BY trashed_at DESC,rowid DESC')]
            return self.reply(200,{'items':compact_items(rows) if parse_qs(urlsplit(self.path).query).get('compact')==['1'] else rows})
        if path=='/api/storage':
            disk=shutil.disk_usage(DB.parent)
            with db() as c:
                page=c.execute('PRAGMA page_size').fetchone()[0];pages=c.execute('PRAGMA page_count').fetchone()[0];free=c.execute('PRAGMA freelist_count').fetchone()[0]
                count,image_bytes=c.execute('SELECT count(*),coalesce(sum(length(image)),0) FROM mi_images').fetchone()
            return self.reply(200,{'diskTotal':disk.total,'diskAvailable':disk.free,'dbAllocated':pages*page,'dbUsed':(pages-free)*page,'dbReusable':free*page,'uploadedImages':count,'uploadedBytes':image_bytes,'quota':STORAGE_LIMIT})
        if path=='/api/catalog':
            with db() as c: items=json.loads(c.execute('SELECT payload FROM storage WHERE id=1').fetchone()[0])
            params=parse_qs(urlsplit(self.path).query)
            try: offset=max(0,int(params.get('offset',['0'])[0]));limit=max(1,min(5000,int(params.get('limit',['50'])[0])))
            except ValueError:return self.error(400,'invalid pagination')
            category=params.get('category',[''])[0];status=params.get('status',[''])[0];cover=params.get('cover',[''])[0]
            items=[i for i in items if (not category or i.get('category')==category) and (not status or i.get('status')==status) and (cover!='1' or i.get('cover') is True)]
            total=len(items)
            fields=('id','text','category','status','cover','tags','notes','title','author','likes','saves','followers','created','source','url','page','visual')
            rows=[]
            for i in items[offset:offset+limit]:
                row={k:i[k] for k in fields if k in i and i[k] not in (None,'',[])}
                row['hasImage']=bool(i.get('image'));row['imageRef']=('/api/agent/catalog/image/' if urlsplit(self.path).path.startswith('/api/agent/') else '/api/catalog/image/')+quote(i['id'],safe='') if i.get('image') else None;rows.append(row)
            return self.reply(200,{'version':1,'count':total,'offset':offset,'nextOffset':offset+len(rows) if offset+len(rows)<total else None,'items':rows})
        if path.startswith('/api/catalog/image/'):
            item_id=path[len('/api/catalog/image/'):]
            with db() as c: items=json.loads(c.execute('SELECT payload FROM storage WHERE id=1').fetchone()[0])
            image=next((i.get('image','') for i in items if i.get('id')==item_id),'')
            if not isinstance(image,str):return self.error(404,'not found')
            if image.startswith('ref/'):return self.file(image)
            if image.startswith('data:image/'):
                try:
                    head,raw=image.split(',',1);mime=head[5:].split(';',1)[0]
                    if mime not in ('image/jpeg','image/png','image/webp','image/gif'):raise ValueError()
                    return self.image_reply(mime,base64.b64decode(raw,validate=True))
                except (ValueError,TypeError):return self.error(404,'not found')
            if image.startswith('/api/images/'):path=image
            else:return self.error(404,'not found')
        if path.startswith('/api/legacy-image/'):
            parts=path[len('/api/legacy-image/'):].split('/',1)
            if len(parts)!=2 or not re.fullmatch('[a-f0-9]{64}',parts[0]):return self.error(404,'not found')
            key,item_id=parts
            image=inline_image(item_id)
            if not isinstance(image,str) or not image.startswith('data:image/') or hashlib.sha256(image.encode()).hexdigest()!=key:return self.error(404,'not found')
            try:
                head,raw=image.split(',',1);mime=head[5:].split(';',1)[0]
                if mime not in ('image/jpeg','image/png','image/webp','image/gif'):raise ValueError()
                return self.image_reply(mime,base64.b64decode(raw,validate=True))
            except (ValueError,TypeError):return self.error(404,'not found')
        if path.startswith('/api/images/'):
            key=path.rsplit('/',1)[-1]
            if not re.fullmatch('[a-f0-9]{64}',key):return self.error(404,'not found')
            with db() as c:
                if parse_qs(urlsplit(self.path).query).get('thumb')==['1']:
                    hit=c.execute('SELECT t.image FROM mi_thumbnails t JOIN mi_images i ON i.id=t.id WHERE t.id=?',(key,)).fetchone()
                    if hit:return self.send(200,hit[0],'image/webp')
                row=c.execute('SELECT mime,image FROM mi_images WHERE id=?',(key,)).fetchone()
            if not row:return self.error(404,'not found')
            return self.image_reply(row[0],row[1],key)
        if path=='/api/items':
            with db() as c:payload=c.execute('SELECT payload FROM storage WHERE id=1').fetchone()[0]
            if parse_qs(urlsplit(self.path).query).get('compact')==['1']:return self.reply(200,compact_items(json.loads(payload)))
            return self.send(200,payload.encode())
        return self.file(path.lstrip('/'))
    def agent_post(self):
        header=self.headers.get('Authorization','');match=re.fullmatch(r'Bearer ([A-Za-z0-9_-]{43})',header)
        if not match:return self.error(401,'需要专用上传授权')
        key=digest(match.group(1));now=int(time.time())
        with db() as c:
            if not c.execute('SELECT 1 FROM mi_ingest_tokens WHERE token_hash=? AND expires>?',(key,now)).fetchone():return self.error(401,'上传授权无效或过期')
        try:
            size=int(self.headers.get('Content-Length','0'))
            if self.headers.get_content_type()!='application/zip' or not 10<=size<=128*1024*1024:raise ValueError('上传包必须是128MB以内的ZIP')
            if shutil.disk_usage(DB.parent).free-size<MIN_DISK_FREE:raise OSError('服务器空间不足')
            with tempfile.TemporaryFile(dir=DB.parent) as tmp:
                left=size
                while left:
                    block=self.rfile.read(min(65536,left))
                    if not block:raise ValueError('上传包不完整')
                    tmp.write(block);left-=len(block)
                tmp.seek(0)
                with zipfile.ZipFile(tmp) as z:
                    infos=z.infolist();names=[i.filename for i in infos]
                    if len(infos)>31 or len(names)!=len(set(names)) or 'post.json' not in names or z.getinfo('post.json').file_size>65536:raise ValueError('上传包结构不正确')
                    manifest=json.loads(z.read('post.json'));fields=post_fields(manifest)
                    files=manifest.get('images')
                    if not isinstance(files,list) or not 1<=len(files)<=30 or any(not isinstance(f,str) or not re.fullmatch(r'[A-Za-z0-9_-]+\.(png|jpe?g|webp|gif)',f,re.I) for f in files) or set(names)!=set(files)|{'post.json'}:raise ValueError('图片文件列表不正确')
                    with AUTH_LOCK, db() as c:
                        c.execute('BEGIN IMMEDIATE')
                        if not c.execute('SELECT 1 FROM mi_ingest_tokens WHERE token_hash=? AND expires>?',(key,int(time.time()))).fetchone():return self.error(401,'上传授权无效或过期')
                        images=[]
                        for f in files:
                            info=z.getinfo(f)
                            if not 10<=info.file_size<=8*1024*1024:raise ValueError('单张图片超过8MB或文件无效')
                            mime={'.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp','.gif':'image/gif'}[Path(f.lower()).suffix]
                            with z.open(info) as file:data=file.read(8*1024*1024+1)
                            images.append(write_image(c,mime,data))
                        post=save_post(c,fields,images)
                        c.execute('DELETE FROM mi_ingest_tokens WHERE token_hash=?',(key,))
                    return self.reply(201,{'ok':True,'id':post['id'],'count':len(images)})
        except (zipfile.BadZipFile,ValueError,TypeError,KeyError,UnicodeError,RuntimeError,AttributeError):return self.error(400,'上传包或图片无效，请检查清单及格式')
        except OSError:return self.error(507,'服务器空间不足')
    def do_POST(self):
        path=urlsplit(self.path).path
        if path.startswith('/api/agent/videos/'):
            if not video_jobs.worker_authorized(self,db):return self.error(401,'视频执行授权无效或过期')
            return video_jobs.handle_post(self,db,DB,MIN_DISK_FREE,path.replace('/api/agent/videos','/api/videos',1),agent=True)
        if path.startswith('/api/agent/analytics/'):return self.analytics_write(path,True)
        if path.startswith('/api/analytics/'):return self.analytics_write(path)
        if path=='/api/agent/posts':return self.agent_post()
        if path in ('/api/agent/reviews','/api/agent/reviews/images','/api/agent/reviews/options'):return self.agent_review(path)
        if not self.same_origin():return self.error(403,'请求来源不正确')
        if path.startswith('/api/videos/'):
            if not self.require():return
            return video_jobs.handle_post(self,db,DB,MIN_DISK_FREE,path)
        if path=='/api/images':
            if not self.require():return
            try:
                n=int(self.headers.get('Content-Length','0'));mime=self.headers.get_content_type()
                if n<10 or n>8*1024*1024:raise ValueError()
                data=self.rfile.read(n)
                valid=(mime=='image/png' and data.startswith(b'\x89PNG\r\n\x1a\n')) or (mime=='image/jpeg' and data.startswith(b'\xff\xd8\xff')) or (mime=='image/webp' and data[:4]==b'RIFF' and data[8:12]==b'WEBP') or (mime=='image/gif' and data[:6] in (b'GIF87a',b'GIF89a'))
                if len(data)!=n or not valid:raise ValueError()
            except (ValueError,TypeError):return self.error(400,'请选择 PNG、JPEG、WebP 或 GIF 图片，单张不超过 8MB')
            with AUTH_LOCK:
                if not self.require():return
                try:
                    with db() as c:image=write_image(c,mime,data)
                except OSError as e:return self.error(507,str(e))
                except ValueError as e:return self.error(400,str(e))
            return self.reply(200,{'image':image})
        try:data=self.payload(512*1024 if path=='/api/reviews' else 65536 if path in ('/api/items/delete','/api/items/restore','/api/items/purge','/api/posts') else 8192)
        except (ValueError,TypeError,UnicodeError):return self.error(400,'请求格式错误')
        if not isinstance(data,dict):return self.error(400,'请求格式错误')
        with AUTH_LOCK:
            if path=='/api/archive':
                if not self.require():return
                entries=data.get('entries')
                if type(data.get('archive')) is not bool or not isinstance(entries,list) or not 1<=len(entries)<=50:
                    return self.error(400,'请选择 1 到 50 项')
                with db() as c:
                    c.execute('BEGIN IMMEDIATE')
                    keys=[]
                    for e in entries:
                        if not isinstance(e,dict) or e.get('kind') not in ('posts','reviews') or not isinstance(e.get('id'),str):
                            return self.error(400,'无效记录')
                        kind,key=e['kind'],e['id']
                        row=c.execute('SELECT payload FROM mi_'+kind+' WHERE id=?',(key,)).fetchone()
                        item=json.loads(row[0]) if row else {}
                        if not row or (kind=='reviews' and (item.get('status')!='submitted' or item.get('revision')!=e.get('revision'))):
                            return self.error(409,'稿件已变化，请刷新')
                        keys.append((kind,key))
                    if data['archive']:
                        c.executemany("INSERT OR IGNORE INTO mi_archive VALUES (?,?,?)",[(k,i,int(time.time())) for k,i in keys])
                    else:c.executemany('DELETE FROM mi_archive WHERE kind=? AND entry=?',keys)
                return self.reply(200,{'ok':True})
            if path=='/api/review-token':
                if not self.require():return
                with db() as c:
                    c.execute('DELETE FROM mi_review_tokens')
                    if data.get('revoke') is True:return self.reply(200,{'ok':True})
                    token=secrets.token_urlsafe(32)
                    expires=int(time.time())+30*86400
                    c.execute('INSERT INTO mi_review_tokens VALUES (?,?)',(digest(token),expires))
                return self.reply(200,{'token':token,'expires':expires})
            if path=='/api/reviews':
                if not self.require():return
                try:
                    with db() as c:
                        c.execute('BEGIN IMMEDIATE')
                        item=save_review(c,data)
                    return self.reply(200,{'item':item})
                except ReviewConflict as e:return self.error(409,str(e))
                except (ValueError,TypeError) as e:return self.error(400,str(e))
                except OSError as e:return self.error(507,str(e))
            if path=='/api/posts':
                if not self.require():return
                try:
                    with db() as c:post=save_post(c,post_fields(data),data.get('images'))
                except ValueError as e:return self.error(400,str(e))
                return self.reply(201,{'ok':True,'item':post})
            if path=='/api/posts/delete':
                if not self.require():return
                post_id=data.get('id')
                if not isinstance(post_id,str):return self.error(400,'请选择帖子')
                with db() as c:
                    c.execute('BEGIN IMMEDIATE')
                    row=c.execute('SELECT payload FROM mi_posts WHERE id=?',(post_id,)).fetchone()
                    if not row:return self.error(404,'帖子不存在')
                    post=json.loads(row[0]);c.execute('DELETE FROM mi_posts WHERE id=?',(post_id,));gc_images(c,post['images'])
                return self.reply(200,{'ok':True})
            if path=='/api/items/mark':
                if not self.require():return
                item_id=data.get('id')
                if not isinstance(item_id,str) or not item_id or len(item_id)>128 or not set(data)<= {'id','status','cover'} or not ({'status','cover'} & set(data)):return self.error(400,'请选择素材及标记')
                if 'status' in data and data['status'] not in ('pending','favorite','queue','adopted','done','skip'):return self.error(400,'状态不正确')
                if 'cover' in data and not isinstance(data['cover'],bool):return self.error(400,'封面标记不正确')
                with db() as c:
                    c.execute('BEGIN IMMEDIATE')
                    items=json.loads(c.execute('SELECT payload FROM storage WHERE id=1').fetchone()[0])
                    item=next((i for i in items if i['id']==item_id),None)
                    if item is None:return self.error(404,'素材不存在，请刷新')
                    for key in ('status','cover'):
                        if key in data:item[key]=data[key]
                    c.execute('UPDATE storage SET payload=? WHERE id=1',(json.dumps(items,ensure_ascii=False),))
                return self.reply(200,{'ok':True})
            if path in ('/api/items/delete','/api/items/restore','/api/items/purge'):
                if not self.require():return
                ids=data.get('ids')
                if not isinstance(ids,list) or not ids or len(ids)>500 or any(not isinstance(i,str) or not i or len(i)>128 for i in ids):return self.error(400,'请选择素材')
                wanted=set(ids)
                with db() as c:
                    c.execute('BEGIN IMMEDIATE')
                    items=json.loads(c.execute('SELECT payload FROM storage WHERE id=1').fetchone()[0])
                    if path=='/api/items/delete':
                        changed=[i for i in items if i['id'] in wanted];items=[i for i in items if i['id'] not in wanted]
                        now=int(time.time())
                        c.executemany('INSERT OR REPLACE INTO mi_trash VALUES (?,?,?)',[(i['id'],json.dumps(i,ensure_ascii=False),now) for i in changed])
                        c.executemany('INSERT OR IGNORE INTO mi_deleted VALUES (?,?)',[(i['id'],now) for i in changed])
                        c.execute('UPDATE storage SET payload=? WHERE id=1',(json.dumps(items,ensure_ascii=False),))
                    else:
                        changed=[json.loads(payload) for item_id,payload in c.execute('SELECT id,payload FROM mi_trash') if item_id in wanted]
                        if path=='/api/items/restore':
                            if len(items)+len(changed)>5000:return self.error(409,'素材库达到5000条上限，暂时无法恢复')
                            existing={i['id'] for i in items};items=[i for i in changed if i['id'] not in existing]+items
                            c.executemany('DELETE FROM mi_deleted WHERE id=?',[(i['id'],) for i in changed])
                            c.execute('UPDATE storage SET payload=? WHERE id=1',(json.dumps(items,ensure_ascii=False),))
                        c.executemany('DELETE FROM mi_trash WHERE id=?',[(i['id'],) for i in changed])
                        if path=='/api/items/purge':gc_images(c,[i.get('image') for i in changed],items)
                    compact=path=='/api/items/delete' and data.get('compact') is True
                    if not compact:trash=[dict(json.loads(payload),trashedAt=at) for payload,at in c.execute('SELECT payload,trashed_at FROM mi_trash ORDER BY trashed_at DESC,rowid DESC')]
                if compact:return self.reply(200,{'ok':True,'changed':len(changed)})
                return self.reply(200,{'ok':True,'changed':len(changed),'items':compact_items(items) if data.get('compactData') is True else items,'trash':compact_items(trash) if data.get('compactData') is True else trash})
            if path=='/api/auth/login':
                username=data.get('username');p=data.get('password');remember=data.get('remember') is True
                if not isinstance(username,str) or len(username)>128 or not password_ok(p):return self.error(400,'请输入用户名和密码')
                if not self.permitted_attempt():return self.error(429,'尝试次数过多，请稍后再试')
                with db() as c:
                    salt,verifier,must=c.execute('SELECT salt,verifier,must_change FROM mi_auth WHERE id=1').fetchone()
                    good=hmac.compare_digest(derive(p,salt),verifier) and hmac.compare_digest(username.encode(),USER.encode())
                    if not good:return self.error(401,'用户名或密码错误')
                    old=self.session_token()
                    if old:c.execute('DELETE FROM mi_sessions WHERE token_hash=?',(digest(old),))
                    ck=self.issue(c,remember)
                return self.reply(200,{'ok':True,'mustChange':bool(must)},ck)
            if path=='/api/auth/logout':
                token=self.session_token()
                if token:
                    with db() as c:c.execute('DELETE FROM mi_sessions WHERE token_hash=?',(digest(token),))
                return self.reply(200,{'ok':True},self.cookie('',False,True))
            if path=='/api/auth/change-password':
                identity=self.identity()
                if not identity:return self.error(401,'请先登录')
                old=data.get('currentPassword');new=data.get('newPassword')
                if not password_ok(old) or not password_ok(new) or len(new)<MIN or new==old:return self.error(400,'新密码至少12位，且不得与原密码相同')
                if not self.permitted_attempt():return self.error(429,'尝试次数过多，请稍后再试')
                with db() as c:
                    salt,verifier,_=c.execute('SELECT salt,verifier,must_change FROM mi_auth WHERE id=1').fetchone()
                    if not hmac.compare_digest(derive(old,salt),verifier):return self.error(401,'旧密码不正确')
                    s=secrets.token_bytes(24);c.execute('UPDATE mi_auth SET salt=?,verifier=?,must_change=0 WHERE id=1',(s,derive(new,s)))
                    c.execute('DELETE FROM mi_sessions');c.execute('DELETE FROM mi_review_tokens');c.execute('DELETE FROM mi_analytics_tokens');video_jobs.revoke_worker(c);ck=self.issue(c,bool(identity[0]))
                return self.reply(200,{'ok':True},ck)
        return self.error(404,'not found')
    def do_PUT(self):
        if not self.require():return
        if urlsplit(self.path).path!='/api/items':return self.error(404,'not found')
        if not self.same_origin():return self.error(403,'请求来源不正确')
        try:
            data=self.payload(40*1024*1024)
            if not isinstance(data,list) or len(data)>5000 or any(not isinstance(i,dict) or not isinstance(i.get('text'),str) or not isinstance(i.get('id'),str) for i in data):raise ValueError('invalid items')
            if len(set(i['id'] for i in data))!=len(data):raise ValueError('duplicate id')
        except (ValueError,TypeError,UnicodeError):return self.error(400,'invalid payload')
        with AUTH_LOCK:
            if not self.require():return
            with db() as c:
                deleted={row[0] for row in c.execute('SELECT id FROM mi_deleted')}
                if any(i['id'] in deleted for i in data):return self.error(409,'有素材已在其他设备删除，请刷新后再操作')
                if any(isinstance(i.get('image'),str) and i['image'].startswith('/api/legacy-image/') for i in data):
                    old={i['id']:i for i in json.loads(c.execute('SELECT payload FROM storage WHERE id=1').fetchone()[0])}
                    for i in data:
                        if isinstance(i.get('image'),str) and i['image'].startswith('/api/legacy-image/'):
                            prev=old.get(i['id'])
                            if not prev or legacy_ref(prev)!=i['image']:return self.error(409,'原图已在其他设备修改，请刷新后重试')
                            i['image']=prev['image']
                c.execute('UPDATE storage SET payload=? WHERE id=1',(json.dumps(data,ensure_ascii=False),))
        return self.reply(200,{'ok':True})
    def log_message(self,format,*args): print(self.address_string(),format%args,flush=True)

if __name__=='__main__':
    init()
    video_jobs.initialize_previews(db,DB,MIN_DISK_FREE)
    ThreadingHTTPServer((os.getenv('BIND','127.0.0.1'),PORT),Handler).serve_forever()
