# MV Still Studio モデル・機能別の配置一覧

このMarkdownを生成AIに添付して、次のように依頼できます。

> この資料を見て、私の環境でMV Still Studioを使えるようにガイドしてください。最初に、希望する構成（最小構成・標準・任意で足すもの）、ComfyUIの導入方式と起動中のURL、モデルの共有先、GPUとVRAMを聞いてください。私が提示する「導入環境」の結果やフォルダーの一覧と照合し、選んだ機能に足りないファイルだけ、取得元・正確なファイル名・私のPCでの保存先を表にしてください。

対象はこの資料を同梱したWindows版MV Still Studioの標準ワークフロー。基準機はRTX 5060 Ti 16 GB。8〜12 GBでの完走は構成ごとに要確認です。

## 導入する構成を選ぶ

| 構成 | 対象 |
| --- | --- |
| 最小構成 | 別配布の制作スキル `plan-music-video-3.5.0.zip`、Studio用PythonとPillow、FFmpeg／ffprobe、同じPCのComfyUI、Qwen Image 2.1 INT8の3本、LTX 2.5 INT8の5本、VideoHelperSuiteとStudio用LTXノード。第2パスの仕上げまで含む |
| 標準 | 最小構成にMSR、顔補修、Demucs、Real-ESRGANとKandinsky高速版の両方を追加。最小構成の重みを共用 |
| 任意 | LTX 2.3、初代Qwen Image Lightning、Anima、HiDream、QwenのGGUF構成、詳細な生成診断 |

スキルはChatGPTまたはCodexに追加します。以下の配置先は、各モデルやツールを実行する環境を基準にしてください。[初めてのPCの環境構築](00-installation.md)

## 使いたい機能から選ぶ

| 用途 | 揃えるもの |
| --- | --- |
| 最初の1シーンを開始画像から指定解像度の動画まで作る | **Qwen Image 2.1 標準の3ファイル ＋ LTX 2.5 標準の5ファイル ＋ 動画共通の2つのノードパック ＋ FFmpeg／ffprobe** |
| 静止画だけを作る | 下記の静止画モデルから1系統。人物参照・編集の対応範囲はモデル別 |
| 外部で作った開始画像から動画を作る／T2Vで動画を作る | 使用するLTXの一式と動画共通のノード・ツール。静止画モデルの取得は任意 |
| 動画の人物を参照写真に合わせる | 2.5はMSR、2.3はBest Face IDの各LoRAとノードを追加 |
| 生成・取り込み済みの動画の顔を補修する | 動画の接続先にQwen Image 2.1、補修に使うLTX 2.3または2.5（映像）、単独の顔補修ノード・OpenCV、ComfyUI-LTXVideo、VideoHelperSuite。Studio側にFFmpeg／ffprobe |
| 歌唱シーン用に原曲のボーカルを分離する | Studio側の `Install_Demucs.cmd` でCPU版Demucsとhtdemucsを導入。分離済みWAVを含む作品ではそのまま使えます。 |
| 完成クリップ・完成MVを超解像する | Real-ESRGANをStudio側、EfRLFNまたはKandinsky高速版を既定のComfyUI側に導入。いずれもStudio側にFFmpeg／ffprobeが必要 |
| 外部で作った静止画・動画を取り込み、MVを書き出す | StudioとFFmpeg／ffprobe。生成モデルの取得は不要 |

**配置先の読み方**　表の `models/…` と `custom_nodes/…` は、生成に使うComfyUIのルートからの相対パスです。通常のソース版なら `main.py` のあるフォルダーが起点です。Desktop、portable、Stability Matrix、共有モデルフォルダーでは、対象インスタンスが使うモデルディレクトリを確認してください。たとえば `models/vae/` の行は、その環境がVAEとして登録しているフォルダーに対応します。すでに同じファイルが対象ローダーに表示されれば再取得を省けます。配布元の `split_files/` 等の階層をそのままコピーする必要はありません。

