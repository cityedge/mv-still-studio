"""Structural edits to the Studio sheet. No modifications to the subtitle source or media."""
from dataclasses import asdict, replace
import hashlib
import json
import shutil
import time
import uuid

import boundary_timing as bt
import cut_plan
import edit_store
import edit_timeline as et
import external_media
import project_store
import timeline
import video_format

dump = cut_plan.encode
PICKS = ("rough_pick","draft_pick","final_pick","upscale_pick")
CHANGES = (*PICKS,"end_chosen","end_settings")
TEXT = ("image_prompt","image_edit_prompt","video_prompt","video_direction_ja","shot_ja")
TIMING = ("lyric","lyric_start_ms","lyric_end_ms","video_source_image","selected_end_image")


def history(c,pid):
    row=c.execute("SELECT previous FROM timelines WHERE pid=?",(pid,)).fetchone()
    value=json.loads(row[0]) if row and row[0] else None
    return value if isinstance(value,dict) else {"moves":[],"previous":None}


def protected(c,pid):
    """Protect the archived half and the media needed to undo current edits."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='timelines'").fetchone():
        return {}
    jobs={}
    for entry in history(c,pid)["moves"]:
        if isinstance(entry,dict):
            for job in entry["protect"]:
                jobs[job]="カット編集の履歴 / Cut history"
    return jobs


def fresh_id(c,pid):
    used={row[0].upper() for row in c.execute("SELECT id FROM cuts WHERE pid=?",(pid,))}
    n=1+max((int(x[1:]) for x in used if x.startswith("C") and x[1:].isdigit() and len(x)<10),default=0)
    while f"C{n:03}" in used:n+=1
    return f"C{n:03}"


def sync_settings(p):
    # Automatic take changes, lane numbers, colors and free clips are unrelated.
    return [p.pinned,p.locked,p.source.job if p.pinned else "",*p.trim_ms()]


def review(c,pid,body):
    cfg,audio,_=video_format.read_project(c,pid)
    fps=cfg["fps"]
    cues,_,revision,_=timeline.load(c,pid)
    if (body.get("revision"),body.get("fps"),body.get("audio"))!=(revision,fps,audio):
        raise ValueError("カット表・音源・FPSを再確認してください / Reopen the current cut sheet")
    timeline.require_idle(c,pid)
    if not cues:
        cues=cut_plan.timed_rows(cut_plan.main_rows(c,pid))
    kind=body.get("kind")
    if kind not in ("undo","split","merge"):
        raise ValueError("Unknown cut edit")
    last=None
    if kind=="undo":
        moves=history(c,pid)["moves"]
        if not moves or not isinstance(moves[-1],dict):
            raise ValueError("取り消せるカット変更がありません / No structural edit to undo")
        last=moves[-1]
    cid=last["left"] if last else body.get("cut")
    pos=next((i for i,x in enumerate(cues) if x["id"]==cid),None)
    if pos is None:raise ValueError("本編シーンを選択してください / Select a timed scene")
    left=cues[pos]
    a,b=[video_format.frame(left[k],fps) for k in ("start","end")]
    if last:
        other=last["right"]
        end=video_format.frame(last["before"][0]["end"],fps)
    elif kind=="split":
        other=fresh_id(c,pid)
        end=body.get("frame")
        if type(end) is not int or not a<end<b:
            raise ValueError("両側に1フレーム以上残してください / Keep at least one frame on each side")
    else:
        right=cues[pos+1] if pos+1<len(cues) else None
        if not right or right["id"]!=body.get("next") or right["start"]!=left["end"]:
            raise ValueError("隙間のない次のカットを指定してください / Choose the next contiguous cut")
        other=right["id"]
        end=video_format.frame(right["end"],fps)
        if not a<b<end:raise ValueError("各カットに1コマ以上必要です / Empty cut")
    rows={r["id"]:dict(r) for r in c.execute("SELECT * FROM cuts WHERE pid=? AND id IN (?,?)",(pid,cid,other))}
    row=rows[cid]
    fields=json.loads(row["fields"])
    if row["archived"] or "cutin_ms" in fields or bt.window(fields,fps)!=[a,b]:
        raise ValueError("基準区間を確認してください / Invalid main interval")
    if kind=="merge" and (rows[other]["archived"] or bt.window(json.loads(rows[other]["fields"]),fps)!=[b,end]):
        raise ValueError("隣接カットを確認してください / Invalid next interval")
    saved=edit_store.load(c)
    sync=[]
    edited=False
    if saved and saved.edit.automatic:
        saved=edit_store.effective(c,pid,project_store.current().paths,saved)
        for p in saved.edit.placements:
            if p.sync and p.scene in (cid,other):
                if last and last.get("sync") and p.scene==cid:
                    edited=last["sync_after"]!=sync_settings(p)
                priority=any(x.cut==p.id for x in saved.edit.preferences)
                sync.append(dict(scene=p.scene,pinned=p.pinned,locked=p.locked,priority=priority,
                                 trimmed=any(t is not None for t in p.trim_ms())))
    picks={row[k]:k for k in PICKS if row[k]}
    eligible=[]
    long=False
    state=[]
    for table,video,fit in bt.remaps(c,pid,cid,fields,[a,end],cfg,audio,merge=kind=="merge",keep=True):
        state.append([video["job"],fit])
        if not (fit or {}).get("short") and video["job"] in picks:
            root=project_store.current().paths
            path=(root/"upscaled"/(video["job"]+".mp4") if table=="post_jobs" else
                  external_media.candidate_path(root,"videos",video["job"]+".mp4",video["snap"]))
            if path.is_file():eligible.append(video["job"])
        if (fit or {}).get("keep_end"):long=True
    preview=dict(kind=kind,left=cid,right=other,first=a,edge=b,end=end,fps=fps,
                 undo_kind=last["kind"] if last else None,sync=sync,long=long,edited=edited,
                 missing=[key for job,key in picks.items() if job not in eligible] if kind=="merge" else [],
                 flf=bool(row["flf2v"]),last_image=bool(rows[other if kind=="merge" else cid]["end_chosen"]))
    preview["conflict"]=long or any(x["scene"]==cid and (x["pinned"] or x["locked"] or x["trimmed"] or x["priority"]) for x in sync)
    key=[pid,revision,audio,preview,rows,state,saved.revision if saved else None]
    preview["token"]=hashlib.sha256(dump(key).encode()).hexdigest()
    return preview


def update(c,pid,cid,values):
    if values:
        c.execute("UPDATE cuts SET "+",".join(k+"=?" for k in values)+" WHERE pid=? AND id=?",
                  (*values.values(),pid,cid))


def transfer_end(c,pid,src,cid,paths,created):
    """An independent local candidate. An external import keeps its immutable path."""
    if not src:return None
    take=c.execute("SELECT * FROM takes WHERE pid=? AND job=? AND status IN ('done','imported')",(pid,src)).fetchone()
    if not take or not take["image"]:
        raise ValueError("採用終了画像を確認してください / Missing chosen last frame")
    job=uuid.uuid4().hex
    snap=json.loads(take["snapshot"])
    path=external_media.candidate_path(paths,"images",take["image"],snap)
    if not path.is_file():
        raise ValueError("採用終了画像が見つかりません / Missing last-frame image")
    target=paths/"images"/(job+".png")
    if not snap.get("external"):
        created.append(target)
        shutil.copyfile(path,target)
    meta=dict(still_role="end",cut_source=src)
    if snap.get("external"):meta["external"]=snap["external"]
    c.execute("INSERT INTO takes(pid,cut,job,status,snapshot,image,created) VALUES(?,?,?,'imported',?,?,?)",
              (pid,cid,job,dump(meta),target.name,time.time_ns()))
    return job


def store_sync(c,saved,placement):
    edit=replace(saved.edit,placements=tuple(placement if p.id==placement.id else p for p in saved.edit.placements))
    c.execute("UPDATE mv_edit SET document=?,revision=? WHERE id=1",
              (edit_store.encode(edit,saved.policy,saved.labels),uuid.uuid4().hex))


def adjust_sync(c,pid,entry,policy):
    saved=edit_store.load(c)
    if not saved or not saved.edit.automatic:return
    saved=edit_store.effective(c,pid,project_store.current().paths,saved)
    for p in saved.edit.placements:
        if p.scene!=entry["left"] or not p.sync:continue
        explicit=p.pinned or p.locked or any(t is not None for t in p.trim_ms())
        if not explicit:return
        if policy=="keep":
            changed=replace(p,pinned=True) if p.source.job else p
        else:
            start,end=p.sync.body_ms
            changed=replace(p,start_ms=start,end_ms=end,
                            source_in=p.sync.at(video_format.frame(start,saved.edit.fps)),
                            pinned=False,locked=False,explicit=(False,False))
        if p!=changed:
            entry["sync"]=asdict(p)
            entry["sync_after"]=sync_settings(changed)
            entry["protect"].append(p.source.job)
            store_sync(c,saved,changed)
        return


def restore_sync(c,entry):
    raw=entry.get("sync")
    if not raw:return
    saved=edit_store.load(c)
    if not saved or not saved.edit.automatic:return
    for p in saved.edit.placements:
        if p.sync and p.id==raw["id"] and p.scene==entry["left"]:
            point=raw["sync"]
            restored=replace(p,source=edit_store._source(raw["source"]),
                             sync=et.SyncPoint(point["song_frame"],point["source_frame"],tuple(point["body_ms"])),
                             explicit=tuple(raw["explicit"]),**{k:raw[k] for k in (
                             "pinned","locked","source_in","start_ms","end_ms","pending","dormant","provisional")})
            store_sync(c,saved,restored)
            return


def reorder(c,pid,cues):
    rows={r["id"]:r for r in c.execute("SELECT id,ord,fields FROM cuts WHERE pid=? AND archived=0",(pid,))}
    for i,cue in enumerate(cues,1):
        row=rows[cue["id"]]
        fields=json.loads(row["fields"])
        if row["ord"]!=i or fields.get("order")!=str(i):
            update(c,pid,cue["id"],dict(ord=i,fields=dump({**fields,"order":str(i)})))


def apply(c,pid,body,plan,created):
    cfg,audio,_=video_format.read_project(c,pid)
    cues=timeline.load(c,pid)[0]
    moves=history(c,pid)
    kind=plan["kind"]
    cid,other=plan["left"],plan["right"]
    i=next(i for i,x in enumerate(cues) if x["id"]==cid)
    row=dict(c.execute("SELECT * FROM cuts WHERE pid=? AND id=?",(pid,cid)).fetchone())
    fields=json.loads(row["fields"])
    if kind=="undo":
        entry=moves["moves"].pop()
        if plan["edited"] and body.get("restore_sync") is not True:
            entry.pop("sync",None)
        undo(c,pid,entry,cues,i,row,fields,cfg,audio)
    else:
        policy=body.get("policy","keep" if not plan["conflict"] else "")
        if policy not in ("keep","adjust"):
            raise ValueError("同期配置への影響を確認してください / Review sync placement changes")
        entry=dict(kind=kind,left=cid,right=other,before=cues[i:i+(2 if kind=="merge" else 1)],
                   fields={key:fields.get(key) for key in TIMING},fits={},protect=[],
                   values={k:row[k] for k in CHANGES},chosen=row["chosen"],prompt=fields.get("video_prompt"))
        if plan["conflict"]:adjust_sync(c,pid,entry,policy)
        entry["protect"].extend(row[k] for k in (*PICKS,"chosen","end_chosen") if row[k])
        target=[plan["first"],plan["end"]]
        for table,video,fit in bt.remaps(c,pid,cid,fields,target,cfg,audio,merge=kind=="merge",keep=policy=="keep"):
            entry["fits"][video["job"]]=video["timing_fit"]
            c.execute(f"UPDATE {table} SET timing_fit=? WHERE job=?",(dump(fit) if fit else None,video["job"]))
        change={}
        left=cues[i]
        fields["video_source_image"]=""
        if kind=="split":
            ms=round(plan["end"]*1000/cfg["fps"])
            second=dict(left,id=other,num=max(x["num"] for x in cues)+1,start=ms,split_from=cid)
            cues[i:i+1]=[dict(left,end=ms),second]
            child={**fields,"cut_id":other,"start_ms":str(ms),"selected_image":"","selected_end_image":""}
            if body.get("copy_text") is not True:
                child.update({k:"" for k in TEXT})
            settings={k:row[k] for k in ("bindings","anima_settings","qwen_enhancer","ltx_enhancer","t2v","flf2v",
                      "input_mode_set","video_model","video_scale","video_padding","video_reference","use_vocals","end_settings")}
            settings.update(pid=pid,id=other,ord=i+2,fields=dump(child),
                            prompt_defaults=dump({k:child.get(k,"") for k in ("image_prompt","image_edit_prompt")}))
            c.execute("INSERT INTO cuts("+",".join(settings)+") VALUES("+",".join("?" for _ in settings)+")",tuple(settings.values()))
            if row["end_chosen"]:
                job=transfer_end(c,pid,row["end_chosen"],other,project_store.current().paths,created)
                update(c,pid,other,dict(end_chosen=job))
                entry["protect"].append(job)
            fields["end_ms"]=str(ms)
            change.update(end_chosen=None,end_settings=None)
        else:
            right=cues.pop(i+1)
            trailing=dict(c.execute("SELECT * FROM cuts WHERE pid=? AND id=?",(pid,other)).fetchone())
            update(c,pid,other,dict(archived=1))
            text="\n".join(x["text"] for x in (left,right))
            cues[i]=dict(left,end=right["end"],text=text,
                         merged_from=[*left.get("merged_from",[cid]),*right.get("merged_from",[other])])
            lyric="\n".join(v for v in (fields.get("lyric"),json.loads(trailing["fields"]).get("lyric")) if v)
            fields.update(end_ms=str(right["end"]),lyric=lyric,lyric_start_ms="",lyric_end_ms="")
            for key in plan["missing"]:change[key]=None
            for table in ("takes","clips","post_jobs"):
                entry["protect"].extend(x[0] for x in c.execute(f"SELECT job FROM {table} WHERE pid=? AND cut=? AND status IN ('done','imported')",(pid,other)))
            job=transfer_end(c,pid,trailing["end_chosen"],cid,project_store.current().paths,created) if row["flf2v"] else None
            change.update(end_chosen=job,end_settings=trailing["end_settings"] if row["flf2v"] else None)
            if job:entry["protect"].append(job)
        fields.pop("selected_end_image",None)
        change["fields"]=dump(fields)
        update(c,pid,cid,change)
        entry["after"]={k:change.get(k,row[k]) for k in CHANGES}
        moves["moves"].append(entry)
    reorder(c,pid,cues)
    c.execute("UPDATE timelines SET cues=?,revision=?,previous=? WHERE pid=?",
              (dump(cues),uuid.uuid4().hex,dump(moves) if moves["moves"] else None,pid))


def undo(c,pid,entry,cues,i,row,fields,cfg,audio):
    cid=entry["left"]
    split=entry["kind"]=="split"
    update(c,pid,entry["right"],dict(archived=int(split)))
    cues[i:i+(2 if split else 1)]=entry["before"]
    before=cues[i]
    target=[video_format.frame(before[k],cfg["fps"]) for k in ("start","end")]
    bt.remap_candidates(c,pid,cid,fields,target,cfg,audio,merge=split)
    for job,previous in entry["fits"].items():
        for table in ("clips","post_jobs"):
            c.execute(f"UPDATE {table} SET timing_fit=? WHERE pid=? AND job=?",(previous,pid,job))
    changes={k:entry["values"][k] for k in CHANGES if row[k]==entry["after"][k]}
    for key in PICKS:
        if row[key] and row[key] not in entry["fits"]:
            table="post_jobs" if key=="upscale_pick" else "clips"
            new=c.execute(f"SELECT timing_fit FROM {table} WHERE job=?",(row[key],)).fetchone()
            if new and bt.insufficient(new):changes[key]=None
    fields.update(start_ms=str(before["start"]),end_ms=str(before["end"]))
    for key,value in entry["fields"].items():
        if key=="video_source_image" and (fields.get(key) or row["chosen"]!=entry["chosen"]
                                          or fields.get("video_prompt")!=entry["prompt"]):continue
        if value is None:fields.pop(key,None)
        else:fields[key]=value
    update(c,pid,cid,dict(changes,fields=dump(fields)))
    restore_sync(c,entry)
