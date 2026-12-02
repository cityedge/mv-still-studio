"""Run the local LTX graph with resumable first and second passes."""
import copy
import json
import math
import re
import hashlib
import uuid
import tempfile
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlencode

import comfy
import ltx_graph
from ltx_graph import dimensions
import media
import vocal_stems
import external_media
import project_store
import diagnostics
import video_progress
import ltx_msr
import video_reference

SPLIT = "219:220"
FIRST = "218:206"
SECOND = "219:207"
SAVE = "99001"
LOAD = "99002"
MODEL_DEFAULTS = {"ltx_version":"2.3", "use_gguf_model":True,
    "unet_name":"",
    "clip_name1":"gemma-3-12b-it-abliterated-sikaworld-high-fidelity-edition.safetensors",
    "clip_name2":"ltx-2.3_text_projection_bf16.safetensors", "vae_name":"LTX23_video_vae_bf16.safetensors",
    "audio_vae_name":"LTX23_audio_vae_bf16.safetensors", "upscale_model_name":"ltx-2.3-spatial-upscaler-x2-1.1.safetensors"}
MODEL_DEFAULTS_25 = {"ltx_version":"2.5", "use_gguf_model":False, **ltx_msr.GUIDE_STRENGTHS,
    "diffusion_model_name":"ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors",
    "clip_name1":"gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors",
    "vae_name":"ltx-2.5-video-vae-conv-bf16.safetensors",
    "audio_vae_name":"ltx-2.5-audio-vae-bf16.safetensors",
    "upscale_model_name":"ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors"}
