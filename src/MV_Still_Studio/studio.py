"""MV Still Studio local server. Python 3.10+."""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import secrets
import sqlite3
import struct
import sys
import threading
import traceback
import urllib.parse
import uuid
import webbrowser
import zipfile
import zlib
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import comfy
import prompt_enhancer
import mimetypes
import external_media
import gpt_image
import still_settings
import media
import time
import motion
import video_reference
import video_format
import timeline
import cut_plan
import video_api
import workflow_api
import project_store
import gpu
import project_api
import diagnostics
import diagnostic_api

APP = Path(__file__).resolve().parent
APP_VERSION = (APP / "VERSION").read_text(encoding="ascii").strip()
DATA = APP / "_app_state"
EVENT = threading.Event()
# Only the serial generation worker writes these. Keep the newest fields for
# each job if SQLite is busy, including its ticket or completed output.
_pending_job_updates = {}
CONFIG_IDS = still_settings.CONFIG_IDS
METHODS = {"direct","with_reference","add_subject","replace_subject"}
TWO = {"add_subject","replace_subject"}
IMAGE_FIELDS = ("image_method","image_prompt","image_edit_prompt","image_profile","image_bindings","image_controls","reference_assets")
ALIAS = {"番号":"cut_id","scene":"cut_id","セクション":"section","設計":"shot_ja","歌詞":"lyric","方式":"image_method",
         "下絵または単独生成_EN":"image_prompt","人物編集_EN":"image_edit_prompt","参照":"reference_assets"}
LEGACY = {"風景":"direct","顔なし":"direct","背景＋参照":"add_subject","人物下絵":"replace_subject"}
MAX_SEED = 2**53-1


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",",":"))


def uid():
    return uuid.uuid4().hex


@contextmanager
def db(*, read_only=False, timeout=25, created_files=None):
    ctx=project_store.current()
    readonly=read_only or bool(ctx and ctx.readonly)
    path=DATA/"studio.sqlite"
    c = sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=timeout) if readonly else sqlite3.connect(path,timeout=timeout)
    c.row_factory = sqlite3.Row
    try:
        # Serialize reads that may be followed by writes, avoiding lost partial imports.
        c.execute("BEGIN" if readonly else "BEGIN IMMEDIATE")
        choices = None
        if not readonly and ctx and ctx.id and ctx.info.get("version",0)>=3:
            import edit_store
            choices = edit_store.watch_choices(c,ctx.id)
        yield c
        if ctx and ctx.id and c.total_changes and c.execute("SELECT 1 FROM sqlite_master WHERE name='project_meta'").fetchone():
            if choices:
                edit_store.remember_choices(c,ctx,choices)
            c.execute("UPDATE project_meta SET revision=revision+1,updated_at=? WHERE id=1",(project_store.now(),))
        c.commit()
    except BaseException:
        # Remove uncommitted files while the write lock still protects shared reference blobs.
        for path in reversed(created_files or ()):
            path.unlink(missing_ok=True)
        c.rollback()
        raise
    finally:
        c.close()


def update_job(table, job, **fields):
    pending = _pending_job_updates.setdefault(DATA / "studio.sqlite", {})
    pending.setdefault((table, job), {}).update(fields)
    flush_job_updates()


def flush_job_updates():
    path = DATA / "studio.sqlite"
    pending = _pending_job_updates.get(path)
    if not pending:
        return True
    try:
        with db(timeout=0.2) as c:
            for (table, job), fields in pending.items():
                assignments = ", ".join(column + "=?" for column in fields)
                c.execute(f"UPDATE {table} SET {assignments} WHERE job=?", (*fields.values(), job))
                if table=="takes" and fields.get("status")=="done":
                    import cutins
                    cutins.choose_first(c,job)
    except sqlite3.OperationalError as exc:
        if project_store.database_busy(exc):
            return False
        raise
    del _pending_job_updates[path]
    return True


def init():
    for folder in ("images","refs","cache","thumbs"):
        (DATA/folder).mkdir(parents=True,exist_ok=True)
    with db() as c:
        # Keep db()'s write transaction through schema changes and recovery.
        # executescript would commit it before running the CREATE statements.
        c.execute("CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,name TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS cuts(pid TEXT,id TEXT,ord INTEGER,fields TEXT,bindings TEXT,chosen TEXT,PRIMARY KEY(pid,id))")
        c.execute("CREATE TABLE IF NOT EXISTS refs(pid TEXT,name TEXT,blob TEXT,PRIMARY KEY(pid,name))")
        c.execute("""CREATE TABLE IF NOT EXISTS takes(n INTEGER PRIMARY KEY AUTOINCREMENT,pid TEXT,cut TEXT,job TEXT UNIQUE,status TEXT,
            snapshot TEXT,seed INTEGER,editseed INTEGER,image TEXT,detail TEXT DEFAULT '',ticket TEXT DEFAULT '')""")
        c.execute("CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY,config TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS setting_forms(id TEXT PRIMARY KEY,contract TEXT NOT NULL)")
        if "anima_settings" not in {r["name"] for r in c.execute("PRAGMA table_info(cuts)")}:
            c.execute("ALTER TABLE cuts ADD COLUMN anima_settings TEXT DEFAULT '{}'")
        for column in ("qwen_enhancer", "ltx_enhancer", "end_chosen", "end_settings"):
            if column not in {r["name"] for r in c.execute("PRAGMA table_info(cuts)")}:
                c.execute(f"ALTER TABLE cuts ADD COLUMN {column} TEXT")
        if "prompt_defaults" not in {r["name"] for r in c.execute("PRAGMA table_info(cuts)")}:
            c.execute("ALTER TABLE cuts ADD COLUMN prompt_defaults TEXT")
            for row in c.execute("SELECT pid,id,fields FROM cuts").fetchall():
                fields = json.loads(row["fields"])
                defaults = {key:fields.get(key, "") for key in ("image_prompt", "image_edit_prompt")}
                c.execute("UPDATE cuts SET prompt_defaults=? WHERE pid=? AND id=?",
                          (dump(defaults), row["pid"], row["id"]))
        take_columns = {r["name"] for r in c.execute("PRAGMA table_info(takes)")}
        if "started_at" not in take_columns:
            c.execute("ALTER TABLE takes ADD COLUMN started_at INTEGER")
        if "elapsed_ms" not in take_columns:
            c.execute("ALTER TABLE takes ADD COLUMN elapsed_ms INTEGER")
            restore_still_times(c)
        motion.init(c,DATA)
        for profile, key in CONFIG_IDS.items():
            c.execute("INSERT OR IGNORE INTO settings VALUES(?,?)",(key,dump(comfy.default_config(profile))))
        # Project Store cancels queued work on reopen. In-flight API charges may still apply.
        c.execute("""UPDATE takes SET status='failed',detail='中断。再生成前に利用履歴を確認 / Interrupted. Check API usage'
                     WHERE status='running' AND json_valid(snapshot) AND json_extract(snapshot,'$.config.profile')=?""",(gpt_image.PROFILE,))
        c.execute("UPDATE takes SET status='failed',detail='停止前の実行 / Interrupted. Check ComfyUI history before retrying.' WHERE status='running'")


def restore_still_times(c):
    # Save As preserves the job ID and its diagnostics under the new project's folder.
    for take in c.execute("SELECT cut,job FROM takes WHERE status='done'"):
        job = take["job"]
        if not re.fullmatch(r"[0-9a-f]{32}", job or ""):
            continue
        for run in diagnostic_api.summaries(DATA/"jobs", job):
            if (run.get("job"), run.get("cut"), run.get("family"), run.get("status")) != (job, take["cut"], "image", "done"):
                continue
            elapsed = run.get("elapsed_ms")
            if type(elapsed) is int and 0 <= elapsed < 2**63:
                c.execute("UPDATE takes SET elapsed_ms=? WHERE job=?", (elapsed, job))
                break


def project(c,pid):
    if not c.execute("SELECT 1 FROM projects WHERE id=?",(pid,)).fetchone():
        raise ValueError("プロジェクトがありません / Unknown project")
    return pid


def record(c,pid,cid):
    row = c.execute("SELECT * FROM cuts WHERE pid=? AND id=?",(pid,cid)).fetchone()
    if not row:
        raise ValueError("シーンがありません / Unknown scene: "+cid)
    return row


def renderer_for(fields):
    profile = fields.get("image_profile") or "generic-image"
    if profile == "generic-image":
        return comfy.QWEN21
    if profile not in CONFIG_IDS and profile != gpt_image.PROFILE:
        raise ValueError("生成先を選択してください / Choose a supported renderer: " + profile)
    return profile


def render_config(c, profile, still_size=None):
    if profile == gpt_image.PROFILE:
        return gpt_image.config(c, still_size)
    saved = c.execute("SELECT config FROM settings WHERE id=?", (CONFIG_IDS[profile],)).fetchone()
    cfg = project_store.runtime_config({**comfy.default_config(profile), **json.loads(saved[0]), "profile":profile},profile)
    if still_size:
        cfg["still_size"] = still_size
    return cfg


END_COLUMNS = ("end_image_prompt", "end_image_method", "end_image_profile", "end_reference_assets", "selected_end_image")


def end_renderer(method, explicit, first):
    if explicit and explicit != still_settings.AUTO:
        return explicit
    if method == "start" and first != gpt_image.PROFILE:
        return comfy.QWEN21
    return first if first and first!="generic-image" else comfy.QWEN21


def imported_end_settings(row, *, completed=False):
    cid = row["cut_id"]
    method = row.get("end_image_method") or "start"
    explicit = row.get("end_image_profile")
    profile = (still_settings.AUTO if explicit==still_settings.AUTO or
               (not explicit and row.get("image_profile")==still_settings.INHERIT)
               else end_renderer(method,explicit,row.get("image_profile")))
    prompt = row.get("end_image_prompt", "")
    if not prompt.strip() and not completed:
        raise ValueError(cid+"：FLF2Vの終了画像プロンプトが空です / Missing end_image_prompt")
    if method == "start" and profile not in (comfy.QWEN21, gpt_image.PROFILE,still_settings.AUTO):
        raise ValueError(cid+"：開始画像からの編集はQwen Image 2.1またはGPT Imageです / Use Qwen Image 2.1 or GPT Image for start-frame edits")
    try:
        refs = json.loads(row.get("end_reference_assets") or "[]")
    except ValueError as exc:
        raise ValueError(cid+"：end_reference_assets はファイル名のJSON配列です / Expected a JSON list") from exc
    settings = {"source": method, "profile": profile, "prompt": prompt, "refs": refs}
    try:
        validate_end_settings(settings)
        if bool(refs) != (method == "with_reference"):
            raise ValueError("終了画像の参照方式と素材を確認 / Check last-frame references")
        if "" in refs:
            raise ValueError("Empty last-frame reference name")
    except ValueError as exc:
        raise ValueError(f"{cid} · {exc}") from exc
    for name in refs:
        video_reference.validate_filename(name, cid, "end_reference_assets")
    return settings


