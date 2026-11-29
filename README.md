# MV Still Studio 1.5.0

曲・歌詞・字幕からシーンごとに開始画像と動画を作り、1本のMVに仕上げるローカルアプリです。このソースにはStudioのブラウザ画面、Pythonサーバー、設定用ワークフロー、Studio用ComfyUIノードが含まれます。制作スキルとサンプル作品は別配布です。

## まず完成したMVを試す

「星屑のダイアリー」の完成MVをここで再生できます（音声付き・約32秒）。Studioで各シーンの作り方を見たい方は、動画の下の手順でサンプルを開いてください。

https://github.com/user-attachments/assets/20ffd2d1-3634-433b-b8f7-c92e9c2195b9

1. [「星屑のダイアリー」サンプルZIP（55.4 MB）](https://github.com/cityedge/mv-still-studio/releases/download/v1.1.0/Hoshikuzu_Diary_MV_Studio_Sample.zip) をダウンロードし、好きな場所にフォルダーごと展開します。
2. Studioを起動します。初めての方は[Studio本体ZIP](https://github.com/cityedge/mv-still-studio/releases/download/v1.5.0/MV-Still-Studio-1.5.0-source.zip)も展開し、`Setup.cmd`、`Start.cmd` の順に開きます。再生だけなら、セットアップ中のLTXノード導入は `N` でスキップできます。
3. Studioのホームで **「プロジェクトを開く」** を選び、展開先の `hoshikuzu-diary-sample/星屑のダイアリー.mvproj` を開きます。
4. タイムラインの **▶ 再生** を押すと、曲に合わせて全編を試写できます。シーンごとの「静止画」「動画」を切り替えると、開始画像と完成クリップも見比べられます。

## 1.5.0の新機能

- **以前のクリップのSeedで再生成する**　動画の詳細からSeedをコピーし、生成確認画面の「Seed設定」でシーンごとに貼り付けられます。保存済みの1パスを仕上げるときは、第2パスのSeedだけを変えて見比べられます。[Seedの操作](docs/user-manual/04-video.md#以前のクリップと同じseedを使う)
- **スキルで決めた人物参照をStudioに引き継ぐ**　カット表や差分を読むと、指定したシーンに顔画像を割り当ててLTX 2.5のMSRを有効にします。シーンで直接画像を登録・変更した場合も有効になります。Guide強度の標準値は第1パス0.4、第2パス0.6です。[人物参照の設定](docs/user-manual/04-video.md#動画で人物を参照する)
- **外部で作った素材をカットに戻す**　制作スキルが各プロンプトに `C001.png` や `C001.mp4` のような保存名を添えます。Studioでフォルダーを取り込み、対応表を確認して、使いたい候補を採用できます。[フォルダー取り込み](docs/user-manual/03-stills-and-preview.md#外部で作った静止画動画をシーンに使う)
- **タイムラインでT2Vのシーンを見つける**　開始画像がないシーンは、プレビューに使う動画の先頭フレームをシーンブロックに表示します。[タイムライン](docs/user-manual/03-stills-and-preview.md#タイムラインで再生する)
- **タイムアウト後に完成動画を回収する**　動画候補の「失敗」を開いて「生成済みの動画を探す」を押すと、すでに生成が終わっているMP4を確認して同じ候補に戻せます。[回収の手順](docs/user-manual/04-video.md#通信が切れたときに完成動画を回収する)

## 自分の曲でMVを作る

全身ショットなど顔が小さく映るシーンでは、動画タブの **LTXボタン → 生成倍率** で通常・1.5倍・2倍から選べます。1.5倍は作品の幅・高さがともに128の倍数のときに使えます。仕上げは作品サイズに縮小するため、通常倍率のシーンと同じ寸法で結合できます。保存済みの1パスは、生成時の倍率で再開できます。[動画生成の操作](docs/user-manual/04-video.md)

LTX 2.3／2.5では、開始画像から動かすI2Vと、文章から場面を生成するT2Vをシーンごとに選べます。LTX 2.5では人物参照も使えます。導入するモデルを決めるときは、ホームの「導入環境」からモデル配置一覧を保存し、生成AIに渡して相談できます。

Windows 64ビット向けのプロトタイプ版です。開発基準はWindows 11 Home、RTX 5060 Ti 16 GBです。VRAM 8〜12 GBでのローカル生成は未検証です。外部で用意した動画を取り込んで結合する場合は、StudioとFFmpeg／ffprobeで制作できます。[開発機の詳細と用途別の必要環境](docs/user-manual/02-environment.md)

**自分の曲で始める方へ**　[1.5.0の制作スキルZIP](https://github.com/cityedge/mv-still-studio/releases/download/v1.5.0/plan-music-video.zip) を入手してください。まずChatGPTまたはCodexに「MV制作プランナー」を追加し、歌詞・歌詞SRT・正確な曲尺を渡します。4秒の試運転には本体ZIPだけで使えるカット表が入っています。[スキルの追加手順と最初の依頼例](docs/user-manual/quick-guide.md)

## ZIPから起動する

本体はリリースの **Assets → MV-Still-Studio-1.5.0-source.zip** です。Windows用の64ビット版Python 3.10以上を用意し、ZIPをすべて展開します。最初に **Setup.cmd**、続いて **Start.cmd** を開いてください。Studioがブラウザの `http://127.0.0.1:8196` に開きます。2回目からはStart.cmdだけで起動できます。

1.0.0〜1.4.0から更新する場合は、旧Studioを終了し、新しいZIPを別フォルダーに展開してセットアップします。「プロジェクトを開く」から既存作品の `.mvproj` を選んでください。モデルは同じComfyUIのものを引き続き使えます。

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

In **1.5.0**, copy a clip’s seed and reuse it per scene or pass. The planner can assign an MSR reference to each scene and suggest filenames for externally produced media. Timeline blocks show the first video frame when a scene has no still. If Studio reports a failed clip after a timeout, open the clip to look for its completed video in ComfyUI. [Release notes](CHANGELOG.md)

For your own song, download **plan-music-video.zip** from **Assets** on the same GitHub release. In ChatGPT, upload the ZIP via **Plugins → Skills → Create → Upload from your computer**, then select the planner with **@**. In Codex, extract the included folder into your workspace’s `.agents/skills/` and start your request with `$plan-music-video`. The planner ships with its own copy of the MIT License. [First project and handoff](GETTING_STARTED.md#english-quick-start)

For node and step timings, run **Install_Diagnostics.cmd** after setup, restart Studio, and check **Tools → Generation diagnostics** before your next generation.
