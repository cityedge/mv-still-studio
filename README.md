# MV Still Studio 3.1.0

曲・歌詞・字幕からシーンごとに素材を作り、1本のMVに仕上げるWindows用ローカルアプリです。**静止画 → 動画 → MV編集** の順に進めます。歌に合わせて作ったクリップを自動で並べ、歌声が続く間に風景を数秒挟んで、歌い手の映像に戻すことができます。

[Studio本体をダウンロード](https://github.com/cityedge/mv-still-studio/releases/download/v3.1.0/MV-Still-Studio-3.1.0-source.zip) · [制作プラグインと企画スキル](#自分の曲でmvを作る) · [更新履歴](CHANGELOG.md)

> **v2系の作品を使う方へ**　初回の配置保存またはカットイン作成で形式を更新すると、その作品はv2系で開けなくなります。旧版でも制作を続ける場合は、Studioを閉じて先に作品フォルダー全体をコピーしてください。[旧作品の扱いと退避先](#旧作品を開くときの注意)

静止画の生成先には、任意で [GPT Image 2.6](docs/user-manual/03-stills-and-preview.md#gpt-image-26で生成する) も選べます。利用者自身のOpenAI APIキーが必要です。生成時にプロンプトと必要な画像をOpenAIへ送信し、API利用料がかかります。

## まず完成したMVを試す

「星屑のダイアリー」の完成MVをここで再生できます（音声付き・約32秒）。Studioで各シーンの作り方を見たい方は、動画の下の手順でサンプルを開いてください。

https://github.com/user-attachments/assets/20ffd2d1-3634-433b-b8f7-c92e9c2195b9

1. [「星屑のダイアリー」サンプルZIP（55.4 MB）](https://github.com/cityedge/mv-still-studio/releases/download/v3.1.0/Hoshikuzu_Diary_MV_Studio_Sample.zip) をダウンロードし、好きな場所にフォルダーごと展開します。
2. Studioを起動します。初めての方は[Studio本体ZIP](https://github.com/cityedge/mv-still-studio/releases/download/v3.1.0/MV-Still-Studio-3.1.0-source.zip)も展開し、`Setup.cmd`、`Start.cmd` の順に開きます。再生だけなら、セットアップ中のLTXノード導入は `N` でスキップできます。
3. Studioのホームで **「プロジェクトを開く」** を選び、展開先の `hoshikuzu-diary-sample/星屑のダイアリー.mvproj` を開きます。
4. タイムラインの **▶ 再生** を押すと、曲に合わせて全編を試写できます。シーンごとの「静止画」「動画」を切り替えると、開始画像と完成クリップも見比べられます。

[サンプルでカットインを試す](docs/user-manual/mv-edit.md#サンプルでカットインを試す) では、C001の途中にC003を1.5秒だけ挟みます。新しい動画を生成せずに試せます。

## 3.1.0の主な変更

- **気になる箇所を直して見比べる**　静止画の候補から「この画像を修正…」を開き、GPT Image 2.6かQwen Image 2.1に変更内容を伝えます。修正版は同じシーンの別候補に残ります。[画像を修正する](docs/user-manual/03-stills-and-preview.md#候補の画像を見ながら一部を直す)
- **生成の残りを見つける**　「シーン → 採用1パス以下」で、完成動画や超解像が未採用の行だけを表示できます。「生成順…」で同じLTXモデルを続けて使い、読み替えを減らせます。[絞り込みと生成順](docs/user-manual/04-video.md#未完成シーンの絞り込みと生成順)
- **動きを半分の速さで見せる**　完成動画や超解像動画の好きな区間を選び、中間のコマを補ってスローのカットインを作れます。4秒のシーンなら、前半2秒を4秒に伸ばして使えます。[スロー動画を作る](docs/user-manual/mv-edit.md#スローのカットインを作る)
- **編集を保って超解像に差し替える**　トリムやカラー、切り替えを保ったまま、同じテイクの超解像にまとめて差し替えられます。Kandinskyは長いクリップの処理量を自動で調整します。[仕上げを一括変更する](docs/user-manual/mv-edit.md#編集を保ったまま完成動画を超解像に入れ替える)
- **曲に合わせてカットの長さを相談する**　企画スキルが長い歌詞の分割、短い歌詞の統合を提案します。変更は選んだ箇所だけです。JIZURA用字幕には元の歌詞と時刻が残ります。[企画の進め方](docs/user-manual/01-getting-started.md)

![MV編集でC001の上にC003を重ねた状態](docs/user-manual/images/mv-editor.png)

[MV編集の操作ガイド](docs/user-manual/mv-edit.md) · [本番MP4を書き出す](docs/user-manual/05-upscale-and-export.md#本番mp4を書き出す)

## 旧作品を開くときの注意

1. v2.6.0までの `.mvproj` 作品（形式1）は、開いて再生するだけなら形式は変わりません。
2. 初めて **MV編集の配置を保存** するか **カットインを作成** するときに確認が出ます。承認すると同じフォルダーで形式2に更新します。**更新した作品とv3の新規作品は、v2系では開けません。**
3. 更新前のDBと作品マーカーを `_studio/before-v3/退避ID/` に退避します。**動画・画像・音源のコピーは含みません。** 旧版用に残す場合は、更新前に作品を閉じ、フォルダー全体を複製してからコピー側でお試しください。[更新と復旧の詳細](docs/user-manual/06-handoff-and-recovery.md#v3への更新と復旧)

[Studio 2.6.0](https://github.com/cityedge/mv-still-studio/releases/tag/v2.6.0) はv2系の最終版として今後も配布を継続します。

**旧GGUF構成で制作中の方へ**　[Studio 2.3.0](https://github.com/cityedge/mv-still-studio/releases/tag/v2.3.0) はLTX 2.3の旧GGUF構成を標準でサポートする最終版として、今後も配布を継続します。2.4.0以降はINT8 ConvRotが標準です。旧構成の保存済み1パスを仕上げるには当時のモデルとノードが必要です。

## 自分の曲でMVを作る

LTX 2.3／2.5では、開始画像を動かすI2V、開始・終了画像をつなぐFLF2V、文章から場面を生成するT2Vをシーンごとに選べます。人物参照はLTX 2.3ではBest Face ID、2.5ではMSRを使います。2.3で使う場合は **Install_Best_Face_ID.cmd** と[専用LoRA](docs/user-manual/MODEL_INVENTORY.md)を追加してください。導入するモデルを決めるときは、ホームの「導入環境」からモデル配置一覧を保存し、生成AIに渡して相談できます。

MV Still Studio 3.1.0はWindows 64ビット向けの正式リリースです。開発基準はWindows 11 Home、RTX 5060 Ti 16 GBです。VRAM 8〜12 GBでのローカル生成は未検証です。外部で用意した動画を取り込んで結合する場合は、StudioとFFmpeg／ffprobeで制作できます。[開発機の詳細と用途別の必要環境](docs/user-manual/02-environment.md)

**自分の曲で始める方へ**　歌詞・歌詞SRT・曲尺を企画担当に渡します。参照画像やシーン画像も相談しながら作るなら[3スキルのプラグインZIP](https://github.com/cityedge/mv-still-studio/releases/download/v3.1.0/mv-still-studio-workflow.zip)、企画だけを追加するなら[企画スキル単体ZIP](https://github.com/cityedge/mv-still-studio/releases/download/v3.1.0/plan-music-video.zip)を選んでください。[導入と最初の依頼例](docs/user-manual/quick-guide.md)

## ZIPから起動する

本体はリリースの **Assets → MV-Still-Studio-3.1.0-source.zip** です。Windows用の64ビット版Python 3.10以上を用意し、ZIPをすべて展開します。最初に **Setup.cmd**、続いて **Start.cmd** を開いてください。Studioがブラウザの `http://127.0.0.1:8196` に開きます。2回目からはStart.cmdだけで起動できます。

旧版から更新する場合は、Studioを終了し、新しいZIPを別フォルダーに展開してセットアップします。[旧作品を開くときの注意](#旧作品を開くときの注意)を確認後、「プロジェクトを開く」から作品の `.mvproj` を選びます。LTX 2.3を使う場合は「導入環境」で新しい標準構成を確認してください。

`Setup.cmd` の途中で、LTX動画生成用のStudioノードをインストールするか聞かれます。**Enterで導入**に進み、使うComfyUIのフォルダーを指定します。導入後はそのComfyUIを再起動してください。後回しにする場合は **n または N を入力してEnter**。後から同じフォルダーの **Install_LTX_Nodes.cmd** で導入できます。

高速な超解像やWQHD出力には、任意機能の **EfRLFN** を使えます。シーン・単体動画のどちらも4倍モデルで処理し、中央を切り抜いて縮小します。[Install_EfRLFN.cmd とモデル配置](docs/user-manual/MODEL_INVENTORY.md#efrlfn)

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

**Try a finished music video first.** [Watch *Hoshikuzu Diary* with sound (32 seconds)](#まず完成したmvを試す). To explore its five scenes in Studio, extract the [sample ZIP (55.4 MB)](https://github.com/cityedge/mv-still-studio/releases/download/v3.1.0/Hoshikuzu_Diary_MV_Studio_Sample.zip), choose **Open project**, and select `hoshikuzu-diary-sample/星屑のダイアリー.mvproj`. Playback works without ComfyUI or any generation models.

**Version 3.1.0** lets you revise a still as a new candidate, filter unfinished scenes and group queued jobs by LTX model. Create a frame-interpolated half-speed cut-in from any section of a finished or upscaled clip. In the MV editor, replace matching takes with upscaled versions while keeping trims, color and transitions.

**Opening a v2 project** preserves its format until you confirm the first arrangement save or create a cut-in. Once upgraded, the project cannot be opened in v2. Studio backs up only the database and project marker. Close Studio and copy the entire project folder before upgrading if you still need it in [2.6.0, the final v2 release](https://github.com/cityedge/mv-still-studio/releases/tag/v2.6.0).

Optional GPT Image generation sends prompts and required input images to OpenAI. Bring your own project API key and check [API pricing](https://developers.openai.com/api/docs/pricing) before generating. [Studio 2.3.0](https://github.com/cityedge/mv-still-studio/releases/tag/v2.3.0) remains available for projects using the original LTX 2.3 GGUF setup. [Release notes](CHANGELOG.md)

For your own song, download **plan-music-video.zip** from **Assets** on the same GitHub release. In ChatGPT, upload the ZIP via **Plugins → Skills → Create → Upload from your computer**, then select the planner with **@**. In Codex, extract the included folder into your workspace’s `.agents/skills/` and start your request with `$plan-music-video`. The planner ships with its own copy of the MIT License. [First project and handoff](GETTING_STARTED.md#english-quick-start)

For node and step timings, run **Install_Diagnostics.cmd** after setup, restart Studio, and check **Tools → Generation diagnostics** before your next generation.
