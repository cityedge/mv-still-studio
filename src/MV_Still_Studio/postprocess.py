"""Studio's completed-clip adapter for independent file-based postprocessing."""
import json
from fractions import Fraction
import time
import uuid
from pathlib import Path

import upscale
import upscale_stream
from sr_delivery import DEFAULT_QUALITY, video_quality
import kandinsky_sr
import efrlfn_sr
import kandinsky_file
import external_media
import media
import video_format
import tempfile
import project_store
import diagnostics
import video_cleanup
import boundary_timing
import shutil


def init(c,root):
    (root/"upscaled").mkdir(parents=True,exist_ok=True)
    c.execute("CREATE TABLE IF NOT EXISTS post_jobs(n INTEGER PRIMARY KEY,pid TEXT,cut TEXT,job TEXT UNIQUE,source TEXT,status TEXT,snap TEXT,result TEXT DEFAULT '{}',detail TEXT DEFAULT '',elapsed_ms INTEGER,created INTEGER)")
    c.execute("CREATE TABLE IF NOT EXISTS post_runtime(id INTEGER PRIMARY KEY,executable TEXT)")
    c.execute("INSERT OR IGNORE INTO post_runtime VALUES(1,'')")
    c.execute("CREATE TABLE IF NOT EXISTS post_config(pid TEXT PRIMARY KEY,size TEXT)")
    for table,columns in (
        ("post_config",(("model",f"TEXT DEFAULT '{upscale.MODEL}'"),("audio_mode","TEXT DEFAULT 'keep'"),("quality","TEXT"),("audio_kbps","INTEGER DEFAULT 256"),("framing","TEXT"),
                        ("kandinsky_fhd","TEXT NOT NULL DEFAULT '2x'"))),
        ("post_jobs",(("kind","TEXT DEFAULT 'clip'"),("cancel_requested","INTEGER DEFAULT 0"),("source_name","TEXT DEFAULT ''"),("started_at","INTEGER"))),
    ):
        existing={r[1] for r in c.execute("PRAGMA table_info("+table+")")}
        for name,definition in columns:
            if name not in existing:
                c.execute("ALTER TABLE "+table+" ADD COLUMN "+name+" "+definition)
    (root/"video_inputs").mkdir(parents=True,exist_ok=True)
    if "upscale_pick" not in {r[1] for r in c.execute("PRAGMA table_info(cuts)")}:
        c.execute("ALTER TABLE cuts ADD COLUMN upscale_pick TEXT")
    c.execute("UPDATE post_jobs SET status='failed',detail='中断 / Interrupted; queue again' WHERE status='running'")


def initialize_output_size(c, pid, aspect_ratio):
    size = upscale.OUTPUT_SIZES[aspect_ratio][0]
    c.execute("INSERT OR IGNORE INTO post_config(pid,size,framing) VALUES(?,?,'cover')",(pid,json.dumps(size)))


def delivery_settings(c,pid,changes=None):
    # A project shares video quality between full conversion and scene upscaling.
    # Standalone jobs use a separate row. Read-only older projects lack the new columns.
    row=c.execute("SELECT * FROM post_config WHERE pid=?", (pid,)).fetchone()
    saved=dict(row) if row else {}
    changes=changes or {}
    quality=video_quality(changes.get("quality",json.loads(saved.get("quality") or "null")))
    mode=saved.get("audio_mode","keep")
    if pid and mode in ("keep","none"):
        mode="aac"
    mode=changes.get("audio_mode",mode)
    if mode not in (("copy","aac") if pid else ("keep","none","copy","aac")):
        raise ValueError("音声の指定を確認 / Invalid audio mode")
    bitrate=media.audio_bitrate(changes.get("audio_kbps",saved.get("audio_kbps",256)))
    return {"quality":quality,"audio_mode":mode,"audio_kbps":bitrate}


def save_export_settings(c,pid,settings):
    c.execute("INSERT INTO post_config(pid,size,quality,audio_mode,audio_kbps,framing) VALUES(?,?,?,?,?,'cover') "
              "ON CONFLICT(pid) DO UPDATE SET quality=excluded.quality,"
              "audio_mode=excluded.audio_mode,audio_kbps=excluded.audio_kbps",
              (pid,json.dumps(upscale.OUTPUT_SIZES["landscape"][0]),json.dumps(settings["quality"]),
               settings["audio_mode"],settings["audio_kbps"]))


