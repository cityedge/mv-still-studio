"""Optional Studio node. Encode once, without audio, for stream-copy assembly."""
from fractions import Fraction
import json
from pathlib import Path
import shutil
import subprocess as sp
import uuid

from aiohttp import web
import comfy.model_management as mm
from comfy.utils import ProgressBar
import folder_paths
from server import PromptServer
import torch

from . import engine
from .sr_delivery import center_crop, contained_size, delivery_args


def model_path():
    return Path(folder_paths.get_full_path_or_raise("upscale_models", engine.NAME))


@PromptServer.instance.routes.get("/mv-studio/efrlfn-runtime")
async def runtime(request):
    try:
        engine.verified(model_path())
        status = "present"
    except (FileNotFoundError, OSError):
        status = "missing"
    except ValueError:
        status = "invalid"
    return web.json_response({"model": status, "cuda": mm.get_torch_device().type == "cuda"
                              and torch.version.cuda is not None,
                              **{tool: bool(shutil.which(tool)) for tool in ("ffmpeg", "ffprobe")}})


def process(source, dest, width, height, fps, frames, quality=None, framing="cover"):
    data = sp.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=width,height", "-of", "json", source])
    video = json.loads(data)["streams"][0]
    w, h = video["width"], video["height"]
    vf = "scale=out_color_matrix=bt709:out_range=tv"
    if framing == "contain":
        rect = (0, 0, w, h)
        cw, ch = contained_size(w, h, width, height)
        if cw > 4*w or ch > 4*h:
            raise ValueError("Target exceeds 4x")
        vf += f",pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
    elif framing == "cover":
        rect = center_crop(w, h, width, height)
        cw, ch = width, height
    else:
        raise ValueError("Invalid upscale framing")
    device = mm.get_torch_device()
    if device.type != "cuda" or torch.version.cuda is None:
        raise RuntimeError("EfRLFN requires CUDA")
    # Leave room for feature maps when a generation model is still resident.
    mm.free_memory(512 * 1024**2 + w*h*1800, device)
    scaler = engine.Scaler(model_path(), device)
    prefix = ["ffmpeg", "-nostdin", "-v", "error"]
    decode = [*prefix, "-threads", "3", "-i", source, "-map", "0:v:0", "-an",
              "-vf", "scale=in_color_matrix=bt709", "-fps_mode", "passthrough",
              "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    encode = [*prefix, "-n", "-f", "rawvideo", "-pix_fmt", "rgb24",
              "-video_size", f"{cw}x{ch}", "-framerate", str(fps), "-i", "-",
              "-vf", vf + ",setsar=1",
              *delivery_args(fps, size=(width,height), quality=quality), "-threads", "6", dest]
    bar = ProgressBar(frames)
    children = []
    try:
        reader = sp.Popen(decode, stdout=sp.PIPE)
        children.append(reader)
        writer = sp.Popen(encode, stdin=sp.PIPE)
        children.append(writer)
        for n in range(frames):
            mm.throw_exception_if_processing_interrupted()
            raw = reader.stdout.read(w*h*3)
            if len(raw) != w*h*3:
                raise ValueError(f"EfRLFN: incomplete frame {n+1}/{frames}")
            writer.stdin.write(scaler.render(raw, w, h, rect, cw, ch))
            bar.update_absolute(n+1, frames)
        writer.stdin.close()
        if reader.stdout.read(1):
            raise ValueError("Unexpected extra frames")
        for proc in children:
            if proc.wait(timeout=90):
                raise RuntimeError("EfRLFN: FFmpeg failed")
    finally:
        for proc in children:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            for stream in (proc.stdin, proc.stdout):
                if stream:
                    stream.close()


class Video:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"video": ("STRING", {"default": "source.mp4"}),
                             "width": ("INT", {"default": 1920, "min": 2, "step": 2}),
                             "height": ("INT", {"default": 1080, "min": 2, "step": 2}),
                             "fps": ("STRING", {"default": "24"}),
                             "frames": ("INT", {"default": 95, "min": 1})},
                "optional": {"quality": ("STRING", {"default": ""}),
                             "framing": (["cover", "contain"],)}}

    OUTPUT_NODE = True
    RETURN_TYPES = ()
    FUNCTION = "upscale"
    CATEGORY = "MV Still Studio"

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float("nan")

    def upscale(self, video, width, height, fps, frames, quality="", framing="cover"):
        root = Path(folder_paths.get_input_directory()).resolve()
        source = (root / video).resolve()
        if not source.is_relative_to(root) or not source.is_file() or source.suffix.lower() != ".mp4":
            raise ValueError("Select an MP4 under ComfyUI/input")
        rate = Fraction(fps)
        if not 1 <= rate <= 60 or width % 2 or height % 2:
            raise ValueError("Use even dimensions and 1–60 fps")
        out = Path(folder_paths.get_temp_directory()) / ("studio_sr_"+uuid.uuid4().hex+".mp4")
        try:
            process(source, out, width, height, rate, frames, json.loads(quality) if quality else None, framing)
        except BaseException:
            out.unlink(missing_ok=True)
            raise
        return {"ui": {"videos": [{"filename": out.name, "subfolder": "", "type": "temp"}]}}


NODE_CLASS_MAPPINGS = {"MVStudioEfRLFN4": Video}
NODE_DISPLAY_NAME_MAPPINGS = {"MVStudioEfRLFN4": "Studio · EfRLFN 4× (video only)"}
