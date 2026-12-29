"""Non-destructive, frame-based changes to one saved layout."""
from collections import Counter
from dataclasses import replace
import json
import uuid

import edit_timeline as et
import video_format
import project_store
import scene_transition
import edit_auto


def material(s, c, pid, edit, job):
    scene, src = edit_auto.read_material(c,pid,project_store.current().paths,edit,job)
    if edit.automatic and not edit_auto.adopted(c,pid,scene,src):
        raise ValueError("採用済みの完成動画か超解像を選択 / Select an adopted final or upscale")
    return scene, src


def _prefer_final(c,pid,edit,scene,src):
    # Explicitly using the lower of two adopted versions opts this placement
    # out of upscale changes. Ordinary inserts follow future upscale picks.
    return bool(edit.automatic and src.stage=="final" and c.execute(
        "SELECT upscale_pick FROM cuts WHERE pid=? AND id=?", (pid,scene)).fetchone()[0])


def describe(s, c, pid, edit, job):
    scene, src = material(s, c, pid, edit, job)
    p = et.Placement("", scene, src, 0, 0, 0)
    lo, hi = et.bounds(p, edit.fps)
    fields = json.loads(s.record(c,pid,scene)["fields"])
    defaults = {}
    if "cutin_ms" in fields and src.stage in ("final","upscale"):
        import cutins
        a,b = cutins.interval(fields.get("cutin_range"),edit.fps,src.reference[1])
        defaults = dict(use_start=a,use_end=b)
    return dict(scene=scene, mode=src.stage, job=src.job, low=lo, high=hi,
                reference=src.reference, duration=src.external_duration,
                handles=dict(src.handles), fit=src.fit, **defaults)


def _window(edit, p, start, end, offset):
    fps = edit.fps
    if (any(type(x) is not int for x in (start, end, offset))
            or not 0 <= start < end <= round(edit.duration * fps)):
        raise ValueError("曲内の1コマ以上を指定してください / Invalid frame range")
    a, b = et.frames(p, fps)
    if p.source.stage != "image":
        lo, hi = et.bounds(p, fps)
        # Respect existing boundary padding, but do not introduce a new freeze
        # or loop by accidentally slipping past the end of the source.
        if (offset < min(lo, p.source_in) or
                offset+end-start > max(hi, p.source_in+b-a)):
            raise ValueError("素材の使用範囲を確認してください / Outside available source frames")
    # A trim changes both clocks equally. Moving with a fixed IN or slipping
    # changes their relationship, so the saved placement becomes independent.
    sync = p.sync if p.sync and p.sync.at(start) == offset else None
    if not sync and p.source.stage == "image":
        offset = 0
    def endpoint(frame, current, value, side):
        if frame == current:
            return value
        if sync and frame == et._window(*sync.body_ms, fps)[side]:
            return sync.body_ms[side]
        return et.millis(frame, fps)
    return replace(p, sync=sync, explicit=(p.explicit[0] and start==a,p.explicit[1] and end==b),
                   start_ms=endpoint(start,a,p.start_ms,0),
                   end_ms=endpoint(end,b,p.end_ms,1), source_in=offset)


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


def _free_tracks(edit, layers, selected):
    """Keep existing membership. Split off a moved clip only on collision."""
    if not edit.automatic or not selected or selected.sync:
        return layers
    a,b = et.frames(selected,edit.fps)
    others = [p for p in layers if p is not selected and p.track]
    def fits(p):
        x,y = et.frames(p,edit.fps)
        return not (p.locked or p.hidden or x<b and a<y)
    track = selected.track
    if track and all(fits(p) for p in others if p.track==track):
        return layers
    # The frontmost free track is displayed at the bottom of the timeline.
    top = others[-1].track if others else ""
    if not top or not all(fits(p) for p in others if p.track==top):
        top = _id()
    layers.remove(selected)
    layers.append(replace(selected,track=top))
    return layers