def settings(c,pid):
    exe=c.execute("SELECT executable FROM post_runtime WHERE id=1").fetchone()[0]
    if project_store.MANAGER: exe=project_store.MANAGER.runtime.get("upscale_executable","")
    row=c.execute("SELECT * FROM post_config WHERE pid=?",(pid,)).fetchone()
    model=row["model"] if row else upscale.MODEL
    framing=dict(row).get("framing") if row else "cover"
    result={"executable":exe,"size":json.loads(row["size"]) if row else list(upscale.OUTPUT_SIZES["landscape"][0]),
            "sizes":upscale.SIZES,"model":model,
            "kandinsky_fhd":dict(row).get("kandinsky_fhd",upscale.DOUBLE) if row else upscale.DOUBLE,
            "framing":upscale.resolve_framing(model,framing),"framing_by_model":framing is None,
            **delivery_settings(c,pid), "models":[],
            "server":project_store.endpoint_settings(project_store.MANAGER.runtime if project_store.MANAGER else {})["default"]}
    if pid:
        dims = video_format.project_size(video_format.read_project(c,pid)[0])
        result["factor_sizes"] = {key:upscale.scaled_size(dims,key) for key in upscale.FACTORS}
        result["double_size"] = result["factor_sizes"][upscale.DOUBLE]
        result["output_size"] = result["factor_sizes"][result["size"]] if isinstance(result["size"],str) else result["size"]
    for key,profile in upscale.MODELS.items():
        item={"id":key,"label_ja":profile["label_ja"],"label_en":profile["label_en"],
              "legacy_framing":upscale.resolve_framing(key)}
        if key==efrlfn_sr.MODEL:
            item["extra_sizes"]=upscale.WQHD
        if key in upscale.REMOTE:
            item["ready"]=None  # A state refresh never probes remote servers.
            result["models"].append(item)
            continue
        try:
            upscale.executable(exe,key);item["ready"]=True
        except ValueError:
            item["ready"]=False
        result["models"].append(item)
    if model in upscale.REMOTE:
        result["ready"]=None
        return result
    try:
        result.update(ready=True,resolved_executable=str(upscale.executable(exe,model)))
    except ValueError as exc:
        result.update(ready=False,error=str(exc))
    return result


def configure(c,pid,body):
    size=body["size"]
    model=body.get("model",upscale.MODEL)
    saved=c.execute("SELECT framing,kandinsky_fhd FROM post_config WHERE pid=?",(pid,)).fetchone()
    framing=body.get("framing",saved[0] if saved else None)
    fhd=body.get("kandinsky_fhd",saved[1] if saved else upscale.DOUBLE)
    if fhd not in (upscale.DOUBLE,"2.25x"):
        raise ValueError("KandinskyのフルHD方式を確認してください / Invalid Kandinsky Full HD mode")
    upscale.resolve_framing(model,framing)
    if isinstance(size,str) and size in upscale.FACTORS:
        if size!=upscale.DOUBLE and model!=kandinsky_sr.MODEL:
            raise ValueError("この倍率にはKandinskyが必要です / Select Kandinsky for this scale")
    else:
        size = tuple(int(n) for n in size) if isinstance(size,(tuple,list)) else ()
        if size not in upscale.SIZES and not (model==efrlfn_sr.MODEL and size in upscale.WQHD):
            raise ValueError("Unsupported output size")
    exe=str(body.get("executable","")).strip().strip('"')
    changes=body if not pid else ({"quality":body["quality"]} if "quality" in body else {})
    delivery=delivery_settings(c,pid,changes)
    if model not in upscale.REMOTE:
        upscale.executable(exe,model)
    if model not in upscale.REMOTE and project_store.MANAGER:
        with project_store.MANAGER.guard:
            project_store.MANAGER.runtime["upscale_executable"]=exe
            project_store.MANAGER.persist_runtime()
    elif model not in upscale.REMOTE:
        c.execute("UPDATE post_runtime SET executable=? WHERE id=1",(exe,))
    c.execute("INSERT OR REPLACE INTO post_config(pid,size,model,quality,audio_mode,audio_kbps,framing,kandinsky_fhd) VALUES(?,?,?,?,?,?,?,?)",
              (pid,json.dumps(size),model,json.dumps(delivery["quality"]),delivery["audio_mode"],delivery["audio_kbps"],framing,fhd))


