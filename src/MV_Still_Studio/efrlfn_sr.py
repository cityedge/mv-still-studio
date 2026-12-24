"""Studio adapter for the optional, frame-independent EfRLFN ComfyUI node."""
from fractions import Fraction
import json

import comfy
import kandinsky_sr
import media
import upscale_stream

MODEL = "efrlfn-x4"
NODE = "MVStudioEfRLFN4"
LABEL = "EfRLFN · 4× / CUDA"
INSTALL = "Install_EfRLFN.cmd"
WEIGHT = "EfRLFN-4x-model.pt"


def runtime_info(server):
    try:
        data = json.loads(comfy.request(server, "/mv-studio/efrlfn-runtime", timeout=5))
        if isinstance(data, dict) and data.get("model") in ("present", "missing", "invalid"):
            return data
    except (RuntimeError, ValueError, OSError):
        pass
    return None


def requirements(info, runtime=None):
    rows = [{"kind": "node", "name": NODE, "package": INSTALL,
             "status": "unknown" if info is None else "present" if NODE in info else "missing"}]
    runtime = runtime or {}
    status = runtime.get("model", "unknown")
    rows.append({"kind":"model", "name":WEIGHT, "folder":"models/upscale_models",
                 "status":"missing" if status == "invalid" else status,
                 **({"reason":["SHA-256が一致しません","SHA-256 mismatch"]} if status == "invalid" else {})})
    for key, name in (("cuda","CUDA / PyTorch"), ("ffmpeg","FFmpeg"), ("ffprobe","ffprobe")):
        rows.append({"kind":"tool", "name":name+" (ComfyUI)",
                     "status":"unknown" if key not in runtime else "present" if runtime[key] else "missing"})
    if not runtime:
        for item in rows[1:]:
            item["reason"] = ["専用ノードの導入・再起動後に再確認", "Install or update the node, restart and check again"]
    return rows


def installed_models(server, *, custom_quality=False, require_contain=False):
    info = json.loads(comfy.request(server, "/object_info/"+NODE, timeout=12))
    runtime = runtime_info(server) if NODE in info else None
    missing = [r["name"] for r in requirements(info, runtime) if r["status"] != "present"]
    if missing:
        if runtime and runtime.get("model")=="invalid":
            missing.append("SHA-256 mismatch")
        raise ValueError("EfRLFNの導入環境を確認 / Check "+INSTALL+" · "+server+" · "+", ".join(missing))
    optional=info[NODE].get("input",{}).get("optional",{})
    if require_contain and "framing" not in optional:
        raise ValueError("EfRLFNで黒帯を付けるには Install_EfRLFN.cmd を再実行し、ComfyUIを再起動してください。中央クロップはそのまま使えます。"
                         " / For black bars, update via Install_EfRLFN.cmd and restart ComfyUI, or use center crop.")
    if custom_quality and "quality" not in optional:
        raise ValueError("画質を変更するには Install_EfRLFN.cmd を再実行し、ComfyUIを再起動してください。従来のCRF 16はそのまま使えます。"
                         " / Update via Install_EfRLFN.cmd and restart ComfyUI, or use CRF 16.")
    return {"model":WEIGHT}


def infer(server, chunk, key, spec, frames, work, report, cancelled):
    report("EfRLFN · 入力を転送 / Uploading video")
    upscale_stream.check_cancel(cancelled)
    filename = comfy.upload(server, chunk, key, streaming=True)
    w, h = spec["size"]
    graph = {"1":{"class_type":NODE, "inputs":{"video":filename, "width":w, "height":h,
                                              "fps":spec["fps"], "frames":frames}}}
    if spec.get("quality"):
        graph["1"]["inputs"]["quality"]=json.dumps(spec["quality"])
    if spec.get("framing")=="contain":
        graph["1"]["inputs"]["framing"]="contain"
    path, ticket = kandinsky_sr.run_graph(server, graph, "1", "EfRLFN", frames, work, report, cancelled)
    info = media.video_info(path)
    if (info["width"], info["height"]) != (w, h) or Fraction(info["fps"]) != Fraction(spec["fps"]) or not info["cfr"]:
        raise ValueError("EfRLFNの出力寸法・FPSが不一致 / Unexpected dimensions or FPS")
    return path, ticket


def assemble(segments, source, work, spec, mode, report, cancelled):
    """Each part already has Studio delivery headers. Only remux original audio once."""
    report("EfRLFN · 区間と音声を結合 / Joining segments and audio")
    fps = Fraction(spec["fps"])
    target = work/"result.mp4"
    clock = []
    if len(segments)==1:
        inputs = ["-i",segments[0].path]
    else:
        manifest = segments[0].path.parent/"parts.ffconcat"
        lines = []
        for part in segments:
            # Round cumulative times to avoid accumulated fractional-FPS drift.
            us = round(part.stop*1000000/fps) - round(part.start*1000000/fps)
            lines.append(f"file {part.path.name}\nduration {us/1e6:.6f}\n")
        manifest.write_text("".join(lines), encoding="ascii")
        inputs = ["-f","concat","-safe","1","-i",manifest]
        # A final one- or two-frame GOP lacks the usual B-frame decode delay.
        # Rebuild the continuous DTS clock while retaining display order (PTS).
        ticks = fps.denominator * 1000
        delay = 0 if spec.get("quality",{}).get("value")==0 else 2
        clock = ["-bsf:v", f"setts=dts=(N-{delay})*{ticks}:pts=round(PTS/{ticks})*{ticks}:duration={ticks}"]
    audio, args, codec = upscale_stream.audio_options(source,mode,spec.get("audio_kbps",256))
    upscale_stream.run(["ffmpeg","-y",*inputs,*audio,"-map","0:v:0","-c:v","copy",*clock,
                        "-video_track_timescale",str(fps.numerator*1000),*args,"-movflags","+faststart",target],
                       work,"mux",cancelled)
    return target, codec
