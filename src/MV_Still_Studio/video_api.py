"""HTTP adapters shared with the existing still board."""
import json
import os
import re
import shutil
import sqlite3
from contextlib import closing, nullcontext
from functools import partial
from itertools import chain
import tempfile
import time
import urllib.parse
import zipfile

import comfy
import gpu
import gpt_image
import ltx_config
import prompt_enhancer
import video_format
import media
import motion
import vocal_stems
import postprocess
import slow_motion
import upscale_stream
import timeline
import cut_plan
import project_store
import diagnostics
import video_cleanup
import video_padding
import scene_color
import scene_transition
import video_models
import video_reference


def file_response(h,path,download=False,download_name=None,content_type="video/mp4"):
    size=path.stat().st_size
    range_header=h.headers.get("Range","")
    start,end=0,size-1
    if range_header:
        m=re.fullmatch(r"bytes=(\d*)-(\d*)",range_header)
        if m and (m[1] or m[2]):
            if m[1]:
                start=int(m[1])
                end=min(int(m[2]),end) if m[2] else end
            else:
                start=max(0,size-int(m[2]))
        else:
            start=size
        if not 0<=start<=end:
            return h.send_bytes(b"",content_type,416,[("Content-Range",f"bytes */{size}")])
    h.send_response(206 if range_header else 200)
    h.send_header("Accept-Ranges","bytes")
    if range_header:
        h.send_header("Content-Range",f"bytes {start}-{end}/{size}")
    h.send_header("Content-Type",content_type)
    h.send_header("Content-Length",str(end-start+1))
    if download:
        name=download_name or ('MV_'+path.name)
        h.send_header("Content-Disposition",'attachment; filename="MV_'+path.name+'"; filename*=UTF-8\'\''+urllib.parse.quote(name))
    if not h.write_client(h.end_headers):
        return
    with path.open("rb") as stream:
        stream.seek(start)
        remaining=end-start+1
        while remaining:
            data=stream.read(min(1024*1024,remaining))
            if not data:
                break
            if not h.write_client(h.wfile.write,data):
                break
            remaining-=len(data)


def scene_audio_download(s, h, raw):
    with s.db() as c:
        master, fps, intervals = motion.scene_audio_plan(s, c, json.loads(raw))
    with tempfile.TemporaryFile(dir=s.DATA/"audio") as output:
        media.write_scene_wavs(master, fps, intervals, output)
        size = output.tell()
        output.seek(0)
        saved=""
        ctx=project_store.current()
        if ctx and ctx.id:
            target=ctx.reserve("exports/scene-audio","MV_scene_audio.zip")
            with target.open("wb") as dest: shutil.copyfileobj(output,dest,256*1024)
            saved=ctx.paths.relative(target);output.seek(0)
        h.send_response(200)
        if saved: h.send_header("X-MV-Saved-Path",urllib.parse.quote(saved))
        h.send_header("Content-Type", "application/zip")
        h.send_header("Content-Disposition", 'attachment; filename="MV_scene_audio.zip"')
        h.send_header("Content-Length", str(size))
        h.send_header("Cache-Control", "no-store")
        if h.write_client(h.end_headers):
            for chunk in iter(lambda: output.read(256*1024), b""):
                if not h.write_client(h.wfile.write,chunk):
                    break