def kandinsky_scale(config):
    # Resolve once at reservation. Explicit factors take precedence even if the result is Full HD.
    if config["model"]!=kandinsky_sr.MODEL:
        return None
    size=config["size"]
    if isinstance(size,str):
        return upscale.FACTORS[size]
    if tuple(size) in ((1920,1080),(1080,1920)):
        return upscale.FACTORS[config["kandinsky_fhd"]]
    return None


def source_candidate(c,pid,cut,root,source=None):
    """The adopted final, then newest usable final. Never promote rough/pass 1 here."""
    import motion
    if cut['archived']:return None
    cfg,audio,_=video_format.read_project(c,pid)
    rows=c.execute("SELECT * FROM clips WHERE pid=? AND cut=? AND mode='final' AND status='done' "
                   "ORDER BY CASE WHEN job=? THEN 0 ELSE 1 END,n DESC",(pid,cut['id'],cut['final_pick'])).fetchall()
    for row in rows:
        if source and row['job']!=source:continue
        if boundary_timing.insufficient(row):continue
        fields=json.loads(cut["fields"])
        if motion.stale(json.loads(row['snap']),fields,cfg,audio) and not boundary_timing.fit(row,fields,cfg,audio):continue
        if not external_media.candidate_path(root,"videos",row["job"]+".mp4",row["snap"]).is_file():continue
        return row
    return None


def source_snapshot(c,pid,row):
    """Finished upscales retain provenance even after their source MP4 is removed."""
    parent=c.execute("SELECT * FROM clips WHERE pid=? AND cut=? AND job=? AND status IN ('done','deleted')",(pid,row['cut'],row['source'])).fetchone()
    if not parent:return None
    if parent['status']=='deleted' and (video_cleanup.receipt(parent) or {}).get('previous_status')!='done':return None
    return json.loads(parent['snap'])


def import_timing(fields,cfg,asset):
    import motion
    if "cutin_ms" in fields:
        return {"frames":max(1,round(asset["duration"]*cfg["fps"])),"fps":cfg["fps"],"fit":"hold"}
    a,b=motion.interval(fields,cfg)
    if b<=a: raise ValueError("シーンの尺を確認 / Invalid scene duration")
    fit=asset["fit"] if asset["duration"] < (b-a)/cfg["fps"] else "hold"
    return {"frames":b-a,"fps":cfg["fps"],"fit":fit}


def timing_changed(parent,settings,fields,cfg,audio):
    import motion
    window=settings.get("source_window")
    if window:
        try:
            current=boundary_timing.window(fields,cfg["fps"])
        except (KeyError,TypeError,ValueError):
            return True
        actual=boundary_timing.processing_window(window)
        if cfg["fps"]!=window["fps"] or current not in (window["target"],actual):return True
        if boundary_timing.truncated_extension(settings):return True
        if parent.get("external"):
            return settings["timeline"]["fit"]!=parent["external"]["fit"]
        fields=boundary_timing.origin_fields(fields,window)
    if parent.get("external"):
        try:
            expected=import_timing(fields,cfg,parent["external"])
            baked=settings.get("timeline")
            # A cut-in has no song interval to fill. Its own length limits the
            # default range on insertion. Existing placements check their trims.
            if "cutin_ms" in fields and isinstance(baked,dict):
                frames=baked.get("frames")
                if type(frames) is int and 0<frames<expected["frames"]:
                    expected["frames"]=frames
            return baked!=expected
        except (ValueError,KeyError,TypeError): return True
    return motion.stale(parent,fields,cfg,audio)


def valid_result(c,pid,row,root=None):
    """A completed result stays usable when the source choice changes."""
    cut=c.execute('SELECT * FROM cuts WHERE pid=? AND id=? AND archived=0',(pid,row['cut'])).fetchone()
    parent=source_snapshot(c,pid,row)
    if not cut or not parent or row['status']!='done' or boundary_timing.insufficient(row):return False
    cfg,audio,_=video_format.read_project(c,pid)
    fields=json.loads(cut["fields"])
    original=boundary_timing.origin_fields(fields,boundary_timing.fit(row,fields,cfg,audio))
    if timing_changed(parent,json.loads(row['snap']),original,cfg,audio):return False
    return root is None or (root/'upscaled'/(row['job']+'.mp4')).is_file()


