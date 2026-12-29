"use strict";

function isQwenRepair(repair) {
  return ["qwen21-ltx23", "qwen21-ltx25"].includes(repair.method);
}

function faceRepairButton(scene, clip) {
  const prior = scene.clips.find(c => c.repair?.source === clip.job)?.repair;
  const button = btn(tr("顔を補修", "Repair face"), () => faceRepairDialog(scene, clip, prior));
  button.disabled = !!state.project?.readonly || clip.status !== "done";
  return button;
}

function repairFields() {
  return [
    ["qwen_denoise", tr("Qwenの描き直し強度", "Qwen redraw strength"), 1, 0.05, 1, 0.01],
    ["anchor_strength", tr("LTXの補修画像の反映度", "LTX repaired frame strength"), 0.5, 0, 1, 0.01],
    ["detection_confidence", tr("顔検出の信頼度", "Detection confidence"), 0.4, 0.1, 0.99, 0.01],
    ["crop_padding", tr("顔の周囲の余白", "Crop padding"), 0.15, 0, 1.5, 0.01],
    ["feather_pixels", tr("境界のぼかし（px）", "Edge feather (px)"), 18, 0, 256, 1],
    ["color_match", tr("元映像への色合わせ", "Color match"), 0.65, 0, 1, 0.01]
  ];
}

function repairedClipDialog(scene, clip) {
  const p = openDlg(scene.id + " · " + tr("顔補修", "Face repair"));
  const r = clip.repair;
  videoDetailProgress(p,scene,clip,"clips");
  if (clip.status === "done" && !clip.missing_file) {
    mediaPlayer(p, videoSrc(clip.job));
    actions(p, videoChoice(scene,clip,{detail:true}), lastFrameButton(scene, clip), slowButton(clip));
  }
  if (isQwenRepair(r)) {
    p.append(el("p", "info", "Qwen Image 2.1 + LTX " + clip.model + " · " +
      tr("代表画像の間隔 ", "Anchor spacing ") + r.anchor_interval + " f"));
    p.append(el("p", "info", tr("人物参照：", "Identity reference: ") + (r.reference?.name || tr("なし", "None"))));
    p.append(el("p", "info", repairFields().map(([key, label, initial]) => label + " " + (r[key] ?? initial)).join(" · ")));
    if (r.qwen_prompt) p.append(el("p", "info", r.qwen_prompt));
  } else {
    p.append(el("p", "info", tr("旧方式の顔補修", "Earlier face repair method")));
  }
  if (clip.detail && !["queued","running"].includes(clip.status))
    p.append(el("p", clip.status === "failed" ? "warn" : "info", clip.detail));
  const source = scene.clips.find(c => c.job === r.source);
  const buttons = [candidateDeleteButton("video", clip)];
  if (source?.status === "done" && !source.missing_file && !state.project?.readonly)
    buttons.push(btn(tr("元動画から再調整", "Adjust again from source"), () => faceRepairDialog(scene, source, r)));
  actions(p, ...buttons);
}

