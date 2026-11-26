# MV Still Studio 1.0.0

曲・歌詞・字幕からシーンごとに開始画像と動画を作り、1本のMVに仕上げるローカルアプリです。このソースにはStudioのブラウザ画面、Pythonサーバー、設定用ワークフロー、Studio用ComfyUIノードが含まれます。制作スキルとサンプル作品は別配布です。

**1.0.0は初めて公開するプロトタイプ版です。** 対象はWindows 64ビットです。Windows 11 Home、RTX 5060 Ti 16GB、ComfyUI 0.37.0を使い、Qwen Image 2.1での静止画生成からLTX 2.5での仕上げ・本番MP4出力までを確認しました。外部で用意した動画を取り込んで結合する場合は、StudioとFFmpeg／ffprobeで制作できます。VRAM 8〜12GBでのローカル生成は未検証です。[開発機の詳細と用途別の必要環境](docs/user-manual/02-environment.md) · [初版の機能・検証範囲・既知の制限](CHANGELOG.md)

**自分の曲で始める方へ**　本体と同じGitHubリリースの **Assets** から **`plan-music-video.zip`** を入手してください。まずChatGPTまたはCodexに「MV制作プランナー」を追加し、歌詞・歌詞SRT・正確な曲尺を渡します。4秒の試運転には本体ZIPだけで使えるカット表が入っています。[スキルの追加手順と最初の依頼例](docs/user-manual/quick-guide.md)

## ZIPから起動する

本体はリリースの **Assets → MV-Still-Studio-1.0.0-source.zip** です。Windows用の64ビット版Python 3.10以上を用意し、ZIPをすべて展開します。最初に **Setup.cmd**、続いて **Start.cmd** を開いてください。Studioがブラウザの `http://127.0.0.1:8196` に開きます。2回目からはStart.cmdだけで起動できます。

`Setup.cmd` の途中で、LTX動画生成用のStudioノードをインストールするか聞かれます。**Enterで導入**に進み、使うComfyUIのフォルダーを指定します。導入後はそのComfyUIを再起動してください。後回しにする場合は **n または N を入力してEnter**。後から同じフォルダーの **Install_LTX_Nodes.cmd** で導入できます。完成動画の超解像を使う方は、**Install_RealESRGAN.cmd** も実行します。

## マニュアル

| やりたいこと | 読むもの |
| --- | --- |
| 自分の曲を使い、初めてMVを作る | [制作クイックマニュアル](docs/user-manual/index.html#quick-guide)。スキルに歌詞・SRTを渡し、1シーンを試して、全曲の本番MP4を保存するまで |
| まず4秒の素材でPCの生成環境を試す | [セットアップと試運転](GETTING_STARTED.md)。モデル8本の配置、Qwen Image 2.1、LTX 2.5の両パスと本番出力 |
| 制作中に個別の操作を調べる | [詳細ユーザーマニュアル・全6章](docs/user-manual/index.html)。採用、外部取り込み、スキルとの往復、再生成・復旧、超解像と結合 |

ZIPを展開したら、`docs/user-manual/index.html` をダブルクリックするとブラウザで読めます。Studioを起動する前でも開けます。GitHub上で読む場合は[Markdown版の目次](docs/user-manual/README.md)を使ってください。

別配布のサンプルを見たい場合は、作品ZIPを別の場所に展開し、ホームの「プロジェクトを開く」で `.mvproj` を選びます。

**生成速度を調べる方へ**　「ツール → 生成診断」で、生成条件・総時間・取得できたメモリとログを確認できます。ノード・ステップごとの所要時間も記録するには、[Install_Diagnostics.cmd](Install_Diagnostics.cmd) を実行し、Studioを再起動して次のシーンを生成してください。

## ライセンス・出典

Studio本体、同梱のStudio製ComfyUIノード、別配布の制作スキルはMITライセンスで配布します。著作権表示は `Copyright (c) 2026 cityedge` です。インストールしたノードには `custom_nodes/mv_studio_next/LICENSE`、スキルZIPには `plan-music-video/LICENSE` が入ります。[MITライセンス全文](LICENSE)

LTX動画テンプレートにはVRGameDevGirl AI Video Builderのノード接続を一部引き継いでいます。参考元の出典と変更点、外部コンポーネントの扱いは第三者表示に記載しています。[第三者表示](THIRD_PARTY_NOTICES.md)

**English.** Extract the ZIP on Windows, run **Setup.cmd** once, then **Start.cmd**. Press **Enter** at the LTX prompt, specify your ComfyUI folder, then restart ComfyUI. To skip, type **n** or **N** and press Enter. You can install later with **Install_LTX_Nodes.cmd**. For optional upscaling, run **Install_RealESRGAN.cmd**. Follow the model table and the English instructions to render a four-second shot. The planner skill and sample project are separate downloads. Studio and its bundled custom nodes are distributed under the MIT License. [Getting started](GETTING_STARTED.md#english-quick-start) · [MIT License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

Version **1.0.0** is the first public prototype, targeting 64-bit Windows. The release workflow was tested on Windows 11 Home with an RTX 5060 Ti 16 GB and ComfyUI 0.37.0. Local generation on 8–12 GB GPUs has not been verified. Projects made from imported media can be completed with Studio and FFmpeg/ffprobe without running ComfyUI. [Release notes](CHANGELOG.md)

For your own song, download **plan-music-video.zip** from **Assets** on the same GitHub release. In ChatGPT, upload the ZIP via **Plugins → Skills → Create → Upload from your computer**, then select the planner with **@**. In Codex, extract the included folder into your workspace’s `.agents/skills/` and start your request with `$plan-music-video`. The planner ships with its own copy of the MIT License. [First project and handoff](GETTING_STARTED.md#english-quick-start)

For node and step timings, run **Install_Diagnostics.cmd** after setup, restart Studio, and check **Tools → Generation diagnostics** before your next generation.
