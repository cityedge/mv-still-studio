"""ComfyUI transport for the bundled image workflows."""
import copy
import hashlib
import json
import math
import mimetypes
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
import hidream_o1
import anima
import diagnostics

def json_bytes(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def request(server, route, data=None, mime=None, timeout=90):
    headers = {"Content-Type": mime} if mime else {}
    req = urllib.request.Request(server + route, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"ComfyUI HTTP {e.code} ({route}): {detail[:2500]}") from e
    except (OSError, urllib.error.URLError) as e:
        raise RuntimeError(f"ComfyUIに接続できません / connection failed: {server}{route}\n{e}") from e

def api(server, route, payload=None):
    observer = diagnostics.record("before_submit", server, payload) if route == "/prompt" and payload else None
    data = json_bytes(payload) if payload is not None else None
    result = json.loads(request(server, route, data, "application/json" if data is not None else None))
    if observer:
        observer.submitted(result)
    return result

DEFAULT_URL = "http://127.0.0.1:8188"
QWEN21 = "qwen21-comfy"
ORIGINAL = "qwen-original-t2i"
QWEN_GGUF_DEFAULTS = {ORIGINAL: "qwen-image-Q4_K_M.gguf", QWEN21: "qwen_image_2.1-Q4_K.gguf"}
QWEN_GGUF_PATTERNS = {
    ORIGINAL: r"qwen[-_ ]?image[-_ ](?:i?q[1-8](?:_(?:[0-9]+|k|s|m|l|xs|xxs|nl))*|bf16|f16)\.gguf",
    QWEN21: r"qwen[-_ ]?image[-_ ]?2[._-]1.*\.gguf",
}
HIDREAM = hidream_o1.PROFILE
ANIMA = anima.PROFILE
REFERENCE_PROFILES = (QWEN21, HIDREAM, ANIMA)

def normalize_url(value):
    value = value.strip().strip('"').strip("'")
    if not value:
        raise ValueError("URLを入力してください / Empty URL.")
    parsed = urllib.parse.urlsplit(value if "://" in value else "http://" + value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or any(c.isspace() for c in parsed.netloc):
        raise ValueError("ComfyUIのブラウザのURLを指定してください / Invalid server URL.")
    _ = parsed.port  # Reject malformed ports before any connection.
    path = parsed.path.rstrip("/")
    if path.endswith("/index.html"):
        path = path[:-len("/index.html")]
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))

def choices_from_info(info, kind, field):
    spec = info.get(kind, {}).get("input", {}).get("required", {}).get(field, [])
    if spec and isinstance(spec[0], list):
        return spec[0]
    if len(spec) > 1 and spec[0] == "COMBO":
        return spec[1].get("options", [])
    return []


def model_choices(server, kind, field):
    raw = request(server, "/object_info/" + kind, timeout=8)
    try:
        spec = json.loads(raw)[kind]["input"]["required"][field]
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"{kind}.{field} のモデル一覧を取得できません / Model list unavailable on this server")
    choices = spec[0] if isinstance(spec, list) and spec else None
    if choices == "COMBO" and len(spec) > 1 and isinstance(spec[1], dict):
        choices = spec[1].get("options")
    if not isinstance(choices, list):
        raise ValueError(f"{kind}.{field}: モデル一覧を確認できません / Invalid model list")
    return [name for name in choices if isinstance(name, str)]


def matching_models(name, choices):
    if name in choices:
        return [name]
    basename = name.replace(chr(92), "/").rsplit("/", 1)[-1]
    return [choice for choice in choices if isinstance(choice, str)
            and choice.replace(chr(92), "/").rsplit("/", 1)[-1] == basename]


def checked_models(server, template, keys=None):
    resolved = copy.deepcopy(template)
    missing = []
    for field, node_id in (model_keys(template) if keys is None else keys).items():
        node = resolved[node_id]
        kind = node["class_type"]
        choices = model_choices(server, kind, field)
        if kind == "AnimaRefAdapter":
            installed = set(model_choices(server, "LoraLoaderModelOnly", field))
            choices = [name for name in choices if name in installed]
        name = node["inputs"][field]
        matches = matching_models(name, choices)
        if len(matches)==1:
            node["inputs"][field] = matches[0]
        elif matches:
            missing.append(f"{name} (同名が複数 / ambiguous: {', '.join(matches)})")
        else:
            missing.append(name)
    if missing:
        raise ValueError("この接続先で使えないモデル / Models unavailable here:\n  " + "\n  ".join(missing))
    return resolved

