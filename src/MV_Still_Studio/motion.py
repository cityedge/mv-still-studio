"""Video candidates, source associations and project timeline operations."""
import hashlib
import io
import json
import os
import secrets
import tempfile
import threading
import time
import uuid
import zipfile
from fractions import Fraction
from pathlib import Path

import comfy
import gpu
import ltx_config
import video_format
import media
import external_media
import face_repair
import postprocess
import timeline
import cut_plan
import project_store
import preview_selection
import video_padding
import scene_color
import scene_transition
import boundary_timing
import video_models
import prompt_enhancer
import video_reference
import vocal_stems


def init(c,root):
    for f in ("jobs","videos","audio","exports"):
        (root/f).mkdir(parents=True,exist_ok=True)
    for sql in (
        "CREATE TABLE IF NOT EXISTS motion_projects(pid TEXT PRIMARY KEY, config TEXT, audio TEXT, name TEXT)",
        "CREATE TABLE IF NOT EXISTS timelines(pid TEXT PRIMARY KEY,cues TEXT,path TEXT,revision TEXT,previous TEXT)",
        """CREATE TABLE IF NOT EXISTS cut_plans(pid TEXT PRIMARY KEY,plan_id TEXT NOT NULL,
           sheet TEXT,source_cues TEXT,srt BLOB,frozen TEXT,confirmed_at TEXT)""",
        "CREATE TABLE IF NOT EXISTS clips(n INTEGER PRIMARY KEY,pid TEXT,cut TEXT,job TEXT UNIQUE,mode TEXT,parent TEXT,status TEXT,snap TEXT,detail TEXT DEFAULT '',cache TEXT DEFAULT '',created INTEGER)",
        "CREATE TABLE IF NOT EXISTS exports(job TEXT PRIMARY KEY,pid TEXT,mode TEXT,status TEXT,detail TEXT)",
        "CREATE TABLE IF NOT EXISTS gpu_state(id INTEGER PRIMARY KEY,value TEXT)",
        "CREATE TABLE IF NOT EXISTS video_queue_policy(pid TEXT PRIMARY KEY, policy TEXT NOT NULL)",
    ):
        c.execute(sql)
    c.execute("""INSERT OR IGNORE INTO gpu_state VALUES(1,'{"pending":[],"blocked":false}')""")
    columns = {r[1] for r in c.execute("PRAGMA table_info(cuts)")}
    for name,typ in (("archived","INTEGER DEFAULT 0"),("draft_pick","TEXT"),("final_pick","TEXT"),("rough_pick","TEXT"),
                     ("t2v","INTEGER NOT NULL DEFAULT 0"),("flf2v","INTEGER NOT NULL DEFAULT 0"),
                     ("input_mode_set","INTEGER NOT NULL DEFAULT 0")):
        if name not in columns:
            c.execute("ALTER TABLE cuts ADD COLUMN "+name+" "+typ)
    if "created" not in {r[1] for r in c.execute("PRAGMA table_info(takes)")}:
        c.execute("ALTER TABLE takes ADD COLUMN created INTEGER DEFAULT 0")
    if "elapsed_ms" not in {r[1] for r in c.execute("PRAGMA table_info(clips)")}:
        c.execute("ALTER TABLE clips ADD COLUMN elapsed_ms INTEGER")
    if "started_at" not in {r[1] for r in c.execute("PRAGMA table_info(clips)")}:
        c.execute("ALTER TABLE clips ADD COLUMN started_at INTEGER")
    c.execute("UPDATE clips SET status='failed',detail='補間が中断されました / Interpolation interrupted' "
              "WHERE status='running' AND json_extract(snap,'$.slow') IS NOT NULL")
    c.execute("UPDATE clips SET status='failed',detail='停止前の実行 / Interrupted. Check ComfyUI history.' WHERE status='running'")
    c.execute("UPDATE exports SET status='failed',detail='中断 / Interrupted' WHERE status='running'")
    postprocess.init(c,root)
    video_padding.ensure_schema(c)
    scene_color.ensure_schema(c)
    scene_transition.ensure_schema(c)
    boundary_timing.ensure_schema(c)
    video_models.ensure_schema(c)
    video_reference.ensure_schema(c)
    vocal_stems.init(c)


def project(c,pid):
    cfg,audio,name=video_format.read_project(c,pid)
    return video_models.normalize(project_store.runtime_config({**ltx_config.DEFAULTS, **cfg}, "video")),audio,name


def store_project(c,pid,cfg,audio,name):
    cfg=video_models.normalize(cfg)
    if project_store.MANAGER:
        cfg={k:v for k,v in cfg.items() if k!="url"}
    c.execute("INSERT OR REPLACE INTO motion_projects VALUES(?,?,?,?)",(pid,json.dumps(cfg),audio,name))


def import_canvas(c, pid, rows):
    if not any("aspect_ratio" in row for row in rows):
        return
    ratios = {row.get("aspect_ratio", "") for row in rows}
    if len(ratios) != 1 or not ratios.issubset(video_models.CANVAS_PRESETS):
        raise ValueError("aspect_ratio は全行で landscape / square / portrait のいずれかに統一してください"
                         " / Use one aspect_ratio throughout the cut sheet")
    cfg, audio, name = project(c, pid)
    if cfg.get("cut_aspect_ratio"):
        return
    ratio = ratios.pop()
    # SRT-first imports contain placeholder scenes with empty prompts.
    started = c.execute("SELECT 1 FROM cuts WHERE pid=? AND json_extract(fields,'$.cutin_ms') IS NULL AND length(json_extract(fields,'$.image_prompt'))>0 LIMIT 1",
                        (pid,)).fetchone()
    if not started:
        still, (width, height) = video_models.CANVAS_PRESETS[ratio]
        if not cfg.get("still_size_manual"):
            cfg["still_size"] = list(still)
        if not cfg.get("video_size_manual") and (cfg["width"],cfg["height"]) in ltx_config.PRESET_MAX:
            cfg.update(width=width, height=height, canvas_size=[width,height])
        postprocess.initialize_output_size(c, pid, ratio)
    cfg["cut_aspect_ratio"] = ratio
    store_project(c, pid, cfg, audio, name)


def interval(f,cfg):
    return [video_format.frame(f[k],cfg["fps"]) for k in ("start_ms","end_ms")]


def frame_windows(scenes,cfg):
    """Frame-aligned playback order, including projects timed with just the cut sheet."""
    timed=[]
    for cid,fields in scenes:
        try:
            a,b=interval(fields,cfg)
        except (KeyError,ValueError,TypeError):
            continue
        if 0<=a<b:
            timed.append((a,b,cid))
    timed.sort(key=lambda row:row[0])
    return {cid:{"start":a,"end":b,"fps":cfg["fps"],"next":timed[i+1][2] if i+1<len(timed) else None}
            for i,(a,b,cid) in enumerate(timed)}


def video_spec(fields, cid):
    """Resolve legacy blank profiles, and reject instructions this runner cannot apply."""
    profile = (fields.get("video_profile") or "").strip() or "ltx2-i2v"
    controls = (fields.get("video_controls") or "").strip()
    if profile != "ltx2-i2v":
        raise ValueError(f"{cid}：{profile} はローカルLTXでは実行できません。「動画の文」で生成先を確認してください / "
                         f"Unsupported local video profile: {profile}. Review Video prompt.")
    if controls:
        raise ValueError(f"{cid}：追加指示は自動適用できません。「動画の文」で内容を確認し、"
                         "必要事項をプロンプト・動画設定へ反映して追加指示欄を空にしてください / "
                         "Video controls cannot be applied automatically. Review Video prompt, "
                         "transfer the required instructions to the prompt/settings, then clear Video controls.")
    return {"video_profile": profile, "video_controls": controls}


def video_prompt_readiness(fields, cid):
    """Prompt routing readiness, independent of image review and installed models."""
    if not fields.get("video_prompt", "").strip():
        return False
    try:
        video_spec(fields, cid)
    except ValueError:
        return False
    return True


