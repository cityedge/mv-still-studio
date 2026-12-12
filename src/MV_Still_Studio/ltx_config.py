"""Saved LTX settings and generation geometry. Reading them requires no generation workflow."""
import json
import math
from functools import lru_cache

import comfy
from video_format import DEFAULT_CANVAS


MSR_LOADER = "ComfyUILTX25MSRICLoRALoader"
MSR_GUIDE = "ComfyUILTX25MSRMultiReferenceGuide"
MSR_LORA = "LTX-2.5-Licon-MSR-V2.safetensors"
MSR_REPO = "https://github.com/liconstudio/ComfyUI-LTX2.5-MSR"
MSR_MODELS = "https://huggingface.co/LiconStudio/LTX-2.5-Multiple-Subject-Reference"
GUIDE_STRENGTHS = {"msr_guide1_strength": 0.4, "msr_guide2_strength": 0.6}
FACE_ID_DEFAULTS = {"face_id_lora_strength": 0.8, "face_id_guidance": 1.0}
MSR_DEFAULTS = {"msr_lora_name": MSR_LORA, "msr_lora_strength": 1.0,
                **GUIDE_STRENGTHS}


def guide_strengths(options, reference):
    return {key: reference.get(key, options.get(key, MSR_DEFAULTS[key])) for key in GUIDE_STRENGTHS}


MODEL_DEFAULTS = {"ltx_version":"2.3",
    "diffusion_model_name":"ltx-2.3-22b-distilled-1.1_transformer_only_int8_convrot.safetensors",
    "clip_name1":"gemma_3_12B_it_int8_convrot.safetensors",
    "clip_name2":"ltx-2.3_text_projection_bf16.safetensors", "vae_name":"LTX23_video_vae_bf16.safetensors",
    "audio_vae_name":"LTX23_audio_vae_bf16.safetensors", "upscale_model_name":"ltx-2.3-spatial-upscaler-x2-1.1.safetensors"}
GGUF_DEFAULTS = {**MODEL_DEFAULTS, "diffusion_model_name":"ltx-2.3-22b-distilled-1.1-Q4_K_M.gguf",
    "clip_name1":"gemma-3-12b-it-abliterated-sikaworld-high-fidelity-edition.safetensors"}
MODEL_DEFAULTS_25 = {"ltx_version":"2.5", "use_gguf_model":False, **GUIDE_STRENGTHS,
    "diffusion_model_name":"ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors",
    "clip_name1":"gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors",
    "vae_name":"ltx-2.5-video-vae-conv-bf16.safetensors",
    "audio_vae_name":"ltx-2.5-audio-vae-bf16.safetensors",
    "upscale_model_name":"ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors"}
VERSIONS = ("2.3", "2.5")
DEFAULTS = {"url": comfy.DEFAULT_URL, **DEFAULT_CANVAS, "pre_frames":0,
            "tail_loss_frames":0, "options":MODEL_DEFAULTS}


WIDE = ((576,320), (896,512), (1024,576), (1344,768), (1920,1088))
CLASSIC = ((512,384), (768,576), (1024,768), (1536,1152))
PANORAMA = ((768,384), (1024,512), (1536,768), (1920,960))
RESOLUTION_PRESETS = {
    "16:9": WIDE, "9:16": tuple((h,w) for w,h in WIDE),
    "1:1": tuple((n,n) for n in (512,640,704,768,1024,1408)),
    "4:3": CLASSIC, "3:4": tuple((h,w) for w,h in CLASSIC),
    "2:1": PANORAMA, "1:2": tuple((h,w) for w,h in PANORAMA),
}
PRESET_MAX = {size:group[-1] for group in RESOLUTION_PRESETS.values() for size in group}
MAX_PIXELS = 1920 * 1088


