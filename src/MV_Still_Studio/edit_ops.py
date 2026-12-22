"""Non-destructive, frame-based changes to one saved layout."""
from collections import Counter
from dataclasses import replace
from functools import lru_cache
import json
import uuid

import edit_timeline as et
import media
import boundary_timing
import external_media
import video_format
import project_store
import scene_transition


@lru_cache(maxsize=128)
def _video_info(path, size, mtime):
    return media.video_info(path)


def material(s, c, pid, edit, job):
    """Only resolve IDs from this project's completed takes. Never accept a path."""
    paths = project_store.current().paths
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
    fields = json.loads(s.record(c, pid, scene)["fields"])
    cfg, audio, _ = video_format.read_project(c, pid)
    timing = boundary_timing.fit(row, fields, cfg, audio)
    if timing and timing["fps"] == edit.fps:
        window = tuple(timing["origin"])
    elif "cutin_ms" in fields:
        window = et._window(0, fields["cutin_ms"], edit.fps)
    elif fields.get("start_ms") is not None and fields.get("end_ms") is not None:
        window = et._window(int(fields["start_ms"]), int(fields["end_ms"]), edit.fps)
    else:
        window = guide(edit, scene)
    stage = "image" if image else video["mode"] if video else "upscale"
    snap = json.loads(image["snapshot"] if image else row["snap"]) or {}
    if image:
        path = external_media.candidate_path(s.DATA, "images", image["image"], snap)
    elif video:
        path = external_media.candidate_path(s.DATA, "videos", job+".mp4", snap)
    else:
        path = s.DATA/"upscaled"/(job+".mp4")
    relative = paths.relative(path)
    if not path.is_file():
        raise ValueError("素材ファイルがありません / Missing footage")
    duration = None
    if not image:
        stat = path.stat()
        duration = _video_info(path, stat.st_size, stat.st_mtime_ns)["duration"]
        if "cutin_ms" in fields:
            window = (0, round(duration * edit.fps))
    handles = media.available_handles(path, snap.get("handles")) if video else {}
    return scene, et.Source(job, stage, relative, (snap.get("external") or {}).get("fit"),
                            tuple(handles.items()), window, duration)


def guide(edit, scene):
    for cid, a, b in edit.guides:
        if cid == scene:
            return et._window(a, b, edit.fps)
    raise ValueError("基準区間がありません / No matching guide")


def describe(s, c, pid, edit, job):
    scene, src = material(s, c, pid, edit, job)
    p = et.Placement("", scene, src, 0, 0, 0)
    lo, hi = et.bounds(p, edit.fps)
    return dict(scene=scene, mode=src.stage, job=src.job, low=lo, high=hi,
                reference=src.reference, duration=src.external_duration)


def _window(edit, p, start, end, offset):
    fps = edit.fps
    if (any(type(x) is not int for x in (start, end, offset))
            or not 0 <= start < end <= round(edit.duration * fps)):
        raise ValueError("曲内の1コマ以上を指定してください / Invalid frame range")
    a, b = et.frames(p, fps)
    if p.source.stage == "image":
        offset = 0
    else:
        lo, hi = et.bounds(p, fps)
        # Respect existing boundary padding, but do not introduce a new freeze
        # or loop by accidentally slipping past the end of the source.
        if (offset < min(lo, p.source_in) or
                offset+end-start > max(hi, p.source_in+b-a)):
            raise ValueError("素材の使用範囲を確認してください / Outside available source frames")
    return replace(p, start_ms=p.start_ms if a == start else et.millis(start, fps),
                   end_ms=p.end_ms if b == end else et.millis(end, fps), source_in=offset)


def _fill(s, c, pid, edit, policy):
    proposal = et.capture(s, c, pid, dict(source="prefer" if policy == "prefer" else "final",
                                         allow_gaps=True, audio_mode="aac"))
    if (proposal.master, proposal.fps) != (edit.master, edit.fps):
        raise ValueError("原曲・FPSが異なります / Song or frame rate changed")
    current = list(edit.placements)
    guides = {cid:et._window(a,b,edit.fps) for cid,a,b in edit.guides}
    occupied = [et.frames(p, edit.fps) for p in current if p.source.job]
    if edit.fills:
        occupied.extend(et.frames(p, edit.fps) for p in et.compose(edit).placements if p.fill)
    count = 0
    for candidate in proposal.placements:
        if not candidate.source.job:
            continue
        a,b = et.frames(candidate, edit.fps)
        if (a,b) != guides.get(candidate.scene):
            continue
        if any(x < b and a < y for x,y in occupied):
            continue
        blank = next((p for p in current if p.scene == candidate.scene and not p.source.job), None)
        if blank:
            current.remove(blank)
        current.append(replace(candidate, id=blank.id if blank else _id(), color=()))
        count += 1
    if not count:
        raise ValueError("補充できる空き区間はありません / No vacant guides with adopted footage")
    return current