VERSIONS = ("2.3", "2.5")
DEFAULTS = {"url": comfy.DEFAULT_URL, "width":768, "height":384, "fps":24, "pre_frames":0,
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


def rough_schedule(graph):
    """Keep the endpoints of the installed first-pass schedule in at most four steps."""
    sigmas_link = graph[FIRST]["inputs"]["sigmas"]
    node = graph[sigmas_link[0]]
    if node["class_type"]!="ManualSigmas":
        raise ValueError("ラフ試写には第1パスのManualSigmasが必要です / Unsupported rough-preview schedule")
    values = [v.strip() for v in node["inputs"]["sigmas"].split(",") if v.strip()]
    if len(values)<2 or not all(math.isfinite(float(v)) for v in values):
        raise ValueError("第1パスのシグマ列を確認 / Invalid first-pass schedule")
    if len(values)>5:
        values = [values[round(i*(len(values)-1)/4)] for i in range(5)]
    node["inputs"]["sigmas"] = ", ".join(values)
    return len(values)-1


def frame(ms, fps):
    return round(int(ms) * int(fps) / 1000)


def stamp(ms):
    seconds, ms = divmod(int(ms), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def settings(raw):
    cfg = {**DEFAULTS, **{k:raw[k] for k in DEFAULTS if k in raw}}
    cfg["url"] = comfy.normalize_url(cfg["url"])
    for k, lo, hi in [("width",64,4096),("height",64,4096),("fps",1,120),("pre_frames",0,250),("tail_loss_frames",0,250)]:
        cfg[k] = int(cfg[k])
        if not lo <= cfg[k] <= hi:
            raise ValueError("Invalid " + k)
    if not isinstance(cfg["options"], dict):
        raise ValueError("LTX settings must be a JSON object")
    return cfg


def model_options(options):
    version = str(options.get("ltx_version", "2.3"))
    if version not in VERSIONS:
        raise ValueError("動画モデルはLTX 2.3／2.5を選択してください / Select LTX 2.3 or 2.5")
    if version == "2.5" and options.get("use_gguf_model"):
        raise ValueError("LTX 2.5はSafetensors設定を使用します / LTX 2.5 uses Safetensors settings")
    opts = {k:v for k,v in options.items() if k in (
        "ltx_version","use_gguf_model","unet_name","diffusion_model_name","clip_name1","clip_name2",
        "vae_name","audio_vae_name","upscale_model_name","use_sage_attention","enable_fp16_accumulation",
        "use_custom_loras","lora_count","workflow_values") or k in ltx_msr.DEFAULTS or k.startswith(("pass1_", "pass2_", "lora_", "first_pass_strength_", "second_pass_strength_"))}
    if "use_loras" in options:
        opts["use_custom_loras"] = bool(options["use_loras"])
    slots = options.get("loras") or []
    if slots:
        opts.setdefault("lora_count", len(slots))
    for i,lora in enumerate(slots,1):
        opts["lora_"+str(i)] = lora.get("name") or "[none]"
        for key in ("first_pass_strength","second_pass_strength"):
            opts[key+"_"+str(i)] = lora.get(key,lora.get("strength",1))
    return {**(MODEL_DEFAULTS_25 if version == "2.5" else MODEL_DEFAULTS), **opts, "ltx_version":version}


def gguf_models(server):
    return comfy.model_choices(server, "UnetLoaderGGUF", "unet_name")


def resolve_gguf(server, options, info=None):
    opts = model_options(options)
    if str(opts["ltx_version"]) == "2.5" or not opts["use_gguf_model"]:
        return None
    choices = gguf_models(server) if info is None else choices_from_info(info, "UnetLoaderGGUF", "unet_name")
    name = opts["unet_name"]
    if name in choices:
        return name

    def basename(path):
        return path.replace("\\", "/").rsplit("/", 1)[-1].casefold()

    if name:
        matches = [item for item in choices if basename(item) == basename(name)]
    else:
        # Auto-detect only the known 2.3 distilled 1.1 backbone, never a different family.
        pattern = r"ltx[-_. ]?2[._-]3[-_. ]22b[-_. ]distilled[-_. ]1[._-]1[-_. ](?:i?q[1-8]\w*|bf16|f16)\.gguf"
        matches = [item for item in choices if str(opts["ltx_version"]) == "2.3" and re.fullmatch(pattern, basename(item))]
    if len(matches) == 1:
        return matches[0]
    models = [item for item in choices if "ltx" in item.casefold()]
    raise ValueError(f"LTX GGUFを選択してください / Select the installed LTX GGUF · {server}\n"
                     f"指定 / Requested: {name or 'Auto'}\nLTX: {', '.join(models) or '—'}\n"
                     "素材・動画設定 → 設定ワークフローを書き出す → ComfyUIで選択・保存 → 読み込み / "
                     "Assets & video settings → Export settings workflow → select in ComfyUI, save and import")


# Model fields in a graph and their corresponding project option.
MODEL_FIELDS = {
    "UnetLoaderGGUF": {"unet_name": "unet_name"},
    "DiffusionModelLoaderKJ": {"model_name": "diffusion_model_name"},
    "UNETLoader": {"unet_name": "diffusion_model_name"},
    "DualCLIPLoaderGGUF": {"clip_name1": "clip_name1", "clip_name2": "clip_name2"},
    "CLIPLoader": {"clip_name": "clip_name1"},
    "VAELoaderKJ": {"vae_name": "vae_name"},
    "VAELoader": {"vae_name": "vae_name"},
    ltx_msr.LOADER: {"lora_name": "msr_lora_name"},
    "LatentUpscaleModelLoader": {"model_name": "upscale_model_name"},
    "LoraLoaderModelOnly": {"lora_name": "lora_name"},
}


def choices_from_info(info, kind, field):
    spec = info.get(kind, {}).get("input", {}).get("required", {}).get(field, [])
    if spec and isinstance(spec[0], list):
        return spec[0]
    if len(spec) > 1 and spec[0] == "COMBO":
        return spec[1].get("options", [])
    return []


def model_catalog(server, options):
    opts = model_options(options)
    v25 = str(opts["ltx_version"]) == "2.5"
    backbone = "UnetLoaderGGUF" if opts["use_gguf_model"] and not v25 else "UNETLoader"
    types = (backbone, "CLIPLoader" if v25 else "DualCLIPLoaderGGUF", "VAELoader", "LatentUpscaleModelLoader")
    info = comfy.api(server, "/object_info")
    fields = {}
    for kind in types:
        for field, key in MODEL_FIELDS[kind].items():
            choices = choices_from_info(info, kind, field)
            if kind == "UnetLoaderGGUF":
                choices = [name for name in choices if "ltx" in name.casefold()]
            fields[key] = choices
            if key == "vae_name":
                fields["audio_vae_name"] = choices
    return {"fields": fields, "missing_nodes": [k for k in types if k not in info]}


def check_graph(server, graph, info=None):
    if info is None: info = comfy.api(server, "/object_info")
    missing = set()
    for node in graph.values():
        kind = node["class_type"]
        if kind not in info:
            missing.add(kind)
            continue
        for field in MODEL_FIELDS.get(kind, {}):
            value = node["inputs"][field]
            choices = choices_from_info(info, kind, field)
            if value not in choices:
                missing.add(f"{kind}.{field}: {value}")
    if missing:
        raise ValueError("ComfyUIの不足ノード・モデル / Missing nodes or models:\n" + "\n".join(sorted(missing)))


def project_pass2_seed(options):
    return options.get("workflow_values", {}).get("node:219:189.noise_seed",
                                                ltx_graph.TEMPLATE["219:189"]["inputs"]["noise_seed"])


def saved_pass2_seed(path):
    graph = json.loads(path.read_text(encoding="utf-8"))
    return graph.get("219:189", {}).get("inputs", {}).get("noise_seed")


def stage(full, mode, key, job, *, pass2_strength=None, pass2_seed=None):
    graph = copy.deepcopy(full)
    expected = {FIRST:"SamplerCustomAdvanced", SECOND:"SamplerCustomAdvanced", SPLIT:"LTXVSeparateAVLatent",
                "273":"VHS_VideoCombine","936":"VAEDecode","530":"ImageFromBatch"}
    if any(graph.get(k,{}).get("class_type") != v for k,v in expected.items()) or graph[SPLIT]["inputs"].get("av_latent") != [FIRST,1]:
        raise ValueError("LTX I2V graph differs / 1パス生成のグラフを確認してください")
    video = graph["273"]["inputs"]
    video.update(filename_prefix="MV_Studio/"+job, save_output=True, save_metadata=False)
    outputs = ["273"]
    first_only = mode in ("draft","rough","direct")
    msr = "msr:loader" in graph
    if first_only:
        if mode == "direct":
            # This named eight-step recipe uses the distilled schedule even if the project customizes pass 1.
            graph["218:209"]["inputs"]["sigmas"] = ltx_graph.TEMPLATE["218:209"]["inputs"]["sigmas"]
        if "delivery_resize" in graph:
            video["images"] = graph["delivery_resize"]["inputs"]["image"]
        clean_video = ["219:903",2] if msr else [SPLIT,0]
        graph["936"]["inputs"]["samples"] = clean_video
        if mode=="draft":
            graph[SAVE] = {"class_type":"MVStudioNextSaveAV","inputs":{"key":key,"video":clean_video,"audio":[SPLIT,1]}}
            outputs.append(SAVE)
    else:
        if pass2_seed is not None:
            graph["219:189"]["inputs"]["noise_seed"] = pass2_seed
        if msr:
            ltx_msr.resume_clean_video(graph, LOAD)
            if pass2_strength is not None:
                graph["msr:guide2"]["inputs"]["strength"] = pass2_strength
        for n in graph.values():
            for name,link in n["inputs"].items():
                if isinstance(link,list) and link[0] == SPLIT:
                    n["inputs"][name] = [LOAD,link[1]]
        graph[LOAD] = {"class_type":"MVStudioNextLoadAV","inputs":{"key":key}}
    kept = {}
    def visit(node):
        if node in kept:
            return
        kept[node] = graph[node]
        for link in graph[node]["inputs"].values():
            if isinstance(link,list) and len(link)==2 and isinstance(link[0],str) and link[0] in graph:
                visit(link[0])
    for node in outputs:
        visit(node)
    if (FIRST in kept, SECOND in kept) != (first_only, not first_only):
        raise ValueError("Unexpected sampler dependencies / サンプラー接続を確認")
    if any(n["class_type"].startswith("VRGDG_") or n["class_type"] == "IndexedImageFromFolder_ForRemakeMode" for n in kept.values()):
        raise ValueError("旧試写の追加ノードを変換できません。1パス生成を作り直してください / Re-run pass 1")
    return kept


def add_handles(graph, snap, job, before):
    """Save only requested picture handles; leave the independently encoded body intact."""
    count=snap["b"]-snap["a"]
    output=graph["273"]["inputs"]
    for side,start,length in (("before",0,before),("after",before+count,snap["config"]["tail_loss_frames"])):
        if not length:continue
        cut="handle_"+side
        graph[cut]={"class_type":"ImageFromBatch","inputs":{"image":["936",0],"batch_index":start,"length":length}}
        images=[cut,0]
        if output["images"][0]=="delivery_resize":
            resize=cut+"_resize"
            graph[resize]={"class_type":"ImageScale","inputs":{**graph["delivery_resize"]["inputs"],"image":images}}
            images=[resize,0]
        inputs={k:v for k,v in output.items() if k!="audio"}
        graph[cut+"_save"]={"class_type":"VHS_VideoCombine","inputs":{
            **inputs,"images":images,"filename_prefix":"MV_Studio/"+job+"_"+side}}


def collect_handles(graph, root, job, size, fetch):
    handles={}
    for side in ("before","after"):
        node="handle_"+side
        if node+"_save" not in graph:continue
        count=graph[node]["inputs"]["length"]
        path=media.handle_path(root/"videos"/(job+".mp4"),side)
        path.parent.mkdir(parents=True,exist_ok=True)
        expected=(*size,count)
        try:
            present=path.is_file() and media.inspect_clip(path)==expected
        except (ValueError,IndexError,KeyError):
            present=False
        if not present:
            data=fetch(node+"_save",side)
            with tempfile.NamedTemporaryFile(dir=path.parent,suffix=".part",delete=False) as f:
                temp=Path(f.name)
                f.write(data)
            try:
                if media.inspect_clip(temp)!=expected:
                    raise ValueError("追加フレームの寸法・尺が一致しません / Unexpected video handle dimensions or length")
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
        handles[side]=count
    return handles


def execute(root, job, mode, parent, snap, progress, server=None):
    result_snapshot=snap
    progress("生成素材を準備 / Preparing generation inputs")
    diagnostics.record("event","video_prepare",mode=mode,parent=parent)
    cfg = {**snap["config"], "url":server} if server else project_store.runtime_config(snap["config"],"video")
    snap={**snap,"config":cfg}
    reference = snap.get("video_reference", {})
    video_reference.check(reference, cfg, root)
    server = cfg["url"]
    work = root/"jobs"/(parent or job)
    work.mkdir(parents=True,exist_ok=True)
    graph_path = work/"full.json"
    full = json.loads(graph_path.read_text("utf-8")) if mode == "final" else None
    legacy = full is not None and full.get("530", {}).get("class_type") != "ImageFromBatch"
    image = ""
    if not snap.get("t2v"):
        still = external_media.material_path(root,snap["image_external"],"image") if snap.get("image_external") else root/"images"/snap["image"]
        image = comfy.upload(server, still, hashlib.sha256(still.read_bytes()).hexdigest())
    before, frames = media.ltx_window(snap["a"],snap["b"],cfg["pre_frames"],cfg["tail_loss_frames"])
    if full is None or legacy:
        if legacy:
            full = ltx_graph.convert_saved_draft(full, image, work, snap, before)
        else:
            options = model_options(cfg["options"])
            if options["use_gguf_model"] and str(options["ltx_version"]) == "2.3":
                options["unet_name"] = snap.get("gguf_model") or resolve_gguf(server, cfg["options"])
            size = snap["render_size"] if mode in ("rough","direct") else pass1_dimensions(cfg)
            if reference.get("enabled"):
                snap = {**snap, "video_reference": video_reference.clip_reference(snap, mode)}
            full = ltx_graph.build(snap, options, image, work, size, before, frames)
            if mode == "draft":
                graph_path.write_text(json.dumps(full, ensure_ascii=False), encoding="utf-8")
    if mode=="final" and not legacy:
        # Rebind every local/uploaded input after a folder move or ComfyUI restart.
        ltx_graph.bind_io(full,image,work,snap,before)
    if "msr:reference" in full:
        source = root/"refs"/reference["blob"]
        full["msr:reference"]["inputs"]["image"] = comfy.upload(server, source, source.stem)
    cache_path=root/"latents"/((parent or job)+".safetensors")
    cache_path.parent.mkdir(parents=True,exist_ok=True)
    graph = stage(full,mode,str(cache_path.resolve()),job,pass2_strength=reference.get("msr_guide2_strength"),
                  pass2_seed=snap.get("pass2_seed"))
    add_handles(graph,snap,job,before)
    # A resumed pass consumes its saved A/V latents. If a saved graph also reads
    # conditioning.wav, keep that exact guide or reconstruct it from its recorded stem.
    needs_guide = "927" in graph and not (parent and (work/"conditioning.wav").is_file())
    guide = vocal_stems.stem_path(root,snap["vocal_stem"]) if needs_guide and snap.get("vocal_stem") else None
    if guide and not guide.is_file():
        raise ValueError("生成時に指定した分離ボーカルがありません / Recorded vocal stem is missing")
    progress("シーンの音声を準備 / Preparing scene audio")
    media.ltx_audio(root/"audio"/snap["audio"],work,snap["a"],snap["b"],cfg["fps"],before,cfg["tail_loss_frames"],
                    guide=guide,playback_only=not needs_guide)
    if "msr:loader" in graph:
        ltx_msr.require(comfy.api(server,"/object_info"), {"msr_lora_name":graph["msr:loader"]["inputs"]["lora_name"]})
    rough_steps = rough_schedule(graph) if mode=="rough" else None
    progress("ノードとモデルを確認 / Checking nodes and models")
    check_graph(server, graph)
    submitted = root/"jobs"/job
    submitted.mkdir(parents=True, exist_ok=True)
    (submitted/"prompt.api.json").write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
    # A lost HTTP reply can still mean that ComfyUI accepted the prompt.
    requested_id = str(uuid.uuid4())
    receipt = submitted/"submission.json"
    project_store.atomic_json(receipt, {"server":server, "prompt_id":requested_id})
    ticket = comfy.api(server,"/prompt",{"prompt":graph,"client_id":job,"prompt_id":requested_id})["prompt_id"]
    if ticket != requested_id:  # Older ComfyUI versions allocate their own IDs.
        project_store.atomic_json(receipt, {"server":server, "prompt_id":ticket})
    progress("ComfyUIで受付済み / Submitted to ComfyUI")
    rec = video_progress.wait(server, ticket, graph, mode, progress)
    output = history_video(rec,ticket)
    cache = ""
    if mode=="draft":
        cache = next(iter(rec.get("outputs",{}).get(SAVE,{}).get("mv_cache",[])),"")
        if not cache or not Path(cache).is_file():
            raise ValueError("潜在データを確認できません / Checkpoint unavailable on this PC")
        if Path(cache).resolve()!=cache_path.resolve():
            raise ValueError("潜在データの保存先がプロジェクトと一致しません / Unexpected checkpoint location")
    temp = root/"videos"/(job+".part")
    progress("生成動画を受信 / Downloading generated video")
    diagnostics.record("event","video_download_start",prompt_id=ticket)
    temp.write_bytes(download_video(server,output))
    if "handle_before_save" in graph or "handle_after_save" in graph:
        handles=collect_handles(graph,root,job,media.inspect_clip(temp)[:2],
                                lambda node,side:download_video(server,history_video(rec,ticket,node)))
        result_snapshot["handles"]={**handles,"fps":cfg["fps"]}
    diagnostics.record("event","video_download_end",prompt_id=ticket)
    return temp, cache, rough_steps


def history_video(rec, ticket, output_node="273"):
    status = rec.get("status",{})
    if status.get("status_str")=="error":
        for kind, detail in status.get("messages",[]):
            if kind=="execution_error":
                raise RuntimeError(f"ComfyUI {detail.get('node_type','')} ({detail.get('node_id','')}): "
                                   +str(detail.get('exception_message','Generation failed'))[:2800])
        raise RuntimeError(str(status.get("messages",[]))[-3000:])
    out = rec.get("outputs",{})
    files = [item for values in out.get(output_node,{}).values() if isinstance(values,list) for item in values
             if isinstance(item,dict) and str(item.get("filename","")).lower().endswith(".mp4")]
    if not files:
        raise RuntimeError("No MP4 in ComfyUI history: "+ticket)
    return files[-1]


def download_video(server, item):
    return comfy.request(server,"/view?"+urlencode({k:item[k] for k in ("filename","subfolder","type") if k in item}))
