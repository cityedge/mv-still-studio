"""Timeline calculations operate on a resolved snapshot of the generation board.

A detached timeline can be compiled for the existing
FFmpeg renderer even after the generating project is closed or moved.
"""
from dataclasses import dataclass, replace
from fractions import Fraction
import hashlib
import re
import wave

import media
import project_store
import scene_color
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
    upscale_size: tuple[int, int] | None = None


@dataclass(frozen=True)
class SyncPoint:
    """Song and source frames use the edit FPS. Source zero is after preroll."""
    song_frame: int
    source_frame: int
    body_ms: tuple[int, int]  # Untrimmed endpoints, preserving original subtitle precision.

    def at(self, frame):
        return self.source_frame + frame - self.song_frame


@dataclass(frozen=True)
class Placement:
    id: str
    scene: str                # Only automatic synchronized placements follow this scene.
    source: Source
    start_ms: int             # Absolute endpoints, before rounding to delivery frames.
    end_ms: int
    source_in: int            # Project frames relative to body start. May use preroll.
    color: tuple[tuple[str, int], ...] = ()
    fill: str = ""  # Only on a resolved gap, never on editable footage.
    sync: SyncPoint | None = None  # None for free placements, including v3.0/3.1 snapshots.
    pinned: bool = False
    locked: bool = False
    hidden: bool = False
    dormant: bool = False
    provisional: bool = False
    pending: str = ""
    # Keep explicit trims even if a replacement happens to end at that exact time.
    explicit: tuple[bool, bool] = (False, False)
    track: str = ""  # Persistent group for free clips, never a sync lane number.
    skip_global: bool = False
    effects: tuple = ()
    effect_window: tuple = ()  # Resolved spans keep the original trimmed interval.
    final_only: bool = False  # Follow the final pick even when an upscale is adopted.
    resume_fit_job: str = ""  # Dormant import identity only. Never a playable or protected file.
    preset_override: tuple | None = None  # None inherits. An empty tuple explicitly disables the preset.

    def source_at(self, frame, fps):
        if self.sync:
            return self.sync.at(frame)
        return self.source_in + frame - frames(self, fps)[0]

    def trim_ms(self):
        """An untouched end follows the body. An edited end is absolute song time."""
        return tuple(None if actual == natural and not fixed else actual
                     for actual, natural, fixed in zip((self.start_ms, self.end_ms), self.sync.body_ms, self.explicit))


@dataclass(frozen=True)
class Transition:
    left: str
    right: str
    effect: str
    frames: int
    anchor: str = ""
    at: int | None = None
    fit: int = 0  # Minimum length approved by the editor. Keep the requested length.

    @property
    def id(self):
        return switch_id(self.left, self.right, self.anchor)


def switch_id(left, right, anchor):
    # Independent of the visible fragment number, track, source take and song position.
    return hashlib.sha256(repr((left,right,anchor)).encode()).hexdigest()[:24]


@dataclass(frozen=True)
class Priority:
    cut: str
    start: int
    end: int
    enter: str  # Separate endpoint IDs survive a split in the middle.
    leave: str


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
    automatic: bool = False
    latest: bool = False
    preferences: tuple[Priority, ...] = ()
    global_color: tuple = ()
    global_enabled: bool = True
    retro: tuple = ()
    basic_enabled: bool = True


def _window(start_ms, end_ms, fps):
    return (round(Fraction(start_ms, 1000) * fps), round(Fraction(end_ms, 1000) * fps))


def initial_id(scene):
    # Keep familiar P0001 IDs for C001 etc. Reordering the guides must not
    # transfer a placement's identity to a different cut.
    if re.fullmatch(r"C[0-9]+", scene):
        return "P0" + scene[1:]
    return "P_" + scene.encode("utf-8").hex()


def sync_point(source, start_ms, end_ms, fps, offset):
    """Recover the whole body even if the board already shifted a boundary."""
    start, end = _window(start_ms, end_ms, fps)
    first = start - offset
    last = first + source.reference[1] - source.reference[0]
    return SyncPoint(first, 0, (start_ms if start == first else millis(first, fps),
                                end_ms if end == last else millis(last, fps)))


