"""Plan and execute a local prompt enhancement before a renderer consumes the text."""
import json
import re


MODEL = "qwen3vl_8b_w4a8.safetensors"
_REFERENCE_RULE = "Preserve the subjects, their roles, and all reference labels (such as pic1) verbatim."

QWEN = {
    "rules": ("Add one or two concise English sentences to a still image prompt. Return only new visual details. "
              "The original text and editing instructions are preserved separately. Respect all subjects, clothing, "
              "image bindings and requested edits. Do not mention reference numbers or introduce new subjects."),
    "presets": {
        "detail": ("描写を詳細化", "Enrich visual detail", "Describe visible materials, lighting and depth."),
        "composition": ("構図を維持", "Keep composition", "Keep the framing and placement. Refine surface details."),
        "background": ("背景のみ詳細化", "Enrich the background only", "Enrich only the existing background."),
    },
}
LTX = {
    "rewrite": True,
    "rules": ("Write the finished music-video shot as one concise English paragraph in the present tense. "
              f"{_REFERENCE_RULE} "
              "Describe visible motion over time. Keep any requested singing and mouth movement. "
              "The recorded soundtrack is final. Do not add lyrics, dialogue, music cues, ambient sounds or effects. "
              "Return only the prompt, without headings, commentary or reasoning."),
    "presets": {
        "mild": ("自然に補強", "Subtle enhancement", "Clarify the action and add one motivated movement without changing the shot."),
        "cinematic": ("派手な演出", "Dramatic staging", "Redesign the staging and camera path around a visible gesture. End on a distinctly different composition."),
        "composition": ("構図を維持", "Keep composition", "Keep the framing, camera position and core action. Refine timing and visible gestures."),
        "background": ("背景のみ詳細化", "Enrich the background only", "Keep the camera and subject action. Enrich only the existing setting, light and depth."),
    },
}


def scene_value(row, column):
    return json.loads(row[column]) if column in row.keys() and row[column] else None


def save_scene(c, pid, cid, column, profile, value, original):
    if column not in ("qwen_enhancer", "ltx_enhancer"):
        raise ValueError("Unknown enhancer setting")
    row = c.execute(f"SELECT {column} FROM cuts WHERE pid=? AND id=?", (pid, cid)).fetchone()
    if row is None or scene_value(row, column) != original:
        raise ValueError("エンハンサー設定が変更済みです / Reopen the scene settings")
    stored = json.dumps(selection(profile, value), ensure_ascii=False) if value is not None else None
    c.execute(f"UPDATE cuts SET {column}=? WHERE pid=? AND id=?", (stored, pid, cid))


def selection(profile, value):
    presets = profile["presets"]
    if not isinstance(value, dict):
        raise ValueError("エンハンサーの設定を確認 / Invalid enhancer setting")
    preset = value.get("preset")
    if preset == "off":
        return {"preset": "off"}
    if not isinstance(preset, str) or preset not in (*presets, "custom"):
        raise ValueError("エンハンサーの種類を選択 / Choose an enhancement preset")
    instruction = value.get("instruction", "" if preset == "custom" else presets[preset][2])
    if not isinstance(instruction, str) or not instruction.strip():
        raise ValueError("エンハンサーへの指示を入力 / Enter an enhancement instruction")
    return {"preset": preset, "instruction": instruction.strip()}


def plan(profile, value):
    if value is None:
        return None
    selected = selection(profile, value)
    if selected["preset"] != "off":
        return {**selected, "model": MODEL, "rules": profile["rules"],
                **({"rewrite": True} if profile.get("rewrite") else {})}


def graph(settings, original, image=None):
    system = settings["rules"] + "\nDirection: " + settings["instruction"]
    images = image if isinstance(image,list) else [image] if image else []
    if image:
        original = "<|vision_start|><|image_pad|><|vision_end|>\n"*len(images) + original
    chat = ("<|im_start|>system\n" + system + "<|im_end|>\n<|im_start|>user\n"
            + original + "<|im_end|>\n<|im_start|>assistant\n")
    nodes = {
        "pe_model": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": settings["model"], "type": "qwen_image", "device": "default"}},
        "pe_text": {"class_type": "TextGenerate", "inputs": {
            "clip": ["pe_model", 0], "prompt": chat, "max_length": 256 if settings.get("rewrite") else 160, "sampling_mode": "off",
            "thinking": False, "use_default_template": False, "mtp": "off"}},
        "pe_preview": {"class_type": "PreviewAny", "inputs": {"source": ["pe_text", 0]}},
    }
    if image:
        nodes["pe_image"] = {"class_type": "LoadImage", "inputs": {"image": images[0]}}
        nodes["pe_text"]["inputs"]["image"] = ["pe_image", 0]
        if len(images)==2:
            nodes["pe_end"] = {"class_type":"LoadImage","inputs":{"image":images[1]}}
            nodes["pe_frames"] = {"class_type":"ImageBatch","inputs":{"image1":["pe_image",0],"image2":["pe_end",0]}}
            nodes["pe_text"]["inputs"]["image"] = ["pe_frames",0]
    return nodes


