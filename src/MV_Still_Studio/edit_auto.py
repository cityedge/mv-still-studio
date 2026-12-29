"""Resolve synchronized and free placements without changing picks or tracks."""
from collections import defaultdict
from dataclasses import replace
from functools import lru_cache
import json

import boundary_timing
import edit_timeline as et
import external_media
import media
import preview_selection
import timeline
import video_format


def _stale_fits(c, pid, latest):
    """Exclude stale baked frames even when the selected job ID hasn't changed."""
    import postprocess
    rows = c.execute("""SELECT p.* FROM post_jobs p JOIN cuts s ON s.pid=p.pid AND s.id=p.cut
        WHERE p.pid=? AND p.kind='clip' AND p.status='done' AND (? OR p.job=s.upscale_pick)
        AND json_type(p.snap,'$.timeline') IS NOT NULL""",(pid,latest))
    return {row["job"]:row["source"] for row in rows if not postprocess.valid_result(c,pid,row)}


def _candidates(c, pid, latest):
    groups = defaultdict(list)
    for table, mode, test in (
            ("clips", "mode", "status='done'"),
            ("post_jobs", "'upscale'", "status='done' AND kind='clip'"),
            ("takes", "'image'", "status IN ('done','imported') AND image IS NOT NULL")):
        # Only read full snapshots for jobs considered below. Polling must not
        # probe every file, load a workflow or fetch the generation board again.
        for row in c.execute(f"SELECT cut,job,{mode} AS stage FROM {table} WHERE pid=? AND {test} ORDER BY n DESC", (pid,)):
            groups[row["cut"],row["stage"]].append(row)
    for row in c.execute("SELECT * FROM cuts WHERE pid=?", (pid,)):
        cid = row["id"]
        for mode in (*preview_selection.STAGES, "image"):
            if mode=="image" and "t2v" in row.keys() and row["t2v"]:
                continue
            pick = row["chosen" if mode=="image" else mode+"_pick"]
            for item in preview_selection.ordered(groups[cid,mode], pick, latest):
                job = item["job"]
                if mode=="image" and job!=pick and "end_chosen" in row.keys() and job==row["end_chosen"]:
                    continue
                yield cid, mode, job, job!=pick


def _read(c, pid, paths, mode, job, provisional, window, fps, audio):
    """Return (source, natural song interval). Reject unknown timebases."""
    if mode=="image":
        image,raw = c.execute("SELECT image,snapshot FROM takes WHERE pid=? AND job=?", (pid, job)).fetchone()
        snap = json.loads(raw) or {}
        if provisional and snap.get("still_role")=="end":
            return None
        path = external_media.candidate_path(paths, "images", image, snap)
        if path.is_file():
            return et.Source(job,mode,paths.relative(path),None,(),window), window
        return None
    upscale = mode=="upscale"
    table = "post_jobs" if upscale else "clips"
    row = c.execute(f"SELECT * FROM {table} WHERE pid=? AND job=?", (pid, job)).fetchone()
    snap = json.loads(row["snap"])
    path = (paths/"upscaled"/(job+".mp4") if upscale else
            external_media.candidate_path(paths,"videos",job+".mp4",snap))
    if not path.is_file():
        return None
    parent = snap
    if upscale:
        import postprocess
        parent = postprocess.source_snapshot(c,pid,row)
        if not parent:
            return None
    external = parent.get("external")
    if not external and (parent.get("audio")!=audio or parent.get("config",{}).get("fps")!=fps):
        return None
    remap = boundary_timing.mapping(row,snap)
    natural = reference = window
    if remap:
        if (remap.get("short") or remap["fps"]!=fps or remap.get("audio",audio)!=audio or tuple(remap["target"])!=window):
            return None
        reference = tuple(remap["origin"])
        natural = tuple(boundary_timing.processing_window(remap))
    elif upscale and snap.get("source_window"):
        fitted = snap["source_window"]
        if fitted["fps"]!=fps or tuple(fitted["target"])!=window:
            return None
    elif not external:
        a,b = parent.get("a"),parent.get("b")
        if not (type(a) is int and type(b) is int and a==window[0] and b>a):
            return None
        natural = reference = (a,b)
    if upscale and snap.get("timeline"):
        layout = snap["timeline"]
        if layout["fps"]!=fps or layout["frames"]!=reference[1]-reference[0]:
            return None
    asset = external if external and not upscale else {}
    handles = media.available_handles(path, snap.get("handles"))
    return et.Source(job,mode,paths.relative(path),asset.get("fit"),tuple(handles.items()),reference,
                     asset.get("duration"),upscale_size(snap) if upscale else None), natural