def upload(server, path, digest, *, streaming=False):
    boundary = uuid.uuid4().hex
    folder = "mv_still_studio"
    filename = digest + path.suffix.lower()
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="subfolder"\r\n\r\n{folder}\r\n'.encode(),
        f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{filename}"\r\nContent-Type: {mimetypes.guess_type(filename)[0] or "application/octet-stream"}\r\n\r\n'.encode(),
    ]
    end = f"\r\n--{boundary}--\r\n".encode()
    if streaming:
        head = b"".join(parts)
        def chunks():
            yield head
            with path.open("rb") as src:
                yield from iter(lambda: src.read(1024*1024), b"")
            yield end
        req = urllib.request.Request(server+"/upload/image",data=chunks(),headers={
            "Content-Length": str(len(head)+path.stat().st_size+len(end)),
            "Content-Type": "multipart/form-data; boundary="+boundary})
        try:
            with urllib.request.urlopen(req,timeout=120) as response:
                result = json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code == 413:
                raise ValueError("ComfyUIのアップロード上限を超過 / File exceeds ComfyUI's --max-upload-size (MB)") from exc
            raise
        return "/".join(filter(None, [result.get("subfolder"), result["name"]]))
    parts.extend([path.read_bytes(),end])
    result = json.loads(request(server, "/upload/image", b"".join(parts),
                                "multipart/form-data; boundary=" + boundary))
    return "/".join(filter(None, [result.get("subfolder"), result["name"]]))

def queue_stage(server, job_id):
    data = api(server, "/queue")
    if not isinstance(data, dict) or not all(isinstance(data.get(key), list) for key in ("queue_running", "queue_pending")):
        raise RuntimeError("ComfyUIのキューを確認できません / Invalid ComfyUI queue response")
    for key, stage in (("queue_running","running"), ("queue_pending","waiting")):
        for record in data[key]:
            if not isinstance(record, list) or len(record) < 2:
                raise RuntimeError("ComfyUIのキューを確認できません / Invalid ComfyUI queue entry")
            if record[1] == job_id:
                return stage
    return None

class RenderFailure(RuntimeError):
    pass

def history_video(rec, ticket, output_node):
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


def check_execution(record):
    status = record.get("status", {})
    if status.get("status_str") == "error":
        messages = [d.get("exception_message", k) for k,d in status.get("messages", [])
                    if k in ("execution_error", "execution_interrupted")]
        raise RenderFailure("; ".join(str(m) for m in messages) or "ComfyUI render failed")

def history_image(record):
    check_execution(record)
    images = record.get("outputs", {}).get("14", {}).get("images", [])
    if len(images) != 1:
        raise RenderFailure("Expected one saved image from output node 14.")
    return images[0]

def history(server, job_id):
    response = api(server, "/history/" + job_id)
    if not isinstance(response, dict) or (job_id in response and not isinstance(response[job_id], dict)):
        raise RuntimeError("ComfyUIの履歴を確認できません / Invalid ComfyUI history response")
    item = response.get(job_id)
    if item is not None:
        diagnostics.record("history", job_id, item)
    return item


TEMPLATE = json.loads((Path(__file__).parent / "workflow.json").read_text("utf-8"))
ORIGINAL_TEMPLATE = json.loads((Path(__file__).parent / "workflow_qwen_original.json").read_text("utf-8"))
TEMPLATES = {QWEN21: TEMPLATE, ORIGINAL: ORIGINAL_TEMPLATE, HIDREAM: hidream_o1.TEMPLATE, ANIMA: anima.TEMPLATE}
MODEL_KEYS = {"unet_name": "1", "clip_name": "2", "vae_name": "3"}

def model_keys(template):
    if template["1"]["class_type"] == "CheckpointLoaderSimple":
        return {"ckpt_name": "1"}
    if template["4"]["class_type"] in ("LoraLoaderModelOnly", "AnimaRefAdapter"):
        return {**MODEL_KEYS, "lora_name": "4"}
    return MODEL_KEYS


def default_config(profile):
    template = TEMPLATES[profile]
    return {"profile": profile, "url": DEFAULT_URL, **{
        field: template[node]["inputs"][field] for field, node in model_keys(template).items()
    }}


def template_for(config):
    from workflow_settings import image_template
    template = image_template(config)
    if config.get("profile") == ANIMA:
        return checked_models(config["url"], template, MODEL_KEYS)
    return checked_models(config["url"], template)


def active_anima_graph(config, text, seed, inputs, tag, options):
    from workflow_settings import image_template
    graph = anima.render_graph(image_template(config), text, seed, inputs, tag, options=options)
    keys = dict(MODEL_KEYS)
    if inputs:
        keys["lora_name"] = "4"
        if options.get("adapter") == "snapref":
            info = api(config["url"], "/object_info/AnimaRefAdapter").get("AnimaRefAdapter", {}).get("input", {})
            supported = {**info.get("required", {}), **info.get("optional", {})}
            if not set(graph["4"]["inputs"]).issubset(supported):
                raise ValueError("SnapRef対応のComfyUI-Anima-Ref-Adapterが必要です / Update the Anima reference adapter for SnapRef")
    elif options.get("lora"):
        keys["lora_name"] = "15"
    return checked_models(config["url"], graph, keys)