def _id():
    return "P" + uuid.uuid4().hex[:10]


def transition(edit, body):
    """Never guess which exit from a repeated visible placement was intended."""
    effect, count = body.get("effect"), body.get("frames")
    matches = [(et.owner(l), et.owner(r), limit)
               for l,r,limit in et.joins(et.compose(edit).placements, edit.fps)
               if et.owner(l) == body.get("cut") and body.get("to", et.owner(r)) == et.owner(r)]
    if (len(matches) != 1 or effect not in scene_transition.EFFECTS
            or type(count) != int or not 2 <= count <= matches[0][2]):
        raise ValueError("切替位置・長さを確認 / Invalid transition or duration")
    left, right, _ = matches[0]
    edges = {(e.left,e.right):e for e in edit.transitions}
    if effect == "cut":
        edges.pop((left,right), None)
    else:
        edges[left,right] = et.Transition(left, right, effect, count)
    return replace(edit, transitions=tuple(edges.values()))


def _gap(edit, body):
    key, policy = body.get("gap"), body.get("mode")
    for name, _, _, left, right in et.holes(et.visible_parts(edit), edit.fps):
        if key == name:
            if (policy not in ("previous", "next", "black", "empty")
                    or policy == "previous" and not left or policy == "next" and not right):
                break
            fills = dict(edit.fills)
            if policy == "empty":
                fills.pop(key, None)
            else:
                fills[key] = policy
            return replace(edit, fills=tuple(fills.items()))
    raise ValueError("隙間の位置と補完方法を確認 / Invalid gap or fill mode")


def swap_stage(s, c, pid, edit, stage):
    """Follow the exact take's lineage. Never substitute a different performance."""
    if stage not in ("upscale", "final"):
        raise ValueError("Invalid finishing stage")
    pairs = {}
    for src, dst, raw in c.execute("""SELECT p.source,p.job,json_extract(p.snap,'$.source_window') FROM post_jobs p
            JOIN cuts c ON c.pid=p.pid AND c.id=p.cut
            WHERE p.pid=? AND p.status='done' AND p.kind='clip'
            ORDER BY (p.job IS c.upscale_pick) DESC,p.n DESC""", (pid,)):
        # The upscale may already contain a boundary adjustment. Map the
        # original frames using its frozen window, independent of later edits.
        window = json.loads(raw) if raw else None
        if window and window["fps"] != edit.fps:
            continue
        delta = window["target"][0] - window["origin"][0] if window else 0
        if stage == "final":
            src, dst, delta = dst, src, -delta
        pairs.setdefault(src, []).append((dst, delta))
    before = "final" if stage == "upscale" else "upscale"
    layers = list(edit.placements)
    changed, skipped, sizes = 0, [], Counter()
    for i, p in enumerate(layers):
        if p.source.stage != before:
            continue
        for job, delta in pairs.get(p.source.job, ()):
            try:
                scene, src = material(s, c, pid, edit, job)
            except (ValueError, OSError):
                continue
            if scene != p.scene or src.stage != stage:
                continue
            offset = p.source_in - delta
            candidate = replace(p, source=src, source_in=offset)
            start, end = et.frames(p, edit.fps)
            lo, hi = et.bounds(candidate, edit.fps)
            if lo <= offset and offset + end - start <= hi:
                if stage == "upscale":
                    path = project_store.current().paths.resolve(src.path)
                    stat = path.stat()
                    info = _video_info(path, stat.st_size, stat.st_mtime_ns)
                    sizes[info["width"], info["height"]] += 1
                layers[i] = candidate
                changed += 1
                break
        else:
            skipped.append(p.scene)
    if not changed:
        raise ValueError("差し替えられる同一テイクの素材がありません。ファイルと尺を確認してください / No matching footage with enough frames")
    direction = "完成 → 超解像 / Final → Upscale" if stage == "upscale" else "超解像 → 完成 / Upscale → Final"
    size = sizes.most_common(1)[0][0] if sizes else tuple(video_format.project_size(video_format.read_project(c, pid)[0]))
    warnings = [f"{direction} · {changed}", f"編集サイズ / Edit size · {size[0]} × {size[1]}"]
    if len(sizes) > 1:
        warnings.append("混在するため差し替えで最多の解像度を使用 / Mixed sizes. Using the most common replacement size.")
    if skipped:
        warnings.append(f"対応素材なし・尺不足のため維持 / Unchanged ({len(skipped)}) · " + ", ".join(dict.fromkeys(skipped)))
    return replace(edit, placements=tuple(layers), size=size), "", warnings