def engine_settings(config,require_contain=False):
    # Omit legacy defaults to preserve exact JSON deduplication and old node support.
    quality=config.get("quality",DEFAULT_QUALITY)
    options={"quality":quality} if quality!=DEFAULT_QUALITY else {}
    if config["model"] in upscale.REMOTE:
        if config["model"]==efrlfn_sr.MODEL:
            efrlfn_sr.installed_models(config["server"],custom_quality=bool(options),require_contain=require_contain)
        else:
            kandinsky_sr.installed_models(config["server"])
        return {"server": config["server"],**options}
    return {"executable":str(upscale.executable(config["executable"],config["model"])),**options}


def enqueue(s,c,pid,entries):
    # Model-specific generation is deliberately absent. This adapter only resolves
    # final candidate priority and validity, then freezes a file, hash and delivery spec.
    import motion
    config=settings(c,pid)
    engine=None
    checked_contain=False
    scale=kandinsky_scale(config)
    cfg,audio,_=video_format.read_project(c,pid)
    if not isinstance(entries,list) or not entries:
        raise ValueError("2パス動画のあるシーンを選択してください / Select scenes with final clips")
    added=0; seen=set()
    for item in entries:
        cut=s.record(c,pid,item["id"])
        row=source_candidate(c,pid,cut,s.DATA,item.get('source'))
        if not row:raise ValueError(cut['id']+"：現在の区間に対応する2パス動画が必要です / A current completed final clip is required")
        source=row['job']
        if (cut["id"],source) in seen:
            continue
        seen.add((cut["id"],source))
        fields=json.loads(cut["fields"])
        fit=boundary_timing.fit(row,fields,cfg,audio)
        fields=boundary_timing.origin_fields(fields,fit)
        if motion.stale(json.loads(row["snap"]),fields,cfg,audio):
            raise ValueError(cut["id"]+"：タイミング・音源が変更済み / Source timing or audio is stale")
        parent=json.loads(row["snap"])
        path=external_media.candidate_path(s.DATA,"videos",source+".mp4",parent)
        asset=parent.get("external")
        if asset or fit:
            if fit:
                a,b=boundary_timing.processing_window(fit)
                timing=dict(frames=b-a,fps=cfg["fps"],fit=asset["fit"] if asset else "hold")
            else:
                timing=import_timing(fields,cfg,asset)
            info=media.video_info(path)
            w,h=media.display_size(info)
            fitted={**info,"width":w,"height":h,"side_data_list":[],"sample_aspect_ratio":"1:1",
                    "frames":timing["frames"],"cfr":True,"fps":str(cfg["fps"])}
            spec=upscale.parameters(path,config["output_size"],cfg["fps"],config["model"],input_info=fitted,
                                    native_scale=scale,framing=config["framing"])
            spec["timeline"]=timing
            if asset:spec["source_path"]=asset["path"]
            if fit:
                spec["source_window"]=fit
                if parent.get("handles"):spec["source_handles"]=parent["handles"]
                if not asset:spec["song"]=parent["audio"]
        else:
            spec=upscale.parameters(path,config["output_size"],cfg["fps"],config["model"],
                                    native_scale=scale,framing=config["framing"])
            if spec["input"]["frames"]!=parent["b"]-parent["a"]:
                raise ValueError("元動画の尺が一致しません / Source frame count differs")
        # A mixed batch may first require the newer EfRLFN node partway through.
        needs_contain=spec.get("framing")=="contain"
        if engine is None or (needs_contain and not checked_contain):
            engine=engine_settings(config,needs_contain)
            checked_contain=needs_contain
        snap={**spec,**engine,"source_sha256":upscale.digest(path),"audio_mode":"none" if asset else "keep"}
        existing=c.execute("SELECT job,status,timing_fit FROM post_jobs WHERE pid=? AND source=? AND snap=? AND status IN ('queued','running','done')",
                           (pid,source,json.dumps(snap)))
        if any(not r["timing_fit"]
               and (r['status']!='done' or (s.DATA/'upscaled'/(r['job']+'.mp4')).is_file()) for r in existing):
            continue
        c.execute("INSERT INTO post_jobs(pid,cut,job,source,status,snap,created) VALUES(?,?,?,?,'queued',?,?)",
                  (pid,cut["id"],uuid.uuid4().hex,source,json.dumps(snap),time.time_ns()))
        added+=1
    return {"count":added}


