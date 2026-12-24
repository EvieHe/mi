"""Upload existing XiaohongshuSkills content-data CSV pages; no platform access."""
import argparse, csv, io, json, os, sys, urllib.request, urllib.error
from pathlib import Path
from urllib.parse import urlsplit
from datetime import datetime, timezone
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('files',nargs='+',type=Path);p.add_argument('--observed-at',required=True,help='Actual collection time, ISO8601 with timezone')
    p.add_argument('--scope',choices=['lifetime','7d','30d','unknown'],default='unknown');p.add_argument('--expected-count',type=int,help='Verified total returned by upstream; fail if incomplete')
    p.add_argument('--followers',type=int);p.add_argument('--source',default='xiaohongshu-skill');a=p.parse_args()
    base=os.environ.get('MI_ANALYTICS_URL','https://mi.eviehe.cn').rstrip('/')
    if urlsplit(base).scheme!='https' and urlsplit(base).hostname not in ('localhost','127.0.0.1'):raise SystemExit('HTTPS required')
    token=os.environ.get('MI_ANALYTICS_TOKEN')
    if not token:raise SystemExit('Set MI_ANALYTICS_TOKEN securely')
    rows=[];ids=set();fields=None
    for f in a.files:
        with f.open(encoding='utf-8-sig',newline='') as fd:
            reader=csv.DictReader(fd)
            if not reader.fieldnames or '_id' not in reader.fieldnames:raise SystemExit('Missing upstream _id column')
            if fields is None:fields=reader.fieldnames
            if set(fields)!=set(reader.fieldnames):raise SystemExit('CSV columns differ')
            for row in reader:
                if not row['_id'] or row['_id'] in ids:raise SystemExit('Duplicate or missing note IDs; check source pagination')
                ids.add(row['_id']);rows.append(row)
    if a.expected_count is not None and len(rows)!=a.expected_count:raise SystemExit('Expected %s notes, read %s; no upload performed'%(a.expected_count,len(rows)))
    if not rows:raise SystemExit('No notes; no upload performed')
    count=0
    for i in range(0,len(rows),200):
        out=io.StringIO();w=csv.DictWriter(out,fieldnames=fields);w.writeheader();w.writerows(rows[i:i+200])
        data=dict(csv=out.getvalue(),scope=a.scope,source=a.source,observed_at=a.observed_at)
        if i==0 and a.followers is not None:data['followers']=a.followers
        req=urllib.request.Request(base+'/api/agent/analytics/ingest',data=json.dumps(data,ensure_ascii=False).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req,timeout=30) as resp:count+=json.load(resp)['count']
        except urllib.error.HTTPError as e:raise SystemExit('Upload failed (HTTP %s): %s; %s notes already sent; retry with same observation time'%(e.code,e.read().decode()[:400],count))
    print(json.dumps({'uploaded':count,'scope':a.scope,'observed_at':a.observed_at},ensure_ascii=False))
if __name__=='__main__':main()
