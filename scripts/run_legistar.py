"""Resume extraction of spoken public comments from Legistar minutes only."""
import argparse
from datetime import datetime
import json
import os
import signal
from pathlib import Path
import subprocess
import sys
from zoneinfo import ZoneInfo
from database import ROOT,connect


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cached',action='store_true',help='Use downloaded data only; do not make network requests')
    p.add_argument('--refresh',action='store_true',help='Refresh the meeting index and event items from Legistar')
    p.add_argument('--through',default=datetime.now(ZoneInfo('America/Detroit')).date().isoformat())
    p.add_argument('--workers',type=int,choices=range(1,9),default=4)
    args=p.parse_args()
    if args.cached and args.refresh:
        p.error('--cached and --refresh cannot be combined')
    datetime.fromisoformat(args.through)
    report={'started':datetime.now().astimezone().isoformat(),'options':vars(args),'steps':[]}
    status_path=ROOT/'data/legistar-run-status.json'
    status_path.parent.mkdir(exist_ok=True)
    def save():
        tmp=status_path.with_suffix('.tmp')
        tmp.write_text(json.dumps(report,indent=2))
        tmp.replace(status_path)
    def run(label,script,*extra):
        print(f'\n{label}',flush=True)
        step={'name':label,'status':'running'}
        report['steps'].append(step)
        save()
        env=dict(os.environ,PYTHONUNBUFFERED='1')
        command=[sys.executable,str(ROOT/'scripts'/script),*extra]
        with (ROOT/'data/legistar-run.log').open('a') as log:
            log.write('\n'+label+'\n')
            process=subprocess.Popen(command,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,start_new_session=True)
            try:
                for line in process.stdout:
                    print(line,end='',flush=True)
                    log.write(line)
                    log.flush()
                step['exit_code']=process.wait()
            except KeyboardInterrupt:
                try:
                    os.killpg(process.pid,signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid,signal.SIGKILL)
                    process.wait()
                step['status']='interrupted'
                save()
                raise
        step['status']='passed' if step['exit_code']==0 else 'failed'
        save()
    save()
    if not args.cached:
        sync=['sync','--through',args.through,'--workers',str(args.workers)]
        if args.refresh:
            sync.append('--refresh')
        run('1. Meeting inventory and source items','database.py',*sync)
        run('2. Legacy minutes text','legacy.py')
    run('3. Named public comments from minutes','extract_comments.py','--public-only')
    run('4. Grouped and historical minutes summaries','extract_minutes.py')
    run('5. Unresolved minutes passages','review_queue.py','--public-only')
    run('6. Public comment table and coverage','legistar_table.py')
    report['finished']=datetime.now().astimezone().isoformat()
    report['pipeline_status']='failed' if any(s['status']=='failed' for s in report['steps']) else 'finished'
    report['scope']='spoken_public_comments_from_minutes'
    report['extraction_complete']=False
    report['note']='A finished run is not proof of exhaustive extraction. Resolve the remaining minutes review queue.'
    save()
    print('\nOpen data/legistar-comments.html for the table.')
    print('Unfinished material: data/legistar-review-queue.jsonl')
    print('Per-meeting coverage: data/legistar-coverage.json')
    print('Extraction remains incomplete until unresolved material is reviewed. No paid AI API is used.')
    if report['pipeline_status']=='failed':
        raise SystemExit(1)


if __name__=='__main__':
    main()
