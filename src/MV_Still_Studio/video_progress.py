"""Report the current video operation; history remains authoritative for completion."""
import json
import time
from urllib.parse import quote

import comfy
import diagnostics


NODE_LABELS = {
    "MVStudioEfRLFN4": "EfRLFNで超解像中 / Upscaling with EfRLFN",
    "KandinskyVideoSRLoader": "Kandinskyのモデルを読み込み / Loading Kandinsky models",
    "KandinskyVideoSRUpscale": "Kandinskyで超解像中 / Upscaling with Kandinsky",
    "LoadVideo": "元動画を読み込み / Loading source video",
    "SaveVideo": "処理済み動画を保存 / Saving processed video",
    "MVStudioFacePrepare": "顔を検出・追跡 / Tracking faces",
    "UNETLoader": "生成モデルを読み込み / Loading generation model",
    "UnetLoaderGGUF": "GGUF生成モデルを読み込み / Loading GGUF model",
    "VAELoader": "VAEを読み込み / Loading VAE",
    "CLIPLoader": "テキストエンコーダーを読み込み / Loading text encoder",
    "DualCLIPLoader": "テキストエンコーダーと投影モデルを読み込み / Loading text encoder and projection",
    "DualCLIPLoaderGGUF": "テキストエンコーダーと投影モデルを読み込み / Loading text encoder and projection",
    "TextEncodeQwenImage21": "Qwenで顔と補修指示を読み込み / Encoding faces and redraw prompt",
    "LTXVLoopingSampler": "LTXで顔の動きを復元 / Reconstructing facial motion",
    "MVStudioFaceComposite": "補修した顔を元動画に合成 / Compositing repaired faces",
    "MVStudioNextLoadAV": "保存済み1パスを読み込み / Loading pass 1 checkpoint",
    "MVStudioNextSaveAV": "1パスの再開データを保存 / Saving pass 1 checkpoint",
    "LTXVLatentUpsampler": "仕上げ用に拡大 / Upsampling for pass 2",
    "CLIPTextEncode": "動画プロンプトを読み込み / Encoding video prompt",
    "VHS_LoadVideo": "元動画を読み込み / Loading source video",
    "VHS_LoadAudio": "音源を読み込み / Loading audio",
    "LTXVAudioVAEEncode": "音声ガイドを準備 / Encoding audio guide",
    "VAEEncode": "映像をエンコード / Encoding visual input",
    "VAEDecode": "画像を復元 / Decoding images",
    "VHS_VideoCombine": "動画をエンコード / Encoding video",
}

SAMPLING = {"rough": "ラフを生成 / Sampling rough clip", "draft": "1パスを生成 / Sampling pass 1",
            "final": "2パス目を生成 / Sampling pass 2",
            "direct": "作品サイズで直接生成 / Sampling at project resolution"}


def node_label(graph, mode, live):
    node, value, maximum, cycle = live
    kind = graph.get(str(node), {}).get("class_type", "")
    if kind == "KSampler" and mode == "repair":
        label = "Qwenで代表画像を描き直し / Redrawing face anchors with Qwen"
        if cycle:
            label = f"Qwenで代表画像{cycle}枚目を描き直し / Redrawing face anchor {cycle}"
    elif kind == "SamplerCustomAdvanced":
        label = SAMPLING[mode]
    else:
        label = NODE_LABELS.get(kind) or ("ComfyUI · " + kind if kind else "ComfyUIで実行中 / Running in ComfyUI")
    if maximum > 0 and 0 <= value <= maximum and (maximum != 1 or value != 0):
        return f"{label} · {value:g}/{maximum:g}"
    return label


def wait(server, ticket, graph, mode, report, *, check_cancel=None):
    repair = mode == "repair"
    efrlfn = mode == "upscale" and any(n.get("class_type") == "MVStudioEfRLFN4" for n in graph.values())
    poll_seconds = .3 if efrlfn else 2
    deadline = time.monotonic() + (2 if repair else 12) * 3600
    poll_nodes = True
    previous = None
    missing = 0
    unavailable_since = None
    while time.monotonic() < deadline:
        if check_cancel:
            check_cancel()
        checked_at = time.monotonic()
        history_error = None
        try:
            record = comfy.history(server, ticket)
            if record:
                return record
        except (RuntimeError, ValueError) as exc:
            history_error = exc
        try:
            stage = comfy.queue_stage(server, ticket)
        except (RuntimeError, ValueError):
            stage = "unknown"  # An unavailable queue probe does not invalidate a submitted job.
        missing = missing + 1 if stage is None and history_error is None else 0
        if missing * poll_seconds > 40:
            raise RuntimeError("ComfyUIのキューと履歴にジョブが見つかりません / ComfyUI job disappeared: " + ticket)
        if stage == "unknown" or (history_error is not None and stage is None):
            if unavailable_since is None:
                unavailable_since = checked_at
            if time.monotonic() - unavailable_since >= 120:
                raise RuntimeError("ComfyUIの実行状態を確認できません / Could not verify ComfyUI job: " + ticket) from history_error
        else:
            unavailable_since = None
        live = diagnostics.record("live_node", ticket)
        if not live and poll_nodes and stage == "running":
            try:
                data = json.loads(comfy.request(server, "/mv-studio/live-progress/" + quote(ticket, safe=""), timeout=2))
                if isinstance(data, dict) and isinstance(data.get("node"), str):
                    value, maximum = data.get("value"), data.get("max")
                    if isinstance(value, (int, float)) and isinstance(maximum, (int, float)):
                        live = (data["node"], value, maximum, None)
            except (RuntimeError, ValueError):
                poll_nodes = False  # Older node packages do not provide the optional HTTP endpoint.
        if live:
            label = node_label(graph, mode, live)
        elif stage == "waiting":
            label = "ComfyUIで順番待ち / Queued in ComfyUI"
        elif stage == "running":
            if mode == "upscale":
                label = NODE_LABELS["MVStudioEfRLFN4" if efrlfn else "KandinskyVideoSRUpscale"]
            else:
                label = "ComfyUIで顔補修中 / Running face repair in ComfyUI" if repair else "ComfyUIで動画を生成中 / Generating video in ComfyUI"
        else:
            label = "ComfyUIの結果を確認中 / Checking ComfyUI for the result"
        if label != previous:
            report(label)
            previous = label
        time.sleep(poll_seconds)
    raise RuntimeError("ComfyUI timeout: " + ticket)
