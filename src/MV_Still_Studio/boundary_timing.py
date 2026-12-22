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


def fit(row,fields,cfg,audio):
    if "timing_fit" not in row.keys() or not row["timing_fit"]:
        return None
    saved=json.loads(row["timing_fit"])
    try:
        target=window(fields,cfg["fps"])
    except (KeyError,ValueError,TypeError):
        return None
    if (saved["fps"]==cfg["fps"] and saved["target"]==target
            and saved.get("audio",audio)==audio):
        return saved
    return None


def remap_candidates(c,pid,cid,fields,target,cfg,audio):
    import motion
    import postprocess
    fps=cfg["fps"]
    current=window(fields,fps)
    for table in ("clips","post_jobs"):
        rows=c.execute("SELECT * FROM "+table+" WHERE pid=? AND cut=? AND status='done'",(pid,cid)).fetchall()
        for row in rows:
            snap=json.loads(row["snap"])
            parent=snap if table=="clips" else postprocess.source_snapshot(c,pid,row)
            if not parent:continue
            previous=fit(row,fields,cfg,audio)
            origin=previous["origin"] if previous else current
            check_fields=origin_fields(fields,previous)
            if table=="post_jobs":
                usable=not postprocess.timing_changed(parent,snap,check_fields,cfg,audio)
            else:
                usable=not motion.stale(parent,check_fields,cfg,audio)
            if not usable:continue
            saved={"origin":origin,"target":target,"fps":fps}
            if not parent.get("external"):saved["audio"]=audio
            c.execute("UPDATE "+table+" SET timing_fit=? WHERE job=?",
                      (json.dumps(saved) if origin!=target else None,row["job"]))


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
    if type(frame) is not int or edge!=start or not a<frame<b:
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
        if ("cutin_ms" in fields or not {"start_ms","end_ms"}<=fields.keys()
                or window(fields,fps)!=[a,b]):
            raise ValueError("区間が変わりました / Scene timing changed")
    with wave.open(str(path),"rb") as src:
        rate=src.getframerate()
        if not 0<=a<b<=round(Fraction(src.getnframes()*fps,rate)) or (not query.get("cut") and b-a>8*fps):
            raise ValueError("試聴区間が範囲外です / Audition window outside the song")
        buf=io.BytesIO()
        with wave.open(buf,"wb") as out:
            media.write_pcm_window(src,out,round(Fraction(a*rate,fps)),round(Fraction(b*rate,fps)))
    return buf.getvalue()
