"""Anima Base with the v2 reference adapter: one character reference, one pass."""
import copy
import json
from pathlib import Path

PROFILE = "anima-comfy"
ADAPTER = "anima_ref_adapter_v2_r64.safetensors"
TEMPLATE = json.loads((Path(__file__).parent / "workflow_anima.json").read_text("utf-8"))
TRIAL_PROMPT = (
    "masterpiece, best quality, score_7, safe, 1girl, solo, upper body, "
    "sitting at a cafe table beside a window, holding a white coffee cup with both hands, "
    "looking at viewer, gentle smile, cozy cafe interior, warm afternoon sunlight, indoors"
)


def fields(graph):
    names = {
        "1": ("unet_name", "weight_dtype"), "2": ("clip_name", "device"), "3": ("vae_name",),
        "4": ("lora_name", "ref_guidance", "correction", "strength", "ref_end", "ref_megapixels"),
        "6": ("width", "height"),
        "7": ("steps", "cfg", "sampler_name", "scheduler", "denoise"),
        "12": ("steps", "cfg", "sampler_name", "scheduler", "denoise"),
    }
    return {f"{node}.{name}": [node, name] for node, fields in names.items() for name in fields}


def validate_settings(graph):
    name = graph["4"]["inputs"]["lora_name"].replace("\\", "/").rsplit("/", 1)[-1]
    if name != ADAPTER:
        raise ValueError("Anima: この構成はRef Adapter v2用です / This configuration requires Ref Adapter v2: " + ADAPTER)


def validate_request(method, fields, references):
    if method not in ("direct", "with_reference"):
        raise ValueError("Anima: 直接生成か参照つき一段階生成を選択してください / Choose text-to-image or one-pass reference")
    if fields.get("image_edit_prompt", "").strip():
        raise ValueError("Anima: 完成場面の指示を画像プロンプトに記入し、編集用プロンプトは空欄にしてください / Use the still prompt; leave the edit prompt empty")
    if method == "direct" and any(fields.get(k, "").strip() for k in ("reference_assets", "image_bindings")):
        raise ValueError("Anima: 参照を使う場合は参照つき一段階生成を選択してください / Select one-pass reference to use an image")
    if method == "with_reference" and len(references) != 1:
        raise ValueError("Anima: 人物参照を1枚選択してください / Select exactly one character reference")


def render_graph(template, text, seed, inputs, tag, negative=""):
    validate_settings(template)
    if len(inputs) > 1:
        raise ValueError("Anima: 参照は1枚です / Exactly one reference image is supported")
    reference = bool(inputs)
    keys = ("1", "2", "3", "6", "9", "14") + (("4", "10", "11", "12", "13") if reference else ("5", "7", "8"))
    graph = {key: copy.deepcopy(template[key]) for key in keys}
    graph["11" if reference else "5"]["inputs"]["text"] = text
    graph["12" if reference else "7"]["inputs"]["seed"] = seed
    if negative:
        graph["9"]["inputs"]["text"] = negative
    if reference:
        graph["10"]["inputs"]["image"] = inputs[0]
    graph["14"]["inputs"].update(images=["13" if reference else "8", 0], filename_prefix="MV_Still_Studio/" + tag)
    return graph
