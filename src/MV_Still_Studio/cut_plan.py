"""Immutable planning inputs and one-way handoff to Studio's live cut sheet.

timelines.cues remains the only mutable list of timed cuts. cuts holds the scene
settings and material selections, keyed by the same stable IDs. No MV edit
operation writes a planning record.
"""
import hashlib
import json
import uuid
import zipfile

import project_store
import timeline


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def record(c, pid):
    # Read-only copies from older releases have not had schema setup.
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cut_plans'").fetchone():
        return None
    return c.execute("SELECT plan_id,source_cues,srt IS NOT NULL AS original,confirmed_at "
                     "FROM cut_plans WHERE pid=?", (pid,)).fetchone()


def require_linked(c, pid):
    row = record(c, pid)
    if row and row["confirmed_at"]:
        raise ValueError("企画は確定済みです。以前の企画との一括連携は終了しました。"
                         "別の企画は新規作品で開いてください。 / Plan finalized. Bulk handoff is closed. Open other plans in a new project.")


def capture(c, pid, *, sheet=None, cues=None, srt=None):
    """Keep the first accepted input, never a dry run or subsequent prompt patch."""
    if sheet is not None:
        if c.execute("SELECT 1 FROM cut_plans WHERE pid=? AND sheet IS NOT NULL", (pid,)).fetchone():
            return
        # A legacy project may receive a partial response before its first save
        # in this build. Do not label that response as the initial cut sheet.
        if {r["cut_id"] for r in sheet} != {r["id"] for r in main_rows(c,pid)}:
            return
    c.execute("INSERT OR IGNORE INTO cut_plans(pid,plan_id) VALUES(?,?)", (pid, uuid.uuid4().hex))
    if sheet is not None:
        c.execute("UPDATE cut_plans SET sheet=? WHERE pid=? AND sheet IS NULL", (encode(sheet),pid))
    if cues is not None:
        c.execute("UPDATE cut_plans SET source_cues=?,srt=? WHERE pid=? AND source_cues IS NULL",
                  (encode(cues),srt,pid))


def links(cuts, source):
    """Half-open overlaps, independent of displayed numbers and scene ancestry."""
    result = {}
    i = 0
    for cut in cuts:
        while i < len(source) and source[i]["end"] <= cut["start"]:
            i += 1
        j = i
        while j < len(source) and source[j]["start"] < cut["end"]:
            j += 1
        result[cut["id"]] = [cue["num"] for cue in source[i:j]]
    return result


def main_rows(c, pid):
    return c.execute("SELECT id,ord,fields,chosen,end_chosen,t2v,flf2v,bindings,end_settings FROM cuts "
                     "WHERE pid=? AND archived=0 AND json_extract(fields,'$.cutin_ms') IS NULL ORDER BY ord,id",
                     (pid,)).fetchall()


def timed_rows(rows):
    # A complete, timed CSV can start Studio editing without an SRT or a skill.
    cuts = []
    for row in rows:
        f = json.loads(row["fields"])
        try:
            start, end = int(f["start_ms"]), int(f["end_ms"])
        except (KeyError, TypeError, ValueError):
            return []
        if start < 0 or end <= start or (cuts and start < cuts[-1]["end"]):
            return []
        cuts.append(dict(id=row["id"], num=len(cuts)+1, start=start, end=end,
                         text=f.get("lyric") or "[Instrumental]"))
    return cuts


def status(c, pid, cues, revision):
    row = record(c,pid)
    source = json.loads(row["source_cues"]) if row and row["source_cues"] else []
    confirmed = row["confirmed_at"] if row else None
    info = dict(confirmed=bool(confirmed), confirmed_at=confirmed, id=row["plan_id"] if row else "",
                origin=("srt" if row["original"] else "snapshot") if source else "",
                source=source if confirmed else [],links=links(cues, source) if confirmed else {})
    if not confirmed and pid:
        rows = main_rows(c,pid)
        info["ready"] = bool(cues or timed_rows(rows))
        # A response arriving between opening and confirming a dialog invalidates
        # that confirmation. Unrelated worker progress does not.
        key = [pid,info["id"],revision,[tuple(r) for r in rows]]
        info["token"] = hashlib.sha256(encode(key).encode()).hexdigest()
    return info