def upscale_size(snap):
    # Post-processing records the verified dimensions. Do not probe every
    # clip at every board refresh or use the user's next upscale settings.
    size = snap.get("size")
    if isinstance(size, list) and len(size)==2 and all(type(n) is int and n>0 for n in size):
        return tuple(size)
    return None


@lru_cache(maxsize=128)
def video_info(path, size, mtime):
    return media.video_info(path)


def read_material(c, pid, paths, edit, job):
    """Only resolve IDs from this project's completed takes. Never accept a path."""
    if not isinstance(job, str):
        raise ValueError("素材を選択してください / Select footage")
    # Avoid decorating the entire generation board (or touching the
    # generation engines) for every slip, drag and audition.
    image = c.execute("SELECT cut,image,snapshot FROM takes WHERE pid=? AND job=? "
                      "AND status IN ('done','imported') AND image IS NOT NULL", (pid, job)).fetchone()
    video = c.execute("SELECT * FROM clips WHERE pid=? AND job=? AND status='done'", (pid, job)).fetchone()
    post = c.execute("SELECT * FROM post_jobs WHERE pid=? AND job=? AND kind='clip' AND status='done'",
                     (pid, job)).fetchone()
    row = image or video or post
    if row is None:
        raise ValueError("使用できる素材がありません / Missing or unfinished footage")
    scene = row["cut"]
    cut = c.execute("SELECT fields FROM cuts WHERE pid=? AND id=?", (pid,scene)).fetchone()
    if not cut:
        raise ValueError("素材のシーンがありません / Missing scene")
    fields = json.loads(cut[0])
    cfg, audio, _ = video_format.read_project(c, pid)
    timing = boundary_timing.fit(row, fields, cfg, audio)
    if timing and timing["fps"] == edit.fps:
        window = tuple(timing["origin"])
    elif "cutin_ms" in fields:
        window = et._window(0, fields["cutin_ms"], edit.fps)
    elif fields.get("start_ms") is not None and fields.get("end_ms") is not None:
        window = et._window(int(fields["start_ms"]), int(fields["end_ms"]), edit.fps)
    else:
        window = et._window(*guide_ms(edit, scene), edit.fps)
    stage = "image" if image else video["mode"] if video else "upscale"
    snap = json.loads(image["snapshot"] if image else row["snap"]) or {}
    if post and edit.automatic and snap.get("timeline"):
        import postprocess
        if not postprocess.valid_result(c,pid,post):
            raise ValueError("超解像の元動画・タイミングを確認 / Check upscale source and timing")
    if not timing and not image:
        original=snap
        if post and not snap.get("source_window"):
            import postprocess
            original=postprocess.source_snapshot(c,pid,post) or {}
        if original.get("guide_window") and original["config"]["fps"]==edit.fps:
            window=(original["a"],original["b"])
    if image:
        path = external_media.candidate_path(paths, "images", image["image"], snap)
    elif video:
        path = external_media.candidate_path(paths, "videos", job+".mp4", snap)
    else:
        path = paths/"upscaled"/(job+".mp4")
    relative = paths.relative(path)
    if not path.is_file():
        raise ValueError("素材ファイルがありません / Missing footage")
    duration = None
    if not image:
        stat = path.stat()
        duration = video_info(path, stat.st_size, stat.st_mtime_ns)["duration"]
        if "cutin_ms" in fields:
            window = (0, round(duration * edit.fps))
    handles = media.available_handles(path, snap.get("handles")) if video else {}
    return scene, et.Source(job, stage, relative, (snap.get("external") or {}).get("fit"),
                            tuple(handles.items()), window, duration,
                            upscale_size(snap) if stage=="upscale" else None)