def parse_input(raw, *, completed=False):
    text = raw.lstrip("\ufeff").strip()
    if text.startswith(("[","{")):
        rows = json.loads(text)
        if isinstance(rows,dict):
            rows = rows.get("cuts",rows.get("scenes",[rows]))
    else:
        reader = csv.DictReader(io.StringIO(text,newline=""),strict=True)
        if len(set(reader.fieldnames or []))!=len(reader.fieldnames or []):
            raise ValueError("CSVの列名が重複しています / Duplicate CSV headers")
        rows = list(reader)
    if not isinstance(rows,list) or not rows:
        raise ValueError("空の入力 / Empty input")
    seen=set()
    result=[]
    for item in rows:
        if not isinstance(item,dict) or None in item or any(v is None for v in item.values()):
            raise ValueError("行の形式が不正です / Invalid input row")
        row={ALIAS.get(k,k):str(v) if not isinstance(v,(dict,list)) else dump(v) for k,v in item.items()}
        key=row.get("cut_id","").strip()
        if key.isdecimal() and "cut_id" not in item:
            key=f"C{int(key):03d}"
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}",key) or key in seen:
            raise ValueError("cut_id 不明または重複 / Invalid or duplicate cut_id: "+key)
        seen.add(key)
        row["cut_id"]=key
        if row.get("video_input_mode") == "flf2v":
            imported_end_settings(row, completed=completed)
        if "video_msr_reference" in item:
            video_reference.validate_filename(item["video_msr_reference"], key)
        if "image_method" in row:
            row["image_method"]=LEGACY.get(row["image_method"],row["image_method"])
        if "番号" in item:
            row.setdefault("order",str(int(item["番号"])))
            for tag,field in (("開始","start_ms"),("終了","end_ms")):
                if row.get(tag):
                    h,m,s=re.split(":",row[tag].replace(",","."))
                    row[field]=str(round((int(h)*3600+int(m)*60+float(s))*1000))
            if "リップシンク" in row:
                row["lip_sync"]="sing" if row["リップシンク"]=="あり" else "none"
        result.append(row)
    return result


def merge(c,pid,rows,*,from_import=True,initialize_canvas=True,preview=False,completed=False,new_cutin=False):
    if from_import:
        cut_plan.require_linked(c,pid)
    if from_import and initialize_canvas:
        inserts = {r[0] for r in c.execute(
            "SELECT id FROM cuts WHERE pid=? AND json_extract(fields,'$.cutin_ms') IS NOT NULL",(pid,))}
        main = [r for r in rows if r["cut_id"] not in inserts]
        if main:
            motion.import_canvas(c, pid, main)
    nextord=c.execute("SELECT coalesce(max(ord),0)+1 FROM cuts WHERE pid=? AND json_extract(fields,'$.cutin_ms') IS NULL",(pid,)).fetchone()[0]
    active_timeline={x["id"]:x for x in timeline.load(c,pid)[0]}
    # A cue created from SRT has no input-mode decision yet. A later import
    # must respect both previous cut sheets and a mode chosen on the board.
    initial_cues = set()
    if from_import and active_timeline and any(r.get("video_input_mode") in ("t2v","flf2v") for r in rows):
        initial_cues = active_timeline.keys() - timeline.production_scene_ids(c,pid)
    for row in rows:
        cid=row["cut_id"]
        old=c.execute("SELECT * FROM cuts WHERE pid=? AND id=?",(pid,cid)).fetchone()
        f=json.loads(old["fields"]) if old else {"image_method":"direct","image_profile":still_settings.INHERIT}
        if from_import and not new_cutin:
            if {"cutin_ms","cutin_plan","cutin_draft","cutin_range"} & row.keys():
                raise ValueError(cid+"：カットインの追加は企画ZIPを使用 / Use a planning ZIP to add cut-ins")
            if "cutin_ms" in f:
                allowed = {"cut_id","shot_ja",*IMAGE_FIELDS,"video_direction_ja","video_prompt",
                           "video_source_image","video_profile","video_controls","video_msr_reference"}
                if not f.get("cutin_plan") or old["archived"] or row.keys()-allowed:
                    raise ValueError(cid+"：企画カットインの指示だけ変更できます / Reserved cut-in scene")
                source = row.get("video_source_image")
                if source and (not old["chosen"] or source!=f"stills/{cid}_{old['chosen'][:12]}.png"):
                    raise ValueError(cid+"：採用画像が変わりました / Re-export the current selection")
        invalidates = any(k in row and f.get(k)!=row[k] for k in ("reference_assets","image_bindings","image_method"))
        video_changed = any(k in row and f.get(k, "") != row[k] for k in
                            ("video_direction_ja", "video_prompt", "video_profile", "video_controls"))
        if active_timeline and not old and not new_cutin:
            raise ValueError(cid+"：まずSRTにシーンを追加 / Add the scene via SRT first")
        f.pop("video_msr_reference",None)
        f.update({k:v for k,v in row.items() if k not in ("aspect_ratio","video_input_mode","video_msr_reference",*END_COLUMNS)})
        if not old and not f.get("image_profile"):
            f["image_profile"]=still_settings.INHERIT
        if video_changed and "video_source_image" not in row:
            f["video_source_image"] = ""
        if cid in active_timeline:
            cue=active_timeline[cid]
            f.update(start_ms=str(cue["start"]),end_ms=str(cue["end"]),lyric=cue["text"],order=str(old["ord"]))
        if "lyric" in f:
            f["lyric"] = timeline.lyric_text(f["lyric"], f)
        initial_t2v=row.get("video_input_mode")=="t2v"
        if f.get("image_method") not in METHODS or (not old and not initial_t2v and not f.get("image_prompt","").strip()):
            raise ValueError(cid+"：方式・画像プロンプトを確認 / Check method and image_prompt")
        order=int(f.get("order") or (old["ord"] if old else nextord))
        f["order"]=str(order)
        nextord=max(nextord,order+1)
        bindings=old["bindings"] if old and not invalidates else "null"
        defaults = json.loads(old["prompt_defaults"]) if old else {"image_prompt":"", "image_edit_prompt":""}
        if from_import:
            for key in defaults:
                if key in row:
                    defaults[key] = row[key]
        initialize_mode = not old or cid in initial_cues
        t2v = initial_t2v if initialize_mode else bool(old["t2v"])
        flf = row.get("video_input_mode") == "flf2v" if initialize_mode else bool(old["flf2v"])
        mode_set = not old or row.get("video_input_mode") in ("i2v","t2v","flf2v") or timeline.has_production_prompt(f)
        c.execute("""INSERT INTO cuts(pid,id,ord,fields,bindings,prompt_defaults,t2v,flf2v,input_mode_set) VALUES(?,?,?,?,?,?,?,?,?)
                  ON CONFLICT(pid,id) DO UPDATE SET ord=excluded.ord,fields=excluded.fields,
                  bindings=excluded.bindings,prompt_defaults=excluded.prompt_defaults,t2v=excluded.t2v,
                  flf2v=excluded.flf2v,input_mode_set=MAX(cuts.input_mode_set,excluded.input_mode_set)""",
                  (pid,cid,order,dump(f),bindings,dump(defaults),int(t2v),int(flf),int(mode_set)))
        if initialize_mode and flf:
            end = imported_end_settings({**row,"image_profile":f.get("image_profile")}, completed=completed)
            c.execute("UPDATE cuts SET end_settings=? WHERE pid=? AND id=?", (dump(end),pid,cid))
        if from_import and "video_msr_reference" in row:
            name = row["video_msr_reference"]
            video_reference.validate_filename(name, cid)
            reference = video_reference.settings(old) if old else dict(video_reference.OFF)
            if not name and not reference["enabled"]:
                continue
            if name:
                if not preview and not c.execute("SELECT 1 FROM refs WHERE pid=? AND name=?", (pid,name)).fetchone():
                    folder = DATA / "refs"
                    source = (folder / name).resolve()
                    if source.parent == folder.resolve() and source.is_file():
                        asset(c, pid, name, source.read_bytes())
                reference["name"] = name
            reference["enabled"] = bool(name)
            # The reference filename is portable across LTX models. Keep the scene's model.
            c.execute("UPDATE cuts SET video_reference=? WHERE pid=? AND id=?", (dump(reference),pid,cid))
    if from_import and not preview and not new_cutin:
        cut_plan.capture(c,pid,sheet=rows)


def asset(c,pid,name,data,*,preview=False,created=None,keep_existing=False):
    name=Path(name.replace("\\","/")).name
    ext=Path(name).suffix.lower()
    if ext not in (".jpg",".jpeg",".png",".webp") or not data:
        raise ValueError("PNG/JPEG/WebP の参照画像を選択 / Select PNG, JPEG or WebP")
    digest=hashlib.sha256(data).hexdigest()
    blob=digest+ext
    path=DATA/"refs"/blob
    previous=c.execute("SELECT blob FROM refs WHERE pid=? AND name=?",(pid,name)).fetchone()
    if keep_existing and previous and previous[0]!=blob:
        raise ValueError("同名の参照画像の内容が異なります / Conflicting reference image: "+name)
    if not preview and not path.exists():
        if created is not None:
            created.extend((path,path.with_suffix(".part")))
        atomic_image(path,data)
    if not previous or previous[0]!=blob:
        c.execute("INSERT INTO refs VALUES(?,?,?) ON CONFLICT(pid,name) DO UPDATE SET blob=excluded.blob",(pid,name,blob))


def declared_slots(field, refs):
    """Return ordered files only when all reference labels can be resolved."""
    text = field.get("image_bindings", "").strip()
    if not text:
        return None
    first = 2 if field["image_method"] in TWO else 1
    pairs = {}
    for part in re.split(r"[,，、;；\n]|\s+/\s+", text):
        slots = re.findall(r"<image(\d+)>", part, re.I)
        if len(slots) != 1:
            return None
        index = int(slots[0])
        if index < first:
            if index != 1 or not re.search(r"下絵|原画|第1段階|第１段階|first.pass|base",part,re.I):
                return None
            continue
        matches = [name for name in refs if re.search(r"(?<![\w.-])"+re.escape(name)+r"(?![\w.-])",part)]
        if len(matches) != 1 or index in pairs:
            return None
        pairs[index] = matches[0]
    if not pairs or sorted(pairs) != list(range(first,first+len(pairs))):
        return None
    return [pairs[i] for i in sorted(pairs)]


def guess_bindings(field, refs):
    if field["image_method"] == "direct":
        return []
    if field.get("image_bindings","").strip():
        return declared_slots(field, refs) or []
    declared = field.get("reference_assets", "").strip()
    found = [name for name in refs if re.search(r"(?<![\w.-])"+re.escape(name)+r"(?![\w.-])",declared) or Path(name).stem==declared]
    return found if len(found)==1 else []


def anima_registry_path():
    root = project_store.MANAGER.root if project_store.MANAGER else DATA
    return root / "anima_loras.json"


def still_warnings(c,pid):
    default=still_settings.model(c)
    refs=[r[0] for r in c.execute("SELECT name FROM refs WHERE pid=?",(pid,))]
    warnings=[]
    for row in c.execute("SELECT * FROM cuts WHERE pid=? AND archived=0 ORDER BY ord",(pid,)):
        if motion.text_input(row):
            continue
        f=still_settings.resolve(json.loads(row["fields"]),default)
        first=f.get("image_profile")
        assigned=json.loads(row["bindings"])
        names=guess_bindings(f,refs) if assigned is None else assigned
        issue=still_settings.incompatible(first,f.get("image_method"),len(names))
        if issue:
            warnings.append(row["id"]+" · 開始 / Start · "+issue)
        if motion.first_last(row):
            end=prompt_enhancer.scene_value(row,"end_settings") or {}
            source=end.get("source","start")
            issue=still_settings.incompatible(end_renderer(source,end.get("profile"),first),
                                              source,len(end.get("refs",[]))) if source!="start" else ""
            if issue:
                warnings.append(row["id"]+" · 終了 / End · "+issue)
    return warnings


