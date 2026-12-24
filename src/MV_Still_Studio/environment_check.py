"""Read-only inventory of supported standard bundles; never loads GPU models."""
import copy
import json
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import comfy
import diagnostics
import prompt_enhancer
import face_repair
import install_demucs
import ltx_config
import video_models
import project_store
import upscale
import kandinsky_sr
import efrlfn_sr

MODEL_FOLDERS = {"unet_name": "diffusion_models", "clip_name": "text_encoders",
                 "clip_name1": "text_encoders", "clip_name2": "text_encoders",
                 "vae_name": "vae", "lora_name": "loras", "ckpt_name": "checkpoints", "model_name": "diffusion_models"}
MODEL_FIELDS = {**ltx_config.MODEL_FIELDS, "CheckpointLoaderSimple": {"ckpt_name": ""},
                "AnimaRefAdapter": {"lora_name": ""}}
PACKAGES = {
    "DiffusionModelLoaderKJ": ("ComfyUI-KJNodes", "https://github.com/kijai/ComfyUI-KJNodes"),
    "VAELoaderKJ": ("ComfyUI-KJNodes", "https://github.com/kijai/ComfyUI-KJNodes"),
    "UnetLoaderGGUF": ("ComfyUI-GGUF", "https://github.com/city96/ComfyUI-GGUF"),
    "DualCLIPLoaderGGUF": ("ComfyUI-GGUF", "https://github.com/city96/ComfyUI-GGUF"),
    "AnimaRefAdapter": ("ComfyUI-Anima-Ref-Adapter", "https://github.com/ArcAnima/ComfyUI-Anima-Ref-Adapter"),
    ltx_config.MSR_LOADER: ("ComfyUI-LTX2.5-MSR", ltx_config.MSR_REPO),
    ltx_config.MSR_GUIDE: ("ComfyUI-LTX2.5-MSR", ltx_config.MSR_REPO),
}


def node_package(kind):
    if kind in ("MVStudioFaceIDCrop", "MVStudioBestFaceID"):
        return "Studio · Install_Best_Face_ID.cmd", ""
    if kind in ("MVStudioFacePrepare", "MVStudioFaceComposite"):
        return "Studio · " + face_repair.INSTALL, ""
    if kind == "LTXVLoopingSampler":
        return "ComfyUI-LTXVideo", "https://github.com/Lightricks/ComfyUI-LTXVideo"
    if kind.startswith("MVStudioNext"):
        return "Studio · Install_LTX_Nodes.cmd", ""
    if kind.startswith("VHS_"):
        return "VideoHelperSuite", "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite"
    return PACKAGES.get(kind, ("ComfyUI", "https://github.com/Comfy-Org/ComfyUI"))


def default_urls(runtime):
    settings = project_store.endpoint_settings(runtime)
    return list(dict.fromkeys([settings["default"], *settings["overrides"].values()]))


def normalize_urls(urls):
    if not isinstance(urls, list) or len(urls) > 6 or not all(isinstance(x, str) and len(x) <= 2048 for x in urls):
        raise ValueError("接続先は6件まで指定できます / Enter up to six ComfyUI URLs")
    return list(dict.fromkeys(comfy.normalize_url(x) for x in urls if x.strip()))