def post(s,h,path,query,raw):
    if path=="/api/motion/audio" or path=="/api/motion/bundle":
        q=urllib.parse.parse_qs(query)
        pid=q.get("pid",[""])[0]
        name=q.get("name",[""])[0]
        if path.endswith("/audio"):
            motion.take_audio(s,pid,name,raw)
            return {}
        ctx=project_store.current()
        initial=q.get("initial")==["1"]
        backup=None
        created=[]
        try:
            if q.get("preview")==["1"]:
                if not ctx or not ctx.id: raise ValueError("プロジェクトを開いてください / Open a project")
                # Exercise the same merge and SRT checks without locking or modifying the live project.
                with closing(sqlite3.connect(":memory:")) as trial:
                    trial.row_factory=sqlite3.Row
                    with ctx.connection() as source: source.backup(trial)
                    return motion.bundle(s,trial,pid,raw,preview=True,initial=initial)
            with s.db(created_files=created) as c:
                if not pid:
                    if project_store.MANAGER: raise ValueError("先にプロジェクトを新規作成してください / Create a project first")
                    pid=s.uid()
                    c.execute("INSERT INTO projects VALUES(?,?)",(pid,name or "MV"))
                else:
                    s.project(c,pid)
                result=motion.bundle(s,c,pid,raw,confirmation=q.get("confirmation",[None])[0],created=created,initial=initial)
                if ctx and result.get("cutins",{}).get("added"):
                    import edit_store
                    backup=edit_store.prepare_v3(c,ctx,{"upgrade":q.get("upgrade")==["1"]},minimum=project_store.CUTIN_VERSION)
                saved=project_store.preserve_input(name or "MV_stills.zip",raw,"handoff/incoming")
                if saved: created.append(ctx.paths.resolve(saved))
            if backup:
                edit_store.finish_v3(ctx,backup)
            return result
        except zipfile.BadZipFile as exc:
            raise ValueError("Invalid ZIP") from exc
    body=json.loads(raw)
    pid=body.get("pid","")
    op=path.rsplit("/",1)[-1]
    if op=="queue-policy":
        policy=body.get("policy")
        if policy not in ("auto","fifo","2.3","2.5"):
            raise ValueError("Invalid generation order")
        with s.db() as c:
            c.execute("INSERT OR REPLACE INTO video_queue_policy VALUES(?,?)",(s.project(c,pid),policy))
        return {"policy":policy}
    if op=="cutin-save":
        return timeline.save_cutin(s,pid,body)
    if op in ("cutin-range","cutin-range-save"):
        import cutins
        return cutins.usage(s,pid,body,op=="cutin-range-save")
    if op=="cut-review":
        import cut_edit
        with s.db(read_only=True) as c:
            return cut_edit.review(c,s.project(c,pid),body)
    if op in ("plan-confirm","boundary-shift","cut-change"):
        return cut_plan.save(s,pid,body,shift=op=="boundary-shift",structural=op=="cut-change")
    if op in ("slow-info","slow-create","slow-half","slow-cancel","slow-retry"):
        return slow_motion.operation(s,pid,op,body)
    if op in ("edit-plan", "edit-save"):
        import edit_store
        return edit_store.operation(s,pid,body,preview=op=="edit-plan")
    if op=="vocal-separate":
        return vocal_stems.start(s,pid,body.get("audio"))
    if op=="vocal-status":
        with s.db() as c:
            _,audio,_=video_format.read_project(c,s.project(c,pid))
            return vocal_stems.status(c,pid,audio,s.DATA)
    if op == "face-repair":
        import face_repair
        return face_repair.operation(s,pid,body)
    if op=="recover-clip":
        video_models.require_ltx()
        import clip_recovery
        return clip_recovery.recover(s,pid,body["job"])
    if op=="msr-status":
        ltx = video_models.require_ltx()
        with s.db() as c:
            s.project(c,pid)
            cfg=video_models.effective(motion.project(c,pid)[0],body.get("model", "2.5"))
        provider = ltx.reference_provider(cfg["options"])
        try:
            return provider.availability(comfy.api(cfg['url'],"/object_info"),cfg['options'])
        except Exception:
            return {**provider.availability({},cfg['options']),"unreachable":True}
    if op=="cleanup-plan":
        with s.db(read_only=True) as c:
            s.project(c,pid)
            return video_cleanup.plan(c,pid,s.DATA,body.get("kind"),body.get('target'),include_unpicked=body.get("include_unpicked",False))
    if op=="cleanup":
        return video_cleanup.execute(s,pid,body)
    if op.startswith("file-post-"):
        with s.db() as c:
            if op=="file-post-state":
                return postprocess.file_state(c)
            if op=="file-post-settings":
                postprocess.configure(c,"",body)
                return {}
            if op=="file-post-enqueue":
                result=postprocess.enqueue_file(s,c,body);s.EVENT.set();return result
            if op=="file-post-cancel":
                postprocess.cancel_file(c,body["job"]);s.EVENT.set();return {}
            if op=="file-post-resume":
                postprocess.resume_file(c,body["job"]);s.EVENT.set();return {}
        if op=="file-post-inspect":
            source=postprocess.file_source(body["path"])
            info=media.video_info(source)
            audio=json.loads(media.run("ffprobe",["-select_streams","a","-show_entries","stream=codec_name","-of","json",source]))["streams"]
            return {"name":source.name,"video":info,"audio":audio}
        raise ValueError("Unknown file upscaling command")
    if op=="assemble":
        return motion.assemble(s,pid,body["mode"],body)
    if op=="cancel-export":
        with s.db() as c:
            motion.cancel_export(c, s.project(c,pid), body["job"])
        return {}
    if op=="ltx-models":
        return video_models.require_ltx().model_catalog(comfy.normalize_url(body["url"]), body.get("options", {}))
    if op in ("render","render-plan"):
        ltx = video_models.require_ltx()
        with s.db() as c:
            plan=motion.generation_plan(c,s.project(c,pid),body,s.DATA)
        if op=="render-plan":return motion.generation_summary(plan)
        motion.confirm_generation(plan,body)
        body={**body,"plan_token":plan["token"]}
        infos={};checked=set()
        for item in plan["entries"]:
            snap=item["snap"];cfg=snap["config"];url=cfg["url"]
            mode=item["mode"]
            if url not in infos:infos[url]=comfy.api(url,"/object_info")
            info=infos[url]
            if snap.get('video_reference',{}).get('enabled'):
                ltx.reference_provider(cfg['options']).require(info,cfg['options'])
            needed=[] if mode in ('rough','direct') else ['MVStudioNextSaveAV'] if item['route']!='draft' else []
            if mode=='final':needed.append('MVStudioNextLoadAV')
            if any(kind not in info for kind in needed):
                raise ValueError("Install_LTX_Nodes.cmd を実行してComfyUIを再起動 / Install the supplied nodes and restart ComfyUI")
            if item['route']=='draft':
                full=json.loads((s.DATA/'jobs'/item['source']/'full.json').read_text('utf-8'))
                if full.get('530',{}).get('class_type')!='ImageFromBatch':
                    full=ltx.ltx_graph.convert_saved_draft(full,'',s.DATA/'jobs',snap,0)
                strength=snap.get('video_reference',{}).get('msr_guide2_strength')
                ltx.check_graph(url,ltx.stage(full,'final','preflight','preflight',pass2_strength=strength,
                                              pass2_seed=snap["pass2_seed"]),info)
            else:
                key=json.dumps([mode,cfg,bool(snap.get('t2v')),bool(snap.get('end_still')),bool(snap.get('video_reference',{}).get('enabled'))],sort_keys=True)
                if key not in checked:
                    opts=ltx_config.model_options(cfg['options'])
                    if cfg.get('enhancer'):
                        guides = [] if snap.get('t2v') else ['first', 'last'] if snap.get('end_still') else ['first']
                        nodes = prompt_enhancer.video_graph(cfg['enhancer'], opts, info, images=guides)
                        ltx.check_graph(url, nodes, info)
                    full=ltx.ltx_graph.build(snap,opts,'',s.DATA/'jobs',snap.get('render_size') or ltx.pass1_dimensions(cfg),0,9)
                    stages=('draft','final') if mode=='final' else (mode,)
                    for stage in stages:ltx.check_graph(url,ltx.stage(full,stage,'preflight','preflight',pass2_seed=snap.get("pass2_seed")),info)
                    checked.add(key)
    with s.db() as c:
        if op in ("release","resume","server-stopped"):
            if op=="server-stopped":
                ctl=gpu.status(c)
                url=ctl.get("releasing")
                if not ctl.get("blocked") or not url or body.get("url")!=url:
                    raise ValueError("解放待ちの接続先が変わりました / Refresh the GPU status")
                owner={"family":None,"server":None} if ctl.get("server")==url else {}
                gpu.update(c,blocked=False,releasing=None,pending=[x for x in ctl.get("pending",[]) if x!=url],
                           message="停止済みとして続行 / Server marked stopped · "+url,**owner)
                s.EVENT.set()
                return {}

            if op=="resume":
                gpu.update(c,blocked=False,message="再試行 / Retrying")
            else:
                urls=[comfy.normalize_url(v) for v in body["urls"]]
                gpu.manual(c,urls)
            s.EVENT.set()
            return {}
        s.project(c,pid)
        if op=="cancel-queued":
            result=cancel_queued(c,pid,body)
            s.EVENT.set()
            return result
        if op.startswith("post-"):
            if op=="post-settings":
                postprocess.configure(c,pid,body)
            elif op=="post-enqueue":
                result=postprocess.enqueue(s,c,pid,body["entries"])
                s.EVENT.set()
                return result
            elif op=="post-pick":
                postprocess.pick(c,pid,body,s.DATA)
            elif op=="post-latest":
                return postprocess.choose_latest(c,pid,s.DATA,body.get('ids'))
            elif op=="post-info":
                row=c.execute("SELECT snap,result,detail FROM post_jobs WHERE pid=? AND job=?",(pid,body["job"])).fetchone()
                if not row:
                    raise ValueError("Unknown upscale")
                return {"settings":json.loads(row[0]),"result":json.loads(row[1]),"detail":row[2]}
            else:
                raise ValueError("Unknown postprocess command")
            return {}
        if op=="scene-input":
            row=s.record(c,pid,body["cut"])
            current="flf2v" if motion.first_last(row) else "t2v" if motion.text_input(row) else "i2v"
            mode=body["mode"]
            if mode not in ("i2v","t2v","flf2v") or current!=body.get("original"):
                raise ValueError("入力方式を開き直してください / Reopen input settings")
            if row["archived"] or (mode=="t2v" and row["chosen"]!=body.get("chosen",row["chosen"])):
                raise ValueError("シーンの採用状態が変わりました / Scene selection changed")
            c.execute("""UPDATE cuts SET t2v=?,flf2v=?,input_mode_set=1,
                         chosen=CASE WHEN ? THEN NULL ELSE chosen END WHERE pid=? AND id=?""",
                      (int(mode=="t2v"),int(mode=="flf2v"),mode=="t2v",pid,body["cut"]))
        elif op=="scene-t2v":
            enabled=body.get("enabled")
            if type(enabled) is not bool:
                raise ValueError("Invalid T2V selection")
            changed=c.execute("UPDATE cuts SET t2v=?,flf2v=0,input_mode_set=1,chosen=NULL WHERE pid=? AND id=? AND archived=0 AND t2v=? AND chosen IS ?",
                              (int(enabled),pid,body["cut"],int(not enabled),body.get("chosen"))).rowcount
            if not changed:
                raise ValueError("シーンの選択が変わりました。再読み込みしてください / Scene selection changed. Refresh the board.")
        elif op=="scene-padding":
            video_padding.save(c,pid,body['cut'],body['padding'],body.get('original'))
        elif op=="scene-color":
            scene_color.save(c,pid,body['cut'],body['color'],body.get('original'))
        elif op=="scene-transition":
            cfg,_,_=video_format.read_project(c,pid)
            cues,_,revision,_=motion.timeline.load(c,pid)
            scene_transition.save(c,pid,body,cues,revision,cfg["fps"])
        elif op=="scene-model":
            cfg,audio,_=motion.project(c,pid)
            video_models.save_scene(c,pid,body['cut'],body['model'],body.get('original'),
                                    scale=body.get("scale"),original_scale=body.get("original_scale"),cfg=cfg)
            if "ltx_enhancer" in body:
                prompt_enhancer.save_scene(c,pid,body["cut"],"ltx_enhancer",prompt_enhancer.LTX,
                                           body["ltx_enhancer"],body.get("original_ltx_enhancer"))
            if "use_vocals" in body:
                if "cutin_ms" in json.loads(s.record(c,pid,body["cut"])["fields"]):
                    raise ValueError("カットインは無音で生成します / Cut-ins use silent audio")
                enabled,original=body["use_vocals"],body.get("original_vocals")
                if type(enabled) is not bool or type(original) is not bool or audio!=body.get("audio"):
                    raise ValueError("音源設定を開き直してください / Reopen the scene audio settings")
                if enabled:
                    vocal_stems.require_stem(vocal_stems.status(c,pid,audio,s.DATA),body["cut"])
                if not c.execute("UPDATE cuts SET use_vocals=? WHERE pid=? AND id=? AND archived=0 AND use_vocals=?",
                                 (int(enabled),pid,body["cut"],int(original))).rowcount:
                    raise ValueError("音源設定が変更されました / Scene guide audio changed")
        elif op=="scene-reference":
            video_reference.save(c,pid,body['cut'],body['reference'],body.get('original'))
        elif op=="settings":
            cfg,audio,name=motion.project(c,pid)
            # The UI edits options via fixed workflow forms. Retain the existing
            # settings API for scripted callers, updating only the named bundle.
            common={k:body[k] for k in ltx_config.DEFAULTS if k in body and k!='options'}
            if 'url' in body:
                common['url'] = project_store.requested_endpoint(body['url'])
            updated = {**cfg,**ltx_config.settings({**cfg,**common})}
            if "ltx_enhancer" in body:
                if cfg.get("ltx_enhancer") != body.get("original_ltx_enhancer"):
                    raise ValueError("作品設定が更新されています / Reopen the project settings")
                updated["ltx_enhancer"] = prompt_enhancer.selection(prompt_enhancer.LTX, body["ltx_enhancer"])
            if 'default_finish' in body:
                updated['default_finish'] = body['default_finish']
            if (updated["width"], updated["height"]) != (cfg["width"], cfg["height"]):
                if updated["width"] % 2 or updated["height"] % 2:
                    raise ValueError("MP4の本番サイズは幅・高さを偶数にしてください / Use even dimensions for the MP4 canvas")
                updated["video_size_manual"] = True
                updated["canvas_size"] = [updated["width"], updated["height"]]
            selected=body.get('default_model',cfg['default_model'])
            if 'options' in body:
                if not isinstance(body['options'],dict):raise ValueError('LTX settings must be a JSON object')
                options=ltx_config.model_options(body['options'])
                updated=video_models.update_bundle(updated,options['ltx_version'],{'options':options})
                selected=body.get('default_model',options['ltx_version'])
            updated = video_models.select_default(updated,selected)
            before=video_models.project_defaults(cfg)
            defaults={k:v for k,v in video_models.project_defaults(updated).items()
                      if k in body and v!=before.get(k)}
            motion.store_project(c,pid,updated,audio,name)
            if 'url' in body:
                project_store.set_endpoint("video",body['url'])
        elif op=="srt":
            cut_plan.require_linked(c,pid)
            cues,path,source=timeline.read(c,pid,body)
            diff=timeline.examine(c,pid,cues)
            if body.get("apply"):
                ctx=project_store.current()
                if ctx and ctx.id and (not path or not ctx.paths.resolve(path).is_file()):
                    path=project_store.preserve_input("mv.srt",source.encode("utf-8"),"inputs/subtitles")
                timeline.apply(c,pid,cues,path,body["revision"],body["mapping"])
                cut_plan.capture(c,pid,cues=timeline.load(c,pid)[0],srt=source.encode("utf-8"))
            else:
                return {**diff,"new":cues,"path":path,"raw":source}
        elif op=="timeline-restore":
            cut_plan.require_linked(c,pid)
            diff=timeline.from_cut_table(c,pid,s.parse_input(body["raw"]))
            if not body.get("apply"):
                return diff
            if body.get("revision")!=diff["revision"]:
                raise ValueError("区切りが更新されました。復元内容を再確認してください / Timeline changed; review recovery again")
            timeline.require_idle(c,pid)
            project_store.preserve_input(body.get("filename","cuts.csv"),body["raw"].encode("utf-8"),"handoff/incoming")
            path=project_store.preserve_input("restored-mv.srt",timeline.as_srt(diff["new"]).encode("utf-8"),"inputs/subtitles")
            timeline.apply(c,pid,diff["new"],path or "",diff["revision"],diff["mapping"])
            return {"count":len(diff["mapping"]),"ids":diff["mapping"]}
        elif op=="undo":
            if not body.get("revision"):
                cut_plan.require_linked(c,pid)
            timeline.undo(c,pid,body.get("revision"))
        elif op=="prompt":
            r=s.record(c,pid,body["cut"])
            f=json.loads(r["fields"])
            if f.get("video_prompt","")!=body.get("original",""):
                raise ValueError("本文が更新済み / Reopen the editor")
            for key in ("video_profile", "video_controls"):
                if key in body and f.get(key, "") != body.get("original_" + key, ""):
                    raise ValueError("動画の指示が更新済み / Reopen the video editor")
            previous = {key: f.get(key, "") for key in ("video_prompt", "video_profile", "video_controls")}
            f["video_prompt"]=str(body["text"]).strip()
            for key in ("video_profile", "video_controls"):
                if key in body:
                    f[key] = str(body[key]).strip()
            if any(f.get(key, "") != value for key, value in previous.items()):
                f["video_source_image"]=""
            if body.get("verify"):
                still=c.execute("SELECT job,snapshot FROM takes WHERE pid=? AND cut=? AND job=? AND image IS NOT NULL",(pid,r["id"],r["chosen"])).fetchone()
                if not still:
                    raise ValueError("採用画像を選択 / Choose a still to verify")
                f["video_source_image"]=f"stills/{r['id']}_{still['job'][:12]}.png"
            c.execute("UPDATE cuts SET fields=? WHERE pid=? AND id=?",(s.dump(f),pid,r["id"]))
        elif op=="render":
            result=motion.enqueue(c,pid,body,s.DATA)
            s.EVENT.set()
            return result
        elif op=="pick":
            motion.pick(c,pid,body)
        elif op=="choose-latest":
            return motion.choose_latest(c,pid,body.get("mode"),s.DATA,body.get("ids"))
        elif op=="clip":
            row=c.execute("SELECT snap,detail,mode,parent FROM clips WHERE pid=? AND job=?",(pid,body["job"])).fetchone()
            if not row:
                raise ValueError("Unknown clip")
            snap=json.loads(row["snap"])
            if row["mode"]=="final" and snap.get("generation_method")!="direct" and not any(
                    key in snap for key in ("external","face_repair","slow","pass2_seed")):
                # Older finals have no explicit pass-2 seed in their snapshot.
                for job,filename in ((body["job"],"prompt.api.json"),(row["parent"],"full.json")):
                    if not job:
                        continue
                    try:
                        seed=ltx_config.saved_pass2_seed(s.DATA/"jobs"/job/filename)
                    except (OSError,ValueError):
                        continue
                    if seed is not None:
                        snap["pass2_seed"]=seed
                        break
            return {**snap,"detail":row["detail"]}
        else:
            raise ValueError("Unknown motion command")
    if op=="settings":
        # Wait for the project transaction to succeed before remembering a change.
        project_store.remember_video_defaults(defaults)
    return {}


