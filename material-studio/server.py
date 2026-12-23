from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from http.cookies import SimpleCookie, CookieError
from urllib.parse import urlsplit, unquote
import hashlib, hmac, json, mimetypes, os, secrets, sqlite3, threading, time
from collections import defaultdict, deque
ROOT=Path(__file__).resolve().parent
STATIC=ROOT/'static'
DB=Path(os.getenv('MI_DB',str(ROOT/'data'/'mi.sqlite3')))
USER=os.getenv('MI_USER','mi')
PORT=int(os.getenv('PORT','8765'))
ORIGIN=os.getenv('MI_ORIGIN','https://mi.eviehe.cn')
COOKIE='__Host-mi_session'
MIN=12
DAYS=30*86400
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
        c.execute('CREATE TABLE IF NOT EXISTS mi_auth (id INTEGER PRIMARY KEY CHECK(id=1), salt BLOB NOT NULL, verifier BLOB NOT NULL, must_change INTEGER NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS mi_sessions (token_hash TEXT PRIMARY KEY, expires INTEGER NOT NULL, remembered INTEGER NOT NULL)')
        if not c.execute('SELECT 1 FROM mi_auth WHERE id=1').fetchone():
            p=os.getenv('MI_PASSWORD','')
            if not password_ok(p): raise SystemExit('Set a nonempty private bootstrap password.')
            salt=secrets.token_bytes(24)
            c.execute('INSERT INTO mi_auth VALUES (1,?,?,?)',(salt,derive(p,salt),int(len(p)<MIN)))

class Handler(BaseHTTPRequestHandler):
    def send(self,code,body,mime='application/json; charset=utf-8',cookie=None):
        self.send_response(code);self.send_header('Content-Type',mime);self.send_header('Content-Length',len(body));self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY');self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https: http:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        if cookie: self.send_header('Set-Cookie',cookie)
        self.end_headers();self.wfile.write(body)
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
    def file(self,path):
        p=(STATIC/path).resolve()
        if STATIC not in p.parents or not p.is_file():return self.error(404,'not found')
        return self.send(200,p.read_bytes(),mimetypes.guess_type(p.name)[0] or 'application/octet-stream')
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
    def do_GET(self):
        path=unquote(urlsplit(self.path).path)
        if path=='/healthz':return self.reply(200,{'ok':True})
        if path=='/api/auth/session':
            i=self.identity();return self.reply(200,{'authenticated':bool(i),'mustChange':bool(i and i[1])})
        if path in ('/','/index.html','/login','/account'):
            i=self.identity()
            return self.file('index.html' if path in ('/','/index.html') and i and not i[1] else 'login.html')
        if not self.require():return
        if path=='/api/items':
            with db() as c:payload=c.execute('SELECT payload FROM storage WHERE id=1').fetchone()[0]
            return self.send(200,payload.encode())
        return self.file(path.lstrip('/'))
    def do_POST(self):
        path=urlsplit(self.path).path
        if not self.same_origin():return self.error(403,'请求来源不正确')
        try:data=self.payload(8192)
        except (ValueError,TypeError,UnicodeError):return self.error(400,'请求格式错误')
        if not isinstance(data,dict):return self.error(400,'请求格式错误')
        with AUTH_LOCK:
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
                    c.execute('DELETE FROM mi_sessions');ck=self.issue(c,bool(identity[0]))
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
            with db() as c:c.execute('UPDATE storage SET payload=? WHERE id=1',(json.dumps(data,ensure_ascii=False),))
        return self.reply(200,{'ok':True})
    def log_message(self,format,*args): print(self.address_string(),format%args,flush=True)

if __name__=='__main__':
    init()
    ThreadingHTTPServer((os.getenv('BIND','127.0.0.1'),PORT),Handler).serve_forever()
