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
import postprocess
import project_store
import scene_color
import media


class Snapshot(NamedTuple):
    revision: str
    edit: et.Edit
    policy: str
    labels: dict[str, str]
    undo: int = 0
    redo: int = 0


def encode(edit, policy, labels):
    data = asdict(edit)
    data["duration"] = str(edit.duration)
    return json.dumps(dict(version=1, policy=policy, labels=labels, edit=data),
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


def _decode(revision, document, counts=None):
    counts = counts or {}
    doc = json.loads(document)
    if doc["version"] != 1:
        raise ValueError("未対応の編集形式です / Unsupported edit format")
    data = doc["edit"]
    placements = []
    for item in data["placements"]:
        src = item.pop("source")
        src["handles"] = _pairs(src["handles"])
        src["reference"] = tuple(src["reference"])
        item["color"] = _pairs(item["color"])
        placements.append(et.Placement(source=et.Source(**src), **item))
    data.update(unapplied=_pairs(data.get("unapplied", [])), duration=Fraction(data["duration"]), size=tuple(data["size"]),
                quality=_pairs(data["quality"]), placements=tuple(placements),
                transitions=tuple(et.Transition(**edge) for edge in data["transitions"]))
    data["fills"] = _pairs(data.get("fills", []))
    data["guides"] = (_pairs(data["guides"]) if "guides" in data else
                      tuple((p.scene,p.start_ms,p.end_ms) for p in placements))
    return Snapshot(revision, et.Edit(**data), doc["policy"], doc["labels"], counts.get("undo",0), counts.get("redo",0))


def protected_jobs(c):
    saved = load(c)
    if not saved:
        return {}
    placed = {p.source.job: p.id for p in saved.edit.placements if p.source.job}
    if saved.undo or saved.redo:
        for (document,) in c.execute("SELECT document FROM mv_edit_history"):
            for item in json.loads(document)["edit"]["placements"]:
                job = item["source"]["job"]
                if job:
                    placed.setdefault(job, "Undo/Redo")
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
    c.execute("INSERT INTO mv_edit_history(side, document) SELECT ?,document FROM mv_edit WHERE id=1", (side,))
    c.execute("DELETE FROM mv_edit_history WHERE n NOT IN (SELECT n FROM mv_edit_history ORDER BY n DESC LIMIT 30)")
    return restored


def _boundaries(linear):
    """One menu per visible switch. Only playback addresses the numbered fragments."""
    edges = {(e.left, e.right): e for e in linear.transitions}
    switches, playback, by_owner = [], {}, {}
    for left, right, limit in et.joins(linear.placements, linear.fps):
        edge = edges.get((left.id, right.id))
        a,b = et.owner(left), et.owner(right)
        setting = dict(to=b, max_frames=limit, effect=edge.effect if edge else "cut",
                       frames=edge.frames if edge else min(limit, 8))
        switches.append(dict(setting, cut=a, left=left.id, right=right.id, at=et.frames(right, linear.fps)[0]))
        playback[left.id] = dict(setting, to=right.id)
        by_owner[a] = None if a in by_owner else setting
    return switches, playback, by_owner


def view(paths, saved):
    if not saved:
        return None
    revision, edit, policy, labels = saved[:4]
    parts = et.visible_parts(edit)
    linear = et.compose(edit, parts)
    ranks = {p.id:i for i,p in enumerate(edit.placements)}
    numbers = {p.id:i for i,p in enumerate(sorted(edit.placements, key=lambda p:p.start_ms), 1)}
    missing_files = {p.source.job:bool(p.source.path and not paths.resolve(p.source.path).is_file())
                     for p in edit.placements}

    def item(p, boundaries):
        src = p.source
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
                    start=start, end=end, fill=p.fill, offset=p.source_in, low=lo, high=hi, rank=ranks.get(et.owner(p)),
                    color=dict(p.color), boundary=boundaries.get(p.id), preview_source=preview,
                    missing=missing, temporary=src.stage in ("image", "rough", "draft"),
                    f=dict(start_ms=p.start_ms, end_ms=p.end_ms, lyric=labels.get(p.scene, "")))

    switches, visible, boundaries = _boundaries(linear)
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
                undo=saved.undo, redo=saved.redo, total=round(edit.duration * edit.fps),
                unapplied=edit.unapplied, audioKey=Path(edit.master).name,
                audioMissing=not paths.resolve(edit.master).is_file(), duration=float(edit.duration),
                cfg=dict(canvas_size=edit.size, width=edit.size[0], height=edit.size[1], fps=edit.fps))


def _proposal(s, c, pid, policy):
    edit = et.capture(s, c, pid, dict(source=policy, allow_gaps=True, audio_mode="aac"))
    # Import the old scene effects only for the first layout. Rebuilding
    # explicitly clears placement effects, even if the old columns still exist.
    if load(c):
        edit = replace(edit, placements=tuple(replace(p, color=()) for p in edit.placements), transitions=(), unapplied=())
    fields = {r[0]: json.loads(r[1]) for r in c.execute("SELECT id,fields FROM cuts WHERE pid=?", (pid,))}
    labels = {cid: fields[cid].get("lyric") or fields[cid].get("section") or "" for cid,_,_ in edit.guides}
    token = hashlib.sha256(encode(edit, policy, labels).encode()).hexdigest()
    return Snapshot(token, edit, policy, labels)


def _backup(ctx):
    """Called under the project's mutex and BEGIN IMMEDIATE, before any edits."""
    folder = ctx.paths.resolve("_studio", "before-v3", uuid.uuid4().hex)
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as temp:
        staging = Path(temp)/"backup"
        staging.mkdir()
        shutil.copyfile(ctx.marker, staging/"project.mvproj.bak")
        with ctx.connection() as src, closing(sqlite3.connect(staging/"state.sqlite")) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("バックアップの確認に失敗しました / Backup check failed")
        staging.rename(folder)
    return ctx.paths.relative(folder)