function faceRepairDialog(scene, clip, previous = {}) {
  if (!isQwenRepair(previous)) previous = {};
  const p = openDlg(scene.id + " · " + tr("顔を補修", "Repair face"));
  const owner = pid;
  const sceneModel = scene.video_model?.effective || state.video.cfg.default_model;
  const model = field(p, tr("顔補修に使う動画モデル", "Video model for face repair"), "", "select");
  for (const version of ["2.5", "2.3"]) {
    const suffix = version === sceneModel ? tr("（シーン設定）", " (scene setting)") : "";
    model.append(option(version, "LTX " + version + suffix));
  }
  model.value = sceneModel;
  p.append(el("p", "info", tr(
    "シーンの動画モデルを初期選択します。ここでの変更は今回の補修だけに適用されます。",
    "Starts with the scene’s video model. Changes apply only to this repair.")));
  p.append(el("p", "info", tr(
    "Qwenが元動画の表情や視線、口の開き方を保ちながら顔を補修します。顔立ちの手本を指定したい場合は、人物の参照画像を選びます。",
    "Qwen repairs the face while following the expression, gaze and mouth opening in the video. Choose a portrait to guide the shape of the facial features.")));
  const setup = el("details");
  setup.append(el("summary", "", tr("顔補修の導入環境", "Face repair setup")));
  setup.append(el("p", "info", tr(
    "動画生成用のComfyUIにQwen Image 2.1と選んだLTX（2.3または2.5）、OpenCV、ComfyUI-LTXVideo、VideoHelperSuiteを用意します。StudioのInstall_Face_Repair.cmdで同じComfyUIに顔補修ノードと検出器を入れ、再起動後に「導入環境」で確認してください。",
    "On the video ComfyUI server, set up Qwen Image 2.1 and the selected LTX model (2.3 or 2.5), OpenCV, ComfyUI-LTXVideo and VideoHelperSuite. Run Studio’s Install_Face_Repair.cmd for that server to add the repair nodes and detectors. Restart ComfyUI and check Setup inventory.")));
  const inventory = el("a", "", tr("必要なモデル名と配置先を保存（Markdown）", "Download model names and installation paths (Markdown)"));
  inventory.href = "/MODEL_INVENTORY.md";
  inventory.download = "MODEL_INVENTORY.md";
  setup.append(inventory);
  p.append(setup);
  const refRow = el("div", "repair-reference");
  const picker = el("div");
  p.append(refRow);
  const reference = field(picker, tr("人物参照（Qwen）", "Identity reference (Qwen)"), "", "select");
  const preview = el("img", "msr-reference-preview");
  preview.alt = tr("選択した人物参照", "Selected identity reference");
  const showPreview = () => {
    preview.hidden = !reference.value || !state.refs.includes(reference.value);
    reference.setCustomValidity(reference.value && preview.hidden ? tr("参照画像を登録するか、選び直してください。",
      "Upload the missing image or change the selection.") : "");
    if (!preview.hidden) preview.src = "/api/reference-image?" + new URLSearchParams({pid: owner, name: reference.value, v: Date.now()});
  };
  const listImages = name => {
    reference.replaceChildren(option("", tr("参照なし", "No reference")));
    for (const n of state.refs) reference.append(option(n, n));
    if (name && !state.refs.includes(name)) reference.append(option(name, name + tr("（未登録）", " (missing)")));
    reference.value = name;
    updateReference();
  };
  refRow.append(picker, preview);
  const upload = localFile(picker, tr("参照画像を登録", "Upload reference image"), ".png,.jpg,.jpeg,.webp", async file => {
    if (!reference.isConnected || pid !== owner || queue.disabled) return;
    upload.disabled = reference.disabled = queue.disabled = true;
    try {
      await uploadProjectReference(owner, file);
      await refresh(true);
      if (reference.isConnected && pid === owner) listImages(file.name);
    } finally {
      upload.disabled = reference.disabled = queue.disabled = false;
    }
  });
  const controls = el("div", "repair-options");
  p.append(controls);
  const advanced = el("details");
  advanced.append(el("summary", "", tr("追跡と合成の設定", "Tracking and compositing")));
  const tracking = el("div", "repair-options");
  advanced.append(tracking);
  const spacing = field(tracking, tr("代表画像の間隔", "Anchor spacing"), "", "select");
  for (const n of [8, 16, 24, 32, 48, 64, 96, 120])
    spacing.append(option(n, n + tr(" フレーム", " frames")));
  spacing.value = previous.anchor_interval ?? 16;
  const inputs = {};
  for (const [key, label, initial, min, max, step] of repairFields()) {
    const input = field(["qwen_denoise", "anchor_strength"].includes(key) ? controls : tracking, label, "");
    Object.assign(input, {type: "number", min, max, step, required: true});
    input.value = previous[key] ?? initial;
    inputs[key] = input;
  }
  p.append(el("p", "info", tr(
    "Qwenの値を下げると元フレームの顔が残ります。LTXの値を上げると、動画に描き直した代表画像の顔が強く反映されます。",
    "Lower Qwen strength to keep more of the original face. Raise LTX strength to follow the redrawn faces more closely in the video.")), advanced);
  const defaults = state.video.faceRepairPrompts;
  const drafts = {...defaults};
  let mode = previous.reference?.name ? "reference" : "repair";
  // Carry over the user's notes from an old swap, but start the new repair with the restoration instructions.
  const previousText = previous.reference_edit === "face_swap"
    ? [defaults.reference, previous.prompt].filter(Boolean).join(" ") : previous.qwen_prompt;
  const prompt = field(p, tr("顔の描き直し指示（Qwen）", "Face redraw prompt (Qwen)"),
    previousText || defaults[mode], "textarea");
  prompt.rows = 7;
  prompt.maxLength = 5000;
  prompt.placeholder = tr("空欄で予約すると標準の指示を使います。", "Leave blank to use the standard prompt.");
  function updateReference() {
    showPreview();
    const next = reference.value ? "reference" : "repair";
    if (next !== mode) {
      drafts[mode] = prompt.value;
      mode = next;
      prompt.value = drafts[mode];
    }
  }
  listImages(previous.reference?.name || "");
  reference.onchange = updateReference;
  p.append(btn(tr("標準の指示に戻す", "Restore standard prompt"), () => { prompt.value = defaults[mode]; }));
  const status = el("p", "info");
  status.setAttribute("role", "status");
  p.append(status);
  const queue = btn(tr("補修を予約", "Queue repair"), async () => {
    if (!reference.reportValidity()) return;
    const body = {cut: scene.id, source: clip.job, model: model.value, reference_name: reference.value,
      anchor_interval: Number(spacing.value), qwen_prompt: prompt.value};
    for (const [key, input] of Object.entries(inputs)) {
      if (!input.validity.valid) {
        if (tracking.contains(input)) advanced.open = true;
        input.reportValidity();
        return;
      }
      body[key] = input.valueAsNumber;
    }
    status.textContent = tr("動画の接続先で補修環境を確認中…", "Checking the video server…");
    try {
      await V("face-repair", body);
    } catch (error) {
      status.textContent = error.message;
      return;
    }
    if (pid === owner && status.isConnected && $("dialog").open) closeDlg();
    await refresh(true);
    toast(tr("顔補修を予約しました", "Face repair queued"));
  }, "primary");
  actions(p, queue);
}
