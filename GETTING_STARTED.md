# ZIPから最初の1シーンを作る

対象は **MV Still Studio 1.8.0**（Windows 64ビット向けのプロトタイプ版）です。以下は開始画像を作って動かすI2Vの試運転です。開始画像を使わずに試す場合は、同じカット表・MV用SRT・音源を読み込んだ後、シーンで「T2V」を選べます。T2Vだけを使う場合のモデルはLTX一式です。[T2Vの操作](docs/user-manual/04-video.md) · [開発・検証環境](docs/user-manual/02-environment.md)

同梱のカット表を使って朝の窓辺をQwen Image 2.1で描き、カーテンが揺れる4秒の動画をLTX 2.5で作ります。第1パスで動きを確認し、第2パスで768×384に仕上げ、音声付きの本番MP4を保存します。RTX 5060 Ti 16GBを基準にしています。

自分の曲で始める場合は、Studio本体と同じリリースの **Assets → plan-music-video.zip** も入手してください。ChatGPT・Codexそれぞれの追加手順と、最初に曲を渡す依頼例があります。[自分の曲で最初のMVを作る](docs/user-manual/quick-guide.md)

## 1. Studioを起動する

1. 本体ZIPを右クリックして「すべて展開」し、書き込み可能な場所に置きます。`README.md`、`Setup.cmd`、`Start.cmd` が並ぶフォルダーが配布ルートです。
2. Windows用の64ビット版Python 3.10以上を用意します。Studioのファイル選択に使うTcl/Tkと、pip、venvを含む通常のPythonを使用します。開発には3.10.6、公開用ZIPのセットアップから本番出力までの試験には3.12.10を使用しました。[Python公式のWindows配布](https://www.python.org/downloads/windows/)
3. 配布ルートで **`Setup.cmd`** を実行します。ここにStudio専用の `.venv` を作り、Pillowをインストールします。初回はパッケージを取得できるネットワーク接続が必要です。

   - **LTXで動画を作る場合**は、`Install the Studio LTX video nodes into ComfyUI? [Y/n]` で **Enter** を押します。使うComfyUIの `main.py` と `custom_nodes` があるフォルダーを入力してEnterを押してください。たとえば `C:\ComfyUI\main.py` があれば、入力するのは `C:\ComfyUI` です。
   - **後で導入する場合**は **n または N を入力してEnter** を押します。後から `Start.cmd` と同じ場所の `Install_LTX_Nodes.cmd` で導入できます。

   `Studio is ready` と表示されたらキーを押して閉じます。
4. **`Start.cmd`** を開きます。ブラウザに「最近使ったプロジェクト」が表示されます。次回からはこのファイルだけで起動できます。ブラウザが自動で開かない場合は `http://127.0.0.1:8196` を開きます。終了は画面右上の「Studioを終了」です。
5. 動画にはWindows側から実行できる **ffmpeg と ffprobe** が必要です。Windows用ビルドの両方のexeが入った `bin` フォルダーをユーザーのPATHに追加します。新しく開いたPowerShellで次の2行が両方ともバージョンを返したら、StudioとComfyUIも起動し直します。[FFmpeg公式のダウンロード案内](https://ffmpeg.org/download.html)

```powershell
ffmpeg -version
ffprobe -version
```

## 2. 最小構成をComfyUIに入れる

生成AIと一緒に環境を整える場合は、[モデル・機能別の配置一覧（Markdown）](docs/user-manual/MODEL_INVENTORY.md)を添付し、冒頭の依頼文を使ってください。任意モデルや共有フォルダーを使うときも同じ一覧を使えます。

この例では、Studioと**同じWindows PC**で動くComfyUIを1つ使います。Studioは画像をアップロードし、動画用の区間音声と再開用の潜在データは作品内のファイルパスで受け渡します。

### モデル

**最小構成は次の8ファイルすべて**です。開始画像用に3本、動画用に第2パスの仕上げモデルを含む5本を用意します。表のフォルダーは**実際に起動するComfyUIの** `models/` からの相対パスです。表の名前で各フォルダーの直下に置けば、Studioの標準設定を使えます。LTXは配布ページでログインと利用条件への同意を求められる場合があります。[Qwen Image 2.1 配布元](https://huggingface.co/Comfy-Org/Qwen-Image-2.1) · [LTX 2.5 配布元](https://huggingface.co/Lightricks/LTX-2.5) · [LTX公式のComfyUI構成](https://docs.ltx.io/open-source-model/integration-tools/comfy-ui)

| 使う場面 | フォルダー | ダウンロードするファイル |
| --- | --- | --- |
| Qwen 2.1 開始画像 | `diffusion_models/` | [qwen_image_2.1_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/blob/main/diffusion_models/qwen_image_2.1_int8_convrot.safetensors) |
| 同上 | `text_encoders/` | [qwen3vl_8b_w4a8.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/blob/main/text_encoders/qwen3vl_8b_w4a8.safetensors) |
| 同上 | `vae/` | [qwen_image_2.1_vae_bf16.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/blob/main/vae/qwen_image_2.1_vae_bf16.safetensors) |
| LTX 2.5 動画・1パス | `diffusion_models/` | [ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors](https://huggingface.co/Lightricks/LTX-2.5/blob/main/diffusion_models/ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors) |
| 同上 | `text_encoders/` | [gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors](https://huggingface.co/Lightricks/LTX-2.5/blob/main/text_encoders/gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors) |
| 同上 | `vae/` | [ltx-2.5-video-vae-conv-bf16.safetensors](https://huggingface.co/Lightricks/LTX-2.5/blob/main/vae/ltx-2.5-video-vae-conv-bf16.safetensors) |
| 同上 | `vae/` | [ltx-2.5-audio-vae-bf16.safetensors](https://huggingface.co/Lightricks/LTX-2.5/blob/main/vae/ltx-2.5-audio-vae-bf16.safetensors) |
| LTX 2.5 動画・第2パスの仕上げ（必須） | `latent_upscale_models/` | [ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors](https://huggingface.co/Lightricks/LTX-2.5/blob/main/latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors) |

### カスタムノード

- **Qwen Image 2.1** は対応版ComfyUIの標準ノードを使います。`QwenImage21Cache` と `TextEncodeQwenImage21` が使える版を用意してください。上の3ファイルでテキストからの画像生成と画像参照の両方に対応します。
- **動画の読み書き**には、対象ComfyUIのManagerで `ComfyUI-VideoHelperSuite` を検索してインストールします。手動導入の場合は配布元の手順に沿い、ノード側の依存をそのComfyUIのPythonへ入れます。[VideoHelperSuite](https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite) · [ComfyUI公式の導入手順](https://docs.comfy.org/installation/install_custom_node)
- **1パス保存と再開**には、`Setup.cmd` で導入したStudioノードを使います。`custom_nodes/mv_studio_next/` に保存、読み込み、お試し入力の3ノードが入ります。初回にスキップした場合や導入先を指定し直す場合は、配布ルートの **`Install_LTX_Nodes.cmd`** を実行します。モデルとノードを配置したら、そのComfyUIを再起動してください。

## 3. 接続先と導入状況を確認する

1. ブラウザでComfyUIを開き、そのURLを控えます。Studioの画面は既定で8196を使い、ComfyUIの初期確認先は `http://127.0.0.1:8188` の1件です。別のポートでComfyUIを起動した場合は、「確認するComfyUIの接続先」に**自分のComfyUIが開くURL**を入力します。
2. Studioのホームで「導入環境 → 使える機能を確認」を開き、確認する接続先にそのURLを入力して再確認します。**Qwen Image 2.1のT2I／I2I、LTX 2.5の「1パス生成」と「2パス・保存から再開」の両方、ローカルのFFmpeg／ffprobe** が利用可能か確認してください。不足行を開くと、該当ノード・モデルの名前と配置先が分かります。
3. 使うURLの「確認時に稼働中」の横で **「既定の接続先に指定」** を押します。「既定の接続先」と表示されていれば設定済みです。画像・動画ともこのPCの既定を使います。特定の画像モデルや動画だけ別のComfyUIを使う場合は、その生成設定に個別のURLを保存します。

## 4. 4秒の素材を読み込む

1. 配布ルートのフォルダー内でPowerShellを開き、次のコマンドで小さな確認音を作ります。`quickstart` にあるカット表とMV用SRTに合わせた4秒のWAVです。

   ```powershell
   ffmpeg -n -f lavfi -i "sine=frequency=440:duration=4" -af "volume=0.2" -ar 48000 -ac 2 ".\quickstart\test.wav"
   ```

2. ホームで **「＋ 新規プロジェクト」**。作品名を入力し、ZIPの展開先とは別の、書き込み可能な空フォルダーを指定して作成します。
3. **「素材 → プロンプトを読み込む」** から [quickstart/cuts.csv](quickstart/cuts.csv) を読み込みます。シーンボードに `C001` が1行出ます。
4. **「素材 → 原曲・SRT・画像セット → MV用SRTファイルを選ぶ」** から [quickstart/mv.srt](quickstart/mv.srt) を選びます。対応確認が出たら `0:00–0:04` が `C001` に割り当たっていることを確認して適用します。同じ画面の **「原曲を選ぶ」** で `quickstart/test.wav` を登録します。
5. カット表の横長指定により、開始画像は1024×576、動画は896×512になります。この試運転では **「生成設定 → 動画生成設定」** でLTX 2.5、本番サイズ768×384、24 fpsを選び、「保存」を押します。画像・動画のComfyUI URL欄は空欄で既定の接続先を使います。開始画像の寸法は「生成設定 → 画像生成設定」で変更できます。

**自分の曲で始める場合**は、別配布の `plan-music-video` スキルに音源・歌詞・元の歌詞SRTと曲の長さを渡し、「Qwen Image 2.1、LTX 2.5で制作。開始画像と仮の動画プロンプトを含めて」と伝えます。戻ってきたセットを展開し、上の3、4で **その作品の `cuts.csv` → 同じセットのMV用SRT → 実際の原曲** の順に登録します。画像参照を使うシーンは「素材 → 参照画像」で登録し、シーンの「画像の文・参照」で割り当てます。試運転のC001は参照なしで描けます。

スキルで決めた横長・縦長・正方形は、初回の `cuts.csv` を通して開始画像・動画・超解像の向きに反映されます。たとえば正方形なら開始画像768×768、動画640×640、超解像1440×1440から始まり、超解像は960×960にも変更できます。開始画像には27種類のプリセットとカスタム入力があります。

## 5. 静止画を1枚作り、その画像を動画にする

1. シーンボードを **「静止画」** にします。`C001` のみチェックし、候補数を1枚にして **「選択シーンを生成」** を押します。窓辺の画像候補が表示されたら「採用」を押します。
2. `C001` の画像候補の **「この画像で1パス生成」** を押します。予約が通ると「動画」タブに移ります。第1パスの候補を開き、カーテンの動きを確認します。この時点では指定した幅・高さの半分（384×192）です。
3. その候補の **「この1パスを仕上げる」** を押します。Studioが保存した第1パスの潜在データを使って、第2パスを実行します。**「2パス完成」の動画候補**を開き、指定解像度（この例では768×384）、約4秒の映像、確認音を確かめて「採用」すれば、最初のシーンは完成です。作品フォルダーの `generated/images/` に開始画像のPNG、`generated/clips/` に各パスのMP4があります。

この試運転素材で確認した第2パスのクリップは768×384、24 fps、96フレーム（4.00秒）、音声はAACでした。

## 6. 本番MP4を保存する

1. 「書き出し → 動画・WAVを書き出す」を開きます。「元の採用動画」と「無劣化結合（形式不一致なら停止）」を選び、「本番MP4を書き出す」を押します。
2. 「本番MP4 · 完了」の「再生」で4秒の映像と確認音を確かめます。「保存先を開く」で作品内の `exports/final/` を開けます。途中の候補やプレビュー動画とは別に、ここに作品として渡せるMP4が保存されます。

## 任意機能を足すとき

顔補修とボーカル分離は個別に導入できます。通常のLTX動画生成はどちらも省略できます。下記のインストーラーは `Start.cmd` と同じフォルダーにあります。

| 使いたい機能 | 追加するもの |
| --- | --- |
| 歌唱ガイドに分離ボーカルを使う | `Install_Demucs.cmd` を実行します。Studio専用のCPU環境とhtdemucsの重みを用意した後、「ツール → 原曲のボーカル分離」で曲全体を処理し、必要なシーンの「LTX → 歌唱ガイド音源」で選びます。 |
| 完成動画の顔を補修する | `Install_Face_Repair.cmd` を実行し、動画生成用ComfyUIのフォルダーを指定します。単独ノードと検出器の導入後、同じComfyUIにQwen Image 2.1、LTX 2.5、OpenCV、VideoHelperSuite、ComfyUI-LTXVideoを用意して再起動します。[モデル配置一覧](docs/user-manual/MODEL_INVENTORY.md) |
| LTX 2.5で動画の人物を参照 | `ComfyUI-LTX2.5-MSR` と `models/loras/LTX-2.5-Licon-MSR-V2.safetensors`。使用するシーンの人物参照を有効にして参照画像を設定します。[ノード](https://github.com/liconstudio/ComfyUI-LTX2.5-MSR) · [LoRA](https://huggingface.co/LiconStudio/LTX-2.5-Multiple-Subject-Reference) |
| LTX 2.3を選ぶ | 2.3専用の本体、テキストエンコーダーとprojection、映像・音声VAE、仕上げ用latent upscaler。Studioの標準2.3構成はGGUFローダーを使います。正確な選択名はホームの2.3の行を開いて確認できます。[モデル](https://huggingface.co/Lightricks/LTX-2.3) · [ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF) |
| 初代Qwen Imageで静止画を作る | 下表のFP8本体・テキストエンコーダー・VAE・Lightning 4-step V2.0 LoRAの4点。ComfyUI標準ノードでT2Iを実行します。 |
| Qwenの拡散モデルだけをGGUFで使う | [ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF)と、選んだ世代の拡散モデルを追加します。初代なら `qwen-image-Q4_K_M.gguf` などを選び、下表のテキストエンコーダー、VAE、LoRAを使います。2.1には2.1用の重みを選びます。[初代QwenのGGUF](https://huggingface.co/city96/Qwen-Image-gguf/tree/main) |
| Anima・HiDream-O1で静止画を作る | Animaの標準構成はBase、Qwen3 0.6B、VAE、Ref Adapter v2と専用ノード。HiDream-O1 Fullは専用チェックポイントを使う試用構成です。必要ファイルは「導入環境」の各モデル行に表示されます。[Anima](https://huggingface.co/circlestone-labs/Anima) · [Anima参照ノード](https://github.com/ArcAnima/ComfyUI-Anima-Ref-Adapter) |
| 完成クリップの超解像 | `Setup.cmd` の実行後、同じフォルダーの **`Install_RealESRGAN.cmd`** を開きます。Real-ESRGANのVulkan実行ツールと重みを使う、動画生成後の処理です。 |
| Kandinsky高速版による超解像（任意） | 既定のComfyUIにComfyUI-KandinskySR、Triton、動画用モデル4個を導入します。Real-ESRGANとは個別に導入できます。[導入手順・配置先](docs/user-manual/MODEL_INVENTORY.md) |
| 生成のノード・ステップ時間を見る | `Setup.cmd` を済ませ、同じフォルダーの **Install_Diagnostics.cmd** を実行します。Studio用Pythonに `websocket-client` が入ります。Studioを再起動し、「ツール → 生成診断」で「導入済み」を確認してから生成してください。過去の記録はそのままです。 |

顔補修のインストーラーが用意するのは単独ノードと検出器3ファイルです。動画用ComfyUIにQwenとLTXの計6モデルを配置し、OpenCVはそのComfyUIのPythonに導入します。導入環境の顔補修行を展開すると、同じサーバーで認識できたモデルと不足項目を確認できます。[顔補修用のファイル名と配置先](docs/user-manual/MODEL_INVENTORY.md#完成動画の顔補修任意)

### 初代Qwen Image · Lightning 4-step V2.0 の標準構成

「導入環境」で初代のFP8行が「利用可能な構成」と表示されたら、この構成で開始画像を生成できます。初期値は4ステップ、CFG 1、LoRA強度1です。[ComfyUIのQwen-Image導入例](https://docs.comfy.org/tutorials/image/qwen/qwen-image) · [Lightning LoRA配布元](https://huggingface.co/lightx2v/Qwen-Image-Lightning)

| 配置先（ComfyUI内） | ファイル |
| --- | --- |
| `models/diffusion_models/` | `qwen_image_fp8_e4m3fn.safetensors` |
| `models/text_encoders/` | `qwen_2.5_vl_7b_fp8_scaled.safetensors` |
| `models/vae/` | `qwen_image_vae.safetensors` |
| `models/loras/` | `Qwen-Image-Lightning-4steps-V2.0-bf16.safetensors` |

## 途中で止まったとき

| 表示・症状 | 確認する場所 |
| --- | --- |
| `py` が見つからない・Pythonを指定したい | PowerShellで `.\Setup.cmd "C:\実際の場所\python.exe"` としてWindows用Pythonを指定します。既存の有効な `.venv` は再利用します。壊れた環境や別のPythonで作った環境を切り替えるときはStudioを終了し、展開先の `.venv` を別名で退避してから再実行します。 |
| pipで止まる・Pillowが見つからない | パッケージ取得時のエラーとネットワーク設定を確認し、同じフォルダーで `Setup.cmd` を再実行します。 |
| `LTX node installation did not finish` と出る | StudioのPython環境は準備済みです。配布ルートの `Install_LTX_Nodes.cmd` を開き、書き込み可能で `main.py` と `custom_nodes` のあるComfyUIフォルダーを指定してください。導入後はそのComfyUIを再起動します。 |
| 導入環境が「未確認」、または作品だけ生成に失敗 | ComfyUIのURLをブラウザで開き、既定の接続先と画像・動画の個別指定を確認します。「プロジェクト → 必要なモデル・機能」で、その作品が実際に使う構成を照合できます。 |
| モデルやノードの名前が不足一覧に出る | 対象ComfyUIのフォルダー、ファイル名、Managerの導入結果を確認してComfyUIを再起動します。標準ノードが見つからない場合は、そのモデルを扱える版に更新します。 |
| `generic-video` で動画を予約できない | シーンの「動画の文」で生成先をローカルLTXにし、英語の動画プロンプトを保存します。スキルからそのシーンだけの `updates.json` を受け取って更新する方法もあります。 |
| VRAM不足 | まず1シーン・候補1つで試します。動画生成設定で小さい本番サイズを選べます。8～12GBで動く範囲はモデル、量子化、尺・解像度に依存します。 |

## English quick start

Optional singing guide: run **Install_Demucs.cmd** beside **Start.cmd**, then choose **Tools → Separate song vocals (Demucs)**. Select **Isolated vocals** in the scene’s LTX settings and generate a new first pass. Playback and export use the original mix.

For optional face repair, run **Install_Face_Repair.cmd** and select the ComfyUI folder used for video. The installer adds the standalone nodes and downloads the face detectors. That server needs OpenCV, Qwen Image 2.1, LTX 2.5, ComfyUI-LTXVideo and VideoHelperSuite. Restart ComfyUI and check **Face repair** in Studio. [Model inventory](docs/user-manual/MODEL_INVENTORY.md)

The four-second exercise below uses image-to-video. To try text-to-video instead, import the same cut sheet, MV SRT and audio, choose **T2V** on the scene, and describe the setting, subject, framing and motion in the video prompt. Queue pass 1 from the T2V card and finish that candidate as in step 5. T2V alone needs the LTX video components. In **Installed environment**, download the [model inventory for AI](docs/user-manual/MODEL_INVENTORY.md) for exact filenames and relative paths.

For your own MV, open the separately distributed `plan-music-video` skill in your chat. Provide section-tagged lyrics, the original lyric SRT and the exact song length, including the outro. Agree on the framing, sections and shots, then request the still and provisional video prompts for your chosen models. In step 3, use the returned `cuts.csv`, its matching **MV** SRT, and your song. After choosing stills, use **Export → Export chosen** and give that ZIP to the skill for review. Import the returned `updates.json` via **Assets → Import prompts**, then finish and choose a final clip for each scene. For the four-second setup exercise, use the supplied files below.

For your own song, choose landscape, portrait or square with the planner. Importing the first cut sheet sets the still, video and upscale sizes. You can then change each independently. Stills have 27 presets and custom dimensions. Square upscales offer 1440×1440 and 960×960.

1. Extract the entire ZIP on Windows. With 64-bit Python 3.10+ including Tcl/Tk installed, run **Setup.cmd**. At the LTX prompt, press **Enter** to install the bundled nodes and enter the ComfyUI folder containing `main.py` and `custom_nodes`. To defer, type **n** or **N** and press Enter. Once setup finishes, run **Start.cmd** from the extracted root. Use **EN** to switch the UI. Put both FFmpeg and ffprobe on PATH.
2. Use one ComfyUI instance on the same PC. Install **all eight model files** from the table under `models/`, including the LTX latent spatial upscaler required to finish at the target resolution. Install **ComfyUI-VideoHelperSuite** through Manager. If you skipped the Studio nodes during setup, run **Install_LTX_Nodes.cmd** beside **Start.cmd**. Restart ComfyUI after installing the nodes and models. Check that Qwen Image 2.1, both LTX 2.5 passes, and FFmpeg/ffprobe are available on the Studio home screen.
3. On the Studio home screen, the initial ComfyUI URL is `http://127.0.0.1:8188`. If yours differs, enter it under **ComfyUI servers to check**, click **Check available features**, then choose **Set as default server** next to your running ComfyUI. Create a new project in a separate folder. Run the FFmpeg command in section 4 from the ZIP root to make the four-second test audio. Import **quickstart/cuts.csv** via **Assets → Import prompts**, then **quickstart/mv.srt** and **quickstart/test.wav** via **Song, SRT & image bundle**.
4. Both Qwen Image 2.1 and LTX use this PC's default when their URL fields are blank. Choose LTX 2.5 in video settings and set the production size to 768×384 at 24 fps. In **Stills**, select C001 and generate one candidate. Choose the still, click **Pass 1 from this still**, and check the motion in the 384×192 preview.
5. On that candidate, click **Finish this pass 1**. Play the **Pass 2 final** clip, check the sound and the 768×384 picture, and choose it. The project keeps the candidates in `generated/clips/`. Real-ESRGAN is optional.
6. Open **Export → Export video / WAV**, select **Original adopted clips** and **Lossless join (stop on incompatibility)**, then click **Export final MP4**. When the result reads **Complete**, use **Play** or **Show in folder**. The finished music video is in `exports/final/`.

For detailed timing of ComfyUI nodes and steps, run **Install_Diagnostics.cmd** next to **Start.cmd** after setup. Restart Studio, open **Tools → Generation diagnostics** to check the installation, then generate a clip. Basic records are available with the standard setup.
