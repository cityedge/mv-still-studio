"""Save the final displayed frame at source resolution and register it as an imported still."""
import hashlib
import json
import re
import tempfile
from pathlib import Path

import external_media
import media
import motion
import project_store
import video_format


def selection(c,ctx,body):
    cid,job=body["cut"],body["job"]
    if not isinstance(job,str) or not re.fullmatch(r"[0-9a-f]{32}",job):
        raise ValueError("動画候補が不正です / Invalid video candidate")
    cfg,audio,_=video_format.read_project(c,ctx.id)
    cuts={r["id"]:json.loads(r["fields"]) for r in c.execute(
        "SELECT id,fields FROM cuts WHERE pid=? AND archived=0 ORDER BY ord,id",(ctx.id,))}
    window=motion.frame_windows(cuts.items(),cfg).get(cid)
    if not window or window!=body.get("window"):
        raise ValueError("シーンの区間・順番が変わりました。開き直してください / Refresh the scene timing and order")
    kind=body["kind"]
    if kind=="upscale":
        row=c.execute("SELECT * FROM post_jobs WHERE pid=? AND cut=? AND job=? AND kind='clip' AND status='done'",
                      (ctx.id,cid,job)).fetchone()
        path=ctx.paths/"upscaled"/(job+".mp4")
        mode,fit="upscale","hold"
    elif kind=="video":
        row=c.execute("SELECT * FROM clips WHERE pid=? AND cut=? AND job=? AND status='done'",
                      (ctx.id,cid,job)).fetchone()
        if row:
            snap=json.loads(row["snap"])
            asset=snap.get("external")
            mode,fit=("imported",asset["fit"]) if asset else (row["mode"],"hold")
            path=external_media.candidate_path(ctx.paths,"videos",job+".mp4",snap)
    else:
        raise ValueError("Invalid video type")
    if not row or not path.is_file():
        raise ValueError("完成した動画が見つかりません / Completed video is missing")
    if fit!=body.get("fit","hold"):
        raise ValueError("尺不足時の設定が変わりました。開き直してください / Refresh the clip's duration setting")
    origin={"cut":cid,"job":job,"mode":mode,"fit":fit,"start":window["start"],"end":window["end"],"fps":window["fps"]}
    timing=motion.boundary_timing.fit(row,cuts[cid],cfg,audio)
    if timing:origin["timing_fit"]=timing
    if kind=="video" and snap.get("handles"):origin["handles"]=snap["handles"]
    return path,external_media.stamp(path),origin,window["next"]


def save(s,ctx,body):
    with ctx.connection() as c:
        c.execute("BEGIN")
        source=selection(c,ctx,body)
    path,_,origin,next_cut=source
    frames=origin["end"]-origin["start"]
    # Apply the same trim, resampling and hold/loop rules as the review export.
    # A shifted scene can end inside the candidate's saved tail.
    with tempfile.TemporaryDirectory(dir=ctx.paths.resolve("_studio")) as tmp:
        inputs,vf=media.fit_video(path,media.video_info(path),frames,origin["fps"],origin["fit"],Path(tmp),"last",origin.get("timing_fit"),handles=origin.get("handles"))
        png=media.run("ffmpeg",["-y",*inputs,"-an","-map","0:v:0","-vf",f"{vf},trim=start_frame={frames-1}",
                               "-frames:v",1,"-pix_fmt","rgb24","-c:v","png","-f","image2pipe","pipe:1"])
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("最終フレームを取得できません / No final frame was decoded")
    digest=hashlib.sha256(png).hexdigest()
    key=hashlib.sha256((digest+s.dump(origin)).encode()).hexdigest()[:20]
    label=re.sub(r"[^A-Za-z0-9_-]","_",origin["cut"])[:48]
    relative=f"inputs/stills/last-frames/{label}_last_f{frames}_{key}.png"
    target=ctx.paths.resolve(relative)
    created=False
    with ctx.mutex:
        try:
            with s.db() as c:
                if selection(c,ctx,body)!=source:
                    raise ValueError("動画またはシーンが変更されました / Clip or scene changed during extraction")
                target.parent.mkdir(parents=True,exist_ok=True)
                try:
                    file=target.open("xb")
                except FileExistsError:
                    if project_store.digest(target)!=digest:
                        raise ValueError("保存先のPNGが変更されています / The saved PNG has been modified")
                else:
                    created=True
                    with file:
                        file.write(png)
                job=None
                if next_cut is not None:
                    row=c.execute("""SELECT job FROM takes WHERE pid=? AND cut=? AND status='imported'
                                     AND json_extract(snapshot,'$.external.path')=?""",(ctx.id,next_cut,relative)).fetchone()
                    job=row[0] if row else s.uid()
                    if not row:
                        meta={"path":relative,"sha256":digest,"last_frame":origin}
                        external_media.add_imported_still(s,c,ctx.id,next_cut,job,meta)
            return {"path":relative,"next":next_cut,"job":job}
        except BaseException:
            if created: target.unlink(missing_ok=True)
            raise
