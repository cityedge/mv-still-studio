"""Face repairs are ordinary final clip candidates with an immutable repair recipe."""
from contextlib import contextmanager
from fractions import Fraction
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import tempfile
import time

import comfy
import external_media
import media
import project_store
import video_models
import video_progress


APP = Path(__file__).resolve().parent
INSTALL = "Install_Face_Repair.cmd"
METHODS = {"2.3": "qwen21-ltx23", "2.5": "qwen21-ltx25"}
TEMPLATE = APP / "comfy_nodes" / "mv_studio_face_fix" / "workflow_api.json"
ANCHOR_INTERVALS = (8, 16, 24, 32, 48, 64, 96, 120)
REFERENCE_INSTRUCTION = (
    " Image 1 is the shot to repair. Use the person in image 2 for facial identity, including eye shape, "
    "nose, lips and jawline. Reconstruct those features in the head pose, gaze, expression and mouth opening "
    "shown in image 1. Preserve the lighting, hair, framing and background of image 1."
)
LEGACY_FACE_SWAP_PROMPT = (
    "Perform a full face swap in Image 1. Replace the performer's entire face with the face of the person in Image 2. "
    "Image 2 alone defines the new face: reproduce that person's eyes, eyelids, brows, nose, lips, cheeks and jawline. "
    "Return the edited shot from Image 1 with this replacement face seamlessly lit by the scene."
)


@lru_cache(maxsize=1)
def prompt_defaults():
    try:
        graph = json.loads(TEMPLATE.read_text(encoding="utf-8"))
        repair = graph["11"]["inputs"]["prompt"]
    except FileNotFoundError:
        # The board also shows historical repair recipes on an editing-only installation.
        repair = ("Redraw the entire face as a detailed, beautiful natural portrait. Restore coherent eyes, lips and teeth. "
                  "Follow the head angle, expression, gaze, mouth opening, framing and lighting of this moment.")
    return {"repair": repair, "reference": repair + REFERENCE_INSTRUCTION}


def redraw_prompt(repair):
    defaults = prompt_defaults()
    if "qwen_prompt" in repair:
        return repair["qwen_prompt"] or defaults["reference" if repair.get("reference") else "repair"]
    # Earlier recipes stored only the editable part of the instructions.
    text = repair.get("prompt", "")
    if not repair.get("reference"):
        return text or defaults["repair"]
    if repair.get("reference_edit") == "face_swap":
        return (LEGACY_FACE_SWAP_PROMPT + " " + text).rstrip()
    return (text or defaults["repair"]) + REFERENCE_INSTRUCTION


def workflow(options, repair=None):
    from ltx_graph import video_loaders
    graph = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    graph["5285:215"], graph["5285:216"], graph["5285:256"] = video_loaders(options)
    if repair:
        prepare = graph["5370"]["inputs"]
        prepare["crop_padding"] = repair["crop_padding"]
        prepare["detection_confidence"] = repair["detection_confidence"]
        interval = repair["anchor_interval"]
        prepare["anchor_interval"] = "16 frames (recommended)" if interval == 16 else f"{interval} frames"
        graph["5330"]["inputs"].update(feather_pixels=repair["feather_pixels"], color_match=repair["color_match"])
        encoder = graph["11"]["inputs"]
        encoder["prompt"] = redraw_prompt(repair)
        if repair.get("reference"):
            graph["identity"] = {"class_type": "LoadImage", "inputs": {"image": repair["reference"]["blob"]}}
            encoder["images.image_2"] = ["identity", 0]
        strength = repair.get("qwen_denoise", 1)
        if strength < 1:
            # The Qwen text encoder supplies an empty canvas. Partial denoising needs the actual source face.
            graph["source_latent"] = {"class_type": "VAEEncode", "inputs": {
                "pixels": encoder["images.image_1"], "vae": encoder["vae"]}}
            graph["12"]["inputs"].update(denoise=strength, latent_image=["source_latent", 0])
        graph["4880"]["inputs"]["cond_image_strength"] = repair.get("anchor_strength", .5)
    return graph