def validate_request(c, pid, body, cfg):
    """Validate every row before a network request or any queue insertion."""
    requested, entries = body["mode"], body["entries"]
    if requested not in ("rough", "draft", "final", "direct", "project_final"):
        raise ValueError("Unknown render mode")
    if not isinstance(entries, list) or not entries:
        raise ValueError("シーンを選択 / Select scenes")
    modes = []
    for entry in entries:
        if "variations" in entry:
            count = entry["variations"]
            if (requested != "draft" or len(entries) != 1 or entry.get("draft")
                    or type(count) is not int or not 1 <= count <= 4):
                raise ValueError("複数予約は1シーンの1パスで1〜4本を指定 / Choose 1–4 variations for a single pass-1 scene")
        if requested == "direct" and entry.get("draft"):
            raise ValueError("作品サイズでの直接生成は保存済み1パスを使いません / Direct generation starts from scratch or a rough clip")
        if "restart" in entry and type(entry["restart"]) is not bool:
            raise ValueError("Invalid restart choice")
        if entry.get("restart") and any(k in entry for k in ("draft","rough")):
            raise ValueError("Choose continuation or a new generation")
        cid = entry["id"]
        row = c.execute("SELECT * FROM cuts WHERE pid=? AND id=? AND archived=0", (pid, cid)).fetchone()
        if not row:
            raise ValueError("Unknown active cut: " + cid)
        if "end_still" in entry and (not first_last(row) or entry.get("draft") or entry.get("rough")):
            raise ValueError(cid+"：終了候補はFLF2Vの新規生成で選んでください / Choose a last-frame candidate for a new FLF2V render")
        mode = requested
        if requested == "project_final":
            mode = "final" if entry.get("draft") else cfg["default_finish"]
        modes.append(mode)
        if mode == "final":
            explicit = entry.get("restart") or any(k in entry for k in ("still","end_still","rough"))
            parent = entry.get("draft") or (None if explicit or "end_frame" in entry else row["draft_pick"])
            draft = c.execute("SELECT snap FROM clips WHERE pid=? AND cut=? AND job=? AND mode='draft'",
                              (pid, cid, parent)).fetchone()
            if draft:
                video_spec(json.loads(draft["snap"]), cid)
            elif not parent:
                video_spec(json.loads(row["fields"]), cid)
        else:
            video_spec(json.loads(row["fields"]), cid)
    return modes


def stale(snap,f,cfg,audio):
    if snap.get("external"): return False
    # Untimed footage remains usable after a change to the requested shot length.
    if "cutin_ms" in f: return "cutin_ms" not in snap
    try:
        a,b=interval(f,cfg)
        timing=([a,b] not in (snap.get("guide_window"),[snap["a"],snap["b"]]) or cfg["fps"]!=snap["config"]["fps"])
        return timing or audio!=snap["audio"]
    except (ValueError,KeyError):
        return True


def length_changed(snap,f,cfg):
    return "cutin_ms" in f and (snap["config"]["fps"] != cfg["fps"] or
            snap["b"]-snap["a"] != video_format.frame(f["cutin_ms"],cfg["fps"]))


def context_changed(snap,f,cfg):
    if length_changed(snap,f,cfg): return True
    old=snap["config"]
    # Effective guide strengths are compared per stage, after scene overrides.
    model_keys=(old["options"].keys() | cfg["options"].keys()).difference(ltx_config.GUIDE_STRENGTHS)
    if snap.get("generation_method") == "direct":
        size_changed = ltx_config.dimensions(old) != ltx_config.dimensions(cfg)
        model_keys = {key for key in model_keys if not key.startswith(("pass2_", "second_pass_strength_"))
                      and key not in ("pass1_sigmas", "upscale_model_name", "workflow_values")}
        def direct_workflow_values(options):
            return {key:value for key,value in options.get("workflow_values", {}).items() if not key.startswith("node:219:")}
        if direct_workflow_values(old["options"]) != direct_workflow_values(cfg["options"]):
            return True
    elif "render_size" in snap:
        size_changed = list(ltx_config.rough_dimensions(cfg)) != snap["render_size"]
    else:
        size_changed = (ltx_config.dimensions(old) != ltx_config.dimensions(cfg)
                        or old.get("render_scale", 1) != cfg.get("render_scale", 1))
    return (snap["prompt"]!=f.get("video_prompt","") or size_changed or old.get("enhancer") != cfg.get("enhancer")
            or (snap.get("video_profile") or "ltx2-i2v") != ((f.get("video_profile") or "").strip() or "ltx2-i2v")
            or snap.get("video_controls", "") != (f.get("video_controls") or "").strip()
            or any(old[k]!=cfg[k] for k in ("pre_frames","tail_loss_frames","url"))
            or any(old["options"].get(k)!=cfg["options"].get(k) for k in model_keys))


def reviewed_source(cid, job, snapshot, fields):
    """Bind a review to this exact still candidate, including imported image aliases."""
    canonical = f"stills/{cid}_{(job or '')[:12]}.png"
    ref = fields.get("video_source_image", "")
    return canonical if job and ref and ref in {canonical, snapshot.get("source", "")} else ""


def text_input(row):
    # A read-only project from before T2V may not have been opened for migration yet.
    return "t2v" in row.keys() and bool(row["t2v"])


def first_last(row):
    return "flf2v" in row.keys() and int(row["flf2v"] or 0)==1 and not text_input(row)


def check_saved_images(root,snap,cid,draft_job=None):
    for key,label in (("image","開始 / First"),("end_image","終了 / Last")):
        name=snap.get(key)
        if not name:
            continue
        relative=snap.get(key+"_external")
        path=external_media.frame_guide(root,snap,key,draft_job)
        if not path.is_file():
            raise ValueError(f"{cid}：保存時の画像が見つかりません / Missing saved image ({label}): {relative or name}")