## 共通のプロンプトエンハンサー

「導入環境」で各モデルの「Prompt enhancer」を確認できます。生成先のComfyUIに標準ノード `TextGenerate`、`PreviewAny` が必要です。Anima・LTXの生成本体には、それぞれ通常のテキストエンコーダーも使います。

- Qwen Image 2.1、Anima、LTX 2.5は `models/text_encoders/qwen3vl_8b_w4a8.safetensors` と `CLIPLoader` を使います。Qwen Image 2.1標準構成と同じ接続先なら共用します。別の接続先で使う場合はそちらにも配置してください。
- LTX 2.3は動画生成先で同じQwen3-VLを優先します。未導入の場合は `DualCLIPLoader` でLTX 2.3標準の `models/text_encoders/gemma_3_12B_it_int8_convrot.safetensors` と `models/text_encoders/ltx-2.3_text_projection_bf16.safetensors` を共用でき、追加モデルは不要です。
- 画像付きでは `LoadImage` を使います。Gemma 3は `ResizeAndPadImage` で余白を補い、FLF2Vの2枚を `ImageStitch` で左右に並べて読みます。Qwen3-VLはFLF2Vで `ImageBatch` を使います。

## 静止画

### GPT Image 2.6（任意・オンライン）

- ローカルモデル、追加ノード、ComfyUI上の配置は不要。OpenAI Images APIで `gpt-image-2.6-flare`（high）または `gpt-image-2.6-sunburst`（medium / high / xhigh）を使用します。
- 利用者本人がStudioの「導入環境」からプロジェクト用APIキーを登録します。生成と編集の書き込み権限が必要です。設定支援時はキーの提示を求めないでください。

### Qwen Image 2.1　標準のINT8 ConvRot

テキストからの開始画像（T2I）と、画像を参照する編集（I2I）で次の3本を共用します。対応するComfyUIの標準ノード（`TextEncodeQwenImage21`、`QwenImage21Cache` 等）を使います。[Comfy-Orgの配布ファイル](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/tree/main)

| 役割 | ComfyUIルートからの配置先 |
| --- | --- |
| 拡散モデル | `models/diffusion_models/qwen_image_2.1_int8_convrot.safetensors` |
| テキスト・画像エンコーダー | `models/text_encoders/qwen3vl_8b_w4a8.safetensors` |
| VAE | `models/vae/qwen_image_2.1_vae_bf16.safetensors` |

### 初代Qwen Image　Lightning 4-step V2.0