def settings(body):
    values = {}
    for key, default, low, high in (("crop_padding", .15, 0, 1.5), ("detection_confidence", .4, .1, .99),
                                     ("feather_pixels", 18, 0, 256), ("color_match", .65, 0, 1),
                                     ("qwen_denoise", 1, .05, 1), ("anchor_strength", .5, 0, 1)):
        value = body.get(key, default)
        if (type(value) not in (float, int) or not low <= value <= high
                or (key == "feather_pixels" and type(value) is not int)):
            raise ValueError(f"設定範囲を確認してください / Invalid face repair setting: {key}")
        values[key] = value
    interval = body.get("anchor_interval", 16)
    prompt_key = "qwen_prompt" if "qwen_prompt" in body else "prompt"
    prompt = body.get(prompt_key, "")
    # Past recipes can include a standard instruction in addition to 4000 user characters.
    max_length = 5000 if prompt_key == "qwen_prompt" else 4000
    if type(interval) is not int or interval not in ANCHOR_INTERVALS or not isinstance(prompt, str) or len(prompt) > max_length:
        raise ValueError("代表画像の間隔・補修指示を確認してください / Invalid anchor interval or prompt")
    return {**values, "anchor_interval": interval, prompt_key: prompt.strip()}


def reference_path(root, reference):
    blob = reference["blob"]
    if not re.fullmatch(r"[a-f0-9]{64}\.(png|jpe?g|webp)", blob) or not (root/"refs"/blob).is_file():
        raise ValueError(f"参照画像が見つかりません / Reference image missing: {reference['name']}")
    return root/"refs"/blob


def recipe(s, c, pid, body):
    import motion
    cid = body["cut"]
    cut = s.record(c,pid,cid)
    row = c.execute("SELECT * FROM clips WHERE pid=? AND cut=? AND job=? AND mode='final' AND status='done'",
                    (pid,cid,body["source"])).fetchone()
    if not row or cut["archived"]:
        raise ValueError("完成した動画を選んでください / Select a completed clip")
    parent = json.loads(row["snap"])
    source = external_media.candidate_path(s.DATA,"videos",row["job"]+".mp4",parent)
    if not source.is_file():
        raise ValueError("元動画がありません / Source video missing")
    cfg, audio, _ = motion.project(c,pid)
    # The source supplies timing and pixels only. A repair override lasts for this job.
    selected = video_models.version(body["model"]) if "model" in body else video_models.override(cut)
    cfg = video_models.effective(cfg, selected)
    model = video_models.config_version(cfg)
    fields=json.loads(cut["fields"])
    fit=motion.boundary_timing.fit(row,fields,cfg,audio)
    if motion.boundary_timing.insufficient(row):
        raise ValueError("結合後の尺で再生成してください / Render the merged interval before repair")
    if parent.get("external"):
        if "cutin_ms" in fields:
            a,b,audio = 0,max(1,round(parent["external"]["duration"]*cfg["fps"])),""
        else:
            a,b = fit["origin"] if fit else motion.interval(fields,cfg)
    else:
        a,b,audio,cfg["fps"] = parent["a"],parent["b"],parent["audio"],parent["config"]["fps"]
    if fit:a,b=motion.boundary_timing.processing_window(fit)
    if project_store.MANAGER:
        cfg.pop("url",None)
    repair = {"method": METHODS[model], "source": row["job"], "source_sha256": project_store.digest(source), **settings(body)}
    name = body.get("reference_name", "")
    if not isinstance(name, str):
        raise ValueError("参照画像を選び直してください / Select a reference image")
    if name:
        ref = c.execute("SELECT blob FROM refs WHERE pid=? AND name=?", (pid, name)).fetchone()
        repair["reference"] = {"name": name, "blob": ref["blob"] if ref else ""}
        reference_path(s.DATA, repair["reference"])
    repair["qwen_prompt"] = redraw_prompt(repair)
    repair.pop("prompt", None)
    if parent.get("external"):
        repair.update(import_path=parent["external"]["path"],fit=parent["external"]["fit"])
    if fit:
        repair["source_window"]=fit
        if parent.get("handles"):repair["source_handles"]=parent["handles"]
    result = {"face_repair":repair,"a":a,"b":b,"audio":audio,"config":cfg}
    if fit and fit.get("keep_end"):
        result["guide_window"]=fit["target"]
    elif not fit and parent.get("guide_window"):
        result["guide_window"]=parent["guide_window"]
    if "cutin_ms" in fields:
        result["cutin_ms"]=round((b-a)*1000/cfg["fps"])
    return result