def plan_token(plan):
    return hashlib.sha256(json.dumps(plan,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def requested_seed(value):
    if isinstance(value,str) and value.isascii() and value.isdecimal() and len(value)<=16:
        value=int(value)
    if type(value) is not int or not 0<=value<2**53:
        raise ValueError("Seedは0〜9007199254740991の整数を指定してください / Seed must be an integer from 0 to 9007199254740991")
    return value


def generation_plan(c,pid,body,root):
    """Resolve every scene before queueing; random seeds are assigned only on commit."""
    cfg,audio,_=project(c,pid)
    modes=validate_request(c,pid,body,cfg)
    total=None
    cues=timeline.load(c,pid)[0]
    stem_state=vocal_stems.status(c,pid,audio,root)
    entries=[];warnings=[];seen=set()
    for entry,mode in zip(body["entries"],modes):
        cid=entry["id"]
        if cid in seen:raise ValueError("対象シーンが重複 / Duplicate scene: "+cid)
        seen.add(cid)
        row=c.execute("SELECT * FROM cuts WHERE pid=? AND id=? AND archived=0",(pid,cid)).fetchone()
        f=json.loads(row["fields"])
        scene_cfg=video_padding.effective(video_models.scene_config(cfg,row),row)
        requested_model=video_models.config_version(scene_cfg)
        current_reference=video_reference.snapshot(c,pid,row)
        untimed="cutin_ms" in f
        requested_end=entry.get("end_frame")
        if "end_frame" in entry and (untimed or entry.get("draft") or type(requested_end) is not int):
            raise ValueError("本編の新規生成だけ終点を指定できます / Only new timed renders can set an end frame")
        if untimed:
            a,b=0,video_format.frame(f["cutin_ms"],scene_cfg["fps"])
            timing={"cutin_ms":f["cutin_ms"],"audio":""}
            if not b:
                raise ValueError(cid+"：1フレーム以上の生成尺が必要です / Request at least one frame")
        else:
            if total is None:
                if not audio or not (root/"audio"/audio).is_file() or not cues:
                    raise ValueError("原曲とMV用SRTを登録してください / Set the audio and timeline")
                total=round(media.duration(root/"audio"/audio)*cfg["fps"])
            a,b=interval(f,scene_cfg)
            timing={"start":int(f["start_ms"]),"end":int(f["end_ms"]),"audio":audio}
            if requested_end is not None:
                if not a<b<=requested_end<=total:
                    raise ValueError(cid+"：基準終点から曲末までを指定してください / Choose an end between the guide end and song end")
                if requested_end>b:
                    timing.update(guide_window=[a,b],end=round(requested_end*1000/cfg["fps"]))
                    b=requested_end
        if not untimed and (a>=b or b>total):
            raise ValueError(cid+"：音源の範囲・尺を確認 / Cue outside audio or shorter than one frame")
        explicit=entry.get("restart") or any(k in entry for k in ("still","end_still","rough"))
        parent=(entry.get("draft") or (None if explicit or requested_end is not None else row["draft_pick"])) if mode=="final" else None
        if parent:
            draft=c.execute("SELECT * FROM clips WHERE pid=? AND cut=? AND job=? AND mode='draft' AND status='done'",(pid,cid,parent)).fetchone()
            # Keep the adopted render for playback; its latent belongs to the old song interval.
            if draft and not entry.get("draft"):
                old=json.loads(draft["snap"])
                if boundary_timing.fit(draft,f,cfg,audio) or old.get("guide_window") or (untimed and length_changed(old,f,cfg)):
                    parent=None
        if parent:
            if not draft or not draft["cache"] or not project_store.asset_path(root,draft["cache"]).is_file() or not (root/"jobs"/parent/"full.json").is_file():
                raise ValueError(cid+"：採用した1パスの中間データがありません。1パスを作り直すか採用を解除してください / Select a draft with a saved checkpoint, or clear its choice")
            snap=json.loads(draft["snap"]);snap.update(video_spec(snap,cid))
            if not snap.get("t2v"):
                check_saved_images(root,snap,cid,parent)
            snap["config"]=project_store.runtime_config(snap["config"],"video")
            fit=boundary_timing.fit(draft,f,cfg,audio)
            if boundary_timing.insufficient(draft):
                raise ValueError(cid+"：結合後の尺が足りません。1パスを作り直してください / Render a longer first pass")
            if stale(snap,boundary_timing.origin_fields(f,fit),cfg,audio):
                raise ValueError(cid+"：音源または区間が変更済み。1パスを作り直してください / Render a new draft for the current timing")
            reference=snap.get("video_reference",{})
            video_reference.check(reference,snap["config"],root,cid)
            if reference.get("enabled") and video_models.config_version(snap["config"]) == "2.5":
                snap["video_reference"]=video_reference.finish_reference(
                    reference,video_reference.settings(row),cfg["models"]["2.5"]["options"])
            # Keep review tokens stable. The original graph is a pass 1 checkpoint,
            # not a request to reuse its pass 2 noise.
            snap["pass2_seed"]=None
            saved_cfg=snap["config"]
            guide_changed=vocal_stems.guide_changed(snap,vocal_stems.selected(row),stem_state)
            scale_changed=(saved_cfg.get("render_scale",1)!=scene_cfg["render_scale"]
                           or ltx_config.dimensions(saved_cfg)!=ltx_config.dimensions(scene_cfg)
                           or ltx_config.pass1_dimensions(saved_cfg)!=ltx_config.pass1_dimensions(scene_cfg))
            snap.pop("handles",None)
            entries.append({"id":cid,"mode":mode,"route":"draft","source":parent,"snap":snap,"timing_fit":fit,"current_reference":video_reference.effective(current_reference,scene_cfg),"current_padding":video_padding.values(scene_cfg),"scale_changed":scale_changed,"guide_changed":guide_changed,"requested_model":requested_model,"current_t2v":text_input(row)})
            entries[-1]["length_changed"] = length_changed(snap,f,cfg) or (not untimed and [a,b]!=[snap["a"],snap["b"]])
            entries[-1]["pair_changed"] = bool(snap.get("end_still") or first_last(row)) and (
                bool(snap.get("end_still"))!=first_last(row) or snap.get("end_still")!=row["end_chosen"] or snap["still"]!=row["chosen"])
            continue
        rough_id=(entry.get("rough") or (None if explicit else row["rough_pick"])) if mode in ("draft","final","direct") else None
        still=entry.get("still") or row["chosen"];seed=None
        t2v=text_input(row) and not entry.get("still")
        flf=first_last(row)
        end=entry.get("end_still",row["end_chosen"]) if flf else None
        if rough_id:
            rough=c.execute("SELECT * FROM clips WHERE pid=? AND cut=? AND job=? AND mode='rough' AND status='done'",(pid,cid,rough_id)).fetchone()
            if not rough:raise ValueError(cid+"：完成したラフを選択してください / Choose a completed rough clip")
            original=json.loads(rough["snap"])
            if not untimed and not entry.get("rough") and (boundary_timing.fit(rough,f,cfg,audio) or original.get("guide_window")):
                rough_id=None
            elif (not untimed and requested_end is None and original.get("guide_window")
                  and not stale(original,f,cfg,audio) and original["b"]<=total):
                timing.update(guide_window=[a,b],end=original["end"])
                b=original["b"]
        if rough_id:
            still,seed=original["still"],original["seed"]
            t2v=original.get("t2v",False)
            end=original.get("end_still")
            flf=bool(end)
            scene_cfg=video_padding.effective(video_models.scene_config(cfg,row,video_models.config_version(original["config"])),row)
        if mode == "direct":
            scene_cfg["render_scale"] = 1
            scene_cfg.pop("render_pass1_size", None)
        image="";still_snapshot={}
        if not f.get("video_prompt","").strip():
            raise ValueError(cid+"：動画プロンプトを入力してください / Enter a video prompt")
        if not t2v:
            take=c.execute("SELECT image,snapshot FROM takes WHERE pid=? AND cut=? AND job=? AND status IN ('done','imported')",(pid,cid,still)).fetchone()
            if not take or not take["image"] or not external_media.candidate_path(root,"images",take["image"],take["snapshot"]).is_file():
                raise ValueError(cid+"：開始画像を採用するかT2Vを選んでください / Choose a still or select T2V")
            image=take["image"]
            still_snapshot=json.loads(take["snapshot"])
        snap={"config":scene_cfg,**timing,"a":a,"b":b,
              "seed":seed,"prompt":f["video_prompt"],"t2v":t2v,"still":still,"image":image,**video_spec(f,cid)}
        if flf:
            last=c.execute("SELECT image,snapshot FROM takes WHERE pid=? AND cut=? AND job=? AND status IN ('done','imported')",(pid,cid,end)).fetchone()
            if not last or not last["image"]:
                raise ValueError(cid+"：終了画像を採用してください / Choose a last frame")
            snap.update(end_still=end,end_image=last["image"])
            imported_end=json.loads(last["snapshot"]).get("external")
            if imported_end: snap["end_image_external"]=imported_end["path"]
        video_reference.check(current_reference,scene_cfg,root,cid)
        if not untimed and vocal_stems.selected(row):
            snap["vocal_stem"]=vocal_stems.require_stem(stem_state,cid)
        imported=still_snapshot.get("external")
        if imported: snap["image_external"]=imported["path"]
        if flf: check_saved_images(root,snap,cid)
        snap["video_reference"]=video_reference.for_stage(video_reference.for_model(current_reference,scene_cfg),mode)
        source=reviewed_source(cid,still,still_snapshot,f)
        snap.update(video_source_image=source,reviewed=bool(source),video_direction_ja=f.get("video_direction_ja",""))
        if rough_id:snap["source_rough"]=rough_id
        if mode == "direct":
            snap.update(generation_method="direct", render_size=list(ltx_config.dimensions(scene_cfg)), steps=8)
        if mode=="rough":
            scene_cfg["render_scale"]=1
            scene_cfg.pop("render_pass1_size",None)
            snap["render_size"]=list(ltx_config.rough_dimensions(scene_cfg))
        entries.append({"id":cid,"mode":mode,"route":"rough" if rough_id else "new","source":rough_id or "","snap":snap,"requested_model":requested_model,"current_t2v":text_input(row)})
        if rough_id:
            entries[-1]["pair_changed"] = (flf!=first_last(row) or (flf and (end!=row["end_chosen"] or still!=row["chosen"])))
        if mode=="final":
            snap["pass2_seed"]=None
            unused=[]
            for r in c.execute("SELECT job,snap FROM clips WHERE pid=? AND cut=? AND mode='draft' AND status='done' ORDER BY n",(pid,cid)):
                saved=json.loads(r["snap"])
                if not stale(saved,f,cfg,audio) and not length_changed(saved,f,cfg) and (untimed or saved["b"]==b):
                    unused.append(r["job"])
            if unused:warnings.append({"id":cid,"drafts":unused})
    if total is not None:
        fps=cfg["fps"]
        for item in entries:
            snap=item["snap"]
            if "cutin_ms" in snap:continue
            a,b=snap["a"],snap["b"]
            if not 0<=a<b<=total:
                raise ValueError(item["id"]+"：生成区間が曲の範囲外です / Render outside song")
            item["span"]=dict(start=a,end=b,total=total,fps=fps,
                              crossed=[cue["id"] for cue in cues if cue["id"]!=item["id"] and
                                       video_format.frame(cue["start"],fps)<b and video_format.frame(cue["end"],fps)>a])
    plan={"mode":body["mode"],"entries":entries,"warnings":warnings}
    # Verify the inputs the dialog originally showed before binding its one-run edits.
    if body.get("base_plan_token") and plan_token(plan)!=body["base_plan_token"]:
        raise ValueError("生成条件が変更されました。確認画面を開き直してください / Generation inputs changed; reopen the review")
    for requested,item in zip(body["entries"],entries):
        if requested.get("variations",1)>1:
            item["variations"]=requested["variations"]
        if "seed" in requested:
            if item["route"]=="draft":
                raise ValueError("保存済み1パスのSeedは変更できません / The saved pass 1 seed is fixed")
            item["snap"]["seed"]=requested_seed(requested["seed"])
        if "pass2_seed" in requested:
            if item["mode"]!="final":
                raise ValueError("第2パスを生成するときだけ指定できます / Pass 2 seed requires a finish")
            item["snap"]["pass2_seed"]=requested_seed(requested["pass2_seed"])
    plan["token"]=plan_token(plan)
    return plan


def generation_summary(plan):
    return {"mode":plan["mode"],"token":plan["token"],"warnings":[x["id"] for x in plan["warnings"]],
            "entries":[{"id":x["id"],"mode":x["mode"],"route":x["route"],"source":x["source"],"seed":x["snap"]["seed"],
                        "variations":x.get("variations",1),
                        "pass2_seed":x["snap"].get("pass2_seed"),"cutin_ms":x["snap"].get("cutin_ms"),"span":x.get("span"),
                        "length_changed":x.get("length_changed",False),
                        "use_vocals":bool(x["snap"].get("vocal_stem")),"guide_changed":x.get("guide_changed",False),
                        "model":video_models.config_version(x['snap']['config']),"requested_model":x['requested_model'],
                        "model_changed":video_models.config_version(x['snap']['config'])!=x['requested_model'],
                        "scale":x["snap"]["config"].get("render_scale",1),
                        "size":ltx_config.dimensions(x["snap"]["config"]),
                        "scale_changed":x.get("scale_changed",False),
                        "t2v":bool(x['snap'].get('t2v')),
                        "flf2v":bool(x['snap'].get('end_still')), "pair_changed":x.get("pair_changed",False),
                        "input_changed":x['route'] in ('rough','draft') and bool(x['snap'].get('t2v'))!=x['current_t2v'],
                        "reference":video_reference.clip_reference(x['snap'],x['mode']),
                        "reference_changed":x['route']=='draft' and x['current_reference']!=video_reference.clip_reference(x['snap'],'final'),
                        "padding":video_padding.values(x['snap']['config']),"fps":x['snap']['config']['fps'],
                        "padding_changed":x['route']=='draft' and x['current_padding']!=video_padding.values(x['snap']['config'])} for x in plan["entries"]]}


def confirm_generation(plan,body):
    if body.get("plan_token") and body["plan_token"]!=plan["token"]:
        raise ValueError("採用・プロンプト・設定が変更されました。生成内容を確認し直してください / Generation inputs changed; review the plan again")
    if any(x["route"] in ("rough","draft") and bool(x["snap"].get("t2v"))!=x["current_t2v"] for x in plan["entries"]) and (
            body.get("acknowledge_input") is not True or body.get("plan_token")!=plan["token"]):
        raise ValueError("元の候補と現在の入力方式が異なります。生成内容を確認してください / Review the original candidate's input mode")
    if any(video_models.config_version(x['snap']['config'])!=x['requested_model'] for x in plan['entries']) and (
            body.get('acknowledge_model') is not True or body.get('plan_token')!=plan['token']):
        raise ValueError("元の動画とシーンの指定モデルが異なります。生成内容を確認してください / Review the different continuation model")
    if plan["warnings"] and (body.get("acknowledge_unadopted") is not True or body.get("plan_token")!=plan["token"]):
        raise ValueError("未採用の1パス候補があります。生成内容の確認が必要です / Review existing unadopted pass-1 candidates: "+", ".join(x["id"] for x in plan["warnings"]))


def queue_policy(c,pid):
    # Older projects may be opened read-only before schema initialization.
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='video_queue_policy'").fetchone():
        row=c.execute("SELECT policy FROM video_queue_policy WHERE pid=?",(pid,)).fetchone()
        if row:
            return row[0]
    return "auto"


def decorate(c,pid,cuts,root,missing_candidates):
    cfg,audio,name=project(c,pid)
    stem_state=vocal_stems.status(c,pid,audio,root)
    cues,path,rev,undo=timeline.load(c,pid)
    plan=cut_plan.status(c,pid,cues,rev)
    nums={x["id"]:x["num"] for x in cues}
    rows={r["id"]:r for r in c.execute("SELECT * FROM cuts WHERE pid=?",(pid,))}
    boundaries=scene_transition.boundaries(cues,cfg["fps"],rows)
    configs={cid:video_padding.effective(video_models.scene_config(cfg,r),r) for cid,r in rows.items()}
    references={cid:video_reference.effective(video_reference.snapshot(c,pid,r),configs[cid]) for cid,r in rows.items()}
    by_id={x["id"]:x for x in cuts}
    sources={r["job"]:json.loads(r["snapshot"]).get("source","") for r in c.execute(
        "SELECT t.job,t.snapshot FROM takes t JOIN cuts s ON s.chosen=t.job WHERE s.pid=? AND t.status='imported'",(pid,))}
    for s in cuts:
        s["reviewed"]=bool(reviewed_source(s["id"], s["chosen"], {"source": sources.get(s["chosen"], "")}, s["f"]))
        s["video_prompt_ready"]=video_prompt_readiness(s["f"],s["id"])
        r=rows[s["id"]]
        s.update(rough=r["rough_pick"],draft=r["draft_pick"],final=r["final_pick"],num=nums.get(s["id"]),clips=[])
        s['video_padding']={'overrides':video_padding.overrides(r),'effective':video_padding.values(configs[s['id']])}
        s['color']=scene_color.read(r)
        s['boundary']=boundaries.get(s['id'])
        s['video_model']={'override':video_models.override(r),'effective':video_models.config_version(configs[s['id']])}
        s['ltx_enhancer']=prompt_enhancer.scene_value(r,"ltx_enhancer")
        s["video_scale"]=configs[s["id"]]["render_scale"]
        s["saved_video_scale"]=video_models.saved_scale(r)
        s['video_reference']=video_reference.settings(r)
        s['t2v']=text_input(r)
        s['use_vocals']=vocal_stems.selected(r)
    for r in c.execute("SELECT * FROM clips WHERE pid=? AND status!='deleted' ORDER BY n DESC",(pid,)):
        snap=json.loads(r["snap"])
        s=by_id[r["cut"]]
        card={"job":r["job"],"mode":r["mode"],"status":r["status"],"created_us":(r["created"] or 0)//1000}
        if ("videos",r["job"]) in missing_candidates:
            card["missing_file"]=True
        if "cutin_ms" in snap:
            card.update(cutin_ms=snap["cutin_ms"],length_changed=length_changed(snap,s["f"],cfg))
        fit=boundary_timing.fit(r,s["f"],cfg,audio)
        if fit:card["timing_fit"]=fit
        if boundary_timing.insufficient(r):card["short"]=True
        if snap.get("guide_window"):
            card["extended_frames"]=snap["b"]-snap["a"]
        handles=media.available_handles(root/"videos"/(r["job"]+".mp4"),snap.get("handles"))
        if handles:card["handles"]=handles
        if r["status"] == "running":
            card["started_at"] = r["started_at"] if "started_at" in r.keys() else None
        if "slow" in snap:
            s["clips"].append({**card,"slow":snap["slow"],"size":snap["slow"]["size"],
                               "detail":r["detail"],"elapsed_ms":r["elapsed_ms"],"fps":snap["slow"]["fps"],
                               "stale":not fit and stale(snap,s["f"],cfg,audio)})
            continue
        if "face_repair" in snap:
            repair = snap["face_repair"]
            if repair.get("method") in face_repair.METHODS.values() and "qwen_prompt" not in repair:
                repair["qwen_prompt"] = face_repair.redraw_prompt(repair)
            s["clips"].append({**card,"repair":repair,
                               "parent":r["parent"],"model":video_models.config_version(snap["config"]) if snap.get("config") else "?",
                               "detail":r["detail"],"elapsed_ms":r["elapsed_ms"],
                               "stale":not fit and stale(snap,s["f"],cfg,audio)})
            continue
        if "external" in snap:
            asset=snap["external"]
            s["clips"].append({**card,"external":asset,
                               "size":[asset["width"],asset["height"]],"stale":bool(card.get("missing_file"))})
            continue
        stage=snap.get("generation_method",r["mode"])
        reference=video_reference.clip_reference(snap,stage)
        s["clips"].append({**card,"parent":r["parent"],"detail":r["detail"],
                           "seed":snap["seed"],"source":snap["still"],"t2v":bool(snap.get("t2v")),"stale":not fit and stale(snap,s["f"],cfg,audio),
                           "end_still":snap.get("end_still"),
                           "source_rough":snap.get("source_rough",""),
                           "generation_method":snap.get("generation_method"),
                           "size":snap.get("render_size"),"steps":snap.get("steps"),"elapsed_ms":r["elapsed_ms"],
                           "padding":video_padding.values(snap['config']),"fps":snap['config']['fps'],
                           "model":video_models.config_version(snap['config']),
                           "scale":snap["config"].get("render_scale",1),
                           "reference":reference,
                           "use_vocals":bool(snap.get("vocal_stem")),
                           "changed":vocal_stems.guide_changed(snap,s["use_vocals"],stem_state) or context_changed(snap,s["f"],configs[s['id']]) or reference!=video_reference.for_stage(references[s['id']],stage),
                           "cached":bool(r["cache"] and project_store.asset_path(root,r["cache"]).is_file() and (root/"jobs"/r["job"]/"full.json").is_file())})
    exports=[dict(r) for r in c.execute("SELECT * FROM exports WHERE pid=? ORDER BY status='running' DESC,rowid DESC LIMIT 5",(pid,))]
    last_final=c.execute("SELECT * FROM exports WHERE pid=? AND mode='final' ORDER BY rowid DESC LIMIT 1",(pid,)).fetchone()
    final_output=dict(last_final) if last_final else None
    for item in exports+([final_output] if final_output else []):
        output_path=export_path(root,item['mode'],item['job'])
        ctx=project_store.current()
        item['path']=ctx.paths.relative(output_path) if ctx and ctx.id else str(output_path)
        item['available']=item['status']=='done' and output_path.is_file()
        if item["status"] == "running":
            item["cancelling"] = item["detail"] == CANCEL_EXPORT
            item["cancellable"] = not item["cancelling"] and item["detail"] != media.VERIFY_EXPORT
            if item["mode"]=="final":
                with _export_lock:
                    item["progress"]=_export_progress.get((pid,item["job"]))
    cuts[:]=[x for x in cuts if not rows[x["id"]]["archived"]]
    post=postprocess.decorate(c,pid,cuts,root)
    windows=frame_windows(((scene["id"],scene["f"]) for scene in cuts),cfg)
    for scene in cuts:
        for clip in scene["clips"]:
            if clip.get("short"):clip["stale"]=True
        scene["frame_window"]=windows.get(scene["id"])
        scene["preview_source"]=preview_selection.source(scene)
    pass1_sizes={scale:ltx_config.pass1_dimensions({**cfg,"render_scale":scale}) for scale in ltx_config.render_scales(cfg)}
    last_shift=c.execute("SELECT json_extract(previous,'$.moves[#-1]') FROM timelines WHERE pid=?",(pid,)).fetchone() if undo else None
    last=json.loads(last_shift[0]) if last_shift and last_shift[0] else None
    return {"cfg":cfg,"resolutionPresets":ltx_config.RESOLUTION_PRESETS,"pass1Sizes":pass1_sizes,"roughSize":ltx_config.rough_dimensions(cfg),"audio":name,"audioKey":audio,"revision":rev,"srtPath":path,"undo":undo,"undoBoundary":last[:2] if isinstance(last,list) else None,"undoCut":last["kind"] if isinstance(last,dict) else None,"exports":exports,"final_output":final_output,"gpu":gpu.status(c),
            "plan":plan,"postprocess":post,"vocals":stem_state,"faceRepairPrompts":face_repair.prompt_defaults(),
            "queuePolicy":queue_policy(c,pid)}


def enqueue(c,pid,body,root,checked_cfg=None):
    plan=generation_plan(c,pid,body,root);confirm_generation(plan,body)
    cfg,audio,_=project(c,pid)
    if checked_cfg is not None and cfg != checked_cfg:
        raise ValueError("設定が変わりました。もう一度試写してください / Settings changed. Try rendering again.")
    def insert(cid,kind,parent,snap,fit=None):
        job=uuid.uuid4().hex
        c.execute("INSERT INTO clips(pid,cut,job,mode,parent,status,snap,created,timing_fit) VALUES(?,?,?,?,?,'queued',?,?,?)",
                  (pid,cid,job,kind,parent,json.dumps(snap,ensure_ascii=False),time.time_ns(),json.dumps(fit) if fit else None))
        return job
    for entry in plan["entries"]:
        cid,snap=entry["id"],entry["snap"]
        mode=entry["mode"]
        parent=entry["source"] if entry["route"]=="draft" else None
        if parent is None:
            if snap["seed"] is None:snap["seed"]=secrets.randbelow(2**53)
            if mode=="final":
                draft={**snap,"video_reference":video_reference.for_stage(snap["video_reference"],"draft")}
                draft.pop("pass2_seed")
                parent=insert(cid,"draft",None,draft)
        if mode=="final" and snap["pass2_seed"] is None:
            snap["pass2_seed"]=secrets.randbelow(2**53)
        insert(cid,"final" if mode=="direct" else mode,parent,snap,entry.get("timing_fit"))
        # Only the first draft inherits the rough seed or the explicit override.
        if "variations" in entry:
            used={snap["seed"]}
            while len(used)<entry["variations"]:
                seed=secrets.randbelow(2**53)
                if seed in used:continue
                used.add(seed)
                insert(cid,"draft",None,{**snap,"seed":seed})
    return {"count":sum(item.get("variations",1) for item in plan["entries"])}


def render(s,row,server=None):
    snap=json.loads(row["snap"])
    if "face_repair" in snap:
        import face_repair
        return face_repair.render(s,row,server or project_store.runtime_config(snap["config"],"video")["url"])
    video_spec(snap, row["cut"])
    stage=snap.get("generation_method",row["mode"])
    if stage=="final":
        with s.db(read_only=True) as c:
            parent=c.execute("SELECT status,snap FROM clips WHERE pid=? AND job=?",(row["pid"],row["parent"])).fetchone()
        if not parent or parent[0]!="done":
            raise ValueError("元の1パス生成が完了していません / The source pass-1 generation did not complete")
        inherited = json.loads(parent[1]).get("prompt_enhancement")
        if inherited:
            snap["prompt_enhancement"] = inherited
            s.update_job("clips", row["job"], snap=json.dumps(snap,ensure_ascii=False))
    started=time.monotonic()
    def report(msg):
        s.update_job("clips", row["job"], detail=msg)
    flags = {}
    if snap["config"].get("enhancer") and stage != "final":
        flags["on_enhanced"] = lambda: s.update_job("clips", row["job"], snap=json.dumps(snap,ensure_ascii=False))
    temp,cache,steps=video_models.require_ltx().execute(s.DATA,row["job"],stage,row["parent"],snap,report,server,**flags)
    if cache and project_store.MANAGER:
        cache=project_store.current().paths.relative(cache)
    if row["mode"]=="rough":
        snap["steps"]=steps
    report("動画の寸法・尺を確認して保存 / Checking and saving video")
    verify_clip(temp, row["mode"], snap)
    os.replace(temp,s.DATA/"videos"/(row["job"]+".mp4"))
    s.update_job("clips", row["job"], status="done", cache=cache, elapsed_ms=round((time.monotonic()-started)*1000),
                 snap=json.dumps(snap,ensure_ascii=False), detail="")


def verify_clip(path, mode, snap):
    if mode == "rough":
        size = snap["render_size"]
    elif mode == "draft":
        size = ltx_config.pass1_dimensions(snap["config"])
    else:
        size = ltx_config.dimensions(snap["config"])
    expected = (*size, snap["b"] - snap["a"])
    actual = media.inspect_clip(path)
    if actual != expected:
        raise ValueError(f"出力の寸法・フレーム数が一致しません / Unexpected output: {actual}, expected {expected}")


def pick(c,pid,body):
    r=c.execute("SELECT mode,cut,timing_fit FROM clips WHERE pid=? AND job=? AND status='done'",(pid,body["job"])).fetchone()
    if not r:
        raise ValueError("完成候補を選択 / Choose a completed take")
    key={"rough":"rough_pick","draft":"draft_pick","final":"final_pick"}[r["mode"]]
    if not body.get("clear") and boundary_timing.insufficient(r):
        raise ValueError("結合後の尺で再生成してください / Render the merged interval")
    if body.get("clear"):
        c.execute("UPDATE cuts SET "+key+"=NULL WHERE pid=? AND id=? AND "+key+"=?",(pid,r["cut"],body["job"]))
    else:
        c.execute("UPDATE cuts SET "+key+"=? WHERE pid=? AND id=?",(body["job"],pid,r["cut"]))


def choose_latest(c,pid,mode,root,ids=None):
    """Adopt newest usable completed clips, preserving decisions for each mode."""
    key={"rough":"rough_pick","draft":"draft_pick","final":"final_pick"}.get(mode)
    if not key:
        raise ValueError("動画の種類を選択 / Choose a video type")
    cuts={r["id"]:r for r in c.execute("SELECT * FROM cuts WHERE pid=? AND archived=0",(pid,))}
    if ids is None:
        cuts={cid:r for cid,r in cuts.items() if "cutin_ms" not in json.loads(r["fields"])}
    else:
        if not isinstance(ids,list) or not ids or any(not isinstance(x,str) or x not in cuts for x in ids):
            raise ValueError("対象シーンを確認 / Select active scenes in this project")
        cuts={cid:cuts[cid] for cid in dict.fromkeys(ids)}
    pending={cid:r for cid,r in cuts.items() if not r[key]}
    cfg,audio,_=video_format.read_project(c,pid)
    chosen=[]
    for clip in c.execute("SELECT * FROM clips WHERE pid=? AND mode=? AND status='done' ORDER BY n DESC",(pid,mode)).fetchall():
        row=pending.get(clip["cut"])
        if row is None or not external_media.candidate_path(root,"videos",clip["job"]+".mp4",clip["snap"]).is_file():
            continue
        fields=json.loads(row["fields"])
        if boundary_timing.insufficient(clip) or stale(json.loads(clip["snap"]),fields,cfg,audio) and not boundary_timing.fit(clip,fields,cfg,audio):
            continue
        if c.execute("UPDATE cuts SET "+key+"=? WHERE pid=? AND id=? AND "+key+" IS NULL",
                     (clip["job"],pid,row["id"])).rowcount:
            chosen.append(row["id"])
        pending.pop(row["id"])
    return {"count":len(chosen),"ids":chosen,"mode":mode}


def take_audio(s,pid,name,raw):
    suffix=Path(name).suffix.lower()
    if suffix not in (".mp3",".wav",".flac",".m4a",".ogg",".aac"):
        raise ValueError("Unsupported audio type")
    key=hashlib.sha256(raw).hexdigest()+".wav"
    dest=s.DATA/"audio"/key
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            src=Path(tmp)/("input"+suffix)
            src.write_bytes(raw)
            media.normalize(src,dest)
    with s.db() as c:
        cfg,_,_=project(c,s.project(c,pid))
        store_project(c,pid,cfg,key,name)
    project_store.preserve_input(name,raw,"inputs/audio")


def bundle_choices(z, prefix, rows, max_seed):
    """Read optional provenance bound to the exact cut/image pair, never as live settings."""
    path = prefix + "choices.json"
    if path not in z.namelist():
        return {}
    try:
        records = json.loads(z.read(path).decode("utf-8-sig"))
    except (ValueError, UnicodeError) as exc:
        raise ValueError("choices.json：生成履歴を読み取れません / Invalid generation history") from exc
    if not isinstance(records, list):
        raise ValueError("choices.json：履歴の配列が必要です / Expected a history list")
    selected = {(row["cut_id"],field): row.get(field,"") for row in rows
                for field in adopted_image_fields(row)}
    choices = {}
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("choices.json：履歴の形式が不正です / Invalid history entry")
        field = "selected_end_image" if "selected_end_image" in record else "selected_image"
        cid, image = record.get("cut_id"), record.get(field)
        if (not isinstance(cid, str) or (cid,field) not in selected or (cid,field) in choices
                or (field=="selected_end_image" and "selected_image" in record)
                or not isinstance(image, str) or not image
                or image.replace("\\", "/") != selected[cid,field].replace("\\", "/")):
            raise ValueError(f"choices.json：カット・採用画像の対応が不正です / Invalid cut/image binding: {cid}")
        for key in ("seed", "edit_seed"):
            seed = record.get(key)
            if seed is not None and (type(seed) is not int or not 0 <= seed <= max_seed):
                raise ValueError(f"choices.json {cid}: Invalid {key}")
        for key in ("f", "config"):
            if key in record and not isinstance(record[key], dict):
                raise ValueError(f"choices.json {cid}: Invalid {key}")
        if "f" in record and not all(isinstance(v, str) for v in record["f"].values()):
            raise ValueError(f"choices.json {cid}: Invalid snapshot fields")
        if record.get("f", {}).get("cut_id", cid) != cid:
            raise ValueError(f"choices.json {cid}: Snapshot cut_id differs")
        for key in ("names", "blobs"):
            if key in record and (not isinstance(record[key], list)
                                  or not all(isinstance(v, str) for v in record[key])):
                raise ValueError(f"choices.json {cid}: Invalid {key}")
        choices[cid,field] = record
    return choices


def bundle_references(s,c,pid,archive,prefix,preview,created):
    from PIL import Image, UnidentifiedImageError
    formats={".png":"PNG",".jpg":"JPEG",".jpeg":"JPEG",".webp":"WEBP"}
    names=set()
    for member in archive.infolist():
        if not member.filename.startswith(prefix+"refs/") or member.is_dir():
            continue
        name=member.filename.rsplit("/",1)[-1]
        expected=formats.get(Path(name).suffix.lower())
        if not expected or name.startswith("._"):
            continue
        if name in names or Path(name).name!=name or "\\" in name:
            raise ValueError("参照画像名を一意にしてください / Ambiguous reference filename: "+name)
        data=archive.read(member)
        try:
            with Image.open(io.BytesIO(data)) as im:
                if im.format!=expected:
                    raise ValueError("参照画像の拡張子と形式が異なります / Reference format mismatch: "+name)
                im.verify()
        except (UnidentifiedImageError,OSError,SyntaxError) as exc:
            raise ValueError("参照画像を開けません / Invalid reference image: "+name) from exc
        s.asset(c,pid,name,data,preview=preview,created=created,keep_existing=True)
        names.add(name)
    return len(names)


def adopted_image_fields(row):
    return ("selected_image","selected_end_image") if row.get("video_input_mode")=="flf2v" else ("selected_image",)


def bundle(s,c,pid,raw,*,preview=False,confirmation=None,created=None,initial=False):
    """Preview uses a disposable database. Apply uses the caller's project transaction."""
    import cutins
    import still_settings
    cut_plan.require_linked(c,pid)
    from PIL import Image
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if sum(i.file_size for i in z.infolist())>1024**3 or len(z.namelist())>10000:
            raise ValueError("ZIP too large")
        files=[n for n in z.namelist() if n.rsplit("/",1)[-1]=="cuts.csv"]
        if len(files)!=1:
            raise ValueError("ZIP: cuts.csv が1つ必要です / Expected one cuts.csv")
        prefix=files[0][:-8]
        completed=not initial and prefix+"choices.json" in z.NameToInfo
        rows=s.parse_input(z.read(files[0]).decode("utf-8-sig"),completed=completed)
        extras=cutins.planning_rows(s,z,prefix,rows,completed=completed)
        settings,image_settings=video_models.planning_settings(z,prefix,rows+extras)
        choices = bundle_choices(z, prefix, rows+extras, s.MAX_SEED)
        def count(table,condition="1"):
            return c.execute(f"SELECT count(*) FROM {table} WHERE pid=? AND {condition}",(pid,)).fetchone()[0]
        # Only the main song is replaceable. A separate sheet can add cut-ins.
        main="json_extract(fields,'$.cutin_ms') IS NULL"
        song_rows="cut IN (SELECT id FROM cuts WHERE "+main+")"
        live=song_rows+" AND status!='deleted'"
        current={"scenes":count("cuts",main), "images":count("takes",live),
                 "videos":count("clips",live), "upscales":count("post_jobs",live+" AND kind='clip'")}
        replacing=bool(current["scenes"])
        supplement=initial and replacing
        ready=timeline.production_scene_ids(c,pid) if supplement else set()
        has_timeline=supplement and bool(timeline.load(c,pid)[2])
        srt_only=has_timeline and not ready
        # Project defaults belong to the first plan, not to subsequent supplements
        # or a destructive replacement of the main sheet in an existing project.
        apply_settings=((settings is not None or image_settings is not None) and (not replacing or srt_only)
                        and not count("cuts","video_model<>'' OR json_extract(fields,'$.cutin_ms') IS NOT NULL"))
        images=[(r,field,r[field]) for r in rows+extras for field in adopted_image_fields(r) if r.get(field)]
        if initial and images:
            raise ValueError("採用画像を含むZIPは「完成画像セットZIPを開く」で読み込めます / Use Open cut bundle ZIP for adopted stills")
        if supplement:
            existing={r[0] for r in c.execute("SELECT id FROM cuts WHERE pid=? AND "+main,(pid,))}
            if existing!={r["cut_id"] for r in rows}:
                raise ValueError("ZIPと作品のシーンIDが一致しません / Scene IDs differ from the project")
        token=None
        if preview or confirmation is not None:
            revision=c.execute("SELECT revision FROM project_meta WHERE id=1").fetchone()[0]
            token=hashlib.sha256(f"{pid}:{revision}:".encode()+hashlib.sha256(raw).digest()).hexdigest()
        if confirmation is not None and confirmation!=token:
            raise ValueError("確認後に作品またはZIPが変わりました。もう一度ZIPを選択してください / Project or ZIP changed; review it again")
        if replacing and not supplement:
            if not preview and confirmation is None:
                raise ValueError("現在のシーンの置き換えを先に確認してください / Review replacement first")
            timeline.require_idle(c,pid)
            if count("exports","status IN ('queued','running')"):
                raise ValueError("書き出し完了までお待ちください / Wait for the export to finish")
            import edit_store
            if edit_store.protected_jobs(c, replacing=True):
                raise ValueError("MV編集または編集履歴で使用中の素材があります。先にMV編集を空にして履歴を消去してください / Clear the MV edit and its history before replacing sources")
            for table in ("takes","clips"):
                c.execute("DELETE FROM "+table+" WHERE pid=? AND "+song_rows,(pid,))
            c.execute("DELETE FROM post_jobs WHERE pid=? AND kind='clip' AND "+song_rows,(pid,))
            for table in ("exports","timelines","cut_plans"):
                c.execute("DELETE FROM "+table+" WHERE pid=?",(pid,))
            c.execute("DELETE FROM cuts WHERE pid=? AND "+main,(pid,))
        references=bundle_references(s,c,pid,z,prefix,preview,created)
        planned=rows
        if supplement:
            # Fill untouched cues if the SRT was imported before the planning ZIP.
            planned=[r for r in rows if r["cut_id"] not in ready] if has_timeline else []
        if apply_settings and image_settings is not None:
            still_settings.apply(c,image_settings)
        if apply_settings and settings is not None:
            cfg,audio,name=project(c,pid)
            if "default_model" in settings:
                cfg=video_models.select_default(cfg,settings["default_model"])
            cfg.update({k:settings[k] for k in video_models.DEFAULT_KEYS if k in settings and k!="default_model"})
            store_project(c,pid,cfg,audio,name)
        if planned:
            if initial:
                names={r[0] for r in c.execute("SELECT name FROM refs WHERE pid=?",(pid,))}
                for row in planned:
                    if row.get("video_input_mode")=="flf2v":
                        for name in json.loads(row.get("end_reference_assets") or "[]"):
                            if name not in names:
                                raise ValueError(f"{row['cut_id']}：終了画像の参照素材がありません / Missing last-frame reference: {name}")
            s.merge(c,pid,planned,initialize_canvas=not replacing or apply_settings,preview=preview,completed=completed)
        details={}
        if extras:
            info=cutins.register_planned(s,c,pid,extras,preview=preview,completed=completed,initial=initial)
            keep=set(info["kept"])
            images=[item for item in images if item[0]["cut_id"] not in keep]
            details["cutins"]=info
            if initial:
                refs={r[0] for r in c.execute("SELECT name FROM refs WHERE pid=?",(pid,))}
                for row in extras:
                    if row["cut_id"] in keep:
                        continue
                    if (row["video_input_mode"]!="t2v" and row["image_method"]!="direct"
                            and row["image_profile"] in (*still_settings.MODELS,still_settings.INHERIT) and not s.guess_bindings(row,refs)):
                        raise ValueError(f"{row['cut_id']}：開始画像の参照先を確認 / Missing start-frame reference")
                    required=json.loads(row.get("end_reference_assets") or "[]") if row["video_input_mode"]=="flf2v" else []
                    if row.get("video_msr_reference"):
                        required.append(row["video_msr_reference"])
                    for name in required:
                        if name not in refs:
                            raise ValueError(f"{row['cut_id']}：参照素材がありません / Missing reference: {name}")
        if image_settings is not None:
            prefs=still_settings.preferences(c)
            details["image_settings"]={"applied":apply_settings,"specified":list(image_settings),
                "source":image_settings.get("source"), "warnings":s.still_warnings(c,pid),
                "values":{k:prefs[k] for k in ("default_model","qwen_enhancer","anima_adapter","anima_enhancer","gpt_preset")}}
        if settings is not None:
            overrides={}
            if apply_settings:
                for cid,scene in settings.get("scenes",{}).items():
                    video_models.save_scene(c,pid,cid,scene["override"],"")
                    overrides[cid]=scene["override"]
            details["video_settings"]={"applied":apply_settings, "scenes":overrides,
                "specified":[k for k in video_models.DEFAULT_KEYS if k in settings],
                "values":video_models.project_defaults(project(c,pid)[0])}
        for f,field,name in images:
            member=prefix+name.replace("\\","/")
            if member not in z.NameToInfo:
                raise ValueError("ZIP内に画像がありません / Missing image: "+name)
            data=z.read(member)
            with Image.open(io.BytesIO(data)) as image:
                if image.format!="PNG":
                    raise ValueError("PNG expected: "+name)
                image.load()
            job=s.uid()
            if not preview:
                target=s.DATA/"images"/(job+".png")
                if created is not None:
                    created.extend((target,target.with_suffix(".part")))
                s.atomic_image(target,data)
            choice = choices.get((f["cut_id"],field), {})
            snapshot = {key: value for key, value in choice.items()
                        if key not in ("cut_id", "selected_image", "selected_end_image", "seed", "edit_seed")}
            snapshot.pop("external",None)  # ZIP stills own their extracted PNG.
            snapshot["source"] = name
            if field=="selected_end_image":
                snapshot.setdefault("still_role","end")
            elapsed = snapshot.pop("elapsed_ms", None)
            if type(elapsed) is not int or not 0 <= elapsed < 2**63:
                elapsed = None
            c.execute("INSERT INTO takes(pid,cut,job,status,snapshot,image,seed,editseed,elapsed_ms) VALUES(?,?,?,'imported',?,?,?,?,?)",
                      (pid,f["cut_id"],job,s.dump(snapshot),job+".png",choice.get("seed"),choice.get("edit_seed"),elapsed))
            column="end_chosen" if field=="selected_end_image" else "chosen"
            c.execute(f"UPDATE cuts SET {column}=?,t2v=0 WHERE pid=? AND id=?",(job,pid,f["cut_id"]))
        if prefix+"mv.srt" in z.namelist() and not (supplement and timeline.load(c,pid)[2]):
            original=z.read(prefix+"mv.srt")
            cues=timeline.parse(original.decode("utf-8-sig"))
            diff=timeline.examine(c,pid,cues)
            if diff["structural"]:
                raise ValueError("同梱SRTとカット表の順序・時刻が不一致 / Bundle timing mismatch")
            timeline.apply(c,pid,cues,"",diff["revision"],diff["mapping"])
            if not preview:
                cut_plan.capture(c,pid,cues=timeline.load(c,pid)[0],srt=original)
        if preview:
            return {**details,"current":current,"count":len(rows),"images":len(images),
                    "srt":prefix+"mv.srt" in z.namelist(),"confirmation":token}
        if initial and not supplement:
            for name in ("mv_plan.md","jizura.srt"):
                if prefix+name in z.NameToInfo:
                    saved=project_store.preserve_input(name,z.read(prefix+name),"inputs")
                    if saved and created is not None:
                        created.append(project_store.current().paths.resolve(saved))
        return {**details,"pid":pid,"count":len(rows),"references":references,"supplement":supplement}


def scene_audio_plan(s, c, body):
    pid = s.project(c, body["pid"])
    cfg, audio, _ = video_format.read_project(c, pid)
    cues, _, revision, _ = timeline.load(c, pid)
    master = s.DATA / "audio" / audio
    if not cues or not audio or not master.is_file():
        raise ValueError("原曲とMV用SRTを登録してください / Add the audio master and MV SRT")
    if body.get("revision") != revision:
        raise ValueError("SRTが更新されました。画面を開き直してください / Reopen after the timeline update")
    if "ids" in body:
        ids = body["ids"]
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            raise ValueError("対象シーンを選んでください / Select scenes")
        chosen = set(ids)
        if not chosen <= {cue["id"] for cue in cues}:
            raise ValueError("SRTに含まれないシーンがあります / Selection outside the current timeline")
        cues = [cue for cue in cues if cue["id"] in chosen]
    fps = cfg["fps"]
    intervals = [(f"{cue['num']:03d}_{cue['id']}.wav",
                  video_format.frame(cue["start"], fps), video_format.frame(cue["end"], fps)) for cue in cues]
    return master, fps, intervals


def final_export_source(s,c,pid,row,cfg,audio,use_upscaled):
    fields=json.loads(row["fields"])
    if use_upscaled:
        path,post=postprocess.selected(c,pid,row,s.DATA)
        fit=boundary_timing.fit(post,fields,cfg,audio)
        if not fit and not json.loads(post["snap"]).get("source_window"):
            fit=guide_crop(postprocess.source_snapshot(c,pid,post))
        # selected() validated this result against its own rendered interval.
        return str(path),"video",{"timing_fit":fit} if fit else None
    clip=c.execute("SELECT * FROM clips WHERE pid=? AND job=? AND status='done'",(pid,row["final_pick"])).fetchone()
    if clip and not boundary_timing.insufficient(clip):
        snap=json.loads(clip["snap"])
        path=external_media.candidate_path(s.DATA,"videos",clip["job"]+".mp4",clip["snap"])
        fit=boundary_timing.fit(clip,fields,cfg,audio)
        if (fit or not stale(snap,fields,cfg,audio)) and path.is_file():
            options=dict(snap.get("external",{}))
            fit=fit or guide_crop(snap)
            if fit:options["timing_fit"]=fit
            if snap.get("handles"):options["handles"]=snap["handles"]
            return str(path),"video",options or None
    return "","black",None


def guide_crop(snap):
    # Direct joins follow guide lengths. In the editor the full take is available.
    if snap and snap.get("guide_window"):
        return dict(origin=[snap["a"],snap["b"]],target=snap["guide_window"],fps=snap["config"]["fps"])


def original_song(root, master):
    # take_audio stores the SHA-256 of the original bytes in the normalized WAV name.
    # A filename alone cannot identify the latest of several song replacements.
    folder=root/"inputs/audio"
    if folder.is_dir():
        for path in sorted(folder.iterdir(),reverse=True):
            if (path.is_file() and path.resolve().is_relative_to(folder.resolve())
                    and project_store.digest(path)==master.stem):
                media.check_song_copy(path,master)
                return str(path)
    raise ValueError("登録時の原音源が作品内に見つかりません。原曲を再登録するか、AAC変換を選択してください / Original song missing or changed. Reimport it or choose AAC encoding.")


def plan_export(s,c,pid,mode,options=None):
    options=options or {}
    if mode=="final" and "edit_revision" in options:
        import edit_store
        return edit_store.export_plan(s,c,pid,options)
    raw=mode=="preview" and options.get("generation",False)
    cfg,audio,_=video_format.read_project(c,pid)
    cues=timeline.load(c,pid)[0]
    if not audio or not cues or mode not in ("preview","final"):
        raise ValueError("原曲・SRTを確認 / Set the song and timeline")
    master=s.DATA/"audio"/audio
    fps=cfg["fps"]
    encoding="convert" if mode=="preview" else options.get("encoding","copy")
    if encoding not in ("copy","convert","match"):
        raise ValueError("Unknown export encoding")
    segments=[]
    segment_options={}
    head=0
    missing=[]
    use_upscaled=mode=="final" and bool(options.get("upscaled",False))
    size=postprocess.settings(c,pid)["output_size"] if use_upscaled else video_format.project_size(cfg)
    reference={}
    if encoding=="match":
        cid=options.get("reference_scene")
        if not any(cue["id"]==cid for cue in cues):
            raise ValueError("基準シーンを選択してください / Select a reference scene")
        path,kind,_=final_export_source(s,c,pid,s.record(c,pid,cid),cfg,audio,use_upscaled)
        if kind!="video":
            raise ValueError(cid+" · 基準にする動画を採用してください / Adopt a reference video")
        try:
            info=media.video_info(path)
        except (ValueError,OSError) as exc:
            raise ValueError(f"{cid} · {exc}") from exc
        media.check_join_reference(info,cid)
        fps=Fraction(info["fps"])
        size=[info["width"],info["height"]]
        reference={"reference_scene":cid}
    total=round(media.duration(master)*fps)
    preview_sources={scene["id"]:scene["preview_source"] for scene in s.state(c,pid)["cuts"]} if mode=="preview" else {}
    cue_rows={}
    for cue in cues:
        a,b=(round(Fraction(int(cue[key])*fps,1000)) for key in ("start","end"))
        if b<=a or b>total:
            raise ValueError(cue["id"]+" · SRTが音源の範囲外 / Invalid cue at this FPS")
        r=s.record(c,pid,cue["id"])
        cue_rows[cue["id"]]=r
        if a>head:
            segments.append(("", "black", a-head))
        media_path,kind="","black"
        imported=None
        if mode=="preview":
            selected=preview_sources[cue["id"]]
            media_path,kind=preview_selection.export_media(selected,s.DATA,c)
            if kind=="video":
                imported=dict(selected.get("external",{}))
                if selected.get("timing_fit"): imported["timing_fit"]=selected["timing_fit"]
                if selected.get("handles"): imported["handles"]=selected["handles"]
        else:
            media_path,kind,imported=final_export_source(s,c,pid,r,cfg,audio,use_upscaled)
        if kind=="black":
            if mode=="final":
                missing.append(cue["id"])
        segment_options[str(len(segments))]={"scene":cue["id"],**{k:v for k,v in (imported or {}).items() if k in ("fit","timing_fit","handles")}}
        color={} if raw else scene_color.read(r)
        if color and kind!="black":
            segment_options[str(len(segments))]["color"]=color
        segments.append((media_path,kind,b-a))
        head=b
    if missing:
        raise ValueError("本番採用が必要 / Choose current final clips: "+", ".join(missing))
    if head<total:
        segments.append(("","black",total-head))
    boundaries={} if raw else scene_transition.boundaries(cues,cfg["fps"],cue_rows)
    edges=scene_transition.export_edges(segments,segment_options,boundaries,fps,cfg["fps"])
    delivery={}
    if mode=="final":
        prefs=postprocess.delivery_settings(c,pid,options)
        output=media.final_format(options,encoding)
        size=output.pop("size",size)
        delivery.update(output)
        if encoding=="convert":
            delivery["quality"]=prefs["quality"]
        if prefs["audio_mode"]=="copy":
            delivery["original_song"]=original_song(s.DATA,master)
        else:
            delivery["audio_kbps"]=prefs["audio_kbps"]
    return {**reference,**delivery,"transitions":edges,"fps":int(fps) if fps==int(fps) else str(fps),"audio":str(master),"segments":segments,"segment_options":segment_options,
            "size":[n//4*2 for n in size] if mode=="preview" else size,"encoding":encoding,"preview":mode=="preview"}


def export_path(root,mode,job):
    if project_store.MANAGER and mode=='final':
        return project_store.current().paths.resolve('exports/final',job+'.mp4')
    return root/'exports'/(job+'.mp4')


CANCEL_EXPORT = "取り消し待ち / Cancelling after the current step"
_export_progress = {}
_export_processes = {}
_export_lock = threading.Lock()


def cancel_export(c, pid, job):
    # Keep the running status until the worker has cleaned up. This also
    # retains the duplicate-export, project-close and media-deletion guards.
    changed = c.execute("UPDATE exports SET detail=? WHERE pid=? AND job=? AND status='running' AND detail<>?",
                        (CANCEL_EXPORT, pid, job, media.VERIFY_EXPORT))
    if not changed.rowcount:
        raise ValueError("書き出しは確定中または終了済みです / Export is finalizing or already finished")
    with _export_lock:
        processes=_export_processes.get((pid,job))
    if processes:
        processes.stop()


def assemble(s,pid,mode,options=None):
    with s.db() as c:
        s.project(c,pid)
        pending=c.execute("SELECT job FROM exports WHERE pid=? AND mode=? AND status='running'",(pid,mode)).fetchone()
        if pending:return {'job':pending[0],'reused':True}
        # All review MP4s follow the ungraded generation board, including
        # requests from clients that predate the third workspace.
        if mode=="preview":
            options=dict(options or {},generation=True)
        plan=plan_export(s,c,s.project(c,pid),mode,options)
        if mode=="final" and options:
            postprocess.save_export_settings(c,pid,postprocess.delivery_settings(c,pid,options))
        job=s.uid()
        c.execute("INSERT INTO exports VALUES(?,?,?,'running','')",(job,pid,mode))
        if mode=="final" and plan.get("edit_revision"):
            # Pin the version at submission, even if editing continues while muxing.
            c.execute("CREATE TABLE IF NOT EXISTS mv_edit_exports(job TEXT PRIMARY KEY, revision TEXT NOT NULL)")
            c.execute("INSERT INTO mv_edit_exports VALUES(?,?)", (job, plan["edit_revision"]))
    def work():
        processes=media.ExportProcesses() if mode=="final" else None
        if processes:
            with _export_lock:
                _export_processes[pid,job]=processes
        def progress(snapshot):
            # Transient measurements must not bump the project revision.
            with _export_lock:
                _export_progress[pid,job]=snapshot
        def report(message):
            if mode=="final" and message!=media.VERIFY_EXPORT:
                with s.db(read_only=True) as c:
                    if not c.execute("SELECT 1 FROM exports WHERE job=? AND pid=? AND status='running' AND detail<>?",
                                     (job,pid,CANCEL_EXPORT)).fetchone():
                        raise media.ExportCancelled
                return
            with s.db() as c:
                # The final verification report and cancel request serialize on
                # the same transaction, before the output is atomically published.
                updated=c.execute("UPDATE exports SET detail=? WHERE job=? AND pid=? AND status='running' AND detail<>?",
                                  (message,job,pid,CANCEL_EXPORT))
                if not updated.rowcount:
                    raise media.ExportCancelled
        try:
            output=export_path(s.DATA,mode,job)
            result=media.assemble(plan,output,report,progress=progress if mode=="final" else None,
                                  processes=processes)
            output.with_suffix(".json").write_text(json.dumps({"plan":plan,"result":result},ensure_ascii=False,indent=2),encoding="utf-8")
            stat,detail="done",("映像無再圧縮 / Video stream copied" if result["encoding"]=="copy" else "映像を再エンコード / Video re-encoded")
            if result["encoding"]=="match":
                detail=(f"{result['size'][0]}×{result['size'][1]} · {result['fps']} fps · "
                        f"基準 {plan['reference_scene']} · 無再圧縮 {result['copied_clips']}・再圧縮 {result['reencoded_clips']}"
                        f" / Reference {plan['reference_scene']} · {result['copied_clips']} copied, {result['reencoded_clips']} re-encoded")
            elif result.get("shifted_clips"):
                detail=(f"境界調整 {result['shifted_clips']}・無再圧縮 {result['copied_clips']}・再圧縮動画 {result['reencoded_clips']} / "
                        f"{result['shifted_clips']} timing-adjusted · {result['copied_clips']} copied, {result['reencoded_clips']} videos re-encoded")
            elif result.get("transition_count"):
                detail=(f"切替効果 {result['transition_count']}・無再圧縮 {result['copied_clips']}・再圧縮動画 {result['reencoded_clips']} / "
                        f"{result['transition_count']} transitions · {result['copied_clips']} copied, {result['reencoded_clips']} videos re-encoded")
            elif result.get("colored_clips"):
                detail=(f"カラー適用 {result['colored_clips']}・無再圧縮 {result['copied_clips']} / "
                        f"{result['colored_clips']} graded · {result['copied_clips']} stream-copied")
            if mode=="final":
                if "quality" in plan:
                    q=plan["quality"]
                    value=f"{q['value']/1000:g} Mbps" if q["mode"] in ("cbr","vbr") else str(q["value"])
                    detail+=f" · {q['mode'].upper()} {value}"
                detail+=" · "+("原音源コピー / Song copied" if plan.get("original_song") else f"AAC {plan['audio_kbps']} kbps")
        except media.ExportCancelled:
            stat,detail="cancelled",""
        except Exception as e:
            stat,detail="failed",str(e)
        try:
            with s.db() as c:
                c.execute("UPDATE exports SET status=?,detail=? WHERE job=? AND pid=?",(stat,detail,job,pid))
        finally:
            with _export_lock:
                _export_progress.pop((pid,job),None)
                _export_processes.pop((pid,job),None)
    s.background(work)
    return {"job":job}
