# MV Still Studio 1.9.1

曲・歌詞・字幕からシーンごとに開始画像と動画を作り、1本のMVに仕上げるローカルアプリです。このソースにはStudioのブラウザ画面、Pythonサーバー、設定用ワークフロー、Studio用ComfyUIノードが含まれます。制作スキルとサンプル作品は別配布です。

## まず完成したMVを試す

「星屑のダイアリー」の完成MVをここで再生できます（音声付き・約32秒）。Studioで各シーンの作り方を見たい方は、動画の下の手順でサンプルを開いてください。

https://github.com/user-attachments/assets/20ffd2d1-3634-433b-b8f7-c92e9c2195b9

1. [「星屑のダイアリー」サンプルZIP（55.4 MB）](https://github.com/cityedge/mv-still-studio/releases/download/v1.1.0/Hoshikuzu_Diary_MV_Studio_Sample.zip) をダウンロードし、好きな場所にフォルダーごと展開します。
2. Studioを起動します。初めての方は[Studio本体ZIP](https://github.com/cityedge/mv-still-studio/releases/download/v1.9.1/MV-Still-Studio-1.9.1-source.zip)も展開し、`Setup.cmd`、`Start.cmd` の順に開きます。再生だけなら、セットアップ中のLTXノード導入は `N` でスキップできます。
3. Studioのホームで **「プロジェクトを開く」** を選び、展開先の `hoshikuzu-diary-sample/星屑のダイアリー.mvproj` を開きます。
4. タイムラインの **▶ 再生** を押すと、曲に合わせて全編を試写できます。シーンごとの「静止画」「動画」を切り替えると、開始画像と完成クリップも見比べられます。

## 1.9.1の主な変更

- **小さく映る顔を作品サイズで生成する**　LTX 2.5の「完成まで生成」で「作品サイズで直接完成（8ステップ）」を選べます。全身ショットなど、最初から細部を描きたいシーンで試せます。[生成方法とSeedの扱い](docs/user-manual/04-video.md#顔が小さく映るシーンを作品サイズで直接完成させる)
- **形式の混ざった動画を結合する**　本番MP4の書き出しで基準シーンを指定できます。形式と尺が合う無加工シーンは映像をコピーし、調整が必要なシーンだけを再圧縮します。[基準シーンに合わせて結合する手順](docs/user-manual/05-upscale-and-export.md#外部素材が混在するときに一部のシーンだけを再圧縮する)
- **1シーンだけ左右反転する**　シーンの「カラー」で「左右反転」にチェックして保存すると、横顔や車の進行方向を変更できます。タイムラインで確認した向きが書き出したMP4にも反映されます。[左右反転の操作](docs/user-manual/05-upscale-and-export.md#シーンを左右反転する)

## 自分の曲でMVを作る

LTX 2.3／2.5では、開始画像から動かすI2Vと、文章から場面を生成するT2Vをシーンごとに選べます。LTX 2.5では人物参照も使えます。導入するモデルを決めるときは、ホームの「導入環境」からモデル配置一覧を保存し、生成AIに渡して相談できます。

Windows 64ビット向けのプロトタイプ版です。開発基準はWindows 11 Home、RTX 5060 Ti 16 GBです。VRAM 8〜12 GBでのローカル生成は未検証です。外部で用意した動画を取り込んで結合する場合は、StudioとFFmpeg／ffprobeで制作できます。[開発機の詳細と用途別の必要環境](docs/user-manual/02-environment.md)

**自分の曲で始める方へ**　[1.9.1の制作スキルZIP](https://github.com/cityedge/mv-still-studio/releases/download/v1.9.1/plan-music-video.zip) を入手してください。まずChatGPTまたはCodexに「MV制作プランナー」を追加し、歌詞・歌詞SRT・正確な曲尺を渡します。4秒の試運転には本体ZIPだけで使えるカット表が入っています。[スキルの追加手順と最初の依頼例](docs/user-manual/quick-guide.md)

## ZIPから起動する

本体はリリースの **Assets → MV-Still-Studio-1.9.1-source.zip** です。Windows用の64ビット版Python 3.10以上を用意し、ZIPをすべて展開します。最初に **Setup.cmd**、続いて **Start.cmd** を開いてください。Studioがブラウザの `http://127.0.0.1:8196` に開きます。2回目からはStart.cmdだけで起動できます。

旧版から更新する場合は、Studioを終了し、新しいZIPを別フォルダーに展開してセットアップします。「プロジェクトを開く」から既存作品の `.mvproj` を選んでください。モデルは同じComfyUIのものを引き続き使えます。

`Setup.cmd` の途中で、LTX動画生成用のStudioノードをインストールするか聞かれます。**Enterで導入**に進み、使うComfyUIのフォルダーを指定します。導入後はそのComfyUIを再起動してください。後回しにする場合は **n または N を入力してEnter**。後から同じフォルダーの **Install_LTX_Nodes.cmd** で導入できます。

標準構成には完成動画用の超解像を2方式とも含めます。Real-ESRGANは **Install_RealESRGAN.cmd** で導入します。Kandinsky Video SR高速版は既定のComfyUIに導入すると、2倍・2.25倍・4倍を選べます。[導入手順・モデルの配置先](docs/user-manual/MODEL_INVENTORY.md)

## マニュアル

| やりたいこと | 読むもの |
| --- | --- |
| 何も入っていないPCから準備する | [環境構築　最小構成から標準構成まで](docs/user-manual/00-installation.md)。制作スキル・ComfyUI・モデルの導入と試運転、人物参照・顔補修・ボーカル分離・超解像の確認 |
| 自分の曲を使い、初めてMVを作る | [制作クイックマニュアル](docs/user-manual/index.html#quick-guide)。スキルに歌詞・SRTを渡し、1シーンを試して、全曲の本番MP4を保存するまで |
| まず4秒の素材でPCの生成環境を試す | [セットアップと試運転](GETTING_STARTED.md)。モデル8本の配置、Qwen Image 2.1、LTX 2.5の両パスと本番出力 |
| 使いたいモデルの導入を生成AIに相談する | [モデル・機能別の配置一覧（Markdown）](docs/user-manual/MODEL_INVENTORY.md)。このファイルを添付し、自分のComfyUIでの配置先を確認する |
| 歌唱ガイドのボーカル分離や、生成後の顔補修を使う | [標準構成の導入](docs/user-manual/00-installation.md#標準構成を仕上げる)。動画生成用ComfyUIに入れる顔補修の単独ノードと必要モデルを確認する |
| 制作中に個別の操作を調べる | [詳細ユーザーマニュアル・環境構築と制作6章](docs/user-manual/index.html)。採用、外部取り込み、スキルとの往復、再生成・復旧、超解像と結合 |
| 動画生成の困りごとから操作や追加機能を探す | [FAQ　動画制作のコツ](docs/user-manual/FAQ.md)。冒頭の顔崩れ、歌唱ガイド、顔補修、色調整、背景のぼけを保つ超解像など |

ZIPを展開したら、`docs/user-manual/index.html` をダブルクリックするとブラウザで読めます。Studioを起動する前でも開けます。GitHub上で読む場合は[Markdown版の目次](docs/user-manual/README.md)を使ってください。

**生成速度を調べる方へ**　「ツール → 生成診断」で、生成条件・総時間・取得できたメモリとログを確認できます。ノード・ステップごとの所要時間も記録するには、[Install_Diagnostics.cmd](Install_Diagnostics.cmd) を実行し、Studioを再起動して次のシーンを生成してください。

## ライセンス・出典

Studio本体、標準の `mv_studio_next` ノード、別配布の制作スキルはMITライセンスで配布します。著作権表示は `Copyright (c) 2026 cityedge` です。インストールしたノードには `custom_nodes/mv_studio_next/LICENSE`、スキルZIPには `plan-music-video/LICENSE` が入ります。標準構成で追加する顔補修ノード `mv_studio_face_fix` はApache License 2.0で、導入先にも原文が入ります。[MITライセンス全文](LICENSE) · [顔補修ノードのライセンス](src/MV_Still_Studio/comfy_nodes/mv_studio_face_fix/LICENSE)

LTX動画テンプレートにはVRGameDevGirl AI Video Builderのノード接続を一部引き継いでいます。参考元の出典と変更点、外部コンポーネントの扱いは第三者表示に記載しています。[第三者表示](THIRD_PARTY_NOTICES.md)

**English.** Extract the ZIP on Windows, run **Setup.cmd** once, then **Start.cmd**. Press **Enter** at the LTX prompt, specify your ComfyUI folder, then restart ComfyUI. To skip, type **n** or **N** and press Enter. You can install later with **Install_LTX_Nodes.cmd**. The minimum setup includes the planner skill and both LTX passes. Standard adds MSR, face repair, Demucs, Real-ESRGAN and Kandinsky fast. Follow the English instructions to render a four-second shot. The planner skill and sample project are separate downloads. Studio and its standard integration nodes use the MIT License. The standalone face repair nodes use Apache License 2.0. [Getting started](GETTING_STARTED.md#english-quick-start) · [MIT License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

**Try a finished music video first.** [Watch *Hoshikuzu Diary* with sound (32 seconds)](#まず完成したmvを試す). To explore its five scenes in Studio, extract the [sample ZIP (55.4 MB)](https://github.com/cityedge/mv-still-studio/releases/download/v1.1.0/Hoshikuzu_Diary_MV_Studio_Sample.zip), choose **Open project**, and select `hoshikuzu-diary-sample/星屑のダイアリー.mvproj`. Playback works without ComfyUI or any generation models.

In **1.9.1**, LTX 2.5 can render a final clip in eight steps at project resolution. When exporting mixed footage, choose a reference scene to re-encode only the scenes that need it. To mirror a single shot, open its color settings and enable the horizontal flip. [Release notes](CHANGELOG.md)

For your own song, download **plan-music-video.zip** from **Assets** on the same GitHub release. In ChatGPT, upload the ZIP via **Plugins → Skills → Create → Upload from your computer**, then select the planner with **@**. In Codex, extract the included folder into your workspace’s `.agents/skills/` and start your request with `$plan-music-video`. The planner ships with its own copy of the MIT License. [First project and handoff](GETTING_STARTED.md#english-quick-start)

For node and step timings, run **Install_Diagnostics.cmd** after setup, restart Studio, and check **Tools → Generation diagnostics** before your next generation.
