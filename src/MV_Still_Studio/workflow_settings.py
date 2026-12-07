"""Fixed ComfyUI settings forms. Import declared parameters, never user-supplied graphs."""
import copy
import hashlib
import json
import math
import re
import uuid
from pathlib import Path

import comfy
import hidream_o1
import anima
import ltx_config
import video_models

VERSION = 1
VIDEO = "ltx23"
VIDEOS = {VIDEO:"2.3", "ltx25":"2.5"}
MAX_SEED = 2**53 - 1


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def fail(message):
    raise ValueError("設定ワークフロー / Settings workflow: " + message)


def catalog(target):
    if target == comfy.ANIMA:
        return [{"id": "standard", "label": "Anima Base · Safetensors"}]
    if target == comfy.HIDREAM:
        return [{"id": "standard", "label": "HiDream-O1 Full · Checkpoint (FP8 / BF16)"}]
    if target in comfy.TEMPLATES:
        return [{"id": x, "label": name} for x, name in (
            ("standard", "Safetensors / UNETLoader"), ("gguf", "GGUF (diffusion model only) / UnetLoaderGGUF"))]
    if target == VIDEO:
        return [{"id": "gguf", "label": "LTX 2.3 · GGUF"},
                {"id": "standard", "label": "LTX 2.3 · Safetensors"}]
    if target == "ltx25":
        return [{"id":"standard", "label":"LTX 2.5 · Safetensors (INT8 ConvRot)"}]
    fail("Unknown model / 未対応モデル")


def fields_for_image(target, graph):
    if target == comfy.ANIMA:
        return anima.fields(graph)
    if target == comfy.HIDREAM:
        return hidream_o1.fields(graph)
    fields = {}
    def add(node, *names):
        for name in names:
            fields[f"{node}.{name}"] = [node, name]
    add("1", "unet_name")
    if graph["1"]["class_type"] == "UNETLoader":
        add("1", "weight_dtype")
    add("2", "clip_name", "device")
    add("3", "vae_name")
    add("6", "width", "height")
    for node in (("7", "12") if target == comfy.QWEN21 else ("7",)):
        add(node, "steps", "cfg", "sampler_name", "scheduler", "denoise")
    if target == comfy.QWEN21:
        add("4", "device", "dtype")
        add("5", "resolution")
        add("11", "resolution")
    else:
        add("4", "lora_name", "strength_model")
    return fields