def bundles():
    """Derive requirements from the same templates used to render, not a second node list."""
    result = []
    labels = {comfy.QWEN21: "Qwen Image 2.1 · T2I / I2I", comfy.ORIGINAL: "Qwen Image Lightning 4-step V2.0 · T2I",
              comfy.HIDREAM: "HiDream-O1 Full · T2I / I2I"}
    for profile, template in comfy.TEMPLATES.items():
        if profile == comfy.ANIMA:
            for suffix,label,refs,options in (("", "T2I", [], {}), ("-ref", "Ref-Adapter v2", ["ref"], {}),
                                             ("-snapref", "SnapRef v2a", ["ref"], {"adapter":"snapref"})):
                graph = comfy.anima.render_graph(template, "", 1, refs, "check", options=options)
                result.append({"id":profile+suffix, "group":"image", "label":"Anima · "+label, "graph":graph})
            continue
        result.append({"id": profile, "group": "image", "label": labels[profile], "graph": copy.deepcopy(template)})
        if profile == comfy.ORIGINAL:
            result[-1]["subtitle"] = ["初代・FP8標準構成（ComfyUI標準ノード）", "Original · FP8 default (ComfyUI core nodes)"]
        if profile in (comfy.QWEN21, comfy.ORIGINAL):
            graph = copy.deepcopy(template)
            graph["1"] = {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": ""}}
            result.append({"id": profile+"-gguf", "group": "image", "label": labels[profile]+" · GGUF",
                           "subtitle": ["任意構成・拡散モデルのみGGUF", "Optional · GGUF diffusion model only"],
                           "graph": graph, "patterns": {("UnetLoaderGGUF", "unet_name"): comfy.QWEN_GGUF_PATTERNS[profile]},
                           "expected": "Qwen Image 2.1 GGUF" if profile == comfy.QWEN21 else "Qwen Image GGUF"})
    result.extend(ltx_bundles())
    for key, label, profile, preset in (("anima","Anima",comfy.anima.ENHANCER,"detail"),
                                        ("qwen21","Qwen Image 2.1",prompt_enhancer.QWEN,"detail"),
                                        ("ltx25","LTX 2.5",prompt_enhancer.LTX,"mild")):
        result.append({"id": key+"-prompt-enhancer", "group":"optional", "label": label+" · Prompt enhancer",
                       "subtitle":["生成プロンプトの強化","Enhance generation prompts"],
                       "setup_note":["生成先のComfyUIにQwen Image 2.1と共通のテキストエンコーダーを配置します。",
                                     "Place the shared Qwen Image 2.1 text encoder on the generation server."],
                       "graph":prompt_enhancer.graph(prompt_enhancer.plan(profile, {"preset":preset}), "")})
    result.append({"id": "ltx-trial-node", "group": "optional", "label": "Studio · ComfyUI",
                   "subtitle": ["設定用のお試し生成ノード", "Settings trial node"],
                   "graph": {"trial": {"class_type": "MVStudioNextTrialVideo", "inputs": {}}}})
    result.append({"id":efrlfn_sr.MODEL, "group":"optional", "label":efrlfn_sr.LABEL,
                   "subtitle":["動画超解像（中央クロップ・黒帯・WQHD対応）","Video upscale (center crop, black bars, WQHD)"],
                   "graph":{}, "media":True, "install":efrlfn_sr.INSTALL,
                   "setup_note":["既定のComfyUIに同梱ノードを導入し、models/upscale_models に EfRLFN-4x-model.pt を配置して再起動します。CUDA版PyTorchとFFmpeg・ffprobeが必要です。黒帯を付けるには旧ノードを更新してください。",
                                 "Install the bundled node on the default ComfyUI server. Place EfRLFN-4x-model.pt in models/upscale_models and restart. Requires CUDA PyTorch, FFmpeg and ffprobe. Update older nodes to add black bars."]})
    result.append({"id":kandinsky_sr.MODEL, "group":"optional", "label":"Kandinsky Video SR · INT8 / Triton",
                   "subtitle":["高速版の動画超解像（2倍・2.25倍・4倍）","Fast video upscaling (2×, 2.25×, 4×)"],
                   "graph":{}, "media":True,
                   "setup_note":["既定の接続先にノード・動画用モデル4個・Tritonを導入します。配置と手順は「AIに渡すモデル配置一覧」。Tritonの自動確認には新版のStudio用LTXノードを使います。",
                                 "Install the node pack, four video weights and Triton on the default server. See the model inventory for paths and instructions. Updated Studio LTX nodes enable automatic Triton detection."]})
    return result


def ltx_bundles():
    try:
        ltx = video_models.require_ltx()
    except video_models.LtxUnavailable as error:
        return [{"id": "ltx-engine", "group": "video", "label": "LTX", "unavailable": str(error)}]
    result = []
    for version in ltx.VERSIONS:
        options = ltx.model_options({"ltx_version": version})
        config = {**ltx.DEFAULTS, "options": options}
        snap = {"config": config, "seed": 1, "prompt": "", "a": 0, "b": 96}
        graph = ltx.ltx_graph.build(snap, options, "", Path("."), (384, 192), 0, 97)
        if version == "2.3":
            result.append({"id": "ltx23-prompt-enhancer", "group": "optional", "label": "LTX 2.3 · Prompt enhancer",
                           "subtitle": ["生成プロンプトの強化", "Enhance generation prompts"],
                           "setup_note": ["動画生成先のQwen3-VLを優先し、未導入ならLTX 2.3のGemma 3を使います。",
                                          "Uses Qwen3-VL when available, otherwise the LTX 2.3 Gemma 3 encoder."],
                           "graph": {}, "ltx23_pe": {"options": options, "frames": 2}})
        for stage, title in (("draft", ["1パス生成", "Pass 1"]), ("final", ["2パス・保存から再開", "Pass 2 / resume"])):
            # Finishing from scratch uses both stages. A first pass alone needs no upscaler.
            required = ltx.stage(graph, "draft", "check", "check")
            if stage == "final":
                required.update(ltx.stage(graph, "final", "check", "check"))
            result.append({"id": "ltx"+version+"-"+stage, "group": "video", "label": "LTX "+version+" · INT8 ConvRot",
                           "subtitle": title, "graph": required, "media": True})
        snap["video_reference"] = {"enabled": True}
        graph = ltx.ltx_graph.build(snap, options, "", Path("."), (384, 192), 0, 97)
        required = ltx.stage(graph, "draft", "check", "check")
        required.update(ltx.stage(graph, "final", "check", "check"))
        feature = {"id": "ltx25-msr", "group": "optional", "label": "LTX 2.5 · MSR",
                   "subtitle": ["人物参照（両パス）", "Character reference (both passes)"], "graph": required, "media": True}
        if version == "2.3":
            feature.update(id="ltx23-face-id", label="LTX 2.3 · Best Face ID", install=ltx.ltx_face_id.INSTALL,
                           setup_note=["動画生成用のComfyUIにOpenCVと単独ノード（YuNet付き）を導入し、Best Face IDのLoRAをmodels/lorasへ配置後、再起動してください。",
                                       "Install OpenCV and the standalone nodes with YuNet, put the Best Face ID LoRA in models/loras and restart the video ComfyUI server."])
        result.append(feature)
    for version in ("2.5", "2.3"):
        result.append({"id":"face-repair" if version == "2.5" else "face-repair-23",
                   "group":"optional","label":f"Qwen Image 2.1 + LTX {version} · Face repair",
                   "subtitle":["完成動画の顔を補修","Repair a face in a final clip"], "media":True,
                   "install": face_repair.INSTALL,
                   "setup_note": ["動画生成用のComfyUIにQwenとLTXのモデル、VideoHelperSuite、ComfyUI-LTXVideo、OpenCVを用意します。インストーラーが単独ノードと顔検出器を配置します。ComfyUIを再起動して再確認してください。検出器ファイルの照合はインストール時に行います。",
                                  "Install the Qwen and LTX models, VideoHelperSuite, ComfyUI-LTXVideo and OpenCV on the video server. The installer places the standalone nodes and verifies the face detectors. Restart that ComfyUI server and check again."],
                   "graph":face_repair.workflow(ltx.model_options({"ltx_version":version}))})
    return result


def graph_requirements(bundle, info):
    if bundle.get("id")==efrlfn_sr.MODEL:
        return efrlfn_sr.requirements(info,bundle.get("runtime"))
    if bundle.get("id")==kandinsky_sr.MODEL:
        return kandinsky_sr.requirements(info,bundle.get("runtime"))
    checked = info is not None
    info = info or {}
    rows = {}
    graph = bundle["graph"]
    if pe := bundle.get("ltx23_pe"):
        settings = prompt_enhancer.plan(prompt_enhancer.LTX, {"preset": "mild"})
        graph = {**graph, **prompt_enhancer.video_graph(settings, pe["options"], info,
                                                       images=["first", "last"][:pe["frames"]])}
    for node_id, node in graph.items():
        kind = node["class_type"]
        package, link = node_package(kind)
        rows[("node", kind)] = {"kind": "node", "name": kind, "package": package, "url": link,
                                "status": "present" if kind in info else "missing" if checked else "unknown"}
        if kind == "AnimaRefAdapter" and "snapref_mode" in node["inputs"] and kind in info:
            specs = info[kind].get("input", {})
            if not set(node["inputs"]).issubset({**specs.get("required", {}), **specs.get("optional", {})}):
                rows[("node", kind)].update(name="AnimaRefAdapter (SnapRef)", status="missing")
        for field in MODEL_FIELDS.get(kind, {}):
            value = node["inputs"][field]
            choices = comfy.choices_from_info(info, kind, field)
            if kind == "AnimaRefAdapter":
                installed = set(comfy.choices_from_info(info, "LoraLoaderModelOnly", field))
                choices = [name for name in choices if name in installed]
            pattern = bundle.get("patterns", {}).get((kind, field))
            matches = [name for name in choices if isinstance(name, str) and (
                re.fullmatch(pattern, name.replace('\\', '/').rsplit('/', 1)[-1], re.I) if pattern else
                name.replace('\\', '/').rsplit('/', 1)[-1] == value.replace('\\', '/').rsplit('/', 1)[-1])]
            # Check the exact LTX filenames used in the graph.
            if bundle["group"] != "image" and not (node_id == "pe_model" and kind == "CLIPLoader") and not pattern:
                matches = [value] if value in choices else []
            elif not pattern:
                # Match production's image resolver: an exact name wins, otherwise
                # a basename must be unique. Two matching files are not usable.
                matches = [value] if value in choices else matches if len(matches) == 1 else []
            folder = "latent_upscale_models" if kind == "LatentUpscaleModelLoader" else MODEL_FOLDERS[field]
            expected = bundle.get("expected", value) if pattern else value
            rows[("model", kind, field, expected)] = {
                "kind": "model", "name": expected, "folder": "models/"+folder,
                "status": "present" if matches else "missing" if kind in info else "unknown",
                "found": matches, "loader": kind}
    return list(rows.values())


def inspect_server(url):
    try:
        info = json.loads(comfy.request(url, "/object_info", timeout=8))
        if (not isinstance(info, dict) or not info or not all(isinstance(v, dict) for v in info.values())
                or not any("input" in v and "output" in v for v in info.values())):
            raise ValueError("ComfyUIのノード一覧ではありません / Not a ComfyUI node inventory")
        return {"url": url, "connected": True, "info": info}
    except (ValueError, RuntimeError, OSError) as error:
        return {"url": url, "connected": False, "detail": str(error)[:800]}


def local_features(runtime):
    ff = []
    for name in ("ffmpeg", "ffprobe"):
        path = shutil.which(name)
        ff.append({"kind": "tool", "name": name, "status": "present" if path else "missing", "found": [path] if path else []})
    rows = [{"id": "media", "label": "FFmpeg / ffprobe", "group": "local",
             "subtitle": ["音源処理・動画書き出し", "Audio processing / video export"], "requirements": ff}]
    exe = Path(runtime.get("upscale_executable") or upscale.DEFAULT_EXE)
    for model, spec in upscale.MODELS.items():
        if model in upscale.REMOTE:
            continue
        needs = copy.deepcopy(ff)
        needs.append({"kind": "tool", "name": str(exe), "status": "present" if exe.is_absolute() and exe.is_file() else "missing"})
        for scale in spec["scales"]:
            stem = f"{model}-x{scale}" if model == upscale.MODEL else model
            for ext in ("param", "bin"):
                target = exe.parent / "models" / (stem+"."+ext)
                needs.append({"kind": "model", "name": target.name, "folder": str(target.parent),
                              "status": "present" if target.is_file() else "missing"})
        rows.append({"id": model, "label": model, "group": "local",
                     "subtitle": [spec['label_ja']+" · 超解像", spec['label_en']+" · upscale"],
                     "requirements": needs, "install": "Install_RealESRGAN.cmd"})
    rows.append({"id": "diagnostics", "label": "websocket-client", "group": "optional", "install": "Install_Diagnostics.cmd",
                 "subtitle": ["生成診断の詳細観測", "Detailed generation diagnostics"],
                 "requirements": [{"kind": "tool", "name": "Python · websocket-client",
                                   "status": "present" if diagnostics.websocket_client_available() else "missing"}]})
    rows.append({"id":"demucs","label":"Demucs · htdemucs","group":"optional","install":"Install_Demucs.cmd",
                 "setup_note":["StudioのPCでインストーラーを実行します。初回はネット接続と64ビット版Python 3.10～3.12が必要です。分離後は、シーンの「LTX → 歌唱ガイド音源」で選べます。",
                               "Run the installer on the Studio PC with internet access and 64-bit Python 3.10–3.12. After separating the song, select the vocals in the scene’s LTX singing guide settings."],
                 "subtitle":["曲全体のボーカル分離（CPU）","Whole-song vocal separation (CPU)"],
                 "requirements":[*ff,{"kind":"tool","name":"Demucs 4.0.1 · CPU",
                                     "status":"present" if install_demucs.PYTHON.is_file() and install_demucs.READY.is_file() else "missing"},
                                 {"kind":"model","name":install_demucs.WEIGHT.name,"folder":str(install_demucs.WEIGHT.parent),
                                  "status":"present" if install_demucs.WEIGHT.is_file() else "missing"}]})
    for row in rows:
        row['status'] = 'available' if all(x['status'] == 'present' for x in row['requirements']) else 'needs_setup'
    return rows


def check(runtime, urls=None):
    urls = normalize_urls(default_urls(runtime) if urls is None else urls)
    with ThreadPoolExecutor(max_workers=6) as pool:
        servers = list(pool.map(inspect_server, urls))
    local = local_features(runtime)
    features = []
    for bundle in bundles():
        if "unavailable" in bundle:
            features.append({"id": bundle["id"], "group": bundle["group"], "label": bundle["label"],
                             "status": "needs_setup",
                             "requirements": [{"kind": "tool", "name": bundle["unavailable"], "status": "missing"}]})
            continue
        checks = []
        for server in servers:
            runtime_info = (kandinsky_sr.runtime_info(server['url']) if bundle["id"]==kandinsky_sr.MODEL
                            and kandinsky_sr.LOADER in server.get("info",{}) else None)
            if bundle["id"]==efrlfn_sr.MODEL and efrlfn_sr.NODE in (server.get("info") or {}):
                runtime_info = efrlfn_sr.runtime_info(server["url"])
            requirements = graph_requirements({**bundle,"runtime":runtime_info}, server['info']) if server['connected'] else []
            status = ('available' if all(x['status'] == 'present' for x in requirements) else 'needs_setup') if server['connected'] else 'unknown'
            if bundle["id"] in upscale.REMOTE and requirements and not any(r["status"]=="missing" for r in requirements) and runtime_info is None:
                status="unknown"
            checks.append({"url": server['url'], "status": status, "requirements": requirements})
        status = 'available' if any(x['status'] == 'available' for x in checks) else 'needs_setup' if any(x['status'] == 'needs_setup' for x in checks) else 'unknown'
        local_requirements = copy.deepcopy(local[0]['requirements']) if bundle.get('media') else []
        if status == 'available' and any(x['status'] != 'present' for x in local_requirements):
            status = 'needs_setup'
        features.append({k: v for k, v in bundle.items() if k in ('id', 'group', 'label', 'subtitle', 'install', 'setup_note')} |
                        {"status": status, "servers": checks, "local_requirements": local_requirements})
    return {"checked_at": datetime.now(timezone.utc).isoformat(), "urls": urls,
            "servers": [{k: v for k, v in s.items() if k != 'info'} for s in servers],
            "features": features+local}
