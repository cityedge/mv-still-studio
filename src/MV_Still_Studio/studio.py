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
import mimetypes
import external_media
import media
import time
import motion
import video_reference
import ltx
import timeline
import video_api
import workflow_api
import project_store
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
CONFIG_IDS = {comfy.QWEN21: 1, comfy.ORIGINAL: 2, comfy.HIDREAM: 3, comfy.ANIMA: 4}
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
def db(*, read_only=False, timeout=25):
    ctx=project_store.current()
    readonly=read_only or bool(ctx and ctx.readonly)
    path=DATA/"studio.sqlite"
    c = sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=timeout) if readonly else sqlite3.connect(path,timeout=timeout)
    c.row_factory = sqlite3.Row
    try:
        # Serialize reads that may be followed by writes, avoiding lost partial imports.
        c.execute("BEGIN" if readonly else "BEGIN IMMEDIATE")
        yield c
        if ctx and ctx.id and c.total_changes and c.execute("SELECT 1 FROM sqlite_master WHERE name='project_meta'").fetchone():
            c.execute("UPDATE project_meta SET revision=revision+1,updated_at=? WHERE id=1",(project_store.now(),))
        c.commit()
    except BaseException:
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
        c.executescript("""
          CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,name TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS cuts(pid TEXT,id TEXT,ord INTEGER,fields TEXT,bindings TEXT,chosen TEXT,PRIMARY KEY(pid,id));
          CREATE TABLE IF NOT EXISTS refs(pid TEXT,name TEXT,blob TEXT,PRIMARY KEY(pid,name));
          CREATE TABLE IF NOT EXISTS takes(n INTEGER PRIMARY KEY AUTOINCREMENT,pid TEXT,cut TEXT,job TEXT UNIQUE,status TEXT,
            snapshot TEXT,seed INTEGER,editseed INTEGER,image TEXT,detail TEXT DEFAULT '',ticket TEXT DEFAULT '');
          CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY,config TEXT);
          CREATE TABLE IF NOT EXISTS setting_forms(id TEXT PRIMARY KEY,contract TEXT NOT NULL);
        """)
        c.execute("BEGIN IMMEDIATE")
        if "anima_settings" not in {r["name"] for r in c.execute("PRAGMA table_info(cuts)")}:
            c.execute("ALTER TABLE cuts ADD COLUMN anima_settings TEXT DEFAULT '{}'")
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
    if profile not in CONFIG_IDS:
        raise ValueError("生成先を選択してください / Choose a supported renderer: " + profile)
    return profile


def render_config(c, profile, still_size=None):
    saved = c.execute("SELECT config FROM settings WHERE id=?", (CONFIG_IDS[profile],)).fetchone()
    cfg = project_store.runtime_config({**comfy.default_config(profile), **json.loads(saved[0]), "profile":profile},profile)
    if still_size:
        cfg["still_size"] = still_size
    return cfg


def parse_input(raw):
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