StudioではT2I専用。標準はFP8本体に4-step V2.0のLoRAを適用する4ファイル構成です。ComfyUI標準ノードで動作します。[Comfy-Orgの初代Qwen Image](https://huggingface.co/Comfy-Org/Qwen-Image/tree/main/split_files) · [lightx2vのLightning LoRA](https://huggingface.co/lightx2v/Qwen-Image-Lightning/blob/main/Qwen-Image-Lightning-4steps-V2.0-bf16.safetensors)

| 役割 | ComfyUIルートからの配置先 |
| --- | --- |
| 初代の拡散モデル | `models/diffusion_models/qwen_image_fp8_e4m3fn.safetensors` |
| テキストエンコーダー | `models/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors` |
| VAE | `models/vae/qwen_image_vae.safetensors` |
| 4ステップ生成に必須のLoRA | `models/loras/Qwen-Image-Lightning-4steps-V2.0-bf16.safetensors` |

### QwenのGGUF構成を選ぶ場合

選んだ世代の**拡散モデル1本だけ**を下表のGGUFに置き換え、`ComfyUI-GGUF` を追加します。エンコーダーとVAE、および初代のLightning LoRAは元の構成を引き継ぎます。Studioの画像設定ワークフローでGGUF構成と実際のファイルを選びます。

| モデル | ComfyUIルートからの配置先（量子化の例） | 配布元 |
| --- | --- | --- |
| Qwen Image 2.1 | `models/diffusion_models/qwen_image_2.1-Q4_K.gguf` | [leejetの2.1 GGUF](https://huggingface.co/leejet/Qwen-Image-2.1-GGUF/blob/main/qwen_image_2.1-Q4_K.gguf) |
| 初代Qwen Image | `models/diffusion_models/qwen-image-Q4_K_M.gguf` | [city96の初代GGUF](https://huggingface.co/city96/Qwen-Image-gguf/blob/main/qwen-image-Q4_K_M.gguf) |

### Anima Base v1.0・参照アダプター・画風LoRA

直接生成はモデル本体・テキストエンコーダー・VAEを使います。人物参照は1枚で、選んだ方式の重みと対応する `ComfyUI-Anima-Ref-Adapter` が必要です。参照なしのシーンではモデル側に画風LoRAを1本適用できます。[Animaの分割配布](https://huggingface.co/circlestone-labs/Anima/tree/main/split_files) · [ElectronGirlのRef-Adapter重み](https://huggingface.co/ElectronGirl/anima-ref-adapter/tree/main)

| 役割 | ComfyUIルートからの配置先 |
| --- | --- |
| 拡散モデル | `models/diffusion_models/anima-base-v1.0.safetensors` |
| Qwen3 0.6Bテキストエンコーダー | `models/text_encoders/qwen_3_06b_base.safetensors` |
| VAE（初代Qwenと共用可） | `models/vae/qwen_image_vae.safetensors` |
| 人物参照アダプター v2・rank 64 | `models/loras/anima_ref_adapter_v2_r64.safetensors` |
| 人物参照 [SnapRef v2aの重み](https://huggingface.co/0ppxnhximxr/snapref-v2a) | `models/loras/snapref_v2a.safetensors` |
| 直接生成用の画風LoRA（任意） | `models/loras/` 配下。Studioで使用するファイルを選び、配布元指定のトリガーと強度を登録 |

### HiDream-O1 Image Full　FP8

T2I・参照I2Iの試用構成。Fullのチェックポイント1本に本体・テキスト処理・VAEが含まれます。HiDream-O1対応のComfyUI標準ノードを使います。[Comfy-OrgのHiDream-O1 Imageチェックポイント](https://huggingface.co/Comfy-Org/HiDream-O1-Image/tree/main/checkpoints)

| 役割 | ComfyUIルートからの配置先 |
| --- | --- |
| Fullチェックポイント一式 | `models/checkpoints/hidream_o1_image_fp8_scaled.safetensors` |

## 動画

LTXのバージョンごとに次の重みを揃えます。同じ版のI2VとT2Vは同じ重みを使います。**指定解像度で仕上げる最小構成には、第2パスの空間アップスケーラーも含まれます。** 完成動画に後から適用するReal-ESRGANは別の処理です。

### LTX 2.5　Distilled INT8 ConvRot

標準構成は次の5本と、下記「カスタムノード」の動画共通2パック。テキスト投影はこの版のGemmaファイルに含まれます。[LightricksのLTX 2.5配布ファイル](https://huggingface.co/Lightricks/LTX-2.5/tree/main)

| 役割 | ComfyUIルートからの配置先 |
| --- | --- |
| 拡散モデル | `models/diffusion_models/ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors` |
| 専用Gemma 4＋投影 | `models/text_encoders/gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors` |
| 映像VAE | `models/vae/ltx-2.5-video-vae-conv-bf16.safetensors` |
| 音声VAE | `models/vae/ltx-2.5-audio-vae-bf16.safetensors` |
| 第2パス・空間2倍 | `models/latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors` |

### LTX 2.3　Distilled 1.1 INT8 ConvRot

LTX 2.3の標準構成は次の6本と動画共通2パックです。拡散モデルを `UNETLoader`、Gemma 3とテキスト投影を `DualCLIPLoader`（ltxv）で読み込みます。どちらもComfyUI標準ノードです。Studio本体がバージョン2.3.0の場合は次節の旧GGUF構成が初期設定です。

| 役割 | ComfyUIルートからの配置先 | 配布元 |
| --- | --- | --- |
| 拡散モデル | `models/diffusion_models/ltx-2.3-22b-distilled-1.1_transformer_only_int8_convrot.safetensors` | [KijaiのDistilled 1.1 INT8 ConvRot](https://huggingface.co/Kijai/LTX2.3_comfy/blob/main/diffusion_models/ltx-2.3-22b-distilled-1.1_transformer_only_int8_convrot.safetensors) |
| Gemma 3 12B IT | `models/text_encoders/gemma_3_12B_it_int8_convrot.safetensors` | [Stick9190のGemma 3 INT8 ConvRot](https://huggingface.co/Stick9190/gemma-3-12b-it-int8-convrot) |
| テキスト投影 | `models/text_encoders/ltx-2.3_text_projection_bf16.safetensors` | [Kijaiの投影モデル](https://huggingface.co/Kijai/LTX2.3_comfy/tree/main/text_encoders) |
| 映像VAE | `models/vae/LTX23_video_vae_bf16.safetensors` | [KijaiのVAE](https://huggingface.co/Kijai/LTX2.3_comfy/tree/main/vae) |
| 音声VAE | `models/vae/LTX23_audio_vae_bf16.safetensors` | [KijaiのVAE](https://huggingface.co/Kijai/LTX2.3_comfy/tree/main/vae) |
| 第2パス・空間2倍 | `models/latent_upscale_models/ltx-2.3-spatial-upscaler-x2-1.1.safetensors` | [Lightricksの空間アップスケーラー](https://huggingface.co/Lightricks/LTX-2.3/blob/main/ltx-2.3-spatial-upscaler-x2-1.1.safetensors) |

### LTX 2.3　旧構成（カスタムワークフロー）

上表の先頭2本を次の2本に替え、`ComfyUI-GGUF` を追加します。投影・両VAE・アップスケーラーは共通です。「動画生成設定」でLTX 2.3の「旧構成 · GGUF + Sikaworld」を書き出し、ComfyUIでファイル名を選んで保存し、Studioで読み込んで適用します。指定したファイルだけを使います。旧作品での動作保証はありません。

| 役割 | ComfyUIルートからの配置先 | 配布元 |
| --- | --- | --- |
| 拡散モデル | `models/diffusion_models/ltx-2.3-22b-distilled-1.1-Q4_K_M.gguf` | [Unslothのdistilled-1.1 GGUF](https://huggingface.co/unsloth/LTX-2.3-GGUF/tree/main/distilled-1.1) |
| Gemma 3 12B Sikaworld版 | `models/text_encoders/gemma-3-12b-it-abliterated-sikaworld-high-fidelity-edition.safetensors` | [Sikaworld1990のLTX向けGemma](https://huggingface.co/Sikaworld1990/gemma-3-12b-it-abliterated-sikaworld-high-fidelity-edition-Ltx-2/tree/main) |

### LTX 2.3の動画の人物参照 Best Face ID（任意）

1. LTX 2.3が動くComfyUIで、OpenCVの `FaceDetectorYN` が利用できることを確認します。
2. Studio直下の **Install_Best_Face_ID.cmd** を実行し、動画用ComfyUIの `main.py` があるフォルダーを指定します。単独ノードが `custom_nodes/mv_studio_best_face_id/` に入り、顔検出器 `assets/face_detection_yunet_2023mar.onnx` が配置されます。顔補修の導入済みファイルも再利用でき、不足時はダウンロードしてハッシュを照合します。
3. [作者の配布ページ](https://huggingface.co/Alissonerdx/LTX-Best-Face-ID/tree/main)から通常の顔写真用LoRAを取得し、`models/loras/Best_FaceID_v1.0_LoRA.safetensors` に置きます。CharacterSheet版、ArcFace Projector、InsightFace、BFSNodes一式、顔補修のインストールは不要です。
4. ComfyUIを再起動し、Studioの「導入環境」で **LTX 2.3 · Best Face ID** を確認します。以前の試験ノードだけでは動きません。

単独ノードはGPL-3.0で配布します。LoRAは別配布です。商用利用条件は[作者の案内](https://huggingface.co/Alissonerdx/LTX-Best-Face-ID/discussions/20)と[LTX-2のライセンス](https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2)をご確認ください。StudioではこのLoRAの商用利用許諾を確認できていません。

### LTX 2.5の動画の人物参照 MSR（標準）

LTX 2.5一式に下記のLoRAとカスタムノード `ComfyUI-LTX2.5-MSR` を追加します。人物参照を有効にしたシーンと、MSR付きで保存した1パスを仕上げる場合に使います。人物の顔写真1枚は作品で用意し、Studioでシーンに指定します。[LiconStudioのMSR V2重み](https://huggingface.co/LiconStudio/LTX-2.5-Multiple-Subject-Reference/tree/main)

| 役割 | ComfyUIルートからの配置先 |
| --- | --- |
| MSR V2 LoRA | `models/loras/LTX-2.5-Licon-MSR-V2.safetensors` |

### 完成動画の顔補修（標準）

| 用途 | 配置先・導入方法 |
| --- | --- |
| 代表フレームを描き直す | 動画の接続先の `models/diffusion_models/qwen_image_2.1_int8_convrot.safetensors`、`models/text_encoders/qwen3vl_8b_w4a8.safetensors`、`models/vae/qwen_image_2.1_vae_bf16.safetensors` |
| 動画に戻す（LTX 2.5） | `models/diffusion_models/ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors`、`models/text_encoders/gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors`、`models/vae/ltx-2.5-video-vae-conv-bf16.safetensors` |
| 動画に戻す（LTX 2.3） | `models/diffusion_models/ltx-2.3-22b-distilled-1.1_transformer_only_int8_convrot.safetensors`、`models/text_encoders/gemma_3_12B_it_int8_convrot.safetensors`、`models/text_encoders/ltx-2.3_text_projection_bf16.safetensors`、`models/vae/LTX23_video_vae_bf16.safetensors` |
| 顔の追跡と合成 | `Install_Face_Repair.cmd` を実行し、動画生成用ComfyUIを指定します。`custom_nodes/mv_studio_face_fix/` に単独ノード、ライセンスとワークフローが入ります。ComfyUIのPythonでOpenCV（`cv2`）が必要です。未導入の場合はそのPythonに `opencv-python` を導入します。 |
| 検出器 | 初回セットアップで小型の検出器を取得し、SHA-256を照合します。`custom_nodes/mv_studio_face_fix/assets/` に `opencv_face_deploy.prototxt`、`opencv_face_res10_fp16.caffemodel`、`face_detection_yunet_2023mar.onnx` が入ります。 |

動画用のComfyUIにQwenの3ファイルと、補修に使うLTXの一方を用意します。標準モデルでは2.5なら計6ファイル、2.3なら計7ファイルです。実行時は作品の選択モデルに対応する設定を使用します。顔補修だけなら音声VAEと潜在アップスケーラーは不要です。参照画像はQwenが読み取るため、MSR LoRAの追加も不要です。Z-Image、Inpainting LoRA、VRGDGノード集も省略できます。

対象のComfyUIを再起動し、「導入環境」の **Qwen Image 2.1 + LTX 2.5 · Face repair** を開くと、接続先ごとに公開されているノード・モデルを確認できます。検出器3ファイルはインストーラーが照合します。検出器の読み込みに失敗した場合は、同じComfyUIを指定してインストーラーを再実行してください。

## カスタムノード（ComfyUI側）

ディレクトリ名は標準的な配置例です。Managerやパッケージ管理ツールで導入済みなら、右端のノード名が**使うComfyUI**で認識されているかを照合します。

| 必要な機能 | ノードパックの配置先 | 導入元・認識の目印 |
| --- | --- | --- |
| LTX動画共通・音声入力とMP4出力 | `custom_nodes/ComfyUI-VideoHelperSuite/` | [VideoHelperSuite](https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite) · `VHS_LoadAudio`、`VHS_VideoCombine` |
| LTX動画共通・1パス保存／再開と試運転 | `custom_nodes/mv_studio_next/` | Studio同梱。配布ルートの `Setup.cmd` または `Install_LTX_Nodes.cmd` で導入。目印は `MVStudioNextSaveAV`、`MVStudioNextLoadAV`、`MVStudioNextTrialVideo` |
| QwenのGGUF構成、LTX 2.3の旧GGUF構成 | `custom_nodes/ComfyUI-GGUF/` | [city96のComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF) · `UnetLoaderGGUF`、2.3の旧構成では `DualCLIPLoaderGGUF` も使用 |
| Animaの人物参照（Ref-Adapter / SnapRef） | `custom_nodes/ComfyUI-Anima-Ref-Adapter/` | [ArcAnimaのRef Adapter](https://github.com/ArcAnima/ComfyUI-Anima-Ref-Adapter) · `AnimaRefAdapter` |
| LTX 2.3のBest Face ID | `custom_nodes/mv_studio_best_face_id/` | Install_Best_Face_ID.cmd · `MVStudioFaceIDCrop`、`MVStudioBestFaceID` |
| LTX 2.5のMSR | `custom_nodes/ComfyUI-LTX2.5-MSR/` | [LiconStudioのMSRノード](https://github.com/liconstudio/ComfyUI-LTX2.5-MSR) · `ComfyUILTX25MSRICLoRALoader`、`ComfyUILTX25MSRMultiReferenceGuide` |
| 完成動画の顔補修 | `custom_nodes/mv_studio_face_fix/`、`custom_nodes/ComfyUI-LTXVideo/`、VideoHelperSuite | 同梱の `MVStudioFacePrepare`・`MVStudioFaceComposite`、[ComfyUI-LTXVideo](https://github.com/Lightricks/ComfyUI-LTXVideo) の `LTXVLoopingSampler`、VHSの動画入出力 |

## EfRLFN

高速な超解像やWQHD出力に使う任意機能です。シーンと単体動画で同じ構成を使います。

旧ノードでも中央クロップは使えます。黒帯を加える場合は手順2でノードを更新し、ComfyUIを再起動してください。モデルはそのまま使えます。

1. Studioの既定の接続先で、CUDA版PyTorchが動くNVIDIA GPUと、PATHから実行できる `ffmpeg`・`ffprobe` を用意します。Studio側でもFFmpegとffprobeが必要です。Tritonは不要です。
2. `Setup.cmd` 実行後、配布ルートの **`Install_EfRLFN.cmd`** を開きます。既定のComfyUIの `main.py` と `custom_nodes` があるフォルダーを指定します。同梱の `MVStudioEfRLFN4` ノードを `custom_nodes/mv_studio_efrlfn/` に配置します。Pythonパッケージの変更やモデルの自動取得は行いません。
3. [EfRLFNの配布元](https://github.com/EvgeneyBogatyrev/EfRLFN)の[4倍モデル](https://drive.google.com/file/d/1vJgrsz62IAMeS9i2ChDhQGO6UO1ZUXhr/view)を **`models/upscale_models/EfRLFN-4x-model.pt`** に置きます。MV Clip Generatorで同じファイルを取得済みなら再利用できます。2倍出力にもこの1本を使います。
4. ComfyUIを再起動し、Studioの「導入環境 → 使える機能を確認 → 任意の追加機能 → EfRLFN」で既定の接続先を確認します。ノード、重み、CUDA、FFmpeg・ffprobeが揃ったら短い動画で試します。重みが不足と表示された場合は、名前と保存場所に加え、ファイルが次のSHA-256と一致するか確認してください。

`56a43a1071c447083f236a91e145b909d1a33beaeb0fc6ddf9f1c88b71620e1c`

## Kandinsky Video SR 高速版（標準）

動画用の2ステップINT8 ConvRotモデルを使用します。Studioの「導入環境」で既定に指定したComfyUIへ導入します。確認に使用した構成はWindows、RTX 5060 Ti 16 GB、ComfyUI側Python 3.12、PyTorch 2.14.0+cu130、triton-windows 3.8.0.post29です。

1. ComfyUI Managerで「Kandinsky SR」を導入するか、ComfyUIの `custom_nodes` で `git clone https://github.com/PedroMarinhoDev/ComfyUI-KandinskySR` を実行します。[ノード配布元](https://github.com/PedroMarinhoDev/ComfyUI-KandinskySR)
2. 高速カーネルにはNVIDIA CUDA（SM80以上）とTritonが必要です。Windowsでは、ComfyUIを起動するPythonでTorchの版を確認し、対応するtriton-windowsを導入します。下記はテスト環境のPowerShell例です。ポータブル版では1行目を配布フォルダーの `python_embeded\python.exe` に置き換えてください。Torchの版が異なる場合は対応表に合わせてパッケージの版を選びます。[Triton for Windowsの対応表・導入手順](https://github.com/triton-lang/triton-windows)

   ```powershell
   $comfyPython = ".\venv\Scripts\python.exe"
   & $comfyPython -c "import torch; print(torch.__version__, torch.version.cuda)"
   & $comfyPython -m pip install "triton-windows==3.8.0.post29"
   & $comfyPython -c "import torch, triton, triton.language; print(triton.__version__, torch.cuda.get_device_capability())"
   ```

3. 次の4ファイル（合計約9.85 GB）をモデル配布ページの同名フォルダーから取得します。パスの起点はComfyUIです。ローダーでx2とx4の両ファイルを指定し、処理時に選んだ倍率の重みを読み込みます。[動画モデル配布元](https://huggingface.co/PedroMarinhoDev/Kandinsky-SR-ComfyUI/tree/main)

   | 役割 | 配置先 |
   | --- | --- |
   | 動画DiT、2ステップ INT8 | `models/diffusion_models/kandinsky-sr/kandinsky6_vsr_2.0_distilled2steps_int8_convrot.safetensors` |
   | 動画KVAE | `models/vae/kandinsky-sr/kandinsky_kvae_3d_2.0_t4s16_bf16.safetensors` |
   | 2倍・2.25倍用 | `models/latent_upscale_models/kandinsky-sr/kandinsky6_sr_latent_upscaler_x2_bf16.safetensors` |
   | 4倍用 | `models/latent_upscale_models/kandinsky-sr/kandinsky6_sr_latent_upscaler_x4_bf16.safetensors` |

4. ComfyUIを再起動してStudioの「導入環境 → 使える機能を確認」を押し、「任意の追加機能 → Kandinsky Video SR」を開きます。Tritonの自動確認を追加するには、Studio配布ルートの `Install_LTX_Nodes.cmd` で同じComfyUIのStudioノードを更新して再起動します。旧ノードの場合はTritonが「未確認」と表示され、上記コマンドで確認できます。短い動画を超解像すると実際のカーネル動作も確認できます。

## Studio側の超解像・ツール

### Demucsの歌唱ガイド（標準）

配置先は配布版Studioの `Start.cmd` があるフォルダーを基準にしています。

| 用途 | 導入内容 | ファイル・配置先 |
| --- | --- | --- |
| セパレーター | Demucs 4.0.1、CPU版PyTorch／TorchAudio 2.7.1、SoundFile | `Install_Demucs.cmd` が専用の `.demucs/Scripts/python.exe` とライブラリを用意 |
| ボーカル分離モデル | Hybrid Transformer Demucs（`htdemucs`） | `.demucs/model-cache/hub/checkpoints/955717e8-8726e21a.th`。インストーラーが取得 |
| WAVの整形 | FFmpeg | Studioから起動できる `ffmpeg` |
| 分離済みボーカル | 曲の先頭・長さを原曲に合わせた48 kHzステレオWAV | 作品内の `generated/stems/vocals-<SHA256>.wav` |

Windows 64-bit Python 3.10～3.12を使用します。StudioのPythonがこの範囲外なら、`Install_Demucs.cmd "使用するPythonのフルパス"` と指定できます。インストール時はネット接続が必要です。ComfyUI側へのモデル・ノードの追加は不要です。[Demucs](https://github.com/adefossez/demucs) · [PyTorchの公式配布](https://pytorch.org/get-started/previous-versions/)

### 音源処理・超解像・診断

| 機能 | 必要なもの | 配置先・導入方法 |
| --- | --- | --- |
| 動画生成・音源処理・MP4書き出し | `ffmpeg.exe` と `ffprobe.exe` | Studioを起動するWindowsのPATH上。ローカルLTX生成では同じPCのComfyUIからも使えるようにする。[FFmpeg配布案内](https://ffmpeg.org/download.html) |
| Real-ESRGANでの動画超解像（標準） | `realesrgan-ncnn-vulkan.exe` と下表の重み | 配布ルートにある `Install_RealESRGAN.cmd` で導入。既定のインストール先は**Studio配布ルート**から `src/MV_Still_Studio/tools/realesrgan-ncnn-vulkan/`。[Real-ESRGANのWindows版](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0) |
| 生成診断の詳細観測（任意） | `websocket-client` | `Install_Diagnostics.cmd` でStudioのPython環境に追加 |

以下の配置先だけは **Real-ESRGANの実行ファイルがあるフォルダー** を起点に読みます。別の場所に導入済みなら、Studioでその実行ファイルを指定できます。

| 超解像モデル | 用途・倍率 | 実行ファイルからの相対パス（各行2ファイル） |
| --- | --- | --- |
| realesr-animevideov3 | アニメ・2倍 | `models/realesr-animevideov3-x2.param`、`models/realesr-animevideov3-x2.bin` |
| realesr-animevideov3 | アニメ・3倍 | `models/realesr-animevideov3-x3.param`、`models/realesr-animevideov3-x3.bin` |
| realesr-animevideov3 | アニメ・4倍 | `models/realesr-animevideov3-x4.param`、`models/realesr-animevideov3-x4.bin` |
| realesrgan-x4plus | 実写・一般・4倍 | `models/realesrgan-x4plus.param`、`models/realesrgan-x4plus.bin` |

## 資料と手元の環境が異なるとき

- **配布先が変わった場合**は、配布者・モデル世代・ファイル名で探し、役割、形式、量子化、対応ローダーを照合します。別の重みを同名にリネームすると、環境チェックの表示だけが合っても生成に失敗することがあります。互換性を確認できた別ファイルを使う場合は、作品の設定ワークフローで実際の名前を選んでください。
- **インストールしたものが見えない場合**は、ComfyUIを再起動し、Studioホームの「導入環境」で実際のURLを再確認します。「未確認」は到達できず判断できない状態です。モデルと必要ノードは、同じ生成先で認識される必要があります。
- **既存作品を再開する場合**は「プロジェクト → 必要なモデル・機能」でシーンと保存済み1パスの要件を確認します。この資料は標準構成の一覧です。作品固有のLoRAや保存時の旧ローダーは、その作品の表示を優先してください。
