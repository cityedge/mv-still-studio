# MV Studio Face Fix for ComfyUI

動画中の主な顔を自動追跡し、代表フレームを画像モデルで描き直して、動画モデルで前後の動きになじませるためのノードです。付属例は Qwen Image 2.1 と LTX 2.5 を使用します。

## 導入

Studioから使う場合は、配布ルートの `Install_Face_Repair.cmd` を起動し、動画生成先のComfyUIフォルダーを指定してください。手順1・2を自動で行います。手順3・4の環境を確認してComfyUIを再起動すると、Studioの完成候補の「顔を補修」から使用できます。

1. `mv_studio_face_fix` フォルダーを `ComfyUI/custom_nodes/` に置きます。
2. 同フォルダーで `python setup_detector.py` を実行します。Python標準ライブラリでOpenCV用の検出モデル・定義ファイルを取得し、SHA-256を検証します。既存のPythonパッケージは変更しません。
3. ComfyUIの環境でOpenCVの `cv2` を使用できることを確認します。未導入の場合はComfyUIのPython環境に `opencv-python` を導入します。検出にはOpenCV DNNのResNet SSD、またはYuNetを使用します。
4. 付属ワークフローには、Qwen Image 2.1に対応したComfyUI、[ComfyUI-LTXVideo](https://github.com/Lightricks/ComfyUI-LTXVideo) の `LTXVLoopingSampler`、[VideoHelperSuite](https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite) とFFmpegを使用します。ComfyUIを再起動してください。

### 付属例で選択しているモデル

| ComfyUI内の配置先 | ファイル |
|---|---|
| `models/diffusion_models/` | `qwen_image_2.1_int8_convrot.safetensors` |
| `models/text_encoders/` | `qwen3vl_8b_w4a8.safetensors` |
| `models/vae/` | `qwen_image_2.1_vae_bf16.safetensors` |
| `models/diffusion_models/` | `ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors` |
| `models/text_encoders/` | `gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors` |
| `models/vae/` | `ltx-2.5-video-vae-conv-bf16.safetensors` |

## 使い方

ComfyUIで `example_workflows/Qwen-LTX25-Face-Repair.json` を開き、`VHS_LoadVideo` でクリップを選び、実行します。`TextEncodeQwenImage21` の文で表情・目線・口の開き方や照明を指定できます。完成動画はComfyUIの `output/MVStudio/` に保存されます。API用の同じ配線は `workflow_api.json` です。

- **Prepare Tracked Faces** が主な顔を各フレームから512×512に切り出します。元フレームへの貼り戻し座標、前後の余分なフレーム、LTXに渡す画像の位置も計算します。顔が複数ある映像では一人を追跡します。初期検出は信頼度、続くフレームは前の位置との重なり・距離・信頼度で対象を選びます。
- 例では16フレーム間隔を目安に代表画像を選び、Qwenで1枚ずつ顔全体を描き直します。選んだ枚数を使って順番どおりにまとめ、元の顔動画と一緒にLTXへ渡します。顔動画はワークフロー内の画像列として渡します。
- **Composite Repaired Faces** が余分なフレームを除いて元の位置に色合わせ・合成します。追跡が短時間途切れたときは補修を弱め、追跡を失った部分は元映像を使用します。入力音声はVHSの最終出力に接続されています。

## 動作確認

「赤を結ぶ日」C012（896×512、24 fps、139フレーム）を使用。カスタムノードをこのパッケージ・ComfyUI-LTXVideo・VideoHelperSuiteの3つに限定したComfyUIで、元動画から最終合成まで実行しました。代表フレーム10枚とQwenで新たに補修した10枚は、同一設定で行った従来テストの各画像とRGB画素が一致しました。完成動画は139フレームで、元映像と同じ表示時刻です。

## 出典とライセンス

追跡、切り出し、ガイド位置の調整、合成は [VRGDG_CustomNodePackのFace Fix](https://github.com/vrgamegirl19/VRGDG_CustomNodePack/tree/b00d2f64268a9aba6ec39d1fc4efce302df3b3c8/optional_nodes/face_fix) から抽出・改変しました。独立したノード名、作業ファイルを介さない画像列の受け渡し、個別の検出器セットアップを追加しています。この単独パッケージのコードは [Apache License 2.0](LICENSE) です。検出器はセットアップ時に取得し、生成モデルは利用者のComfyUIに設定されたものを使用します。
