"""Optional LTX 2.5 character reference, using the tested MSR two-pass graph."""
LOADER = "ComfyUILTX25MSRICLoRALoader"
GUIDE = "ComfyUILTX25MSRMultiReferenceGuide"
LORA = "LTX-2.5-Licon-MSR-V2.safetensors"
REPO = "https://github.com/liconstudio/ComfyUI-LTX2.5-MSR"
MODELS = "https://huggingface.co/LiconStudio/LTX-2.5-Multiple-Subject-Reference"
GUIDE_STRENGTHS = ("msr_guide1_strength", "msr_guide2_strength")
DEFAULTS = {"msr_lora_name": LORA, "msr_lora_strength": 1.0,
            "msr_guide1_strength": 1.0, "msr_guide2_strength": 1.0}
FIELDS = {"msr_lora_name": ["msr:loader", "lora_name"],
          "msr_lora_strength": ["msr:loader", "strength_model"],
          "msr_guide1_strength": ["msr:guide1", "strength"],
          "msr_guide2_strength": ["msr:guide2", "strength"]}


def availability(info, options):
    from ltx import choices_from_info
    missing = [kind for kind in (LOADER, GUIDE) if kind not in info]
    name = options.get("msr_lora_name", LORA)
    if LOADER in info and name not in choices_from_info(info, LOADER, "lora_name"):
        missing.append("models/loras/" + name)
    return {"available": not missing, "missing": missing, "lora": name,
            "nodes_url": REPO, "models_url": MODELS}


def require(info, options):
    result = availability(info, options)
    if not result["available"]:
        raise ValueError("人物参照MSRが未導入のため生成を開始できません。人物参照を解除するか、"
                         "ComfyUI-LTX2.5-MSRとLoRAを導入してComfyUIを再起動してください / "
                         "Character reference MSR is unavailable. Disable the scene reference or install "
                         "ComfyUI-LTX2.5-MSR and its LoRA, then restart ComfyUI.\n" + "\n".join(result["missing"]))


def guide_strengths(options, reference):
    return {key: reference.get(key, options.get(key, DEFAULTS[key])) for key in GUIDE_STRENGTHS}


def add(graph, options, reference=None):
    if str(options["ltx_version"]) != "2.5":
        raise ValueError("人物参照MSRはLTX 2.5専用です / Character reference MSR requires LTX 2.5")
    values = {**DEFAULTS, **options, **guide_strengths(options, reference or {})}
    graph["msr:reference"] = {"class_type": "LoadImage", "inputs": {"image": ""}}
    graph["msr:loader"] = {"class_type": LOADER, "inputs": {
        "model": ["271:215", 0], "lora_name": values["msr_lora_name"],
        "strength_model": values["msr_lora_strength"]}}
    for num, inplace, guider, concat in ((1, "218:222", "218:185", "218:199"),
                                        (2, "219:221", "219:188", "219:190")):
        key = f"msr:guide{num}"
        graph[key] = {"class_type": GUIDE, "inputs": {
            # CropGuides clears guide_attention_entries to None. Always start
            # from the original conditioning, including on resumed pass 2.
            "positive": ["181", 0], "negative": ["181", 1], "vae": ["271:256", 0],
            "latent": [inplace, 0], "pic1": ["msr:reference", 0],
            "msr_parameters": ["msr:loader", 1], "strength": values[f"msr_guide{num}_strength"],
            "reference_frames": "33", "use_tiled_encode": False, "tile_size": 256, "tile_overlap": 64}}
        graph[guider]["inputs"].update(positive=[key, 0], negative=[key, 1])
        graph[concat]["inputs"]["video_latent"] = [key, 2]
    graph["219:903"]["inputs"].update(positive=["msr:guide1", 0], negative=["msr:guide1", 1])
    graph["msr:crop2"] = {"class_type": "LTXVCropGuides", "inputs": {
        "positive": ["msr:guide2", 0], "negative": ["msr:guide2", 1], "latent": ["236:223", 0]}}
    graph["936"]["inputs"]["samples"] = ["msr:crop2", 2]


def resume_clean_video(graph, load):
    """Saved pass 1 contains only the movie, never appended reference frames."""
    for node in graph.values():
        for key, value in node["inputs"].items():
            if value == ["219:903", 2]:
                node["inputs"][key] = [load, 0]