def _reassign(edit, destinations):
    """Preserve the original stack of surviving tracks, even for interleaved members."""
    if not destinations:
        return edit
    groups = {key:[] for key in et.free_track_order(edit.placements)}
    for p in edit.placements:
        if p.track:
            key = destinations.get(p.id,p.track)
            groups[key].append(p if key==p.track else replace(p,track=key))
    ordered = (p for members in groups.values() for p in members)
    return replace(edit,placements=tuple(next(ordered) if p.track else p for p in edit.placements))


def _move_track(edit, selected, dest):
    members = [p for p in edit.placements if p.track==dest and not p.sync]
    if (not edit.automatic or not selected.track or selected.sync or selected.hidden
            or not dest or dest==selected.track or not members):
        raise ValueError("移動先の自由段を確認 / Invalid free track")
    a,b = et.frames(selected,edit.fps)
    for p in members:
        if p.locked or p.hidden:
            raise ValueError("ロック中・非表示の段には移動できません / Track locked or hidden")
        x,y = et.frames(p,edit.fps)
        if x<b and a<y:
            raise ValueError("移動先に別のクリップがあります / Destination occupied")
    return _reassign(edit,{selected.id:dest})


def _compact_tracks(edit):
    if not edit.automatic:
        raise ValueError("自動配置を確認 / Automatic layout required")
    groups = {key:[] for key in et.free_track_order(edit.placements)}
    for p in edit.placements:
        if p.track:
            groups[p.track].append(p)
    destinations = {}
    run = []
    def pack():
        # Each overlap constrains the front clip to a strictly higher level.
        # The longest chain ending at each clip gives its lowest legal level.
        # Include fully covered clips, not just the visible playback segments.
        placed = []
        for key in run:
            for p in groups[key]:
                a,b = et.frames(p,edit.fps)
                level = max((i+1 for x,y,i,_ in placed if x<b and a<y),default=0)
                placed.append((a,b,level,p.id))
        if placed and max(i for _,_,i,_ in placed)+1 < len(run):
            destinations.update((pid,run[i]) for _,_,i,pid in placed)
        run.clear()
    for key,members in groups.items():
        if any(p.locked or p.hidden for p in members):
            pack()  # Never move through a protected track, even when hidden.
        else:
            run.append(key)
    pack()
    return _reassign(edit,destinations)


def _switch(edit, body):
    matches = [s for s in et.resolve(edit)[1] if s["cut"]==body.get("cut")
               and s["to"]==body.get("to",s["to"]) and s["id"]==body.get("edge",s["id"])
               and s["at"]==body.get("at",s["at"])]
    if len(matches)!=1 or matches[0].get("ambiguous"):
        raise ValueError("切替位置を確認 / Invalid transition or ambiguous switch")
    if any(p.locked and p.id in (matches[0]["cut"],matches[0]["to"]) for p in edit.placements):
        raise ValueError("編集ロック中 / Placement locked")
    return matches[0]


def transition(edit, body):
    s = _switch(edit,body)
    effect, count = body.get("effect"), body.get("frames")
    if effect not in scene_transition.EFFECTS or (effect!="cut" and
            (type(count) != int or not 2 <= count <= s["max_frames"])):
        raise ValueError("切替位置・長さを確認 / Invalid transition or duration")
    edges = {e.id:e for e in edit.transitions}
    if effect=="cut":
        edges.pop(s["id"],None)
    else:
        edges[s["id"]] = et.Transition(s["cut"],s["to"],effect,count,s["anchor"],s["at"])
    return replace(edit, transitions=tuple(edges.values()))