def worker(s):
    while True:
        manager=project_store.MANAGER
        worked=False
        if manager:
            with manager.guard:
                ids=["",*[ctx.id for ctx in manager.opened.values() if not ctx.readonly and not ctx.frozen]]
            for pid in ids:
                try:
                    with manager.use(pid,True): worked=work_one(s) or worked
                except ValueError:
                    continue  # Closed between the snapshot and acquiring its lease.
        else:
            worked=work_one(s)
        if not worked:
            s.EVENT.wait(1);s.EVENT.clear()


def work_one(s):
    # Revisit a busy project on the next sweep. Never replay a render just
    # because its completion record could not be written on the first try.
    try:
        return s.flush_job_updates() and dispatch_one(s)
    except sqlite3.OperationalError as exc:
        if project_store.database_busy(exc):
            return False
        raise


def cancel_queued(c,pid,body):
    """Only cancel a reservation if the worker has not already claimed it."""
    kind,job=body.get("kind"),body.get("job")
    if not isinstance(kind,str):
        raise ValueError("Unknown queue")
    table={"clips":"clips","upscales":"post_jobs","takes":"takes"}.get(kind)
    if not table or not isinstance(job,str) or not job:
        raise ValueError("予約を選択してください / Select a queued candidate")
    scope=" AND kind='clip'" if kind=="upscales" else ""
    if not c.execute("UPDATE "+table+" SET status='cancelled',detail='' "
                     "WHERE pid=? AND job=? AND status='queued'"+scope,(pid,job)).rowcount:
        return {"count":0}
    # Only a linked finish or a last frame conditioned on this pending first
    # frame depends on it. Cancelling a child never affects its parent.
    if kind=="upscales":
        return {"count":1}
    link=("mode='final' AND parent=?" if kind=="clips" else "json_extract(snapshot,'$.start_source')=?")
    dependent=c.execute("SELECT job FROM "+table+" WHERE pid=? AND status='queued' AND "+link+
                        " AND cut=(SELECT cut FROM "+table+" WHERE pid=? AND job=?)",
                        (pid,job,pid,job)).fetchone()
    if not dependent:
        return {"count":1}
    if dependent["job"]!=body.get("dependent"):
        # Roll back the entire write transaction if the dialog didn't show this pair.
        raise ValueError("連動する予約を確認してください / Reopen the card to review its dependent job")
    c.execute("UPDATE "+table+" SET status='cancelled',detail='' WHERE pid=? AND job=? AND status='queued'",
              (pid,dependent["job"]))
    return {"count":2}


