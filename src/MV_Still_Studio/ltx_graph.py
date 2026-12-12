"""Bind one Studio cut to the bundled two-pass ComfyUI API workflow."""
import copy
import json
import ltx_msr
import ltx_face_id
from ltx_config import dimensions, is_gguf
from pathlib import Path

TEMPLATE = json.loads(Path(__file__).with_name("workflow_ltx_i2v.json").read_text("utf-8"))


def bind_loras(graph, options, base):
    for pass_no, guider in enumerate(("218:185", "219:188"), 1):
        model = base
        count = int(options.get("lora_count", 0)) if options.get("use_custom_loras") else 0
        if not 0 <= count <= 20:
            raise ValueError("LoRA数を確認してください / Invalid LoRA count")
        for slot in range(1, count + 1):
            name = options.get(f"lora_{slot}")
            strength_key = "first_pass_strength" if pass_no == 1 else "second_pass_strength"
            strength = float(options.get(f"{strength_key}_{slot}", 1.0))
            if not name or name.strip().lower() in ("none", "[none]") or not strength:
                continue
            node = str(91000 + pass_no * 100 + slot)
            graph[node] = {"class_type": "LoraLoaderModelOnly",
                           "inputs": {"model": model, "lora_name": name, "strength_model": strength}}
            model = [node, 0]
        graph[guider]["inputs"]["model"] = model


def bind_io(graph, image, work, snap, before, *, saved_prompt=False):
    fps = snap["config"]["fps"]
    if not snap.get("t2v"):
        graph["925"] = {"class_type": "LoadImage", "inputs": {"image": image}}
    for node, name in (("927", "conditioning.wav"), ("297", "scene.wav")):
        graph[node] = {"class_type": "VHS_LoadAudio", "inputs": {
            "audio_file": str((work / name).resolve()), "seek_seconds": 0, "duration": 0}}
    if not saved_prompt:
        graph["231"]["inputs"]["text"] = snap.get("prompt_enhancement", {}).get("prompt", snap["prompt"])
    graph["181"]["inputs"]["frame_rate"] = float(fps)
    video = graph["273"]["inputs"]
    video["frame_rate"] = float(fps)
    video["filename_prefix"] = "MV_Studio/preview"
    # ComfyUI's ImageFromBatch accepts at most 4096 images per slice.
    total = snap["b"] - snap["a"]
    accumulated = None
    for offset in range(0, total, 4096):
        key = "530" if offset == 0 else "trim_" + str(offset)
        graph[key] = {"class_type": "ImageFromBatch", "inputs": {
            "image": ["936", 0], "batch_index": before + offset, "length": min(total - offset, 4096)}}
        if accumulated is None:
            accumulated = key
        else:
            joined = "join_" + str(offset)
            graph[joined] = {"class_type": "ImageBatch", "inputs": {"image1": [accumulated, 0], "image2": [key, 0]}}
            accumulated = joined
    video["images"] = [accumulated, 0]
    if snap["config"].get("render_scale", 1) != 1:
        w, h = dimensions(snap["config"])
        crop = "disabled"
        if snap["config"]["render_scale"] == "max":
            latent = graph["218:183"]["inputs"]
            if latent["width"] * h != latent["height"] * w:
                crop = "center"
        graph["delivery_resize"] = {"class_type": "ImageScale", "inputs": {
            "image": video["images"], "width": w, "height": h, "upscale_method": "area", "crop": crop}}
        video["images"] = ["delivery_resize", 0]
    video["audio"] = ["297", 0]


def use_text_input(graph):
    """The r2 trial topology: keep audio conditioning and optional MSR in both passes."""
    if "msr:loader" in graph:
        graph["msr:guide1"]["inputs"]["latent"] = ["218:183", 0]
        graph["msr:guide2"]["inputs"]["latent"] = ["219:192", 0]
    else:
        graph["218:199"]["inputs"]["video_latent"] = ["218:183", 0]
        graph["219:192"]["inputs"]["samples"] = ["219:220", 0]
        graph["219:190"]["inputs"]["video_latent"] = ["219:192", 0]
        graph["219:188"]["inputs"].update(positive=["181", 0], negative=["181", 1])
        del graph["219:903"]
    for node in ("925", "218:280", "218:222", "219:221"):
        del graph[node]