def recover_original(ctx, path, cues):
    """Older bundle imports left the path blank. Accept only a matching source."""
    if not ctx or not ctx.id:
        return None
    def matches(data):
        return timeline.parse(data.decode("utf-8-sig")) == [
            {k:cue[k] for k in ("num","start","end","text")} for cue in cues]
    if path and path.replace("\\","/").startswith("inputs/subtitles/") and not path.endswith("_restored-mv.srt"):
        try:
            data = ctx.paths.resolve(path).read_bytes()
            if matches(data):
                return data
        except (OSError, ValueError):
            pass
    for archive in sorted(ctx.paths.resolve("handoff/incoming").glob("*.zip"), reverse=True):
        try:
            with zipfile.ZipFile(ctx.paths.resolve("handoff/incoming",archive.name)) as z:
                for item in z.infolist():
                    if item.filename.split("/")[-1] == "mv.srt" and item.file_size <= 16*1024*1024:
                        data = z.read(item)
                        if matches(data):
                            return data
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile):
            continue


def freeze(c, pid, ctx, body):
    cues,path,revision,_ = timeline.load(c,pid)
    info = status(c,pid,cues,revision)
    if body.get("confirm_plan") is not True or not info.get("token") or body.get("plan_token") != info["token"] or body.get("revision") != revision:
        raise ValueError("現在の企画を確認してから確定してください / Review the current plan before finalizing")
    rows = main_rows(c,pid)
    if not cues:
        timeline.require_idle(c,pid)
        cues = timed_rows(rows)
    if not cues or [x["id"] for x in cues] != [r["id"] for r in rows]:
        raise ValueError("本編カットの時刻・順序を確認してください / Check main cut times and order")
    if not info["origin"]:
        # Undo only the old boundary moves in memory when identifying an SRT.
        # Never restore those times to the Studio sheet.
        source = {x["id"]:dict(x) for x in cues}
        history = c.execute("SELECT previous FROM timelines WHERE pid=?", (pid,)).fetchone()
        prior = json.loads(history[0]) if history and history[0] else None
        if isinstance(prior,dict):
            for left,right,end,start in reversed(prior["moves"]):
                source[left]["end"],source[right]["start"] = end,start
        initial = list(source.values())
        data = recover_original(ctx,path,initial) if revision else None
        capture(c,pid,cues=initial if data else cues,srt=data)
    origin = json.loads(record(c,pid)["source_cues"])
    # Seal pending exchanges and start a distinct undo chain for Studio cuts.
    frozen = dict(plan_token=info["token"],revision=revision,cuts=cues,links=links(cues,origin))
    c.execute("UPDATE cut_plans SET frozen=?,confirmed_at=? WHERE pid=?",
              (encode(frozen),project_store.now(),pid))
    if not revision:
        c.execute("INSERT OR REPLACE INTO timelines VALUES(?,?,?,?,NULL)", (pid,encode(cues),"",uuid.uuid4().hex))
    else:
        c.execute("UPDATE timelines SET previous=NULL WHERE pid=?", (pid,))


def save(s, pid, body, *, shift, structural=False):
    """Commit confirmation and the first timing edit together, including upgrades."""
    import edit_store
    import video_format
    import boundary_timing
    import cut_edit
    ctx = project_store.current()
    if not ctx or not pid or pid != ctx.id or ctx.readonly:
        raise ValueError("書き込み可能な作品を開いてください / Open a writable project")
    with ctx.mutex:
        created=[]
        with s.db(created_files=created) as c:
            s.project(c,pid)
            if structural:
                plan=cut_edit.review(c,pid,body)
                if body.get("cut_token")!=plan["token"]:
                    raise ValueError("カットまたは編集内容が変わりました。再確認してください / Review cut changes again")
            row = record(c,pid)
            first = not (row and row["confirmed_at"])
            if first:
                freeze(c,pid,ctx,body)
            elif not (shift or structural) or body.get("confirm_plan"):
                raise ValueError("企画は確定済みです。画面を開き直してください / Plan already finalized. Refresh the board.")
            if structural:
                cut_edit.apply(c,pid,body,plan,created)
            elif shift:
                cfg,audio,_ = video_format.read_project(c,pid)
                revision=timeline.load(c,pid)[2]
                boundary_timing.shift(c,pid,{**body,"revision":revision} if first else body,cfg,audio)
                if timeline.load(c,pid)[2] == revision:
                    raise ValueError("境界位置が変わっていません / Boundary unchanged")
            elif body["revision"]:
                c.execute("UPDATE timelines SET revision=? WHERE pid=?", (uuid.uuid4().hex,pid))
            backup = edit_store.prepare_v3(c,ctx,body)
        edit_store.finish_v3(ctx,backup)
    return {"backup":backup}
