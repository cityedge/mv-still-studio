"""Anima still-image generation and portable scene selections."""
import copy
import json
import threading
import uuid
from pathlib import Path
import prompt_enhancer

PROFILE = "anima-comfy"
ADAPTER = "anima_ref_adapter_v2_r64.safetensors"
SNAPREF = "snapref_v2a.safetensors"
ENHANCER = {
    "rules": ("You write an addition to an Anima anime still prompt. Return only one or two concise English "
              "sentences of visual description. The original tags and scene will remain in the final prompt. "
              "Do not repeat them, add a new subject, change identity, clothing, shot or action, invent reference "
              "labels or LoRA triggers, or supply negative prompts, reasoning, headings or instructions."),
    "presets": {
        "detail": ("描写を詳細化", "Enrich visual detail",
                   "Add concrete, drawable details about visible surfaces, materials and depth that suit this anime still."),
        "background": ("背景美術を充実", "Enrich the background",
                       "Enrich only the existing background with a few spatially coherent details, textures or light."),
        "light": ("光と色を演出", "Shape light and color",
                  "Describe motivated lighting, reflected light and subtle color relationships in this composition."),
    },
}
_registry_lock = threading.Lock()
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


def preset(value):
    if not isinstance(value, dict):
        raise ValueError("LoRAの登録内容を確認 / Invalid LoRA preset")
    name, file, trigger = (value.get(k, "") for k in ("name", "file", "trigger"))
    strength = value.get("strength", 1.0)
    if not all(isinstance(s, str) for s in (name, file, trigger)) or not name.strip() or not file.strip():
        raise ValueError("LoRA名とファイルを指定してください / Choose a LoRA name and file")
    if type(strength) not in (int, float) or not -100 <= strength <= 100:
        raise ValueError("強度は−100から100の数値です / Enter a LoRA strength from −100 to 100")
    return dict(name=name.strip(), file=file.strip(), trigger=trigger.strip(), strength=strength)


def registry(path):
    return json.loads(path.read_text("utf-8")) if path.is_file() else {}


def update_registry(path, body):
    from project_store import atomic_json
    with _registry_lock:
        entries = registry(path)
        key = body.get("id")
        if key or body.get("delete"):
            if not isinstance(key, str) or key not in entries:
                raise ValueError("この登録は存在しません / Preset no longer exists")
        else:
            key = uuid.uuid4().hex
        if entries.get(key) != body.get("original"):
            raise ValueError("登録内容が更新されました。開き直してください / Preset changed; reopen the list")
        if body.get("delete"):
            entries.pop(key, None)
        else:
            value = preset(body.get("preset"))
            if any(k != key and p["name"].casefold() == value["name"].casefold() for k,p in entries.items()):
                raise ValueError("同じ登録名があります / This preset name is already in use")
            entries[key] = value
        atomic_json(path, entries)
        return {"id": key, "presets": entries}


def selection(value):
    """Absent keys inherit; an explicit null LoRA selects the base model."""
    if not isinstance(value, dict) or set(value) - {"adapter", "lora", "enhancer"}:
        raise ValueError("Animaの設定を確認 / Invalid Anima selection")
    selected = {}
    if "enhancer" in value:
        selected["enhancer"] = prompt_enhancer.selection(ENHANCER, value["enhancer"])
    if "adapter" in value:
        if value["adapter"] not in ("ref_adapter", "snapref"):
            raise ValueError("参照方式を確認 / Invalid Anima reference adapter")
        selected["adapter"] = value["adapter"]
    if "lora" in value:
        item = value["lora"]
        if item is not None and (not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]):
            raise ValueError("LoRAを選択してください / Select a registered LoRA")
        selected["lora"] = None if item is None else {**preset(item), "id": item["id"]}
    return selected


def scene_selection(row):
    return json.loads(row["anima_settings"] or "{}") if "anima_settings" in row.keys() else {}


def effective(config, overrides, method, entries):
    settings = {**config.get("anima_defaults", {}), **overrides}
    enhancement = prompt_enhancer.plan(ENHANCER, settings.get("enhancer"))
    options = {"enhancer": enhancement} if enhancement else {}
    if method == "with_reference":
        return {**options, "adapter": settings.get("adapter", "ref_adapter")}
    item = settings.get("lora")
    if item:
        item = {"id": item["id"], **entries.get(item["id"], item)}
    return {**options, "lora": item}


def render_graph(template, text, seed, inputs, tag, negative="", options=None):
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
        if (options or {}).get("adapter") == "snapref":
            graph["4"]["inputs"].update(lora_name=SNAPREF, clip=["2", 0], snapref_mode="cs",
                                        ref_caption="", snapref_guidance=False, ref_weight=1.0)
    elif (options or {}).get("lora"):
        item = options["lora"]
        graph["15"] = {"class_type":"LoraLoaderModelOnly", "inputs":{
            "model":["1", 0], "lora_name":item["file"], "strength_model":item["strength"]}}
        graph["7"]["inputs"]["model"] = ["15", 0]
        if item["trigger"]:
            graph["5"]["inputs"]["text"] = item["trigger"] + ", " + text
    graph["14"]["inputs"].update(images=["13" if reference else "8", 0], filename_prefix="MV_Still_Studio/" + tag)
    return graph