def render(s,row):
    started=time.monotonic()
    snap=json.loads(row["snap"])
    def report(detail):
        diagnostics.record("event","upscale_progress",detail=detail)
        s.update_job("post_jobs", row["job"], detail=detail)
    def cancelled():
        with s.db(read_only=True) as c:
            return bool(c.execute("SELECT cancel_requested FROM post_jobs WHERE job=?",(row["job"],)).fetchone()[0])
    source=file_source(row["source"]) if row["kind"]=="file" else s.DATA/"videos"/(row["source"]+".mp4")
    if project_store.MANAGER and snap["model"] not in upscale.REMOTE:
        snap["executable"]=str(upscale.executable(project_store.MANAGER.runtime.get("upscale_executable",""),snap["model"]))
    output=s.DATA/"upscaled"/(row["job"]+".mp4")
    needs_fit=False
    if "source_path" in snap:
        source=external_media.material_path(s.DATA,snap["source_path"],"video")
    if "timeline" in snap:
        info=media.video_info(source)
        timing=snap["timeline"]
        needs_fit=("source_window" in snap or not info["cfr"] or Fraction(info["fps"])!=timing["fps"] or info["frames"]!=timing["frames"]
                   or any(float(s.get("rotation",0)) for s in info.get("side_data_list",[]))
                   or info.get("sample_aspect_ratio") not in (None,"0:1","1:1","N/A"))
    if needs_fit:
        report("動画をシーンの尺に合わせる / Fitting video to scene duration")
        if upscale.digest(source)!=snap["source_sha256"]:
            raise ValueError("取り込み元が変更されました / Imported source changed")
        with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
            work=Path(tmp)
            inputs,vf=media.fit_video(source,info,timing["frames"],timing["fps"],timing["fit"],work,"source",
                                      snap.get("source_window"),handles=snap.get("source_handles"))
            audio_args=["-an"]
            if snap.get("song"):
                a=snap["source_window"]["target"][0]
                media.ltx_audio(s.DATA/"audio"/snap["song"],work,a,a+timing["frames"],timing["fps"],0,0,playback_only=True)
                inputs.extend(["-i",work/"scene.wav"])
                audio_args=["-map","1:a:0","-c:a","aac"]
            fitted=work/"timeline.mp4"
            media.run("ffmpeg",["-y",*inputs,"-map","0:v:0",*audio_args,"-vf",vf,"-frames:v",timing["frames"],
                                "-c:v","libx264","-qp","0","-preset","ultrafast",fitted])
            if upscale.digest(source)!=snap["source_sha256"]:
                raise ValueError("処理中に元動画が変更されました / Source changed during processing")
            result=upscale.execute(fitted,output,{**snap,"source_sha256":upscale.digest(fitted)},report,cancelled)
    elif row["kind"]=="file" and snap["model"] in upscale.REMOTE:
        result=upscale.execute(source,output,snap,report,cancelled,file_segments=True)
    else:
        result=upscale.execute(source,output,snap,report,cancelled)
    diagnostics.record("event","upscale_result",settings=snap,result=result)
    output.with_suffix(".json").write_text(json.dumps({"source":snap.get("source_path",str(source)),"settings":snap,"result":result},ensure_ascii=False,indent=2),encoding="utf-8")
    s.update_job("post_jobs", row["job"], status="done", result=json.dumps(result),
                 elapsed_ms=round((time.monotonic()-started)*1000), detail="")
    if row["kind"]=="file" and snap["model"] in upscale.REMOTE:
        kandinsky_file.clear_completed_cache(output)


def pick(c,pid,body,root=None):
    row=c.execute("SELECT * FROM post_jobs WHERE pid=? AND job=? AND status='done'",(pid,body["job"])).fetchone()
    if not row:
        raise ValueError("完成した超解像動画を選択 / Choose a completed upscale")
    if body.get("clear"):
        c.execute("UPDATE cuts SET upscale_pick=NULL WHERE pid=? AND id=? AND upscale_pick=?",(pid,row["cut"],row["job"]))
    else:
        if not valid_result(c,pid,row,root):
            raise ValueError("超解像の元動画・タイミングを確認してください / Check upscale source and timing")
        c.execute("UPDATE cuts SET upscale_pick=? WHERE pid=? AND id=?",(row["job"],pid,row["cut"]))


