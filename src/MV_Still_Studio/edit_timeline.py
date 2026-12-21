"""Only initial placement reads the generation board.

A detached timeline can be compiled for the existing
FFmpeg renderer even after the generating project is closed or moved.
"""
from dataclasses import dataclass, replace
from fractions import Fraction
import wave

import media
import project_store
import scene_transition


@dataclass(frozen=True)
class Source:
    job: str
    stage: str
    path: str                 # Relative to the project, including imported material.
    fit: str | None           # Short external clip policy, if one was specified.
    handles: tuple[tuple[str, int], ...]
    reference: tuple[int, int]  # Original song interval in project frames, not file duration.
    external_duration: float | None = None


@dataclass(frozen=True)
class Placement:
    id: str
    scene: str                # Provenance only. Never look up a new take by this ID.
    source: Source
    start_ms: int             # Absolute endpoints, before rounding to delivery frames.
    end_ms: int
    source_in: int            # Project frames relative to body start. May use preroll.
    color: tuple[tuple[str, int], ...] = ()
    fill: str = ""  # Only on a resolved gap, never on editable footage.


@dataclass(frozen=True)
class Transition:
    left: str
    right: str
    effect: str
    frames: int


@dataclass(frozen=True)
class Edit:
    master: str
    duration: Fraction
    fps: int
    size: tuple[int, int]
    placements: tuple[Placement, ...]
    transitions: tuple[Transition, ...]
    quality: tuple[tuple[str, str | int], ...]
    audio_kbps: int
    original_song: str | None
    unapplied: tuple[tuple[str, str], ...] = ()  # Legacy effects without a matching placement.
    guides: tuple[tuple[str, int, int], ...] = ()
    fills: tuple[tuple[str, str], ...] = ()  # Exact hole (range + neighbours), policy.


def _window(start_ms, end_ms, fps):
    return (round(Fraction(start_ms, 1000) * fps), round(Fraction(end_ms, 1000) * fps))