def state(c,pid):
    projects=[dict(r) for r in c.execute("SELECT * FROM projects ORDER BY rowid")]
    if not pid and projects:pid=projects[-1]["id"]
    refs={r["name"]:r["blob"] for r in c.execute("SELECT * FROM refs WHERE pid=? ORDER BY name",(pid,))}
    cuts=[]
    for r in c.execute("SELECT * FROM cuts WHERE pid=? ORDER BY ord,id",(pid,)):
        f=json.loads(r["fields"])
        bindings=json.loads(r["bindings"])
        cuts.append({"id":r["id"],"order":r["ord"],"f":f,"chosen":r["chosen"],"assigned":bindings is not None,
                     "prompt_defaults":json.loads(r["prompt_defaults"]), "anima":comfy.anima.scene_selection(r),
                     "qwen_enhancer":prompt_enhancer.scene_value(r,"qwen_enhancer"),
                     "end_chosen":r["end_chosen"] if "end_chosen" in r.keys() else None,
                     "flf2v":motion.first_last(r), "end_settings":prompt_enhancer.scene_value(r,"end_settings"),
                     "refs":bindings if bindings is not None else guess_bindings(f,refs),"takes":[]})
    by_id={s["id"]:s for s in cuts}
    missing_candidates=external_media.missing_candidates(c,DATA,pid)
    # A project locked by another Studio may be opened read-only before its schema is upgraded.
    elapsed = "elapsed_ms" if any(r["name"] == "elapsed_ms" for r in c.execute("PRAGMA table_info(takes)")) else "NULL"
    for r in c.execute(f"""SELECT n,cut,job,status,seed,editseed,image,detail,started_at,{elapsed} AS elapsed_ms,
            json_extract(snapshot,'$.external.path') AS external_path, json_extract(snapshot,'$.source') AS bundle_path,
            json_extract(snapshot,'$.still_role') AS still_role,
            json_extract(snapshot,'$.start_source') AS start_source,
            json_extract(snapshot,'$.cutin_input') AS cutin_input,
            json_extract(snapshot,'$.edit_source') AS edit_source,
            CASE WHEN json_type(snapshot,'$.config')='object'
                 THEN COALESCE(json_extract(snapshot,'$.config.profile'), ?)
                 ELSE NULLIF(json_extract(snapshot,'$.f.image_profile'),'generic-image') END AS profile,
            json_extract(snapshot,'$.config.workflow_settings.variant') AS variant,
            json_extract(snapshot,'$.config.model') AS api_model, json_extract(snapshot,'$.config.quality') AS quality,
            json_extract(snapshot,'$.gpt_usage.usd') AS api_usd,
            json_extract(snapshot,'$.anima.adapter') AS anima_adapter, json_extract(snapshot,'$.anima.lora.name') AS anima_lora,
            CASE WHEN json_extract(snapshot,'$.start_source') IS NOT NULL OR json_extract(snapshot,'$.edit_source') IS NOT NULL THEN 1
                 WHEN json_type(snapshot,'$.names')='array' THEN json_array_length(snapshot,'$.names')
                 WHEN json_type(snapshot,'$.blobs')='array' THEN json_array_length(snapshot,'$.blobs')
                 WHEN json_extract(snapshot,'$.f.image_method')='direct' THEN 0 END AS ref_count,
            json_extract(snapshot,'$.config.still_size[0]') AS width, json_extract(snapshot,'$.config.still_size[1]') AS height
        FROM takes WHERE pid=? AND status!='deleted' ORDER BY n""",(comfy.QWEN21,pid)):
        take=dict(r)
        if ("images",r["job"]) in missing_candidates:
            take["missing_file"]=True
        by_id[r["cut"]]["takes"].append(take)
    configs = {p:render_config(c,p) for p in CONFIG_IDS}
    video=motion.decorate(c,pid,cuts,DATA,missing_candidates)
    cutins=[cut for cut in cuts if "cutin_ms" in cut["f"]]
    cuts=[cut for cut in cuts if "cutin_ms" not in cut["f"]]
    workflow_sizes = {p: [cfg.get("workflow_settings", {}).get("values", {}).get("6." + axis,
                          comfy.TEMPLATES[p]["6"]["inputs"][axis]) for axis in ("width", "height")]
                      for p, cfg in configs.items()}
    result={"image_default":still_settings.model(c),"gpt":{"preset":gpt_image.preset(c)},"video":video,"projects":projects,"pid":pid,"cuts":cuts,"cutins":cutins,"refs":list(refs),"config":configs[comfy.QWEN21],"configs":configs,
            "workflow_sizes":workflow_sizes,"anima_loras":comfy.anima.registry(anima_registry_path()),
            "enhancer_presets":{comfy.ANIMA: comfy.anima.ENHANCER["presets"], comfy.QWEN21: prompt_enhancer.QWEN["presets"],
                                "ltx25": prompt_enhancer.LTX["presets"]}}
    if project_store.MANAGER:
        manager=project_store.MANAGER;ctx=project_store.current()
        import project_home
        if ctx.id:
            import edit_store
            saved_edit = edit_store.effective(c,pid,ctx.paths,edit_store.load(c))
            result["edit"] = edit_store.view(ctx.paths, saved_edit)
            if not saved_edit:
                proposal = edit_store.initial(sys.modules[__name__],c,pid)
                if proposal:
                    result["auto_edit"] = dict(edit_store.view(ctx.paths,proposal),virtual=True)
                    if c.execute("SELECT 1 FROM sqlite_master WHERE name='mv_edit_exports'").fetchone():
                        edit_store.mark_exports(c, video, proposal.revision)
            if saved_edit:
                edit_store.mark_exports(c, video, saved_edit.revision)
        with manager.guard:
            projects=[{"id":x.id,"name":x.name,"path":str(x.marker),"readonly":x.readonly} for x in manager.opened.values()]
            result["endpoints"] = project_store.endpoint_settings(manager.runtime)
            if not ctx.id:result['home']={'recent':project_home.cards(manager)}
            result["recent"]=manager.runtime.get("recent",[])
        result.update(projects=projects,
                      project=ctx.details(c) if ctx.id else None,missing=ctx.missing(c, saved_edit.edit.master if saved_edit else "",missing_candidates) if ctx.id else [])
    return result



def image_requests(c, pid, ids, body, update=None):
    default=still_settings.model(c)
    role = body.get("role", "batch")
    if role not in ("batch", "start", "end"):
        raise ValueError("Invalid still role")
    for cid in ids:
        row = record(c,pid,cid)
        if row["archived"]:
            raise ValueError("シーンが削除されています / Scene removed")
        if role == "batch" and motion.text_input(row):
            continue
        fields = json.loads(row["fields"])
        if update:
            fields.update(update["fields"])
            if "refs" in update:
                row = {**dict(row),"bindings":dump(update["refs"])}
        fields=still_settings.resolve(fields,default)
        if role != "end":
            yield cid, row, fields, "start", False
        if role == "end" or (role == "batch" and motion.first_last(row)):
            end = body.get("end_update",{}).get("settings") if body.get("end_update") else None
            end = end if end is not None else prompt_enhancer.scene_value(row, "end_settings") or {}
            source = end.get("source","start")
            if source not in ("start","direct","with_reference") or not str(end.get("prompt","")).strip():
                raise ValueError(cid+"：終了画像のプロンプトを入力してください / Set a last-frame prompt")
            profile = end_renderer(source, end.get("profile"), fields.get("image_profile"))
            refs = end.get("refs",[]) if source == "with_reference" else []
            fields = {**fields,"image_prompt":end["prompt"],"image_profile":profile,
                      "image_method":"with_reference" if source == "start" else source,
                      "reference_assets":"","image_edit_prompt":"","image_bindings":"","image_controls":""}
            yield cid, {**dict(row),"bindings":dump(refs)}, fields, "end", source=="start"


def edit_input(c, pid, cid, job):
    source = c.execute("""SELECT image,snapshot FROM takes
        WHERE pid=? AND cut=? AND job=? AND status IN ('done','imported')""", (pid,cid,job)).fetchone()
    if source and source["image"]:
        path = external_media.candidate_path(DATA, "images", source["image"], source["snapshot"])
        if path.is_file() and path.resolve().is_relative_to(Path(DATA).resolve()):
            return path, json.loads(source["snapshot"]).get("still_role", "start")
    raise ValueError("修正元の画像が見つかりません / Original image unavailable")


def image_edit_plan(c, body):
    """A one-off correction uses the opened take, independent of both scene prompts and bindings."""
    from PIL import Image
    edit = body["edit_image"]
    if (not isinstance(edit,dict) or edit.get("profile") not in (gpt_image.PROFILE,comfy.QWEN21)
            or not isinstance(edit.get("job"),str) or not isinstance(body.get("ids"),list)
            or len(body["ids"]) != 1 or body.get("count",1) != 1
            or any(body.get(key) is not None for key in ("fixed","scene_update","end_update"))):
        raise ValueError("修正元の候補とモデルを確認してください / Check the image and editing model")
    instruction = edit.get("prompt")
    if not isinstance(instruction,str) or not instruction.strip():
        raise ValueError("修正指示を入力してください / Enter an edit instruction")
    if any(n != "1" for n in re.findall(r"<image(\d+)>", instruction, re.I)):
        raise ValueError("修正元の画像は1枚です / Only image 1 is available")
    pid, cid, job = body["pid"], body["ids"][0], edit["job"]
    scene = record(c,pid,cid)
    path, role = edit_input(c,pid,cid,job)
    if job in (scene["chosen"],scene["end_chosen"]):
        role = "end" if job == scene["end_chosen"] else "start"
    with Image.open(path) as im:
        size = list(im.size)
        if im.getexif().get(274) in (5,6,7,8):
            size.reverse()
    profile = edit["profile"]
    if profile == comfy.QWEN21:
        try:
            comfy.validate_still_size(size)
        except ValueError:
            size = None  # Let Qwen's image encoder resolve non-native sizes.
    config = render_config(c,profile,size)
    prompt = ("Edit <image1>. Apply only the requested change. Preserve all other details, "
              "including the framing, subjects, style and lighting unless explicitly requested.\n"
              + instruction.strip())
    fields = dict(image_profile=profile,image_method="with_reference",image_prompt=prompt)
    snap = dict(f=fields,names=[],blobs=[],config=config,still_role=role,
                edit_source=job,edit_instruction=instruction.strip())
    return snap, path


def queue_take(c,pid,cid,job,snap,fixed=None):
    seeds = [None,None] if snap["config"]["profile"] == gpt_image.PROFILE else (
        fixed if fixed is not None else [secrets.randbelow(MAX_SEED+1),secrets.randbelow(MAX_SEED+1)])
    c.execute("INSERT INTO takes(pid,cut,job,status,snapshot,seed,editseed,created) VALUES(?,?,?,'queued',?,?,?,?)",
              (pid,cid,job,dump(snap),*seeds,time.time_ns()))