def _priority(edit, target, start, end):
    """Replace a half-open range. Outer endpoints retain their own effects."""
    if (not edit.automatic or type(start)!=int or type(end)!=int
            or not 0<=start<end<=round(edit.duration*edit.fps)):
        raise ValueError("優先区間を確認 / Invalid priority range")
    rules = []
    locked = {p.id for p in edit.placements if p.locked}
    enter = leave = None
    for r in edit.preferences:
        if target and target.id==r.cut and r.start<=end and start<=r.end:
            # Extending the same priority keeps its outer switches. When two
            # ranges merge, the two interior switches simply become dormant.
            enter = enter or r.enter
            leave = r.leave
        if r.end<=start or end<=r.start:
            rules.append(r)
            continue
        if r.cut in locked:
            raise ValueError("編集ロック中 / Placement locked")
        if r.start<start:
            rules.append(replace(r,end=start,leave=_id()))
        if end<r.end:
            rules.append(replace(r,start=end,enter=_id()))
    if target:
        spans = []
        et.visible_parts(edit,spans)
        covered = sum(max(0,min(end,s["end"])-max(start,s["start"])) for s in spans
                      if len(s["choices"])>=2 and target.id in s["choices"])
        if covered!=end-start:
            raise ValueError("同期素材の重複区間を指定 / Choose overlapping synced footage")
        rules.append(et.Priority(target.id,start,end,enter or _id(),leave or _id()))
    result = []
    for r in sorted(rules,key=lambda x:x.start):
        if result and result[-1].end==r.start and result[-1].cut==r.cut:
            result[-1] = replace(result[-1],end=r.end,leave=r.leave)
        else:
            result.append(r)
    return replace(edit,preferences=tuple(result))


def _splice(edit, body):
    """Set one or both source edges without changing the source-to-song map."""
    left,right = (next((p for p in edit.placements if p.id==body.get(key)),None) for key in ("cut","to"))
    side, at = body.get("side","both"),body.get("at")
    if (not edit.automatic or not left or not right or left==right or type(at)!=int
            or side not in ("both","left","right")
            or any(not p.sync or p.hidden or p.dormant or not p.source.job for p in (left,right))):
        raise ValueError("同期素材と位置を確認 / Invalid synced pair or frame")
    a,b = et.frames(left,edit.fps)
    x,y = et.frames(right,edit.fps)
    if b<x or y<=a:
        raise ValueError("重複または隣接する区間を選択 / Select overlapping or adjacent clips")
    def trim(p):
        if p==left and side!="right":
            q = _window(edit,p,a,at,p.source_in)
            return replace(q,explicit=(q.explicit[0],True))
        if p==right and side!="left":
            q = _window(edit,p,at,y,p.sync.at(at))
            return replace(q,explicit=(True,q.explicit[1]))
        return p
    result = replace(edit,placements=tuple(map(trim,edit.placements)))
    if side=="both":
        if not any(s["cut"]==left.id and s["to"]==right.id and s["at"]==at
                   for s in et.resolve(result)[1]):
            return result,"別の配置や優先指定があり、この位置では指定の2本が切り替わりません / Another placement or priority covers the switch"
    return result,""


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
        if p.source.stage != before or p.dormant or p.locked or p.hidden or p.pinned or p.provisional:
            continue
        for job, delta in pairs.get(p.source.job, ()):
            try:
                scene, src = material(s, c, pid, edit, job)
            except (ValueError, OSError):
                continue
            if scene != p.scene or src.stage != stage:
                continue
            offset = p.source_in - delta
            sync = replace(p.sync, source_frame=p.sync.source_frame-delta) if p.sync else None
            candidate = replace(p, source=src, source_in=offset, sync=sync,
                                final_only=edit.automatic and stage=="final",pending="",provisional=False)
            start, end = et.frames(p, edit.fps)
            lo, hi = et.bounds(candidate, edit.fps)
            if lo <= offset and offset + end - start <= hi:
                if stage == "upscale":
                    path = project_store.current().paths.resolve(src.path)
                    stat = path.stat()
                    info = edit_auto.video_info(path, stat.st_size, stat.st_mtime_ns)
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
    if edit.automatic:
        warnings.append("差し替えた配置は採用済みの完成版のみに追従 / Follow adopted finals only" if stage=="final"
                        else "差し替えた配置は採用済みの超解像を優先 / Prefer adopted upscales")
    if len(sizes) > 1:
        warnings.append("混在するため差し替えで最多の解像度を使用 / Mixed sizes. Using the most common replacement size.")
    if skipped:
        warnings.append(f"対応素材なし・尺不足のため維持 / Unchanged ({len(skipped)}) · " + ", ".join(dict.fromkeys(skipped)))
    return replace(edit, placements=tuple(layers), size=size), "", warnings


