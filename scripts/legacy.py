"""Recover pre-2008 council minutes stored as legislative-file text versions."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import time
import urllib.request

from database import API, ROOT, connect, fetch


def job(row):
    matter = row['matter_id']
    versions = fetch(f'/matters/{matter}/versions', ROOT / f'data/raw/versions/{matter}.json')
    if not versions:
        return None,None,None,'no_text_version'
    # Each legacy minutes file has one version in normal use. Choose the last
    # returned version while retaining its exact identifier and original source.
    version = versions[-1]
    text_id = int(version['Key'])
    cache = ROOT / f'data/raw/texts/{text_id}.json'
    if cache.exists():
        value = json.loads(cache.read_text())
    else:
        for attempt in range(4):
            try:
                with urllib.request.urlopen(f'{API}/matters/{matter}/texts/{text_id}',timeout=60) as r:
                    value = json.load(r)
                cache.parent.mkdir(parents=True,exist_ok=True)
                cache.write_text(json.dumps(value,ensure_ascii=False))
                break
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt)
    text = value.get('MatterTextPlain') or ''
    return text_id,version['Value'],text,'text_imported_unreviewed' if text.strip() else 'empty_text'


def main():
    with connect() as db:
        # Legacy imports use one legislative minutes file as the whole meeting.
        # Exclude approval items for earlier minutes in modern structured agendas.
        db.execute('DELETE FROM legacy_minutes WHERE meeting_id IN (SELECT meeting_id FROM items GROUP BY meeting_id HAVING COUNT(*)>1)')
        for row in db.execute("SELECT i.meeting_id,i.matter_id,i.raw_json FROM items i JOIN meetings m ON m.id=i.meeting_id WHERE m.date<'2008-01-01' AND i.matter_id IS NOT NULL AND (SELECT COUNT(*) FROM items x WHERE x.meeting_id=i.meeting_id)=1").fetchall():
            raw = json.loads(row['raw_json'])
            if raw.get('EventItemMatterType') == 'Minutes':
                db.execute('INSERT OR IGNORE INTO legacy_minutes(meeting_id,matter_id) VALUES(?,?)',(row['meeting_id'],row['matter_id']))
        db.commit()
        rows = [dict(r) for r in db.execute("SELECT * FROM legacy_minutes WHERE status IN ('pending','error')")]
        print(f'Found {len(rows)} pending legacy minutes files',flush=True)
        failures = 0
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = {pool.submit(job,row):row['meeting_id'] for row in rows}
            for n,future in enumerate(as_completed(futures),1):
                mid = futures[future]
                try:
                    tid,version,text,status = future.result()
                    db.execute('UPDATE legacy_minutes SET text_id=?,version=?,text=?,status=?,error=NULL WHERE meeting_id=?',(tid,version,text,status,mid))
                except Exception as error:
                    failures += 1
                    db.execute("UPDATE legacy_minutes SET status='error',error=? WHERE meeting_id=?",(str(error),mid))
                    print(f'Legacy {mid}: {error}',flush=True)
                db.commit()
                if n%50==0 or n==len(rows):
                    print(f'Processed {n}/{len(rows)} legacy files; {failures} failures',flush=True)
        if failures:
            raise SystemExit(1)


if __name__ == '__main__':
    main()