def capture(studio, c, pid, options=None):
    """Import the adopted final or upscale cut once, in a read-only transaction.

    Keep the v2.6 all-final and all-upscaled policies strict for comparison.
    The optional 'prefer' policy fills unselected upscales with adopted finals.
    """
    import json
    import motion
    import postprocess
    import preview_selection
    import scene_color
    import timeline
    import video_format

    options = options or {}
    policy = options.get("source", "final")
    if policy not in ("final", "upscale", "prefer", "preview", "empty"):
        raise ValueError("Invalid initial source policy")
    cfg, audio, _ = video_format.read_project(c, pid)
    cues = timeline.load(c, pid)[0]
    if not audio or not cues:
        raise ValueError("原曲・SRTを確認 / Set the song and timeline")
    paths = project_store.Paths(studio.DATA)
    master = paths / "audio" / audio
    with wave.open(str(master), "rb") as song:
        duration = Fraction(song.getnframes(), song.getframerate())
    fps = cfg["fps"]
    rows = {cue["id"]: studio.record(c, pid, cue["id"]) for cue in cues}
    placements = []
    missing = []
    preview = ({scene["id"]: scene["preview_source"] for scene in studio.state(c, pid)["cuts"]}
               if policy == "preview" else {})
    for i, cue in enumerate(cues if policy != "empty" else (), 1):
        cid = cue["id"]
        row = rows[cid]
        upscale = policy == "upscale" or (policy == "prefer" and bool(row["upscale_pick"]))
        if policy == "preview":
            selected = preview[cid]
            path, kind = preview_selection.export_media(selected, studio.DATA, c)
            stage = selected.get("mode", "image")
            job = selected.get("job")
            info = {**selected.get("external", {}), **selected}
            if kind == "still" and selected["kind"] != "image":
                # The movie disappeared after selection. Do not pin the fallback to its ID.
                path = ""
        else:
            stage = "upscale" if upscale else "final"
            job = row["upscale_pick"] if upscale else row["final_pick"]
            try:
                path, kind, info = motion.final_export_source(studio, c, pid, row, cfg, audio, upscale)
            except ValueError:
                # A missing or stale upscale must not prevent a mixed layout.
                if policy != "prefer" or not upscale:
                    raise
                stage, job = "final", row["final_pick"]
                path, kind, info = motion.final_export_source(studio, c, pid, row, cfg, audio, False)
            info = info or {}
        if not path:
            if not options.get("allow_gaps"):
                missing.append(cid)
                continue
            stage, job, info = "empty", "", {}
        handles = media.available_handles(path, info.get("handles"))
        start, end = int(cue["start"]), int(cue["end"])
        window = _window(start, end, fps)
        timing = info.get("timing_fit")
        source = Source(job, stage, paths.relative(path) if path else "",
                        info.get("fit"), tuple(handles.items()),
                        tuple(timing["origin"]) if timing else window, info.get("duration"))
        placements.append(Placement(f"P{i:04d}", cid, source, start, end,
                                    window[0] - source.reference[0], tuple(scene_color.read(row).items()) if path else ()))
    if missing:
        raise ValueError("本番採用が必要 / Choose current final clips: " + ", ".join(missing))

    # Resolve the old scene-to-scene settings once. All subsequent edge lookups
    # are by placement identity, including when the same source is used twice.
    ids = {p.scene: p.id for p in placements if p.source.job}
    edges = scene_transition.boundaries(cues, fps, rows) if placements else {}
    transitions = tuple(Transition(ids[cid], ids[edge["to"]], edge["effect"], edge["frames"])
                        for cid, edge in edges.items()
                        if edge["effect"] != "cut" and cid in ids and edge["to"] in ids)
    applied = {edge.left for edge in transitions}
    unapplied = []
    for cid, row in rows.items():
        if cid not in ids and scene_color.read(row):
            unapplied.append((cid, "color"))
        legacy = json.loads(row["next_transition"]) if "next_transition" in row.keys() else {}
        if legacy.get("effect", "cut") != "cut" and ids.get(cid) not in applied:
            unapplied.append((cid, "transition"))
    prefs = postprocess.delivery_settings(c, pid, options)
    original = None
    if prefs["audio_mode"] == "copy":
        original = paths.relative(motion.original_song(paths, master))
    size = (postprocess.settings(c, pid)["output_size"] if policy in ("upscale", "prefer")
            else video_format.project_size(cfg))
    return Edit(paths.relative(master), duration, fps, tuple(size), tuple(placements),
                transitions, tuple(prefs["quality"].items()), prefs["audio_kbps"], original, tuple(unapplied),
                tuple((cue['id'], int(cue['start']), int(cue['end'])) for cue in cues))


def frames(p, fps):
    return _window(p.start_ms, p.end_ms, fps)


def millis(frame, fps):
    return round(Fraction(frame * 1000, fps))


def bounds(p, fps):
    """Usable source interval in project frames, including available handles."""
    src = p.source
    h = dict(src.handles)
    factor = Fraction(fps, h.get("fps", fps))
    length = round(src.external_duration * fps) if src.external_duration else src.reference[1] - src.reference[0]
    return -round(h.get("before", 0)*factor), length + round(h.get("after", 0)*factor)


def owner(p):
    return p.id.partition("~")[0]