def synchronized(key, scene, source, sync, trims, fps, color=()):
    start, end = (base if trim is None else trim for base, trim in zip(sync.body_ms, trims))
    offset = sync.at(_window(start, end, fps)[0])
    return Placement(key, scene, source, start, end, offset, color, sync=sync,
                     explicit=tuple(t is not None and t == v for t,v in zip(trims,sync.body_ms)))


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
    if policy not in ("final", "upscale", "prefer", "preview", "empty", "auto"):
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
    for cue in cues if policy not in ("empty", "auto") else ():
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
        offset = window[0] - source.reference[0]
        sync = sync_point(source, start, end, fps, offset)
        placements.append(Placement(initial_id(cid), cid, source, start, end, offset,
                                    tuple(scene_color.read(row).items()) if path else (), sync=sync))
    if missing:
        raise ValueError("本番採用が必要 / Choose current final clips: " + ", ".join(missing))

    # Resolve the old scene-to-scene settings once. All subsequent edge lookups
    # are by placement identity, including when the same source is used twice.
    guides = tuple((cue['id'], int(cue['start']), int(cue['end'])) for cue in cues)
    if policy == "auto":
        import edit_auto
        placements = edit_auto.resolve(c, pid, paths, guides, (), fps, audio, duration, options.get("latest",False))
        placements = [replace(p, color=tuple(scene_color.read(rows[p.scene]).items())) for p in placements]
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
                guides, automatic=policy=="auto", latest=policy=="auto" and options.get("latest") is True)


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


def free_track_order(placements):
    """Back to front. A track exists only while it has at least one member."""
    return list(reversed(dict.fromkeys(p.track for p in reversed(placements) if p.track)))


def lanes(edit):
    """Display sync above free footage. Lane numbers never decide playback."""
    result = {}
    synced, free = [], []
    for p in edit.placements:
        if p.hidden or p.dormant or not p.source.job:
            continue
        if not p.sync:
            free.append(p)
            continue
        # Reserve the untrimmed body so trimming either end won't shuffle
        # the other rows. Include handles only when actually used.
        a,b = frames(p, edit.fps)
        lo,hi = _window(*p.sync.body_ms, edit.fps)
        synced.append((min(a,lo),max(b,hi),p.id))
    ends = []
    for a,b,key in sorted(synced,key=lambda item:item[0]):
        lane = next((i for i,end in enumerate(ends) if end <= a), len(ends))
        if lane == len(ends):
            ends.append(b)
        else:
            ends[lane] = b
        result[key] = lane

    base = max(len(ends), int(edit.automatic))
    if edit.automatic:
        # Match the stored back-to-front order (last occurrence of a track).
        tracks = dict.fromkeys(p.track or p.id for p in reversed(free))
        rows = {key:i for i,key in enumerate(reversed(tracks), base)}
        for p in free:
            result[p.id] = rows[p.track or p.id]
    else:
        # Fixed layouts have no track IDs. Keep the stack order of overlaps.
        placed = []
        for p in free:
            a,b = frames(p, edit.fps)
            lane = max((i+1 for x,y,i in placed if a<y and x<b), default=base)
            placed.append((a,b,lane))
            result[p.id] = lane
    return result


def priorities(edit):
    """Legacy snapshots keep stack order. For sync clips the *original* start wins."""
    order = {cid:i for i,(cid,_,_) in enumerate(edit.guides)}
    tracks = {p.track or p.id:i for i,p in enumerate(edit.placements) if not p.sync}
    def priority(p, rank):
        if not edit.automatic:
            return (0, -rank)
        if not p.sync:
            return (0, -tracks[p.track or p.id], -rank)
        return (2 if p.source.stage=="image" else 1, p.sync.song_frame,
                order.get(p.scene,len(order)), p.id)
    return {p.id:priority(p,rank) for rank,p in enumerate(edit.placements)}


