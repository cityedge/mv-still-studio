# Third-party notices / 第三者表示

## VRGameDevGirl AI Video Builder

Upstream copyright notice for VRGameDevGirl AI Video Builder

Copyright (c) 2026 Jean Thompson (VRGameDevGirl). All rights reserved.

Studioの `src/MV_Still_Studio/workflow_ltx_i2v.json` は、BuilderのLTXワークフローから音声・映像の条件付け、サンプリング、第2パスへの接続を一部引き継いでいます。Studioでは1シーンごとに素材を渡す形に整理し、読み込み、区間の切り出し、出力を変更しました。[参照したワークフロー](https://github.com/vrgamegirl19/comfyui-vrgamedevgirl/blob/12adc26554a17976d9233473816ebe42e5bed892/Workflows/UsedForUIDoNotTouch/Singlei2vForUI_API.json)

The LTX template carries forward some of Builder's audio/video conditioning, sampling and second-pass connections. Studio runs one scene at a time and adapts the media inputs, loaders, trimming and output. MV Still Studio is an independent application.

参照版に付属するライセンス原文を同梱しています。第1節は許諾者が権利を持つか許諾権限を有する対象コード・文書の範囲を定め、第4節は、著作権で保護されないアイデアや独立した実装を制限の対象外としています。[同梱した原文](LICENSES/VRGameDevGirl-1.0.txt)

The enclosed VRGameDevGirl Community and Commercial License v1.0 documents the terms of the referenced Builder revision. Section 1 defines the covered code and documentation. Section 4 expressly leaves independent implementations and uncopyrightable ideas outside its restrictions. [Upstream license](https://github.com/vrgamegirl19/comfyui-vrgamedevgirl/blob/12adc26554a17976d9233473816ebe42e5bed892/LICENSE)

## Separately installed components / 別途導入するもの

The source tree includes Studio's own ComfyUI integration nodes and an optional downloader for Real-ESRGAN. Users obtain ComfyUI, third-party nodes, model weights, FFmpeg and the Real-ESRGAN executable separately. Each retains its own terms.
