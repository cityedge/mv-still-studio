"""ComfyUI Kandinsky Video SR, using the INT8 fast/latent profile."""
import json
import uuid
from fractions import Fraction
from math import ceil
from urllib.parse import urlencode
from urllib.request import urlopen

import comfy
import media
import upscale_stream
import video_progress

MODEL = "kandinsky-vsr-fast"
LOADER = "KandinskyVideoSRLoader"
ENGINE = "KandinskyVideoSRUpscale"
REPO = "https://github.com/PedroMarinhoDev/ComfyUI-KandinskySR"
FILES = {
    "dit": ("diffusion_models", "kandinsky6_vsr_2.0_distilled2steps_int8_convrot.safetensors"),
    "kvae": ("vae", "kandinsky_kvae_3d_2.0_t4s16_bf16.safetensors"),
    "upscaler_x2": ("latent_upscale_models", "kandinsky6_sr_latent_upscaler_x2_bf16.safetensors"),
    "upscaler_x4": ("latent_upscale_models", "kandinsky6_sr_latent_upscaler_x4_bf16.safetensors"),
}
NODES = ("LoadVideo", LOADER, ENGINE, "SaveVideo")
MAX_WINDOW = 121
WINDOW_OVERLAP = 9  # Temporal cross-fade in KandinskySR, independent of spatial tile overlap.


def window_frames(frames):
    """Keep the original window count, using the shortest 8n+1 span that covers the clip."""
    if frames <= MAX_WINDOW:
        return MAX_WINDOW  # A single window is already padded to the actual aligned length by the node.
    remaining = frames - WINDOW_OVERLAP
    windows = ceil(remaining / (MAX_WINDOW - WINDOW_OVERLAP))
    # Each window advances by a multiple of eight after the shared nine frames.
    return WINDOW_OVERLAP + 8 * ceil(remaining / (8 * windows))


def requirements(info, runtime=None):
    rows = []
    for kind in NODES:
        row = {"kind": "node", "name": kind, "status": "unknown" if info is None else
               "present" if kind in info else "missing"}
        if kind in (LOADER, ENGINE):
            row.update(package="ComfyUI-KandinskySR", url=REPO)
        rows.append(row)
    for field, (folder, filename) in FILES.items():
        choices = comfy.choices_from_info(info or {}, LOADER, field)
        matches = [n for n in choices if n.replace("\\", "/").split("/")[-1] == filename]
        preferred = [n for n in matches if n.replace("\\", "/") == "kandinsky-sr/" + filename]
        found = preferred or matches
        rows.append({"kind": "model", "name": filename, "folder": "models/"+folder+"/kandinsky-sr",
                     "status": "unknown" if LOADER not in (info or {}) else "present" if len(found)==1 else "missing",
                     "found": found, "field": field})
    rows.append({"kind": "tool", "name": "Triton / CUDA SM80+ (ComfyUI)",
                 "status": "unknown" if runtime is None else "present" if runtime["ready"] else "missing",
                 "found": [runtime["detail"]] if runtime else [],
                 "reason": ["ComfyUIのPythonで確認。新版のStudio用LTXノードで自動確認できます。",
                            "Check in ComfyUI Python, or update Studio’s LTX nodes for automatic detection."]})
    return rows


def runtime_info(server):
    try:
        data = json.loads(comfy.request(server, "/mv-studio/kandinsky-runtime", timeout=4))
        if isinstance(data.get("ready"), bool) and isinstance(data.get("detail"), str):
            return data
    except (RuntimeError, ValueError, AttributeError):
        pass
    return None


def installed_models(server):
    info = json.loads(comfy.request(server, "/object_info", timeout=12))
    rows = requirements(info, runtime_info(server) if LOADER in info else None)
    missing = [row["name"] for row in rows if row["status"] == "missing"]
    if missing:
        raise ValueError("Kandinsky高速版の導入環境を確認 / Missing on "+server+": "+", ".join(missing))
    return {row["field"]: row["found"][0] for row in rows if row["kind"] == "model"}