def image_template(config):
    """Pure production template; old model-only settings remain valid."""
    target = config.get("profile", comfy.QWEN21)
    graph = copy.deepcopy(comfy.TEMPLATES[target])
    saved = config.get("workflow_settings", {})
    if saved.get("variant", "standard") not in {item["id"] for item in catalog(target)}:
        fail("Unsupported saved configuration / 未対応の保存構成")
    if saved.get("variant") == "gguf":
        graph["1"] = {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": config["unet_name"]}}
    for field, node in comfy.model_keys(graph).items():
        graph[node]["inputs"][field] = config[field]
    allowed = fields_for_image(target, graph)
    for key, value in saved.get("values", {}).items():
        if key not in allowed:
            fail("Unknown saved parameter: " + key)
        node, field = allowed[key]
        graph[node]["inputs"][field] = value
    if config.get("still_size"):
        comfy.validate_still_size(config["still_size"])
        width, height = config["still_size"]
        graph["6"]["inputs"].update(width=width, height=height)
    if target == comfy.HIDREAM:
        hidream_o1.validate_settings(graph)
    if target == comfy.ANIMA:
        anima.validate_settings(graph)
    return graph


def video_fields(graph):
    fields = {}
    def add(node, field, key):
        fields[key] = [node, field]
    if graph["271:215"]["class_type"] == "UnetLoaderGGUF":
        add("271:215", "unet_name", "unet_name")
    else:
        add("271:215", "unet_name", "diffusion_model_name")
        for field in ("weight_dtype",):
            add("271:215", field, "node:271:215." + field)
    if graph["271:216"]["class_type"] == "CLIPLoader":
        add("271:216", "clip_name", "clip_name1")
        add("271:216", "device", "node:271:216.device")
    else:
        add("271:216", "clip_name1", "clip_name1")
        add("271:216", "clip_name2", "clip_name2")
    for node, field, key in (("271:254", "vae_name", "audio_vae_name"), ("271:256", "vae_name", "vae_name"),
                             ("271:211", "model_name", "upscale_model_name")):
        add(node, field, key)
    if "msr:loader" in graph:
        fields.update(video_models.require_ltx().ltx_msr.FIELDS)
    for num, sampler, schedule, inplace, guider in ((1, "218:186", "218:209", "218:222", "218:185"),
                                                   (2, "219:187", "219:208", "219:221", "219:188")):
        add(sampler, "sampler_name", f"pass{num}_sampler_name")
        add(schedule, "sigmas", f"pass{num}_sigmas")
        add(inplace, "strength", f"pass{num}_inplace_strength")
        add(inplace, "bypass", f"pass{num}_inplace_bypass")
        add(guider, "cfg", "node:" + guider + ".cfg")
    add("218:280", "img_compression", "node:218:280.img_compression")
    add("219:189", "noise_seed", "node:219:189.noise_seed")
    add("273", "crf", "node:273.crf")
    for node, obj in graph.items():
        if obj["class_type"] == "LoraLoaderModelOnly":
            pass_no, slot = divmod(int(node) - 91000, 100)
            add(node, "lora_name", f"lora_{slot}:pass{pass_no}")
            add(node, "strength_model", f"{'first' if pass_no == 1 else 'second'}_pass_strength_{slot}")
    return fields


def apply_video_values(graph, options):
    allowed = video_fields(graph)
    for key, value in options.get("workflow_values", {}).items():
        if key in {"node:271:215.compute_dtype", "node:271:215.patch_cublaslinear", "node:271:215.sage_attention",
                   "node:271:215.enable_fp16_accumulation", "node:271:254.device", "node:271:254.weight_dtype",
                   "node:271:256.device", "node:271:256.weight_dtype"}:
            continue  # Removed KJ loader controls; core loaders choose these internally.
        if not key.startswith("node:") or key not in allowed:
            fail("Unknown saved LTX parameter: " + key)
        node, field = allowed[key]
        graph[node]["inputs"][field] = value


def initial_qwen_backbone(target, variant, info):
    if variant == "standard":
        return comfy.default_config(target)["unet_name"]
    default = comfy.QWEN_GGUF_DEFAULTS[target]
    models = comfy.choices_from_info(info, "UnetLoaderGGUF", "unet_name")
    candidates = []
    for model in models:
        basename = model.replace("\\", "/").rsplit("/", 1)[-1]
        if basename.casefold() == default.casefold():
            return model
        if re.fullmatch(comfy.QWEN_GGUF_PATTERNS[target], basename, re.I):
            candidates.append(model)
    return candidates[0] if candidates else default


def make_form(target, config, variant, trial, lora_count, info):
    """Build the fixed test graph and the production parameter bindings."""
    if variant not in {v["id"] for v in catalog(target)}:
        fail("Unknown configuration / 未対応の構成")
    if target not in VIDEOS:
        base = copy.deepcopy(config)
        old_variant = base.get("workflow_settings", {}).get("variant", "standard")
        if variant != old_variant:
            base["unet_name"] = initial_qwen_backbone(target, variant, info)
            base["workflow_settings"] = {**base.get("workflow_settings", {}), "variant": variant}
            base["workflow_settings"]["values"] = {k: v for k, v in base["workflow_settings"].get("values", {}).items()
                                                       if not k.startswith("1.")}
        graph = image_template(base)
        if trial not in (("t2i", "i2i") if target in comfy.REFERENCE_PROFILES else ("t2i",)):
            fail("Unsupported trial mode / 未対応のお試し方式")
        graph["14"]["inputs"].update(filename_prefix="MV_Studio_trials/image", images=["8" if trial == "t2i" else "13", 0])
        graph["5"]["inputs"]["prompt" if target == comfy.QWEN21 else "text"] = "A small red cabin beside a quiet lake, cinematic light, wide shot."
        if target == comfy.QWEN21:
            graph["11"]["inputs"]["prompt"] = "Replace the person in <image1> with the person in <image2>. Preserve the scene and composition."
            graph["900"] = {"class_type": "LoadImage", "inputs": {"image": ""}}
            graph["11"]["inputs"]["images.image_1"] = ["900", 0]
        elif target == comfy.HIDREAM:
            graph["5"]["inputs"]["text"] = hidream_o1.TRIAL_PROMPT
            graph["15"]["inputs"]["text"] = hidream_o1.TRIAL_EDIT
            graph["900"] = {"class_type": "LoadImage", "inputs": {"image": ""}}
            graph["11"]["inputs"]["images.image_1"] = ["900", 0]
        elif target == comfy.ANIMA:
            graph["5"]["inputs"]["text"] = anima.TRIAL_PROMPT
            graph["11"]["inputs"]["text"] = anima.TRIAL_PROMPT
        fields = fields_for_image(target, graph)
        if target == comfy.ANIMA:
            reference = trial == "i2i"
            options = {"adapter":config.get("anima_defaults", {}).get("adapter", "ref_adapter")} if reference else {}
            graph = anima.render_graph(graph, anima.TRIAL_PROMPT, 1, [""] if reference else [], "trial", options=options)
            graph["14"]["inputs"]["filename_prefix"] = "MV_Studio_trials/image"
            fields = {k:slot for k,slot in fields.items() if slot[0] in graph}
            if options.get("adapter") == "snapref":
                # These fields belong to the legacy adapter, not the SnapRef backend.
                fields = {k:slot for k,slot in fields.items() if slot[0] != "4" or slot[1] == "ref_megapixels"}
        test = {(n, f) for n, obj in graph.items() for f, v in obj["inputs"].items()
                if f in ("prompt", "negative_prompt", "text", "image", "seed", "filename_prefix") and not isinstance(v, list)}
        return graph, fields, test
    ltx_graph = video_models.require_ltx().ltx_graph
    if str(ltx_config.model_options(config["options"])["ltx_version"]) != VIDEOS[target]:
        fail("LTX template and settings versions differ / テンプレートとモデルの版が異なります")
    if type(lora_count) is not int or not 0 <= lora_count <= 20:
        fail("Invalid LoRA slots / LoRA枠数は0〜20")
    opts = ltx_config.model_options(config["options"])
    if bool(opts["use_gguf_model"]) != (variant == "gguf"):
        opts["workflow_values"] = {k: v for k, v in opts.get("workflow_values", {}).items()
                                   if not k.startswith("node:271:215.")}
    opts.update(use_gguf_model=variant == "gguf", use_custom_loras=bool(lora_count), lora_count=lora_count)
    for i in range(1, lora_count + 1):
        opts.setdefault(f"lora_{i}", "[select a LoRA]")
    opts.setdefault("diffusion_model_name", "[select a diffusion model]")
    if not opts.get("unet_name"):
        opts["unet_name"] = ltx_graph.TEMPLATE["271:215"]["inputs"]["unet_name"]
    snap = {"config": config, "a": 0, "b": 96, "seed": 1, "prompt": "The camera slowly moves forward. Natural subtle motion."}
    if trial not in (("i2v", "i2v_msr") if target == "ltx25" else ("i2v",)):
        fail("Unsupported trial operation / 未対応の試運転方式")
    if trial == "i2v_msr":
        snap["video_reference"] = {"enabled": True}
        snap["prompt"] = "The woman from pic1 sings naturally. The camera moves slowly and smoothly."
    width, height = ltx_config.dimensions(config)
    graph = ltx_graph.build(snap, opts, "", Path("."), (width // 2, height // 2), 0, 97)
    # Keep selected LoRA slots visible even when production skips zero strengths.
    for pass_no, guider in ((1, "218:185"), (2, "219:188")):
        previous = ["msr:loader" if trial == "i2v_msr" else "271:215", 0]
        for slot in range(1, lora_count + 1):
            key = str(91000 + pass_no * 100 + slot)
            strength = opts.get(f"{'first' if pass_no == 1 else 'second'}_pass_strength_{slot}", 1.0)
            graph[key] = {"class_type": "LoraLoaderModelOnly", "inputs": {
                "model": previous, "lora_name": opts[f"lora_{slot}"], "strength_model": strength}}
            previous = [key, 0]
        graph[guider]["inputs"]["model"] = previous
    graph.pop("927"); graph.pop("297")
    graph["980"] = {"class_type": "MVStudioNextTrialVideo", "inputs": {
        "width": width, "height": height, "fps": config["fps"],
        "seconds": 4.0, "audio_file": "", "audio_start": 0.0}}
    for node, field, slot in (("218:240", "audio", 0), ("273", "audio", 1), ("218:183", "width", 2),
                             ("218:183", "height", 3), ("218:246", "width", 4), ("218:246", "height", 5),
                             ("218:183", "length", 6), ("530", "length", 7),
                             ("181", "frame_rate", 8), ("273", "frame_rate", 8)):
        graph[node]["inputs"][field] = ["980", slot]
    graph["273"]["inputs"]["filename_prefix"] = "MV_Studio_trials/video"
    fields = video_fields(graph)
    test = {("980", key) for key in graph["980"]["inputs"]} | {
        ("925", "image"), ("231", "text"), ("235", "noise_seed"), ("273", "filename_prefix")}
    if trial == "i2v_msr":
        test.add(("msr:reference", "image"))
    return graph, fields, test


def input_specs(info):
    result = {}
    for section in ("required", "optional"):
        values = info.get("input", {}).get(section, {})
        order = info.get("input_order", {}).get(section, list(values))
        result.update((name, values[name]) for name in order if name in values)
    return result


def choice_spec(spec):
    typ = spec[0]
    opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    return ("COMBO", {**opts, "options": typ}) if isinstance(typ, list) else (typ, opts)


def ui_workflow(graph, info, fields, test, language="ja"):
    """Serialize supported native nodes using the connected server's definitions."""
    ja = language != "en"
    ids = {key: i + 1 for i, key in enumerate(graph)}
    nodes, layout, links = [], {}, []
    parameter_slots = {tuple(slot) for slot in fields.values()}
    for key, obj in graph.items():
        kind = obj["class_type"]
        if kind not in info:
            fail(f"不足ノード / Missing node: {kind}. " +
                 ("Install_LTX_Nodes.cmd を実行してComfyUIを再起動してください。" if kind == "MVStudioNextTrialVideo" else
                  "ComfyUI-Anima-Ref-Adapter を導入してComfyUIを再起動 / Install ComfyUI-Anima-Ref-Adapter and restart ComfyUI." if kind == "AnimaRefAdapter" else ""))
        definition = info[kind]
        specs = input_specs(definition)
        inputs, names, values, rules = [], [], [], {}
        api_values = obj["inputs"]
        for name in api_values:
            if name.startswith("images.image_") and name not in specs:
                specs[name] = ["IMAGE", {}]
        for name, spec in specs.items():
            typ, opts = choice_spec(spec)
            if "AUTOGROW" in typ:
                continue
            is_widget = typ in ("STRING", "INT", "FLOAT", "BOOLEAN", "COMBO") and not opts.get("forceInput")
            value = api_values.get(name, opts.get("default"))
            if is_widget:
                if value is None:
                    choices = opts.get("options", [])
                    value = choices[0] if choices else {"STRING": "", "INT": 0, "FLOAT": 0.0, "BOOLEAN": False}.get(typ, "")
                linked = isinstance(value, list) and len(value) == 2 and value[0] in ids
                inputs.append({"name": name, "type": typ, "widget": {"name": name}, "link": None})
                names.append(name); values.append(opts.get("default", 0) if linked else value)
                rules[name] = {"type": typ, **{k: opts[k] for k in ("min", "max", "options") if k in opts}}
                if opts.get("control_after_generate") or name in ("seed", "noise_seed"):
                    names.append("control_after_generate"); values.append("fixed")
                if opts.get("image_upload"):
                    inputs.append({"name": "upload", "type": "IMAGEUPLOAD", "widget": {"name": "upload"}, "link": None})
                    names.append("upload"); values.append("image")
            else:
                inputs.append({"name": name, "type": typ, "link": None})
        for name, value in api_values.items():
            if name not in specs:
                if kind != "VHS_VideoCombine" or name not in ("pix_fmt", "crf", "save_metadata", "trim_to_audio"):
                    fail(f"Unsupported node input: {kind}.{name}")
                names.append(name); values.append(value)
                rules[name] = {"type": "BOOLEAN" if type(value) is bool else "INT" if type(value) is int else "STRING"}
        is_config = any(n == key for n, _ in parameter_slots)
        is_trial = any(n == key for n, _ in test)
        label = ("設定 / Settings" if ja else "Settings") if is_config else (
            ("お試し入力 / Trial inputs" if ja else "Trial inputs") if is_trial else ("生成処理 / Processing" if ja else "Processing"))
        outputs = [{"name": name, "type": typ, "links": []} for name, typ in
                   zip(definition.get("output_name", definition.get("output", [])), definition.get("output", []))]
        node = {"id": ids[key], "type": kind, "pos": [0, 0], "size": [340, max(160, 100 + 30 * len(names))],
                "flags": {}, "order": len(nodes), "mode": 0, "inputs": inputs, "outputs": outputs,
                "title": label + " · " + key + " · " + kind, "properties": {"Node name for S&R": kind},
                "widgets_values": dict(zip(names, values)) if kind.startswith("VHS_") else values,
                "color": "#343b49" if not is_config else "#433b2c", "bgcolor": "#23262c"}
        nodes.append(node)
        layout[key] = {"id": ids[key], "names": names, "rules": rules}
    by_id = {n["id"]: n for n in nodes}
    depth = {}
    def level(key):
        if key not in depth:
            parents = [v[0] for v in graph[key]["inputs"].values() if isinstance(v, list) and len(v) == 2 and v[0] in graph]
            depth[key] = 1 + max((level(p) for p in parents), default=-1)
        return depth[key]
    columns = {}
    for key, obj in graph.items():
        node = by_id[ids[key]]
        col = level(key); y = columns.get(col, 120)
        node["pos"] = [col * 420, y]; columns[col] = y + node["size"][1] + 100
        for name, value in obj["inputs"].items():
            if not isinstance(value, list) or len(value) != 2 or value[0] not in graph:
                continue
            index = next((i for i, s in enumerate(node["inputs"]) if s["name"] == name), None)
            if index is None:
                fail(f"Missing input socket: {key}.{name}")
            origin = by_id[ids[value[0]]]
            if value[1] >= len(origin["outputs"]):
                fail(f"Missing output socket: {value}")
            link_id = len(links) + 1
            typ = origin["outputs"][value[1]]["type"]
            links.append([link_id, origin["id"], value[1], node["id"], index, typ])
            node["inputs"][index]["link"] = link_id
            origin["outputs"][value[1]]["links"].append(link_id)
    notes = ("変更できるのはパラメータだけです。追加・削除・配線・ミュート変更は取り込めません。\n"
             "下記の設定だけを取り込みます。お試し用の素材・文・保存先は取り込みません。LTXは第2パスSeedだけ設定として取り込みます。\n"
             "ComfyUIでお試し生成後、通常の保存（JSON）で保存し、Studioへ戻して読み込んでください。\n"
             "LTX: Install_LTX_Nodes.cmdで試運転ノードを導入してください。"
             if ja else
             "Edit parameters only. Adding/removing nodes, rewiring, muting or bypassing nodes is not supported.\n"
             "Only the parameters below are imported. Trial materials, prompts and output paths are ignored. Only the LTX second-pass seed is imported.\n"
             "Run a trial, save as normal workflow JSON, then import it in Studio.\n"
             "LTX: install trial nodes using Install_LTX_Nodes.cmd.")
    if "900" in graph:
        notes += ("\nI2I: 900は元画像、10は人物参照です。" if ja else "\nI2I: 900 is the base image, 10 the person reference.")
    notes += "\n\n" + "\n".join(f"{ids[n]} · {f} → {key}" for key, (n, f) in fields.items())
    nodes.append({"id": len(ids) + 1, "type": "Note", "pos": [-600, 120], "size": [560, 700],
                  "flags": {}, "order": len(ids), "mode": 0, "inputs": [], "outputs": [],
                  "title": "MV Studio · " + ("設定と試運転" if ja else "Settings and trial"),
                  "properties": {}, "widgets_values": [notes]})
    max_x = max(n["pos"][0] + n["size"][0] for n in nodes)
    scale = min(.7, 1400 / (max_x + 750))
    return {"last_node_id": len(nodes), "last_link_id": len(links), "nodes": nodes, "links": links,
            "groups": [], "config": {}, "extra": {"ds": {"scale": scale, "offset": [750, 40]}}, "version": 0.4}, layout


def issue(target, config, variant, trial, lora_count, info, language="ja"):
    graph, fields, test = make_form(target, config, variant, trial, lora_count, info)
    if target == comfy.ANIMA and "snapref_mode" in graph.get("4", {}).get("inputs", {}):
        inputs = graph["4"]["inputs"]
        if not set(inputs).issubset(input_specs(info.get("AnimaRefAdapter", {}))):
            fail("SnapRef対応ノードが必要です / Update ComfyUI-Anima-Ref-Adapter for SnapRef")
        installed = set(comfy.choices_from_info(info, "LoraLoaderModelOnly", "lora_name"))
        choices = [name for name in comfy.choices_from_info(info, "AnimaRefAdapter", "lora_name") if name in installed]
        if anima.SNAPREF not in choices:
            matches = [name for name in choices if name.replace(chr(92), "/").rsplit("/", 1)[-1] == anima.SNAPREF]
            if len(matches) != 1:
                fail("SnapRefのファイルを確認してください / Missing or ambiguous weights: " + anima.SNAPREF)
            inputs["lora_name"] = matches[0]
    # Older configs may hold a basename while the installed loader includes a subfolder.
    for node, field in fields.values():
        if field not in ("ckpt_name", "unet_name", "model_name", "clip_name", "clip_name1", "clip_name2", "vae_name", "lora_name"):
            continue
        obj = graph[node]
        spec = input_specs(info.get(obj["class_type"], {})).get(field)
        if spec:
            _, rule = choice_spec(spec)
            choices = rule.get("options", [])
            value = obj["inputs"][field]
            if value not in choices:
                basename = str(value).replace("\\", "/").rsplit("/", 1)[-1]
                matches = [x for x in choices if str(x).replace("\\", "/").rsplit("/", 1)[-1] == basename]
                if len(matches) == 1:
                    obj["inputs"][field] = matches[0]
    workflow, layout = ui_workflow(graph, info, fields, test, language)
    if target == comfy.ANIMA:
        workflow["nodes"][-1]["widgets_values"][0] += (
            "\n\nAnimaの基本パラメータの試運転です。T2Iは5にプロンプトを入力します。"
            "参照I2Iは作品設定の参照方式を使います。10に人物画像1枚、11に完成場面のプロンプトを指定します。"
            "画風LoRAの選択と強度はStudioで設定します。"
            if language != "en" else
            "\n\nTrial for Anima base settings. T2I uses prompt 5. Reference I2I uses the project adapter: "
            "select one character image in 10 and describe the finished scene in 11. Select style LoRAs and strength in Studio.")
    if target == comfy.HIDREAM:
        note = workflow["nodes"][-1]
        note["widgets_values"][0] += ("\n\nHiDream-O1 Full: 標準ノードのみ。初期値2560×1440・40ステップ。幅・高さは32の倍数。"
            "1024×576のI2Iは実機でノイズ状になりました。2560×1440の参照I2IはRTX 5060 Ti 16GBで約8分16秒。I2Iは900に元画像、10に人物参照を指定。"
            "英語の指示で image 1 / image 2 と役割を説明し、Qwen用の文を自動変換しません。"
            "Dev版への変更は専用設定が必要です。このテンプレートはFull用です。"
            if language != "en" else "\n\nHiDream-O1 Full: core nodes only. Defaults: 2560x1440, 40 steps; dimensions must be multiples of 32. "
            "I2I at 1024x576 produced noise in testing. At 2560x1440, reference I2I took about 8m 16s on RTX 5060 Ti 16GB. I2I: 900 is the source, 10 the person reference. Describe image 1 / image 2 in English. "
            "Qwen prompts are not translated automatically. This template is for Full; Dev needs a different configuration.")
    export_id = uuid.uuid4().hex
    workflow["extra"]["mv_studio_settings"] = {"id": export_id, "version": VERSION, "target": target}
    contract = {"version": VERSION, "target": target, "variant": variant, "trial": trial, "lora_count": lora_count,
                "workflow": copy.deepcopy(workflow), "graph": graph, "fields": fields, "test": sorted(test), "layout": layout}
    return export_id, workflow, contract


def parameter_value(value, rule, label):
    typ = rule["type"]
    if typ in ("INT", "FLOAT"):
        if type(value) not in (int, float) or not math.isfinite(value) or (typ == "INT" and int(value) != value):
            fail(label + ": invalid number / 数値が不正です")
        maximum = min(rule.get("max", MAX_SEED), MAX_SEED) if label.endswith(("seed", "noise_seed")) else rule.get("max", MAX_SEED)
        if not rule.get("min", -MAX_SEED) <= value <= maximum:
            fail(label + ": out of range / 範囲外です")
        if typ == "INT":
            value = int(value)
    elif typ == "BOOLEAN":
        if type(value) is not bool:
            fail(label + ": boolean required")
    elif not isinstance(value, str) or len(value) > 200000:
        fail(label + ": invalid text / 文字列が不正です")
    if typ == "COMBO" and rule.get("options") and value not in rule["options"]:
        if not label.endswith(("ckpt_name", "unet_name", "model_name", "clip_name", "clip_name1", "clip_name2", "vae_name", "lora_name")):
            fail(label + ": unknown choice / 未対応の値です")
    return value


def read_form(workflow, contract):
    if not isinstance(workflow, dict) or contract["version"] != VERSION:
        fail("Unsupported form version / 未対応の版です")
    if contract.get("target") in VIDEOS and any(n["class_type"] in ("VAELoaderKJ", "DiffusionModelLoaderKJ") for n in contract["graph"].values()):
        fail("LTX設定フォームが旧版です。書き出し直してください / Re-export the LTX settings workflow; KJ loaders were replaced")
    baseline = contract["workflow"]
    if workflow.get("extra", {}).get("mv_studio_settings") != baseline["extra"]["mv_studio_settings"]:
        fail("Template identity differs / テンプレート情報が異なります")
    if workflow.get("definitions", {}).get("subgraphs"):
        fail("Subgraphs are not supported / サブグラフは追加できません")
    nodes = workflow.get("nodes", [])
    if not isinstance(nodes, list) or len(nodes) != len(baseline["nodes"]):
        fail("Nodes added or removed / ノードが追加・削除されています")
    if any(not isinstance(n, dict) or type(n.get("id")) is not int for n in nodes):
        fail("Invalid node ID / ノードIDが不正です")
    by_id = {n["id"]: n for n in nodes}
    if len(by_id) != len(nodes) or set(by_id) != {n["id"] for n in baseline["nodes"]}:
        fail("Node IDs differ / ノードIDが異なります")
    def edges(doc):
        mapping = {n["id"]: n for n in doc["nodes"]}
        result, link_ids = [], set()
        for link in doc.get("links", []):
            if not isinstance(link, list) or len(link) != 6 or link[0] in link_ids:
                fail("Invalid links / 接続情報が不正です")
            lid, source, output, dest, index, typ = link
            link_ids.add(lid)
            try:
                if type(index) is not int or index < 0 or type(output) is not int or output < 0:
                    fail("Invalid socket index")
                slot = mapping[dest]["inputs"][index]
                out = mapping[source]["outputs"][output]
            except (KeyError, IndexError, TypeError):
                fail("Invalid link endpoints / 接続先が不正です")
            if slot.get("link") != lid or lid not in (out.get("links") or []):
                fail("Inconsistent links / 配線の記録が一致しません")
            result.append((source, output, dest, slot["name"], typ))
        for node in mapping.values():
            for slot in node.get("inputs", []):
                if slot.get("link") is not None and slot["link"] not in link_ids:
                    fail("Unknown input link / 不明な入力接続")
            for slot in node.get("outputs", []):
                if any(lid not in link_ids for lid in (slot.get("links") or [])):
                    fail("Unknown output link / 不明な出力接続")
        return sorted(result)
    if edges(workflow) != edges(baseline):
        fail("Connections changed / 配線が変更されています")
    for old in baseline["nodes"]:
        node = by_id[old["id"]]
        if node.get("type") != old["type"] or node.get("mode", 0) != 0 or node.get("subgraph"):
            fail(f"Node {old['id']}: type/mute/bypass changed / 種類・ミュート・バイパスが変更されています")
    values = {}
    production = {tuple(slot): name for name, slot in contract["fields"].items()}
    test = {tuple(slot) for slot in contract["test"]}
    for key, layout in contract["layout"].items():
        node = by_id[layout["id"]]
        baseline_node = next(n for n in baseline["nodes"] if n["id"] == layout["id"])
        baseline_raw = baseline_node["widgets_values"]
        baseline_widgets = baseline_raw if isinstance(baseline_raw, dict) else dict(zip(layout["names"], baseline_raw))
        raw = node.get("widgets_values", [])
        if isinstance(raw, list):
            if len(raw) != len(layout["names"]):
                fail(f"Node {key}: widget layout changed / 設定項目の構成が異なります。書き出し直してください")
            widgets = dict(zip(layout["names"], raw))
        elif isinstance(raw, dict):
            widgets = raw
        else:
            fail("Invalid widgets / 設定値の形式が不正です")
        for name, rule in layout["rules"].items():
            original = contract["graph"][key]["inputs"].get(name)
            if isinstance(original, list):
                continue
            if name not in widgets:
                fail(f"Missing parameter: {key}.{name}")
            value = widgets[name]
            if (key, name) in production:
                value = parameter_value(value, rule, key + "." + name)
                if name == "sigmas":
                    try:
                        sigmas = [float(v.strip()) for v in value.split(",")]
                        valid = 2 <= len(sigmas) <= 1001 and all(math.isfinite(v) and 0 <= v <= 1 for v in sigmas)
                        valid = valid and sigmas[-1] == 0 and all(a >= b for a, b in zip(sigmas, sigmas[1:]))
                    except ValueError:
                        valid = False
                    if not valid:
                        fail("Invalid sigma schedule / シグマ列を確認してください")
                values[production[(key, name)]] = value
            elif (key, name) not in test:
                fixed = baseline_widgets[name]
                same_type = type(value) == type(fixed) or (type(value) in (int, float) and type(fixed) in (int, float))
                if not same_type or value != fixed:
                    fail(f"Fixed parameter changed / 固定値が変更されています: {key}.{name}")
    return values


def imported_config(current, contract, values):
    config = copy.deepcopy(current)
    target = contract["target"]
    stamp = {"version": VERSION, "variant": contract["variant"], "values": values,
             "source": contract["workflow"]["extra"]["mv_studio_settings"]["id"]}
    if target not in VIDEOS:
        if target == comfy.ANIMA:
            stamp["values"] = {**current.get("workflow_settings", {}).get("values", {}), **values}
        config["workflow_settings"] = stamp
        for field, node in comfy.model_keys(comfy.TEMPLATES[target]).items():
            if f"{node}.{field}" in values:
                config[field] = values[f"{node}.{field}"]
        if target in (comfy.HIDREAM, comfy.ANIMA):
            image_template(config)
    else:
        options = ltx_config.model_options(config["options"])
        options.update(ltx_version=VIDEOS[target], use_gguf_model=contract["variant"] == "gguf",
                       use_custom_loras=bool(contract["lora_count"]), lora_count=contract["lora_count"])
        options["workflow_values"] = {k: v for k, v in values.items() if k.startswith("node:")}
        for key, value in values.items():
            if key.startswith("node:"):
                continue
            if ":pass" in key:
                base = key.split(":")[0]
                other = values.get(base + (":pass2" if key.endswith("pass1") else ":pass1"))
                if other != value:
                    fail(f"{base}: choose the same LoRA in both passes / 両パスで同じLoRAを指定してください")
                options[base] = value
            else:
                options[key] = value
        config["options"] = options
        config["workflow_settings"] = stamp
    return config