def enqueue(c,body,verified_configs):
    pid=project(c,body["pid"])
    if "edit_image" in body:
        snap, path = image_edit_plan(c,body)
        if verified_configs.get("_edit_image") != snap:
            raise ValueError("画像または設定が変わりました。再確認してください / Image or settings changed. Review again.")
        cid = body["ids"][0]
        snap["edit_digest"] = project_store.digest(path)
        if snap["config"]["profile"] == gpt_image.PROFILE:
            gpt_image.confirm([dict(project=pid, cut=cid, role=snap["still_role"], config=snap["config"],
                                    prompt=snap["f"]["image_prompt"], sources=[(snap["edit_source"],snap["edit_digest"])])],
                              body.get("gpt_confirm"))
        queue_take(c,pid,cid,uid(),snap)
        return 1
    still_size=motion.project(c,pid)[0].get("still_size")
    ids=list(dict.fromkeys(body["ids"]))
    count=int(body.get("count",1))
    if not ids or count not in (1,2,3,4,6,8):raise ValueError("シーンと候補数を指定 / Choose scenes and count")
    refs={r["name"]:r["blob"] for r in c.execute("SELECT * FROM refs WHERE pid=?",(pid,))}
    entries = comfy.anima.registry(anima_registry_path()) if comfy.ANIMA in verified_configs else {}
    fixed=body.get("fixed")
    if fixed is not None:
        if count!=1 or len(fixed)!=2 or any(type(x)!=int or x<0 or x>MAX_SEED for x in fixed):
            raise ValueError("Seed範囲または枚数を確認 / Invalid fixed seeds or count")
    starts = {}
    paid = []
    total = 0
    requests = list(image_requests(c,pid,ids,body))
    if not requests:
        raise ValueError("静止画生成の対象シーンがありません / No scenes require stills")
    if "_roles" in verified_configs and [(r[0],r[3],r[4]) for r in requests] != verified_configs["_roles"]:
        raise ValueError("画像の入力方式が変更されました / Frame settings changed; retry generation")
    for cid,row,f,role,from_start in requests:
        method=f["image_method"]
        if not f.get("image_prompt","").strip():raise ValueError(cid+" · Missing still prompt")
        assigned=json.loads(row["bindings"])
        names=assigned if assigned is not None else guess_bindings(f,refs)
        profile = renderer_for(f)
        config = render_config(c, profile, still_size)
        if verified_configs.get(profile) != config:
            raise ValueError("接続設定が変わりました。もう一度生成してください / Settings changed. Retry generation.")
        if profile == gpt_image.PROFILE and (fixed is not None or method not in ("direct","with_reference")):
            raise ValueError(cid+"：GPT ImageはSeed指定なしで直接生成・参照生成に対応します / Use direct or reference without a seed")
        if profile == comfy.ORIGINAL and (method != "direct" or f.get("reference_assets","").strip() or f.get("image_bindings","").strip() or f.get("image_edit_prompt","").strip()):
            raise ValueError(cid+"：初代Qwenは参照なしの直接生成です。編集で設定を確認 / Original Qwen requires direct text-to-image without references or an edit prompt")
        if profile == comfy.ANIMA:
            comfy.anima.validate_request(method, f, names)
        if f.get("image_controls","").strip():
            raise ValueError(cid+"：追加設定を確認。MVPは同梱ワークフローの設定で生成します / Review non-empty image_controls in editor")
        if method!="direct" and not from_start and (not names or any(n not in refs for n in names)):
            raise ValueError(cid+"：編集画面で参照画像を割り当ててください / Assign reference images in Edit")
        if method in TWO and not f.get("image_edit_prompt","").strip():
            raise ValueError(cid+"：編集用プロンプトが必要です / Missing edit prompt")
        if method!="direct" and f.get("image_bindings","").strip() and assigned is None and declared_slots(f,refs) is None:
            raise ValueError(cid+"：参照割り当てを編集画面で確認して保存 / Confirm declared slot order in Edit")
        slots=[] if method=="direct" else names
        nslots=len(slots)+(1 if method in TWO else 0)
        if nslots>10:raise ValueError(cid+"：参照は10枚まで / Maximum 10 input images")
        def check_slots(text,available):
            for n in re.findall(r"<image(\d+)>",text,re.I):
                if not 1<=int(n)<=available:raise ValueError(cid+"：参照番号が実入力を超えています / Check image slots")
        check_slots(f["image_prompt"],1 if from_start else len(slots) if method=="with_reference" else 0)
        if method in TWO: check_slots(f["image_edit_prompt"],nslots)
        snap={"f":f,"names":slots,"blobs":[refs[n] for n in slots],"config":config}
        key = (cid,role) if role=="end" else cid
        if role=="end":
            snap["still_role"]="end"
        if profile == comfy.QWEN21:
            enabled = qwen_enhancement(row, config)
            if "_qwen" in verified_configs and verified_configs["_qwen"].get(key) != enabled:
                raise ValueError("エンハンサー設定が変更済みです / Enhancer settings changed; retry generation")
            if enabled:
                snap["enhancer"] = enabled
        if profile == comfy.ANIMA:
            snap["anima"] = comfy.anima.effective(config, comfy.anima.scene_selection(row), method, entries)
            if "_anima" in verified_configs and verified_configs["_anima"].get(key) != snap["anima"]:
                raise ValueError("Animaの設定が変わりました。もう一度生成してください / Anima settings changed; retry generation")
        for index in range(count):
            job=uid()
            if role=="start":
                starts[cid,index]=job
            elif from_start:
                source=starts.get((cid,index)) or row["chosen"]
                if not starts.get((cid,index)):
                    chosen=c.execute("SELECT image,snapshot FROM takes WHERE pid=? AND cut=? AND job=? AND status IN ('done','imported')",
                                     (pid,cid,source)).fetchone()
                    if not chosen or not chosen["image"] or not external_media.candidate_path(DATA,"images",chosen["image"],chosen["snapshot"]).is_file():
                        raise ValueError(cid+"：利用できる開始画像を採用してください / Choose an available first frame")
                snap["start_source"]=source
            if profile == gpt_image.PROFILE:
                sources = (["paired" if starts.get((cid,index)) else source] if from_start else snap["blobs"])
                paid.append(dict(project=pid,cut=cid,role=role,config=config,prompt=f["image_prompt"],sources=sources))
            queue_take(c,pid,cid,job,snap,fixed)
            total+=1
    gpt_image.confirm(paid,body.get("gpt_confirm"))
    return total


def qwen_enhancement(row, config, update=None):
    selected = (update or {}).get("qwen_enhancer", prompt_enhancer.scene_value(row, "qwen_enhancer"))
    return prompt_enhancer.plan(prompt_enhancer.QWEN, selected or config.get("enhancer"))


def preflight(body):
    if "edit_image" in body:
        with db(read_only=True) as c:
            snap, _ = image_edit_plan(c,body)
        if snap["config"]["profile"] == gpt_image.PROFILE:
            if not gpt_image.registered():
                raise ValueError(gpt_image.MISSING)
        else:
            comfy.template_for(snap["config"])
        return {"_edit_image":snap}
    ids = body["ids"]
    update = body.get("scene_update")
    if not isinstance(ids, list) or not ids:
        raise ValueError("シーンを選択 / Select scenes")
    if update is not None and (not isinstance(update, dict) or ids != [update.get("cut")]):
        raise ValueError("編集と生成の対象が一致しません / Edit and render targets differ")
    if body.get("end_update") and (body.get("role")!="end" or ids!=[body["end_update"].get("cut")]):
        raise ValueError("終了画像の編集対象が変更されました / Last-frame edit target changed")
    configs = {}
    routes = {}
    active = {}
    qwen = {}
    entries = None
    with db() as c:
        pid = project(c, body["pid"])
        still_size = motion.project(c, pid)[0].get("still_size")
        roles = []
        for cid,row,f,role,from_start in image_requests(c,pid,dict.fromkeys(ids),body,update):
            roles.append((cid,role,from_start))
            key = (cid,role) if role=="end" else cid
            profile = renderer_for(f)
            if profile in (comfy.ANIMA,comfy.ORIGINAL,gpt_image.PROFILE):
                assigned=json.loads(row["bindings"])
                if assigned is None and f["image_method"]=="with_reference" and not from_start:
                    assigned=guess_bindings(f,[r[0] for r in c.execute("SELECT name FROM refs WHERE pid=?",(pid,))])
                issue=still_settings.incompatible(profile,f["image_method"],len(assigned or []))
                if issue:
                    raise ValueError(cid+" · "+role+" · "+issue)
            if profile not in configs:
                configs[profile] = render_config(c,profile,still_size)
            if profile == comfy.QWEN21:
                qwen[key] = qwen_enhancement(row, configs[profile], update)
            if profile == comfy.ANIMA:
                overrides = comfy.anima.scene_selection(row)
                if update and "anima" in update:
                    overrides = comfy.anima.selection(update["anima"])
                if entries is None:
                    entries = comfy.anima.registry(anima_registry_path())
                options = comfy.anima.effective(configs[profile], overrides, f["image_method"], entries)
                active[key] = options
                render_options = {key: value for key, value in options.items() if key != "enhancer"}
                routes[dump(render_options)] = render_options
    for profile,config in configs.items():
        if profile == gpt_image.PROFILE:
            if not gpt_image.registered():
                raise ValueError(gpt_image.MISSING)
        elif profile == comfy.ANIMA:
            enabled = next((opt["enhancer"] for opt in active.values() if opt.get("enhancer")), None)
            if enabled:
                prompt_enhancer.check_server(config["url"], enabled)
            for options in routes.values():
                comfy.active_anima_graph(config, "", 1, ["reference.png"] if "adapter" in options else [], "check", options)
        else:
            comfy.template_for(config)
            if profile == comfy.QWEN21 and any(qwen.values()):
                prompt_enhancer.check_server(config["url"], next(s for s in qwen.values() if s))
    if body.get("role","batch")=="batch" or any(role=="end" for _,role,_ in roles):
        configs["_roles"] = roles
    if qwen:
        configs["_qwen"] = qwen
    if active:
        configs["_anima"] = active
    return configs


def validate_end_settings(settings):
    if not isinstance(settings,dict) or settings.get("source") not in ("start","direct","with_reference"):
        raise ValueError("終了画像の方式を選択 / Select a last-frame method")
    if settings.get("profile") not in (*CONFIG_IDS,gpt_image.PROFILE,still_settings.AUTO) or not isinstance(settings.get("prompt"),str):
        raise ValueError("終了画像のモデル・プロンプトを確認 / Check last-frame settings")
    refs=settings.get("refs",[])
    if not isinstance(refs,list) or not all(isinstance(name,str) for name in refs):
        raise ValueError("Invalid reference list")
    if settings["source"]=="start" and settings["profile"] not in (comfy.QWEN21,gpt_image.PROFILE,still_settings.AUTO):
        raise ValueError("開始画像からの編集はQwen Image 2.1またはGPT Imageです / Use Qwen Image 2.1 or GPT Image for start-frame edits")
    if settings["source"]=="with_reference":
        if settings["profile"]==comfy.ORIGINAL:
            raise ValueError("初代Qwenは直接生成を選んでください / Original Qwen requires direct generation")
        if settings["profile"]==comfy.ANIMA and len(refs)>1:
            raise ValueError("Animaの参照画像は1枚です / Anima supports one reference")
    return {"source":settings["source"],"profile":settings["profile"],"prompt":settings["prompt"],"refs":refs}


