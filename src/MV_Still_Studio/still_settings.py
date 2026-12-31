"""Portable still planning, per-project choices and the small set of PC defaults."""
import json

import comfy
import gpt_image
import prompt_enhancer

CONFIG_IDS = {comfy.QWEN21: 1, comfy.ORIGINAL: 2, comfy.HIDREAM: 3, comfy.ANIMA: 4}
MODELS = (*CONFIG_IDS, gpt_image.PROFILE)
SETTING = 6
INHERIT = "project"
AUTO = "auto"
ENHANCERS = {"qwen_enhancer": prompt_enhancer.QWEN, "anima_enhancer": comfy.anima.ENHANCER}


def read(c, key):
    row = c.execute("SELECT config FROM settings WHERE id=?", (key,)).fetchone()
    return json.loads(row[0]) if row else {}


def write(c, key, data):
    c.execute("INSERT OR REPLACE INTO settings(id,config) VALUES(?,?)", (key, json.dumps(data)))


def model(c):
    return read(c, SETTING).get("default_model", comfy.QWEN21)


def validate(fields):
    if not isinstance(fields, dict) or set(fields).difference(ENHANCERS, {"default_model","source","anima_adapter"}):
        raise ValueError("静止画設定の項目を確認 / Invalid image_generation fields")
    if "source" in fields and fields["source"] not in ("chat","studio","external"):
        raise ValueError("image_generation.source: chat / studio / external")
    if "default_model" in fields and fields["default_model"] not in MODELS:
        raise ValueError("静止画モデルを確認 / Invalid image_generation.default_model")
    if "anima_adapter" in fields:
        comfy.anima.selection({"adapter":fields["anima_adapter"]})
    result = dict(fields)
    for key, profile in ENHANCERS.items():
        if key in fields:
            value = fields[key]
            if (not isinstance(value, dict) or set(value) - {"preset","instruction"}
                    or (value.get("preset") == "off" and "instruction" in value)):
                raise ValueError("静止画エンハンサーを確認 / Invalid " + key)
            result[key] = prompt_enhancer.selection(profile, value)
    return result


def apply(c, fields):
    """Overlay supplied preferences without replacing workflows or other model settings."""
    identity = {k:fields[k] for k in ("default_model","source") if k in fields}
    if identity:
        write(c, SETTING, {**read(c, SETTING), **identity})
    if "qwen_enhancer" in fields:
        key = CONFIG_IDS[comfy.QWEN21]
        write(c, key, {**read(c,key), "enhancer":fields["qwen_enhancer"]})
    options = {k:fields["anima_"+k] for k in ("adapter","enhancer","lora") if "anima_"+k in fields}
    if options:
        key = CONFIG_IDS[comfy.ANIMA]
        cfg = read(c, key)
        cfg["anima_defaults"] = {**cfg.get("anima_defaults",{}), **options}
        write(c, key, cfg)
    if "gpt_preset" in fields:
        write(c, gpt_image.SETTING, {"preset":fields["gpt_preset"]})


def initialize(c, prefs, registry_path):
    if not isinstance(prefs, dict):
        return
    fields = {}
    for key in ("default_model","anima_adapter",*ENHANCERS):
        if key in prefs:
            try:
                fields.update(validate({key:prefs[key]}))
            except ValueError:
                continue  # Obsolete preferences should not prevent creating a project.
    if prefs.get("gpt_preset") in gpt_image.PRESETS:
        fields["gpt_preset"] = prefs["gpt_preset"]
    ident = prefs.get("anima_lora")
    if isinstance(ident,str) and ident:
        library = comfy.anima.registry(registry_path)
        if ident in library:
            fields["anima_lora"] = {**comfy.anima.preset(library[ident]),"id":ident}
    apply(c,fields)


def preferences(c):
    anima = read(c,CONFIG_IDS[comfy.ANIMA]).get("anima_defaults",{})
    return {"default_model":model(c), "gpt_preset":gpt_image.preset(c),
            "qwen_enhancer":read(c,CONFIG_IDS[comfy.QWEN21]).get("enhancer",{"preset":"off"}),
            "anima_adapter":anima.get("adapter","ref_adapter"),
            "anima_enhancer":anima.get("enhancer",{"preset":"off"}),
            "anima_lora":(anima.get("lora") or {}).get("id")}


def resolve(fields, default):
    if fields.get("image_profile") == INHERIT:
        return {**fields, "image_profile":default}
    return fields


def incompatible(profile, method, count):
    if profile == comfy.ORIGINAL and method != "direct":
        return "初代Qwenは参照なしの直接生成のみ / Original Qwen requires text-to-image"
    if profile in (comfy.ANIMA,gpt_image.PROFILE) and method not in ("direct","with_reference"):
        return "2段階編集に非対応です。生成先または方式を変更 / Choose a different model or single-pass method"
    if profile == comfy.ANIMA and method == "with_reference" and count != 1:
        return "Animaの参照画像は1枚です / Anima requires one reference image"
    return ""
