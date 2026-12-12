"""LTX 2.3 Best Face ID. Only the external ComfyUI process loads the GPL nodes."""
from ltx_config import FACE_ID_DEFAULTS

NODE = "MVStudioBestFaceID"
CROP = "MVStudioFaceIDCrop"
LOADER = "LoraLoaderModelOnly"
LORA = "Best_FaceID_v1.0_LoRA.safetensors"
INSTALL = "Install_Best_Face_ID.cmd"
REPO = "https://github.com/alisson-anjos/ComfyUI-BFSNodes"
MODELS = "https://huggingface.co/Alissonerdx/LTX-Best-Face-ID"


def availability(info, options):
    from comfy import choices_from_info
    missing = [kind for kind in (CROP, NODE, LOADER) if kind not in info]
    if LOADER in info and LORA not in choices_from_info(info, LOADER, "lora_name"):
        missing.append("models/loras/" + LORA)
    return {"available": not missing, "missing": missing, "lora": LORA,
            "nodes_url": REPO, "models_url": MODELS, "install": INSTALL}


def require(info, options):
    missing = availability(info, options)["missing"]
    if missing:
        raise ValueError("Best Face ID が未導入です。人物参照を解除するか、単独ノードとLoRAを導入して"
                         "ComfyUIを再起動してください / Disable character reference or install Best Face ID "
                         "nodes and LoRA, then restart ComfyUI.\n" + INSTALL + "\n" + "\n".join(missing))


def add(graph, reference, size):
    """Wrap the finished I2V / T2V / FLF2V inputs so each pass keeps its own guides."""
    values = {**FACE_ID_DEFAULTS, **reference}
    graph["faceid:reference"] = {"class_type": "LoadImage", "inputs": {"image": ""}}
    graph["faceid:crop"] = {"class_type": CROP, "inputs": {
        "image": ["faceid:reference", 0], "width": size[0], "height": size[1]}}
    graph["faceid:loader"] = {"class_type": LOADER, "inputs": {
        "model": ["271:215", 0], "lora_name": LORA, "strength_model": values["face_id_lora_strength"]}}
    for num, guider, concat in ((1, "218:185", "218:199"), (2, "219:188", "219:190")):
        condition = graph[guider]["inputs"]
        av = graph[concat]["inputs"]
        key = f"faceid:guide{num}"
        graph[key] = {"class_type": NODE, "inputs": {
            "model": condition["model"], "positive": condition["positive"], "negative": condition["negative"],
            "vae": ["271:256", 0], "latent": av["video_latent"], "reference_image": ["faceid:crop", 0],
            "source_id": 2.0, "phase_scale": 1.0, "ref_resize_mode": "match_target", "debug_log": False,
            "crop_anchor": "center", "layout": "overlap", "reference_temporal_offset_latents": 0,
            "reference_guidance_scale": values["face_id_guidance"]}}
        condition.update(model=[key, 0], positive=[key, 1], negative=[key, 2])
        av["video_latent"] = [key, 3]