def next_entry(c):
    # Reorder only contiguous video jobs in one project. Keep stills and
    # upscales in place, and FIFO within a model (including pass dependencies).
    rows=c.execute("""SELECT * FROM (
          SELECT 'image' AS family,job,created,n,pid FROM takes WHERE status='queued'
          UNION ALL SELECT CASE WHEN json_extract(snap,'$.slow') IS NOT NULL THEN 'slow' ELSE 'video' END,
                           job,created,n,pid FROM clips WHERE status='queued'
          UNION ALL SELECT 'post',job,created,n,pid FROM post_jobs WHERE status='queued'
          ) ORDER BY created,n""")
    first=rows.fetchone()
    if not first or first["family"]!="video":
        return first
    policy=motion.queue_policy(c,first["pid"])
    if policy=="fifo":
        return first
    if policy=="auto":
        active=gpu.status(c)
        if active.get("family")!="video" or not active.get("model_key"):
            return first
        wanted=active["model_key"]
    else:
        wanted=policy
    for item in chain((first,),rows):
        if item["pid"]!=first["pid"] or item["family"]!="video":
            break
        cfg=json.loads(c.execute("SELECT snap FROM clips WHERE job=?",(item["job"],)).fetchone()[0])["config"]
        if video_models.config_version(cfg)==wanted:
            if policy!="auto" or project_store.runtime_config(cfg,"video")["url"]==active.get("server"):
                return item
    return first