def prepare_v3(c, ctx, body):
    # Both independent edits and untimed footage require the v3 project format.
    if ctx.info["version"] == 1:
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
    target = next((p for p in edit.placements if p.id == body["cut"]), None)
    if not target or not target.source.job:
        raise ValueError("配置を選択してください / Select a placement")
    color = tuple(scene_color.normalize(body["color"]).items())
    return replace(edit, placements=tuple(replace(p, color=color) if p is target else p for p in edit.placements))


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
            old = load(c)
            check_revision(old, body)
            if not old:
                raise ValueError("No edit")
            if action == "preflight":
                return preflight(s, c, pid, body, old)
            if action == "material":
                return edit_ops.describe(s, c, pid, old.edit, body.get("job"))
            draft, selected, warnings = edit_ops.change(s, c, pid, old.edit, old.policy, body)
            if body.get("audition") and selected:
                draft = replace(draft, placements=tuple(sorted(draft.placements, key=lambda p:p.id == selected)))
            previous = {(e.left,e.right):e.frames for e in old.edit.transitions}
            shortened = action != "transition" and any(e.frames < previous.get((e.left,e.right),0) for e in draft.transitions)
            result = dict(view(ctx.paths, old._replace(edit=draft)), selected=selected, warnings=warnings, shortened=shortened)
            if action == "swap-stage":
                result["token"] = hashlib.sha256(encode(draft, old.policy, old.labels).encode()).hexdigest()
            return result
    backup = None
    selected = ""
    with ctx.mutex:
        with s.db() as c:
            old = load(c)
            check_revision(old, body)
            if action == "arrange":
                if old and body.get("replace") is not True:
                    raise ValueError("再配置を確認してください / Confirm rearrangement")
                token, edit, policy, labels = _proposal(s, c, pid, policy)[:4]
                if token != body.get("token"):
                    raise ValueError("配置案が変わりました。再確認してください / Review the updated proposal")
            elif old:
                _, edit, policy, labels = old[:4]
                if action == "color":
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
            if old:
                restored = _history(c, old, action)
                if restored:
                    _, edit, policy, labels = restored[:4]
            backup = prepare_v3(c, ctx, body)
            revision = uuid.uuid4().hex
            c.execute("CREATE TABLE IF NOT EXISTS mv_edit(id INTEGER PRIMARY KEY CHECK(id=1), "
                      "revision TEXT NOT NULL, document TEXT NOT NULL)")
            c.execute("INSERT OR REPLACE INTO mv_edit VALUES(1,?,?)", (revision, encode(edit, policy, labels)))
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


def export_plan(s, c, pid, options):
    import motion
    saved = load(c)
    check_revision(saved, options)
    if not saved:
        raise ValueError("編集を保存してください / Save the edit first")
    edit = et.compose(saved.edit)
    if len(edit.transitions) != len(saved.edit.transitions):
        raise ValueError("切替位置と長さを確認 / Review transitions")
    if any(p.source.stage in ("rough", "draft", "image") for p in edit.placements) and options.get("temporary") is not True:
        raise ValueError("仮素材の使用を確認してください / Confirm temporary footage")
    prefs = postprocess.delivery_settings(c, pid, options)
    paths = project_store.Paths(s.DATA)
    song = (paths.relative(motion.original_song(paths, paths.resolve(edit.master)))
            if prefs["audio_mode"] == "copy" else None)
    edit = replace(edit, quality=tuple(prefs["quality"].items()), original_song=song,
                   audio_kbps=prefs["audio_kbps"])
    plan = et.render_plan(edit, paths, encoding=options.get("encoding", "copy"),
                          reference=options.get("reference_scene"))
    plan["edit_revision"] = saved.revision
    return plan


def preflight(s, c, pid, options, saved):
    """Probe actual streams on request, without encoding or reserving a job."""
    from functools import lru_cache
    linear = et.compose(saved.edit)
    paths = project_store.Paths(s.DATA)
    problems = []
    for p in linear.placements:
        if p.source.stage == "empty":
            a,b = et.frames(p, linear.fps)
            problems.append(f"{p.scene} · {a}–{b} f · 未配置 / Unfilled")
        elif p.source.path and not paths.resolve(p.source.path).is_file():
            problems.append(p.scene+" · "+p.id+" · 不足素材 / Missing footage")
    if not paths.resolve(linear.master).is_file():
        problems.append("原曲がありません / Missing song")
    if len(linear.transitions) != len(saved.edit.transitions):
        problems.append("切替位置と長さを確認 / Review transitions")
    if problems:
        return dict(problems=problems, items=[])
    plan = export_plan(s, c, pid, dict(options, temporary=True))
    mode, fps = plan["encoding"], Fraction(plan["fps"])
    inspect = lru_cache(maxsize=None)(media.video_info)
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
        if effects:
            reasons.append("effect")
        if opt.get("timing_fit"):
            reasons.append("freeze" if opt.get("freeze") else "timing")
        if kind == "video" and mode != "convert":
            info = inspect(path)
            count_to_check = info["frames"] if mode == "copy" and ("timing_fit" in opt or effects) else count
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
        rows.append(dict(id=label, scene=p.scene if p else "", frames=count, reasons=reasons,
                         temporary=bool(p and p.source.stage in ("image", "rough", "draft"))))
    return dict(size=plan["size"], fps=plan["fps"], problems=problems, items=rows)