@contextmanager
def prepared(root, snap):
    repair = snap["face_repair"]
    source = (external_media.material_path(root,repair["import_path"],"video") if "import_path" in repair
              else root/"videos"/(repair["source"]+".mp4"))
    if not source.is_file() or project_store.digest(source) != repair["source_sha256"]:
        raise ValueError("元動画が変更されています / Source video changed")
    stamp = external_media.stamp(source)
    with tempfile.TemporaryDirectory(dir=root/"jobs",prefix="repair-") as tmp:
        work = Path(tmp)
        clip, audio = source, None
        fps = snap["config"]["fps"]
        count = snap["b"]-snap["a"]
        window=repair.get("source_window")
        if "import_path" in repair or window:
            inputs,vf = media.fit_video(source,media.video_info(source),count,fps,repair.get("fit","hold"),work,
                                        "input",window,handles=repair.get("source_handles"))
            clip = work/"timeline.mp4"
            media.run("ffmpeg",["-y",*inputs,"-map","0:v:0","-an","-vf",vf+",pad=ceil(iw/2)*2:ceil(ih/2)*2",
                                "-frames:v",count,"-c:v","libx264","-qp","0","-preset","ultrafast",clip])
        streams = json.loads(media.run("ffprobe",["-v","error","-show_entries","stream=codec_type","-of","json",source]))
        has_audio = any(x["codec_type"]=="audio" for x in streams["streams"])
        if window and "import_path" not in repair and snap.get("audio") and (root/"audio"/snap["audio"]).is_file():
            media.ltx_audio(root/"audio"/snap["audio"],work,snap["a"],snap["b"],fps,0,0,playback_only=True)
            audio=work/"scene.wav"
        elif clip != source and has_audio:
            audio = work/"scene.wav"
            loop = ["-stream_loop","-1"] if repair.get("fit")=="loop" else []
            offset=(window["target"][0]-window["origin"][0])/fps if window else 0
            af=f"atrim=start={max(0,offset)},asetpts=PTS-STARTPTS,adelay={round(1000*max(0,-offset))}:all=1,apad"
            media.run("ffmpeg",["-y",*loop,"-i",source,"-vn","-af",af,"-t",str(count/fps),"-c:a","pcm_s16le",audio])
        elif not has_audio and snap["audio"] and (root/"audio"/snap["audio"]).is_file():
            media.ltx_audio(root/"audio"/snap["audio"],work,snap["a"],snap["b"],fps,0,0,playback_only=True)
            audio = work/"scene.wav"
        elif has_audio:
            audio = source
        if external_media.stamp(source) != stamp or media.inspect_clip(clip)[2] != count:
            raise ValueError("元動画の尺または内容が変わりました / Source timing or contents changed")
        yield work, clip, audio, source


def operation(s, pid, body):
    with s.db() as c:
        s.project(c, pid)
        snap = recipe(s, c, pid, body)
    config = project_store.runtime_config(snap["config"],"video")
    try:
        video_models.require_ltx().check_graph(config["url"], workflow(config["options"], snap["face_repair"]))
    except ValueError as exc:
        raise ValueError(f"{exc}\n顔補修の導入先を確認 / Check the video server: {INSTALL}") from exc
    job = s.uid()
    with s.db() as c:
        if recipe(s,c,pid,body) != snap:
            raise ValueError("元動画またはシーンが変わりました / Source or scene changed")
        c.execute("INSERT INTO clips(pid,cut,job,mode,parent,status,snap,created) VALUES(?,?,?,'final',?,'queued',?,?)",
                  (pid,body["cut"],job,body["source"],json.dumps(snap,ensure_ascii=False),time.time_ns()))
    s.EVENT.set()
    return {"job":job}


