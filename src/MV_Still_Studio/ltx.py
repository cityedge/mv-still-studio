"""Run the local LTX graph with resumable first and second passes."""
import copy
import json
import math
import re
import hashlib
import uuid
import tempfile
from pathlib import Path
from urllib.parse import urlencode

import comfy
from comfy import choices_from_info
import ltx_graph
from ltx_config import (DEFAULTS, MODEL_DEFAULTS, MODEL_DEFAULTS_25, MODEL_FIELDS, VERSIONS,
                        WIDE, CLASSIC, PANORAMA, RESOLUTION_PRESETS, PRESET_MAX, MAX_PIXELS, max_dimensions, dimensions,
                        pass1_dimensions, rough_dimensions, render_scales, settings, model_options, saved_pass2_seed)
from video_format import frame, stamp
import media
import vocal_stems
import external_media
import project_store
import diagnostics
import video_progress
import ltx_msr
import video_reference

SPLIT = "219:220"
FIRST = "218:206"
SECOND = "219:207"
SAVE = "99001"
LOAD = "99002"
def rough_schedule(graph):
    """Keep the endpoints of the installed first-pass schedule in at most four steps."""
    sigmas_link = graph[FIRST]["inputs"]["sigmas"]
    node = graph[sigmas_link[0]]
    if node["class_type"]!="ManualSigmas":
        raise ValueError("ラフ試写には第1パスのManualSigmasが必要です / Unsupported rough-preview schedule")
    values = [v.strip() for v in node["inputs"]["sigmas"].split(",") if v.strip()]
    if len(values)<2 or not all(math.isfinite(float(v)) for v in values):
        raise ValueError("第1パスのシグマ列を確認 / Invalid first-pass schedule")
    if len(values)>5:
        values = [values[round(i*(len(values)-1)/4)] for i in range(5)]
    node["inputs"]["sigmas"] = ", ".join(values)
    return len(values)-1


def gguf_models(server):
    return comfy.model_choices(server, "UnetLoaderGGUF", "unet_name")


def resolve_gguf(server, options, info=None):
    opts = model_options(options)
    if str(opts["ltx_version"]) == "2.5" or not opts["use_gguf_model"]:
        return None
    choices = gguf_models(server) if info is None else choices_from_info(info, "UnetLoaderGGUF", "unet_name")
    name = opts["unet_name"]
    if name in choices:
        return name

    def basename(path):
        return path.replace("\\", "/").rsplit("/", 1)[-1].casefold()

    if name:
        matches = [item for item in choices if basename(item) == basename(name)]
    else:
        # Auto-detect only the known 2.3 distilled 1.1 backbone, never a different family.
        pattern = r"ltx[-_. ]?2[._-]3[-_. ]22b[-_. ]distilled[-_. ]1[._-]1[-_. ](?:i?q[1-8]\w*|bf16|f16)\.gguf"
        matches = [item for item in choices if str(opts["ltx_version"]) == "2.3" and re.fullmatch(pattern, basename(item))]
    if len(matches) == 1:
        return matches[0]
    models = [item for item in choices if "ltx" in item.casefold()]
    raise ValueError(f"LTX GGUFを選択してください / Select the installed LTX GGUF · {server}\n"
                     f"指定 / Requested: {name or 'Auto'}\nLTX: {', '.join(models) or '—'}\n"
                     "素材・動画設定 → 設定ワークフローを書き出す → ComfyUIで選択・保存 → 読み込み / "
                     "Assets & video settings → Export settings workflow → select in ComfyUI, save and import")


def model_catalog(server, options):
    opts = model_options(options)
    v25 = str(opts["ltx_version"]) == "2.5"
    backbone = "UnetLoaderGGUF" if opts["use_gguf_model"] and not v25 else "UNETLoader"
    types = (backbone, "CLIPLoader" if v25 else "DualCLIPLoaderGGUF", "VAELoader", "LatentUpscaleModelLoader")
    info = comfy.api(server, "/object_info")
    fields = {}
    for kind in types:
        for field, key in MODEL_FIELDS[kind].items():
            choices = choices_from_info(info, kind, field)
            if kind == "UnetLoaderGGUF":
                choices = [name for name in choices if "ltx" in name.casefold()]
            fields[key] = choices
            if key == "vae_name":
                fields["audio_vae_name"] = choices
    return {"fields": fields, "missing_nodes": [k for k in types if k not in info]}


