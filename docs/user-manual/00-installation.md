# 環境構築　最小構成から標準構成まで

初めて使う方は、まず手元のPCで**1枚の開始画像から、音付きの4秒のMP4を作る**ところまで進めてください。ここまでが最小構成です。できた動画を使って、人物参照、顔補修、ボーカル分離、超解像を一つずつ試すと、どの機能まで準備できたか分かります。

| 構成 | 揃えるもの | 確認できること |
| --- | --- | --- |
| **最小構成** | 制作スキル、Studio、同じWindows PCのComfyUI、FFmpeg／ffprobe、Qwen Image 2.1、LTX 2.5、動画用ノード2組 | スキルで企画し、開始画像、1パス、指定解像度の2パス、音付き本番MP4まで作れる。T2Vも使える |
| **標準** | 最小構成に、人物参照MSR、顔補修、Demucs、Real-ESRGAN、Kandinsky Video SR高速版を**すべて**追加 | Qwen Image 2.1とLTX 2.5で、人物や歌唱の調整から、2方式の超解像を比較するところまで使える |
| **任意** | [GPT Image 2.6](#gpt-image-26で静止画を作る)、[EfRLFN](#efrlfnで高速に超解像する)、LTX 2.3、初代Qwen Image、Anima、HiDream、QwenのGGUF構成、詳しい生成診断 | 有料APIでの静止画生成、WQHD超解像、モデルの変更や処理時間の計測 |

**サンプルを再生するだけ**なら、Studio本体と展開したサンプル作品で始められます。外部で作った動画だけを取り込んで結合する場合は、StudioとFFmpeg／ffprobeを用意します。[サンプルを開く](01-getting-started.md#別配布サンプルを開く) · [外部素材の取り込み](03-stills-and-preview.md#外部で作った静止画動画をシーンに使う)

## 最小構成を用意する

### 1. ダウンロード先と空き容量を決める

[3.5.0のRelease](https://github.com/cityedge/mv-still-studio/releases/tag/v3.5.0) から [Studio本体（MV-Still-Studio-3.5.0-source.zip）](https://github.com/cityedge/mv-still-studio/releases/download/v3.5.0/MV-Still-Studio-3.5.0-source.zip) をダウンロードします。すべて展開し、`Setup.cmd` と `Start.cmd` が並ぶ場所を確認します。GitHubが自動生成する「Source code (zip)」とは別のファイルです。

企画・参照画像・シーン画像をまとめて扱う場合は [制作プラグイン](https://github.com/cityedge/mv-still-studio/releases/download/v3.5.0/mv-still-studio-workflow-3.5.0.zip)、企画だけなら [企画スキル単体](https://github.com/cityedge/mv-still-studio/releases/download/v3.5.0/plan-music-video-3.5.0.zip) を追加します。両方を入れる必要はありません。[サンプル作品](https://github.com/cityedge/mv-still-studio/releases/download/v3.5.0/Hoshikuzu_Diary_MV_Studio_Sample.zip) は本体と別のフォルダーに展開します。

初回は次の場所を区別すると、インストーラーの質問に迷いません。

| 場所 | 置くもの |
| --- | --- |
| Studioの展開先 | 本体と専用Python環境 `.venv`。標準構成ではReal-ESRGANとDemucsもここへ入る |
| ComfyUIのフォルダー | `main.py` と `custom_nodes` がある場所。生成用の重みはここから見た `models/` 以下へ置く |
| 作品フォルダー | 曲・参照画像・生成物・再開データ・完成MP4。新規作品はアプリの展開先とは別の書き込み可能な場所に作る |

下表のモデル8本の実ファイルは、Qwenが約14.2 GB、LTXが約39.7 GB、合計約54 GBです（十進表記）。ComfyUI・Python・作品データ用の空き容量も確保してください。標準構成では、さらにMSRのLoRA約2.2 GB、Kandinskyの重み約9.85 GBや追加ツールを保存します。開発機のGPUはRTX 5060 Ti 16 GBです。8〜12 GBでの完走は未検証です。[開発・検証環境](02-environment.md#開発検証環境)

### 2. 制作スキルを追加する

`plan-music-video-3.5.0.zip` は、カット割りを相談するChatGPTまたはCodexに追加します。ChatGPTではスキルのアップロード画面でZIPを選びます。Codexでは制作する作業フォルダーに展開し、`.agents/skills/plan-music-video/SKILL.md` が見える配置にします。新しいチャットで「MV制作プランナー」を選ぶか、Codexで `$plan-music-video` を呼び出せたら完了です。最小構成ではスキルに「静止画はQwen Image 2.1、動画はLTX 2.5・MSRなし」と伝えます。同梱の4秒試運転には、スキルが作るものと同形式のカット表が用意されています。[画面ごとの追加手順と最初の依頼例](quick-guide.md#1-スキルに曲を渡す)

### 3. ComfyUIとWindows側のツールを準備する

1. **ComfyUI** を同じPCで起動します。初めてなら、Windows Portableの公式手順でGPUに合うパッケージを展開します。NVIDIA版なら展開先の `run_nvidia_gpu.bat` を実行し、ブラウザでノード編集画面が開くことを確認します。起動ログに出るURLを控えます（例 `http://127.0.0.1:8188`）。既に使っている方は、その環境とURLを使えます。[Windows Portableの公式手順](https://docs.comfy.org/installation/comfyui_portable_windows)
2. **フォルダーを確認**します。Portable版でインストーラーに渡すのは、展開先の内側にある `ComfyUI` フォルダーです。ノード用のPythonは外側の `python_embeded/python.exe` です。ほかの導入方式では、そのComfyUIを起動しているPythonとモデル保存先を確認します。StudioとComfyUIは動画用の音声と再開データを作品内のパスで受け渡します。
3. **Studio用Python** はWindows 64ビット版、pip・venv・Tcl/Tk付きの3.10以上を用意します。標準構成のDemucsまで同じ基底Pythonで進めるなら3.10〜3.12を選べます。公開版のセットアップ試験では3.12.10を使用しました。[Python公式のWindows配布](https://www.python.org/downloads/windows/)
4. **FFmpegとffprobe** はWindows用ビルドを展開し、両方のexeが入った `bin` をユーザーのPATHに追加します。新しく開いたPowerShellで下の2行が両方ともバージョンを返すことを確認して、起動済みのStudio・ComfyUIを開き直します。[FFmpegのWindows用ダウンロード案内](https://ffmpeg.org/download.html)

```powershell
ffmpeg -version
ffprobe -version
```

映像プリセットを使う予定なら、Vulkanとlibplaceboの両方を含むFFmpegを選んでください。通常のカラーにはこれらがなくても使える処理経路があります。導入済みのFFmpegを調べるコマンドと試し書きの手順は[映像プリセットとGPU処理の動作確認](02-environment.md#映像プリセットとgpu処理の動作確認)にあります。

### 4. Studioと動画用ノードを入れる

1. 本体の `Setup.cmd` を実行します。Studio専用の `.venv` にPillowが入ります。LTXノードの質問 `[Y/n]` では **Enter** を押し、手順3で確認した `main.py` のあるフォルダーを指定します。`custom_nodes/mv_studio_next/` に1パス保存・再開などのノードが入ります。以前スキップした場合は、本体の `Install_LTX_Nodes.cmd` で追加できます。
2. 同じComfyUIに **ComfyUI-VideoHelperSuite** を入れます。Managerのカスタムノード一覧でパック名を検索してインストールします。手動の場合は作者の手順で `custom_nodes/` に配置し、依存パッケージをそのComfyUIのPythonに導入します。ComfyUIを再起動し、ノード検索で `VHS_VideoCombine` と `MVStudioNextLoadAV` が見えることを確認します。[VideoHelperSuite](https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite) · [ノード導入の公式手順](https://docs.comfy.org/installation/install_custom_node)
3. `Start.cmd` でStudioを起動します。既定でブラウザに開く `http://127.0.0.1:8196` がStudioです。ホームの **「導入環境 → 確認するComfyUIの接続先」** に手順3のURLを入力して **「使える機能を確認」** を押します。稼働中の行で **「既定の接続先に指定」** を選びます。まだ重みを入れていなければ、モデル名が不足に出るのはこの段階の想定どおりです。

[![「確認するComfyUIの接続先」を開いた画面。URL欄の右上に「使える機能を確認」がある](images/environment-server.png)](images/environment-server.png)

図では8189で起動したComfyUIを確認しています。ここには自分のComfyUIの起動ログに出たURLを入れます。

### 5. 開始画像用の3本と動画用の5本を置く

各リンクのファイルページでダウンロードを選び、**ファイル名を保ったまま**表のフォルダーへ置きます。同じモデルが既に対象のComfyUIにあれば再取得は不要です。LTXのファイルを取得するには、配布元でHugging Faceにログインし、アクセス条件を確認してください。[LTX 2.5配布元](https://huggingface.co/Lightricks/LTX-2.5)

| 使う場面 | フォルダー | ダウンロードするファイル |
| --- | --- | --- |
| Qwen 2.1 開始画像 | `models/diffusion_models/` | [qwen_image_2.1_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/blob/main/diffusion_models/qwen_image_2.1_int8_convrot.safetensors) |
| Qwen テキスト・画像エンコーダー | `models/text_encoders/` | [qwen3vl_8b_w4a8.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/blob/main/text_encoders/qwen3vl_8b_w4a8.safetensors) |
| Qwen VAE | `models/vae/` | [qwen_image_2.1_vae_bf16.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/blob/main/vae/qwen_image_2.1_vae_bf16.safetensors) |
| LTX 2.5 動画・1パス | `models/diffusion_models/` | [ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors](https://huggingface.co/Lightricks/LTX-2.5/blob/main/diffusion_models/ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors) |
| LTX テキストエンコーダー＋投影 | `models/text_encoders/` | [gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors](https://huggingface.co/Lightricks/LTX-2.5/blob/main/text_encoders/gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors) |
| LTX 映像VAE | `models/vae/` | [ltx-2.5-video-vae-conv-bf16.safetensors](https://huggingface.co/Lightricks/LTX-2.5/blob/main/vae/ltx-2.5-video-vae-conv-bf16.safetensors) |
| LTX 音声VAE | `models/vae/` | [ltx-2.5-audio-vae-bf16.safetensors](https://huggingface.co/Lightricks/LTX-2.5/blob/main/vae/ltx-2.5-audio-vae-bf16.safetensors) |
| LTX 2.5 動画・第2パスの仕上げ（必須） | `models/latent_upscale_models/` | [ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors](https://huggingface.co/Lightricks/LTX-2.5/blob/main/latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors) |

**まずQwenの3本**を揃え、ComfyUIを再起動してStudioで再確認します。「静止画」の **Qwen Image 2.1 · T2I / I2I** が利用可能になれば、画像を試せます。`TextEncodeQwenImage21` や `QwenImage21Cache` 自体が不足する場合は、Qwen Image 2.1対応版のComfyUIを使っているか確認してください。最小構成でGGUFノードは使いません。

**次にLTXの5本**を揃え、同様に「動画」の **LTX 2.5 · INT8 ConvRot** で「1パス生成」と「2パス・保存から再開」の両方を確認します。本体は **distilled**、Gemmaは **with-proj**、2つのVAEは映像用と音声用です。1パスだけ通るときは、5本目の空間アップスケーラーの名前と `models/latent_upscale_models/` を最初に確認します。この1本が指定した作品サイズで仕上げるために必要です。

### 6. 4秒のMP4で最小構成を確かめる

「音源・書き出し・超解像」の **FFmpeg / ffprobe** も利用可能なら、同梱の `quickstart/cuts.csv`・`mv.srt` と4秒の確認音で1シーンを作ります。開始画像を1枚採用し、1パスを保存し、その候補の **「この1パスを仕上げる」** から2パスを再開します。本番MP4で画像が動き、確認音が聞こえたら、最小構成の試運転は完了です。この作品は次の超解像テストにも使えます。[確認音の作成から本番出力まで](../../GETTING_STARTED.md#4-4秒の素材を読み込む)

### 試運転で止まったとき

| どこで止まったか | 次に確認すること |
| --- | --- |
| ComfyUIが「未確認」 | 控えたURLをブラウザで直接開きます。開かなければComfyUIの起動ログ、開けたらStudioの確認先と既定の接続先を見ます。Studioの8196を入力すると生成先を確認できません。 |
| ノード名が不足 | ComfyUIの起動ログでそのパックの読み込みエラーを確認します。Portable版では内側の `ComfyUI/custom_nodes/` にパック、外側の `python_embeded` にその依存ライブラリを入れます。 |
| ノードはあるがモデルが不足 | 不足行を開き、ローダーが探している名前・フォルダーを表と照合します。拡張子の重複、ダウンロード途中のファイル、別のComfyUIへの配置に注意してください。配置後は生成先を再起動して再確認します。 |
| モデルは利用可能だが生成時にメモリ不足 | 環境チェックはモデルをGPUにロードしません。まず同梱の4秒・候補1つ、動画の画面比2:1・本番サイズ768×384で試します。 |

## 標準構成を仕上げる

以下の5機能を順に追加します。「導入環境」の **「任意の追加機能」** はStudioが個別に検出する機能をまとめた画面上の名称です。ここには標準構成に含めるMSR・顔補修・Demucs・Kandinskyも並びます。Real-ESRGANは **「音源・書き出し・超解像」** にあります。作品を開いた後は **「生成設定 → 導入環境・ComfyUI接続先」** で同じ確認ができます。

### 人物参照MSRを使う

1. 動画用ComfyUIに **ComfyUI-LTX2.5-MSR** を導入し、MSR V2の重み `LTX-2.5-Licon-MSR-V2.safetensors` を `models/loras/` に置きます。再起動後に「使える機能を確認」を押し、**LTX 2.5 · MSR** の人物参照（両パス）を確認します。[MSRノード](https://github.com/liconstudio/ComfyUI-LTX2.5-MSR) · [MSR V2の重み](https://huggingface.co/LiconStudio/LTX-2.5-Multiple-Subject-Reference)
2. 人物が映るシーンをLTX 2.5にし、「人物参照」で顔写真を1枚選び、有効のチェックを確認して保存します。「動画の文」で参照人物を `pic1` と呼び、新しい1パスを生成します。第2パスでも参照します。開始画像用にQwenに渡す参照画像とはシーン設定が別です。[人物参照の操作](04-video.md#動画で人物を参照する)

### 完成した顔を補修する

1. 動画用ComfyUIに **ComfyUI-LTXVideo** を追加します。顔補修は最小構成のVideoHelperSuite、Qwenの3本、LTXの本体・Gemma・映像VAEを再利用します。静止画用と動画用の接続先を分けている場合も、**動画用**の接続先からこの6本を選べるようにします。[ComfyUI-LTXVideo](https://github.com/Lightricks/ComfyUI-LTXVideo)
2. Studioの `Install_Face_Repair.cmd` を開き、動画用ComfyUIを指定します。単独ノード `mv_studio_face_fix` と顔検出器3ファイルが入ります。同じComfyUIのPythonで `import cv2` が成功することを確認し、不足ならそこに `opencv-python` を入れます。Portable版では展開先で `.\python_embeded\python.exe -m pip install opencv-python` を実行できます。検出器の再取得は同じインストーラーで行えます。[顔補修の配置一覧](MODEL_INVENTORY.md#完成動画の顔補修標準)
3. 再起動して **Qwen Image 2.1 + LTX 2.5 · Face repair** を確認します。LTX 2.3で補修する場合は、映像モデル・Gemma 3・投影ファイル・映像VAEを用意し、2.3の行を確認します。顔が映る完成候補か取り込み動画を開き、「顔を補修」でモデルを確認してまず参照なしの補修を予約します。元のクリップと新しい候補を再生して見比べます。[顔補修の操作](04-video.md#完成動画の顔を補修する)

### 歌唱用のボーカルを分離する

Studio側で `Install_Demucs.cmd` を実行します。インターネット接続と64ビット版Python 3.10〜3.12を使い、専用の `.demucs` にCPU版の実行環境と `htdemucs` の重みを取得します。「導入環境」で **Demucs · htdemucs** を確認します。歌のある作品で **「ツール → 原曲のボーカル分離（Demucs）」** を実行し、対象シーンの **「LTX → 歌唱ガイド音源」** で分離ボーカルを選んで1パスを作ります。完成MVには伴奏のある原曲が使われます。[Demucsの配置とPython指定](MODEL_INVENTORY.md#demucsの歌唱ガイド標準)

### Real-ESRGANで超解像する

Studio側で `Install_RealESRGAN.cmd` を実行します。Vulkan版の実行ファイルと、実写用・アニメ用の重みが入ります。「導入環境」で `realesrgan-x4plus` と `realesr-animevideov3` を確認します。4秒の完成候補から「この2パスを超解像」を開き、実写用なら `realesrgan-x4plus` を選び、短い動画が最後まで再生できることを確認します。[実行ファイルと重みの配置](MODEL_INVENTORY.md#音源処理超解像診断)

### Kandinsky高速版で超解像する

1. Studioの**既定の接続先**にしたComfyUIへ `ComfyUI-KandinskySR` を入れます。モデル配布から**動画用の2ステップINT8 ConvRot本体、動画KVAE、x2・x4の両アップスケーラー**を取得します。各ファイルを `models/diffusion_models/kandinsky-sr/`、`models/vae/kandinsky-sr/`、`models/latent_upscale_models/kandinsky-sr/` に配置します。2.25倍でもx2の重みを使います。[4ファイルの正確な名前と配置表](MODEL_INVENTORY.md#kandinsky-video-sr-高速版標準) · [ノード配布元](https://github.com/PedroMarinhoDev/ComfyUI-KandinskySR)
2. 高速版には対応するNVIDIA GPU（SM80以上）とTritonが必要です。**ComfyUIを起動するPython**でTorch・CUDAの版を調べ、対応表に合う `triton-windows` を入れます。Portable版なら外側の `python_embeded`、venv版ならその環境の `Scripts/python.exe` を使います。配置一覧に確認コマンドと検証機の組み合わせがあります。[Windows用Tritonの対応表](https://github.com/triton-lang/triton-windows) · [Studioの導入例](MODEL_INVENTORY.md#kandinsky-video-sr-高速版標準)
3. ComfyUIを再起動して **Kandinsky Video SR · INT8 / Triton** を確認します。Tritonが未確認なら、既定のComfyUIに `Install_LTX_Nodes.cmd` を再実行して再起動し、もう一度確認します。同じ完成候補の「この2パスを超解像」で `kandinsky-vsr-fast` と2倍を選び、出力を再生します。これでTritonの実行まで確かめられます。

## 任意の構成を選ぶ

### GPT Image 2.6で静止画を作る

**静止画だけをオンラインで生成する任意機能**です。ローカルの画像モデルやComfyUIを追加せず、StudioからOpenAI Images APIを呼び出せます。StudioにはAPIキーも利用枠も付属しません。ローカル生成・外部画像の取り込みだけなら、この設定は不要です。

1. **利用枠を確認します。** [OpenAI PlatformのBilling](https://platform.openai.com/settings/organization/billing/)で利用する組織を選び、[残高と有効期限](https://platform.openai.com/settings/organization/billing/credit-grants)と支払い設定を確認します。ChatGPTの契約だけでAPIの利用枠があるとは限りません。特典がある場合も、キーを発行する組織に反映されていることを確認してください。支払い設定によっては特典を使い切った後も課金されます。
2. **自分のキーを発行します。** 同じ組織の[APIキー管理](https://platform.openai.com/api-keys)でプロジェクトを選び、**Create new secret key** からプロジェクト用のキーを作ります。Studio専用に分けておくと使用量を追いやすくなります。管理者キーは使えません。権限を制限する場合は画像生成（`/v1/images/generations`）と画像編集（`/v1/images/edits`）の両方に書き込みを許可します。参照つき生成では編集を使います。[プロジェクトと権限の設定](https://help.openai.com/en/articles/9186755-managing-projects-in-the-api-platform)
3. **Studioに登録します。** 開始画面の「導入環境 → GPT Image 2.6 · APIキーと利用状況（任意）」を開きます。作品を開いた後は「生成設定 → 画像生成設定 → モデル別の詳細設定 → GPT Image 2.6」からも開けます。下部の「新しいキー」に貼り付けて **キーを登録** を押します。**キー登録済み（通信未確認）** はPCに保存できたという意味です。ここではAPIへ接続しません。
4. **1枚だけ試します。** 作品を開き、I2Vの1シーンの「画像の文・参照」で生成先を **GPT Image 2.6** にして保存します。最初は参照なし・候補数1で「開始画像を生成」を押し、送信内容と概算を確認します。参照画像を使う場合は、外部へ送ってよい素材だけを指定してください。[画質・参照とFLF2V](03-stills-and-preview.md#gpt-image-26で生成する)・[料金の目安と確認方法](03-stills-and-preview.md#料金の目安と確認方法)

[![画像生成設定。上部で画質と適用先を選び、下部で利用状況の確認やAPIキーの登録を行う](images/gpt-image-settings.png)](images/gpt-image-settings.png)

**キーの管理**　Windows資格情報マネージャーの `MVStillStudio-OpenAI` に保存し、同じWindowsユーザーの全作品で共用します。作品ファイルや制作ZIPには保存しません。別のPCでは改めて登録し、他の利用者には自分のキーを渡さないでください。作品の共有前には、生成プロンプトや素材の内容も確認してください。

キーを交換するときは新しいキーを登録し、以前のキーが不要ならOpenAI側で無効にします。**登録解除** はこのPCからの削除だけです。漏えいの疑いがある場合はすぐにOpenAI側でキーを削除し、利用履歴を確認します。チャット、スクリーンショット、問い合わせログにキーを含めないでください。

### EfRLFNで高速に超解像する

1. **`Install_EfRLFN.cmd`** を実行し、既定の接続先で使うComfyUIのフォルダーを指定します。CUDA版PyTorchとFFmpeg・ffprobeが必要です。
2. [モデル配置一覧の4倍モデル](MODEL_INVENTORY.md#efrlfn)をComfyUIの `models/upscale_models/EfRLFN-4x-model.pt` に置き、ComfyUIを再起動します。
3. 「導入環境」でEfRLFNの項目を確認し、「ツール → 採用動画の超解像」または「単体動画の超解像」で **EfRLFN** を選びます。中央クロップと黒帯ありを選べます。旧ノードで黒帯を付けたい場合は手順1を再実行し、ComfyUIを再起動します。[出力例とサイズ](05-upscale-and-export.md#縦横比が違うとき)

### その他の任意機能

| 使いたいもの | 何を追加するか |
| --- | --- |
| LTX 2.3で人物を参照する | **Install_Best_Face_ID.cmd** と[専用LoRA](MODEL_INVENTORY.md)を追加します。動画用のComfyUIでOpenCVが必要です |
| 別の動画モデルで演出を変える | LTX 2.3の専用6ファイル。拡散モデルとGemma 3はINT8 ConvRotで、テキスト投影は別ファイルです。旧GGUF構成を選ぶ場合のみComfyUI-GGUFを追加します |
| 別の静止画モデル・量子化を試す | 初代Qwen ImageのLightning 4-step V2.0、Anima＋Ref Adapter v2、HiDream-O1 Full、または対応QwenのGGUF構成。使うものだけ取得します |
| 遅い生成を詳しく調べる | `Install_Diagnostics.cmd` でStudioのPythonに `websocket-client` を追加し、Studioを再起動。「ツール → 生成診断」で導入済みを確認してから計測します。基本の生成記録は最小構成でも残ります |

手元の環境に合わせてAIと進めたいときは、配置一覧を添付し、希望する構成、使うComfyUIのURL、すでに利用可能な項目を伝えてください。次は制作スキルに自分の曲を渡し、最初のカットを作ります。[AIに渡すモデル配置一覧](MODEL_INVENTORY.md) · [自分の曲で最初のMVを作る](quick-guide.md)