def choose_latest(c,pid,root=None,ids=None):
    cuts={r['id']:r for r in c.execute('SELECT * FROM cuts WHERE pid=? AND archived=0',(pid,))}
    if ids is None:
        cuts={cid:r for cid,r in cuts.items() if "cutin_ms" not in json.loads(r["fields"])}
    else:
        if not isinstance(ids,list) or not ids or any(not isinstance(cid,str) or cid not in cuts for cid in ids):
            raise ValueError('現在のシーンを選んでください / Select active scenes')
        cuts={cid:cuts[cid] for cid in ids}
    count=0; seen={cid for cid,cut in cuts.items() if cut['upscale_pick']}
    for row in c.execute("SELECT * FROM post_jobs WHERE pid=? AND status='done' ORDER BY n DESC",(pid,)).fetchall():
        if row['cut'] in cuts and row["cut"] not in seen and valid_result(c,pid,row,root):
            pick(c,pid,{"job":row["job"]},root);seen.add(row["cut"]);count+=1
    return {"count":count}


def decorate(c,pid,cuts,root):
    cfg,audio,_=video_format.read_project(c,pid)
    lookup={cut["id"]:cut for cut in cuts}
    for row in c.execute("SELECT id,upscale_pick FROM cuts WHERE pid=?",(pid,)):
        if row["id"] in lookup:
            lookup[row["id"]].update(upscaled=row["upscale_pick"],upscales=[])
    for row in c.execute("SELECT * FROM post_jobs WHERE pid=? AND status!='deleted' ORDER BY n DESC",(pid,)):
        cut=lookup.get(row["cut"])
        if cut is None:
            continue
        parent=source_snapshot(c,pid,row)
        snap=json.loads(row["snap"])
        fit=boundary_timing.fit(row,cut["f"],cfg,audio)
        original=boundary_timing.origin_fields(cut["f"],fit)
        missing_file=row["status"]=="done" and not (root/"upscaled"/(row["job"]+".mp4")).is_file()
        cut["upscales"].append({"job":row["job"],"source":row["source"],"status":row["status"],"created_us":(row["created"] or 0)//1000,
            "started_at":row["started_at"] if "started_at" in row.keys() else None,
            "imported_source":bool(parent and parent.get("external")),
            **({"timing_fit":fit} if fit else {}),
            "source_available":bool(parent and any(x['job']==row['source'] and x['status']=='done' for x in cut['clips'])
                                    and external_media.candidate_path(root,"videos",row['source']+".mp4",parent).is_file()),
            "detail":row["detail"],"elapsed_ms":row["elapsed_ms"],"size":snap["size"],"model":snap.get("model",upscale.MODEL),
            "framing":upscale.job_framing(snap),"scale":snap.get("scale"),
            "quality":snap.get("quality",DEFAULT_QUALITY),
            "missing_file":missing_file,"short":boundary_timing.insufficient(row) or boundary_timing.truncated_extension(snap),
            "stale":missing_file or boundary_timing.insufficient(row) or not parent or timing_changed(parent,snap,original,cfg,audio)})
    for cut in cuts:
        record=c.execute('SELECT * FROM cuts WHERE pid=? AND id=?',(pid,cut['id'])).fetchone()
        source=source_candidate(c,pid,record,root)
        cut['upscale_source']={'job':source['job'],'adopted':source['job']==cut['final']} if source else None
    return settings(c,pid)


def selected(c,pid,cut,root):
    row=c.execute("SELECT p.*,v.snap AS source_snap FROM post_jobs p JOIN clips v ON v.job=p.source AND v.pid=p.pid "
                  "WHERE p.pid=? AND p.cut=? AND p.job=? AND p.status='done' AND v.status IN ('done','deleted')",
                  (pid,cut["id"],cut["upscale_pick"])).fetchone()
    if not row:
        raise ValueError(cut["id"]+"：完成した超解像を採用してください / Adopt a completed upscale")
    if not valid_result(c,pid,row,root):
        raise ValueError(cut["id"]+"：超解像の元動画・タイミングを確認 / Check upscale source and timing")
    path=root/"upscaled"/(row["job"]+".mp4")
    if not path.is_file():
        raise ValueError("超解像動画がありません / Missing upscaled video")
    return path,row