def merge(c,pid,rows,*,from_import=True,initialize_canvas=True,preview=False):
    default_model = None
    if from_import and initialize_canvas:
        motion.import_canvas(c, pid, rows)
    nextord=c.execute("SELECT coalesce(max(ord),0)+1 FROM cuts WHERE pid=?",(pid,)).fetchone()[0]
    active_timeline={x["id"]:x for x in timeline.load(c,pid)[0]}
    # A cue created from SRT has no input-mode decision yet. A later import
    # must respect both previous cut sheets and a mode chosen on the board.
    initial_cues = set()
    if from_import and active_timeline and any(r.get("video_input_mode")=="t2v" for r in rows):
        initial_cues = active_timeline.keys() - timeline.production_scene_ids(c,pid)
    for row in rows:
        cid=row["cut_id"]
        old=c.execute("SELECT * FROM cuts WHERE pid=? AND id=?",(pid,cid)).fetchone()
        f=json.loads(old["fields"]) if old else {"image_method":"direct","image_profile":"qwen21-comfy"}
        invalidates = any(k in row and f.get(k)!=row[k] for k in ("reference_assets","image_bindings","image_method"))
        video_changed = any(k in row and f.get(k, "") != row[k] for k in
                            ("video_direction_ja", "video_prompt", "video_profile", "video_controls"))
        if active_timeline and not old:
            raise ValueError(cid+"：まずSRTにシーンを追加 / Add the scene via SRT first")
        f.pop("video_msr_reference",None)
        f.update({k:v for k,v in row.items() if k not in ("aspect_ratio","video_input_mode","video_msr_reference")})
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
        t2v = initial_t2v if not old or cid in initial_cues else bool(old["t2v"])
        mode_set = not old or row.get("video_input_mode") in ("i2v","t2v") or timeline.has_production_prompt(f)
        c.execute("""INSERT INTO cuts(pid,id,ord,fields,bindings,prompt_defaults,t2v,input_mode_set) VALUES(?,?,?,?,?,?,?,?)
                  ON CONFLICT(pid,id) DO UPDATE SET ord=excluded.ord,fields=excluded.fields,
                  bindings=excluded.bindings,prompt_defaults=excluded.prompt_defaults,t2v=excluded.t2v,
                  input_mode_set=MAX(cuts.input_mode_set,excluded.input_mode_set)""",
                  (pid,cid,order,dump(f),bindings,dump(defaults),int(t2v),int(mode_set)))
        if from_import and "video_msr_reference" in row:
            name = row["video_msr_reference"]
            video_reference.validate_filename(name, cid)
            reference = video_reference.settings(old) if old else dict(video_reference.OFF)
            if not name and not reference["enabled"]:
                continue
            model = old["video_model"] if old else ""
            if name:
                if default_model is None:
                    default_model = motion.project(c,pid)[0]["default_model"]
                if (model or default_model) != "2.5":
                    model = "2.5"
                if not preview and not c.execute("SELECT 1 FROM refs WHERE pid=? AND name=?", (pid,name)).fetchone():
                    folder = DATA / "refs"
                    source = (folder / name).resolve()
                    if source.parent == folder.resolve() and source.is_file():
                        asset(c, pid, name, source.read_bytes())
                reference["name"] = name
            reference["enabled"] = bool(name)
            c.execute("UPDATE cuts SET video_reference=?,video_model=? WHERE pid=? AND id=?",
                      (dump(reference),model,pid,cid))


