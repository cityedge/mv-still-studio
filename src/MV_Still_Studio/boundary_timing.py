"""Move adjacent cue endpoints and map previously rendered pictures onto song time."""
import io
import json
import uuid
import wave
from fractions import Fraction

from video_format import frame as time_to_frame
import media
import timeline
import vocal_stems


def ensure_schema(c):
    for table in ("clips","post_jobs"):
        if "timing_fit" not in {r[1] for r in c.execute("PRAGMA table_info("+table+")")}:
            c.execute("ALTER TABLE "+table+" ADD COLUMN timing_fit TEXT")


def window(fields,fps):
    return [time_to_frame(fields[k],fps) for k in ("start_ms","end_ms")]


def processing_window(mapping):
    """Use the shifted IN, but keep an explicitly retained take's actual OUT."""
    start,end=mapping["target"]
    return [start,mapping["origin"][1] if mapping.get("keep_end") else end]


def truncated_extension(snap):
    """An older fitted upscale may have baked only the guide, losing the tail."""
    window=snap.get("source_window")
    if not window or not window.get("keep_end"):
        return False
    start,end=processing_window(window)
    return snap["timeline"]["frames"]!=end-start


def mapping(row,snap=None):
    if "timing_fit" in row.keys() and row["timing_fit"]:
        return json.loads(row["timing_fit"])
    # A fitted upscale starts at the baked IN. Its parent's IN must not be
    # applied a second time. Keep the guide separate for direct scene joins.
    if "kind" in row.keys() and row["kind"]=="clip" and "snap" in row.keys():
        snap=snap or json.loads(row["snap"])
        window=snap.get("source_window")
        if window and window.get("keep_end") and not truncated_extension(snap):
            return {**window,"origin":processing_window(window)}
    return None


def fit(row,fields,cfg,audio):
    saved=mapping(row)
    if not saved:
        return None
    try:
        target=window(fields,cfg["fps"])
    except (KeyError,ValueError,TypeError):
        return None
    if (saved["fps"]==cfg["fps"] and saved["target"]==target
            and saved.get("audio",audio)==audio):
        return saved
    return None


def insufficient(row):
    return bool("timing_fit" in row.keys() and row["timing_fit"] and json.loads(row["timing_fit"]).get("short"))


def remaps(c,pid,cid,fields,target,cfg,audio,*,merge=False,keep=None):
    """Describe each new viewing window without editing the original take."""
    import motion
    import postprocess
    import project_store
    fps=cfg["fps"]
    current=window(fields,fps)
    for table in ("clips","post_jobs"):
        rows=c.execute("SELECT * FROM "+table+" WHERE pid=? AND cut=? AND status='done'",(pid,cid)).fetchall()
        for row in rows:
            snap=json.loads(row["snap"])
            parent=snap if table=="clips" else postprocess.source_snapshot(c,pid,row)
            if not parent:continue
            previous=fit(row,fields,cfg,audio)
            baked=snap.get("source_window")
            full=not parent.get("external") and (not baked or baked.get("keep_end"))
            origin=previous["origin"] if previous else current
            if not previous and full and not baked and "a" in parent and "b" in parent:
                origin=[parent["a"],parent["b"]]
            check_fields=origin_fields(fields,previous)
            if table=="post_jobs":
                usable=not postprocess.timing_changed(parent,snap,check_fields,cfg,audio)
            else:
                usable=not motion.stale(parent,check_fields,cfg,audio)
            if not usable:continue
            saved={"origin":origin,"target":target,"fps":fps}
            if not parent.get("external"):saved["audio"]=audio
            if full and parent.get("guide_window"):
                # A later fine shift must not silently reverse a split's explicit trim.
                retain=keep if keep is not None else (previous or {}).get("retain_extension",True)
                saved["retain_extension"]=retain
                if retain and origin[1]>target[1]:saved["keep_end"]=True
            if merge or previous and previous.get("strict"):
                # No edge holds or loops can make a short clip a completed merge.
                saved["strict"]=True
                first,last=origin
                if table=="clips" and parent.get("external"):
                    last=first+round(parent["external"]["duration"]*fps)
                elif snap.get("handles") and project_store.current():
                    path=project_store.current().paths/("videos" if table=="clips" else "upscaled")/(row["job"]+".mp4")
                    h=media.available_handles(path,snap["handles"])
                    first-=h.get("before",0)
                    last+=h.get("after",0)
                saved["short"]=target[0]<first or target[1]>last
            yield table,row,saved if origin!=target or saved.get("short") or (full and parent.get("guide_window")) else None


def remap_candidates(c,pid,cid,fields,target,cfg,audio,**options):
    for table,row,saved in remaps(c,pid,cid,fields,target,cfg,audio,**options):
        c.execute("UPDATE "+table+" SET timing_fit=? WHERE job=?",
                  (json.dumps(saved) if saved else None,row["job"]))


def origin_fields(fields,saved):
    if not saved:return fields
    a,b=(str(round(Fraction(n*1000,saved["fps"]))) for n in saved["origin"])
    return {**fields,"start_ms":a,"end_ms":b}