def dimensions(config):
    return tuple((int(config[k]) // 64) * 64 for k in ("width", "height"))


@lru_cache(maxsize=128)
def max_dimensions(w, h):
    if (w,h) in PRESET_MAX:
        return PRESET_MAX[w,h]
    # Legacy canvases can have any aspect. Stay within 1% and never shrink an axis.
    candidates = ((a,b) for a in range(w, MAX_PIXELS // h + 1, 64)
                  for b in range(h, MAX_PIXELS // a + 1, 64)
                  if 100 * abs(a*h-b*w) <= b*w)
    return max(candidates, key=lambda p:(p[0]*p[1], -abs(p[0]/p[1]-w/h)), default=(w,h))


def render_scales(config):
    w,h = dimensions(config)
    maximum = max_dimensions(w,h)
    scales = [1]
    for scale in (1.5, 2):
        if scale == 1.5 and any(int(config[k]) % 128 for k in ("width","height")):
            continue
        if w*h*scale**2 <= MAX_PIXELS:
            scales.append(scale)
    if maximum != (w,h):
        scales.append("max")
    return scales


def pass1_dimensions(config):
    scale = config.get("render_scale", 1)
    if scale == "max":
        size = config.get("render_pass1_size")
        if size:
            return tuple(size)
        return tuple(n // 2 for n in max_dimensions(*dimensions(config)))
    # Existing checkpoints may predate the generation pixel limit.
    if scale not in (1, 1.5, 2):
        raise ValueError("この作品サイズでは指定した生成倍率を使えません / Unsupported generation scale for this canvas")
    return tuple(int(n * scale / 2) for n in dimensions(config))


def rough_dimensions(config):
    """Choose a small, 32-aligned canvas close to the actual final aspect."""
    w,h = dimensions(config)
    long_cap = min(256,max(w,h)//2)
    short_cap = min(160,min(w,h)//2)
    aspect = max(w,h)/min(w,h)
    min_short = min(96,short_cap,max(32,32*int(long_cap/aspect/32)))
    pairs = [(a,b) for b in range(min_short,short_cap+1,32)
             for a in range(b,long_cap+1,32)]
    a,b = min(pairs,key=lambda pair: (abs(math.log(pair[0]/pair[1]/aspect)),
                                      abs(pair[1]-128),pair[0]*pair[1]))
    return (a,b) if w>=h else (b,a)


def settings(raw):
    cfg = {**DEFAULTS, **{k:raw[k] for k in DEFAULTS if k in raw}}
    cfg["url"] = comfy.normalize_url(cfg["url"])
    for k, lo, hi in [("width",64,4096),("height",64,4096),("fps",1,120),("pre_frames",0,250),("tail_loss_frames",0,250)]:
        if k in ("width", "height"):
            value = cfg[k]
            if type(value) not in (str, int, float) or (isinstance(value, float) and not value.is_integer()):
                raise ValueError("Invalid " + k)
        cfg[k] = int(cfg[k])
        if not lo <= cfg[k] <= hi:
            raise ValueError("Invalid " + k)
    if not isinstance(cfg["options"], dict):
        raise ValueError("LTX settings must be a JSON object")
    return cfg


def is_gguf(options):
    return str(options.get("diffusion_model_name", "")).lower().endswith(".gguf")


def model_options(options):
    version = str(options.get("ltx_version", "2.3"))
    if version not in VERSIONS:
        raise ValueError("動画モデルはLTX 2.3／2.5を選択してください / Select LTX 2.3 or 2.5")
    if version == "2.5" and is_gguf(options):
        raise ValueError("LTX 2.5はSafetensors設定を使用します / LTX 2.5 uses Safetensors settings")
    opts = {k:v for k,v in options.items() if k in (
        "ltx_version","diffusion_model_name","clip_name1","clip_name2",
        "vae_name","audio_vae_name","upscale_model_name","use_sage_attention","enable_fp16_accumulation",
        "use_custom_loras","lora_count","workflow_values") or k in MSR_DEFAULTS or k.startswith(("pass1_", "pass2_", "lora_", "first_pass_strength_", "second_pass_strength_"))}
    if "use_loras" in options:
        opts["use_custom_loras"] = bool(options["use_loras"])
    slots = options.get("loras") or []
    if slots:
        opts.setdefault("lora_count", len(slots))
    for i,lora in enumerate(slots,1):
        opts["lora_"+str(i)] = lora.get("name") or "[none]"
        for key in ("first_pass_strength","second_pass_strength"):
            opts[key+"_"+str(i)] = lora.get(key,lora.get("strength",1))
    defaults = MODEL_DEFAULTS_25 if version == "2.5" else MODEL_DEFAULTS
    if not opts.get("diffusion_model_name"):
        opts.pop("clip_name1", None)  # Select the default model and encoder as a pair.
    return {**defaults, **opts, "ltx_version":version}


# Model fields in a graph and their corresponding project option.
MODEL_FIELDS = {
    "UnetLoaderGGUF": {"unet_name": "diffusion_model_name"},
    "DiffusionModelLoaderKJ": {"model_name": "diffusion_model_name"},
    "UNETLoader": {"unet_name": "diffusion_model_name"},
    "DualCLIPLoader": {"clip_name1": "clip_name1", "clip_name2": "clip_name2"},
    "DualCLIPLoaderGGUF": {"clip_name1": "clip_name1", "clip_name2": "clip_name2"},
    "CLIPLoader": {"clip_name": "clip_name1"},
    "VAELoaderKJ": {"vae_name": "vae_name"},
    "VAELoader": {"vae_name": "vae_name"},
    MSR_LOADER: {"lora_name": "msr_lora_name"},
    "LatentUpscaleModelLoader": {"model_name": "upscale_model_name"},
    "LoraLoaderModelOnly": {"lora_name": "lora_name"},
}


def saved_pass2_seed(path):
    graph = json.loads(path.read_text(encoding="utf-8"))
    return graph.get("219:189", {}).get("inputs", {}).get("noise_seed")
