"""Startup history, project cards and their covers."""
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
    marker=Path(recent['path']);key=key_for(recent['path'])
    try:
        info=store.read_marker(marker)
        paths=store.Paths(marker.parent)
        with closing(sqlite3.connect((paths/'studio.sqlite').as_uri()+'?mode=ro',uri=True,timeout=0)) as c:
            c.row_factory=sqlite3.Row
            meta=c.execute('SELECT project_id,version FROM project_meta WHERE id=1').fetchone()
            if not store.matches_marker(c,info,meta):return None
            n=c.execute("SELECT count(*) FROM cuts WHERE archived=0 AND json_extract(fields,'$.cutin_ms') IS NULL").fetchone()[0]
            row=c.execute('SELECT cues FROM timelines LIMIT 1').fetchone()
            cues=json.loads(row[0]) if row else []
            ends=[v['end'] for v in cues] if cues else [float(json.loads(r[0]).get('end_ms') or 0) for r in c.execute('SELECT fields FROM cuts WHERE archived=0')]
            seconds=max(ends,default=0)/1000
            still=c.execute("SELECT t.image,t.snapshot FROM cuts s JOIN takes t ON t.job=s.chosen WHERE s.archived=0 AND json_extract(s.fields,'$.cutin_ms') IS NULL AND t.status IN ('done','imported') ORDER BY s.ord LIMIT 1").fetchone()
    except sqlite3.OperationalError as exc:
        if str(exc).startswith(("no such table:", "no such column:")):
            return None
        raise  # A failed read (including a busy database) can succeed on the next refresh.
    except (ValueError,KeyError,TypeError,sqlite3.DatabaseError):
        return None
    cover=''
    try:
        if still and still[0] and Path(still[0]).name==still[0] and candidate_path(paths,"images",still[0],still[1]).is_file():
            cover='/api/projects/cover?key='+key
    except (OSError,ValueError,KeyError,TypeError):
        pass  # A missing external cover does not prevent opening the project.
    return {**recent,'key':key,'name':info['name'],'available':True,'scenes':n,'seconds':seconds,'cover':cover}


def stamp(path):
    try:
        stat=path.stat()
        return stat.st_mtime_ns,stat.st_size
    except (FileNotFoundError,NotADirectoryError):
        return None


def cards(manager):
    with manager.guard:
        history=manager.runtime.get('recent',[])
        previous=getattr(manager,'home_cache',{})
        cache={}
        kept=[]
        rows=[]
        for recent in history:
            path=recent['path']
            marker=Path(path)
            db=marker.parent/'_studio/state.sqlite'
            try:
                signature=(stamp(marker),stamp(db),stamp(db.with_name('state.sqlite-wal')),recent)
                if signature[0] is None or signature[1] is None:continue
                old=previous.get(path)
                card=old[1] if old and old[0]==signature else inspect_recent(recent)
                if card is None:continue
                cache[path]=(signature,card)
            except (FileNotFoundError,NotADirectoryError):
                continue
            except (OSError,sqlite3.OperationalError):
                # Keep the entry in order, but do not cache a transient failure.
                card={**recent,'key':key_for(path),'available':False,'cover':''}
            kept.append(recent)
            rows.append(card)
        if len(kept)!=len(history):
            store.atomic_json(manager.runtime_file,{**manager.runtime,'recent':kept})
            manager.runtime['recent']=kept
        manager.home_cache=cache
        return rows[:9]


def cover(manager,key):
    recent=next((r for r in manager.runtime.get('recent',[]) if key_for(r['path'])==key),None)
    if not recent:raise ValueError('Unknown recent project')
    paths=store.Paths(Path(recent['path']).resolve().parent)
    with closing(sqlite3.connect((paths/'studio.sqlite').as_uri()+'?mode=ro',uri=True,timeout=.3)) as c:
        row=c.execute("SELECT t.image,t.snapshot FROM cuts s JOIN takes t ON t.job=s.chosen WHERE s.archived=0 AND json_extract(s.fields,'$.cutin_ms') IS NULL AND t.status IN ('done','imported') ORDER BY s.ord LIMIT 1").fetchone()
    if not row or not row[0] or Path(row[0]).name!=row[0]:raise ValueError('No project cover')
    source=candidate_path(paths,"images",row[0],row[1])
    from PIL import Image
    with Image.open(source) as img:
        img.thumbnail((640,360));out=io.BytesIO();img.convert('RGB').save(out,'JPEG',quality=84)
    return out.getvalue()