def video_graph(settings, options, info, original="", images=()):
    """Resolve on the video server, without changing the saved project or queued settings."""
    import comfy
    import ltx_config
    # Both encoders sometimes copy the example "pic1" into an unlabelled shot.
    if not _SLOT.search(original):
        settings = {**settings, "rules": settings["rules"].replace(
            _REFERENCE_RULE,
            "Preserve the subjects and their roles. Do not invent reference labels.")}
    matches = comfy.matching_models(settings["model"], comfy.choices_from_info(info or {}, "CLIPLoader", "clip_name"))
    if len(matches) == 1 or options["ltx_version"] != "2.3":
        if len(matches) == 1:
            settings = {**settings, "model": matches[0]}
        if len(images) == 2:
            settings = {**settings, "rules": settings["rules"] +
                        " The two supplied frames fix the opening and ending. Describe a transition consistent with both."}
        return graph(settings, original, list(images))

    # Use the 2.3 Gemma pair, including configured subfolders. A custom video
    # encoder is not necessarily a Gemma instruction model.
    pair = {}
    for field in ("clip_name1", "clip_name2"):
        default = ltx_config.MODEL_DEFAULTS[field]
        value = options.get(field, default)
        pair[field] = value if value.replace("\\", "/").split("/")[-1] == default else default
    nodes = graph(settings, original, list(images))
    nodes["pe_model"] = {"class_type": "DualCLIPLoader", "inputs": {**pair, "type": "ltxv"}}
    text = nodes["pe_text"]["inputs"]
    policy = settings["instruction"]
    if images:
        source = "pe_image"
        if len(images) == 2:
            # Gemma has one image slot. Keep the original two guides for LTX.
            nodes["pe_frames"] = {"class_type": "ImageStitch", "inputs": {
                "image1": ["pe_image", 0], "image2": ["pe_end", 0], "direction": "right",
                "match_image_size": True, "spacing_width": 0, "spacing_color": "black"}}
            source = "pe_frames"
            policy += (" The left panel shows the initial pose. The right panel shows the required final pose. "
                       "Describe a single continuous shot in that order. Hold the final gesture until the cut. "
                       "Never reverse the movement or mention panels or borders.")
        else:
            policy += " The supplied image is the first frame. Ignore padding."
        # Avoid Gemma's center crop, including for non-square imported stills.
        nodes["pe_square"] = {"class_type": "ResizeAndPadImage", "inputs": {
            "image": [source, 0], "target_width": 896, "target_height": 896,
            "padding_color": "black", "interpolation": "area"}}
        text["image"] = ["pe_square", 0]
    policy += " " + settings["rules"]
    text["prompt"] = ("<start_of_turn>user\n" + ("<image_soft_token>\n" if images else "") +
                      "Expand the following shot for a music video:\n" + original + "\n\n" + policy +
                      "\nKeep the original action and its direction. If the subject sings, "
                      "explicitly describe continuous singing in sync with the song throughout the shot."
                      "<end_of_turn>\n<start_of_turn>model\n")
    return nodes


def check_server(server, settings):
    import comfy
    for kind in ("TextGenerate", "PreviewAny"):
        if kind not in comfy.api(server, "/object_info/" + kind):
            raise ValueError("エンハンサー用ノードがありません / Missing prompt enhancer node: " + kind)
    try:
        resolved_graph(server, settings, "")
    except ValueError as error:
        raise ValueError(f"{error}\nエンハンサーの配置先 / Enhancer model folder: models/text_encoders/") from error


def resolved_graph(server, settings, original, image=None):
    import comfy
    return comfy.checked_models(server, graph(settings, original, image), {"clip_name": "pe_model"})


_SLOT = re.compile(r"(?<!\w)(?:<image\s*(\d+)>|image\s*(\d+)\b|pic\s*(\d+)\b)", re.I)


def combine(original, output, *, rewrite=False):
    addition = output.strip() if isinstance(output, str) else ""
    if not addition or addition.lower() in {"none", "null"}:
        reason = "empty"
    elif re.search(r"<\||</?think>|<(?:start_of_turn|end_of_turn|image_soft_token)>|^`{3}|^\s*[\[{]|^(?:positive|negative|enhanced) prompt\s*:", addition, re.I):
        reason = "format"
    elif re.search(r"(.)\1{15,}", addition):
        reason = "format"
    elif addition.casefold() in original.casefold() or (not rewrite and original.strip().casefold() in addition.casefold()):
        reason = "echo"
    elif set(_SLOT.findall(addition)) - set(_SLOT.findall(original)):
        reason = "reference"
    elif rewrite:
        if {m.group() for m in _SLOT.finditer(original)} == {m.group() for m in _SLOT.finditer(addition)}:
            return {"status": "applied", "prompt": addition}
        reason = "reference"
    else:
        separator = " " if original.rstrip().endswith((".", "!", "?", ",")) else ". "
        return {"status": "applied", "prompt": original + separator + addition}
    return {"status": "original", "reason": reason, "prompt": original}


def generate_text(server, settings, original, submitted, progress, image=None):
    return run_text(server, resolved_graph(server, settings, original, image), submitted, progress)


def run_text(server, nodes, submitted, progress):
    import comfy
    record = comfy.run_prompt(server, nodes, submitted, progress)
    values = record.get("outputs", {}).get("pe_preview", {}).get("text", [])
    return values[0] if isinstance(values, list) and len(values) == 1 else None