def visible_parts(edit):
    """Resolve the back-to-front stack once for both preview and FFmpeg.

    Count even fully obscured placements. Split at frame boundaries, never
    restart a source when it becomes visible again, and retain original ms
    for untouched cuts (including exports matched to a different fps).
    """
    fps = edit.fps
    total = round(edit.duration * fps)
    starts, ends, times = {}, {}, {}
    layers = {}
    for rank, p in enumerate(edit.placements):
        a, b = frames(p, fps)
        if p.id in layers or not 0 <= a < b <= total:
            raise ValueError(p.id + " · 配置区間を確認 / Invalid placement")
        layers[p.id] = rank
        starts.setdefault(a, []).append(p)
        ends.setdefault(b, []).append(p)
        times[a], times[b] = p.start_ms, p.end_ms
    # Deleting or moving an initial placement leaves an unfilled interval.
    # Preserve actual gaps in the original SRT as black, as in v2.
    for scene, start, end in edit.guides:
        a, b = _window(start, end, fps)
        if b <= a:
            continue
        gap = Placement("gap-" + scene, scene, Source("", "empty", "", None, (), (a,b)), start, end, 0)
        starts.setdefault(a, []).append(gap)
        ends.setdefault(b, []).append(gap)
        times[a], times[b] = start, end
    active = {}
    runs = []
    points = sorted(times)
    for a, b in zip(points, points[1:]):
        for p in ends.get(a, ()):
            active.pop(p.id, None)
        for p in starts.get(a, ()):
            active[p.id] = p
        if not active:
            continue
        real = [p for p in active.values() if p.source.job]
        if len(real) > 2:
            raise ValueError(f"{a}–{b} f · 同時に配置できるのは2本までです / At most two placements")
        p = max(real or active.values(), key=lambda x: layers.get(x.id, -1))
        if runs and runs[-1][0] is p and runs[-1][2] == a:
            runs[-1] = (p, runs[-1][1], b)
        else:
            runs.append((p,a,b))
    seen, parts = {}, []
    for p, a, b in runs:
        n = seen[p.id] = seen.get(p.id, 0) + 1
        parts.append(replace(p, id=p.id if n == 1 else f"{p.id}~{n}",
                             start_ms=times[a], end_ms=times[b],
                             source_in=p.source_in + a - frames(p, fps)[0]))
    return parts


def holes(parts, fps):
    """One decision per continuous uncovered interval, even across guides."""
    i = 0
    while i < len(parts):
        if parts[i].source.stage != "empty":
            i += 1
            continue
        j = i+1
        while (j < len(parts) and parts[j].source.stage == "empty"
               and frames(parts[j-1], fps)[1] == frames(parts[j], fps)[0]):
            j += 1
        a, b = frames(parts[i], fps)[0], frames(parts[j-1], fps)[1]
        left = parts[i-1] if i and frames(parts[i-1], fps)[1] == a else None
        right = parts[j] if j < len(parts) and frames(parts[j], fps)[0] == b else None
        key = f"G{a}-{b}-{owner(left) if left else ''}-{owner(right) if right else ''}"
        yield key, i, j, left, right
        i = j


def compose(edit, parts=None):
    fps = edit.fps
    parts = visible_parts(edit) if parts is None else list(parts)
    fills = dict(edit.fills)
    gaps = list(holes(parts, fps)) if fills else []
    for key, i, j, left, right in reversed(gaps):
        policy = fills.get(key)
        if not policy:
            continue
        start, end = parts[i].start_ms, parts[j-1].end_ms
        if policy == "black":
            src = Source("", "black", "", None, (), _window(start, end, fps))
            gap = Placement(key, "", src, start, end, 0, fill=policy)
        else:
            p = left if policy == "previous" else right
            if not p:
                raise ValueError("隙間の補完元がありません / Missing hold source")
            a, b = frames(p, fps)
            offset = p.source_in + (b-a-1 if policy == "previous" else 0)
            gap = replace(p, id=key, start_ms=start, end_ms=end, source_in=offset, fill=policy)
        parts[i:j] = [gap]
    edges = {(e.left, e.right): e for e in edit.transitions}
    applicable = []
    for left, right, limit in joins(parts, fps):
        edge = edges.get((owner(left), owner(right)))
        if edge and 2 <= edge.frames <= limit:
            applicable.append(replace(edge, left=left.id, right=right.id))
    return replace(edit, placements=tuple(parts), transitions=tuple(applicable), guides=(), fills=())


def joins(parts, fps):
    for left, right in zip(parts, parts[1:]):
        a, b = frames(left, fps)
        x, y = frames(right, fps)
        limit = min(b-a, y-x)
        if (b == x and left.source.stage != "empty" and right.source.stage != "empty"
                and left.fill != "next" and right.fill != "previous"):
            yield left, right, limit