def dispatch_one(s):
    with s.db(read_only=True, timeout=0.2) as c:
        entry=next_entry(c)
        if entry:
            table={"image":"takes","video":"clips","slow":"clips","post":"post_jobs"}[entry["family"]]
            row=c.execute("SELECT * FROM "+table+" WHERE job=?",(entry["job"],)).fetchone()
    if entry:
        snap=json.loads(row["snapshot"] if table=="takes" else row["snap"])
        family=entry["family"]
        if family=="slow":
            url=None
        elif table=="post_jobs":
            url=snap.get("server")
        else:
            key="video" if table=="clips" else snap["config"].get("profile",comfy.QWEN21)
            url=None if key==gpt_image.PROFILE else project_store.runtime_config(snap["config"],key)["url"]
    else:
        family,url=None,None
    bypass_gpu = family=="slow" or (family=="image" and snap["config"].get("profile")==gpt_image.PROFILE)
    handoff = None
    if not bypass_gpu:
        # GPU ownership is shared. Do not take a project write lock just to read
        # or update that shared state, including when reporting a busy endpoint.
        shared=project_store.MANAGER.app if project_store.MANAGER else project_store.current()
        with project_store.bind(shared):
            worker_db=partial(s.db, timeout=0.2)
            with worker_db(read_only=True) as c:
                ctl=gpu.status(c)
            if ctl.get("blocked") or (not entry and not ctl.get("pending")):
                return False
            try:
                handoff=gpu.handoff(worker_db,family,url,model_key=video_models.config_version(snap["config"]) if family=="video" else None)
            except gpu.Busy as e:
                with worker_db() as c:
                    gpu.update(c,message=str(e))
                return False
            except Exception as e:
                if isinstance(e, sqlite3.OperationalError) and project_store.database_busy(e):
                    raise
                with worker_db() as c:
                    gpu.update(c,blocked=True,message=str(e)[:2200])
                return False
    if not entry:
        return False
    job=row["job"]
    with s.db(timeout=0.2) as c:
        if not c.execute("UPDATE "+table+" SET status='running',detail='prepare',started_at=CAST(strftime('%s','now') AS INTEGER) WHERE job=? AND status='queued'",(job,)).rowcount:
            return False
    with nullcontext() if bypass_gpu else diagnostics.capture(s.DATA/"jobs",row,family,url,handoff):
        try:
            if table=="takes":
                started = time.monotonic()
                filename=s.render(row,url)
                elapsed = round((time.monotonic() - started) * 1000)
                s.update_job(table, job, status="done", image=filename, detail="", elapsed_ms=elapsed)
            elif family=="slow":
                slow_motion.render(s,row)
            elif table=="post_jobs":
                postprocess.render(s,row)
            else:
                motion.render(s,row,url)
            diagnostics.record("outcome","done")
        except upscale_stream.Cancelled as e:
            diagnostics.record("outcome","cancelled",str(e))
            s.update_job(table, job, status="cancelled", detail=str(e))
        except Exception as e:
            diagnostics.record("outcome","failed",str(e))
            s.update_job(table, job, status="failed", detail=str(e)[:3500])
    return True