def guide_ms(edit, scene):
    for cid, a, b in edit.guides:
        if cid == scene:
            return a,b
    raise ValueError("基準区間がありません / No matching guide")


def adopted(c,pid,scene,src):
    if src.stage not in ("final","upscale"):
        return False
    return c.execute(f"SELECT 1 FROM cuts WHERE pid=? AND id=? AND {src.stage}_pick=?",
                     (pid,scene,src.job)).fetchone() is not None


def _sleep(p, problem=""):
    empty = et.Source("", "empty", "", None, (), p.source.reference)
    # Dropping the file reference must not forget which take supplied an
    # already approved hold/loop. Repeated refreshes can sleep the slot again.
    resume = p.resume_fit_job if p.dormant else (p.source.job if p.source.fit else "")
    return replace(p, source=empty, dormant=True, pending=problem, provisional=False, resume_fit_job=resume)


def _replacement_bounds(previous, updated, fps, stale):
    """A fit change may reuse an existing padded span, never extend another take."""
    lo, hi = et.bounds(updated,fps)
    src = updated.source
    old = previous.source
    if src.fit and (old.job==src.job or stale.get(old.job)==src.job
                    or previous.dormant and previous.resume_fit_job==src.job):
        a,b = et.frames(previous,fps)
        offset = previous.source_in + old.reference[0] - src.reference[0]
        lo, hi = min(lo,offset), max(hi,offset+b-a)
    return lo,hi


def _free_choices(c, pid, paths, edit, layers, stale):
    """Keep the timeline window and the source IN, including while no pick exists.

    A free placement has no song sync point. Its source may be a cut-in with no
    guide, or a copy of a timed scene. Never substitute a preview candidate.
    """
    if not any(not p.sync and not p.pinned for p in layers):
        return layers
    picks = {cid:(up,final,fit) for cid,up,final,fit in c.execute(
        """SELECT s.id,s.upscale_pick,s.final_pick,json_extract(v.snap,'$.external.fit')
        FROM cuts s LEFT JOIN clips v ON v.pid=s.pid AND v.job=s.final_pick WHERE s.pid=?""", (pid,))}
    cache = {}

    def follow(p):
        if p.sync or p.pinned:
            return p
        up, final, fit = picks.get(p.scene,(None,None,None))
        problem = ""
        for job in (None if p.final_only else up, final):
            if not job or job in stale:
                continue
            if job == p.source.job and not p.dormant and paths.resolve(p.source.path).is_file():
                source = replace(p.source,fit=fit) if job==final and fit else p.source
                return replace(p,source=source,pending=problem,provisional=False)
            if job not in cache:
                try:
                    cache[job] = read_material(c,pid,paths,edit,job)
                except (OSError, ValueError):
                    cache[job] = (None,None)
            scene, src = cache[job]
            if scene != p.scene or src.stage not in ("upscale","final"):
                problem = "採用素材を確認 / Check adopted footage"
                continue
            offset = p.source_in + p.source.reference[0] - src.reference[0]
            updated = replace(p,source=src,source_in=offset,dormant=False,pending=problem,provisional=False,resume_fit_job="")
            a,b = et.frames(updated,edit.fps)
            lo,hi = _replacement_bounds(p,updated,edit.fps,stale)
            if lo <= offset and offset+b-a <= hi:
                return updated
            problem = "尺不足 / Trim outside new source"
        return _sleep(p,problem)

    return tuple(map(follow,layers))


