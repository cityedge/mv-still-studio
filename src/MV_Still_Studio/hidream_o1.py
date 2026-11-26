"""HiDream-O1 Full adapter using ComfyUI core nodes only."""
import copy
import json
from pathlib import Path

PROFILE = "hidream-o1-comfy"
TEMPLATE = json.loads((Path(__file__).parent / "workflow_hidream_o1.json").read_text("utf-8"))
TRIAL_PROMPT = (
    "A cinematic wide shot of an adult woman with short black hair, wearing a red jacket, "
    "standing beside a wooden bench at a quiet lakeside at sunset. Her face is clearly visible. "
    "Warm light, natural proportions, clean composition, no text."
)
TRIAL_EDIT = (
    "Replace the person in image 1 with the person from image 2. Preserve the identity, "
    "facial features and hairstyle of the person in image 2. Keep the pose, background, "
    "camera framing and lighting of image 1 unchanged."
)


def fields(graph):
    result = {}
    for node, names in {
        "1": ("ckpt_name",), "4": ("noise_scale",), "6": ("width", "height"),
        "7": ("steps", "cfg", "sampler_name", "scheduler", "denoise"),
        "12": ("steps", "cfg", "sampler_name", "scheduler", "denoise"),
        "17": ("start_percent", "end_percent", "pattern", "passes", "blend", "strength"),
    }.items():
        for name in names:
            result[f"{node}.{name}"] = [node, name]
    return result


def validate_settings(graph):
    name = graph["1"]["inputs"]["ckpt_name"].replace("\\", "/").rsplit("/", 1)[-1].lower()
    if "dev" in name:
        raise ValueError("HiDream: Full用の設定です。Dev版は未対応 / This configuration supports Full, not Dev")
    for field in ("width", "height"):
        value = graph["6"]["inputs"][field]
        if type(value) is not int or value % 32 or not 64 <= value <= 4096:
            raise ValueError("HiDream: 幅・高さは64〜4096の32の倍数 / Dimensions must be multiples of 32 (64–4096)")
    if graph["17"]["inputs"]["start_percent"] > graph["17"]["inputs"]["end_percent"]:
        raise ValueError("HiDream: 継ぎ目補正の開始は終了以下 / Smoothing start must not exceed end")


def render_graph(template, text, seed, inputs, tag, negative=""):
    validate_settings(template)
    if len(inputs) > 10:
        raise ValueError("HiDream: 参照は10枚まで / Maximum 10 reference images")
    edit = bool(inputs)
    keys = ("1", "4", "17", "6", "9", "14") + (("15", "11", "12", "13") if edit else ("5", "7", "8"))
    graph = {key: copy.deepcopy(template[key]) for key in keys}
    graph["15" if edit else "5"]["inputs"]["text"] = text
    graph["9"]["inputs"]["text"] = negative
    graph["12" if edit else "7"]["inputs"]["seed"] = seed
    if edit:
        encoder = graph["11"]["inputs"]
        for field in list(encoder):
            if field.startswith("images.image_"):
                del encoder[field]
        for index, name in enumerate(inputs, 1):
            key = str(20 + index)
            graph[key] = {"class_type": "LoadImage", "inputs": {"image": name}}
            encoder[f"images.image_{index}"] = [key, 0]
    graph["14"]["inputs"].update(images=["13" if edit else "8", 0], filename_prefix="MV_Still_Studio/" + tag)
    return graph