def check_graph(server, graph, info=None):
    if info is None: info = comfy.api(server, "/object_info")
    missing = set()
    for node in graph.values():
        kind = node["class_type"]
        if kind not in info:
            missing.add(kind)
            continue
        for field in MODEL_FIELDS.get(kind, {}):
            value = node["inputs"][field]
            choices = choices_from_info(info, kind, field)
            if value not in choices:
                missing.add(f"{kind}.{field}: {value}")
    if missing:
        raise ValueError("ComfyUIの不足ノード・モデル / Missing nodes or models:\n" + "\n".join(sorted(missing)))


def project_pass2_seed(options):
    return options.get("workflow_values", {}).get("node:219:189.noise_seed",
                                                ltx_graph.TEMPLATE["219:189"]["inputs"]["noise_seed"])


def stage(full, mode, key, job, *, pass2_strength=None, pass2_seed=None):
    graph = copy.deepcopy(full)
    expected = {FIRST:"SamplerCustomAdvanced", SECOND:"SamplerCustomAdvanced", SPLIT:"LTXVSeparateAVLatent",
                "273":"VHS_VideoCombine","936":"VAEDecode","530":"ImageFromBatch"}
    if any(graph.get(k,{}).get("class_type") != v for k,v in expected.items()) or graph[SPLIT]["inputs"].get("av_latent") != [FIRST,1]:
        raise ValueError("LTX I2V graph differs / 1パス生成のグラフを確認してください")
    video = graph["273"]["inputs"]
    video.update(filename_prefix="MV_Studio/"+job, save_output=True, save_metadata=False)
    outputs = ["273"]
    first_only = mode in ("draft","rough","direct")
    msr = "msr:loader" in graph
    if first_only:
        if mode == "direct":
            # This named eight-step recipe uses the distilled schedule even if the project customizes pass 1.
            graph["218:209"]["inputs"]["sigmas"] = ltx_graph.TEMPLATE["218:209"]["inputs"]["sigmas"]
        if "delivery_resize" in graph:
            video["images"] = graph["delivery_resize"]["inputs"]["image"]
        clean_video = ["219:903",2] if msr or "flf:end" in graph else [SPLIT,0]
        graph["936"]["inputs"]["samples"] = clean_video
        if mode=="draft":
            graph[SAVE] = {"class_type":"MVStudioNextSaveAV","inputs":{"key":key,"video":clean_video,"audio":[SPLIT,1]}}
            outputs.append(SAVE)
    else:
        if pass2_seed is not None:
            graph["219:189"]["inputs"]["noise_seed"] = pass2_seed
        if msr or "flf:end" in graph:
            ltx_msr.resume_clean_video(graph, LOAD)
            if msr and pass2_strength is not None:
                graph["msr:guide2"]["inputs"]["strength"] = pass2_strength
        for n in graph.values():
            for name,link in n["inputs"].items():
                if isinstance(link,list) and link[0] == SPLIT:
                    n["inputs"][name] = [LOAD,link[1]]
        graph[LOAD] = {"class_type":"MVStudioNextLoadAV","inputs":{"key":key}}
    kept = {}
    def visit(node):
        if node in kept:
            return
        kept[node] = graph[node]
        for link in graph[node]["inputs"].values():
            if isinstance(link,list) and len(link)==2 and isinstance(link[0],str) and link[0] in graph:
                visit(link[0])
    for node in outputs:
        visit(node)
    if (FIRST in kept, SECOND in kept) != (first_only, not first_only):
        raise ValueError("Unexpected sampler dependencies / サンプラー接続を確認")
    if any(n["class_type"].startswith("VRGDG_") or n["class_type"] == "IndexedImageFromFolder_ForRemakeMode" for n in kept.values()):
        raise ValueError("旧試写の追加ノードを変換できません。1パス生成を作り直してください / Re-run pass 1")
    return kept


def add_handles(graph, snap, job, before):
    """Save only requested picture handles; leave the independently encoded body intact."""
    count=snap["b"]-snap["a"]
    output=graph["273"]["inputs"]
    for side,start,length in (("before",0,before),("after",before+count,snap["config"]["tail_loss_frames"])):
        if not length:continue
        cut="handle_"+side
        graph[cut]={"class_type":"ImageFromBatch","inputs":{"image":["936",0],"batch_index":start,"length":length}}
        images=[cut,0]
        if output["images"][0]=="delivery_resize":
            resize=cut+"_resize"
            graph[resize]={"class_type":"ImageScale","inputs":{**graph["delivery_resize"]["inputs"],"image":images}}
            images=[resize,0]
        inputs={k:v for k,v in output.items() if k!="audio"}
        graph[cut+"_save"]={"class_type":"VHS_VideoCombine","inputs":{
            **inputs,"images":images,"filename_prefix":"MV_Studio/"+job+"_"+side}}


