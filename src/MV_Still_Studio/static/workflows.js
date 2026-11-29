"use strict";

function workflowControls(panel, target, url, config, reopen) {
  const video = target === "ltx23" || target === "ltx25";
  const hidream = target === "hidream-o1-comfy";
  const anima = target === "anima-comfy";
  panel.append(el("h3", "", tr("生成設定ワークフロー", "Generation settings workflow")));
  panel.append(el("p", "info", tr(
    "①書き出す → ②ComfyUIでモデル・パラメータを選び、お試し生成 → ③通常のJSON保存 → ④ここで読み込む。ノードや配線の変更は取り込めません。",
    "Export → open in ComfyUI, select models and parameters, and run a trial → save as normal workflow JSON → import here. Nodes and connections must stay unchanged.")));
  panel.append(el("p", "info", tr(
    "試運転用の素材・プロンプト・保存先は本番に取り込みません。書き出しと適用時はComfyUIを起動してください。",
    "Trial materials, prompts and output paths are ignored. ComfyUI must be running when exporting or applying settings.")));
  if (video) panel.append(el("p", "info", tr(
    "LTXのお試し生成には、同梱のInstall_LTX_Nodes.cmdで試運転ノードを導入してください。本番サイズ・FPSはこの画面で管理します。第1パスSeedは試運転専用、第2パスSeedは生成設定に取り込みます。",
    "Install the bundled trial node using Install_LTX_Nodes.cmd. Production resolution and FPS remain in this dialog. The first-pass seed is trial-only; the second-pass seed is imported.")));
  const variant = field(panel, tr("ワークフローの構成", "Workflow configuration"), "", "select");
  variant.append(option("standard", hidream ? "HiDream-O1 Full · FP8 / BF16" : anima ? "Anima Base · Safetensors + Ref Adapter v2" : "Safetensors"));
  if (!hidream && !anima && target !== "ltx25") variant.append(option("gguf",
    video ? "GGUF" : tr("GGUF（拡散モデルのみ）", "GGUF (diffusion model only)")));
  if (target === ORIGINAL) panel.append(el("p", "info", tr(
    "初代Qwenの標準はFP8本体とLightning 4-step V2.0 LoRAです。GGUFを選んでも、テキストエンコーダー、VAE、Lightning LoRAは共通です。",
    "Original Qwen defaults to an FP8 diffusion model with the Lightning 4-step V2.0 LoRA. The GGUF variant uses the same text encoder, VAE and Lightning LoRA.")));
  variant.value = config.workflow_settings?.variant || (video && config.options?.use_gguf_model !== false ? "gguf" : "standard");
  let trial;
  if (target === "ltx25") {
    trial = field(panel, tr("お試し生成の方式", "Trial operation"), "", "select");
    trial.append(option("i2v", tr("通常のI2V", "Standard I2V")), option("i2v_msr", tr("人物参照MSR（追加導入が必要）", "Character reference MSR (optional install)")));
    panel.append(el("p", "info", tr("MSRの標準はLoRA 1.0、第1パスのGuide 0.4、第2パスのGuide 0.6です。作品全体の値はMSR設定ワークフローで、シーンごとの参照画像とGuide強度は「人物参照」で設定します。",
      "MSR defaults to LoRA 1.0, pass 1 guide 0.4, and pass 2 guide 0.6. Use the MSR settings workflow for project values and Character reference for each scene’s image and guide strengths.")));
  }
  if (target === "qwen21-comfy" || hidream || anima) {
    trial = field(panel, tr("お試し生成の方式", "Trial operation"), "", "select");
    trial.append(option("t2i", "T2I"), option("i2i", "I2I"));
    trial.value = "t2i";
    panel.append(el("p", "info", tr(
      "T2I・I2Iは同じモデルを使います。どちらの試運転ファイルにも、両方の生成設定が含まれます。",
      "T2I and I2I share one model. Either trial file includes settings for both operations.")));
  }
  if (hidream) panel.append(el("p", "info", tr(
    "HiDream-O1 Fullのお試し対応です。初期値はFP8、2560×1440・40ステップ。参照I2IはRTX 5060 Ti 16GBで約8分16秒でした。1024×576のI2Iはノイズ状になったため、まず初期解像度で試してください。幅・高さは32の倍数です。I2Iは元画像（900）と人物参照（10）を選択します。Dev版は未対応です。",
    "HiDream-O1 Full trial defaults to FP8, 2560×1440 and 40 steps. Reference I2I took about 8m 16s on RTX 5060 Ti 16GB. I2I at 1024×576 produced noise; start with the default resolution. Dimensions must be divisible by 32. Select a base image (900) and a person reference (10) for I2I. Dev is not supported.")));
  if (anima) panel.append(el("p", "info", tr(
    "Anima Base v1.0とQwen3 0.6Bを使用します。参照I2IにはComfyUI-Anima-Ref-Adapterとv2の重みが必要です。初期値は1280×720・30ステップ。人物参照1枚と完成場面の指示から直接生成します。設定内の人物参照（10）を選び、参照I2I用プロンプト（11）を編集して試せます。",
    "Uses Anima Base v1.0 and Qwen3 0.6B. Reference I2I requires ComfyUI-Anima-Ref-Adapter and its v2 weights. Defaults: 1280×720, 30 steps. Generate directly from one character reference and a scene description. Select the character image (10) and edit the reference-I2I prompt (11) in the exported workflow.")));
  let slots;
  if (video) {
    slots = field(panel, tr("LoRAの枠数", "LoRA slots"), "", "select");
    for (let i = 0; i <= 20; i++) slots.append(option(String(i), String(i)));
    slots.value = String((config.options?.use_custom_loras || config.options?.use_loras)
      ? config.options?.lora_count ?? config.options?.loras?.length ?? 0 : 0);
  }
  const saved = config.workflow_settings;
  panel.append(el("p", "info", saved
    ? tr("読み込み済みの設定を使用中", "Using imported settings")
    : tr("従来の設定を使用中。書き出すワークフローに引き継ぎます。", "Using existing settings; they will be included in the exported workflow.")));
  const summary = el("pre", "recipe");
  const model = video ? config.options || {} : config;
  summary.textContent = [(video ? (model.use_gguf_model ? model.unet_name : model.diffusion_model_name) : model.ckpt_name || model.unet_name) || tr("モデル自動検出", "Automatic model selection"),
    model.clip_name || model.clip_name1, model.vae_name, anima ? model.lora_name : ""].filter(Boolean).join("\n");
  panel.append(summary);
  const review = el("div", "workflow-review");
  const payload = () => ({pid, target, url: url.value.trim()});
  actions(panel, btn(tr("設定ワークフローを書き出す", "Export settings workflow"), async () => {
    const result = await request("/api/workflow/export", {...payload(), variant: variant.value,
      trial: trial?.value || (video ? "i2v" : "t2i"), lora_count: Number(slots?.value || 0), language: en ? "en" : "ja"});
    if(result.path){savedFile(result.path);return;}
    const blob = new Blob([JSON.stringify(result.workflow, null, 2)], {type: "application/json"});
    const a = el("a");
    a.href = URL.createObjectURL(blob); a.download = result.filename; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    toast(tr("ComfyUIで開いて設定してください", "Open the workflow in ComfyUI to configure it"));
  }));
  localFile(panel, tr("保存した設定ワークフローを読み込む", "Import saved settings workflow"), ".json", async file => {
    review.replaceChildren();
    const workflow = JSON.parse(await file.text());
    const scope = payload();
    const result = await request("/api/workflow/inspect", {...scope, workflow});
    review.replaceChildren();
    review.append(el("h3", "", tr("取り込む設定", "Settings to apply")),
      el("p", "info", tr("構造の照合に合格しました。適用時に接続先のモデルも確認します。",
                        "Structure checked. Applying will also verify models on the selected server.")));
    const values = el("pre", "recipe");
    values.textContent = Object.entries(result.summary).map(([key, value]) =>
      key.replace(/^node:/, "").replace(/^\d+(?::\d+)?\./, "") + ": " + String(value)).join("\n");
    review.append(values);
    actions(review, btn(tr("この設定を適用", "Apply these settings"), async () => {
      await request("/api/workflow/apply", {...scope, workflow, revision: result.revision});
      verified = false;
      await refresh(true);
      reopen();
      toast(tr("設定を取り込みました", "Settings imported"));
    }, "primary"));
  });
  panel.append(review);
}
