"""Retrieve an existing LTX result for one failed Studio candidate."""
import json
import re
import tempfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote

import comfy
import diagnostic_api
import ltx
import media
import motion
import project_store


def submission(root, job, snap):
    receipt = root/"jobs"/job/"submission.json"
    if receipt.is_file():
        data = json.loads(receipt.read_text("utf-8"))
        return data["server"], data["prompt_id"]
    # Candidates created before submission receipts may still have diagnostics.
    for run in diagnostic_api.summaries(root/"jobs",job):
        if run.get("job") == job and run.get("server"):
            ticket = next((p.get("prompt_id") for p in run.get("prompts", [])
                           if p.get("client_id") == job and p.get("prompt_id")), None)
            return run["server"], ticket
    return project_store.runtime_config(snap["config"],"video")["url"], None


def owns_prompt(prompt, job):
    if not isinstance(prompt, (list, tuple)) or len(prompt) < 3 or not isinstance(prompt[2], dict):
        return False
    return prompt[2].get("273", {}).get("inputs", {}).get("filename_prefix") == "MV_Studio/" + job


def existing_output(server, ticket, job, audio):
    server = comfy.normalize_url(server)
    record = comfy.history(server, quote(str(ticket),safe="")) if ticket else None
    if not record:
        queue = comfy.api(server,"/queue")
        for key, state in (("queue_running","running"), ("queue_pending","waiting")):
            if any(owns_prompt(p,job) or (ticket and len(p)>1 and p[1]==ticket) for p in queue.get(key,[])):
                return state, None
        # Older servers may have ignored the proposed ID and lost the reply.
        history = comfy.api(server,"/history?max_items=32")
        for prompt_id, item in history.items():
            if owns_prompt(item.get("prompt"),job):
                ticket, record = prompt_id, item
                break
    if record:
        item = ltx.history_video(record,ticket)
        if ((record.get("prompt") and not owns_prompt(record["prompt"],job))
                or item.get("type") != "output" or item.get("subfolder") != "MV_Studio"
                or not re.fullmatch(re.escape(job)+r"_\d+(?:-audio)?\.mp4", item.get("filename",""))):
            raise ValueError("この候補の出力と一致しません / Output does not belong to this clip")
    else:
        # VHS starts the counter at one for a new, unique job prefix.
        suffix = "_00001-audio.mp4" if audio else "_00001.mp4"
        item = {"type":"output","subfolder":"MV_Studio","filename":job+suffix}
    try:
        return "found", ltx.download_video(server,item)
    except RuntimeError as e:
        if isinstance(e.__cause__, HTTPError) and e.__cause__.code == 404:
            return "not_found", None
        raise


def verify(path, mode, snap):
    motion.verify_clip(path, mode, snap)
    # MP4 headers can survive a partial download. Decode through the last frame.
    progress = media.run("ffmpeg",["-xerror","-i",path,"-map","0:v:0","-vsync","0",
                                   "-progress","pipe:1","-nostats","-f","null","-"])
    counts = re.findall(rb"(?m)^frame=(\d+)\s*$",progress)
    if not counts or int(counts[-1]) != snap["b"] - snap["a"]:
        raise ValueError("動画を最終フレームまで読み取れません / Incomplete decoded video")


def recover(s, pid, job):
    diagnostic_api.validate_job(job)
    with s.db() as c:
        row = c.execute("SELECT * FROM clips WHERE pid=? AND job=?", (pid,job)).fetchone()
    if not row or row["status"] not in ("failed","done"):
        raise ValueError("失敗した動画候補を選んでください / Choose a failed clip")
    if row["status"] == "done":
        return {"state":"done"}
    snap = json.loads(row["snap"])
    if snap.get("slow"):
        raise ValueError("スロー動画の詳細で再試行してください / Retry from the slow clip details")
    if snap.get("face_repair"):
        raise ValueError("元クリップの「顔を補修」から再試行してください / Retry face repair from the source clip")
    mode = row["mode"]
    target = s.DATA/"videos"/(job+".mp4")
    work = s.DATA/"jobs"/job
    graph_path = work/"prompt.api.json"
    graph = json.loads(graph_path.read_text("utf-8")) if graph_path.is_file() else {}
    scratch = None
    try:
        for source in (target, target.with_suffix(".part")):
            if source.is_file():
                try:
                    verify(source, mode, snap)
                    break
                except (ValueError, IndexError, KeyError):
                    pass  # An incomplete download can be replaced from ComfyUI.
        else:
            output = graph.get("273",{}).get("inputs",{})
            if output.get("filename_prefix") != "MV_Studio/"+job:
                return {"state":"no_submission"}
            server, ticket = submission(s.DATA,job,snap)
            state, data = existing_output(server,ticket,job,bool(output.get("audio")))
            if state != "found":
                return {"state":state}
            with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as f:
                scratch = Path(f.name)
                f.write(data)
            source = scratch
            verify(source, mode, snap)

        if "handle_before_save" in graph or "handle_after_save" in graph:
            server,ticket=submission(s.DATA,job,snap)
            record=None
            def fetch(node,side):
                nonlocal record
                if record is None:
                    record=(comfy.history(server,quote(str(ticket),safe="")) or {}) if ticket else {}
                name=job+"_"+side
                item=ltx.history_video(record,ticket,node) if record else {
                    "filename":name+"_00001.mp4","subfolder":"MV_Studio","type":"output"}
                if (item.get("subfolder")!="MV_Studio" or item.get("type")!="output"
                        or not re.fullmatch(re.escape(name)+r"_\d+\.mp4",item.get("filename",""))):
                    raise ValueError("追加フレームの出力が一致しません / Video handle does not belong to this clip")
                return ltx.download_video(server,item)
            handles=ltx.collect_handles(graph,s.DATA,job,media.inspect_clip(source)[:2],fetch)
            snap["handles"]={**handles,"fps":snap["config"]["fps"]}
        cache = ""
        latent = s.DATA/"latents"/(job+".safetensors")
        if mode == "draft" and (work/"full.json").is_file() and latent.is_file() and latent.stat().st_size:
            cache = project_store.current().paths.relative(latent) if project_store.MANAGER else str(latent)
        if mode == "rough" and graph:
            snap["steps"] = ltx.rough_schedule(graph)
        with s.db() as c:
            changed = c.execute("""UPDATE clips SET status='done',snap=?,cache=?,detail=''
                                   WHERE pid=? AND job=? AND status='failed'""",
                                (json.dumps(snap,ensure_ascii=False),cache,pid,job)).rowcount
            if changed:
                if source != target:
                    source.replace(target)
            elif not c.execute("SELECT 1 FROM clips WHERE pid=? AND job=? AND status='done'", (pid,job)).fetchone():
                raise ValueError("候補の状態が変わりました / Candidate was removed or changed")
        return {"state":"done","cached":bool(cache)}
    finally:
        if scratch is not None:
            scratch.unlink(missing_ok=True)
