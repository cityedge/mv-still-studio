# MV Still Studio 3.5.0

曲・歌詞・字幕からシーンごとに素材を作り、1本のMVに仕上げるWindows用ローカルアプリです。**静止画 → 動画 → MV編集** の順に進めます。歌に合わせて作ったクリップを自動で並べ、歌声が続く間に風景を数秒挟んで、歌い手の映像に戻すことができます。

[Studio本体](https://github.com/cityedge/mv-still-studio/releases/download/v3.5.0/MV-Still-Studio-3.5.0-source.zip) · [制作プラグイン 0.1.7](https://github.com/cityedge/mv-still-studio/releases/download/v3.5.0/mv-still-studio-workflow-3.5.0.zip) · [企画スキル単体](https://github.com/cityedge/mv-still-studio/releases/download/v3.5.0/plan-music-video-3.5.0.zip)

[ZIPから起動する](#zipから起動する) · [ユーザーマニュアル](docs/user-manual/README.md) · [更新履歴](CHANGELOG.md)

> **旧作品を更新する前に**　開いて試写するだけなら作品形式は変わりません。形式3に更新するとStudio 3.1以前では開けなくなります。旧版でも使う作品は先に「名前を付けて保存」で複製してください。[更新のタイミングと退避先](#旧作品を開くときの注意)

静止画の生成先には、任意で [GPT Image 2.6](docs/user-manual/03-stills-and-preview.md#gpt-image-26で生成する) も選べます。利用者自身のOpenAI APIキーが必要です。生成時にプロンプトと必要な画像をOpenAIへ送信し、API利用料がかかります。

## まず完成したMVを試す

「星屑のダイアリー」の完成MVをここで再生できます（音声付き・約32秒）。Studioで各シーンの作り方を見たい方は、動画の下の手順でサンプルを開いてください。

https://github.com/user-attachments/assets/20ffd2d1-3634-433b-b8f7-c92e9c2195b9

1. [「星屑のダイアリー」サンプルZIP（55.4 MB）](https://github.com/cityedge/mv-still-studio/releases/download/v3.5.0/Hoshikuzu_Diary_MV_Studio_Sample.zip) をダウンロードし、好きな場所にフォルダーごと展開します。
2. Studioを起動します。初めての方は本体ZIPも展開し、`Setup.cmd`、`Start.cmd` の順に開きます。再生だけなら、セットアップ中のLTXノード導入は `N` でスキップできます。
3. Studioのホームで **「プロジェクトを開く」** を選び、展開先の `hoshikuzu-diary-sample/星屑のダイアリー.mvproj` を開きます。
4. **MV編集** を開き、タイムラインの **▶ 再生** を押すと、曲に合わせて全編を試写できます。シーンごとの「静止画」「動画」を切り替えると、開始画像と完成クリップも見比べられます。

[サンプルでカットインを試す](docs/user-manual/mv-edit.md#サンプルでカットインを試す) では、C001の途中にC003を1.5秒だけ挟みます。新しい動画を生成せずに試せます。

## 3.5.0の新機能

**いつもの設定で、新しい曲を始める。** たとえば前の余裕を6フレームにして保存しておくと、次の作品でも6フレームで始められます。企画でLTX 2.3だけを指定したときは、モデルにLTX 2.3を使い、余裕は6フレームのままです。

- **企画から引き継ぐ**　企画ZIP・完成画像セットZIPの初回読み込みで、企画に指定された[静止画](docs/user-manual/03-stills-and-preview.md#作品の既定画像モデル)と[動画](docs/user-manual/04-video.md#プロジェクトとシーンのモデル)の設定を優先します。Studioに記憶するのは、生成設定で変更して保存した項目です。既存作品はその作品の設定で開きます。
- **GPT Image 2.6で作る**　制作プラグインと企画スキルで、StudioのGPT Image 2.6向けに開始画像や終了画像のプロンプトを作れます。チャットで作った画像を取り込むだけならAPIキーは不要です。
- **フルHD化の時間を短くする**　[KandinskyのフルHD方式](docs/user-manual/05-upscale-and-export.md#kandinskyでフルhdに仕上げる)は高速の2倍が初期値です。従来の2.25倍も選べます。生成した動画のカードと単体処理の履歴には、実際に使った倍率を表示します。

## 映像の仕上げ

- **全編とクリップの色や質感を選ぶ**　「MV編集 → 全体カラー → 映像プリセット」で[7グループ・24種類](docs/user-manual/05-upscale-and-export.md#映像プリセットを全体とクリップで使い分ける)を試せます。効き具合は標準100、最大150。配置の「カラー → 映像プリセット」では、全体に合わせる、なし、クリップ単位で指定の3通りを選べます。
- **重いカラー処理を自動で高速化**　本番MP4で、効果の組み合わせや区間の長さに応じてCPUとGPUを使い分けます。映像プリセットのプレビューにはWebGL 2、映像プリセットの書き出しにはVulkan対応のGPU・ドライバーとlibplacebo対応のFFmpegが必要です。[GPUの確認方法と使えない場合の対処](docs/user-manual/02-environment.md#映像プリセットとgpu処理の動作確認)
- **動きを半分の速さにする**　2パス完成動画の[前半1/2クリップを生成](docs/user-manual/04-video.md#動画の一部をスローで使う)で、前半をコマ補間して元と同じ尺の完成候補を追加できます。
- **試写から素材の作り直しへ**　MV編集で止めたシーンやカットインにそのまま戻れます。取り込んだ静止画を「登録して採用」でき、1パスの予約本数は生成ボタンの横で選べます。超解像の完了で配置が更新されても、調整中の全体カラーを保存できます。

[![全体カラーで映像プリセットの効き具合と詳細を調整する画面](docs/user-manual/images/mv-retro.png)](docs/user-manual/05-upscale-and-export.md#映像プリセットを全体とクリップで使い分ける)

## MV編集でできること

- **素材を作りながら全曲を確認**　静止画・動画ボードから「MV編集」へ移ると、採用した素材が自動で並びます。「編集結果」と「生成素材」を同じ曲位置で比較できます。
- **歌に合わせたまま映像を重ねる**　上の同期トラックは採用変更に追従し、下の自由配置トラックには[カットイン](docs/user-manual/mv-edit.md#カットインを新しく作る)を直接ドロップできます。重なる区間の表示優先や、入りと戻りの効果を個別に選べます。
- **次の歌詞まで一続きで撮る**　[この生成だけ尺を延長](docs/user-manual/04-video.md#後の歌詞まで続けて撮る)すれば、後のカットも残したまま映像を選べます。
- **切り方を変える**　スキルに採用画像を確認してもらったら、必要に応じて[企画を確定](docs/user-manual/06-handoff-and-recovery.md#企画を確定する前に)します。「動画 → カット編集」で境界を移動、分割、結合できます。確定後はZIP・CSV・JSON・SRTでの一括連携に戻れません。
- **候補をまとめて比較**　個別の1パス生成で1〜4本を予約できます。待機中の予約は1本ずつ取り消せます。ボーカル分離の進捗と結果も画面を閉じた後に確認できます。
- **全編の色と動きを仕上げる**　[全体カラー](docs/user-manual/05-upscale-and-export.md#mv全体の色を揃える)を全曲で試写し、個々のクリップは適用を解除できます。色やズームの時間変化、2種類のソフトフォーカスも調整できます。

![MV編集でC001の上にC003を重ねた状態](docs/user-manual/images/mv-editor.png)

[MV編集の操作ガイド](docs/user-manual/mv-edit.md) · [本番MP4を書き出す](docs/user-manual/05-upscale-and-export.md#本番mp4を書き出す)

## 旧作品を開くときの注意

3.2～3.5系は作品形式3を使います。3.3系の「レトロ」は全体の映像プリセットとして引き継ぎます。新しいプリセットや個別指定を保存した作品は3.4.0以降で編集・書き出ししてください。旧版でも使う場合は先に作品を複製してください。[ユーザープリセットの移し方](docs/user-manual/06-handoff-and-recovery.md#ユーザープリセットの登録一覧を移す)

1. 既存の `.mvproj` は開いて試写するだけでは形式が変わりません。3.0／3.1の保存済み配置は固定のまま開きます。
2. 企画確定またはMV編集の初回保存・変更時に形式更新を確認します。形式1ではカットイン作成時も対象です。**形式3の作品はStudio 3.1以前では開けません。**
3. 更新前のDBと作品マーカーを `_studio/before-v3/退避ID/` に退避します。**動画・画像・音源のコピーは含みません。** 旧版用に残す場合は、更新前に作品を閉じ、フォルダー全体を複製してからコピー側でお試しください。[更新と復旧の詳細](docs/user-manual/06-handoff-and-recovery.md#v3への更新と復旧)

[Studio 2.6.0](https://github.com/cityedge/mv-still-studio/releases/tag/v2.6.0) はv2系の最終版として今後も配布を継続します。

**旧GGUF構成で制作中の方へ**　[Studio 2.3.0](https://github.com/cityedge/mv-still-studio/releases/tag/v2.3.0) はLTX 2.3の旧GGUF構成を標準でサポートする最終版として、今後も配布を継続します。2.4.0以降はINT8 ConvRotが標準です。旧構成の保存済み1パスを仕上げるには当時のモデルとノードが必要です。

## 自分の曲でMVを作る

LTX 2.3／2.5では、開始画像を動かすI2V、開始・終了画像をつなぐFLF2V、文章から場面を生成するT2Vをシーンごとに選べます。人物参照はLTX 2.3ではBest Face ID、2.5ではMSRを使います。2.3で使う場合は **Install_Best_Face_ID.cmd** と[専用LoRA](docs/user-manual/MODEL_INVENTORY.md)を追加してください。導入するモデルを決めるときは、ホームの「導入環境」からモデル配置一覧を保存し、生成AIに渡して相談できます。

MV Still Studio 3.5.0はWindows 64ビット版です。開発基準はWindows 11 Home、RTX 5060 Ti 16 GBです。VRAM 8〜12 GBでのローカル生成は未検証です。外部で用意した動画を取り込んで結合する場合は、StudioとFFmpeg／ffprobeで制作できます。[開発機の詳細と用途別の必要環境](docs/user-manual/02-environment.md)

**自分の曲で始める方へ**　歌詞・歌詞SRT・曲尺を企画担当に渡します。参照画像やシーン画像も相談しながら作るなら別添の `mv-still-studio-workflow-3.5.0.zip`、企画だけなら `plan-music-video-3.5.0.zip` を選んでください。企画の初期値は静止画が「このチャットで作る」、動画がLTX 2.3です。企画ZIP・完成画像セットZIPの初回読み込みでは企画の画像・動画設定を優先し、未指定の項目にはStudioが記憶した初期値を使います。企画に合わせて「動画生成設定」の「プロジェクトの既定モデル」を確認してください。[導入と最初の依頼例](docs/user-manual/quick-guide.md)

## ZIPから起動する

本体は **MV-Still-Studio-3.5.0-source.zip** です。Windows用の64ビット版Python 3.10以上を用意し、ZIPをすべて展開します。最初に **Setup.cmd**、続いて **Start.cmd** を開いてください。Studioがブラウザの `http://127.0.0.1:8196` に開きます。2回目からはStart.cmdだけで起動できます。

旧版から更新する場合は、Studioを終了し、新しいZIPを別フォルダーに展開してセットアップします。[旧作品を開くときの注意](#旧作品を開くときの注意)を確認後、「プロジェクトを開く」から作品の `.mvproj` を選びます。LTX 2.3を使う場合は「導入環境」で新しい標準構成を確認してください。

`Setup.cmd` の途中で、LTX動画生成用のStudioノードをインストールするか聞かれます。**Enterで導入**に進み、使うComfyUIのフォルダーを指定します。導入後はそのComfyUIを再起動してください。後回しにする場合は **n または N を入力してEnter**。後から同じフォルダーの **Install_LTX_Nodes.cmd** で導入できます。

高速な超解像やWQHD出力には、任意機能の **EfRLFN** を使えます。シーン・単体動画のどちらも4倍モデルで処理し、指定サイズに仕上げます。縦横比が違う素材に黒帯を付ける場合は、旧ノードを同梱のインストーラーで更新してComfyUIを再起動してください。[Install_EfRLFN.cmd とモデル配置](docs/user-manual/MODEL_INVENTORY.md#efrlfn)

標準構成には完成動画用の超解像を2方式含めます。Real-ESRGANは **Install_RealESRGAN.cmd** で導入します。Kandinsky Video SR高速版は既定のComfyUIに導入すると、2倍・2.25倍・4倍を選べます。[導入手順・モデルの配置先](docs/user-manual/MODEL_INVENTORY.md)

## マニュアル

| やりたいこと | 読むもの |
| --- | --- |
| 何も入っていないPCから準備する | [環境構築　最小構成から標準構成まで](docs/user-manual/00-installation.md)。制作スキル・ComfyUI・モデルの導入と試運転、人物参照・顔補修・ボーカル分離・超解像の確認 |
| GPT Image 2.6で1枚試す | [キーの登録](docs/user-manual/00-installation.md#gpt-image-26で静止画を作る)・[生成と費用の計算例](docs/user-manual/03-stills-and-preview.md#gpt-image-26で生成する) |
| 自分の曲を使い、初めてMVを作る | [制作クイックマニュアル](docs/user-manual/index.html#quick-guide)。スキルに歌詞・SRTを渡し、1シーンを試して、全曲の本番MP4を保存するまで |
| まず4秒の素材でPCの生成環境を試す | [セットアップと試運転](GETTING_STARTED.md)。モデル8本の配置、Qwen Image 2.1、LTX 2.5の両パスと本番出力 |
| 使いたいモデルの導入を生成AIに相談する | [モデル・機能別の配置一覧（Markdown）](docs/user-manual/MODEL_INVENTORY.md)。このファイルを添付し、自分のComfyUIでの配置先を確認する |
| 歌唱ガイドのボーカル分離や、生成後の顔補修を使う | [標準構成の導入](docs/user-manual/00-installation.md#標準構成を仕上げる)。動画生成用ComfyUIに入れる顔補修の単独ノードと必要モデルを確認する |
| 制作中に個別の操作を調べる | [詳細ユーザーマニュアル](docs/user-manual/index.html)。採用、外部取り込み、スキルとの往復、再生成・復旧、超解像と結合 |
| 動画生成の困りごとから操作や追加機能を探す | [FAQ　動画制作のコツ](docs/user-manual/FAQ.md)。冒頭の顔崩れ、歌唱ガイド、顔補修、色調整、背景のぼけを保つ超解像など |

ZIPを展開したら、`docs/user-manual/index.html` をダブルクリックするとブラウザで読めます。Studioを起動する前でも開けます。GitHub上で読む場合は[Markdown版の目次](docs/user-manual/README.md)を使ってください。

**生成速度を調べる方へ**　「ツール → 生成診断」で、生成条件・総時間・取得できたメモリとログを確認できます。ノード・ステップごとの所要時間も記録するには、[Install_Diagnostics.cmd](Install_Diagnostics.cmd) を実行し、Studioを再起動して次のシーンを生成してください。

## ライセンス・出典

任意のBest Face ID単独ノードはGPL-3.0で配布します。LoRAは別配布で、商用利用条件は作者にご確認ください。

Studio本体、標準の `mv_studio_next` ノード、別配布の制作スキルはMITライセンスで配布します。著作権表示は `Copyright (c) 2026 cityedge` です。インストールしたノードには `custom_nodes/mv_studio_next/LICENSE`、スキルZIPには `plan-music-video/LICENSE` が入ります。標準構成で追加する顔補修ノード `mv_studio_face_fix` はApache License 2.0で、導入先にも原文が入ります。[MITライセンス全文](LICENSE) · [顔補修ノードのライセンス](src/MV_Still_Studio/comfy_nodes/mv_studio_face_fix/LICENSE)

LTX動画テンプレートにはVRGameDevGirl AI Video Builderのノード接続を一部引き継いでいます。参考元の出典と変更点、外部コンポーネントの扱いは第三者表示に記載しています。[第三者表示](THIRD_PARTY_NOTICES.md)

**English.** Extract the ZIP on Windows, run **Setup.cmd** once, then **Start.cmd**. Press **Enter** at the LTX prompt, specify your ComfyUI folder, then restart ComfyUI. To skip, type **n** or **N** and press Enter. You can install later with **Install_LTX_Nodes.cmd**. The minimum setup includes the planner skill and both LTX passes. Standard adds MSR, face repair, Demucs, Real-ESRGAN and Kandinsky fast. Follow the English instructions to render a four-second shot. The planner skill and sample project are separate downloads. Studio and its standard integration nodes use the MIT License. The standalone face repair nodes use Apache License 2.0. The optional Best Face ID add-on for LTX 2.3 is GPL-3.0. Run Install_Best_Face_ID.cmd and download the LoRA separately. [Getting started](GETTING_STARTED.md#english-quick-start) · [MIT License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

**Try a finished music video first.** [Watch *Hoshikuzu Diary* with sound (32 seconds)](#まず完成したmvを試す). To explore its five scenes in Studio, extract the [sample ZIP (55.4 MB)](https://github.com/cityedge/mv-still-studio/releases/download/v3.5.0/Hoshikuzu_Diary_MV_Studio_Sample.zip), choose **Open project**, and select `hoshikuzu-diary-sample/星屑のダイアリー.mvproj`. Playback works without ComfyUI or any generation models.

**New in 3.5.0.** Studio remembers the image and video settings you change for new projects. The first plan or completed-image ZIP import takes priority for the fields it supplies. The planner now supports GPT Image 2.6 prompts. For Full HD Kandinsky output, choose 2× (fast, default) or 2.25× (original). Check the actual factor on the clip card or in file history.

**Preview and export.** Preview quality adapts to playback load. Pause to check detail at full resolution. Preset previews require WebGL 2. Exporting these looks requires a Vulkan-capable GPU and driver plus FFmpeg with libplacebo. Check support in the export dialog. Use Studio 3.4.0 or later for projects with clip overrides or new looks.

**Use Save As before upgrading.** Confirming a format 3 upgrade prevents opening that copy in Studio 3.1 or earlier. Backups include the database and marker only. Saved 3.0/3.1 layouts stay fixed. Finish all planner ZIP and JSON exchanges before finalizing the plan or saving your first cut sheet change. Finalization is permanent. The last v2 release remains available at [2.6.0, the final v2 release](https://github.com/cityedge/mv-still-studio/releases/tag/v2.6.0).

Optional GPT Image generation sends prompts and required input images to OpenAI. Bring your own project API key and check [API pricing](https://developers.openai.com/api/docs/pricing) before generating. [Studio 2.3.0](https://github.com/cityedge/mv-still-studio/releases/tag/v2.3.0) remains available for projects using the original LTX 2.3 GGUF setup. [Release notes](CHANGELOG.md)

For your own song, use [plan-music-video-3.5.0.zip](https://github.com/cityedge/mv-still-studio/releases/download/v3.5.0/plan-music-video-3.5.0.zip) for planning alone or [mv-still-studio-workflow-3.5.0.zip](https://github.com/cityedge/mv-still-studio/releases/download/v3.5.0/mv-still-studio-workflow-3.5.0.zip) to create images in chat as well. In ChatGPT, upload the standalone planner ZIP via **Plugins → Skills → Create → Upload from your computer**, then select the planner with **@**. In Codex, extract the included folder into your workspace’s `.agents/skills/` and start your request with `$plan-music-video`. The planner ships with its own copy of the MIT License. [First project and handoff](GETTING_STARTED.md#english-quick-start)

For node and step timings, run **Install_Diagnostics.cmd** after setup, restart Studio, and check **Tools → Generation diagnostics** before your next generation.