def asset(c,pid,name,data):
    name=Path(name.replace("\\","/")).name
    ext=Path(name).suffix.lower()
    if ext not in (".jpg",".jpeg",".png",".webp") or not data:
        raise ValueError("PNG/JPEG/WebP の参照画像を選択 / Select PNG, JPEG or WebP")
    digest=hashlib.sha256(data).hexdigest()
    blob=digest+ext
    path=DATA/"refs"/blob
    if not path.exists():
        path.write_bytes(data)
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
                     "refs":bindings if bindings is not None else guess_bindings(f,refs),"takes":[]})
    by_id={s["id"]:s for s in cuts}
    # A project locked by another Studio may be opened read-only before its schema is upgraded.
    elapsed = "elapsed_ms" if any(r["name"] == "elapsed_ms" for r in c.execute("PRAGMA table_info(takes)")) else "NULL"
    for r in c.execute(f"""SELECT n,cut,job,status,seed,editseed,image,detail,started_at,{elapsed} AS elapsed_ms,
            json_extract(snapshot,'$.external.path') AS external_path, json_extract(snapshot,'$.source') AS bundle_path,
            CASE WHEN json_type(snapshot,'$.config')='object'
                 THEN COALESCE(json_extract(snapshot,'$.config.profile'), ?)
                 ELSE NULLIF(json_extract(snapshot,'$.f.image_profile'),'generic-image') END AS profile,
            json_extract(snapshot,'$.config.workflow_settings.variant') AS variant,
            json_extract(snapshot,'$.anima.adapter') AS anima_adapter, json_extract(snapshot,'$.anima.lora.name') AS anima_lora,
            CASE WHEN json_type(snapshot,'$.names')='array' THEN json_array_length(snapshot,'$.names')
                 WHEN json_type(snapshot,'$.blobs')='array' THEN json_array_length(snapshot,'$.blobs')
                 WHEN json_extract(snapshot,'$.f.image_method')='direct' THEN 0 END AS ref_count,
            json_extract(snapshot,'$.config.still_size[0]') AS width, json_extract(snapshot,'$.config.still_size[1]') AS height
        FROM takes WHERE pid=? AND status!='deleted' ORDER BY n""",(comfy.QWEN21,pid)):
        by_id[r["cut"]]["takes"].append(dict(r))
    configs = {p:render_config(c,p) for p in CONFIG_IDS}
    video=motion.decorate(c,pid,cuts,DATA)
    workflow_sizes = {p: [cfg.get("workflow_settings", {}).get("values", {}).get("6." + axis,
                          comfy.TEMPLATES[p]["6"]["inputs"][axis]) for axis in ("width", "height")]
                      for p, cfg in configs.items()}
    result={"video":video,"projects":projects,"pid":pid,"cuts":cuts,"refs":list(refs),"config":configs[comfy.QWEN21],"configs":configs,
            "workflow_sizes":workflow_sizes,"anima_loras":comfy.anima.registry(anima_registry_path())}
    if project_store.MANAGER:
        manager=project_store.MANAGER;ctx=project_store.current()
        import project_home
        with manager.guard:
            projects=[{"id":x.id,"name":x.name,"path":str(x.marker),"readonly":x.readonly} for x in manager.opened.values()]
            result["endpoints"] = project_store.endpoint_settings(manager.runtime)
            if not ctx.id:result['home']={'recent':project_home.cards(manager)}
            result["recent"]=manager.runtime.get("recent",[])
        result.update(projects=projects,
                      project=ctx.details(c) if ctx.id else None,missing=ctx.missing(c) if ctx.id else [])
    return result



def enqueue(c,body,verified_configs):
    pid=project(c,body["pid"])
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
    for cid in ids:
        row=record(c,pid,cid); f=json.loads(row["fields"])
        method=f["image_method"]
        if not f.get("image_prompt","").strip():raise ValueError(cid+" · Missing still prompt")
        assigned=json.loads(row["bindings"])
        names=assigned if assigned is not None else guess_bindings(f,refs)
        profile = renderer_for(f)
        config = render_config(c, profile, still_size)
        if verified_configs.get(profile) != config:
            raise ValueError("接続設定が変わりました。もう一度生成してください / Settings changed. Retry generation.")
        if profile == comfy.ORIGINAL and (method != "direct" or f.get("reference_assets","").strip() or f.get("image_bindings","").strip() or f.get("image_edit_prompt","").strip()):
            raise ValueError(cid+"：初代Qwenは参照なしの直接生成です。編集で設定を確認 / Original Qwen requires direct text-to-image without references or an edit prompt")
        if profile == comfy.ANIMA:
            comfy.anima.validate_request(method, f, names)
        if f.get("image_controls","").strip():
            raise ValueError(cid+"：追加設定を確認。MVPは同梱ワークフローの設定で生成します / Review non-empty image_controls in editor")
        if method!="direct" and (not names or any(n not in refs for n in names)):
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
        check_slots(f["image_prompt"],len(slots) if method=="with_reference" else 0)
        if method in TWO: check_slots(f["image_edit_prompt"],nslots)
        snap={"f":f,"names":slots,"blobs":[refs[n] for n in slots],"config":config}
        if profile == comfy.ANIMA:
            snap["anima"] = comfy.anima.effective(config, comfy.anima.scene_selection(row), method, entries)
            if "_anima" in verified_configs and verified_configs["_anima"].get(cid) != snap["anima"]:
                raise ValueError("Animaの設定が変わりました。もう一度生成してください / Anima settings changed; retry generation")
        for _ in range(count):
            seeds=fixed if fixed is not None else [secrets.randbelow(MAX_SEED+1),secrets.randbelow(MAX_SEED+1)]
            c.execute("INSERT INTO takes(pid,cut,job,status,snapshot,seed,editseed,created) VALUES(?,?,?,'queued',?,?,?,?)",
                      (pid,cid,uid(),dump(snap),*seeds,time.time_ns()))
    return len(ids)*count


