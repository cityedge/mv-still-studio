"""Super-resolution engines sharing the Studio delivery contract."""
import hashlib
import math
import os
import tempfile
from fractions import Fraction
from pathlib import Path

import media
import upscale_stream
import kandinsky_sr
import kandinsky_file
import efrlfn_sr
from sr_delivery import center_crop, contained_size

REMOTE = (kandinsky_sr.MODEL, efrlfn_sr.MODEL)
WQHD = ((2560,1440), (1440,2560), (1920,1920))

MODEL = "realesr-animevideov3"
MODELS = {
    MODEL: {"label_ja":"アニメ動画（軽量）", "label_en":"Anime video (fast)", "scales":[2,3,4], "tile":0},
    "realesrgan-x4plus": {"label_ja":"実写・一般（高負荷）", "label_en":"Live action / general (slower)", "scales":[4], "tile":256},
    efrlfn_sr.MODEL: {"label_ja":"EfRLFN 高速（4倍から縮小）", "label_en":"EfRLFN fast (downsize from 4×)", "scales":[4]},
    kandinsky_sr.MODEL: {"label_ja":"Kandinsky Video SR 高速版", "label_en":"Kandinsky Video SR (fast)", "scales":[2,2.25,4]},
}
DEFAULT_EXE = Path(__file__).parent / "tools/realesrgan-ncnn-vulkan/realesrgan-ncnn-vulkan.exe"
OUTPUT_SIZES = {
    "landscape": ((1920,1080), (1280,720)),
    "portrait": ((1080,1920), (720,1280)),
    "square": ((1440,1440), (960,960)),
}
SIZES = tuple(size for group in OUTPUT_SIZES.values() for size in group)
DOUBLE = "2x"
FACTORS = {"2x":2, "2.25x":2.25, "4x":4}
CONTRACT = "mv-h264-bt709-v1"


def digest(path):
    value=hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b""):
            value.update(chunk)
    return value.hexdigest()


def executable(value="", model=MODEL):
    if model not in MODELS or model in REMOTE:
        raise ValueError("Unknown upscaling model")
    path=Path(value) if value else DEFAULT_EXE
    if not path.is_absolute() or not path.is_file():
        raise ValueError("Install_RealESRGAN.cmd を実行するか実行ファイルを指定してください / "
                         "Run Install_RealESRGAN.cmd or select the executable path")
    for scale in MODELS[model]["scales"]:
        for ext in ("param","bin"):
            name=f"{model}-x{scale}" if model==MODEL else model
            if not (path.parent/"models"/f"{name}.{ext}").is_file():
                raise ValueError(f"{model} が不足しています。Install_RealESRGAN.cmd を再実行 / Missing model; run Install_RealESRGAN.cmd")
    return path


def scaled_size(dimensions, mode):
    return [max(2, 2*int(n*FACTORS[mode]/2 + 0.5)) for n in dimensions]


def resolve_framing(model, framing=None):
    # Older projects and queued jobs used the engine's fixed framing.
    if framing is None:
        return "cover" if model == efrlfn_sr.MODEL else "contain"
    if framing not in ("contain", "cover"):
        raise ValueError("縦横比の合わせ方を確認してください / Invalid upscale framing")
    return framing


def job_framing(snap):
    source=snap.get("input") or {}
    if source.get("width") and source.get("height") and source["width"]*snap["size"][1]==source["height"]*snap["size"][0]:
        return "same"
    return resolve_framing(snap.get("model"),snap.get("framing"))