def process(source, work, settings, spec, report, cancelled):
    server = settings["server"]
    audio_mode = settings.get("audio_mode","keep")
    report("Kandinsky · モデルを確認 / Checking models")
    models = installed_models(server)
    # The native node decimates >24 fps. Carry every frame through SR at 24,
    # then restore the original clock and original audio at delivery.
    fps = Fraction(spec["fps"])
    input_path = source
    if fps > 24:
        input_path = work / "frames-24.mp4"
        report("全フレームを24 fpsで準備 / Preparing all frames at 24 fps")
        upscale_stream.run(["ffmpeg","-y","-i",source,"-map","0:v:0","-an","-vf","settb=1/24,setpts=N",
                            "-r","24","-c:v","libx264","-preset","ultrafast","-qp","0",input_path],work,"retime",cancelled)
    upscale_stream.check_cancel(cancelled)
    input_key = settings["source_sha256"] + ("-24fps" if fps > 24 else "")
    native,ticket = infer(server,models,input_path,input_key,spec["scale"],spec["input"]["frames"],work,report,cancelled)
    target = work/"result.mp4"
    report("作品サイズ・音声で保存 / Encoding delivery video")
    vf = f"settb={fps.denominator}/{fps.numerator},setpts=N," + delivery_filter(spec)
    audio_input,audio_args,codec = upscale_stream.audio_options(source,audio_mode,spec.get("audio_kbps",256))
    upscale_stream.run(["ffmpeg","-y","-i",native,*audio_input,"-map","0:v:0","-vf",vf,"-r",spec["fps"],
                        *media.delivery_args(fps,size=spec["size"],quality=spec.get("quality")),*audio_args,"-movflags","+faststart",target],work,"delivery",cancelled)
    return target, {"prompt_id":ticket,"models":models,"scale":spec["scale"],"audio_codec":codec,"audio_mode":audio_mode}


def infer(server,models,input_path,input_key,scale,frames,work,report,cancelled):
    report("Kandinsky · 入力を転送 / Uploading video")
    tag = uuid.uuid4().hex
    filename = comfy.upload(server, input_path, input_key, streaming=True)
    graph = {
        "1": {"class_type":"LoadVideo", "inputs":{"file":filename}},
        "2": {"class_type":LOADER, "inputs":models},
        "3": {"class_type":ENGINE, "inputs":{"models":["2",0],"video":["1",0],"scale":f"{scale:g}x",
              "kernels":"fast","stitch":"latent","seed":1137,"overlap":0.2,"window_frames":window_frames(frames),"encoder":"h264 nvenc"}},
        "4": {"class_type":"SaveVideo","inputs":{"video":["3",0],"filename_prefix":"MV_Still_Studio/SR_"+tag,
                                                "format":"mp4","format.codec":"auto"}},
    }
    return run_graph(server, graph, "4", "Kandinsky", frames, work, report, cancelled, tag)


def run_graph(server, graph, output_node, label, frames, work, report, cancelled, tag=None):
    tag = tag or uuid.uuid4().hex
    upscale_stream.check_cancel(cancelled)
    ticket = comfy.api(server,"/prompt",{"prompt":graph,"client_id":tag})["prompt_id"]
    def cancel_remote():
        if cancelled():
            comfy.api(server, "/api/jobs/"+ticket+"/cancel", {})
            raise upscale_stream.Cancelled("中止しました / Cancelled")
    record = video_progress.wait(server,ticket,graph,"upscale",report,check_cancel=cancel_remote)
    item = comfy.history_video(record,ticket,output_node)
    report(label+" · 処理済み動画を取得 / Downloading video")
    native = work/"native.mp4"
    query = urlencode({k:item[k] for k in ("filename","subfolder","type") if k in item})
    with urlopen(server+"/view?"+query,timeout=90) as response, native.open("wb") as dest:
        for chunk in iter(lambda: response.read(1024*1024), b""):
            upscale_stream.check_cancel(cancelled)
            dest.write(chunk)
    if media.video_info(native)["frames"] != frames:
        raise ValueError(label+"のフレーム数が不一致 / Frame count changed during SR")
    return native,ticket


def delivery_filter(spec):
    w,h = spec["size"]
    cw,ch = spec["content_size"]
    return (f"scale={cw}:{ch}:flags=lanczos:out_color_matrix=bt709:out_range=tv,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1")
