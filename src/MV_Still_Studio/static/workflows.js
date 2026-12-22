"use strict";

function animaEffective(defaults, local, method) {
  const selected = {...defaults, ...local};
  if (method === "with_reference") return selected.adapter === "snapref" ? "SnapRef v2a" : "Ref-Adapter v2";
  const preset = state.anima_loras?.[selected.lora?.id] || selected.lora;
  return preset ? preset.name + " · " + preset.strength : tr("LoRAなし", "No LoRA");
}

function enhancerName(profile, preset) {
  if (!preset || preset === "off") return tr("オフ", "Off");
  if (preset === "custom") return tr("自由な指示", "Custom instruction");
  const entry = state.enhancer_presets?.[profile]?.[preset];
  return entry ? tr(entry[0], entry[1]) : preset;
}

function enhancerFields(parent, profile, initial, inherited, isScene) {
  const presets = state.enhancer_presets?.[profile] || {};
  const panel = el("div");
  parent.append(panel);
  const mode = field(panel, tr("プロンプトエンハンサー", "Prompt enhancer"), "", "select");
  if (isScene) mode.append(option("", tr("作品設定を使う", "Use project setting") + " (" + enhancerName(profile, inherited?.preset) + ")"));
  for (const key of ["off", ...Object.keys(presets), "custom"]) mode.append(option(key, enhancerName(profile, key)));
  mode.value = initial?.preset || (isScene ? "" : "off");
  const instruction = field(panel, tr("エンハンサーへの指示", "Enhancer instruction"), "", "textarea");
  const drafts = new Map();
  if (initial?.instruction) drafts.set(initial.preset, initial.instruction);
  function refreshInstruction() {
    const key = mode.value;
    const effective = key || inherited?.preset || "off";
    instruction.parentElement.hidden = effective === "off";
    instruction.readOnly = !key;
    instruction.value = key ? drafts.get(key) ?? presets[key]?.[2] ?? ""
      : inherited?.instruction ?? presets[effective]?.[2] ?? "";
  }
  instruction.oninput = () => drafts.set(mode.value, instruction.value);
  mode.onchange = refreshInstruction;
  refreshInstruction();
  return {panel, value() {
    if (!mode.value) return null;
    if (mode.value === "off") return {preset:"off"};
    if (!instruction.value.trim()) throw Error(tr("エンハンサーへの指示を入力してください", "Enter an enhancer instruction"));
    return {preset:mode.value, instruction:instruction.value.trim()};
  }};
}

function enhancementDetails(parent, profile, setting, result, editResult) {
  if (!setting) return;
  parent.append(el("strong","grouphead",tr("プロンプトエンハンサー","Prompt enhancer")+" · "+enhancerName(profile,setting.preset)
    +(result?.encoder ? " · "+result.encoder : "")),
    el("p","meta",setting.instruction));
  for (const [text, label] of [[result, tr("生成に使ったプロンプト","Prompt used for generation")],
                              [editResult, tr("編集に使ったプロンプト","Prompt used for editing")]]) {
    if (!text) continue;
    parent.append(el("strong","grouphead",label),el("p","meta",text.prompt));
    if (text.status === "original") {
      const reasons = {empty:tr("空の応答","Empty response"), format:tr("応答の形式","Invalid response format"),
        echo:tr("元文の反復","Repeated original"), reference:tr("参照番号の変更","Changed reference labels")};
      parent.append(el("p","info",tr("元文を使用","Used original prompt")+" · "+(reasons[text.reason] || text.reason)));
    }
  }
}

