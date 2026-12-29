"""One independently versioned MV edit per portable project database."""
from contextlib import closing
from dataclasses import asdict, replace
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import uuid
from typing import NamedTuple

import edit_timeline as et
import edit_ops
import edit_auto
import postprocess
import project_store
import scene_color
import media


DOCUMENT_VERSION = 2
FLAGS = ("locked","pinned","hidden","dormant","pending","provisional","track","skip_global","final_only")


class Snapshot(NamedTuple):
    revision: str
    edit: et.Edit
    policy: str
    labels: dict[str, str]
    undo: int = 0
    redo: int = 0


def _preset_fields(p):
    if p.preset_override is None:
        # With the old combined opt-out, a missing key meant "exclude both".
        return {"preset_override":"inherit"} if p.skip_global else {}
    return {"preset_override":dict(p.preset_override) if p.preset_override else None}


def _override(value):
    if value == "inherit":
        return None
    if value is None:
        return ()
    if not value:
        raise ValueError("映像プリセットの指定を確認 / Invalid preset override")
    return scene_color.retro(value)


def encode(edit, policy, labels):
    """Keep take timing separate from the back-to-front list of user edits."""
    data = asdict(replace(edit, placements=()))
    if not edit.global_color:
        data.pop("global_color")
    if not edit.retro:
        data.pop("retro")
    if edit.global_enabled:
        data.pop("global_enabled")
    if edit.basic_enabled:
        data.pop("basic_enabled")
    timing, placements = {}, []
    for p in edit.placements:
        if p.fill or not p.id or p.id in timing or "~" in p.id or p.id.startswith("gap-"):
            raise ValueError("編集用の配置IDを確認 / Invalid persistent placement ID")
        timing[p.id] = dict(source=asdict(p.source), sync=asdict(p.sync) if p.sync else None)
        if p.dormant and p.resume_fit_job:
            timing[p.id]["resume_fit_job"] = p.resume_fit_job
        item = dict(id=p.id, scene=p.scene, color=p.color, **_preset_fields(p))
        if p.effects:
            item["effects"] = {k:dict(v) for k,v in p.effects}
        item.update({key:getattr(p,key) for key in FLAGS if getattr(p,key)})
        if p.sync:
            if p.source_in != p.source_at(et.frames(p, edit.fps)[0], edit.fps):
                raise ValueError("同期点と素材INが一致しません / Inconsistent sync point")
            item.update(mode="sync", trim_ms=p.trim_ms())
        else:
            item.update(mode="free", start_ms=p.start_ms, end_ms=p.end_ms, source_in=p.source_in)
        placements.append(item)
    data.update(duration=str(edit.duration), timing=timing, placements=placements)
    return json.dumps(dict(version=DOCUMENT_VERSION, policy=policy, labels=labels, edit=data),
                      ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _pairs(values):
    return tuple(tuple(pair) for pair in values)


def load(c):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mv_edit'").fetchone():
        return None
    row = c.execute("SELECT revision, document FROM mv_edit WHERE id=1").fetchone()
    if not row:
        return None
    counts = {}
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mv_edit_history'").fetchone():
        counts = dict(c.execute("SELECT side, count(*) FROM mv_edit_history GROUP BY side"))
    return _decode(row[0], row[1], counts)


def _source(src):
    return et.Source(**{**src, "handles": _pairs(src["handles"]), "reference": tuple(src["reference"]),
                        "upscale_size":tuple(src["upscale_size"]) if src.get("upscale_size") else None})


def _placements(data, version):
    # Old snapshots may contain intentional slips, holes and repeated takes.
    # Preserve them literally, including when restored from the undo stack.
    if version == 1:
        for item in data["placements"]:
            yield et.Placement(**{**item, "source": _source(item["source"]), "color": _pairs(item["color"])})
        return
    if version != DOCUMENT_VERSION:
        raise ValueError("未対応の編集形式です / Unsupported edit format")
    timing = data.pop("timing")
    for item in data["placements"]:
        key = item["id"]
        record = timing.pop(key, None)
        if not record or not key or "~" in key or key.startswith("gap-"):
            raise ValueError("配置と素材の対応を確認 / Missing or duplicate placement")
        source, sync = _source(record["source"]), record["sync"]
        color = _pairs(item["color"])
        flags = {field:item[field] for field in FLAGS if field in item}
        flags["preset_override"] = _override(item.get("preset_override", None if flags.get("skip_global") else "inherit"))
        if flags.get("dormant"):
            flags["resume_fit_job"] = record.get("resume_fit_job","")
        flags["effects"] = scene_color.effects(item.get("effects",{}))
        if item["mode"] == "free" and sync is None:
            yield et.Placement(key, item["scene"], source, item["start_ms"], item["end_ms"], item["source_in"], color, **flags)
        elif item["mode"] == "sync" and sync:
            point = et.SyncPoint(sync["song_frame"], sync["source_frame"], tuple(sync["body_ms"]))
            trims = item["trim_ms"]
            if (len(trims) != 2 or len(point.body_ms) != 2
                    or any(type(v) is not int for v in (point.song_frame, point.source_frame, *point.body_ms))
                    or any(v is not None and type(v) is not int for v in trims)):
                raise ValueError("同期位置を確認 / Invalid sync point")
            yield replace(et.synchronized(key, item["scene"], source, point, trims, data["fps"], color), **flags)
        else:
            raise ValueError("配置方式を確認 / Invalid placement mode")
    if timing:
        raise ValueError("対応する配置がありません / Orphaned material reference")


def _decode(revision, document, counts=None):
    counts = counts or {}
    doc = json.loads(document)
    data = doc["edit"]
    if type(data.get("basic_enabled", True)) is not bool:
        raise ValueError("全体の基本カラーの設定を確認 / Invalid basic color switch")
    placements = tuple(_placements(data, doc["version"]))
    data.update(unapplied=_pairs(data.get("unapplied", [])), duration=Fraction(data["duration"]), size=tuple(data["size"]),
                quality=_pairs(data["quality"]), placements=placements,
                transitions=tuple(et.Transition(**edge) for edge in data["transitions"]))
    data["fills"] = _pairs(data.get("fills", []))
    data["global_color"] = _pairs(data.get("global_color", []))
    data["retro"] = scene_color.retro(dict(data.get("retro", ())))
    data["preferences"] = tuple(et.Priority(**item) for item in data.get("preferences",()))
    data["guides"] = (_pairs(data["guides"]) if "guides" in data else
                      tuple((p.scene,p.start_ms,p.end_ms) for p in placements))
    return Snapshot(revision, et.bind_transitions(et.Edit(**data)), doc["policy"], doc["labels"], counts.get("undo",0), counts.get("redo",0))


def effective(c, pid, paths, saved):
    if not saved or not saved.edit.automatic:
        return saved
    edit = edit_auto.refresh(c,pid,paths,saved.edit)
    # One revision for the resolved choice and the user's saved instructions.
    # A change between review and save/export must invalidate an old command.
    labels = saved.labels
    if edit.guides!=saved.edit.guides:
        labels = {**labels, **_labels(c,pid,edit)}
    payload = saved.revision + encode(edit,saved.policy,labels)
    return saved._replace(edit=edit,labels=labels,revision=hashlib.sha256(payload.encode()).hexdigest())


def watch_choices(c, pid):
    """Detect changes from single/bulk picks, imports and completed provisional jobs."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mv_edit'").fetchone():
        return None
    auto = c.execute("SELECT revision,json_extract(document,'$.edit.latest') FROM mv_edit "
                     "WHERE id=1 AND json_extract(document,'$.edit.automatic')=1").fetchone()
    if not auto:
        return None
    picks = list(map(tuple,c.execute("SELECT id,chosen,t2v,rough_pick,draft_pick,final_pick,upscale_pick "
                                     "FROM cuts WHERE pid=? ORDER BY id",(pid,))))
    if auto[1]:
        for table in ("clips","takes","post_jobs"):
            picks.append(tuple(c.execute(f"SELECT count(*),max(n) FROM {table} WHERE pid=? AND "
                                         "status IN ('done','imported')",(pid,)).fetchone()))
    rev = c.execute("SELECT revision FROM timelines WHERE pid=?",(pid,)).fetchone()
    return auto[0],picks,rev[0] if rev else None


def remember_choices(c, ctx, before):
    # Store the last usable take in the same transaction as the selection.
    # Do not add an undo step, clear redo, or write during GET /api/state.
    after = watch_choices(c,ctx.id)
    if not after or before[0]!=after[0] or before==after:
        return
    saved = load(c)
    current = effective(c,ctx.id,ctx.paths,saved)
    if current.edit!=saved.edit:
        c.execute("UPDATE mv_edit SET document=? WHERE id=1",(encode(current.edit,current.policy,current.labels),))


def scene_usage(c, scene):
    """A dormant placement still owns its scene even when it has no current take."""
    saved = load(c)
    if not saved:
        return ""
    if any(p.scene==scene for p in saved.edit.placements):
        return "placed"
    if saved.undo or saved.redo:
        for (document,) in c.execute("SELECT document FROM mv_edit_history"):
            if any(p.scene==scene for p in _decode("",document).edit.placements):
                return "history"
    return ""


def protected_jobs(c, *, replacing=False):
    saved = load(c)
    if not saved:
        return {}
    ctx = project_store.current()
    if ctx and ctx.id and saved.edit.automatic:
        if saved.edit.latest and not replacing:
            # A preview may cover the adopted final with a newer unpicked upscale.
            saved = saved._replace(edit=replace(saved.edit,latest=False))
        saved = effective(c,ctx.id,ctx.paths,saved)
    # Automatic snapshots remember edits, not ownership of the last resolved
    # file. Undo and redo resolve those edits against today's picks too.
    placed = {p.source.job: p.id for p in saved.edit.placements if p.source.job and (
              replacing or not saved.edit.automatic or p.pinned or not (p.provisional or p.dormant))}
    if saved.undo or saved.redo:
        for (document,) in c.execute("SELECT document FROM mv_edit_history"):
            past = _decode("", document).edit
            for p in past.placements:
                if p.source.job and (replacing or not past.automatic or p.pinned):
                    placed.setdefault(p.source.job, "Undo/Redo")
    return placed


def _history(c, old, action):
    """Change both stacks inside the same transaction as the new revision."""
    c.execute("CREATE TABLE IF NOT EXISTS mv_edit_history("
              "n INTEGER PRIMARY KEY, side TEXT NOT NULL, document TEXT NOT NULL)")
    if action == "clear-history":
        c.execute("DELETE FROM mv_edit_history")
        return old
    side = "undo"
    restored = None
    if action in ("undo", "redo"):
        row = c.execute("SELECT n,document FROM mv_edit_history WHERE side=? ORDER BY n DESC LIMIT 1",
                        (action,)).fetchone()
        if not row:
            raise ValueError("編集履歴がありません / No edit history")
        restored = _decode("", row[1])
        c.execute("DELETE FROM mv_edit_history WHERE n=?", (row[0],))
        side = "redo" if action == "undo" else "undo"
    else:
        c.execute("DELETE FROM mv_edit_history WHERE side='redo'")
    if old.edit.automatic:
        c.execute("INSERT INTO mv_edit_history(side, document) VALUES(?,?)", (side,encode(old.edit,old.policy,old.labels)))
    else:
        c.execute("INSERT INTO mv_edit_history(side, document) SELECT ?,document FROM mv_edit WHERE id=1", (side,))
    c.execute("DELETE FROM mv_edit_history WHERE n NOT IN (SELECT n FROM mv_edit_history ORDER BY n DESC LIMIT 30)")
    return restored


def _boundaries(switches):
    """One menu per visible switch. Only playback addresses the numbered fragments."""
    playback, by_owner = {}, {}
    for s in switches:
        a = s["cut"]
        setting = {key:s[key] for key in ("to","max_frames","effect","frames")}
        playback[s["left"]] = dict(setting, to=s["right"])
        by_owner[a] = None if a in by_owner else setting
    return playback, by_owner


def global_color_revision(edit):
    # Only these settings are replaced by a global-color command. A finished
    # provisional render can change the layout revision while the dialog is open.
    values = (dict(edit.global_color), edit.global_enabled, dict(edit.retro), edit.basic_enabled)
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def view(paths, saved):
    if not saved:
        return None
    revision, edit, policy, labels = saved[:4]
    overlaps = []
    parts = et.visible_parts(edit,overlaps)
    linear,switches,notes = et.resolve(edit,parts)
    lanes = et.lanes(edit)
    priorities = et.priorities(edit)
    front = {key:i for i,key in enumerate(sorted(priorities,key=priorities.get,reverse=True))}
    tracks = et.free_track_order(edit.placements)
    numbers = {p.id:i for i,p in enumerate(sorted(edit.placements, key=lambda p:p.start_ms), 1)}
    missing_files = {p.source.job:bool(p.source.path and not paths.resolve(p.source.path).is_file())
                     for p in edit.placements}

    def item(p, boundaries):
        src = et.Source("", "empty", "", None, (), p.source.reference) if p.dormant else p.source
        missing = missing_files.get(src.job, False)
        folder = "upscaled" if src.stage == "upscale" else "videos"
        kind = "image" if src.stage == "image" else "empty" if src.stage == "empty" else "video"
        url = "/img/" + src.job + ".png" if kind == "image" else f"/{folder}/{src.job}.mp4"
        if src.stage == "black":
            kind, url = "black", ""
        preview = dict(job=src.job, mode=src.stage, kind="empty" if missing else kind,
                       url=url if not missing and kind != "empty" else "")
        info = et._segment_options(p, edit.fps)
        for key in ("handles", "timing_fit", "freeze"):
            if key in info:
                preview[key] = info[key]
        if src.fit or src.external_duration:
            preview["external"] = {"fit": src.fit, "duration": src.external_duration}
        start, end = et.frames(p, edit.fps)
        lo, hi = et.bounds(p, edit.fps)
        return dict(id=p.id, placement=et.owner(p), scene=p.scene, num=numbers.get(et.owner(p)),
                    start=start, end=end, fill=p.fill, offset=p.source_in, low=lo, high=hi, rank=front.get(et.owner(p)),
                    lane=lanes.get(et.owner(p)), sync=bool(p.sync), **{k:getattr(p,k) for k in FLAGS},
                    track_number=tracks.index(p.track)+1 if p.track else None,
                    color=dict(p.color), effects=info.get("effects",{}), effect_window=info.get("effect_window"),
                    **_preset_fields(p),
                    boundary=boundaries.get(p.id), preview_source=preview,
                    missing=missing, temporary=p.provisional or src.stage in ("image", "rough", "draft"),
                    f=dict(start_ms=p.start_ms, end_ms=p.end_ms, lyric=labels.get(p.scene, "")))

    visible, boundaries = _boundaries(switches)
    fills = dict(edit.fills)
    gaps = [dict(id=key, start=et.frames(parts[i],edit.fps)[0], end=et.frames(parts[j-1],edit.fps)[1],
                 left=et.owner(left) if left else "", right=et.owner(right) if right else "",
                 mode=fills.get(key, "empty"))
            for key,i,j,left,right in et.holes(parts,edit.fps)]
    cuts = [item(p, boundaries) for p in sorted(edit.placements, key=lambda p:p.start_ms)]
    playback = [item(p, visible) for p in linear.placements]
    guides = [dict(scene=cid, lyric=labels.get(cid, ""), start_ms=a, end_ms=b,
                   start=et._window(a,b,edit.fps)[0], end=et._window(a,b,edit.fps)[1]) for cid,a,b in edit.guides]
    return dict(revision=revision, policy=policy, cuts=cuts, playback=playback, guides=guides, switches=switches, gaps=gaps,
                overlaps=overlaps, edge_notes=notes, global_color=dict(edit.global_color), global_enabled=edit.global_enabled,
                retro=dict(edit.retro), basic_enabled=edit.basic_enabled, global_color_revision=global_color_revision(edit),
                inactive_edges=sum(n["reason"]!="shortened" for n in notes),
                automatic=edit.automatic, latest=edit.latest, lanes=max(lanes.values(),default=-1)+1,
                undo=saved.undo, redo=saved.redo, total=round(edit.duration * edit.fps),
                unapplied=edit.unapplied, audioKey=Path(edit.master).name,
                audioMissing=not paths.resolve(edit.master).is_file(), duration=float(edit.duration),
                cfg=dict(canvas_size=linear.size, width=linear.size[0], height=linear.size[1], fps=edit.fps))


def _labels(c, pid, edit):
    fields = {r[0]: json.loads(r[1]) for r in c.execute("SELECT id,fields FROM cuts WHERE pid=?", (pid,))}
    return {cid: fields[cid].get("lyric") or fields[cid].get("section") or "" for cid,_,_ in edit.guides}


def _proposal(s, c, pid, policy):
    edit = et.capture(s, c, pid, dict(source=policy, allow_gaps=True, audio_mode="aac"))
    # Import the old scene effects only for the first layout. Rebuilding
    # explicitly clears placement effects, even if the old columns still exist.
    saved = load(c)
    if saved:
        edit = replace(edit, placements=tuple(replace(p, color=()) for p in edit.placements), transitions=(), unapplied=(),
                       global_color=saved.edit.global_color,global_enabled=saved.edit.global_enabled,
                       basic_enabled=saved.edit.basic_enabled,retro=saved.edit.retro)
    labels = _labels(c,pid,edit)
    token = hashlib.sha256(encode(edit, policy, labels).encode()).hexdigest()
    return Snapshot(token, et.bind_transitions(edit), policy, labels)


def initial(s, c, pid):
    """A proposal is read-only, even on a project that needs an upgrade."""
    import wave
    try:
        return _proposal(s,c,pid,"auto")
    except (FileNotFoundError, OSError, EOFError, wave.Error, ValueError):
        # A project can be opened before it has a song and valid cues.
        return None


def _backup(ctx):
    """Called under the project's mutex and BEGIN IMMEDIATE, before any edits."""
    marker = project_store.read_marker(ctx.marker)
    if (marker["project_id"], marker["version"]) != (ctx.id, ctx.info["version"]):
        raise ValueError("作品を開き直してください / Project marker changed")
    folder = ctx.paths.resolve("_studio", "before-v3", uuid.uuid4().hex)
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as temp:
        staging = Path(temp)/"backup"
        staging.mkdir()
        shutil.copyfile(ctx.marker, staging/"project.mvproj.bak")
        with ctx.connection() as src, closing(sqlite3.connect(staging/"state.sqlite")) as dst:
            src.backup(dst)
            meta = dst.execute("SELECT project_id,version FROM project_meta WHERE id=1").fetchone()
            if meta != (ctx.id, marker["version"]) or dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("バックアップの確認に失敗しました / Backup check failed")
        staging.rename(folder)
    return ctx.paths.relative(folder)


def prepare_v3(c, ctx, body, *, minimum=project_store.VERSION):
    # Existing v3.0/3.1 projects can still create cut-ins without upgrading.
    # If an upgrade is necessary, go directly to the current format once.
    if ctx.info["version"] < minimum:
        if body.get("upgrade") is not True:
            raise ValueError("形式の更新を確認してください / Confirm project upgrade")
        backup = _backup(ctx)
        c.execute("UPDATE project_meta SET version=? WHERE id=1", (project_store.VERSION,))
        c.execute(f"PRAGMA user_version={project_store.VERSION}")
        return backup


def finish_v3(ctx, backup):
    if backup:
        ctx.info.update(version=project_store.VERSION)
        project_store.atomic_json(ctx.marker, ctx.info)


def _color(edit, body):
    color = tuple(scene_color.normalize(body["color"]).items())
    if body["action"]=="global-color":
        enabled = body.get("enabled",True)
        basic = body.get("basic_enabled", edit.basic_enabled)
        if type(enabled) is not bool or type(basic) is not bool or "flip_horizontal" in dict(color):
            raise ValueError("全体カラーを確認してください / Invalid global color")
        recipe = scene_color.retro(body["retro"]) if "retro" in body else edit.retro
        return replace(edit,global_color=color,retro=recipe,basic_enabled=basic,global_enabled=enabled if color or recipe else True)
    target = next((p for p in edit.placements if p.id == body["cut"]), None)
    if (not target or not target.source.job or target.locked or target.dormant or
            edit.automatic and target.provisional and not target.pinned):
        raise ValueError("配置を選択してください / Select a placement")
    skip = body.get("skip_global",target.skip_global)
    if type(skip) is not bool:
        raise ValueError("全体カラーの適用設定を確認 / Invalid global color override")
    fx = scene_color.effects(body["effects"]) if "effects" in body else target.effects
    override = target.preset_override
    if "preset_override" in body:
        override = _override(body["preset_override"])
    elif skip != target.skip_global and not override:
        # A client that sends only the combined switch expects both to change.
        override = () if skip else None
    updated = replace(target,color=color,effects=fx,skip_global=skip,preset_override=override)
    return replace(edit, placements=tuple(updated if p is target else p for p in edit.placements))


def check_revision(saved, body):
    if body.get("edit_revision") != (saved.revision if saved else ""):
        raise ValueError("編集が更新されています。開き直してください / Edit changed. Reopen the editor.")


def operation(s, pid, body, preview=False):
    ctx = project_store.current()
    if not ctx or not ctx.id or ctx.id != pid:
        raise ValueError("Invalid project")
    policy = body.get("source", "final")
    action = body.get("action", "arrange")
    if preview:
        with s.db(read_only=True) as c:
            if action == "arrange":
                return view(ctx.paths, _proposal(s, c, pid, policy))
            old = effective(c,pid,ctx.paths,load(c)) or initial(s,c,pid)
            check_revision(old, body)
            if not old:
                raise ValueError("No edit")
            if action == "output-formats":
                return output_formats(ctx.paths, old.edit)
            if action == "preflight":
                return preflight(s, c, pid, body, old)
            if action == "material":
                return edit_ops.describe(s, c, pid, old.edit, body.get("job"))
            draft, selected, warnings = edit_ops.change(s, c, pid, old.edit, old.policy, body)
            if body.get("audition") and selected and not draft.automatic:
                draft = replace(draft, placements=tuple(sorted(draft.placements, key=lambda p:p.id == selected)))
            previous = {e.id:e.fit for e in old.edit.transitions}
            shortened = any(e.fit and e.fit!=previous.get(e.id) for e in draft.transitions)
            result = dict(view(ctx.paths, old._replace(edit=draft)), selected=selected, warnings=warnings, shortened=shortened)
            if action == "swap-stage":
                result["token"] = hashlib.sha256(encode(draft, old.policy, old.labels).encode()).hexdigest()
            return result
    backup = None
    selected = ""
    with ctx.mutex:
        with s.db() as c:
            old = effective(c,pid,ctx.paths,load(c))
            if not old and action!="arrange":
                old = initial(s,c,pid)
            if old and action=="global-color" and "global_color_revision" in body:
                if body["global_color_revision"] != global_color_revision(old.edit):
                    raise ValueError("全体カラーが別の操作で変更されました。設定を控えてから全体カラーを開き直してください / "
                                     "Global color changed. Note your settings and reopen Global color.")
            else:
                check_revision(old, body)
            if action == "arrange":
                if old and body.get("replace") is not True:
                    raise ValueError("再配置を確認してください / Confirm rearrangement")
                token, edit, policy, labels = _proposal(s, c, pid, policy)[:4]
                if token != body.get("token"):
                    raise ValueError("配置案が変わりました。再確認してください / Review the updated proposal")
            elif old:
                _, edit, policy, labels = old[:4]
                if action in ("color","global-color"):
                    edit = _color(edit, body)
                elif action == "clear-history" and body.get("confirm") is not True:
                    raise ValueError("Confirm history removal")
                elif action not in ("undo", "redo", "clear-history"):
                    edit, selected, warnings = edit_ops.change(s, c, pid, edit, policy, body)
                    if action == "swap-stage" and body.get("token") != hashlib.sha256(encode(edit, policy, labels).encode()).hexdigest():
                        raise ValueError("差し替え候補が変わりました。再確認してください / Review the updated footage")
                    if warnings and body.get("warnings") != warnings:
                        raise ValueError("変更内容を確認してください / Confirm changes: " + ", ".join(warnings))
            else:
                raise ValueError("先に初期配置を保存してください / Save an initial edit first")
            if old and action not in ("undo", "redo", "clear-history", "arrange") and edit == old.edit:
                return {"revision": old.revision, "backup": None, "selected": selected}
            backup = prepare_v3(c, ctx, body)
            if old:
                restored = _history(c, old, action)
                if restored:
                    _, edit, policy, labels = restored[:4]
            revision = uuid.uuid4().hex
            c.execute("CREATE TABLE IF NOT EXISTS mv_edit(id INTEGER PRIMARY KEY CHECK(id=1), "
                      "revision TEXT NOT NULL, document TEXT NOT NULL)")
            c.execute("INSERT OR REPLACE INTO mv_edit VALUES(1,?,?)", (revision, encode(edit, policy, labels)))
            if edit.automatic:
                revision = effective(c,pid,ctx.paths,load(c)).revision
        finish_v3(ctx, backup)
    return {"revision": revision, "backup": backup, "selected": selected}


def mark_exports(c, video, revision):
    """Keep past deliveries playable without marking a different edit as delivered."""
    items = [x for x in [*video["exports"], video["final_output"]] if x and x["mode"] == "final"]
    if not items:
        return
    current = set()
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mv_edit_exports'").fetchone():
        jobs = [x["job"] for x in items]
        params = ",".join("?" for _ in jobs)
        current = {r[0] for r in c.execute(
            f"SELECT job FROM mv_edit_exports WHERE revision=? AND job IN ({params})", [revision, *jobs])}
    for item in items:
        item["other_edit"] = item["job"] not in current


def _stream(paths, relative):
    path = paths.resolve(relative)
    stat = path.stat()
    return edit_auto.video_info(path, stat.st_size, stat.st_mtime_ns)


def output_formats(paths, original):
    """Probe only visible media on opening the export dialog, never on board refresh."""
    from collections import Counter
    from concurrent.futures import ThreadPoolExecutor

    edit = et.compose(original)
    videos = [p for p in edit.placements if p.source.stage not in ("black","empty","image")]
    files = list(dict.fromkeys(p.source.path for p in videos))
    with ThreadPoolExecutor(max_workers=3) as pool:
        streams = dict(zip(files, pool.map(lambda path: _stream(paths,path), files)))
    duration, formats = Counter(), {}
    refs, sizes = {}, {}
    stills = any(p.source.stage == "image" for p in edit.placements)
    can_copy = not stills
    touched = {key for edge in edit.transitions for key in (edge.left,edge.right)}
    headers = set()
    for p in videos:
        info = streams[p.source.path]
        size = media.display_size(info)
        start,end = et.frames(p,edit.fps)
        if all(n>0 and n%2==0 for n in size):
            duration[size] += end-start
            sizes.setdefault(size,p.id)
        opts = et._segment_options(p,edit.fps,edit)
        fitted = p.id in touched or "timing_fit" in opts
        if media.copy_issues(info,edit.size,edit.fps,info["frames"] if fitted else end-start):
            can_copy = False
        if not fitted and not scene_color.has_grade(opts):
            headers.add(media.signature(info,media.COPY_FIELDS))
        try:
            media.check_join_reference(info,p.id)
        except ValueError:
            continue
        refs[p.id] = dict(size=size,fps=info["fps"])
        if Fraction(info["fps"]) == edit.fps:
            key = media.signature(info,media.COPY_FIELDS)
            group = formats.setdefault(size, {})
            first,count = group.get(key,(p.id,0))
            group[key] = first,count+end-start
    # A split placement counts for its visible frames, not the number of fragments.
    # Within the main size prefer the stream format used for the longest time.
    main = max(duration,key=duration.get,default=edit.size)
    ref,_ = max(formats.get(main,{}).values(),key=lambda pair: pair[1],default=("",0))
    can_copy = can_copy and len(headers)<=1
    mode = "copy" if can_copy else "match" if ref and not stills else "convert"
    return dict(encoding=mode, reference=ref, references=refs,
                sizes=[dict(size=size,from_id=sizes[size]) for size in sorted(duration,key=duration.get,reverse=True)],
                canvas=original.size)


def export_plan(s, c, pid, options):
    ctx = project_store.current()
    saved = effective(c,pid,ctx.paths,load(c)) or initial(s,c,pid)
    check_revision(saved, options)
    if not saved:
        raise ValueError("編集を保存してください / Save the edit first")
    return _delivery(s,c,pid,options,saved,et.compose(saved.edit))


def _delivery(s,c,pid,options,saved,edit):
    import motion
    if any(p.provisional or p.source.stage in ("rough", "draft", "image") for p in edit.placements) and options.get("temporary") is not True:
        raise ValueError("仮素材の使用を確認してください / Confirm temporary footage")
    prefs = postprocess.delivery_settings(c, pid, options)
    paths = project_store.Paths(s.DATA)
    output=media.final_format(options,options.get("encoding","copy"))
    if "size" in output:
        edit=replace(edit,size=tuple(output.pop("size")))
    # Legacy canvas and source size choices are resolved from the visible edit.
    if "size_from" in options:
        key = options["size_from"]
        if options.get("encoding")!="convert":
            raise ValueError("出力サイズは全編変換時に選択できます / Choose size for full conversion only")
        if key=="canvas":
            size = saved.edit.size
        else:
            p = next((p for p in edit.placements if p.id==key and p.source.stage not in ("black","empty","image")),None)
            if not p:
                raise ValueError("出力サイズの基準を選び直してください / Select a visible video")
            size = media.display_size(_stream(paths,p.source.path))
            if any(n<=0 or n%2 for n in size):
                raise ValueError("出力には偶数の寸法が必要です / Choose even dimensions")
        edit = replace(edit,size=size)
    song = (paths.relative(motion.original_song(paths, paths.resolve(edit.master)))
            if prefs["audio_mode"] == "copy" else None)
    edit = replace(edit, quality=tuple(prefs["quality"].items()), original_song=song,
                   audio_kbps=prefs["audio_kbps"])
    plan = et.render_plan(edit, paths, encoding=options.get("encoding", "copy"),
                          reference=options.get("reference_scene"))
    plan.update(output)
    plan["edit_revision"] = saved.revision
    return plan


def preflight(s, c, pid, options, saved):
    """Probe actual streams on request, without encoding or reserving a job."""
    from functools import lru_cache
    linear,_,notes = et.resolve(saved.edit)
    paths = project_store.Paths(s.DATA)
    visible = {et.owner(p) for p in linear.placements}
    hidden_missing = [p.scene+" · "+p.id for p in saved.edit.placements
                      if p.id not in visible and p.source.path and not paths.resolve(p.source.path).is_file()]
    diagnostics = dict(edge_notes=notes,hidden_missing=hidden_missing)
    problems = []
    for p in linear.placements:
        if p.source.stage == "empty":
            a,b = et.frames(p, linear.fps)
            problems.append(f"{p.scene} · {a}–{b} f · 未配置 / Unfilled")
        elif p.source.path and not paths.resolve(p.source.path).is_file():
            problems.append(p.scene+" · "+p.id+" · 不足素材 / Missing footage")
    if not paths.resolve(linear.master).is_file():
        problems.append("原曲がありません / Missing song")
    if problems:
        return dict(problems=problems, items=[], **diagnostics)
    plan = _delivery(s,c,pid,dict(options,temporary=True),saved,linear)
    # Different shots can compile different shader passes. Probe each
    # distinct effective recipe once, including clip-only looks.
    checked = set()
    for opt in plan["segment_options"].values():
        recipe = opt.get("retro")
        if not recipe:
            continue
        key = tuple(sorted(recipe.items()))
        if key in checked:
            continue
        checked.add(key)
        try:
            media.check_retro(recipe, paths.root)
        except ValueError as exc:
            problems.append(str(exc))
            break
    mode, fps = plan["encoding"], Fraction(plan["fps"])
    # Reuse the dialog probes while the file size and timestamp still match.
    # Actual encoding and final muxing still verify their own input and output.
    @lru_cache(maxsize=None)
    def inspect(path):
        return _stream(paths,path)
    reference = None
    spans = {p.id:p for p in linear.placements}
    if mode == "match":
        reference = inspect(str(paths.resolve(spans[plan["reference_scene"]].source.path)))
    rows = []
    for i,(path,kind,count) in enumerate(plan["segments"]):
        opt = plan["segment_options"].get(str(i),{})
        label = opt.get("scene","")
        p = spans.get(label)
        effects = str(i) in plan["transitions"] or str(i-1) in plan["transitions"]
        reasons = []
        if mode == "convert":
            reasons.append("convert")
        if kind != "video":
            reasons.append(kind)
        if opt.get("color"):
            reasons.append("color")
        if opt.get("global_color"):
            reasons.append("global_color")
        if opt.get("retro"):
            reasons.append("retro")
        if opt.get("effects"):
            reasons.append("effects")
        if effects:
            reasons.append("effect")
        if opt.get("timing_fit"):
            reasons.append("freeze" if opt.get("freeze") else "timing")
        resize = None
        if kind == "video" and mode=="convert" and "output_fit" in plan:
            src_size=media.display_size(inspect(path))
            if list(src_size)!=plan["size"]:
                resize=src_size
        if kind == "video" and mode != "convert":
            info = inspect(path)
            if list(media.display_size(info)) != plan["size"]:
                resize = media.display_size(info)
            # An intentional trim is already listed as timing, not a format fault.
            count_to_check = info["frames"] if "timing_fit" in opt or effects else count
            issues = media.copy_issues(info, plan["size"], fps, count_to_check)
            if mode == "copy" and issues:
                problems.append(label+" · "+", ".join(issues))
            if not reasons and reference is None:
                reference = info
            if reference and media.signature(info,media.COPY_FIELDS) != media.signature(reference,media.COPY_FIELDS):
                issues.append("映像形式 / stream headers")
                if mode == "copy" and not reasons:
                    problems.append(label+" · 映像形式の不一致 / Stream headers differ")
            if issues:
                reasons.append("format")
            if mode == "match" and info.get("color_transfer") in ("smpte2084","arib-std-b67"):
                problems.append(label+" · SDR素材が必要 / SDR version required")
        rows.append(dict(id=label, scene=p.scene if p else "", frames=count, reasons=reasons, resize=resize,
                         temporary=bool(p and (p.provisional or p.source.stage in ("image", "rough", "draft")))))
    return dict(size=plan["size"], fps=plan["fps"], problems=problems, items=rows, **diagnostics)