def add_frame_pair(graph, end_image):
    graph["flf:end"] = {"class_type":"LoadImage","inputs":{"image":end_image}}
    graph["flf:prepare"] = copy.deepcopy(graph["218:280"])
    graph["flf:prepare"]["inputs"]["image"] = ["flf:end",0]
    for index, latent, guider, concat in ((1,"218:183","218:185","218:199"),(2,"219:192","219:188","219:190")):
        cond = "181"
        sample = [latent,0]
        for role, frame, image in (("first",0,"218:280"),("last",-1,"flf:prepare")):
            node = f"flf:{index}:{role}"
            graph[node] = {"class_type":"LTXVAddGuide","inputs":{"positive":[cond,0],"negative":[cond,1],
                "vae":["271:256",0],"latent":sample,"image":[image,0],"frame_idx":frame,"strength":0.7}}
            cond, sample = node, [node,2]
        msr = f"msr:guide{index}"
        if msr in graph:
            graph[msr]["inputs"].update(positive=[cond,0],negative=[cond,1],latent=sample)
            cond = msr
        graph[guider]["inputs"].update(positive=[cond,0],negative=[cond,1])
        graph[concat]["inputs"]["video_latent"] = [cond,2]
        crop = "219:903" if index==1 else "flf:crop2"
        graph[crop] = {"class_type":"LTXVCropGuides","inputs":{"positive":[cond,0],"negative":[cond,1],
            "latent":["219:220" if index==1 else "236:223",0]}}
    graph["936"]["inputs"]["samples"] = ["flf:crop2",2]


def video_loaders(options):
    """Shared video backbone, text encoder and video VAE for generation and repair."""
    version = str(options["ltx_version"])
    if version not in ("2.3", "2.5"):
        raise ValueError(f"LTX {version}: 未対応 / Unsupported LTX version")
    name = options.get("diffusion_model_name")
    if not name:
        raise ValueError("動画モデル名を指定してください / Select a diffusion model")
    gguf = version == "2.3" and is_gguf(options)
    model = ({"class_type":"UnetLoaderGGUF", "inputs":{"unet_name":name}} if gguf else
             {"class_type":"UNETLoader", "inputs":{"unet_name":name,"weight_dtype":"default"}})
    if version == "2.5":
        encoder = {"class_type":"CLIPLoader", "inputs":{
            "clip_name":options["clip_name1"], "type":"ltxv", "device":"default"}}
    else:
        encoder = {"class_type":"DualCLIPLoaderGGUF" if gguf else "DualCLIPLoader", "inputs":{
            "clip_name1":options["clip_name1"], "clip_name2":options["clip_name2"], "type":"ltxv"}}
    return model, encoder, {"class_type":"VAELoader", "inputs":{"vae_name":options["vae_name"]}}


def build(snap, options, image, work, size, before, frames, *, end_image=""):
    graph = copy.deepcopy(TEMPLATE)
    graph["271:215"], graph["271:216"], graph["271:256"] = video_loaders(options)
    graph["271:254"]["inputs"]["vae_name"] = options["audio_vae_name"]
    graph["271:211"]["inputs"]["model_name"] = options["upscale_model_name"]
    reference = snap.get("video_reference", {}).get("enabled", False)
    face_id = reference and str(options["ltx_version"]) == "2.3"
    if reference and not face_id:
        ltx_msr.add(graph, options, snap["video_reference"])
    base = "faceid:loader" if face_id else "msr:loader" if reference else "271:215"
    bind_loras(graph, options, [base, 0])
    for n, sampler, schedule, inplace in ((1, "218:186", "218:209", "218:222"), (2, "219:187", "219:208", "219:221")):
        sigmas = options.get(f"pass{n}_sigmas")
        if sigmas:
            if isinstance(sigmas, list):
                sigmas = ", ".join(map(str, sigmas))
            graph[schedule]["inputs"]["sigmas"] = sigmas
        if options.get(f"pass{n}_sampler_name"):
            graph[sampler]["inputs"]["sampler_name"] = options[f"pass{n}_sampler_name"]
        graph[inplace]["inputs"].update(strength=float(options.get(f"pass{n}_inplace_strength", 1.0)),
                                        bypass=bool(options.get(f"pass{n}_inplace_bypass", False)))
    graph["235"]["inputs"]["noise_seed"] = snap["seed"]
    w, h = size
    graph["218:183"]["inputs"].update(width=w, height=h, length=frames)
    graph["218:246"]["inputs"].update(width=2*w, height=2*h)
    bind_io(graph, image, work, snap, before)
    if options.get("workflow_values"):
        from workflow_settings import apply_video_values
        apply_video_values(graph, options)
    if snap.get("end_still"):
        add_frame_pair(graph,end_image)
    elif snap.get("t2v"):
        use_text_input(graph)
    if face_id:
        ltx_face_id.add(graph, snap["video_reference"], size)
    return graph


def convert_saved_draft(full, image, work, snap, before):
    """Translate the known v0.3.3 final branch, preserving its frozen weights and adapters."""
    if full.get("530", {}).get("class_type") != "VRGDG_TrimImageBatch_SRTOnly":
        raise ValueError("旧試写の形式を特定できません。1パス生成を作り直してください / Re-run pass 1")
    lora = full.get("937", {}).get("inputs", {})
    base = lora.get("model")
    if not isinstance(base, list) or len(base) != 2 or base[0] not in full:
        raise ValueError("旧試写のモデル接続が異なります。1パス生成を作り直してください / Re-run pass 1")
    if full[base[0]]["class_type"] == "ComfySwitchNode":
        switch = full[base[0]]["inputs"]
        base = switch["on_true" if switch["switch"] else "on_false"]
    bind_loras(full, lora, base)
    bind_io(full, image, work, snap, before)
    return full