def save_end_settings(c,pid,body):
    row=record(c,pid,body["cut"])
    if prompt_enhancer.scene_value(row,"end_settings")!=body.get("original"):
        raise ValueError("終了画像の設定が変更されています / Reopen last-frame settings")
    settings = validate_end_settings(body["settings"])
    c.execute("UPDATE cuts SET end_settings=? WHERE pid=? AND id=?",
              (dump(settings),pid,body["cut"]))


def save_scene(c,body):
    row=record(c,body["pid"],body["cut"])
    f=json.loads(row["fields"])
    # An open editor should not overwrite a later import from another tab.
    if body.get("original") != f:
        raise ValueError("内容が更新されています。再度編集を開いてください / Scene changed. Reopen editor.")
    if "qwen_enhancer" in body:
        prompt_enhancer.save_scene(c,body["pid"],body["cut"],"qwen_enhancer",prompt_enhancer.QWEN,
                                   body["qwen_enhancer"],body.get("original_qwen_enhancer"))
    if "anima" in body:
        if body.get("original_anima") != comfy.anima.scene_selection(row):
            raise ValueError("Anima設定が更新されています / Reopen the scene's Anima settings")
        c.execute("UPDATE cuts SET anima_settings=? WHERE pid=? AND id=?",
                  (dump(comfy.anima.selection(body["anima"])), body["pid"], body["cut"]))
    updated={**f,**{k:str(v) for k,v in body["fields"].items() if k in IMAGE_FIELDS}}
    merge(c,body["pid"],[updated],from_import=False)
    refs=body["refs"]
    if not isinstance(refs,list) or not all(isinstance(n,str) for n in refs):
        raise ValueError("Invalid reference list")
    c.execute("UPDATE cuts SET bindings=? WHERE pid=? AND id=?",(dump(refs),body["pid"],body["cut"]))


def render(row, server=None):
    snap=json.loads(row["snapshot"]); f=snap["f"]
    cloud = snap["config"].get("profile") == gpt_image.PROFILE
    config=snap["config"] if cloud else ({**snap["config"], "url":server} if server else
            project_store.runtime_config(snap["config"],snap["config"].get("profile",comfy.QWEN21)))
    server=config.get("url")
    is_anima = config.get("profile") == comfy.ANIMA
    template=None if is_anima or cloud else comfy.template_for(config)
    def submit(nodes,phase):
        diagnostics.record("event","image_phase",phase=phase)
        def mark(ticket):
            update_job("takes", row["job"], ticket=ticket, detail=phase+".submitted")
        return comfy.generate(server,nodes,mark,lambda stage: progress(phase+"."+stage))
    def progress(stage):
        diagnostics.record("event","image_progress",stage=stage)
        update_job("takes", row["job"], detail=stage)
    def upload(path):
        return comfy.upload(server,path,path.stem)
    input_paths=[DATA/"refs"/x for x in snap["blobs"]]
    if snap.get("edit_source"):
        with db(read_only=True) as c:
            path, _ = edit_input(c,row["pid"],row["cut"],snap["edit_source"])
        if project_store.digest(path) != snap["edit_digest"]:
            raise ValueError("予約後に修正元の画像が変わりました / Original image changed after queuing")
        input_paths=[path]
    elif snap.get("start_source"):
        with db(read_only=True) as c:
            source=c.execute("SELECT image,snapshot FROM takes WHERE job=? AND cut=? AND status IN ('done','imported')",
                             (snap["start_source"],row["cut"])).fetchone()
        if not source or not source["image"]:
            raise ValueError("元の開始画像が完成していません / The paired starting still did not finish")
        input_paths=[external_media.candidate_path(DATA,"images",source["image"],source["snapshot"])]
    method=f["image_method"]
    if cloud:
        def save_usage(usage):
            snap["gpt_usage"] = usage
            update_job("takes", row["job"], snapshot=dump(snap), detail="gpt.save")
        progress("gpt.generate")
        data = gpt_image.generate(DATA, config, f["image_prompt"], input_paths, save_usage)
        recipe = dict(cut_id=row["cut"], take_id=row["job"], image_profile=gpt_image.PROFILE,
                      image_method=method, image_prompt=f["image_prompt"], requested_size=config["still_size"],
                      models={"model":config["model"], "quality":config["quality"]},
                      references=list(zip(snap["names"],snap["blobs"])), gpt_usage=snap["gpt_usage"],
                      still_role=snap.get("still_role","start"), start_source=snap.get("start_source"))
        recipe.update({key:snap[key] for key in ("edit_source","edit_instruction") if key in snap})
        filename=row["job"]+".png"
        atomic_image(DATA/"images"/filename,png_with_recipe(data,recipe))
        return filename
    setting = snap.get("anima", {}).get("enhancer") if is_anima else snap.get("enhancer")
    def enhanced(field):
        text = f[field]
        if not setting:
            return text
        progress("enhance.prepare")
        addition = prompt_enhancer.generate_text(server, setting, text,
            lambda ticket: update_job("takes", row["job"], ticket=ticket, detail="enhance.submitted"),
            lambda stage: progress("enhance." + stage))
        result = prompt_enhancer.combine(text, addition)
        snap["edit_prompt_enhancement" if field == "image_edit_prompt" else "prompt_enhancement"] = result
        update_job("takes", row["job"], snapshot=dump(snap))
        return result["prompt"]
    text = enhanced("image_prompt")
    if method in TWO:
        # An edit-prompt change at the same base seed reuses the identical clean first pass.
        base=comfy.graph(template,text,row["seed"],[],True,"base")
        key=hashlib.sha256(dump([server,base]).encode()).hexdigest()
        path=DATA/"cache"/(key+".png")
        if not path.exists():
            base["14"]["inputs"]["filename_prefix"]="MV_Still_Studio/"+row["job"]+"_base"
            data=submit(base,"base")
            atomic_image(path,data)
        else:
            diagnostics.record("event","studio_base_cache_hit",key=key)
        progress("upload")
        inputs=[upload(path)]+[upload(p) for p in input_paths]
        nodes=comfy.graph(template,enhanced("image_edit_prompt"),row["editseed"],inputs,False,row["job"])
        if config.get("still_size") and config.get("profile") == comfy.QWEN21:
            comfy.match_edit_canvas(nodes, config["still_size"], input_paths)
    else:
        if input_paths:
            progress("upload")
        names = [upload(p) for p in input_paths]
        if is_anima:
            options = snap.get("anima", {})
            nodes = comfy.active_anima_graph(config, text, row["seed"], names, row["job"], options)
            if options.get("enhancer"):
                snap["prompt_enhancement"]["prompt"] = nodes["11" if names else "5"]["inputs"]["text"]
                update_job("takes", row["job"], snapshot=dump(snap))
        else:
            nodes=comfy.graph(template,text,row["seed"],names,not snap.get("edit_source"),row["job"])
            if snap.get("edit_source") and config.get("still_size"):
                comfy.match_edit_canvas(nodes,config["still_size"],[])
    data=submit(nodes,"edit" if method in TWO or snap.get("edit_source") else "draw")
    filename=row["job"]+".png"
    recipe = {
        "cut_id": row["cut"], "take_id": row["job"],
        "image_profile": config.get("profile", comfy.QWEN21), "image_method": method,
        "image_prompt": f["image_prompt"], "seed": row["seed"],
        "references": list(zip(snap["names"], snap["blobs"])),
        "models": ({k: nodes[node]["inputs"][k] for k,node in comfy.MODEL_KEYS.items()} if is_anima else
                   {k: template[node]["inputs"][k] for k,node in comfy.model_keys(template).items()}),
    }
    if is_anima:
        recipe["anima"] = snap.get("anima", {"adapter":"ref_adapter"} if names else {"lora":None})
        recipe["effective_prompt"] = nodes["11" if names else "5"]["inputs"]["text"]
        for node in nodes.values():
            if "lora_name" in node["inputs"]:
                recipe["models"]["lora_name"] = node["inputs"]["lora_name"]
    if method in TWO:
        recipe.update(image_edit_prompt=f["image_edit_prompt"], edit_seed=row["editseed"])
    recipe.update({key:snap[key] for key in ("enhancer","prompt_enhancement","edit_prompt_enhancement","still_role","start_source","edit_source","edit_instruction") if key in snap})
    if config.get("still_size"):
        recipe["requested_size"] = config["still_size"]
    atomic_image(DATA/"images"/filename,png_with_recipe(data, recipe))
    return filename


def png_with_recipe(data, recipe):
    if data[8:16] != b"\x00\x00\x00\x0dIHDR" or data[-12:] != b"\x00\x00\x00\x00IEND\xaeB\x60\x82":
        raise ValueError("不完全なPNGです / Incomplete PNG output")
    width, height = struct.unpack(">II", data[16:24])
    requested = recipe.get("requested_size")
    if requested and requested != [width, height]:
        raise ValueError(f"指定サイズと生成画像のサイズが異なります / Output size mismatch: "
                         f"{requested[0]}×{requested[1]} → {width}×{height}")
    payload = b"mv_still_studio\0\0\0\0\0" + dump(recipe).encode("utf-8")
    chunk = b"iTXt" + payload
    # Place metadata immediately after IHDR so readers can inspect it without decoding pixels.
    return data[:33] + struct.pack(">I",len(payload)) + chunk + struct.pack(">I",zlib.crc32(chunk)) + data[33:]


def atomic_image(path,data):
    temp=path.with_suffix(".part")
    temp.write_bytes(data)
    os.replace(temp,path)


def worker():
    video_api.worker(sys.modules[__name__])


def background(fn):
    """Bind a fixed project before a background export can observe any UI switches."""
    ctx=project_store.current();manager=project_store.MANAGER
    if manager:
        with manager.guard: ctx.leases+=1
    def run():
        try:
            with project_store.bind(ctx): fn()
        finally:
            if manager:
                with manager.guard: ctx.leases-=1
    threading.Thread(target=run,daemon=True).start()


def choose_take(c,pid,job,clear=False,role=None):
    tk=c.execute("SELECT cut FROM takes WHERE job=? AND pid=? AND status IN ('done','imported') AND image IS NOT NULL",
                 (job,pid)).fetchone()
    if not tk:
        raise ValueError("完成画像を選択 / Choose a finished image")
    if role=="end":
        if clear:
            c.execute("UPDATE cuts SET end_chosen=NULL WHERE pid=? AND id=? AND end_chosen=?",(pid,tk["cut"],job))
        else:
            c.execute("UPDATE cuts SET end_chosen=? WHERE pid=? AND id=?",(job,pid,tk["cut"]))
    elif role not in (None,"start"):
        raise ValueError("Invalid adoption role")
    elif clear:
        c.execute("UPDATE cuts SET chosen=NULL WHERE pid=? AND id=? AND chosen=?",(pid,tk["cut"],job))
    else:
        c.execute("UPDATE cuts SET chosen=?,t2v=0 WHERE pid=? AND id=?",(job,pid,tk["cut"]))