def visible_parts(edit, overlaps=None):
    """Resolve the back-to-front stack once for both preview and FFmpeg.

    Count even fully obscured placements. Split at frame boundaries, never
    restart a source when it becomes visible again, and retain original ms
    for untouched cuts (including exports matched to a different fps).
    """
    fps = edit.fps
    total = round(edit.duration * fps)
    starts, ends, times = {}, {}, {}
    layers = priorities(edit)
    if len(layers) != len(edit.placements):
        raise ValueError("配置IDが重複しています / Duplicate placement")
    for p in edit.placements:
        if p.hidden or p.dormant:
            continue
        a, b = frames(p, fps)
        if not 0 <= a < b <= total:
            raise ValueError(p.id + " · 配置区間を確認 / Invalid placement")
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
    chosen = {}
    previous = 0
    for rule in edit.preferences:
        if not edit.automatic or not previous <= rule.start < rule.end <= total:
            raise ValueError("優先区間を確認 / Invalid priority range")
        times.setdefault(rule.start,millis(rule.start,fps))
        times.setdefault(rule.end,millis(rule.end,fps))
        chosen[rule.start] = rule.cut
        chosen[rule.end] = ""
        previous = rule.end
    preferred = ""
    active = {}
    runs = []
    points = sorted(times)
    for a, b in zip(points, points[1:]):
        preferred = chosen.get(a,preferred)
        for p in ends.get(a, ()):
            active.pop(p.id, None)
        for p in starts.get(a, ()):
            active[p.id] = p
        real = [p for p in active.values() if p.source.job]
        def rank(p):
            return (0.5,) if preferred==p.id and p.sync and p.source.job else layers.get(p.id, (3,))
        p = min(real or active.values(), key=rank, default=None)
        if edit.automatic and overlaps is not None:
            candidates = [t.id for t in sorted(real,key=lambda t:layers[t.id]) if t.sync]
            if len(candidates)>1 or preferred:
                details = dict(choices=candidates, cut=preferred, visible=p.id if p and p.source.job else "")
                if (overlaps and overlaps[-1]["end"]==a and a not in chosen and
                        all(overlaps[-1][k]==v for k,v in details.items())):
                    overlaps[-1]["end"] = b
                else:
                    overlaps.append(dict(start=a,end=b,**details))
        if not p:
            continue
        if runs and runs[-1][0] is p and runs[-1][2] == a:
            runs[-1] = (p, runs[-1][1], b)
        else:
            runs.append((p,a,b))
    seen, parts = {}, []
    for p, a, b in runs:
        n = seen[p.id] = seen.get(p.id, 0) + 1
        parts.append(replace(p, id=p.id if n == 1 else f"{p.id}~{n}",
                             effect_window=frames(p,fps) if p.effects else (),
                             start_ms=times[a], end_ms=times[b],
                             source_in=p.source_at(a, fps)))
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


def _filled(edit, parts):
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
            gap = replace(p, id=key, start_ms=start, end_ms=end, source_in=offset, fill=policy, sync=None)
        parts[i:j] = [gap]
    return parts


def _switches(edit, parts):
    windows = {p.id:frames(p, edit.fps) for p in edit.placements}
    ends = {(r.end,r.cut):r.leave for r in edit.preferences}
    starts = {(r.start,r.cut):r.enter for r in edit.preferences}
    for left, right, limit in joins(parts, edit.fps):
        a, b = owner(left), owner(right)
        at = frames(right,edit.fps)[0]
        anchors = []
        if left.fill or right.fill:
            anchors.append("fill-"+left.fill+"-"+right.fill)
        else:
            # A priority can start on the first usable frame. Nudging that
            # switch should move the priority, not trim the underlying take.
            if (at,b) in starts:
                anchors.append(starts[at,b])
            if (at,a) in ends:
                anchors.append(ends[at,a])
            if windows[a][1]==at:
                anchors.append("out")
            if windows[b][0]==at:
                anchors.append("in")
        yield dict(cut=a,to=b,left=left.id,right=right.id,at=at,max_frames=limit), anchors