def write_pair(c,pid,cues,ids,cfg,audio):
    for cue in cues:
        if cue["id"] not in ids:continue
        cid=cue["id"]
        fields=json.loads(c.execute("SELECT fields FROM cuts WHERE pid=? AND id=? AND archived=0",(pid,cid)).fetchone()[0])
        updated={**fields,"start_ms":str(cue["start"]),"end_ms":str(cue["end"])}
        remap_candidates(c,pid,cid,fields,window(updated,cfg["fps"]),cfg,audio)
        c.execute("UPDATE cuts SET fields=? WHERE pid=? AND id=?",(json.dumps(updated,ensure_ascii=False),pid,cid))


def shift(c,pid,body,cfg,audio):
    old,_,revision,_=timeline.load(c,pid)
    fps=cfg["fps"]
    if (revision!=body.get("revision") or fps!=body.get("fps") or audio!=body.get("audio")):
        raise ValueError("区間・FPS・音源が変わりました。開き直してください / Reopen the boundary after a timing, FPS or song change")
    pair=next(((i,l,r) for i,(l,r) in enumerate(zip(old,old[1:]))
               if (l["id"],r["id"])==(body.get("cut"),body.get("next"))),None)
    if not pair:raise ValueError("隣接するシーンを選択してください / Select adjacent scenes")
    i,left,right=pair
    a,edge,start,b=(time_to_frame(n,fps) for n in (left["start"],left["end"],right["start"],right["end"]))
    frame=body.get("frame")
    if type(frame) is not int or edge!=start or left["end"]!=right["start"] or not a<frame<b:
        raise ValueError("両側に1フレーム以上残してください / Keep at least one frame on each side of a shared boundary")
    if frame==edge:return
    timeline.require_idle(c,pid)
    ids=[left["id"],right["id"]]
    ms=round(Fraction(frame*1000,fps))
    new=list(old)
    new[i],new[i+1]={**left,"end":ms},{**right,"start":ms}
    prior=c.execute("SELECT previous FROM timelines WHERE pid=?",(pid,)).fetchone()[0]
    history=json.loads(prior) if prior else None
    # A fine adjustment changes just two endpoints. Keep consecutive moves flat
    # so a long editing session does not nest or duplicate the whole cut sheet.
    if not isinstance(history,dict):
        history={"moves":[],"previous":history}
    history["moves"].append([*ids,left["end"],right["start"]])
    write_pair(c,pid,new,ids,cfg,audio)
    c.execute("UPDATE timelines SET cues=?,revision=?,previous=? WHERE pid=?",
              (json.dumps(new,ensure_ascii=False),uuid.uuid4().hex,json.dumps(history,ensure_ascii=False),pid))


def undo(c,pid,history):
    import motion
    if isinstance(history["moves"][-1],dict):
        raise ValueError("カット編集から取り消しを確認してください / Review undo in Edit cut")
    left,right,end,start=history["moves"].pop()
    cues=timeline.load(c,pid)[0]
    for cue in cues:
        if cue["id"]==left:cue["end"]=end
        if cue["id"]==right:cue["start"]=start
    cfg,audio,_=motion.project(c,pid)
    write_pair(c,pid,cues,(left,right),cfg,audio)
    previous=history if history["moves"] else history["previous"]
    c.execute("UPDATE timelines SET cues=?,revision=?,previous=? WHERE pid=?",
              (json.dumps(cues,ensure_ascii=False),uuid.uuid4().hex,json.dumps(previous,ensure_ascii=False) if previous else None,pid))


def audio_excerpt(c,pid,root,query):
    import motion
    cfg,audio,_=motion.project(c,pid)
    fps=cfg["fps"]
    if not audio or audio!=query.get("key") or str(fps)!=query.get("fps"):
        raise ValueError("音源設定を開き直してください / Reload the audio settings")
    path=root/"audio"/audio
    if query.get("source")=="vocals":
        stem=vocal_stems.status(c,pid,audio,root)["stem"]
        if not stem:raise ValueError("分離ボーカルがありません / No separated vocals")
        path=vocal_stems.stem_path(root,stem)
    a,b=int(query["start"]),int(query["end"])
    # Longer auditions must match a real scene, including its current boundaries.
    if query.get("cut"):
        row=c.execute("SELECT fields FROM cuts WHERE pid=? AND id=? AND archived=0",(pid,query["cut"])).fetchone()
        fields=json.loads(row[0]) if row else {}
        if "cutin_ms" in fields or not {"start_ms","end_ms"}<=fields.keys():
            raise ValueError("本編シーンを選択 / Select a timed scene")
        start,end=window(fields,fps)
        if query.get("draft"):
            draft=c.execute("SELECT snap FROM clips WHERE pid=? AND cut=? AND job=? AND mode='draft' AND status='done'",
                            (pid,query["cut"],query["draft"])).fetchone()
            saved=json.loads(draft[0]) if draft else {}
            valid=saved.get("audio")==audio and (saved.get("a"),saved.get("b"))==(a,b)
        else:
            valid=a==start and (b==end or query.get("extend")=="1" and b>=end)
        if not valid:
            raise ValueError("区間が変わりました / Scene timing changed")
    with wave.open(str(path),"rb") as src:
        rate=src.getframerate()
        if not 0<=a<b<=round(Fraction(src.getnframes()*fps,rate)) or (not query.get("cut") and b-a>8*fps):
            raise ValueError("試聴区間が範囲外です / Audition window outside the song")
        buf=io.BytesIO()
        with wave.open(buf,"wb") as out:
            media.write_pcm_window(src,out,round(Fraction(a*rate,fps)),round(Fraction(b*rate,fps)))
    return buf.getvalue()