def render(s,row,server):
    ltx = video_models.require_ltx()
    snap = json.loads(row["snap"])
    job = row["job"]
    started = time.monotonic()
    def report(text):
        s.update_job("clips", job, detail=text)
    repair = snap["face_repair"]
    if repair.get("method") != METHODS[video_models.config_version(snap["config"])]:
        raise ValueError("旧方式の予約です。元動画から補修を予約してください / Queue a new repair from the source clip")
    report("元動画を準備中 / Preparing source clip")
    count = snap["b"] - snap["a"]
    fps = snap["config"]["fps"]
    with prepared(s.DATA, snap) as (work, clip, audio, source):
        graph = workflow(snap["config"]["options"], repair)
        report("補修素材を送信 / Uploading repair inputs")
        if repair.get("reference"):
            ref = repair["reference"]
            image = reference_path(s.DATA, ref)
            if project_store.digest(image) != image.stem:
                raise ValueError(f"予約時の参照画像が変更されています / Queued reference changed: {ref['name']}")
            graph["identity"]["inputs"]["image"] = comfy.upload(server, image, image.stem)
        graph["5309"]["inputs"]["video"] = comfy.upload(server, clip, project_store.digest(clip))
        output = graph["5331"]["inputs"]
        # Avoid intermediate quantization before encoding to the source delivery format.
        output.pop("audio")
        output.update(filename_prefix="MVStudio/face_repair/" + job, crf=0, save_metadata=False)
        ticket = comfy.api(server, "/prompt", {"prompt": graph, "client_id": job})["prompt_id"]
        report("ComfyUIで受付済み / Submitted to ComfyUI")
        record = video_progress.wait(server, ticket, graph, "repair", report)
        item = ltx.history_video(record, ticket, "5331")
        report("補修動画を受信・確認 / Downloading and checking repaired video")
        generated = work / "generated.mp4"
        generated.write_bytes(ltx.download_video(server, item))
        width, height, frames = media.inspect_clip(clip)
        info = media.video_info(generated)
        if ((info["width"], info["height"], info["frames"]) != (width, height, frames)
                or Fraction(info["fps"]) != fps or not info["cfr"]):
            raise ValueError("補修結果の尺・寸法が一致しません / Unexpected repair output timing or size")
        report("音声と合わせて保存中 / Saving repaired clip")
        plan = {"segments": [(source, "video", count)], "segment_options": {}}
        encoding, sar = media.delivery_args(fps, size=(width, height)), "1"
        tags = dict(color_space="bt709", color_range="tv", color_transfer="bt709", color_primaries="bt709")
        original = media.video_info(source)
        if (original["codec_name"] == "h264" and original["pix_fmt"] == "yuv420p"
                and Fraction(original["fps"]) == fps and (original["width"], original["height"]) == (width, height)):
            try:
                encoding, sar, tags = media.color_encoding(plan, fps)
            except ValueError:
                pass  # Keep the normal delivery format for unsupported external color profiles.
        matrix = tags.get("color_space", "bt709")
        color_range = tags.get("color_range", "tv")
        vf = (f"scale=out_color_matrix={matrix}:out_range={color_range},format=yuv420p,setsar={sar},"
              + media.frame_color_tags(tags))
        args = ["-i", generated]
        if audio:
            audio_codec = media.run("ffprobe", ["-v", "error", "-select_streams", "a:0", "-show_entries",
                                    "stream=codec_name", "-of", "csv=p=0", audio]).decode().strip()
            args += ["-i", audio, "-map", "0:v:0", "-map", "1:a:0", "-c:a", "copy" if audio_codec == "aac" else "aac"]
        result = work / "repaired.mp4"
        media.run("ffmpeg", ["-y", *args, "-vf", vf, *encoding, "-t", str(count/fps), "-movflags", "+faststart", result])
        if media.inspect_clip(result) != (width, height, count) or project_store.digest(source) != repair["source_sha256"]:
            raise ValueError("補修中に素材または尺が変わりました / Source or timing changed during repair")
        os.replace(result, s.DATA / "videos" / (job + ".mp4"))
    s.update_job("clips", job, status="done", detail="", elapsed_ms=round(1000 * (time.monotonic()-started)))