def choose_latest(c,pid,cutins=False,*,report=None):
    project(c,pid)
    rows = c.execute("""
        SELECT t.job,t.cut,t.image,t.snapshot,COALESCE(json_extract(t.snapshot,'$.still_role'),'start') AS role
            FROM takes t
            JOIN cuts s ON s.pid=t.pid AND s.id=t.cut
            WHERE t.pid=? AND s.archived=0 AND s.t2v=0
              AND (json_extract(s.fields,'$.cutin_ms') IS NOT NULL)=? AND t.image IS NOT NULL
              AND (t.status='done' OR (t.status='imported' AND (json_extract(t.snapshot,'$.external.path') IS NOT NULL
                   OR json_extract(t.snapshot,'$.cutin_input')=1)))
              AND ((role='start' AND s.chosen IS NULL AND t.job IS NOT s.end_chosen)
                OR (role='end' AND s.flf2v=1 AND s.end_chosen IS NULL AND t.job IS NOT s.chosen))
            ORDER BY t.n DESC
    """, (pid,int(cutins)))
    selected={}
    skipped=set()
    for r in rows:
        key=(r["cut"],r["role"])
        if key in selected:
            continue
        if external_media.candidate_path(DATA,"images",r["image"],r["snapshot"]).is_file():
            selected[key]=r["job"]
        else:
            skipped.add(key)
    for role,column in (("start","chosen"),("end","end_chosen")):
        c.executemany(f"UPDATE cuts SET {column}=? WHERE pid=? AND id=? AND {column} IS NULL",
                      ((job,pid,cut) for (cut,side),job in selected.items() if side==role))
    if report is not None:
        report.update(fallback=len(skipped & selected.keys()),unavailable=len(skipped - selected.keys()))
    return len({cut for cut,side in selected})


def export_project(c,pid):
    project(c,pid)
    default=still_settings.model(c)
    cut_plan.require_linked(c,pid)
    cfg = motion.project(c,pid)[0]
    rows=[]; extras=[]; files=[]; log=[]
    for cut in c.execute("""SELECT * FROM cuts WHERE pid=? AND archived=0 AND
                        (json_extract(fields,'$.cutin_ms') IS NULL OR json_extract(fields,'$.cutin_plan') IS NOT NULL)
                        ORDER BY ord,id""",(pid,)):
        f=still_settings.resolve(json.loads(cut["fields"]),default)
        is_insert="cutin_ms" in f
        if is_insert:
            for k in ("order","cutin_plan","cutin_draft","cutin_range"):
                f.pop(k,None)
            f["video_input_mode"]="i2v"
        f["selected_image"]=""
        reference = video_reference.settings(cut)
        f["video_msr_reference"] = reference["name"] if reference["enabled"] else ""
        if motion.text_input(cut):
            f["video_input_mode"]="t2v"
        elif motion.first_last(cut):
            end = prompt_enhancer.scene_value(cut, "end_settings") or {}
            method = end.get("source","start")
            f.update(video_input_mode="flf2v", end_image_method=method,
                     end_image_prompt=end.get("prompt",""),
                     end_image_profile=end_renderer(method, end.get("profile"), f.get("image_profile")),
                     end_reference_assets=dump(end.get("refs",[])) if method=="with_reference" else "",
                     selected_end_image="")
        if "lyric" in f:
            f["lyric"] = timeline.lyric_text(f["lyric"], f)
        reviewed_source=f.get("video_source_image")
        if reviewed_source:
            f["video_source_image"]=""
        for field in motion.adopted_image_fields(f):
            last=field=="selected_end_image"
            job=cut["end_chosen" if last else "chosen"]
            if not job or motion.text_input(cut):
                continue
            tk=c.execute("SELECT * FROM takes WHERE pid=? AND cut=? AND job=?",(pid,cut["id"],job)).fetchone()
            if not tk or not tk["image"]:
                raise ValueError("採用画像がありません / Missing chosen still: "+cut["id"])
            path=external_media.candidate_path(DATA,"images",tk["image"],tk["snapshot"])
            if not path.is_file():
                raise ValueError("採用画像がありません / Missing chosen still: "+cut["id"])
            suffix="_end_" if last else "_"
            out=f"stills/{cut['id']}{suffix}{job[:12]}.png"
            snap=json.loads(tk["snapshot"])
            files.append((path,out,bool(snap.get("external"))))
            f[field]=out
            if tk["elapsed_ms"] is not None:
                snap["elapsed_ms"] = tk["elapsed_ms"]
            if is_insert and "f" in snap:
                snap["f"]={k:v for k,v in snap["f"].items() if not k.startswith("cutin_")}
            log.append({**snap,"cut_id":cut["id"],field:out,"seed":tk["seed"],"edit_seed":tk["editseed"]})
            if last:
                continue
            if "f" in snap and not snap.get("edit_source"):
                for k in (*IMAGE_FIELDS,"shot_ja"):f[k]=snap["f"].get(k,"")
            if reviewed_source and reviewed_source in (out,snap.get("source")):
                f["video_source_image"]=out
        if cfg.get("cut_aspect_ratio"):
            f["aspect_ratio"] = cfg["cut_aspect_ratio"]
        (extras if is_insert else rows).append(still_settings.resolve(f,default))
    if not files and not any(f.get("video_input_mode")=="t2v" for f in rows+extras):
        raise ValueError("採用した画像がありません / No chosen stills")
    def csv_bytes(items):
        csvbuf=io.StringIO(newline="")
        fields=list(dict.fromkeys(k for f in items for k in f))
        writer=csv.DictWriter(csvbuf,fieldnames=fields);writer.writeheader();writer.writerows(items)
        return csvbuf.getvalue().encode("utf-8-sig")
    outbuf=io.BytesIO()
    with zipfile.ZipFile(outbuf,"w",compression=zipfile.ZIP_STORED) as z:
        z.writestr("cuts.csv",csv_bytes(rows))
        if extras:
            z.writestr("cutins.csv",csv_bytes(extras))
        cues=timeline.load(c,pid)[0]
        if cues:z.writestr("mv.srt",timeline.as_srt(cues))
        z.writestr("choices.json",json.dumps(log,ensure_ascii=False,indent=2))
        images=[]
        for path,name,imported in files:
            if imported:
                data=external_media.png_bytes(path)
                z.writestr(name,data)
                digest=hashlib.sha256(data).hexdigest()
            else:
                z.write(path,name)
                digest=project_store.digest(path)
            images.append({"path":name,"sha256":digest})
        ctx=project_store.current()
        if ctx and ctx.id:
            import video_models
            revision=c.execute("SELECT revision FROM project_meta WHERE id=1").fetchone()[0]
            manifest={"format":"mv-studio-handoff","version":1,"project_id":ctx.id,"project_name":ctx.name,
                      "exchange_id":uid(),"project_revision":revision,"created_at":project_store.now(),
                      "images":images,
                      "canvas":{"aspect_ratio":cfg.get("cut_aspect_ratio"), "still_size":cfg.get("still_size"),
                                "video_size":list(video_format.project_size(cfg))},
                      "image_generation":{"default_model":default},
                      "video_generation":video_models.handoff(c,pid,cfg)}
            z.writestr("project_context.json",json.dumps(manifest,ensure_ascii=False,indent=2))
    return outbuf.getvalue()