def preflight(body):
    ids = body["ids"]
    update = body.get("scene_update")
    if not isinstance(ids, list) or not ids:
        raise ValueError("シーンを選択 / Select scenes")
    if update is not None and (not isinstance(update, dict) or ids != [update.get("cut")]):
        raise ValueError("編集と生成の対象が一致しません / Edit and render targets differ")
    configs = {}
    routes = {}
    active = {}
    entries = None
    with db() as c:
        pid = project(c, body["pid"])
        still_size = motion.project(c, pid)[0].get("still_size")
        for cid in dict.fromkeys(ids):
            row = record(c,pid,cid)
            f = json.loads(row["fields"])
            if update:
                f.update(update["fields"])
            profile = renderer_for(f)
            if profile not in configs:
                configs[profile] = render_config(c,profile,still_size)
            if profile == comfy.ANIMA:
                overrides = comfy.anima.scene_selection(row)
                if update and "anima" in update:
                    overrides = comfy.anima.selection(update["anima"])
                if entries is None:
                    entries = comfy.anima.registry(anima_registry_path())
                options = comfy.anima.effective(configs[profile], overrides, f["image_method"], entries)
                active[cid] = options
                routes[dump(options)] = options
    for profile,config in configs.items():
        if profile == comfy.ANIMA:
            for options in routes.values():
                comfy.active_anima_graph(config, "", 1, ["reference.png"] if "adapter" in options else [], "check", options)
        else:
            comfy.template_for(config)
    if active:
        configs["_anima"] = active
    return configs


def save_scene(c,body):
    row=record(c,body["pid"],body["cut"])
    f=json.loads(row["fields"])
    # An open editor should not overwrite a later import from another tab.
    if body.get("original") != f:
        raise ValueError("内容が更新されています。再度編集を開いてください / Scene changed. Reopen editor.")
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
    config=({**snap["config"], "url":server} if server else
            project_store.runtime_config(snap["config"],snap["config"].get("profile",comfy.QWEN21)))
    server=config["url"]
    is_anima = config.get("profile") == comfy.ANIMA
    template=None if is_anima else comfy.template_for(config)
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
    method=f["image_method"]
    if method in TWO:
        # An edit-prompt change at the same base seed reuses the identical clean first pass.
        base=comfy.graph(template,f["image_prompt"],row["seed"],[],True,"base")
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
        nodes=comfy.graph(template,f["image_edit_prompt"],row["editseed"],inputs,False,row["job"])
        if config.get("still_size") and config.get("profile") == comfy.QWEN21:
            comfy.match_edit_canvas(nodes, config["still_size"], input_paths)
    else:
        if input_paths:
            progress("upload")
        names = [upload(p) for p in input_paths]
        if is_anima:
            nodes = comfy.active_anima_graph(config, f["image_prompt"], row["seed"], names, row["job"], snap.get("anima", {}))
        else:
            nodes=comfy.graph(template,f["image_prompt"],row["seed"],names,True,row["job"])
    data=submit(nodes,"edit" if method in TWO else "draw")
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


def choose_take(c,pid,job,clear=False):
    tk=c.execute("SELECT cut FROM takes WHERE job=? AND pid=? AND status IN ('done','imported') AND image IS NOT NULL",
                 (job,pid)).fetchone()
    if not tk:
        raise ValueError("完成画像を選択 / Choose a finished image")
    if clear:
        c.execute("UPDATE cuts SET chosen=NULL WHERE pid=? AND id=? AND chosen=?",(pid,tk["cut"],job))
    else:
        c.execute("UPDATE cuts SET chosen=?,t2v=0 WHERE pid=? AND id=?",(job,pid,tk["cut"]))


