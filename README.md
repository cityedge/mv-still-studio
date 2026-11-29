# MV Still Studio 1.6.0

曲・歌詞・字幕からシーンごとに開始画像と動画を作り、1本のMVに仕上げるローカルアプリです。このソースにはStudioのブラウザ画面、Pythonサーバー、設定用ワークフロー、Studio用ComfyUIノードが含まれます。制作スキルとサンプル作品は別配布です。

## まず完成したMVを試す

「星屑のダイアリー」の完成MVをここで再生できます（音声付き・約32秒）。Studioで各シーンの作り方を見たい方は、動画の下の手順でサンプルを開いてください。

https://github.com/user-attachments/assets/20ffd2d1-3634-433b-b8f7-c92e9c2195b9

1. [「星屑のダイアリー」サンプルZIP（55.4 MB）](https://github.com/cityedge/mv-still-studio/releases/download/v1.1.0/Hoshikuzu_Diary_MV_Studio_Sample.zip) をダウンロードし、好きな場所にフォルダーごと展開します。
2. Studioを起動します。初めての方は[Studio本体ZIP](https://github.com/cityedge/mv-still-studio/releases/download/v1.6.0/MV-Still-Studio-1.6.0-source.zip)も展開し、`Setup.cmd`、`Start.cmd` の順に開きます。再生だけなら、セットアップ中のLTXノード導入は `N` でスキップできます。
3. Studioのホームで **「プロジェクトを開く」** を選び、展開先の `hoshikuzu-diary-sample/星屑のダイアリー.mvproj` を開きます。
4. タイムラインの **▶ 再生** を押すと、曲に合わせて全編を試写できます。シーンごとの「静止画」「動画」を切り替えると、開始画像と完成クリップも見比べられます。

## 1.6.0の新機能

- **動画生成の解像度を画面比から選ぶ**　LTX 2.3／2.5の動画生成設定で、横長・縦長・正方形など7種類の画面比から作品サイズを選べます。横長に1344×768、縦長に768×1344を追加しました。[解像度の設定](docs/user-manual/04-video.md#本番サイズとfpsを決める)
- **細部を残したいシーンだけMAXで生成する**　たとえば1344×768の作品なら、そのシーンの「LTX → 生成倍率」でMAXを選ぶと、第1パスを960×544、第2パスを1920×1088で生成し、1344×768のクリップとして保存します。[シーン別の生成倍率](docs/user-manual/04-video.md#プロジェクトとシーンのモデル)
- **歌のない区間にもリリックモーションを付ける**　制作スキルが、Studio用の `mv.srt` と同じ時刻で `jizura.srt` を作ります。間奏にはそのシーンに合う歌詞の一節やモチーフを、イントロやアウトロには曲名などを使えます。完成MVと `jizura.srt` をJIZURAに読み込みます。[字幕の使い分け](docs/user-manual/01-getting-started.md#カット割りを決めるまで)

## 自分の曲でMVを作る

LTX 2.3／2.5では、開始画像から動かすI2Vと、文章から場面を生成するT2Vをシーンごとに選べます。LTX 2.5では人物参照も使えます。導入するモデルを決めるときは、ホームの「導入環境」からモデル配置一覧を保存し、生成AIに渡して相談できます。

Windows 64ビット向けのプロトタイプ版です。開発基準はWindows 11 Home、RTX 5060 Ti 16 GBです。VRAM 8〜12 GBでのローカル生成は未検証です。外部で用意した動画を取り込んで結合する場合は、StudioとFFmpeg／ffprobeで制作できます。[開発機の詳細と用途別の必要環境](docs/user-manual/02-environment.md)

**自分の曲で始める方へ**　[1.6.0の制作スキルZIP](https://github.com/cityedge/mv-still-studio/releases/download/v1.6.0/plan-music-video.zip) を入手してください。まずChatGPTまたはCodexに「MV制作プランナー」を追加し、歌詞・歌詞SRT・正確な曲尺を渡します。4秒の試運転には本体ZIPだけで使えるカット表が入っています。[スキルの追加手順と最初の依頼例](docs/user-manual/quick-guide.md)

## ZIPから起動する

本体はリリースの **Assets → MV-Still-Studio-1.6.0-source.zip** です。Windows用の64ビット版Python 3.10以上を用意し、ZIPをすべて展開します。最初に **Setup.cmd**、続いて **Start.cmd** を開いてください。Studioがブラウザの `http://127.0.0.1:8196` に開きます。2回目からはStart.cmdだけで起動できます。

1.0.0〜1.5.0から更新する場合は、旧Studioを終了し、新しいZIPを別フォルダーに展開してセットアップします。「プロジェクトを開く」から既存作品の `.mvproj` を選んでください。モデルは同じComfyUIのものを引き続き使えます。

`Setup.cmd` の途中で、LTX動画生成用のStudioノードをインストールするか聞かれます。**Enterで導入**に進み、使うComfyUIのフォルダーを指定します。導入後はそのComfyUIを再起動してください。後回しにする場合は **n または N を入力してEnter**。後から同じフォルダーの **Install_LTX_Nodes.cmd** で導入できます。完成動画の超解像を使う方は、**Install_RealESRGAN.cmd** も実行します。

## マニュアル

| やりたいこと | 読むもの |
| --- | --- |
| 自分の曲を使い、初めてMVを作る | [制作クイックマニュアル](docs/user-manual/index.html#quick-guide)。スキルに歌詞・SRTを渡し、1シーンを試して、全曲の本番MP4を保存するまで |
| まず4秒の素材でPCの生成環境を試す | [セットアップと試運転](GETTING_STARTED.md)。モデル8本の配置、Qwen Image 2.1、LTX 2.5の両パスと本番出力 |
| 使いたいモデルの導入を生成AIに相談する | [モデル・機能別の配置一覧（Markdown）](docs/user-manual/MODEL_INVENTORY.md)。このファイルを添付し、自分のComfyUIでの配置先を確認する |
| 制作中に個別の操作を調べる | [詳細ユーザーマニュアル・全6章](docs/user-manual/index.html)。採用、外部取り込み、スキルとの往復、再生成・復旧、超解像と結合 |

ZIPを展開したら、`docs/user-manual/index.html` をダブルクリックするとブラウザで読めます。Studioを起動する前でも開けます。GitHub上で読む場合は[Markdown版の目次](docs/user-manual/README.md)を使ってください。

**生成速度を調べる方へ**　「ツール → 生成診断」で、生成条件・総時間・取得できたメモリとログを確認できます。ノード・ステップごとの所要時間も記録するには、[Install_Diagnostics.cmd](Install_Diagnostics.cmd) を実行し、Studioを再起動して次のシーンを生成してください。

## ライセンス・出典

Studio本体、同梱のStudio製ComfyUIノード、別配布の制作スキルはMITライセンスで配布します。著作権表示は `Copyright (c) 2026 cityedge` です。インストールしたノードには `custom_nodes/mv_studio_next/LICENSE`、スキルZIPには `plan-music-video/LICENSE` が入ります。[MITライセンス全文](LICENSE)

LTX動画テンプレートにはVRGameDevGirl AI Video Builderのノード接続を一部引き継いでいます。参考元の出典と変更点、外部コンポーネントの扱いは第三者表示に記載しています。[第三者表示](THIRD_PARTY_NOTICES.md)

**English.** Extract the ZIP on Windows, run **Setup.cmd** once, then **Start.cmd**. Press **Enter** at the LTX prompt, specify your ComfyUI folder, then restart ComfyUI. To skip, type **n** or **N** and press Enter. You can install later with **Install_LTX_Nodes.cmd**. For optional upscaling, run **Install_RealESRGAN.cmd**. Follow the model table and the English instructions to render a four-second shot. The planner skill and sample project are separate downloads. Studio and its bundled custom nodes are distributed under the MIT License. [Getting started](GETTING_STARTED.md#english-quick-start) · [MIT License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

**Try a finished music video first.** [Watch *Hoshikuzu Diary* with sound (32 seconds)](#まず完成したmvを試す). To explore its five scenes in Studio, extract the [sample ZIP (55.4 MB)](https://github.com/cityedge/mv-still-studio/releases/download/v1.1.0/Hoshikuzu_Diary_MV_Studio_Sample.zip), choose **Open project**, and select `hoshikuzu-diary-sample/星屑のダイアリー.mvproj`. Playback works without ComfyUI or any generation models.

In **1.6.0**, choose an LTX video resolution by aspect ratio and use **MAX** on individual shots. Finished clips return to the project size. The updated planner exports `mv.srt` for Studio and `jizura.srt` for lyric motion. Both follow the same timeline, with song-specific text in instrumental sections of the JIZURA file. [Release notes](CHANGELOG.md)

For your own song, download **plan-music-video.zip** from **Assets** on the same GitHub release. In ChatGPT, upload the ZIP via **Plugins → Skills → Create → Upload from your computer**, then select the planner with **@**. In Codex, extract the included folder into your workspace’s `.agents/skills/` and start your request with `$plan-music-video`. The planner ships with its own copy of the MIT License. [First project and handoff](GETTING_STARTED.md#english-quick-start)

For node and step timings, run **Install_Diagnostics.cmd** after setup, restart Studio, and check **Tools → Generation diagnostics** before your next generation.