def change(s, c, pid, edit, policy, body):
    """A draft and a commit go through identical validation. No media is written."""
    action = body["action"]
    if action == "swap-stage":
        return swap_stage(s, c, pid, edit, body.get("stage"))
    target = next((p for p in edit.placements if p.id == body.get("cut")), None)
    layers = list(edit.placements)
    warnings = []
    selected = None
    if action == "transition":
        return transition(edit, body), "", []
    changed_gap = None
    if action == "gap":
        draft = _gap(edit, body)
        if draft.fills != edit.fills:
            changed_gap = body["gap"]
        edit = draft
    elif action == "roll":
        # At an overlap only the front clip defines the visible cut. For a
        # butt join, trim both sides, keeping their source/song sync fixed.
        pair = next(((et.owner(l),et.owner(r)) for l,r,_ in et.joins(et.compose(edit).placements,edit.fps)
                     if (et.owner(l),et.owner(r)) == (body.get("cut"),body.get("to"))), None)
        shift = body.get("shift")
        if not pair or type(shift) != int or abs(shift) != 1:
            raise ValueError("境界を確認 / Invalid switch")
        left, right = (next((p for p in layers if p.id == key),None) for key in pair)
        if not left or not right:
            raise ValueError("隙間の補完を解除してください / Clear the gap fill first")
        a,b = et.frames(left, edit.fps)
        x,y = et.frames(right, edit.fps)
        li,ri = layers.index(left),layers.index(right)
        if b == x or li > ri:
            layers[li] = _window(edit, left, a, b+shift, left.source_in)
        if b == x or ri > li:
            layers[ri] = _window(edit, right, x+shift, y, right.source_in+shift)
    elif action == "fill":
        layers = _fill(s, c, pid, edit, policy)
    elif action == "insert":
        scene, src = material(s, c, pid, edit, body.get("job"))
        p = et.Placement(_id(), scene, src, 0, 0, 0)
        selected = _window(edit, p, body.get("start"), body.get("end"), body.get("offset", 0))
        layers.append(selected)
    elif not target or (not target.source.job and action != "replace"):
        raise ValueError("配置を選択してください / Select a placement")
    elif action == "remove":
        layers.remove(target)
    elif action in ("front", "back"):
        layers.remove(target)
        layers.insert(0 if action == "back" else len(layers), target)
        selected = target
    else:
        if action == "duplicate":
            position = len(layers)
            target = replace(target, id=_id())
            layers.append(target)
        else:
            position = layers.index(target)
        if action in ("adjust", "duplicate"):
            selected = _window(edit, target, body.get("start"), body.get("end"), body.get("offset"))
        elif action == "restore":
            a,b = guide(edit, target.scene)
            selected = replace(target, start_ms=et.millis(a, edit.fps), end_ms=et.millis(b, edit.fps),
                               source_in=a-target.source.reference[0] if target.source.stage != "image" else 0)
        elif action == "replace":
            scene, src = material(s, c, pid, edit, body.get("job"))
            same = scene == target.scene and target.source.stage != "image"
            offset = target.source_in + target.source.reference[0]-src.reference[0] if same else 0
            selected = replace(target, scene=scene, source=src, source_in=offset if src.stage != "image" else 0)
            if not same or src.reference != target.source.reference:
                warnings.append("基準が異なる素材への差し替え / Different source or timing")
            a,b = et.frames(selected, edit.fps)
            lo,hi = et.bounds(selected, edit.fps)
            if src.stage != "image" and (offset < lo or offset+b-a > hi):
                warnings.append("不足部分は静止またはループで補います / Short footage will hold or loop")
        else:
            raise ValueError("Unknown edit action")
        layers[position] = selected
    result = replace(edit, placements=tuple(layers))
    parts = et.visible_parts(result)
    holes = {key for key,*_ in et.holes(parts, edit.fps)}
    fills = tuple(pair for pair in edit.fills if pair[0] in holes)
    if len(fills) != len(edit.fills):
        warnings.append(f"隙間の補完を解除 / Gap fills removed: {len(edit.fills)-len(fills)}")
        result = replace(result, fills=fills)
    linear = et.compose(result, parts)
    limits = {(et.owner(l),et.owner(r)):n for l,r,n in et.joins(linear.placements, edit.fps)}
    keep = []
    for edge in edit.transitions:
        pair = (edge.left, edge.right)
        limit = 0 if changed_gap in pair else limits.get(pair, 0)
        label = edge.left+" → "+edge.right+" · "
        if limit < 2 or (limit < edge.frames and body.get("shorten") is False):
            warnings.append(label+"切替を解除 / Transition will be removed")
            continue
        if limit < edge.frames:
            warnings.append(label+f"切替を短縮 / Shorten transition · {edge.frames} → {limit} f")
            edge = replace(edge, frames=limit)
        keep.append(edge)
    return replace(result, transitions=tuple(keep)), selected.id if selected else "", warnings
