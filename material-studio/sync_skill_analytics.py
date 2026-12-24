"""Reuse a locally installed XiaohongshuSkills CLI, then upload only validated CSV pages.
Run on a trusted device with an already authorized creator session, not the web server.
"""
import argparse, json, os, subprocess, sys, tempfile, time
from datetime import datetime, timezone
from pathlib import Path

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--skill-script',required=True,type=Path,help='Path to installed scripts/cdp_publish.py')
    p.add_argument('--page-size',type=int,default=10,choices=[10,20,30]);p.add_argument('--max-pages',type=int,default=30)
    p.add_argument('--scope',choices=['lifetime','7d','30d','unknown'],default='unknown')
    p.add_argument('--python',default=sys.executable,help='Python environment of installed Skill')
    a=p.parse_args()
    if not 1<=a.max_pages<=100 or not a.skill_script.is_file():p.error('Invalid CLI path or page limit')
    if not os.getenv('MI_ANALYTICS_TOKEN'):p.error('Set workbench token securely first')
    stamp=datetime.now(timezone.utc).isoformat();total=None;ids=set()
    with tempfile.TemporaryDirectory(prefix='mi-analytics-') as folder:
        csvs=[]
        for page in range(1,a.max_pages+1):
            path=Path(folder)/f'page-{page}.csv'
            # Existing CLI only; do not log in, switch accounts, or evade challenges.
            r=subprocess.run([a.python,str(a.skill_script.resolve()),'--reuse-existing-tab','content-data','--page-num',str(page),'--page-size',str(a.page_size),'--csv-file',str(path)],capture_output=True,text=True,timeout=120)
            if r.returncode!=0 or 'CONTENT_DATA_RESULT:' not in r.stdout or not path.is_file():raise SystemExit('Skill failed or needs login; stopped without uploading. Verify session and page.')
            raw=r.stdout.split('CONTENT_DATA_RESULT:',1)[1].lstrip()
            obj,_=json.JSONDecoder().raw_decode(raw)
            if int(obj.get('resolved_page_num',0))!=page:raise SystemExit('Unexpected page; stopped without uploading.')
            expected=obj.get('total')
            if isinstance(expected,bool) or not isinstance(expected,(int,str)) or not str(expected).isdigit():raise SystemExit('Missing total; use manual CSV import after checking coverage.')
            expected=int(expected)
            if total is None:total=expected
            elif expected!=total:raise SystemExit('Total changed during query; retry later.')
            rows=obj.get('rows',[])
            if not isinstance(rows,list) or len(rows)!=obj.get('count_returned'):raise SystemExit('Malformed upstream response.')
            for row in rows:
                nid=row.get('_id')
                if not nid or nid in ids:raise SystemExit('Duplicate or missing ID; stopped without uploading.')
                ids.add(nid)
            csvs.append(str(path))
            if len(ids)==total:break
            if not rows or len(ids)>total:raise SystemExit('Incomplete pagination; stopped without uploading.')
            time.sleep(3)
        if not total or len(ids)!=total:raise SystemExit('Coverage incomplete or no notes; stopped without uploading.')
        subprocess.run([sys.executable,str(Path(__file__).with_name('report_analytics.py')), *csvs,'--observed-at',stamp,'--scope',a.scope,'--expected-count',str(total)],check=True)
if __name__=='__main__':main()