function animaSelectionFields(parent, initial, isScene) {
  const defaults = state.configs?.[ANIMA]?.anima_defaults || {};
  const adapter = field(parent, tr("人物参照の方式", "Reference adapter"), "", "select");
  const lora = field(parent, tr("参照なしで使うLoRA", "LoRA for text-to-image"), "", "select");
  const inherit = method => tr("作品設定を使う", "Use project setting") + " (" + animaEffective(defaults, {}, method) + ")";
  if (isScene) {
    adapter.append(option("", inherit("with_reference")));
    lora.append(option("", inherit("direct")));
  }
  adapter.append(option("ref_adapter", "Ref-Adapter v2"), option("snapref", "SnapRef v2a"));
  adapter.value = initial.adapter || (isScene ? "" : "ref_adapter");
  const library = {...state.anima_loras};
  lora.append(option("none", tr("LoRAなし", "No LoRA")));
  if (initial.lora && !library[initial.lora.id]) library[initial.lora.id] = initial.lora;
  for (const [id, preset] of Object.entries(library).sort((a,b)=>a[1].name.localeCompare(b[1].name))) {
    const saved = state.anima_loras?.[id] ? "" : tr("（作品に保存済み）", " (project copy)");
    lora.append(option(id, preset.name + " · " + preset.strength + saved));
  }
  lora.value = initial.lora?.id || (isScene && !Object.hasOwn(initial,"lora") ? "" : "none");
  const enhancer = enhancerFields(parent, ANIMA, initial.enhancer, defaults.enhancer, isScene);
  return {
    show(profile,method) {
      adapter.parentElement.hidden = profile !== ANIMA || method !== "with_reference";
      lora.parentElement.hidden = profile !== ANIMA || method !== "direct";
      enhancer.panel.hidden = profile !== ANIMA;
    },
    value() {
      const result = {};
      if (adapter.value) result.adapter = adapter.value;
      if (lora.value) result.lora = lora.value === "none" ? null : {...library[lora.value], id:lora.value};
      const selected = enhancer.value();
      if (selected) result.enhancer = selected;
      return result;
    }
  };
}

function animaProjectControls(p, config) {
  const initial = config.anima_defaults || {};
  p.append(el("h3","",tr("Animaの作品設定","Project Anima settings")));
  const controls = animaSelectionFields(p, initial, false);
  actions(p, btn(tr("LoRAを管理","Manage LoRAs"), () => animaLibraryDialog()),
    btn(tr("作品設定を保存","Save project settings"), async () => {
      await act("anima-defaults", {original:initial, selection:controls.value()});
      await refresh(true); settings(ANIMA); toast(t("saved"));
    }));
}