def upload_video(s,h,query,length):
    """Stream large browser uploads to a private input file without buffering RAM."""
    from pathlib import Path
    name=urllib.parse.parse_qs(query).get("name",[""])[0]
    suffix=Path(name).suffix.lower()
    if suffix not in (".mp4",".m4v",".mov",".mkv",".webm",".avi") or not 0<length<=20*1024**3:
        raise ValueError("動画形式・サイズを確認してください（最大20GB） / Video upload limit: 20 GB")
    folder=s.DATA/"video_inputs"/s.uid();folder.mkdir(parents=True)
    # Preserve the basename for a meaningful output download name, never its directory.
    filename=Path(name.replace("\\","/")).name
    if not filename or any(ch in filename for ch in ':<>"|?*'):
        filename="input"+suffix
    target=folder/filename
    try:
        with target.open("xb") as stream:
            remaining=length
            while remaining:
                data=h.rfile.read(min(1024*1024,remaining))
                if not data:
                    raise ValueError("アップロードが中断されました / Incomplete upload")
                stream.write(data);remaining-=len(data)
        media.video_info(target)
    except Exception:
        target.unlink(missing_ok=True);folder.rmdir();raise
    ctx=project_store.current()
    return {"path":ctx.paths.relative(target) if ctx and ctx.id else str(target),"name":filename}