def choose_latest(c,pid):
    project(c,pid)
    rows = c.execute("""
        SELECT takes.job, latest.cut FROM (
            SELECT t.cut, MAX(t.n) AS n FROM takes t
            JOIN cuts s ON s.pid=t.pid AND s.id=t.cut
            WHERE t.pid=? AND s.archived=0 AND s.t2v=0 AND s.chosen IS NULL AND (t.status='done' OR (t.status='imported' AND json_extract(t.snapshot,'$.external.path') IS NOT NULL)) AND t.image IS NOT NULL
            GROUP BY t.cut
        ) AS latest JOIN takes ON takes.n=latest.n
    """, (pid,)).fetchall()
    c.executemany("UPDATE cuts SET chosen=? WHERE pid=? AND id=? AND chosen IS NULL AND t2v=0",
                  ((r["job"],pid,r["cut"]) for r in rows))
    return len(rows)


def export_project(c,pid):
    project(c,pid)
    cfg = motion.project(c,pid)[0]
    rows=[]; files=[]; log=[]
    for cut in c.execute("SELECT * FROM cuts WHERE pid=? AND archived=0 ORDER BY ord,id",(pid,)):
        f=json.loads(cut["fields"]); prev=f.get("selected_image",""); f["selected_image"]=""
        reference = video_reference.settings(cut)
        f["video_msr_reference"] = reference["name"] if reference["enabled"] else ""
        if motion.text_input(cut):
            f["video_input_mode"]="t2v"
        if "lyric" in f:
            f["lyric"] = timeline.lyric_text(f["lyric"], f)
        if cut["chosen"]:
            tk=c.execute("SELECT * FROM takes WHERE pid=? AND cut=? AND job=?",(pid,cut["id"],cut["chosen"])).fetchone()
            path=external_media.candidate_path(DATA,"images",tk["image"],tk["snapshot"]); out="stills/"+cut["id"]+"_"+tk["job"][:12]+".png"
            if not path.is_file():raise ValueError("採用画像がありません / Missing chosen still: "+cut["id"])
            files.append((path,out,bool(json.loads(tk["snapshot"]).get("external")))); f["selected_image"]=out
            snap=json.loads(tk["snapshot"])
            if "elapsed_ms" in tk.keys() and tk["elapsed_ms"] is not None:
                snap["elapsed_ms"] = tk["elapsed_ms"]
            if "f" in snap:
                for k in (*IMAGE_FIELDS,"shot_ja"):f[k]=snap["f"].get(k,"")
            log.append({**snap,"cut_id":cut["id"],"selected_image":out,"seed":tk["seed"],"edit_seed":tk["editseed"]})
            aliases={out,snap.get("source","")}
            if f.get("video_source_image") and f["video_source_image"] in aliases:
                f["video_source_image"]=out
            elif f.get("video_source_image"):
                f["video_source_image"]=""
        elif f.get("video_source_image"):
            f["video_source_image"]=""
        if cfg.get("cut_aspect_ratio"):
            f["aspect_ratio"] = cfg["cut_aspect_ratio"]
        rows.append(f)
    if not files and not any(f.get("video_input_mode")=="t2v" for f in rows):
        raise ValueError("採用した画像がありません / No chosen stills")
    csvbuf=io.StringIO(newline=""); fields=list(dict.fromkeys(k for f in rows for k in f))
    writer=csv.DictWriter(csvbuf,fieldnames=fields);writer.writeheader();writer.writerows(rows)
    outbuf=io.BytesIO()
    with zipfile.ZipFile(outbuf,"w",compression=zipfile.ZIP_STORED) as z:
        z.writestr("cuts.csv",csvbuf.getvalue().encode("utf-8-sig"))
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
                                "video_size":list(ltx.dimensions(cfg))},
                      "video_generation":video_models.handoff(c,pid,motion.project(c,pid)[0])}
            z.writestr("project_context.json",json.dumps(manifest,ensure_ascii=False,indent=2))
    return outbuf.getvalue()