async function animaLibraryDialog(selected = "") {
  const p = openDlg(tr("Anima · LoRA登録", "Anima · LoRA library"));
  const library = state.anima_loras || {};
  const choice = field(p,tr("Studio共通の登録LoRA","Studio LoRA presets"),"","select");
  choice.append(option("",tr("新規登録","New preset")));
  for (const [id, item] of Object.entries(library)) choice.append(option(id,item.name));
  choice.value = selected;
  const original = library[selected] || null;
  choice.onchange = () => animaLibraryDialog(choice.value);
  const name = field(p,tr("登録名","Preset name"),original?.name);
  const file = field(p,tr("ComfyUIのLoRAファイル","ComfyUI LoRA file"),"","select");
  file.append(option("",tr("ファイルを選択","Choose a file")));
  if (original) file.append(option(original.file,original.file));
  file.value = original?.file || "";
  const trigger = field(p,tr("トリガーワード（任意）","Trigger words (optional)"), original?.trigger);
  const strength = field(p,tr("強度","Strength"),String(original?.strength ?? 1));
  strength.type="number"; strength.step="any"; strength.min="-100"; strength.max="100";
  p.append(el("p","info",tr("登録内容はこのPCの作品で共用します。選択した設定のコピーも作品に保存されます。",
    "Presets are shared on this PC. Each project keeps a copy of its selected presets.")));
  const status=el("p","info",tr("接続先のファイルを確認中…","Checking files on the server…")); p.append(status);
  const buttons=[btn(tr("作品設定へ","Project settings"),()=>settings(ANIMA))];
  if (original) buttons.push(btn(tr("登録を削除","Delete preset"),async()=>{
    if (!confirm(tr("共通の登録を削除しますか？ 作品に保存した設定は引き続き使えます。","Remove this shared preset? Projects retain their saved selections."))) return;
    await act("anima-library",{id:selected,original,delete:true});
    await refresh(true); await animaLibraryDialog();
  }));
  buttons.push(btn(t("save"),async()=>{
    if (!name.value.trim() || !file.value || !strength.value.trim() || !strength.reportValidity())
      throw Error(tr("登録名、ファイル、強度を確認してください","Check the name, file, and strength"));
    const r=await act("anima-library",{id:selected,original,preset:{name:name.value,file:file.value,trigger:trigger.value,strength:Number(strength.value)}});
    await refresh(true); await animaLibraryDialog(r.id); toast(t("saved"));
  },"primary"));
  actions(p,...buttons);
  try {
    const data=await act("anima-files");
    if (!file.isConnected) return;
    for (const item of data.files) if (item!==original?.file) file.append(option(item,item));
    status.textContent=data.url+" · "+data.files.length+tr("ファイル"," files");
  } catch (error) { status.textContent=error.message; }
}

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
    "LTXのお試し生成には、同梱のInstall_LTX_Nodes.cmdで試運転ノードを導入してください。本番サイズ・FPSはこの画面で管理します。ワークフローのSeedは試運転用です。第2パスSeedは生成時に指定しなければ毎回ランダムです。",
    "Install the bundled trial node using Install_LTX_Nodes.cmd. Production resolution and FPS remain in this dialog. Workflow seeds are for trials. Pass 2 uses a new random seed unless specified at generation.")));
  const variant = field(panel, tr("ワークフローの構成", "Workflow configuration"), "", "select");
  variant.append(option("standard", hidream ? "HiDream-O1 Full · FP8 / BF16" : anima ? "Anima Base · Safetensors" :
    target === "ltx23" ? tr("標準 · INT8 ConvRot（Safetensors）", "Standard · INT8 ConvRot (Safetensors)") : "Safetensors"));
  if (!hidream && !anima && target !== "ltx25") variant.append(option("gguf",
    video ? tr("旧構成 · GGUF + Sikaworld", "Legacy · GGUF + Sikaworld") : tr("GGUF（拡散モデルのみ）", "GGUF (diffusion model only)")));
  if (target === "ltx23") panel.append(el("p", "info", tr(
    "標準は拡散モデルとGemma 3がともにINT8 ConvRotです。旧構成にはComfyUI-GGUFが必要です。選択は書き出し用です。保存したJSONを読み込み、適用すると新規生成に反映されます。",
    "The standard workflow uses INT8 ConvRot for both the diffusion model and Gemma 3. Legacy requires ComfyUI-GGUF. This choice controls export. Import and apply the saved JSON to change future generations.")));
  if (target === ORIGINAL) panel.append(el("p", "info", tr(
    "初代Qwenの標準はFP8本体とLightning 4-step V2.0 LoRAです。GGUFを選んでも、テキストエンコーダー、VAE、Lightning LoRAは共通です。",
    "Original Qwen defaults to an FP8 diffusion model with the Lightning 4-step V2.0 LoRA. The GGUF variant uses the same text encoder, VAE and Lightning LoRA.")));
  variant.value = config.workflow_settings?.variant || "standard";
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
    if (!anima) panel.append(el("p", "info", tr(
      "T2I・I2Iは同じモデルを使います。どちらの試運転ファイルにも、両方の生成設定が含まれます。",
      "T2I and I2I share one model. Either trial file includes settings for both operations.")));
  }
  if (hidream) panel.append(el("p", "info", tr(
    "HiDream-O1 Fullのお試し対応です。初期値はFP8、2560×1440・40ステップ。参照I2IはRTX 5060 Ti 16GBで約8分16秒でした。1024×576のI2Iはノイズ状になったため、まず初期解像度で試してください。幅・高さは32の倍数です。I2Iは元画像（900）と人物参照（10）を選択します。Dev版は未対応です。",
    "HiDream-O1 Full trial defaults to FP8, 2560×1440 and 40 steps. Reference I2I took about 8m 16s on RTX 5060 Ti 16GB. I2I at 1024×576 produced noise; start with the default resolution. Dimensions must be divisible by 32. Select a base image (900) and a person reference (10) for I2I. Dev is not supported.")));
  if (anima) panel.append(el("p", "info", tr(
    "基本パラメータを試します。T2IはAnima単体、参照I2Iは作品設定の参照方式で試運転します。人物参照にはComfyUI-Anima-Ref-Adapterと選んだ方式の重みが必要です。",
    "Test base parameters with plain T2I or the project’s reference adapter for I2I. Reference images require ComfyUI-Anima-Ref-Adapter and the selected adapter weights.")));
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
    : tr("現在の生成設定", "Current generation settings")));
  const summary = el("pre", "recipe");
  const model = video ? config.options || {} : config;
  summary.textContent = [(video ? model.diffusion_model_name : model.ckpt_name || model.unet_name) || tr("モデル自動検出", "Automatic model selection"),
    model.clip_name || model.clip_name1, model.clip_name2, model.vae_name, anima && config.anima_defaults?.adapter === "snapref" ? "SnapRef v2a" : anima ? model.lora_name : ""].filter(Boolean).join("\n");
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