def _media_path(paths, relative):
    path = paths.resolve(relative)
    if not path.is_file():
        raise ValueError("編集素材がありません / Missing edit source: " + relative)
    return str(path)


def _segment_options(p, fps):
    result = {"scene": p.id}  # The renderer uses this label to select a match reference.
    if p.color:
        result["color"] = dict(p.color)
    if p.source.fit:
        result["fit"] = p.source.fit
    if p.source.handles:
        result["handles"] = dict(p.source.handles)
    a, b = _window(p.start_ms, p.end_ms, fps)
    length = p.source.reference[1] - p.source.reference[0]
    if p.fill and p.source.stage not in ("black", "image"):
        result["freeze"] = True
    if result.get("freeze") or p.source_in or b - a != length or (p.source.external_duration and round(p.source.external_duration * fps) > length):
        # Fit uses absolute project frames so a different delivery FPS still
        # rounds both ends of a shifted window consistently with the handles.
        origin = a - p.source_in
        result["timing_fit"] = {"origin": [origin, origin + length],
                                "target": [a, b], "fps": fps}
    return result


def render_plan(edit, root, *, encoding="copy", reference=None):
    """Compile a linear edit without the database, SRT, selection or generator.

    Call compose() on a manual edit before passing the visible spans here.
    Gaps in the original cut list retain the v2.6 black frames.
    """
    if encoding not in ("copy", "match", "convert"):
        raise ValueError("Unknown export encoding")
    if not edit.placements or any(p.source.stage == "empty" for p in edit.placements):
        raise ValueError("未配置の区間があります / Unfilled edit")
    paths = project_store.Paths(root)
    delivery = {}
    if edit.original_song:
        delivery["original_song"] = _media_path(paths, edit.original_song)
    else:
        delivery["audio_kbps"] = edit.audio_kbps
    size, fps = edit.size, Fraction(edit.fps)
    if encoding == "convert":
        delivery["quality"] = dict(edit.quality)
    if encoding == "match":
        ref = next((p for p in edit.placements if p.id == reference), None)
        if ref is None or ref.source.stage in ("image", "black"):
            raise ValueError("基準の配置を選択してください / Select a reference placement")
        info = media.video_info(_media_path(paths, ref.source.path))
        media.check_join_reference(info, ref.id)
        size, fps = (info["width"], info["height"]), Fraction(info["fps"])
        delivery["reference_scene"] = ref.id

    segments, options = [], {}
    total = round(edit.duration * fps)
    head = last_ms = 0
    seen = set()
    for p in sorted(edit.placements, key=lambda item: item.start_ms):
        a, b = _window(p.start_ms, p.end_ms, fps)
        if p.id in seen or p.start_ms < last_ms or b <= a or b > total:
            raise ValueError(p.id + " · 配置区間を確認 / Invalid linear placement")
        seen.add(p.id)
        if a > head:
            segments.append(("", "black", a - head))
        options[str(len(segments))] = _segment_options(p, edit.fps)
        kind = "still" if p.source.stage == "image" else "video"
        if kind == "still" and encoding != "convert":
            raise ValueError("静止画を含むため変換して結合を選択してください / Choose conversion for still images")
        if p.source.stage == "black":
            segments.append(("", "black", b - a))
        else:
            segments.append((_media_path(paths, p.source.path), kind, b - a))
        head, last_ms = b, p.end_ms
    if head < total:
        segments.append(("", "black", total - head))
    edges = {e.left: {"to": e.right, "effect": e.effect, "frames": e.frames}
             for e in edit.transitions}
    transitions = scene_transition.export_edges(segments, options, edges, fps, edit.fps)
    if len(transitions) != len(edit.transitions):
        raise ValueError("切替位置・効果の長さを確認 / Unresolved edit transition")
    return {**delivery, "transitions": transitions, "fps": int(fps) if fps.denominator == 1 else str(fps),
            "audio": _media_path(paths, edit.master), "segments": segments,
            "segment_options": options, "size": list(size), "encoding": encoding, "preview": False}