def _change(s, c, pid, edit, policy, body):
    """A draft and a commit go through identical validation. No media is written."""
    action = body["action"]
    if action=="compact-tracks":
        return _compact_tracks(edit), "", []
    if action == "swap-stage":
        return swap_stage(s, c, pid, edit, body.get("stage"))
    target = next((p for p in edit.placements if p.id == body.get("cut")), None)
    if action=="latest":
        if not edit.automatic or type(body.get("value")) is not bool:
            raise ValueError("自動配置を確認 / Automatic layout required")
        return edit_auto.refresh(c,pid,project_store.current().paths,replace(edit,latest=body["value"])), "", []
    if target and target.locked and action!="lock" and not (action=="splice" and body.get("side")=="right"):
        raise ValueError("編集ロック中 / Placement locked")
    if (target and edit.automatic and target.provisional and not target.pinned
            and action in ("adjust","duplicate","restore","pin")):
        raise ValueError("仮表示中です。先に動画を採用してください / Adopt the preview before editing")
    if action=="splice" and body.get("side")!="left" and any(p.locked and p.id==body.get("to") for p in edit.placements):
        raise ValueError("編集ロック中 / Placement locked")
    if action=="priority":
        if not target and body.get("cut")!="":
            raise ValueError("優先する配置を確認 / Invalid priority target")
        return _priority(edit,target,body.get("start"),body.get("end")),body["cut"],[]
    if action=="splice":
        updated,warning = _splice(edit,body)
        return updated,"",[warning] if warning else []
    if action=="clear-edge":
        edge = next((e for e in edit.transitions if e.id==body.get("edge")),None)
        if not edge or any(p.locked and p.id in (edge.left,edge.right) for p in edit.placements):
            raise ValueError("切替がないかロック中です / Missing or locked switch")
        return replace(edit,transitions=tuple(e for e in edit.transitions if e!=edge)),"",[]
    if target and action in ("pin","lock","hide","reset-trim","follow-stage"):
        if action=="pin":
            if not edit.automatic or (not target.pinned and (
                    target.dormant or target.provisional or target.source.stage not in ("final","upscale"))):
                raise ValueError("採用済みの動画を選択 / Select adopted footage")
            updated = replace(target,pinned=not target.pinned,pending="")
        elif action=="follow-stage":
            if not edit.automatic or target.pinned or body.get("stage") not in ("final","best"):
                raise ValueError("採用への追従を確認 / Check adoption settings")
            if body["stage"]=="final" and not c.execute(
                    "SELECT 1 FROM cuts WHERE pid=? AND id=? AND final_pick IS NOT NULL AND final_pick!=''",
                    (pid,target.scene)).fetchone():
                raise ValueError("完成動画を採用してください / Adopt a final first")
            updated = replace(target,final_only=body["stage"]=="final",pending="")
        elif action=="lock":
            updated = replace(target,locked=not target.locked)
        elif action=="hide":
            updated = replace(target,hidden=not target.hidden)
        else:
            if not edit.automatic or not target.sync:
                raise ValueError("同期素材を選択 / Select synchronized footage")
            updated = replace(et.synchronized(target.id,target.scene,target.source,target.sync,
                              (None,None),edit.fps,target.color),hidden=target.hidden,pinned=target.pinned,
                              effects=target.effects,skip_global=target.skip_global,final_only=target.final_only,
                              preset_override=target.preset_override)
        def apply(p):
            if p is target:
                return updated
            if target.track and p.track==target.track and action in ("lock","hide"):
                return replace(p,locked=updated.locked,hidden=updated.hidden)
            return p
        result = replace(edit,placements=tuple(map(apply,edit.placements)))
        if edit.automatic:
            result = edit_auto.refresh(c,pid,project_store.current().paths,result)
        return result,target.id,[]
    layers = list(edit.placements)
    warnings = []
    selected = None
    if action == "transition":
        return transition(edit, body), "", []
    if action == "gap":
        edit = _gap(edit, body)
    elif action == "roll":
        switch = _switch(edit,body)
        pair = (switch["cut"],switch["to"])
        shift = body.get("shift")
        if type(shift) != int or abs(shift) != 1:
            raise ValueError("境界を確認 / Invalid switch")
        left, right = (next((p for p in layers if p.id == key),None) for key in pair)
        if not left or not right:
            raise ValueError("隙間の補完を解除してください / Clear the gap fill first")
        a,b = et.frames(left, edit.fps)
        x,y = et.frames(right, edit.fps)
        li,ri = layers.index(left),layers.index(right)
        if switch["anchor"] not in ("in","out"):
            at = switch["at"]
            locked = {p.id for p in layers if p.locked}
            if any(r.cut in locked and at in (r.start,r.end)
                   for r in edit.preferences):
                raise ValueError("編集ロック中 / Placement locked")
            rules = tuple(replace(r,start=r.start+shift if r.start==at else r.start,
                                  end=r.end+shift if r.end==at else r.end) for r in edit.preferences)
            moved = replace(edit,preferences=rules)
            if not any(s["id"]==switch["id"] and s["at"]==at+shift for s in et.resolve(moved)[1]):
                raise ValueError("優先区間の端を確認 / Cannot move this priority boundary")
            return moved,"",[]
        if b==switch["at"]:
            layers[li] = _window(edit, left, a, b+shift, left.source_in)
        if x==switch["at"]:
            layers[ri] = _window(edit, right, x+shift, y, right.source_in+shift)
    elif action == "fill":
        if edit.automatic:
            raise ValueError("採用に自動追従しています / Already following selections")
        layers = _fill(s, c, pid, edit, policy)
    elif action == "insert":
        scene, src = material(s, c, pid, edit, body.get("job"))
        p = et.Placement(_id(), scene, src, 0, 0, 0, final_only=_prefer_final(c,pid,edit,scene,src))
        selected = _window(edit, p, body.get("start"), body.get("end"), body.get("offset", 0))
        layers.append(selected)
    elif not target or ((not target.source.job or target.dormant) and action not in ("replace","remove")):
        raise ValueError("配置を選択してください / Select a placement")
    elif action == "remove":
        if edit.automatic and target.sync:
            raise ValueError("同期配置は除外してください / Hide synchronized footage instead")
        layers.remove(target)
    elif action == "new-track":
        if not target.track:
            raise ValueError("自由配置を選択 / Select free footage")
        layers.remove(target)
        selected = replace(target,track=_id())
        layers.append(selected)
    elif action in ("front", "back"):
        if edit.automatic and target.sync:
            raise ValueError("自由配置を選択 / Select free footage")
        group = [p for p in layers if p.track==target.track] if target.track else [target]
        rest = [p for p in layers if p not in group]
        layers = group+rest if action=="back" else rest+group
        selected = target
    else:
        if action == "duplicate":
            position = len(layers)
            target = replace(target, id=_id(), sync=None,hidden=False,pending="",track="")
            layers.append(target)
        else:
            position = layers.index(target)
        if action in ("adjust", "duplicate"):
            selected = _window(edit, target, body.get("start"), body.get("end"), body.get("offset"))
        elif action == "restore":
            start,end = edit_auto.guide_ms(edit, target.scene)
            a,_ = et._window(start,end,edit.fps)
            offset = target.sync.at(a) if target.sync else (
                a-target.source.reference[0] if target.source.stage != "image" else 0)
            selected = replace(target, start_ms=start, end_ms=end, source_in=offset,explicit=(False,False))
        elif action == "replace":
            scene, src = material(s, c, pid, edit, body.get("job"))
            same = scene == target.scene and target.source.stage != "image"
            offset = target.source_in + target.source.reference[0]-src.reference[0] if same else 0
            sync = None
            if target.sync and scene == target.scene:
                if target.source.stage == "image" or src.stage == "image":
                    offset = et.frames(target, edit.fps)[0] - src.reference[0]
                sync = et.sync_point(src, target.start_ms, target.end_ms, edit.fps, offset)
            elif src.stage == "image":
                offset = 0
            selected = replace(target, scene=scene, source=src, source_in=offset, sync=sync, dormant=False,
                               pinned=bool(edit.automatic and sync),pending="",provisional=False,resume_fit_job="",
                               final_only=_prefer_final(c,pid,edit,scene,src))
            if selected.pinned:
                warnings.append("差し替え先のテイクを固定します / Pin the replacement take")
            if not same or src.reference != target.source.reference:
                warnings.append("基準が異なる素材への差し替え / Different source or timing")
            a,b = et.frames(selected, edit.fps)
            lo,hi = et.bounds(selected, edit.fps)
            if src.stage != "image" and (offset < lo or offset+b-a > hi):
                warnings.append("不足部分は静止またはループで補います / Short footage will hold or loop")
        else:
            raise ValueError("Unknown edit action")
        if edit.automatic and target.sync and not selected.sync:
            # Keep the original synced placement, ID and trims available for restoration.
            warnings.append("自由配置へ移動し、元の同期配置を除外します / Move to free placement and hide the synced original")
            layers[position] = replace(target,hidden=True)
            selected = replace(selected,id=_id(),hidden=False,pending="")
            layers.append(selected)
        else:
            layers[position] = selected
    if action=="adjust" and "target_track" in body:
        moved = _move_track(replace(edit,placements=tuple(layers)),selected,body["target_track"])
        return moved, selected.id, warnings
    if action in ("insert","duplicate","adjust","replace","restore"):
        _free_tracks(edit,layers,selected)
    result = replace(edit, placements=tuple(layers))
    if edit.automatic:
        return result, selected.id if selected else "", warnings
    parts = et.visible_parts(result)
    holes = {key for key,*_ in et.holes(parts, edit.fps)}
    fills = tuple(pair for pair in edit.fills if pair[0] in holes)
    if len(fills) != len(edit.fills):
        warnings.append(f"隙間の補完を解除 / Gap fills removed: {len(edit.fills)-len(fills)}")
        result = replace(result, fills=fills)
    return result, selected.id if selected else "", warnings


