# Third-party notices / 第三者表示

## Best Face ID · optional ComfyUI nodes (GPL-3.0)

The independent `mv_studio_best_face_id` add-on includes source from
[alisson-anjos/ComfyUI-BFSNodes](https://github.com/alisson-anjos/ComfyUI-BFSNodes/tree/4ea441825732e0c3966d594db8220cfdd4daa8bc).
On 2026-12-12 we separated the identity nodes, removed unused ArcFace/projector helpers,
changed registration and added face cropping. The complete add-on source is provided under
[GPL-3.0](src/MV_Still_Studio/comfy_nodes/mv_studio_best_face_id/LICENSE) with the upstream NOTICE.
The Studio MIT license does not cover this add-on. Model weights are separate downloads.

この単独ノードはGPL-3.0です。Studio本体はComfyUIのAPI経由で利用します。
LoRAは[作者の配布ページ](https://huggingface.co/Alissonerdx/LTX-Best-Face-ID)から別途取得してください。
商用利用の条件は作者にご確認ください。ArcFace ProjectorやInsightFaceを使用しません。

## VRGameDevGirl AI Video Builder

Upstream copyright notice for VRGameDevGirl AI Video Builder

Copyright (c) 2026 Jean Thompson (VRGameDevGirl). All rights reserved.

Studioの `src/MV_Still_Studio/workflow_ltx_i2v.json` は、BuilderのLTXワークフローから音声・映像の条件付け、サンプリング、第2パスへの接続を一部引き継いでいます。Studioでは1シーンごとに素材を渡す形に整理し、読み込み、区間の切り出し、出力を変更しました。[参照したワークフロー](https://github.com/vrgamegirl19/comfyui-vrgamedevgirl/blob/12adc26554a17976d9233473816ebe42e5bed892/Workflows/UsedForUIDoNotTouch/Singlei2vForUI_API.json)

The LTX template carries forward some of Builder's audio/video conditioning, sampling and second-pass connections. Studio runs one scene at a time and adapts the media inputs, loaders, trimming and output. MV Still Studio is an independent application.

参照版に付属するライセンス原文を同梱しています。第1節は許諾者が権利を持つか許諾権限を有する対象コード・文書の範囲を定め、第4節は、著作権で保護されないアイデアや独立した実装を制限の対象外としています。[同梱した原文](LICENSES/VRGameDevGirl-1.0.txt)

The enclosed VRGameDevGirl Community and Commercial License v1.0 documents the terms of the referenced Builder revision. Section 1 defines the covered code and documentation. Section 4 expressly leaves independent implementations and uncopyrightable ideas outside its restrictions. [Upstream license](https://github.com/vrgamegirl19/comfyui-vrgamedevgirl/blob/12adc26554a17976d9233473816ebe42e5bed892/LICENSE)

## MV Studio Face Fix

`src/MV_Still_Studio/comfy_nodes/mv_studio_face_fix/` は VRGDG_CustomNodePack の顔追跡・切り出し・合成を抽出し、独立したノード登録、メモリ内での画像の受け渡し、検出器の個別セットアップを加えたものです。Apache License 2.0 原文と変更の説明を、配布ZIPとインストール先に含めます。[元のFace Fix](https://github.com/vrgamegirl19/VRGDG_CustomNodePack/tree/b00d2f64268a9aba6ec39d1fc4efce302df3b3c8/optional_nodes/face_fix) · [同梱ライセンス](src/MV_Still_Studio/comfy_nodes/mv_studio_face_fix/LICENSE)

## Separately installed components / 別途導入するもの

The source tree includes Studio's own ComfyUI integration nodes and an optional downloader for Real-ESRGAN. Users obtain ComfyUI, third-party nodes, model weights, FFmpeg and the Real-ESRGAN executable separately. Each retains its own terms.

The optional mv_studio_efrlfn node includes inference code adapted from [EfRLFN](https://github.com/EvgeneyBogatyrev/EfRLFN), Copyright (c) 2026 MSU Graphics & Media Lab. Its MIT notice is included in `src/MV_Still_Studio/comfy_nodes/mv_studio_efrlfn/LICENSE`. The 4× checkpoint is obtained separately.

Kandinsky Video SR高速版を使用する場合は、ComfyUI側に追加ノード、モデル、Tritonを別途導入します。それぞれの配布元で利用条件を確認できます。[Kandinsky Video SR](https://github.com/kandinskylab/kandinsky-video-sr) · [ComfyUI-KandinskySR](https://github.com/PedroMarinhoDev/ComfyUI-KandinskySR) · [モデル](https://huggingface.co/PedroMarinhoDev/Kandinsky-SR-ComfyUI) · [Triton for Windows](https://github.com/triton-lang/triton-windows)

ボーカル分離を導入すると、専用のPython環境にDemucs、CPU版PyTorch／TorchAudioとhtdemucsの学習済み重みを取得します。顔補修ではComfyUI側でOpenCV、セットアップ時に取得する顔検出器、Qwen Image 2.1、LTX 2.5、ComfyUI-LTXVideoとVideoHelperSuiteを使用します。[Demucs](https://github.com/adefossez/demucs) · [ComfyUI-LTXVideo](https://github.com/Lightricks/ComfyUI-LTXVideo)