def _follow(p, found, provisional, start, end, fps, total, problem, stale):
    if not found:
        if p.source.job and problem and not p.dormant:
            return replace(p, pending=problem)
        # Retain the edit window and sync mapping, without pinning a rejected file.
        return _sleep(p,problem)
    src, (first,last) = found
    a,b = et._window(start,end,fps)
    body = (start if a==first else et.millis(first,fps),
            end if b==last else et.millis(min(total,last),fps))
    point = et.SyncPoint(src.reference[0],0,body)
    trims = p.trim_ms()
    updated = et.synchronized(p.id,p.scene,src,point,trims,fps,p.color)
    left,right = et.frames(updated,fps)
    lo,hi = _replacement_bounds(p,updated,fps,stale)
    if (not 0 <= left < right <= total or src.stage!="image" and (
            trims[0] is not None and updated.source_in < lo or
            trims[1] is not None and updated.source_in+right-left > hi)):
        return replace(p,pending="尺不足 / Trim outside new source")
    return replace(updated, locked=p.locked, hidden=p.hidden, provisional=provisional,
                   effects=p.effects, skip_global=p.skip_global, final_only=p.final_only,
                   preset_override=p.preset_override)


def resolve(c, pid, paths, guides, placements, fps, audio, duration, latest, *, stale=None):
    if stale is None:
        stale = _stale_fits(c,pid,latest)
    by_scene = {p.scene:p for p in placements if p.sync}
    wanted = {}
    total = round(duration*fps)
    for cid,start,end in guides:
        window = et._window(start,end,fps)
        if not 0 <= window[0] < window[1] <= total:
            continue
        if cid not in by_scene:
            src = et.Source("","empty","",None,(),window)
            by_scene[cid] = et.synchronized(et.initial_id(cid),cid,src,et.SyncPoint(window[0],0,(start,end)),
                                            (None,None),fps)
        if not by_scene[cid].pinned:
            wanted[cid] = (start,end,window)
    choices, errors = {}, {}
    for cid, mode, job, provisional in _candidates(c,pid,latest):
        if cid not in wanted or cid in choices or job in stale:
            continue
        if by_scene[cid].final_only and (mode!="final" or provisional):
            continue
        found = _read(c,pid,paths,mode,job,provisional,wanted[cid][2],fps,audio)
        if found:
            choices[cid] = (found,provisional)
        elif not provisional:
            errors[cid] = "素材・同期位置を確認 / Check source and timing"
    for cid,(start,end,_) in wanted.items():
        found, provisional = choices.get(cid,(None,False))
        previous = by_scene[cid]
        if previous.provisional and not latest and not previous.pending:
            previous = _sleep(previous)
        updated = _follow(previous,found,provisional,start,end,fps,total,errors.get(cid,""),stale)
        if updated.pending and updated.source.job:
            # An old take held for comparison is not a fixed reference. It may
            # already be gone when undo restores the previous trim.
            if updated.source.job in stale or not paths.resolve(updated.source.path).is_file():
                updated = _sleep(updated,updated.pending)
            elif not adopted(c,pid,cid,updated.source):
                updated = replace(updated,provisional=True)
        by_scene[cid] = updated
    current = {cid for cid,_,_ in guides}
    for cid,p in by_scene.items():
        if cid not in current:
            by_scene[cid] = replace(p,dormant=True,pending="基準区間なし / Missing guide")
        elif p.pinned and p.pending=="基準区間なし / Missing guide":
            by_scene[cid] = replace(p,dormant=False,pending="")
    result = [by_scene.pop(p.scene) if p.sync else p for p in placements]
    return tuple(result + list(by_scene.values()))


def refresh(c, pid, paths, edit):
    cfg, audio, _ = video_format.read_project(c,pid)
    if cfg["fps"]!=edit.fps or not audio or paths.relative(paths/"audio"/audio)!=edit.master:
        return replace(edit,placements=tuple(replace(p,pending="原曲・FPS変更 / Song or FPS changed")
                       if p.sync and not p.pinned else p for p in edit.placements))
    guides = tuple((cue["id"],int(cue["start"]),int(cue["end"])) for cue in timeline.load(c,pid)[0])
    stale = _stale_fits(c,pid,edit.latest)
    layers = resolve(c,pid,paths,guides,edit.placements,edit.fps,audio,edit.duration,edit.latest,stale=stale)
    return replace(edit,guides=guides,placements=_free_choices(c,pid,paths,edit,layers,stale))
