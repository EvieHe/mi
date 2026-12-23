from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
import base64, hmac, json, mimetypes, os, sqlite3
from urllib.parse import urlsplit, unquote
ROOT=Path(__file__).resolve().parent
STATIC=ROOT/'static'
DB=Path(os.getenv('MI_DB',str(ROOT/'data'/'mi.sqlite3')))
PASSWORD=os.getenv('MI_PASSWORD','')
USER=os.getenv('MI_USER','mi')
PORT=int(os.getenv('PORT','8765'))
if len(PASSWORD)<12: raise SystemExit('Set MI_PASSWORD to a private password of at least 12 characters.')
DB.parent.mkdir(parents=True,exist_ok=True)
with sqlite3.connect(DB) as c:
    c.execute('CREATE TABLE IF NOT EXISTS storage (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)')
    c.execute('INSERT OR IGNORE INTO storage VALUES (1, ?)',((ROOT/'seed.json').read_text(encoding='utf8'),))
class Handler(BaseHTTPRequestHandler):
    def auth(self):
        wanted='Basic '+base64.b64encode((USER+':'+PASSWORD).encode()).decode()
        if hmac.compare_digest(self.headers.get('Authorization',''),wanted):return True
        self.send_response(401);self.send_header('WWW-Authenticate','Basic realm="Mi Material Studio", charset="UTF-8"');self.send_header('Cache-Control','no-store');self.end_headers();return False
    def send(self,code,body,mime='application/json; charset=utf-8'):
        self.send_response(code);self.send_header('Content-Type',mime);self.send_header('Content-Length',len(body));self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY');self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https: http:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        self.end_headers();self.wfile.write(body)
    def do_GET(self):
        path=unquote(urlsplit(self.path).path)
        if path=='/healthz':return self.send(200,b'{"ok":true}')
        if not self.auth():return
        if path=='/api/items':
            with sqlite3.connect(DB) as c: payload=c.execute('SELECT payload FROM storage WHERE id=1').fetchone()[0]
            return self.send(200,payload.encode())
        if path=='/':path='/index.html'
        file=(STATIC/path.lstrip('/')).resolve()
        if STATIC not in file.parents or not file.is_file():return self.send(404,b'{"error":"not found"}')
        return self.send(200,file.read_bytes(),mimetypes.guess_type(file.name)[0] or 'application/octet-stream')
    def do_PUT(self):
        if not self.auth():return
        if urlsplit(self.path).path!='/api/items':return self.send(404,b'{"error":"not found"}')
        if self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none'):return self.send(403,b'{"error":"cross-origin request"}')
        if self.headers.get_content_type()!='application/json':return self.send(415,b'{"error":"JSON required"}')
        try:
            length=int(self.headers.get('Content-Length','0'))
            if length<2 or length>40*1024*1024:raise ValueError('invalid size')
            payload=json.loads(self.rfile.read(length))
            if not isinstance(payload,list) or len(payload)>5000 or any(not isinstance(i,dict) or not isinstance(i.get('text'),str) or not isinstance(i.get('id'),str) for i in payload):raise ValueError('invalid items')
            if len(set(i['id'] for i in payload))!=len(payload):raise ValueError('duplicate id')
        except (ValueError,TypeError,UnicodeError):return self.send(400,b'{"error":"invalid payload"}')
        with sqlite3.connect(DB) as c:c.execute('UPDATE storage SET payload=? WHERE id=1',(json.dumps(payload,ensure_ascii=False),))
        return self.send(200,b'{"ok":true}')
    def log_message(self,format,*args): print(self.address_string(),format%args,flush=True)
ThreadingHTTPServer((os.getenv('BIND','127.0.0.1'),PORT),Handler).serve_forever()