class Handler(BaseHTTPRequestHandler):
    def log_message(self,fmt,*args):
        if getattr(self,"path","").startswith("/api/state"):return
        super().log_message(fmt,*args)

    def send_bytes(self,data,ctype,status=200,extra=()):
        self.send_response(status)
        self.send_header("Content-Type",ctype)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Cache-Control","private, max-age=86400" if status==200 and self.path.startswith(("/img/","/thumb/")) else "no-store")
        for k,v in extra:self.send_header(k,v)
        self.end_headers();self.wfile.write(data)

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
            return self.answer({"urls":urls})
        if self.path=="/api/app/status":
            if not self.local(): return self.answer({"error":"Local host required"},403)
            return self.answer({"stopping":bool(manager and manager.stopping)})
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
            if path=="/face-repair.js":
                return self.send_bytes((APP/"static/face-repair.js").read_bytes(),"application/javascript; charset=utf-8")
            if path=="/scene-vignette.png":
                return self.send_bytes((APP/"static/scene-vignette.png").read_bytes(),"image/png")
            if path in ("/boundary-timing.js", "/motion.js", "/workflows.js", "/postprocess.js", "/preview-model.js", "/preview.js", "/workflow-guide.js", "/workspace.js", "/projects.js", "/exports.js", "/preview-expanded.js", "/diagnostics.js", "/environment.js", "/scene-color.js"):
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
                    _,audio,_=motion.project(c,project(c,q.get("pid",[""])[0]))
                if not audio or q.get("key",[""])[0]!=audio or Path(audio).name!=audio:
                    raise ValueError("原曲を再読み込みしてください / Refresh the audio master")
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
                self.end_headers()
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
            if self.path=="/api/app/shutdown":
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=1024: raise ValueError("Invalid shutdown request")
                body=json.loads(self.rfile.read(length))
                if not isinstance(body,dict) or body.get("confirm") is not True:
                    raise ValueError("終了を確認してください / Confirm shutdown")
                manager.prepare_shutdown()
                try:
                    self.answer({"ok":True,"stopping":True})
                    self.wfile.flush()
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
            read_ops={"clip","post-info","file-post-state","file-post-inspect","ltx-models","gguf-models","cleanup-plan","msr-status","vocal-status","anima-files"}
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
            with db() as c:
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
                elif u.path=="/api/anima-defaults":
                    project(c,body["pid"])
                    key = CONFIG_IDS[comfy.ANIMA]
                    config = json.loads(c.execute("SELECT config FROM settings WHERE id=?", (key,)).fetchone()[0])
                    if config.get("anima_defaults", {}) != body.get("original"):
                        raise ValueError("作品設定が更新されています / Reopen the project settings")
                    config["anima_defaults"] = comfy.anima.selection(body["selection"])
                    c.execute("UPDATE settings SET config=? WHERE id=?", (dump(config), key))
                elif u.path=="/api/scene":save_scene(c,body)
                elif u.path=="/api/generate":
                    if body.get("scene_update"):
                        save_scene(c,{**body["scene_update"],"pid":body["pid"]})
                    res={"count":enqueue(c,body,verified_configs)}
                elif u.path=="/api/choose-latest":
                    res={"count":choose_latest(c,body["pid"])}
                elif u.path=="/api/choose":
                    choose_take(c,body["pid"],body["job"],body.get("clear",False))
                elif u.path=="/api/stop":
                    c.execute("UPDATE post_jobs SET status='cancelled' WHERE pid=? AND status='queued'",(body["pid"],))
                    c.execute("UPDATE clips SET status='cancelled' WHERE pid=? AND status='queued'",(body["pid"],))
                    c.execute("UPDATE takes SET status='cancelled' WHERE pid=? AND status='queued'",(body["pid"],))
                else:raise ValueError("Unknown API")
            EVENT.set();self.answer(res)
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