def collect_handles(graph, root, job, size, fetch):
    handles={}
    for side in ("before","after"):
        node="handle_"+side
        if node+"_save" not in graph:continue
        count=graph[node]["inputs"]["length"]
        path=media.handle_path(root/"videos"/(job+".mp4"),side)
        path.parent.mkdir(parents=True,exist_ok=True)
        expected=(*size,count)
        try:
            present=path.is_file() and media.inspect_clip(path)==expected
        except (ValueError,IndexError,KeyError):
            present=False
        if not present:
            data=fetch(node+"_save",side)
            with tempfile.NamedTemporaryFile(dir=path.parent,suffix=".part",delete=False) as f:
                temp=Path(f.name)
                f.write(data)
            try:
                if media.inspect_clip(temp)!=expected:
                    raise ValueError("追加フレームの寸法・尺が一致しません / Unexpected video handle dimensions or length")
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
        handles[side]=count
    return handles


def execute(root, job, mode, parent, snap, progress, server=None, *, on_enhanced=None):
    result_snapshot=snap
    progress("生成素材を準備 / Preparing generation inputs")
    diagnostics.record("event","video_prepare",mode=mode,parent=parent)
    cfg = {**snap["config"], "url":server} if server else project_store.runtime_config(snap["config"],"video")
    snap={**snap,"config":cfg}
    reference = snap.get("video_reference", {})
    video_reference.check(reference, cfg, root)
    server = cfg["url"]
    work = root/"jobs"/(parent or job)
    work.mkdir(parents=True,exist_ok=True)
    graph_path = work/"full.json"
    full = json.loads(graph_path.read_text("utf-8")) if mode == "final" else None
    legacy = full is not None and full.get("530", {}).get("class_type") != "ImageFromBatch"
    def upload_guide(key):
        path = external_media.frame_guide(root, snap, key, parent if mode=="final" else None)
        if mode=="draft" and snap.get("end_still") and snap.get(key+"_external"):
            # The project directly references imported files. Freeze the actual guide
            # used here so an external edit cannot change a saved pass-one checkpoint.
            frozen = external_media.frame_guide(root, snap, key, job)
            frozen.write_bytes(external_media.png_bytes(path))
            path = frozen
        return comfy.upload(server, path, hashlib.sha256(path.read_bytes()).hexdigest())
    image = "" if snap.get("t2v") else upload_guide("image")
    end_image = upload_guide("end_image") if snap.get("end_still") else ""
    if mode != "final" and cfg.get("enhancer") and not snap.get("prompt_enhancement"):
        import prompt_enhancer
        progress("動画プロンプトを強化 / Enhancing the video prompt")
        settings = cfg["enhancer"]
        if end_image:
            settings = {**settings,"rules":settings["rules"]+" The two supplied frames fix the opening and ending. Describe a transition consistent with both."}
        reply = prompt_enhancer.generate_text(server, settings, snap["prompt"],
            lambda _: progress("エンハンサー受付済み / Prompt enhancer submitted"),
            lambda stage: progress("プロンプトエンハンサー / Prompt enhancer · " + stage), image=[image,end_image] if end_image else image or None)
        result = prompt_enhancer.combine(snap["prompt"], reply, rewrite=True)
        snap["prompt_enhancement"] = result_snapshot["prompt_enhancement"] = result
        if on_enhanced:
            on_enhanced()
    before, frames = media.ltx_window(snap["a"],snap["b"],cfg["pre_frames"],cfg["tail_loss_frames"])
    if full is None or legacy:
        if legacy:
            full = ltx_graph.convert_saved_draft(full, image, work, snap, before)
        else:
            options = model_options(cfg["options"])
            if options["use_gguf_model"] and str(options["ltx_version"]) == "2.3":
                options["unet_name"] = snap.get("gguf_model") or resolve_gguf(server, cfg["options"])
            size = snap["render_size"] if mode in ("rough","direct") else pass1_dimensions(cfg)
            if reference.get("enabled"):
                snap = {**snap, "video_reference": video_reference.clip_reference(snap, mode)}
            full = ltx_graph.build(snap, options, image, work, size, before, frames, end_image=end_image)
            if mode == "draft":
                graph_path.write_text(json.dumps(full, ensure_ascii=False), encoding="utf-8")
    if mode=="final" and not legacy:
        # Rebind every local/uploaded input after a folder move or ComfyUI restart.
        ltx_graph.bind_io(full,image,work,snap,before,saved_prompt=True)
        if end_image:
            full["flf:end"]["inputs"]["image"]=end_image
    if "msr:reference" in full:
        source = root/"refs"/reference["blob"]
        full["msr:reference"]["inputs"]["image"] = comfy.upload(server, source, source.stem)
    cache_path=root/"latents"/((parent or job)+".safetensors")
    cache_path.parent.mkdir(parents=True,exist_ok=True)
    graph = stage(full,mode,str(cache_path.resolve()),job,pass2_strength=reference.get("msr_guide2_strength"),
                  pass2_seed=snap.get("pass2_seed"))
    add_handles(graph,snap,job,before)
    # A resumed pass consumes its saved A/V latents. If a saved graph also reads
    # conditioning.wav, keep that exact guide or reconstruct it from its recorded stem.
    needs_guide = "927" in graph and not (parent and (work/"conditioning.wav").is_file())
    guide = vocal_stems.stem_path(root,snap["vocal_stem"]) if needs_guide and snap.get("vocal_stem") else None
    if guide and not guide.is_file():
        raise ValueError("生成時に指定した分離ボーカルがありません / Recorded vocal stem is missing")
    progress("シーンの音声を準備 / Preparing scene audio")
    media.ltx_audio(root/"audio"/snap["audio"],work,snap["a"],snap["b"],cfg["fps"],before,cfg["tail_loss_frames"],
                    guide=guide,playback_only=not needs_guide)
    if "msr:loader" in graph:
        ltx_msr.require(comfy.api(server,"/object_info"), {"msr_lora_name":graph["msr:loader"]["inputs"]["lora_name"]})
    rough_steps = rough_schedule(graph) if mode=="rough" else None
    progress("ノードとモデルを確認 / Checking nodes and models")
    check_graph(server, graph)
    submitted = root/"jobs"/job
    submitted.mkdir(parents=True, exist_ok=True)
    (submitted/"prompt.api.json").write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
    # A lost HTTP reply can still mean that ComfyUI accepted the prompt.
    requested_id = str(uuid.uuid4())
    receipt = submitted/"submission.json"
    project_store.atomic_json(receipt, {"server":server, "prompt_id":requested_id})
    ticket = comfy.api(server,"/prompt",{"prompt":graph,"client_id":job,"prompt_id":requested_id})["prompt_id"]
    if ticket != requested_id:  # Older ComfyUI versions allocate their own IDs.
        project_store.atomic_json(receipt, {"server":server, "prompt_id":ticket})
    progress("ComfyUIで受付済み / Submitted to ComfyUI")
    rec = video_progress.wait(server, ticket, graph, mode, progress)
    output = history_video(rec,ticket)
    cache = ""
    if mode=="draft":
        cache = next(iter(rec.get("outputs",{}).get(SAVE,{}).get("mv_cache",[])),"")
        if not cache or not Path(cache).is_file():
            raise ValueError("潜在データを確認できません / Checkpoint unavailable on this PC")
        if Path(cache).resolve()!=cache_path.resolve():
            raise ValueError("潜在データの保存先がプロジェクトと一致しません / Unexpected checkpoint location")
    temp = root/"videos"/(job+".part")
    progress("生成動画を受信 / Downloading generated video")
    diagnostics.record("event","video_download_start",prompt_id=ticket)
    temp.write_bytes(download_video(server,output))
    if "handle_before_save" in graph or "handle_after_save" in graph:
        handles=collect_handles(graph,root,job,media.inspect_clip(temp)[:2],
                                lambda node,side:download_video(server,history_video(rec,ticket,node)))
        result_snapshot["handles"]={**handles,"fps":cfg["fps"]}
    diagnostics.record("event","video_download_end",prompt_id=ticket)
    return temp, cache, rough_steps


def history_video(rec, ticket, output_node="273"):
    return comfy.history_video(rec, ticket, output_node)


def download_video(server, item):
    return comfy.request(server,"/view?"+urlencode({k:item[k] for k in ("filename","subfolder","type") if k in item}))