def file_source(value):
    path=Path(str(value).strip().strip('"')).expanduser()
    ctx=project_store.current()
    if ctx and ctx.id and not path.is_absolute(): path=ctx.paths.resolve(path)
    if not path.is_absolute() or not path.is_file() or path.suffix.lower() not in (".mp4",".m4v",".mov",".mkv",".webm",".avi"):
        raise ValueError("動画ファイルの絶対パスを指定してください / Enter an existing video's absolute path")
    return path.resolve()


def enqueue_file(s,c,body):
    source=file_source(body["path"])
    source_name=source.name;ctx=project_store.current()
    config=settings(c,"")
    spec=upscale.parameters(source,config["size"],model=config["model"],framing=config["framing"],
                            native_scale=kandinsky_scale(config))
    engine=engine_settings(config,spec.get("framing")=="contain")
    snap={**spec,**engine,"source_sha256":upscale.digest(source),"audio_mode":config["audio_mode"]}
    if config["audio_mode"]=="aac":
        snap["audio_kbps"]=config["audio_kbps"]
    if config["audio_mode"] in ("copy","aac"):
        upscale_stream.audio_options(source,config["audio_mode"],config["audio_kbps"])
    # A portable source copy has a different path; identify an already queued input by name and content/settings.
    key="source_name" if ctx and ctx.id else "source"
    duplicate=c.execute("SELECT job FROM post_jobs WHERE kind='file' AND "+key+"=? AND snap=? AND status IN ('queued','running')",
                        (source_name if ctx and ctx.id else str(source),json.dumps(snap))).fetchone()
    if duplicate:
        return {"job":duplicate[0],"reused":True}
    job=uuid.uuid4().hex
    stored=str(source)
    if ctx and ctx.id:
        if not source.is_relative_to(ctx.root):
            target=ctx.reserve("inputs/videos",source.name)
            shutil.copy2(source,target);source=target
        stored=ctx.paths.relative(source)
    c.execute("INSERT INTO post_jobs(pid,cut,job,source,status,snap,created,kind,source_name) VALUES('','',?,?,'queued',?,?,'file',?)",
              (job,stored,json.dumps(snap),time.time_ns(),source_name))
    return {"job":job}


def file_state(c):
    jobs=[]
    for row in c.execute("SELECT * FROM post_jobs WHERE kind='file' ORDER BY (status IN ('running','queued')) DESC,n DESC LIMIT 50"):
        snap=json.loads(row["snap"])
        jobs.append({"job":row["job"],"name":row["source_name"],"path":row["source"],"status":row["status"],
                     "detail":row["detail"],"elapsed_ms":row["elapsed_ms"],"size":snap["size"],
                     "started_at":row["started_at"] if "started_at" in row.keys() else None,
                     "model":snap.get("model",upscale.MODEL),"audio_mode":snap.get("audio_mode","keep"),
                     "framing":upscale.job_framing(snap),"scale":snap.get("scale"),
                     "quality":snap.get("quality",DEFAULT_QUALITY),"audio_kbps":snap.get("audio_kbps",256),
                     "cancel_requested":bool(row["cancel_requested"]),"result":json.loads(row["result"])})
    return {"config":settings(c,""),"jobs":jobs}


def cancel_file(c,job):
    row=c.execute("SELECT status FROM post_jobs WHERE kind='file' AND job=?",(job,)).fetchone()
    if not row:
        raise ValueError("Unknown file job")
    c.execute("UPDATE post_jobs SET cancel_requested=1,status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END "
              "WHERE kind='file' AND job=? AND status IN ('queued','running')",(job,))


def resume_file(c,job):
    row=c.execute("SELECT snap FROM post_jobs WHERE kind='file' AND job=?",(job,)).fetchone()
    if not row or json.loads(row["snap"])["model"] not in upscale.REMOTE:
        raise ValueError("区間処理に対応する単体動画を選択 / Select a segmented file job")
    changed=c.execute("UPDATE post_jobs SET status='queued',cancel_requested=0,started_at=NULL,"
                      "elapsed_ms=NULL,detail='' WHERE job=? AND status IN ('failed','cancelled')",(job,))
    if not changed.rowcount:
        raise ValueError("この処理は再開できません / This job cannot be resumed")
