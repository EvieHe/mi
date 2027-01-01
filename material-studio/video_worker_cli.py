"""Video-only Agent client. Supply a private owner-authorized token file. Never log or return tokens."""
import argparse,json,os,re,sys,urllib.request,urllib.error
from pathlib import Path

def main():
 p=argparse.ArgumentParser();p.add_argument('--token-file',default=os.getenv('MI_VIDEO_TOKEN_FILE'));p.add_argument('--base',default='https://mi.eviehe.cn')
 sub=p.add_subparsers(dest='action',required=True)
 sub.add_parser('list')
 x=sub.add_parser('transition');x.add_argument('id');x.add_argument('revision',type=int);x.add_argument('operation');x.add_argument('--data',default='{}')
 x=sub.add_parser('download');x.add_argument('id');x.add_argument('key');x.add_argument('output',type=Path)
 x=sub.add_parser('upload-result');x.add_argument('id');x.add_argument('revision',type=int);x.add_argument('file',type=Path)
 args=p.parse_args()
 if args.base!='https://mi.eviehe.cn':p.error('production target is fixed; use tests for alternate servers')
 if not args.token_file:p.error('private credential file required')
 key=Path(args.token_file).read_text().strip()
 if not re.fullmatch(r'[A-Za-z0-9_-]{43}',key):p.error('Invalid video credential')
 base=args.base+'/api/agent/videos';hs={'Authorization':'Bearer '+key}
 if args.action!='list' and not re.fullmatch('[0-9a-f]{32}',args.id):p.error('Invalid job ID')
 def send(path,data=None,extra=None):
  h=dict(hs);h.update(extra or {})
  try:return urllib.request.urlopen(urllib.request.Request(base+path,data=data,headers=h),timeout=120)
  except urllib.error.HTTPError as e:raise SystemExit(f'HTTP {e.code}: '+e.read(4096).decode(errors='replace'))
 if args.action=='list':
  with send('') as r:print(r.read().decode())
 elif args.action=='transition':
  d=json.loads(args.data)
  if not isinstance(d,dict):p.error('data must be an object')
  d.update(action=args.operation,revision=args.revision)
  with send('/'+args.id+'/transition',json.dumps(d).encode(),{'Content-Type':'application/json'}) as r:print(r.read().decode())
 elif args.action=='download':
  if not re.fullmatch('source|reference|result-[1-9][0-9]*',args.key):p.error('Invalid file key')
  output=args.output; output.parent.mkdir(parents=True,exist_ok=True)
  tmp=output.with_name(output.name+'.part')
  try:
   with send('/'+args.id+'/file/'+args.key+'?download=1') as r,tmp.open('wb') as f:
    import shutil;shutil.copyfileobj(r,f,1024*1024)
   tmp.replace(output);print(json.dumps({'bytes':output.stat().st_size}))
  finally:tmp.unlink(missing_ok=True)
 else:
  if args.file.stat().st_size>80*1024*1024:p.error('result exceeds size limit')
  with send('/'+args.id+'/upload/result',args.file.read_bytes(),{'X-Mi-Revision':str(args.revision),'Content-Type':'video/mp4'}) as r:print(r.read().decode())
if __name__=='__main__':main()