def bind_transitions(edit):
    """Bind old pair-only settings against their own layout, before any reflow."""
    if all(e.anchor for e in edit.transitions):
        return edit
    pairs = {}
    for s,anchors in _switches(edit,_filled(edit,None)):
        pairs.setdefault((s["cut"],s["to"]),[]).append((s["at"],anchors[0]))
    def bind(e):
        if e.anchor:
            return e
        matches = pairs.get((e.left,e.right),[])
        if len(matches)==1:
            at,anchor = matches[0]
            return replace(e,anchor=anchor,at=at)
        # Older drafts could already have a covered scene-to-scene join.
        if not matches:
            left = next((p for p in edit.placements if p.id==e.left),None)
            right = next((p for p in edit.placements if p.id==e.right),None)
            if left and right:
                at = frames(left,edit.fps)[1]
                if frames(right,edit.fps)[0]==at:
                    return replace(e,anchor="out",at=at)
        return replace(e,anchor="unresolved")
    return replace(edit,transitions=tuple(map(bind,edit.transitions)))


def resolve(edit, parts=None):
    """One switch decision for the monitor, playback, preflight and final render."""
    edit = bind_transitions(edit)
    parts = _filled(edit,parts)
    edges = {e.id:e for e in edit.transitions}
    switches, applicable, notices = [], [], []
    def note(e,reason,at=None,limit=0):
        notices.append(dict(id=e.id,cut=e.left,to=e.right,effect=e.effect,frames=e.frames,
                            at=e.at if at is None else at,reason=reason,limit=limit))
    for s,anchors in _switches(edit,parts):
        if not anchors:
            raise ValueError("境界の位置を確認 / Unidentified switch endpoint")
        keys = [switch_id(s["cut"],s["to"],x) for x in anchors]
        matched = [k for k in keys if k in edges]
        key = matched[0] if len(matched)==1 else keys[0]
        limit = s["max_frames"]
        s.update(id=key,anchor=anchors[keys.index(key)],effect="cut",frames=min(limit,8))
        switches.append(s)
        if len(matched)>1:
            for k in matched:
                note(edges.pop(k),"ambiguous",s["at"])
            s["ambiguous"] = True
            continue
        edge = edges.pop(key,None)
        if not edge:
            continue
        n = min(limit,edge.frames)
        if n<2 or n<edge.frames and not 2<=edge.fit<=n:
            note(edge,"short",s["at"],limit)
            continue
        if n<edge.frames:
            note(edge,"shortened",s["at"],limit)
        s.update(effect=edge.effect,frames=n)
        applicable.append(replace(edge,left=s["left"],right=s["right"],frames=n,at=s["at"]))
    for e in edges.values():
        note(e,"ambiguous" if e.anchor=="unresolved" else "hidden")
    # Only the resolved plan follows a full set of matching upscales. Keep the
    # original canvas for mixed cuts and when a selection is later withdrawn.
    size = edit.size
    if edit.automatic:
        sizes = {p.source.upscale_size for p in parts if p.source.stage != "black"}
        if len(sizes) == 1 and None not in sizes:
            size = sizes.pop()
    linear = replace(edit,size=size,placements=tuple(parts),transitions=tuple(applicable),guides=(),fills=(),preferences=())
    return linear, switches, notices


def compose(edit, parts=None):
    return resolve(edit,parts)[0]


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


def _segment_options(p, fps, master=None):
    result = {"scene": p.id}  # The renderer uses this label to select a match reference.
    if p.scene:
        result["cut"] = p.scene  # Human-readable source when a placement is split or reused.
    if p.color:
        result["color"] = dict(p.color)
    if master and p.source.stage not in ("black","empty"):
        if master.global_enabled and master.basic_enabled and not p.skip_global and master.global_color:
            result["global_color"] = dict(master.global_color)
        recipe = p.preset_override
        if recipe is None:
            recipe = master.retro if master.global_enabled else ()
        if scene_color.retro_active(recipe):
            result["retro"] = dict(recipe)
    if p.effects:
        result["effects"] = {k:dict(v) for k,v in p.effects}
        start,end = p.effect_window or frames(p,fps)
        result["effect_window"] = dict(start=start,end=end,at=frames(p,fps)[0],fps=fps)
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
        options[str(len(segments))] = _segment_options(p, edit.fps, edit)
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