def validate_still_size(size):
    if (not isinstance(size, list) or len(size) != 2
            or any(type(n) is not int or not 64 <= n <= 4096 or n % 32 for n in size)):
        raise ValueError("幅・高さは64〜4096の32の倍数で指定してください / Use multiples of 32 from 64 to 4096")


def match_edit_canvas(nodes, size, reference_paths):
    """Qwen's edit sampler follows its first encoded reference (the generated base)."""
    encoder = nodes["11"]["inputs"]
    resolution = encoder["resolution"]
    if not resolution:
        return

    def encoded_size(width, height):
        ratio = math.sqrt(width / height)
        return [max(32, round(n / 32) * 32) for n in (resolution * ratio, resolution / ratio)]

    if encoded_size(*size) == size:
        return
    # Keep the base at its exact canvas. Preserve the workflow's encoding budget
    # for subsequent identity references, including very large source photos.
    from PIL import Image
    encoder["resolution"] = 0
    for slot, path in enumerate(reference_paths, 2):
        with Image.open(path) as image:
            width, height = image.size
            if image.getexif().get(274, 1) in (5, 6, 7, 8):
                width, height = height, width
        w, h = encoded_size(width, height)
        field = f"images.image_{slot}"
        node = str(100 + slot)
        nodes[node] = {"class_type":"ImageScale", "inputs":{"image":encoder[field], "width":w,
                       "height":h, "upscale_method":"lanczos", "crop":"disabled"}}
        encoder[field] = [node, 0]


def graph(template, text, seed, inputs, canvas, tag, negative=""):
    if template["4"]["class_type"] == "AnimaRefAdapter":
        return anima.render_graph(template, text, seed, inputs, tag, negative)
    if template["6"]["class_type"] == "EmptyHiDreamO1LatentImage":
        return hidream_o1.render_graph(template, text, seed, inputs, tag, negative)
    if template["4"]["class_type"] == "LoraLoaderModelOnly":
        if inputs:
            raise ValueError("初代Qwenは直接生成専用です / Original Qwen supports text-to-image only")
        nodes = copy.deepcopy(template)
        nodes["5"]["inputs"]["text"] = text
        nodes["9"]["inputs"]["text"] = negative
        nodes["7"]["inputs"]["seed"] = seed
        nodes["14"]["inputs"]["filename_prefix"] = "MV_Still_Studio/" + tag
        return nodes
    edit = bool(inputs)
    keys = ["1","2","3","4","11","12","13","14"] if edit else ["1","2","3","4","5","6","7","8","14"]
    graph = {key: copy.deepcopy(template[key]) for key in keys}
    encoder = graph["11" if edit else "5"]["inputs"]
    encoder["prompt"] = text
    encoder["negative_prompt"] = negative
    if edit:
        # Rebuild reference links in the exact order chosen for this take.
        for key in list(encoder):
            if key.startswith("images.image_"):
                del encoder[key]
        for idx, name in enumerate(inputs, 1):
            node_id = str(20 + idx)
            graph[node_id] = {"class_type":"LoadImage", "inputs":{"image":name}}
            encoder[f"images.image_{idx}"] = [node_id, 0]
        if canvas:  # A portrait used only as identity should not set the output aspect ratio.
            graph["6"] = copy.deepcopy(template["6"])
            graph["12"]["inputs"]["latent_image"] = ["6", 0]
    graph["12" if edit else "7"]["inputs"]["seed"] = seed
    graph["14"]["inputs"].update(images=["13" if edit else "8", 0],filename_prefix="MV_Still_Studio/"+tag)
    return graph


def run_prompt(server, nodes, submitted, progress):
    ticket = api(server, "/prompt", {"prompt":nodes,"client_id":str(uuid.uuid4())})["prompt_id"]
    submitted(ticket)
    missing = None
    last_stage = None
    while True:
        item = history(server, ticket)
        if item is not None:
            check_execution(item)
            return item
        stage = queue_stage(server, ticket)
        if stage:
            if stage != last_stage:
                progress(stage)
                last_stage = stage
            missing = None
        elif missing is None:
            missing = time.monotonic()
        elif time.monotonic()-missing > 35:
            raise RuntimeError("ComfyUI job disappeared / 実行履歴を確認してください: " + ticket)
        time.sleep(1)


def generate(server, nodes, submitted, progress):
    entry = history_image(run_prompt(server, nodes, submitted, progress))
    progress("download")
    query = urllib.parse.urlencode({k:entry[k] for k in ("filename","subfolder","type") if k in entry})
    data = request(server, "/view?" + query)
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("PNG output expected / PNG画像を取得できません")
    return data
