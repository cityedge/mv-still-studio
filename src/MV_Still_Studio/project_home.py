"""Read-only recent-project cards and their covers."""
import hashlib
import io
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import project_store as store
from external_media import candidate_path

def key_for(path):
    return hashlib.sha256(str(path).encode('utf-8')).hexdigest()[:24]


def inspect_recent(recent):
    marker=Path(recent['path']).resolve();key=key_for(recent['path'])
    card={**recent,'key':key,'available':False,'cover':''}
    try:
        info=json.loads(marker.read_text('utf-8'))
        if info.get('format')!=store.FORMAT or info.get('version')!=store.VERSION:return card
        paths=store.Paths(marker.parent)
        with closing(sqlite3.connect((paths/'studio.sqlite').as_uri()+'?mode=ro',uri=True,timeout=.3)) as c:
            c.row_factory=sqlite3.Row
            n=c.execute('SELECT count(*) FROM cuts WHERE archived=0').fetchone()[0]
            row=c.execute('SELECT cues FROM timelines LIMIT 1').fetchone()
            cues=json.loads(row[0]) if row else []
            ends=[v['end'] for v in cues] if cues else [float(json.loads(r[0]).get('end_ms') or 0) for r in c.execute('SELECT fields FROM cuts WHERE archived=0')]
            seconds=max(ends,default=0)/1000
            still=c.execute("SELECT t.image,t.snapshot FROM cuts s JOIN takes t ON t.job=s.chosen WHERE s.archived=0 AND t.status IN ('done','imported') ORDER BY s.ord LIMIT 1").fetchone()
        cover=''
        if still and still[0] and Path(still[0]).name==still[0] and candidate_path(paths,"images",still[0],still[1]).is_file():
            cover='/api/projects/cover?key='+key
        card.update(name=info['name'],available=True,scenes=n,seconds=seconds,cover=cover)
    except (OSError,ValueError,KeyError,TypeError,sqlite3.Error):pass
    return card


def cards(manager):
    # Cache by source metadata; polling must not reopen nine databases every second.
    cache=getattr(manager,'home_cache',{})
    rows=[]
    for recent in manager.runtime.get('recent',[])[:9]:
        p=Path(recent['path']);db=p.parent/'_studio/state.sqlite'
        def stamp(path):
            try:s=path.stat();return (s.st_mtime_ns,s.st_size)
            except OSError:return None
        signature=(stamp(p),stamp(db),stamp(db.with_name('state.sqlite-wal')),recent)
        old=cache.get(str(p))
        if not old or old[0]!=signature:cache[str(p)]=(signature,inspect_recent(recent))
        rows.append(cache[str(p)][1])
    manager.home_cache={r['path']:cache[r['path']] for r in rows}
    return rows


def cover(manager,key):
    recent=next((r for r in manager.runtime.get('recent',[]) if key_for(r['path'])==key),None)
    if not recent:raise ValueError('Unknown recent project')
    paths=store.Paths(Path(recent['path']).resolve().parent)
    with closing(sqlite3.connect((paths/'studio.sqlite').as_uri()+'?mode=ro',uri=True,timeout=.3)) as c:
        row=c.execute("SELECT t.image,t.snapshot FROM cuts s JOIN takes t ON t.job=s.chosen WHERE s.archived=0 AND t.status IN ('done','imported') ORDER BY s.ord LIMIT 1").fetchone()
    if not row or not row[0] or Path(row[0]).name!=row[0]:raise ValueError('No project cover')
    source=candidate_path(paths,"images",row[0],row[1])
    from PIL import Image
    with Image.open(source) as img:
        img.thumbnail((640,360));out=io.BytesIO();img.convert('RGB').save(out,'JPEG',quality=84)
    return out.getvalue()