def change(s, c, pid, edit, policy, body):
    edit = et.bind_transitions(edit)
    result,selected,warnings = _change(s,c,pid,edit,policy,body)
    if not edit.transitions or body["action"] in ("transition","clear-edge","compact-tracks"):
        return result,selected,warnings
    before = {n["id"]:(n["reason"],n["limit"]) for n in et.resolve(edit)[2]}
    _,switches,notes = et.resolve(result)
    positions = {s["id"]:s["at"] for s in switches if not s.get("ambiguous")}
    names = {p.id:p.scene for p in edit.placements}
    fits = {}
    for n in notes:
        if before.get(n["id"])==(n["reason"],n["limit"]) or n["reason"]=="shortened":
            continue
        label = f'{names.get(n["cut"],n["cut"])} → {names.get(n["to"],n["to"])} · {n["at"]} f · '
        if n["reason"]=="short" and n["limit"]>=2 and body.get("shorten") is not False:
            fits[n["id"]] = n["limit"]
            warnings.append(label+f'切替を短縮 / Shorten transition · {n["frames"]} → {n["limit"]} f')
        elif not edit.automatic or n["reason"]!="hidden":
            warnings.append(label+"切替を保留 / Transition on hold")
    edges = tuple(replace(e,at=positions.get(e.id,e.at),fit=fits.get(e.id,e.fit)) for e in result.transitions)
    return replace(result,transitions=edges),selected,warnings