class Handler(BaseHTTPRequestHandler):
    def log_message(self,fmt,*args):
        if getattr(self,"path","").startswith("/api/state"):return
        super().log_message(fmt,*args)

    def write_client(self,write,*args):
        """Only handle disconnects at the socket. File reads must still report errors."""
        try:
            write(*args)
            return True
        except (ConnectionAbortedError,ConnectionResetError,BrokenPipeError):
            self.close_connection=True
            return False

    def send_bytes(self,data,ctype,status=200,extra=()):
        self.send_response(status)
        self.send_header("Content-Type",ctype)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Cache-Control","private, max-age=86400" if status==200 and self.path.startswith(("/img/","/thumb/")) else "no-store")
        for k,v in extra:self.send_header(k,v)
        if self.write_client(self.end_headers):
            self.write_client(self.wfile.write,data)

    def answer(self,value,status=200):
        self.send_bytes(dump(value).encode(),"application/json; charset=utf-8",status)

    def local(self):
        host=self.headers.get("Host","").split(":")[0]
        origin=self.headers.get("Origin")
        return host in ("127.0.0.1","localhost") and (not origin or urllib.parse.urlsplit(origin).netloc==self.headers.get("Host"))

    def do_GET(self):
        manager=project_store.MANAGER
        if self.path=="/api/environment":
            if not self.local(): return self.answer({"error":"Local host required"},403)
            import environment_check
            with manager.guard:
                urls=environment_check.default_urls(manager.runtime)
                launch_urls = list(manager.runtime.get("comfy_launchers", {}))
            return self.answer({"urls":urls,"launcher_urls":launch_urls,"local_launch":os.name=="nt"})
        if self.path=="/api/app/status":
            if not self.local(): return self.answer({"error":"Local host required"},403)
            return self.answer({"stopping":bool(manager and manager.stopping)})
        if self.path=="/api/app/shutdown-options" and manager:
            if not self.local(): return self.answer({"error":"Local host required"},403)
            try:
                return self.answer({"endpoints":gpu.exit_options(manager)})
            except (ValueError, OSError, sqlite3.Error) as exc:
                return self.answer({"error":str(exc)},400)
        if not manager: return self.get_bound()
        q=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        pid=q.get("pid",[self.headers.get("X-MV-Project","")])[0]
        if urllib.parse.urlsplit(self.path).path=="/api/state" and pid not in manager.opened: pid=manager.active
        try:
            with manager.use(pid): return self.get_bound()
        except (ValueError,OSError,sqlite3.Error) as e: return self.answer({"error":str(e)},400)

    def media_path(self,folder,filename):
        target=DATA/folder/filename
        if target.is_file(): return target
        table,column=("takes","snapshot") if folder=="images" else ("clips","snap")
        with db() as c:
            row=c.execute(f"SELECT {column} FROM {table} WHERE job=? AND status IN ('done','imported')",(Path(filename).stem,)).fetchone()
        return external_media.candidate_path(DATA,folder,filename,row[0]) if row else target

    def get_bound(self):
        if not self.local():return self.answer({"error":"Local host required"},403)
        u=urllib.parse.urlsplit(self.path); q=urllib.parse.parse_qs(u.query); path=u.path
        try:
            if path=="/MODEL_INVENTORY.md":
                root = APP.parent.parent if APP.parent.name == "src" else APP.parent
                guide = root / "docs/user-manual/MODEL_INVENTORY.md"
                return self.send_bytes(guide.read_bytes(), "text/markdown; charset=utf-8",
                                       extra=[("Content-Disposition", 'attachment; filename="MODEL_INVENTORY.md"')])
            if path=='/api/projects/cover':
                import project_home
                return self.send_bytes(project_home.cover(project_store.MANAGER,q.get('key',[''])[0]),'image/jpeg')
            if path in ("/face-repair.js","/slow-motion.js"):
                return self.send_bytes((APP/"static"/path.lstrip("/")).read_bytes(),"application/javascript; charset=utf-8")
            if path=="/scene-vignette.png":
                return self.send_bytes((APP/"static/scene-vignette.png").read_bytes(),"image/png")
            if path in ("/edit-boundary.js", "/edit-manual.js", "/edit.js", "/gpt-image.js", "/boundary-timing.js", "/motion.js", "/workflows.js", "/postprocess.js", "/preview-model.js", "/preview.js", "/workflow-guide.js", "/workspace.js", "/projects.js", "/exports.js", "/preview-expanded.js", "/diagnostics.js", "/environment.js", "/scene-temperature.js", "/retro-gl.js", "/retro.js", "/scene-color.js", "/clip-effects.js"):
                return self.send_bytes((APP/"static"/path.lstrip("/")).read_bytes(),"application/javascript; charset=utf-8")
            if path=="/api/diagnostics":
                job=q.get("job",[""])[0]
                available=diagnostics.websocket_client_available()
                if project_store.MANAGER and not project_store.current().id:
                    return self.answer({"records":[],"websocket_client":available})
                records=diagnostic_api.summaries(DATA/"jobs",job)
                return self.answer({"records":records if job else [diagnostic_api.compact(r) for r in records],
                                    "websocket_client":available})
            if path=="/api/diagnostics/file":
                target=diagnostic_api.file(q.get("name",[""])[0])
                kind="application/zip" if target.suffix==".zip" else "text/csv; charset=utf-8"
                return video_api.file_response(self,target,True,target.name,content_type=kind)
            if path=="/api/boundary-audio":
                with db(read_only=True) as c:
                    owner=project(c,q.get("pid",[""])[0])
                    wav=motion.boundary_timing.audio_excerpt(c,owner,DATA,{k:v[0] for k,v in q.items()})
                return self.send_bytes(wav,"audio/wav")
            if path=="/api/preview-audio":
                with db() as c:
                    _,audio,_=video_format.read_project(c,project(c,q.get("pid",[""])[0]))
                    if "edit" in q:
                        import edit_store
                        saved=edit_store.load(c)
                        audio=Path(saved.edit.master).name if saved else audio
                if not audio or q.get("key",[""])[0]!=audio or Path(audio).name!=audio:
                    raise ValueError("原曲を再読み込みしてください / Refresh the audio master")
                if "wave" in q:
                    return self.answer(media.preview_waveform(DATA/"audio"/audio))
                return video_api.file_response(self,DATA/"audio"/audio,content_type="audio/wav")
            if path=="/api/reference-image":
                with db() as c:
                    owner=project(c,q.get("pid",[""])[0])
                    row=c.execute("SELECT blob FROM refs WHERE pid=? AND name=?",(owner,q.get("name",[""])[0])).fetchone()
                if not row:raise ValueError("参照画像がありません / Reference image missing")
                filename=Path(row[0]).name
                kind={'.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp'}.get(Path(filename).suffix,'image/png')
                return self.send_bytes((DATA/"refs"/filename).read_bytes(),kind)
            handle=re.fullmatch(r"/clip-handles/([0-9a-f]{32})/(before|after)\.mp4",path)
            if handle:
                job,side=handle.groups()
                return video_api.file_response(self,media.handle_path(DATA/"videos"/(job+".mp4"),side))
            if re.fullmatch(r"/(videos|exports|upscaled)/[0-9a-f]{32}\.mp4",path):
                name=None
                if path.startswith("/upscaled/") and "download" in q:
                    with db() as c:
                        row=c.execute("SELECT source_name,snap FROM post_jobs WHERE kind='file' AND job=?",(Path(path).stem,)).fetchone()
                        if row:
                            name=Path(row[0]).stem+"_"+json.loads(row[1]).get("model","upscaled")+".mp4"
                target=DATA/path.lstrip("/")
                if path.startswith("/exports/") and project_store.MANAGER:
                    with db() as c:
                        row=c.execute("SELECT mode FROM exports WHERE job=?",(Path(path).stem,)).fetchone()
                    if row: target=project_store.current().paths.resolve("exports", "final" if row[0]=="final" else "previews",Path(path).name)
                if path.startswith("/videos/"):
                    target=self.media_path("videos",Path(path).name)
                    return video_api.file_response(self,target,"download" in q,target.name,content_type="video/webm" if target.suffix.lower()==".webm" else "video/mp4")
                return video_api.file_response(self,target,"download" in q,name)
            clip_thumb=re.fullmatch(r"/thumb/(videos|upscaled)/([a-f0-9]{32})\.jpg",path)
            if clip_thumb:
                folder,job=clip_thumb.groups()
                filename=job+".mp4"
                original=self.media_path(folder,filename) if folder=="videos" else DATA/folder/filename
                return self.send_bytes(media.first_frame_thumbnail(original),"image/jpeg")
            if re.fullmatch(r"/thumb/[a-f0-9]{32}\.png",path):
                filename=path.split("/")[-1]
                original=self.media_path("images",filename)
                mime=mimetypes.guess_type(original.name)[0] or "image/png"
                thumb=DATA/"thumbs"/(filename+".jpg")
                if not thumb.exists():
                    if project_store.current() and project_store.current().readonly:
                        return self.send_bytes(original.read_bytes(),mime)
                    try:
                        from PIL import Image, ImageOps
                        with Image.open(original) as raw:
                            image=ImageOps.exif_transpose(raw)
                            image.thumbnail((400,240))
                            buffer=io.BytesIO()
                            image.convert("RGB").save(buffer,"JPEG",quality=84)
                        temporary=thumb.with_name(uid()+".tmp")
                        temporary.write_bytes(buffer.getvalue())
                        os.replace(temporary,thumb)
                    except (ImportError,OSError):
                        return self.send_bytes(original.read_bytes(),mime)
                return self.send_bytes(thumb.read_bytes(),"image/jpeg")
            if path == "/":
                page = (APP / "static/index.html").read_bytes().replace(b"{{STUDIO_VERSION}}", APP_VERSION.encode("ascii"))
                return self.send_bytes(page, "text/html; charset=utf-8")
            if path == "/favicon.ico":
                self.send_response(204)
                self.write_client(self.end_headers)
                return
            if path in ("/style.css","/ui.js"):
                name,kind={"/style.css":("style.css","text/css"),"/ui.js":("ui.js","application/javascript")}[path]
                return self.send_bytes((APP/"static"/name).read_bytes(),kind+"; charset=utf-8")
            if re.fullmatch(r"/img/[a-f0-9]{32}\.png",path):
                original=self.media_path("images",Path(path).name)
                return self.send_bytes(original.read_bytes(),mimetypes.guess_type(original.name)[0] or "image/png")
            with db(read_only=True) as c:
                if path=="/api/state":res=state(c,project_store.current().id if project_store.MANAGER else q.get("pid",[""])[0])
                elif path=="/api/take":
                    r=c.execute("SELECT snapshot,ticket FROM takes WHERE job=?",(q["job"][0],)).fetchone()
                    if not r:raise ValueError("Unknown take")
                    res={**json.loads(r["snapshot"]),"ticket":r["ticket"]}
                elif path=="/export":
                    data=export_project(c,q["pid"][0])
                    if project_store.MANAGER:
                        project_store.preserve_input("MV_stills.zip",data,"handoff/outgoing")
                    return self.send_bytes(data,"application/zip",extra=[("Content-Disposition",'attachment; filename="MV_stills.zip"')])
                else:return self.answer({"error":"Not found"},404)
            self.answer(res)
        except (KeyError,ValueError,OSError) as e:self.answer({"error":str(e)},400)

    def do_POST(self):
        manager=project_store.MANAGER
        if not manager: return self.post_bound()
        if not self.local() or self.headers.get("X-Still-Studio")!="1": return self.answer({"error":"Local app required"},403)
        try:
            if self.path=="/api/gpt-key":
                length=int(self.headers.get("Content-Length","0"))
                if not 0 < length <= 2048 or self.headers.get("Origin") != "http://"+self.headers.get("Host"):
                    return self.answer({"error":"Local origin required"},403)
                try:
                    entry=json.loads(self.rfile.read(length))
                    if entry.get("action") not in ("save","remove"):
                        raise ValueError
                    gpt_image.vault(entry["action"],entry.get("key",""))
                except (ValueError, TypeError, AttributeError, OSError):
                    return self.answer({"error":"APIキーとWindows資格情報を確認 / Check the API key and Windows Credential Manager"},400)
                return self.answer({"ok":True})
            if self.path=="/api/app/shutdown":
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=64*1024: raise ValueError("Invalid shutdown request")
                body=json.loads(self.rfile.read(length))
                if not isinstance(body,dict) or body.get("confirm") is not True:
                    raise ValueError("終了を確認してください / Confirm shutdown")
                urls = body.get("release_urls", [])
                if not isinstance(urls, list) or not all(isinstance(url, str) for url in urls):
                    raise ValueError("VRAMを解放する接続先を確認してください / Invalid release endpoints")
                manager.prepare_shutdown(urls)
                try:
                    self.answer({"ok":True,"stopping":True})
                    self.write_client(self.wfile.flush)
                finally:
                    # shutdown must run outside serve_forever's thread, after the reply.
                    threading.Thread(target=self.server.shutdown,daemon=True).start()
                return
            with manager.operation(): return self.project_post()
        except (KeyError,ValueError,OSError,sqlite3.Error,RuntimeError) as e:
            return self.answer({"error":str(e)},400)

    def project_post(self):
        manager=project_store.MANAGER
        u=urllib.parse.urlsplit(self.path);q=urllib.parse.parse_qs(u.query)
        try:
            length=int(self.headers.get("Content-Length","0"))
            if u.path=="/api/video-presets":
                import video_presets
                if not 0<length<=16384: raise ValueError("Invalid preset request")
                return self.answer(video_presets.library(manager.root,json.loads(self.rfile.read(length))))
            if u.path.startswith("/api/environment/launcher/"):
                import comfy_launcher
                if os.name!="nt" or not 0<length<=4096: raise ValueError("Invalid Windows launcher request")
                body=json.loads(self.rfile.read(length))
                if not isinstance(body,dict): raise ValueError("Invalid launcher request")
                url=comfy_launcher.endpoint(body.get("url"))
                action=u.path.rsplit("/",1)[-1]
                launchers=manager.comfy_launchers
                if action=="register":
                    path=project_api.pick_local("comfy-batch", "en" if body.get("language")=="en" else "ja")
                    if path: launchers.register(url,path)
                elif action=="start": return self.answer(launchers.start(url))
                elif action=="stop": return self.answer(launchers.stop(url))
                elif action!="status": raise ValueError("Unknown launcher action")
                return self.answer(launchers.state(url))
            if u.path in ("/api/environment/default", "/api/environment/inherit"):
                if not 0<length<=16384: raise ValueError("Invalid default server request")
                body=json.loads(self.rfile.read(length))
                if not isinstance(body,dict): raise ValueError("Invalid default server request")
                if u.path.endswith("/default"):
                    project_store.set_endpoint("default",body.get("url"))
                else:
                    key=body.get("key")
                    if key not in (*CONFIG_IDS, "video"): raise ValueError("Unknown generation endpoint")
                    project_store.set_endpoint(key,"")
                return self.answer({"ok":True})
            if u.path=="/api/environment/check":
                if not 0<length<=16384: raise ValueError("Invalid environment check request")
                import environment_check
                body=json.loads(self.rfile.read(length))
                if not isinstance(body,dict): raise ValueError("Invalid environment check request")
                with manager.guard:
                    runtime=json.loads(json.dumps(manager.runtime))
                return self.answer(environment_check.check(runtime,body.get("urls")))
            if u.path.startswith("/api/projects/") or u.path=="/api/project":
                if not 0<=length<=2*1024*1024: raise ValueError("Request too large")
                body=json.loads(self.rfile.read(length))
                operation="create" if u.path=="/api/project" else u.path.rsplit("/",1)[-1]
                return self.answer(project_api.post(sys.modules[__name__],operation,body))
            pid=q.get("pid",[self.headers.get("X-MV-Project","")])[0]
            if self.headers.get("Content-Type","").startswith("application/json"):
                if not 0<=length<=100*1024*1024: raise ValueError("Request too large")
                raw=self.rfile.read(length);body=json.loads(raw)
                pid=body.get("pid",pid)
                self.rfile=io.BytesIO(raw)
            read_ops={"edit-plan","gpt-status","clip","post-info","file-post-state","file-post-inspect","ltx-models","cleanup-plan","msr-status","vocal-status","anima-files"}
            write=u.path.rsplit("/",1)[-1] not in read_ops
            with manager.use(pid,write): return self.post_bound()
        except (KeyError,ValueError,OSError,sqlite3.Error,RuntimeError) as e: return self.answer({"error":str(e)},400)

    def post_bound(self):
        if not self.local() or self.headers.get("X-Still-Studio")!="1":return self.answer({"error":"Local app required"},403)
        try:
            u=urllib.parse.urlsplit(self.path); length=int(self.headers.get("Content-Length","0"))
            if u.path=="/api/motion/file-post-upload":
                return self.answer(video_api.upload_video(sys.modules[__name__],self,u.query,length))
            limit = 512 if u.path in ("/api/motion/audio","/api/motion/bundle") else 100
            if not 0<=length<=limit*1024*1024:raise ValueError(f"File too large / {limit} MB")
            raw=self.rfile.read(length)
            if u.path=="/api/motion/scene-wavs":
                return video_api.scene_audio_download(sys.modules[__name__],self,raw)
            if u.path.startswith("/api/motion/"):
                return self.answer(video_api.post(sys.modules[__name__],self,u.path,u.query,raw))
            if u.path=="/api/ref":
                p=urllib.parse.parse_qs(u.query)
                with db() as c:asset(c,project(c,p["pid"][0]),p["name"][0],raw)
                project_store.preserve_input(p["name"][0],raw,"inputs/references")
                return self.answer({"ok":True})
            body=json.loads(raw); res={}
            if u.path=="/api/gpt-status":
                with db(read_only=True) as c:
                    pid=body.get("pid","")
                    usage=gpt_image.totals(c,pid)
                    size=motion.project(c,pid)[0].get("still_size") if pid else None
                try:
                    native=gpt_image.api_size(size or gpt_image.DEFAULT_SIZE)
                except ValueError:
                    native=None
                return self.answer(dict(registered=gpt_image.registered(),usage=usage,size=native))
            if u.path in ("/api/anima-files", "/api/anima-library"):
                with db(read_only=True) as c:
                    url = render_config(c, comfy.ANIMA)["url"]
                if u.path.endswith("-files"):
                    return self.answer({"files":comfy.model_choices(url, "LoraLoaderModelOnly", "lora_name"), "url":url})
                if not body.get("delete"):
                    item = comfy.anima.preset(body.get("preset"))
                    if item["file"] != (body.get("original") or {}).get("file") and item["file"] not in comfy.model_choices(url, "LoraLoaderModelOnly", "lora_name"):
                        raise ValueError("この接続先にLoRAがありません / LoRA file missing on this server")
                return self.answer(comfy.anima.update_registry(anima_registry_path(), body))
            if u.path=="/api/diagnostics/export":
                return self.answer(diagnostic_api.export(DATA/"jobs",body.get("format"),body.get("job","")))
            if u.path.startswith("/api/workflow/"):
                return self.answer(workflow_api.post(sys.modules[__name__], u.path, body))
            if u.path=="/api/connect":
                profile=body.get("profile",comfy.QWEN21)
                if profile not in CONFIG_IDS:raise ValueError("Unknown renderer")
                with db() as c:
                    original = render_config(c, profile)
                conf = json.loads(dump(original))
                for key in comfy.default_config(profile):
                    if key != "profile" and key in body:
                        conf[key] = str(body[key]).strip()
                # Legacy clients can still change model names without losing the imported sampler settings.
                for key, node in comfy.model_keys(comfy.TEMPLATES[profile]).items():
                    if key in body and conf.get("workflow_settings"):
                        conf["workflow_settings"]["values"][node + "." + key] = conf[key]
                conf["profile"]=profile
                conf["url"]=project_store.requested_endpoint(body.get("url",original["url"]))
                comfy.template_for(conf)
                with db() as c:
                    if render_config(c, profile) != original:
                        raise ValueError("設定が更新済みです / Settings changed; reopen the dialog")
                    if "url" in body:
                        project_store.set_endpoint(profile,body["url"],verified_url=conf["url"])
                    stored={k:v for k,v in conf.items() if k!="url"} if project_store.MANAGER else conf
                    c.execute("UPDATE settings SET config=? WHERE id=?",(dump(stored),CONFIG_IDS[profile]))
                return self.answer({"ok":True})
            if u.path=="/api/generate":
                # Reject an offline or mismatched server before creating an entire batch of failed takes.
                verified_configs = preflight(body)
            remember=u.path in ("/api/image-default","/api/gpt-settings","/api/qwen-enhancer","/api/anima-defaults")
            with db() as c:
                if remember:
                    before=still_settings.preferences(c)
                if u.path=="/api/project":
                    pid=uid();name=body["name"].strip()
                    if not name:raise ValueError("プロジェクト名 / Project name")
                    c.execute("INSERT INTO projects VALUES(?,?)",(pid,name))
                    if body.get("raw"):merge(c,pid,parse_input(body["raw"]))
                    res={"pid":pid}
                elif u.path=="/api/import":
                    rows=parse_input(body["raw"]);merge(c,project(c,body["pid"]),rows);res={"count":len(rows),"ids":[r["cut_id"] for r in rows]}
                    project_store.preserve_input(body.get("filename","cuts.csv"),body["raw"].encode("utf-8"),"handoff/incoming")
                elif u.path=="/api/still-size":
                    pid=project(c,body["pid"])
                    cfg,audio,name=motion.project(c,pid)
                    size=body["size"]
                    if size is not None:
                        comfy.validate_still_size(size)
                    if cfg.get("still_size") != body["original"]:
                        raise ValueError("サイズが変更されています。設定を開き直してください / Size changed. Reopen settings.")
                    cfg.update(still_size=size, still_size_manual=True)
                    motion.store_project(c,pid,cfg,audio,name)
                elif u.path=="/api/image-default":
                    pid=project(c,body["pid"])
                    if body.get("original")!=before["default_model"]:
                        raise ValueError("画像設定を開き直してください / Reopen image settings")
                    still_settings.apply(c,still_settings.validate({"default_model":body["model"]}))
                    res={"warnings":still_warnings(c,pid)}
                elif u.path=="/api/gpt-settings":
                    pid=project(c,body["pid"])
                    if body.get("original")!=gpt_image.preset(c) or body.get("preset") not in gpt_image.PRESETS:
                        raise ValueError("画像設定を開き直してください / Reopen image settings")
                    for cid in dict.fromkeys(body.get("ids",[])):
                        row=record(c,pid,cid)
                        if motion.text_input(row):
                            continue
                        fields=json.loads(row["fields"])
                        if fields["image_method"] not in ("direct","with_reference"):
                            raise ValueError(cid+"：2段階編集のため、先に個別に方式を変更してください / Change the two-stage method in Edit first")
                        fields["image_profile"]=gpt_image.PROFILE
                        c.execute("UPDATE cuts SET fields=? WHERE pid=? AND id=?",(dump(fields),pid,cid))
                        if motion.first_last(row):
                            end=prompt_enhancer.scene_value(row,"end_settings") or {}
                            end["profile"]=gpt_image.PROFILE
                            c.execute("UPDATE cuts SET end_settings=? WHERE pid=? AND id=?",(dump(end),pid,cid))
                    c.execute("INSERT OR REPLACE INTO settings(id,config) VALUES(?,?)",
                              (gpt_image.SETTING,dump({"preset":body["preset"]})))
                    res={"ok":True}
                elif u.path=="/api/qwen-enhancer":
                    project(c,body["pid"])
                    key = CONFIG_IDS[comfy.QWEN21]
                    config = json.loads(c.execute("SELECT config FROM settings WHERE id=?", (key,)).fetchone()[0])
                    if config.get("enhancer") != body.get("original"):
                        raise ValueError("作品設定が更新されています / Reopen the project settings")
                    config["enhancer"] = prompt_enhancer.selection(prompt_enhancer.QWEN, body["selection"])
                    c.execute("UPDATE settings SET config=? WHERE id=?", (dump(config), key))
                elif u.path=="/api/anima-defaults":
                    project(c,body["pid"])
                    key = CONFIG_IDS[comfy.ANIMA]
                    config = json.loads(c.execute("SELECT config FROM settings WHERE id=?", (key,)).fetchone()[0])
                    if config.get("anima_defaults", {}) != body.get("original"):
                        raise ValueError("作品設定が更新されています / Reopen the project settings")
                    config["anima_defaults"] = comfy.anima.selection(body["selection"])
                    c.execute("UPDATE settings SET config=? WHERE id=?", (dump(config), key))
                elif u.path=="/api/scene":save_scene(c,body)
                elif u.path=="/api/end-settings":save_end_settings(c,body["pid"],body)
                elif u.path=="/api/generate":
                    if body.get("scene_update"):
                        save_scene(c,{**body["scene_update"],"pid":body["pid"]})
                    if body.get("end_update"):
                        save_end_settings(c,body["pid"],body["end_update"])
                    res={"count":enqueue(c,body,verified_configs)}
                elif u.path=="/api/choose-latest":
                    res={}
                    res["count"]=choose_latest(c,body["pid"],body.get("cutins") is True,report=res)
                elif u.path=="/api/choose":
                    choose_take(c,body["pid"],body["job"],body.get("clear",False),body.get("role"))
                elif u.path=="/api/stop":
                    c.execute("UPDATE post_jobs SET status='cancelled' WHERE pid=? AND status='queued'",(body["pid"],))
                    c.execute("UPDATE clips SET status='cancelled' WHERE pid=? AND status='queued'",(body["pid"],))
                    c.execute("UPDATE takes SET status='cancelled' WHERE pid=? AND status='queued'",(body["pid"],))
                else:raise ValueError("Unknown API")
                if remember:
                    changes={k:v for k,v in still_settings.preferences(c).items() if v!=before[k]}
            if remember:
                project_store.remember_defaults("image_defaults",changes)
            EVENT.set();self.answer(res)
        except gpt_image.Quote as e:
            self.answer({"gpt_quote":e.args[0]})
        except (KeyError,ValueError,OSError,RuntimeError,TypeError,csv.Error,sqlite3.Error) as e:self.answer({"error":str(e)},400)
        except Exception:
            traceback.print_exc();self.answer({"error":"Internal error: see terminal / 端末を確認"},500)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--version", action="version", version=f"MV Still Studio {APP_VERSION}")
    parser.add_argument("--port",type=int,default=8196)
    parser.add_argument("--app-data","--data",dest="data",type=Path,default=DATA);parser.add_argument("--no-browser",action="store_true")
    parser.add_argument("--project",help="Open a portable .mvproj file at startup")
    args=parser.parse_args();app_data=args.data.resolve()
    DATA=project_store.BoundPaths()
    project_store.MANAGER=project_store.Manager(app_data,init,APP.parents[1]/"MV_Studio_Codex")
    if args.project: project_store.MANAGER.open(args.project)
    server=ThreadingHTTPServer(("127.0.0.1",args.port),Handler)
    threading.Thread(target=worker,daemon=True).start()
    url=f"http://127.0.0.1:{server.server_port}"
    print(f"MV Still Studio {APP_VERSION}  {url}", flush=True)
    if not args.no_browser:webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:
        server.server_close();project_store.MANAGER.shutdown()