def parameters(source, size, fps=None, model=MODEL, *, input_info=None, native_scale=None, framing=None):
    if model not in MODELS:
        raise ValueError("Unknown upscaling model")
    info=input_info if input_info is not None else media.video_info(source)
    if isinstance(size,str) and size in FACTORS:
        if size != DOUBLE and model != kandinsky_sr.MODEL:
            raise ValueError("この倍率にはKandinskyが必要です / Select Kandinsky for this scale")
        if model == kandinsky_sr.MODEL:
            native_scale=FACTORS[size]
        size = scaled_size((info["width"],info["height"]),size)
    if not (isinstance(size,(list,tuple)) and len(size)==2
            and all(type(n) is int and n>0 and n%2==0 for n in size)):
        raise ValueError("超解像の出力サイズを確認してください / Unsupported upscale size")
    fps=info["fps"] if fps is None else fps
    if not info["cfr"] or Fraction(info["fps"])!=Fraction(str(fps)) or not 1<=float(Fraction(str(fps)))<=60:
        raise ValueError("元動画とタイムラインのFPSが異なるか可変FPSです / Source must have the timeline's constant FPS")
    if info.get("sample_aspect_ratio") not in (None,"N/A","0:1","1:1"):
        raise ValueError("正方画素の動画を使用してください / Square-pixel input required")
    if info.get("color_transfer") in ("smpte2084","arib-std-b67"):
        raise ValueError("HDRは未対応です。SDR動画を使用してください / HDR is not supported; use SDR video")
    if any(abs(float(x.get("rotation",0)))>.01 for x in info.get("side_data_list",[])):
        raise ValueError("回転メタデータを適用済みの動画を使用してください / Bake video rotation before upscaling")
    framing=resolve_framing(model,framing)
    w,h=info["width"],info["height"]
    ratio=(max if framing=="cover" else min)(size[0]/w,size[1]/h)
    if ratio>4:
        if framing=="cover" and min(size[0]/w,size[1]/h)<=4:
            raise ValueError("中央クロップでは4倍を超えます。黒帯ありに変更するか出力サイズを下げてください / "
                             "Center crop exceeds 4x. Use black bars or a smaller output")
        raise ValueError("元動画が小さすぎます。出力サイズを下げるか、より大きい採用動画を使ってください / "
                         "Target exceeds 4x. Choose a smaller output or a larger source clip")
    if model == kandinsky_sr.MODEL:
        scale=native_scale or min(MODELS[model]["scales"],key=lambda n: abs(n-ratio))
        if scale not in MODELS[model]["scales"]:
            raise ValueError("Unsupported Kandinsky scale")
    else:
        scale=next(n for n in MODELS[model]["scales"] if n>=max(2,math.ceil(ratio)))
    if model == efrlfn_sr.MODEL and framing=="cover":
        center_crop(w,h,*size)
    content=contained_size(w,h,*size) if framing=="contain" else list(size)
    spec={"input":info,"size":list(size),"content_size":content,"fps":str(Fraction(str(fps))),
          "scale":scale,"model":model,"contract":CONTRACT}
    # Keep old, byte-identical job keys, including when both modes give the same frame.
    if framing!=resolve_framing(model) and w*size[1]!=h*size[0]:
        spec["framing"]=framing
    return spec


def execute(source, output, settings, report=lambda message:None, cancelled=lambda:False, *, file_segments=False):
    """Decode -> AI -> one H.264 encode; all later concatenation can stream-copy."""
    model=settings.get("model",MODEL)
    remote=model in REMOTE
    exe=None if remote else executable(settings.get("executable",""),model)
    spec=parameters(source,settings["size"],settings["fps"],model,native_scale=settings.get("scale"),
                    framing=settings.get("framing"))
    if "quality" in settings:
        spec["quality"]=settings["quality"]
    if "audio_kbps" in settings:
        spec["audio_kbps"]=media.audio_bitrate(settings["audio_kbps"])
    if digest(source)!=settings["source_sha256"]:
        raise ValueError("元動画が変更されました。予約し直してください / Source changed; queue again")
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="upscale-",dir=output.parent) as tmp:
        work=Path(tmp)
        if model == efrlfn_sr.MODEL or (remote and file_segments):
            cache=output.with_suffix(".parts") if file_segments else work/"parts"
            target,result=kandinsky_file.segmented(source,work,cache,settings,spec,report,cancelled)
        elif remote:
            target,result=kandinsky_sr.process(source,work,settings,spec,report,cancelled)
        else:
            target,result=upscale_stream.process(source,work,exe,spec,MODELS[model]["tile"],
                settings.get("audio_mode","keep"),report,cancelled)
        actual=media.video_info(target)
        if [actual["width"],actual["height"]] != spec["size"]:
            raise ValueError("超解像後の寸法が不一致 / Upscaled dimensions differ")
        if actual["frames"]!=spec["input"]["frames"] or not actual["cfr"] or Fraction(actual["fps"])!=Fraction(spec["fps"]):
            raise ValueError("超解像後の尺が不一致 / Upscaled timing differs")
        if digest(source)!=settings["source_sha256"]:
            raise ValueError("処理中に元動画が変更されました / Source changed during processing")
        upscale_stream.check_cancel(cancelled)
        os.replace(target,output)
    return {**spec,**result,"output":actual,"source_sha256":settings["source_sha256"],
            **({"executable_sha256":digest(exe)} if exe else {})}
