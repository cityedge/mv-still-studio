"use strict";

const $ = id => document.getElementById(id);
let en = localStorage.getItem("studio:lang") === "en",
  state = {
    projects: [],
    refs: [],
    cuts: [],
    config: {}
  },
  pid = localStorage.getItem("studio:last") || "";
let marked = new Set(),
  version = 0,
  pendingRefresh = 0,
  lastState = "",
  verified = false,
  noticeTimer,
  importNew = false;
const words = {
  boardSort: ["ソート", "Sort"], sortStandard: ["標準", "Standard"], sortNewest: ["最新", "Newest"], sortOldest: ["最古", "Oldest"],
  boardFilter: ["フィルター", "Filter"], boardSimple: ["簡易表示", "Compact view"],
  materialsMenu: ["素材", "Materials"],
  generationMenu: ["生成設定", "Generation"],
  exportMenu: ["書き出し", "Export"],
  toolsMenu: ["ツール", "Tools"],
  imageSettings: ["画像生成設定", "Image generation"],
  board: ["シーンボード", "Scene board"],
  assets: ["参照画像", "References"],
  import: ["プロンプトを読み込む", "Import prompts"],
  export: ["採用画像を書き出す", "Export chosen"],
  chooseLatest: ["最新画像をまとめて採用", "Adopt latest images"],
  latestChosen: ["シーンで画像を採用しました", " scenes updated with available stills"],
  empty: ["スキルの制作セットから始める", "Start with the skill's planning ZIP"],
  emptytext: ["ZIPを選ぶとカット表・MV用SRT・シーンの参照画像をまとめて登録できます。", "Load the cut sheet, MV SRT and scene references together."],
  first: ["初回制作ZIPを読み込む", "Import planning ZIP"],
  startImages: ["完成画像セットZIPを開く","Open image set ZIP"],
  sceneFilter: ["シーン","Scenes"],
  count: ["候補数 / シーン", "Takes per scene"],
  selectedrun: ["選択シーンを生成", "Generate selected"],
  allrun: ["全シーンを生成", "Generate all"],
  scene: ["シーン / 開始画像", "Scene / starting still"],
  candidates: ["候補画像", "Candidate stills"],
  stop: ["待機分を取り消す", "Cancel waiting"],
  new: ["新規プロジェクト", "New project"],
  noProject: ["プロジェクト未選択", "No project"],
  name: ["プロジェクト名", "Project name"],
  make: ["作成", "Create"],
  cancel: ["閉じる", "Close"],
  save: ["保存", "Save"],
  add: ["追加", "Add"],
  edit: ["画像の文・参照", "Image prompt & refs"],
  resetPrompts: ["初期値に戻す", "Reset to defaults"],
  resetHint: ["カット表から読み込んだプロンプトに戻します。", "Restore the prompts from the imported cut sheet."],
  editTake: ["この候補の文を編集", "Edit this take’s prompts"],
  saveRoll: ["保存して新しいSeedで生成", "Save & generate with new seeds"],
  saveSame: ["保存してこの候補のSeedで生成", "Save & generate with this take’s seeds"],
  generic: ["汎用（Qwen Image 2.1で生成）", "Generic (uses Qwen Image 2.1)"],
  qwenOriginal: ["初代Qwen Image · Lightning 4-step · T2I", "Original Qwen Image · Lightning 4-step · T2I"],
  qwen21: ["Qwen Image 2.1", "Qwen Image 2.1"],
  chosen: ["✓ 採用", "✓ Chosen"],
  choose: ["採用", "Choose"],
  unchoose: ["もう一度押すと採用を解除", "Click again to clear this choice"],
  unchosen: ["採用を解除しました", "Choice cleared"],
  none: ["候補はまだありません", "No takes yet"],
  random: ["新しいSeedで生成", "Generate with new seeds"],
  run: ["生成", "Generate"],
  source: ["取り込み", "Imported"],
  view: ["原寸を開く", "Open original"],
  fixed: ["このSeedで現在のプロンプトを生成", "Use these seeds with current prompts"],
  waiting: ["待機中", "Queued"],
  running: ["生成中", "Rendering"],
  prepare: ["モデルを確認中", "Checking models"],
  sendRefs: ["参照画像を転送中", "Uploading inputs"],
  submitted: ["ComfyUIに登録済み", "Sent to ComfyUI"],
  comfyWaiting: ["ComfyUIで順番待ち", "Queued in ComfyUI"],
  comfyRunning: ["ComfyUIで生成中", "Rendering in ComfyUI"],
  download: ["画像を取得中", "Retrieving image"],
  basePhase: ["下絵", "Base"],
  editPhase: ["人物編集", "Edit"],
  elapsed: ["経過", "Elapsed"],
  failed: ["失敗・詳細", "Failed · details"],
  cancelled: ["取消済み", "Cancelled"],
  connected: ["接続を確認して保存", "Test and save"],
  connectedOK: ["接続先とモデルを確認しました", "Connection and model files verified"],
  server: ["ComfyUI 接続設定", "ComfyUI connection"],
  amount: ["対象", "Scope"],
  imported: ["読み込みました", "Imported"],
  prompt: ["開始画像 / 下絵のプロンプト", "Still / base prompt"],
  editPrompt: ["人物編集のプロンプト", "Edit prompt"],
  method: ["生成方式", "Generation method"],
  direct: ["直接生成", "Text to image"],
  with_reference: ["参照つき一段階生成", "One-pass reference"],
  add_subject: ["背景に人物を追加", "Add subject to background"],
  replace_subject: ["下絵の人物を差し替え", "Replace subject in base"],
  slots: ["参照の入力順", "Reference slot order"],
  baseSlot: ["下絵を自動使用", "Generated base, automatic"],
  addslot: ["＋ 参照スロット", "＋ Reference slot"],
  selectRef: ["画像を選択", "Choose image"],
  declared: ["カット表の参照指定", "Declared references"],
  profile: ["生成先", "Prompt profile"],
  controls: ["専用設定（同梱設定で生成する場合は空欄）", "Extra controls (leave blank for bundled workflow)"],
  refsHint: ["参照ファイルをまとめて追加できます。同名の画像を追加すると今後の生成に適用されます。", "Add reference images together. A new file with the same name is used for future takes."],
  upload: ["画像を追加", "Add images"],
  summary: ["シーン", "scenes"],
  takes: ["候補", "takes"],
  adopted: ["採用済み", "chosen"],
  picked: ["件を選択", " selected"],
  queue: ["待機", "queued"],
  active: ["生成中", "running"],
  confirmAll: ["全シーンを生成しますか？", "Generate candidates for every scene?"],
  confirmStop: ["待機中の候補を取り消します。処理中の候補は完了します。", "Cancel waiting takes? The active take will finish."],
  partial: ["未採用のシーンがあります。採用済みの画像のみ書き出しますか？", "Some scenes have no chosen still. Export only chosen images?"],
  importInfo: ["同じcut_idは更新され、既存の候補と採用状態は保持されます。", "Matching cut IDs are updated. Existing takes and choices are kept."],
  models: ["モデル名はComfyUIのローダーに表示される名前です。", "Enter the model names shown in your ComfyUI loaders."],
  unknownSeed: ["過去の試作画像。Seedは未記録です。", "Previously imported image. Seeds were not recorded."],
  seed: ["Seed 指定", "Specify seed"],
  seedhelp: ["入力したSeedで、現在のプロンプトの候補を1枚生成します。", "Generate one take using these seeds and the current prompts."],
  saved: ["保存しました", "Saved"],
  restored: ["この候補を採用しました", "Take chosen"],
  started: ["件をキューに追加", " takes queued"],
  editSeed: ["編集Seed", "Edit seed"],
  baseSeed: ["基本Seed", "Base seed"],
  fullsize: ["画像を拡大", "Inspect image"],
  batchConfirm: ["シーン × ", " scenes × "],
  filePrompt: ["CSV / JSONファイル", "CSV / JSON file"],
  chooseFile: ["ファイルを選ぶ", "Select file"],
  projectHint: ["曲ごとにプロジェクトを作り、カット表を読み込みます。", "Create a project for each song, then import a cut sheet."],
  anyRefs: ["参照画像が必要な場合は、先に「参照画像」でファイルを登録します。", "Upload reference files via References when needed."],
  noRef: ["未登録", "Not uploaded"],
  declaredHint: ["編集工程は下絵が1番です。以降のスロットを実際の入力順に合わせてください。", "The base is slot 1 in a two-pass edit. Match remaining slots to your prompt."],
  details: ["生成時の記録", "Generation record"],
  queueMore: ["新しいSeedを使います。", "Fresh seeds will be used."],
  still: ["画像", "Still"],
  review: ["生成内容を確認", "Review generation"],
  useSeed: ["指定Seedで生成", "Generate fixed seed"],
  afterEdit: ["変更はこれから生成する候補に使います。過去の候補には生成時の文が保存されています。", "Edits apply to future takes. Each existing take keeps its original prompts."],
  section: ["セクション", "Section"]
};
function t(key) {
  return (words[key] || [key, key])[en ? 1 : 0];
}
const QWEN21 = "qwen21-comfy", ORIGINAL = "qwen-original-t2i", HIDREAM = "hidream-o1-comfy", ANIMA = "anima-comfy";
function imageProfile(s) {
  const key=s.f.image_profile;
  return key==="project"?(state.image_default||QWEN21):key||"generic-image";
}
function endProfile(s,source=s.end_settings?.source||"start",key=s.end_settings?.profile) {
  if(key&&key!=="auto")return key;
  const first=imageProfile(s);
  return (source==="start"&&first!==GPT_IMAGE)||first==="generic-image"?QWEN21:first;
}
function profileName(key) {
  if(key==="project")return tr("作品設定を使う","Project default")+" · "+profileName(state.image_default||QWEN21);
  return ({[GPT_IMAGE]:"GPT Image 2.6",[QWEN21]: t("qwen21"), [ORIGINAL]: t("qwenOriginal"), [HIDREAM]: tr("HiDream-O1 Full · お試し", "HiDream-O1 Full · trial"), [ANIMA]: "Anima Base", "generic-image": t("generic")})[key] || key;
}
function el(tag, cls, txt) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (txt !== undefined) n.textContent = txt;
  return n;
}
function btn(label, fn, cls = "") {
  const b = el("button", cls, label);
  b.type = "button";
  b.onclick = async () => {
    b.disabled = true;
    try { await perform(fn); } finally { b.disabled = false; }
  };
  return b;
}
function option(value, txt) {
  const o = el("option", "", txt);
  o.value = value;
  return o;
}
function line(parent, ...nodes) {
  const n = el("div", "line");
  n.append(...nodes);
  parent.append(n);
  return n;
}
function toast(msg) {
  clearTimeout(noticeTimer);
  $("notice").textContent = msg;
  noticeTimer = setTimeout(() => $("notice").textContent = "", 4200);
}
function fault(e) {
  if(typeof studioLifecycle!=="undefined" && studioLifecycle!=="running") return;
  const msg = e.message || String(e);
  if ($("dialog").open) {
    let n = $("content").querySelector(".dlgerror");
    if (!n) {
      n = el("p", "dlgerror");
      $("content").prepend(n);
    }
    n.textContent = msg;
  } else toast(msg);
}
async function perform(fn) {
  if(typeof studioLifecycle!=="undefined" && studioLifecycle!=="running") return;
  try {
    await fn();
  } catch (e) {
    fault(e);
  }
}
async function request(path, body) {
  const opt = body === undefined ? {} : {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Still-Studio": "1"
    },
    body: JSON.stringify(body)
  };
  opt.headers = {...opt.headers, "X-MV-Project":pid};
  const r = await fetch(path, opt);
  const j = await r.json();
  if (!r.ok) throw Error(j.error || r.statusText);
  return j;
}
function act(name, body = {}) {
  return request("/api/" + name, {
    pid,
    ...body
  });
}
function openDlg(title) {
  activeExportView=null;
  if(typeof timelinePreview!=="undefined") timelinePreview?.pause();
  stopDialogMedia();
  const dlg = $("dialog");
  $("dlgtitle").textContent = title;
  $("content").replaceChildren();
  if (!dlg.open) dlg.showModal();
  return $("content");
}
function closeDlg() {
  activeExportView=null;
  stopDialogMedia();
  $("dialog").close();
}
function field(p, label, value, kind = "input") {
  const l = el("label", "field", label);
  const n = el(kind);
  n.value = value || "";
  l.append(n);
  p.append(l);
  return n;
}
async function uploadProjectReference(project, file) {
  const response = await fetch("/api/ref?" + new URLSearchParams({pid: project, name: file.name}), {
    method: "POST", headers: {"X-Still-Studio": "1"}, body: file
  });
  if (!response.ok) throw Error((await response.json()).error || response.statusText);
}
function actions(p, ...buttons) {
  const n = el("div", "dialogactions");
  n.append(...buttons);
  p.append(n);
}
function textAll() {
  document.documentElement.lang = en ? "en" : "ja";
  document.querySelectorAll("[data-t]").forEach(n => n.textContent = t(n.dataset.t));
  $("new").title = t("new");
  $("lang").textContent = en ? "日本語" : "EN";
  $("project").setAttribute("aria-label", t("name"));
}
async function refresh(force = false) {
  if(typeof studioLifecycle!=="undefined" && studioLifecycle!=="running") return;
  if(typeof projectBusy!=="undefined" && projectBusy && !force) return;
  const seq = ++version;
  pendingRefresh = seq;
  let s;
  try {
    s = await request("/api/state?pid=" + encodeURIComponent(pid));
  } catch (error) {
    if (seq === version) throw error;
    return;
  } finally {
    if (pendingRefresh === seq) pendingRefresh = 0;
  }
  if (seq !== version) return;
  if (s.pid && !s.projects.some(p => p.id === s.pid)) {
    pid = "";
    return refresh(true);
  }
  // Background measurements must not redraw the boards or interrupt timeline editing.
  const {progress,...vocals}=s.video?.vocals||{};
  const exporting=s.video?.exports?.some(item=>item.progress);
  const snapshot=JSON.stringify(progress||exporting?{...s,video:{...s.video,
    ...(progress?{vocals}:{}),...(exporting?{exports:s.video.exports.map(withoutExportProgress),
      final_output:withoutExportProgress(s.video.final_output)}:{})}}:s);
  if (snapshot === lastState && !force) {
    if(exporting){
      state.video.exports=s.video.exports;state.video.final_output=s.video.final_output;
      updateExportViews();
    }
    if(progress&&JSON.stringify(progress)!==JSON.stringify(state.video.vocals.progress)){
      state.video.vocals.progress=progress;
      updateVocalViews();
    }
    return;
  }
  const previous=state.video?.vocals;
  if(s.pid===state.pid&&previous?.status==="running"&&previous.audio===vocals.audio&&["done","failed"].includes(vocals.status))
    toast(vocalLabel(vocals));
  if(state?.pid!==s.pid){cutinBoard=!s.cuts.length&&!!s.cutins?.length;boardDisplay.scene="all";}
  if(!s.edit&&s.auto_edit)s.edit=s.auto_edit;
  state = s;
  const activeIds=new Set(boardScenes().map(c=>c.id));
  marked=new Set([...marked].filter(id=>activeIds.has(id)));
  pid = s.pid || "";
  localStorage.setItem("studio:last", pid);
  lastState = snapshot;
  draw();
}
function pollState() {
  if (!pendingRefresh) return perform(() => refresh());
}
function clock(ms) {
  const sec = ms / 1000;
  return Math.floor(sec / 60) + ":" + String(Math.floor(sec) % 60).padStart(2, "0");
}
// Production queues are shared. Selections and batch actions belong to the visible board.
let cutinBoard=false;
const boardScenes=()=>cutinBoard?(state.cutins||[]):state.cuts;
const allScenes=()=>state.cuts.concat(state.cutins||[]);
function showBoard(cutins){
  if(cutinBoard===cutins)return;
  timelinePreview?.pause();
  cutinBoard=cutins;marked.clear();boardFocus="";
  draw();
  $("rows").scrollTop=0;
}
function boardTabs(){
  const tabs=$("productionTabs"),empty=$("startCutin");
  empty.textContent=tr("＋ カットインを作成","＋ Create cut-in");
  empty.disabled=!!state.project?.readonly;
  empty.onclick=()=>perform(()=>cutinDialog());
  tabs.hidden=editMode;
  if(editMode)return;
  const main=btn(tr("本編","Main"),()=>showBoard(false));
  const extras=btn(tr("カットイン","Cut-ins"),()=>showBoard(true));
  main.id="mainBoard";extras.id="cutinBoard";
  main.setAttribute("aria-pressed",String(!cutinBoard));
  extras.setAttribute("aria-pressed",String(cutinBoard));
  tabs.replaceChildren(main,extras);
  if(cutinBoard){
    const create=btn(tr("＋ 作成","＋ New"),()=>cutinDialog());
    create.id="newCutin";create.title=tr("カットインを作成","Create cut-in");
    create.disabled=!!state.project?.readonly;
    tabs.append(create);
  }
}
function cutinUpgrade(panel){
  if(state.project?.format_version!==1)return null;
  panel.append(el("p","warn",editUpgradeNotice()));
  const label=el("label","checkline"),agree=el("input");agree.type="checkbox";
  label.append(agree,document.createTextNode(tr("作品形式を更新する","Upgrade this project")));panel.append(label);
  return agree;
}
function cutinImage(parent,scene,role){
  const first=role==="start",key=first?"chosen":"end_chosen",id=first?"cutinStart":"cutinEnd";
  const box=el("div","cutin-frame"),img=el("img"),label=first?tr("開始画像","First frame"):tr("終了画像","Last frame");
  img.alt=label;
  const select=field(box,label,"","select"),file=el("input");
  select.id=id;select.append(option("",tr("未設定","None")));
  const candidates=new Map();
  for(const s of allScenes()){
    const group=el("optgroup");group.label=s.id+" "+(s.f.shot_ja||s.f.lyric||"").slice(0,32);
    for(const take of orderedStills(s)){
      if(!take.image||!["done","imported"].includes(take.status))continue;
      const mark=take.job===s.chosen?tr("開始","First"):take.job===s.end_chosen?tr("終了","Last"):"";
      group.append(option(take.job,s.id+" "+mark+" · …"+take.job.slice(-6)));
      candidates.set(take.job,take.image);
    }
    if(group.childElementCount)select.append(group);
  }
  select.value=scene?.[key]||"";
  const uploaded=option("_upload",tr("選択ファイルを使用","Use selected file"));
  uploaded.disabled=true;
  file.type="file";file.id=id+"File";file.accept="image/png,image/jpeg,image/webp";file.setAttribute("aria-label",label);
  const clear=btn(tr("選択解除","Clear"),()=>{select.value="";select.onchange();});
  const row=el("div","cutin-file");row.append(file,clear);
  box.append(img,row);parent.append(box);
  let read=null;
  function show(src){
    img.hidden=!src;
    if(src)img.src=src;else img.removeAttribute("src");
  }
  select.onchange=()=>{
    read=null;file.value="";uploaded.remove();
    show(select.value?mediaURL("/thumb/"+candidates.get(select.value)):"");
  };
  select.onchange();
  file.onchange=()=>{
    const source=file.files[0];
    if(!source){select.onchange();return;}
    if(source.size>30*1024*1024){
      file.value="";select.value=scene?.[key]||"";
      select.onchange();toast(tr("画像は1枚30 MiBまでです","Choose an image up to 30 MiB"));return;
    }
    select.prepend(uploaded);select.value=uploaded.value;show("");
    const reader=new FileReader();
    read=new Promise(resolve=>{
      reader.onloadend=()=>{
        if(file.files[0]===source)show(reader.result);
        resolve(reader.result);
      };
    });
    reader.readAsDataURL(source);
  };
  return {box,async value(){
    if(!read)return select.value?{job:select.value}:null;
    const data=await read;
    if(!data)throw Error(tr("画像を読み込めません","Could not read image"));
    return {data:data.split(",")[1]};
  }};
}
function cutinDialog(scene=null){
  if(editMode&&manualEdit.draft)return manualEdit.guard(()=>cutinDialog(scene));
  const upgrade=state.project?.format_version===1,owner=pid;
  const panel=openDlg(scene?scene.id+" · "+tr("カットイン設定","Cut-in settings"):tr("カットインを作成","Create cut-in"));
  const header=el("div","cutin-head");panel.append(header);
  const name=field(header,tr("素材名（任意）","Name (optional)"),scene?.f.shot_ja);
  name.id="cutinName";name.maxLength=100;
  const length=field(header,tr("生成尺（秒）","Generation length (s)"),(scene?.f.cutin_ms||4000)/1000);
  Object.assign(length,{id:"cutinLength",type:"number",min:"0.1",max:"60",step:"0.001"});
  const frames=el("small","info");panel.append(frames);
  length.required=true;
  length.oninput=()=>{
    const fps=state.video.cfg.fps;
    const n=Math.round(length.valueAsNumber*1000)*fps/1000;
    // Match video_format.frame (nearest frame, ties to even).
    const count=n%1===.5?Math.round(n/2)*2:Math.round(n);
    length.setCustomValidity(count===0?tr("1フレーム以上の尺を指定してください","Choose at least one frame"):"");
    frames.textContent=length.checkValidity()?fps+" fps · "+count+tr(" フレーム"," frames"):tr("0.1～60秒、1フレーム以上","0.1–60 seconds, at least one frame");
  };
  length.oninput();
  const original=scene?.flf2v?"flf2v":scene?.t2v?"t2v":"i2v";
  const mode=field(header,tr("動画の入力方式","Video input"),"","select");mode.id="cutinMode";
  for(const [k,ja,eng] of [["i2v","開始画像","First frame"],["flf2v","開始＋終了画像","First and last frames"],["t2v","画像なし","Text only"]])
    mode.append(option(k,k.toUpperCase()+" · "+tr(ja,eng)));
  mode.value=original;
  const guides=el("div","cutin-guides"),help=el("small","info");
  panel.append(guides,help);
  const first=cutinImage(guides,scene,"start"),last=cutinImage(guides,scene,"end");
  mode.onchange=()=>{
    guides.hidden=mode.value==="t2v";last.box.hidden=mode.value!=="flf2v";
    help.textContent=guides.hidden?tr("画像なしで動画を生成します。","Generate video from text."):
      tr("作品内の候補か画像ファイルを選ぶと保存時に採用します。未設定の画像は後から生成・取り込みできます。",
        "Select a take or file to adopt on save. You can generate or import missing frames later.");
  };
  mode.onchange();
  const prompt=field(panel,tr("動画プロンプト（任意）","Video prompt (optional)"),scene?.f.video_prompt,"textarea");
  prompt.id="cutinPrompt";
  panel.append(el("small","info",tr("カットインは曲に同期せず無音で生成します。生成尺を変えても既存の予約・動画・配置は変わりません。",
    "Cut-ins are silent and independent of the song. Changing length keeps existing jobs, footage and placements.")));
  const agree=cutinUpgrade(panel);
  const save=btn(scene?t("save"):tr("作成","Create"),async()=>{
    if(!length.reportValidity()||agree&&!agree.checked)return;
    const input=mode.value;
    const [start,end]=await Promise.all([input!=="t2v"?first.value():undefined,input==="flf2v"?last.value():undefined]);
    if(owner!==pid||!save.isConnected||!$("dialog").open)return;
    const result=await V("cutin-save",{cut:scene?.id,name:name.value,duration_ms:Math.round(length.valueAsNumber*1000),
      original:scene?[scene.f.cutin_ms,scene.f.shot_ja]:undefined,mode:input,upgrade,start,end,video_prompt:prompt.value,
      original_inputs:scene?[original,scene.chosen,scene.end_chosen,scene.f.video_prompt||""]:undefined});
    if(owner!==pid)return;
    closeDlg();
    if(!scene){
      cutinBoard=true;marked.clear();
      const ready=input==="t2v"||(start&&(input!=="flf2v"||end));
      if(ready)boardDisplay.scene="all";
      switchPhase(ready?"video":"image");
    }
    await refresh(true);
    $("rows").querySelector('[data-cut="'+result.id+'"]')?.scrollIntoView({block:"nearest"});
    toast(result.id+tr(" を保存しました"," saved"));
  },"primary");
  save.id="saveCutin";save.disabled=!!state.project?.readonly||upgrade;
  if(agree)agree.onchange=()=>{save.disabled=!agree.checked;};
  actions(panel,btn(tr("閉じる","Close"),closeDlg),save);
  name.focus();
}

function sceneTiming(start, end) {
  function milliseconds(value) {
    if (value == null || String(value).trim() === "") return null;
    const ms = Number(value);
    return Number.isSafeInteger(ms) && ms >= 0 ? ms : null;
  }
  const a = milliseconds(start), b = milliseconds(end);
  if (a === null) return b === null ? "" : "– " + clock(b);
  if (b === null) return clock(a);
  const range = clock(a) + " – " + clock(b);
  if (b < a) return range;
  const duration = b - a;
  return range + " (" + String(Math.floor(duration / 1000)).padStart(2, "0")
    + "." + String(duration % 1000).padStart(3, "0") + ")";
}
function captureBoardPosition() {
  const board=$("rows");
  if(board.dataset.pid!==pid||!board.getBoundingClientRect)return null;
  const top=board.getBoundingClientRect().top;
  const row=[...board.querySelectorAll('.row')].find(n=>n.getBoundingClientRect().bottom>top);
  return {id:row?.dataset.cut,offset:row?row.getBoundingClientRect().top-top:0,top:board.scrollTop};
}
function restoreBoardPosition(saved) {
  if(!saved)return;
  const board=$("rows"),row=[...board.querySelectorAll('.row')].find(n=>n.dataset.cut===saved.id);
  if(row)board.scrollTop+=row.getBoundingClientRect().top-board.getBoundingClientRect().top-saved.offset;
  else board.scrollTop=saved.top;
}
function sceneRowKey(s) {
  // Live counters must not recreate sibling video thumbnails or reset their scroll position.
  const structural=x=>x.status==="running"?{...x,detail:""}:x;
  const view={...s,clips:(s.clips||[]).map(structural),upscales:(s.upscales||[]).map(structural)};
  const mode=videoView(s);
  return JSON.stringify([en,mode,boardFocus===s.id,boardDisplay.sort,boardDisplay.filter[mode],boardDisplay.simple,marked.has(s.id),!!state.project?.readonly,state.video?.audioKey,state.video?.roughSize,state.video?.cfg?.default_finish,view]);
}
function reconcileRows(board,nodes) {
  // Keep unchanged rows attached: even reattaching the same <video> reloads it.
  const keep=new Set(nodes);
  for(const node of [...board.children]) if(!keep.has(node))node.remove();
  nodes.forEach((node,i)=>{if(board.children[i]!==node)board.insertBefore(node,board.children[i]||null);});
}
function updateSceneRows(projectChanged) {
  const board=$("rows"),existing=new Map(projectChanged?[]:[...board.children].map(n=>[n.dataset.cut,n]));
  const shown=displayedScenes();
  // A source opened from the editor must not expand the batch selection.
  const extra=boardFocus&&!shown.some(s=>s.id===boardFocus);
  const nodes=(extra?boardScenes().filter(s=>s.id===boardFocus||shown.includes(s)):shown).map(s=>{
    const key=sceneRowKey(s);let row=existing.get(s.id);
    if(!row||row.boardKey!==key){row=sceneRow(s);row.boardKey=key;}
    if(boardFocus===s.id){
      row.classList.add("source-focus");
      const check=row.querySelector("input[type=checkbox]");
      check.disabled=!!extra;
      check.title=extra?tr("絞り込み外のため一時表示中です。一括操作の対象には含みません。","Outside the scene filter. Temporarily shown and excluded from batch actions."):"";
    }
    const progress=new Map([...(s.clips||[]),...(s.upscales||[])].map(x=>[x.job,x]));
    for(const node of row.querySelectorAll('.video-progress-label')){
      const job=progress.get(node.dataset.job);
      const label=videoProgressLabel(job);
      if(node.textContent!==label)node.textContent=label;
    }
    return row;
  });
  reconcileRows(board,nodes);
  if(!nodes.length&&boardScenes().length)board.append(el("p","info",tr("該当するシーンはありません。シーンの絞り込みを変更してください。","No matching scenes. Change the scene filter.")));
}
function draw() {
  if(typeof studioLifecycle!=="undefined" && studioLifecycle!=="running") return;
  const boardPosition=captureBoardPosition();
  const projectChanged=$("rows").dataset.pid!==pid;
  if(editOwner!==pid){
    timelinePreview?.pause();
    editMode=rawPreview=false;editOwner=pid;boardAnchor=generatedLayout=null;boardFocus="";
    manualEdit.reset();
  }
  textAll();
  workspaceHeader();
  videoHeader(); videoBar(); boardTabs();
  const project = $("project");
  project.replaceChildren();
  if (!pid || !state.projects.length) project.append(option("", t("noProject")));
  state.projects.forEach(p => project.append(option(p.id, p.name)));
  project.append(option('__open__',tr('プロジェクトを開く…','Open project…')));
  project.value = pid;
  const n = boardScenes().length,
    choices = boardScenes().filter(s => s.chosen).length;
  const all = allScenes().flatMap(s => [...s.takes,...(s.clips||[]),...(s.upscales||[])]);
  const queued = all.filter(x => x.status === "queued").length,
    active = all.filter(x => x.status === "running").length;
  $("summary").textContent = [n + " " + t("summary"), boardScenes().reduce((n,s)=>n+s.takes.filter(x=>x.image).length,0) + " " + t("takes"), choices + " / " + n + " " + t("adopted")].join("   ·   ");
  if(cutinBoard&&!n)$("summary").textContent=tr("「＋ 作成」で素材を追加","Use ＋ New to add footage");
  if(sceneFiltered()){
    const visible=new Set(displayedScenes().map(s=>s.id));
    marked=new Set([...marked].filter(id=>visible.has(id)));
    $("summary").textContent=visible.size+" / "+n+tr(" シーン表示"," scenes shown");
    if(boardFocus&&!visible.has(boardFocus)&&boardScenes().some(s=>s.id===boardFocus))
      $("summary").textContent+=" ＋ "+boardFocus+tr(" 一時表示"," temporarily shown");
  }
  const hasScenes=!!allScenes().length;
  $("empty").hidden = !pid || hasScenes;
  drawProjectHome();
  $("loaded").hidden = !hasScenes;
  $("refs").disabled = !pid;
  $("export").disabled = !allScenes().some(s=>(!s.f.cutin_ms||s.f.cutin_plan)&&(s.chosen||s.t2v));
  $("chooseLatest").disabled = !boardScenes().some(s => !s.t2v && s.takes.some(x => x.image && !x.missing_file && (x.status==="done" || x.external_path || x.cutin_input) &&
    (x.still_role==="end" ? s.flf2v && !s.end_chosen && x.job!==s.chosen : !s.chosen && x.job!==s.end_chosen)));
  $("allrun").disabled = !boardScenes().some(s=>!s.t2v);
  if(boardScenes().some(s=>s.t2v)) $("allrun").textContent=tr("画像を使う全シーンを生成","Generate all scenes using stills");
  $("queue").textContent = queued || active ? [active + " " + t("active"), queued + " " + t("queue")].join(" · ") : "";
  if(queued&&!state.project?.readonly&&allScenes().some(s=>s.clips?.some(x=>x.status==="queued"&&!x.slow))){
    const order=btn(tr("生成順…","Order…"),queueOrderDialog);
    order.id="queueOrder";$("queue").append(" ",order);
  }
  $("stop").hidden = !queued;
  $("settings").classList.toggle("online", verified);
  const scrollers = new Map([...$("rows").querySelectorAll(".strip")].map(x => [x.dataset.id, x.scrollLeft]));
  if(!editMode)updateSceneRows(projectChanged);
  $("rows").dataset.pid=pid;
  if(projectChanged)$("rows").scrollTop=0;
  $("rows").querySelectorAll(".strip").forEach(n => {
    n.scrollLeft = scrollers.get(n.dataset.id) || 0;
  });
  selection();
  updatePreview();
  drawEdit();
  updateWorkflowGuide();
  updateExportViews();
  refreshVideoDetail();
  if(typeof projectHeader==="function") projectHeader();
  restoreBoardPosition(boardPosition);
}
function selection() {
  const all = $("allcheck");
  const shown=displayedScenes().length;
  all.checked = shown > 0 && marked.size === shown;
  all.indeterminate = marked.size > 0 && !all.checked;
  $("selected").textContent = marked.size + t("picked");
  $("batch").disabled = !boardScenes().some(s=>marked.has(s.id)&&!s.t2v);
}
function sceneRow(s) {
  const mode=videoView(s), video=mode==="video";
  const r = el("article", "row" + (video ? " video-row" : "") + (marked.has(s.id) ? " marked" : ""));
  r.dataset.cut=s.id;
  const rail = el("div", "rail"),
    top = el("div", "ctop"),
    ch = el("input");
  ch.type = "checkbox";
  ch.checked = marked.has(s.id);
  ch.setAttribute("aria-label", s.id);
  ch.onchange = () => {
    if (ch.checked) marked.add(s.id);else marked.delete(s.id);
    r.classList.toggle("marked", ch.checked);
    selection();
  };
  const extra=!!s.f.cutin_ms;
  const jump=btn(s.id+(s.num?" · #"+s.num:"")+" ▾",()=>sceneMenu(s),"scene-jump");
  jump.title=tr("シーンメニュー · MV編集で確認","Scene menu · View in MV edit");
  jump.setAttribute("aria-haspopup","dialog");
  const title = el("h3", "", extra?s.f.shot_ja||tr("カットイン","Cut-in"):s.f.lyric||s.f.section||s.id);
  title.title = title.textContent;
  const utilities=el("div","scene-utilities");
  top.append(ch,jump,title,utilities);
  const meta=el("div","scene-meta");
  const desc = el("div", "description", extra?(video?s.f.video_prompt:s.f.image_prompt)||tr("生成または素材を取り込み","Generate or import footage"):s.f.shot_ja || s.f.image_prompt);
  desc.title = desc.textContent;
  const timing=extra?"":sceneTiming(s.f.start_ms,s.f.end_ms);
  meta.append(desc,extra?btn(tr("生成尺 ","Length ")+s.f.cutin_ms/1000+" s",()=>cutinDialog(s),"cutin-length"):
    video&&s.frame_window&&state.video.audioKey?btn("♫ "+timing,()=>{
      const p=openDlg(s.id+" · "+tr("音源を試聴","Audition audio")+" · "+timing);
      auditionScene(p,s);actions(p,btn(t("cancel"),closeDlg));
    },"timing audition-button"):el("span", "timing", timing));
  const tools = el("div", "rowtools");
  sceneControls(s,video,utilities,tools);
  rail.append(top,meta,tools);
  r.append(rail);
  const strip = el("div", "strip");
  strip.dataset.id = s.id;
  strip.tabIndex=0;strip.setAttribute("role","region");
  strip.setAttribute("aria-label",s.id+tr(" の候補（左右スクロール）"," candidates (scroll horizontally)"));
  const nav=el("span","candidate-nav");
  const candidates=visibleCandidates(s,mode,boardDisplay.sort,boardFocus===s.id?"all":boardDisplay.filter[mode]);
  nav.hidden=!candidates.length;
  for(const [direction,label] of [[-1,"‹"],[1,"›"]]) {
    const b=btn(label,()=>{strip.scrollLeft+=direction*Math.max(100,strip.clientWidth*.8);});
    b.title=s.id+" · "+(direction<0?tr("候補を左へ送る","Scroll candidates left"):tr("候補を右へ送る","Scroll candidates right"));
    b.setAttribute("aria-label",b.title);nav.append(b);
  }
  meta.append(nav);
  if (!video && s.t2v) {
    const marker=el("div","t2v-placeholder");
    const run=sourceVideoButton({id:s.id,restart:true},tr("この設定で1パス生成","Pass 1 from text"),tr("この設定でフル8完成","8-step final from text"),"","",true);
    for(const button of run.querySelectorAll("button"))button.disabled=!!state.project?.readonly;
    marker.append(el("strong","","T2V"),el("span","",tr("開始画像なし","No starting still")),run);
    strip.append(marker);
  }
  if (!candidates.length) {
    const hasCandidates=video?s.clips?.length||s.upscales?.length:s.takes.length;
    if(hasCandidates)strip.append(el("div","placeholder",tr("条件に合う候補はありません","No matching candidates")));
    else if(video||!s.t2v)strip.append(el("div","placeholder",video?tr("このシーンの試写候補はまだありません","No video candidates for this scene yet"):t("none")));
  }
  if(video)videoStrip(s,strip,candidates);
  else candidates.forEach((take,index)=>strip.append(tile(s,take,boardDisplay.simple&&index>0)));
  r.append(strip);
  return r;
}
function takeNo(s, tk) {
  return "#" + String(s.takes.findIndex(x => x.job === tk.job) + 1).padStart(2, "0");
}
function progressText(detail) {
  if(detail==="gpt.generate")return tr("OpenAIで画像を生成中","Generating via OpenAI");
  if(detail==="gpt.save")return tr("画像を保存中","Saving image");
  if (detail === "prepare") return t("prepare");
  if (detail === "upload") return t("sendRefs");
  const [phase, stage] = (detail || "").split(".");
  const prefix = phase === "enhance" ? tr("プロンプトを拡張中", "Enhancing prompt") : phase === "base" ? t("basePhase") : phase === "edit" ? t("editPhase") : "";
  const label = {submitted:"submitted", waiting:"comfyWaiting", running:"comfyRunning", download:"download"}[stage];
  return [prefix, t(label || "running")].filter(Boolean).join(" · ");
}
function updateElapsed(node) {
  const ms = Math.max(0, Date.now() - Number(node.dataset.startedAt) * 1000);
  node.textContent = t("elapsed") + " " + clock(ms);
}
function choiceButton(chosen, action, style = "pick") {
  const b = btn(t(chosen ? "chosen" : "choose"), action, style);
  b.title = t(chosen ? "unchoose" : "choose");
  b.setAttribute("aria-pressed", String(chosen));
  return b;
}
function stillGenerationInfo(tk) {
  const source = tk.external_path || tk.bundle_path;
  const importedOnly = tk.status === "imported" && !tk.profile && tk.ref_count == null && tk.elapsed_ms == null;
  if (importedOnly) return source ? [source.split(/[\\/]/).pop()] : [];
  const model = tk.profile===GPT_IMAGE ? "GPT 2.6 · "+gptName(tk.api_model,tk.quality) : tk.profile ? profileName(tk.profile) : tr("モデル未記録", "Model not recorded");
  const size = tk.width && tk.height ? tk.width + "×" + tk.height : "";
  const refs = tk.edit_source ? tr("画像修正", "Image edit") : tk.ref_count == null ? tr("参照未記録", "Refs not recorded")
    : tk.ref_count === 0 ? tr("参照なし", "No refs") : tr("参照 " + tk.ref_count + "枚", "Refs: " + tk.ref_count);
  let time = "";
  if (tk.elapsed_ms != null) {
    const seconds = (tk.elapsed_ms / 1000).toFixed(1);
    time = tr("生成 " + seconds + "秒", "Generated in " + seconds + " s");
  } else if (tk.image) time = tr("時間未記録", "Time not recorded");
  const modelLine = [model, tk.variant === "gguf" ? "GGUF" : "", size].filter(Boolean).join(" · ");
  const animaMode = tk.anima_lora || (tk.anima_adapter === "snapref" ? "SnapRef" : tk.anima_adapter ? "Ref-Adapter" : "");
  const charge=tk.api_usd!=null?"≈$"+Number(tk.api_usd).toFixed(4):"";
  return [modelLine, [refs, animaMode, time, charge].filter(Boolean).join(" · ")];
}

function tile(s, tk, simple=false) {
  const selected = s.chosen === tk.job,
    box = el("div", "tile still-card " + (selected || s.end_chosen===tk.job ? "chosen " : "") + tk.status);
  const open=()=>inspect(s,tk);
  if (tk.missing_file) {
    box.append(btn(tr("画像なし · 詳細","Image missing · Details"),open,simple?"candidate-open":"pending"));
  } else if (tk.image) {
    box.append(candidatePreview(simple,t("fullsize"),open,()=>{
      const im=el("img");
      im.src=mediaURL("/thumb/"+tk.image);
      im.loading="lazy";
      im.alt=s.id+" "+takeNo(s,tk);
      return im;
    }));
  } else {
    const status = {
      queued: "waiting",
      running: "running",
      failed: "failed",
      cancelled: "cancelled"
    }[tk.status] || tk.status;
    const pending = btn(t(status), open, "pending");
    if (tk.status === "running") {
      pending.replaceChildren(el("strong", "stage", progressText(tk.detail)));
      if (tk.started_at != null) {
        const elapsed = el("span", "elapsed");
        elapsed.dataset.startedAt = tk.started_at;
        updateElapsed(elapsed);
        pending.append(elapsed);
      }
      const track = el("span", "activity");
      track.setAttribute("aria-hidden","true");
      pending.append(track);
    }
    box.append(pending);
  }
  const foot = el("div", "cardfoot");
  const cap = el("span", "", takeNo(s, tk) + (tk.status === "imported" ? " · " + t("source") : tk.seed !== null ? " · …" + String(tk.seed).slice(-5) : ""));
  if (tk.seed !== null) cap.title = "Seed " + tk.seed;
  if (simple && tk.image) foot.append(box.querySelector(".candidate-open"));
  foot.append(cap);
  if (tk.still_role==="end") cap.append(document.createTextNode(tr(" · 終了候補"," · Last-frame take")));
  if (tk.image) {
    const start=choiceButton(selected,()=>pick(s,tk));
    start.textContent=(selected?"✓ ":"")+tr("開始に採用","Use as first");
    const end=btn((s.end_chosen===tk.job?"✓ ":"")+tr("終了に採用","Use as last"),()=>pick(s,tk,"end"));
    if(tk.missing_file){
      start.disabled=!selected;
      end.disabled=s.end_chosen!==tk.job;
    }
    if(s.flf2v || s.end_chosen===tk.job)foot.append(start,end);
    else if(tk.still_role==="end")foot.append(end,stillMenu(tr("採用先","Choose role"),[start]));
    else foot.append(start,stillMenu(tr("採用先","Choose role"),[end]));
  }
  box.append(foot);
  for (const text of stillGenerationInfo(tk)) {
    const info = el("small", "still-info", text);
    info.title = text;
    box.append(info);
  }
  if (tk.image&&!tk.missing_file) {
    const actions = el("div", "still-actions");
    actions.append(...draftButtons(s,tk));
    box.append(actions);
  }
  return compactCandidate(box,tk.job,simple?open:null);
}
function stillMenu(label,buttons) {
  const wrap=el("span","scene-utilities"),menu=el("div","scene-assets"),open=el("button","small","▾");
  menu.popover="auto";open.type="button";open.title=label;open.setAttribute("aria-label",label);
  open.popoverTargetElement=menu;menu.append(...buttons);
  menu.onclick=e=>{if(e.target.closest("button"))menu.hidePopover();};wrap.append(open,menu);return wrap;
}
async function pick(s, tk, role="start") {
  const clear = (role==="end"?s.end_chosen:s.chosen) === tk.job;
  await act("choose", {
    job: tk.job, clear, role
  });
  await refresh();
  toast(t(clear ? "unchosen" : "restored"));
}
async function generate(ids, fixed = null, sceneUpdate = null,role="start",endUpdate=null) {
  const count = fixed ? 1 : Number($("count").value);
  return submitImageGeneration({ids,count,fixed,role,scene_update:sceneUpdate,end_update:endUpdate});
}
async function submitImageGeneration(args) {
  const projectId=pid;
  let reply=await act("generate",args);
  if(reply.gpt_quote){
    if(projectId!==pid||!gptConfirm(reply.gpt_quote,!!args.edit_image))return false;
    reply=await act("generate",{...args,gpt_confirm:reply.gpt_quote.digest});
    if(reply.gpt_quote)throw Error(tr("条件が変わりました。再確認してください","Conditions changed. Please review again."));
  }
  await refresh(true);
  toast(reply.count + t("started"));
  return true;
}
function confirmRun(ids) {
  if(!ids.length){toast(tr("静止画生成の対象シーンがありません","No scenes require stills"));return;}
  const p = openDlg(t("review"));
  const count=Number($("count").value), ends=boardScenes().filter(s=>ids.includes(s.id)&&s.flf2v).length*count;
  p.append(el("p","",ids.length+tr("シーン · 開始 "," scenes · First ")+ids.length*count+tr("枚、終了 "," · Last ")+ends+tr("枚","")),el("p","info",boardScenes().some(s=>ids.includes(s.id)&&(imageProfile(s)===GPT_IMAGE||s.flf2v&&endProfile(s)===GPT_IMAGE))?tr("GPT Imageは次の画面で料金の目安を確認します。","Review the GPT Image estimate next."):t("queueMore")));
  const modes = new Map();
  for (const s of boardScenes().filter(s=>ids.includes(s.id) && imageProfile(s)===ANIMA)) {
    const defaults = state.configs[ANIMA]?.anima_defaults;
    const enhancement = s.anima?.enhancer ?? defaults?.enhancer;
    const mode = animaEffective(defaults, s.anima, s.f.image_method)
      + (enhancement && enhancement.preset !== "off" ? " · " + enhancerName(ANIMA, enhancement.preset) : "");
    if (!modes.has(mode)) modes.set(mode, []);
    modes.get(mode).push(s.id);
  }
  for (const [mode, cuts] of modes) p.append(el("p","meta","Anima · "+mode+" — "+cuts.join(", ")));
  actions(p, btn(t("cancel"), closeDlg), btn(t("run"), async () => {
    if(!await generate(ids,null,null,"batch"))return;
    closeDlg();
  }, "primary"));
}
function stillPreview(p,s,tk) {
  const a=el("a"), im=el("img","bigimg");
  a.href=mediaURL("/img/"+tk.image);
  a.target="_blank";
  im.src=a.href;
  im.alt=s.id+" "+takeNo(s,tk);
  a.append(im);
  p.append(a);
  return im;
}
function editStillDialog(s,tk) {
  const projectId=pid;
  const p=openDlg(s.id+" · "+takeNo(s,tk)+" · "+tr("この画像を修正","Edit this image"));
  stillPreview(p,s,tk).style.maxHeight="32vh";
  const model=field(p,tr("修正に使うモデル","Editing model"),"","select");
  for(const profile of [GPT_IMAGE,QWEN21]) model.append(option(profile,profileName(profile)));
  model.value=(tk.profile || imageProfile(s))===GPT_IMAGE ? GPT_IMAGE : QWEN21;
  const prompt=field(p,tr("修正指示","Edit instruction"),"","textarea");
  prompt.placeholder=tr("例：右上の看板だけを消して、周囲と同じ白い壁にしてください。","For example, remove only the sign at the top right and extend the white wall behind it.");
  p.append(el("p","info",tr("この画像1枚と修正指示だけを使います。指定した箇所以外も変わることがあります。元画像・採用・シーンの設定は変わりません。",
    "Only this image and the instruction are used. Other details may also change. The original, selections and scene settings are preserved.")));
  const note=el("p","info");
  p.append(note);
  model.onchange=()=>{note.textContent=model.value===GPT_IMAGE
    ? tr("次に料金の目安を確認してから、OpenAIへ送信します。","Review the estimate before sending to OpenAI.")
    : tr("静止画の設定で指定したComfyUIへ送信します。","Uses the ComfyUI server configured for still images.");};
  model.onchange();
  const run=btn(tr("修正版を1枚生成","Generate one edit"),async()=>{
    if(pid!==projectId) return;
    const edit={job:tk.job,profile:model.value,prompt:prompt.value.trim()};
    model.disabled=prompt.disabled=true;
    try {
      if(await submitImageGeneration({ids:[s.id],count:1,edit_image:edit}) && run.isConnected) closeDlg();
    } finally {
      model.disabled=prompt.disabled=false;
    }
  },"primary");
  prompt.oninput=()=>{run.disabled=!prompt.value.trim();};
  prompt.oninput();
  actions(p,btn(tr("戻る","Back"),()=>inspect(s,tk)),run);
  prompt.focus();
}
async function inspect(s, tk) {
  const p = openDlg(s.id + " · " + takeNo(s, tk));
  if(tk.status==="queued")videoDetailProgress(p,s,tk,"takes");
  if (tk.missing_file) {
    p.append(el("p","warn",tr("画像ファイルが見つかりません","Image file missing")));
  } else if (tk.image) {
    stillPreview(p,s,tk);
    if(!state.project?.readonly && ["done","imported"].includes(tk.status))
      actions(p,btn(tr("この画像を修正…","Edit this image…"),()=>editStillDialog(s,tk)));
  }
  const snap = await request("/api/take?job=" + tk.job);
  if (!$("dialog").open || $("dlgtitle").textContent !== s.id + " · " + takeNo(s, tk)) return;
  if (tk.detail) p.append(el("p", tk.status === "failed" ? "dlgerror" : "info",
    tk.status === "running" ? progressText(tk.detail) : tk.detail));
  if (tk.profile===GPT_IMAGE) gptDetails(p,snap);
  else if (tk.seed !== null) {
    p.append(el("p", "meta", t("baseSeed") + " " + tk.seed + (["add_subject", "replace_subject"].includes(snap.f?.image_method) && tk.editseed !== null ? "  /  " + t("editSeed") + " " + tk.editseed : "")));
  } else p.append(el("p", "info", snap.external?tr("取り込み · ","Imported · ")+snap.external.path:t("unknownSeed")));
  if(snap.external?.last_frame) {
    const f=snap.external.last_frame;
    p.append(el("p","info",tr("元動画 ","Source clip ")+f.cut+" · "+(f.mode==="imported"?tr("取り込み","Imported"):modeName(f.mode))+" · …"+f.job.slice(-8)+" · "+(f.end-f.start)+tr(" コマ目"," / final scene frame")+" · "+f.fps+" fps"));
    actions(p,btn(tr("保存先を開く","Show in folder"),()=>act("projects/reveal",{relative:snap.external.path})));
  }
  if (snap.f || tk.profile || tk.elapsed_ms != null) {
    p.append(el("strong", "grouphead", t("details")), el("p", "meta", stillGenerationInfo(tk).join("\n")));
    const cfg = snap.config || {}, values = cfg.workflow_settings?.values || {};
    const modelFile = values["1.unet_name"] || values["1.ckpt_name"] || cfg.unet_name || cfg.ckpt_name;
    if (modelFile) p.append(el("p", "meta", modelFile));
    if (snap.anima?.lora) {
      const lora = snap.anima.lora;
      p.append(el("strong","grouphead",lora.name+" · "+lora.strength),el("p","meta",[lora.file,lora.trigger].filter(Boolean).join("\n")));
    }
  }
  if (snap.edit_source) {
    const source=s.takes.find(t=>t.job===snap.edit_source && t.image);
    p.append(el("strong","grouphead",tr("修正指示","Edit instruction")),el("p","meta",snap.edit_instruction));
    if(source) line(p,btn(tr("修正元を開く ","View original ")+takeNo(s,source),()=>inspect(s,source)));
  } else if (snap.f) {
    for (const [label, value] of [[t("prompt"), snap.f.image_prompt], [t("editPrompt"), snap.f.image_edit_prompt], [t("assets"), (snap.names || []).join(" · ")]]) {
      if (value) p.append(el("strong", "grouphead", label), el("p", "meta", value));
    }
  }
  enhancementDetails(p,snap.anima ? ANIMA : QWEN21,snap.anima?.enhancer || snap.enhancer,
    snap.prompt_enhancement,snap.edit_prompt_enhancement);
  const buttons = [...(tk.profile===GPT_IMAGE?[]:[btn(diagnosticName(),()=>diagnosticsDialog(tk.job))]),candidateDeleteButton("image",tk)];
  if (snap.f && !snap.edit_source) buttons.push(btn(t("editTake"), () => tk.still_role==="end"?endDialog(s,snap,tk):edit(s, snap, tk)));
  if (!snap.edit_source && (tk.still_role==="end"?endProfile(s):imageProfile(s))!==GPT_IMAGE && tk.seed !== null && tk.editseed !== null) buttons.push(btn(t("fixed"), async () => {
    await generate([s.id], [tk.seed, tk.editseed],null,tk.still_role==="end"?"end":"start");
    closeDlg();
  }));
  if (tk.image) for (const [role,key,label] of [["start","chosen",tr("開始に採用","Use as first")],["end","end_chosen",tr("終了に採用","Use as last")]]) {
    if(tk.missing_file&&s[key]!==tk.job)continue;
    buttons.push(btn((s[key]===tk.job?"✓ ":"")+label,async()=>{await pick(s,tk,role);closeDlg();}));
  }
  actions(p, ...buttons);
}
function frameEditorTabs(panel,s,current,save) {
  const values=()=>JSON.stringify([...panel.querySelectorAll("input,textarea,select")].map(e=>[e.value,e.checked]));
  let initial;
  async function switchFrame(open) {
    if(initial!==values()){await save();await refresh(true);}
    open(boardScenes().find(c=>c.id===s.id)||s);
  }
  const first=btn(tr("開始画像","First frame"),()=>switchFrame(edit)),last=btn(tr("終了画像","Last frame"),()=>switchFrame(endDialog));
  (current==="start"?first:last).disabled=true;
  line(panel,first,last);
  return ()=>{initial=values();};
}
function endDialog(s,snapshot=null,take=null) {
  const p=openDlg(s.id+" · "+tr("終了画像","Last frame")), saved=s.end_settings||{};
  const ready=frameEditorTabs(p,s,"end",()=>act("end-settings",update()));
  const source=field(p,tr("作り方","Method"),"","select");
  for(const [key,ja,en] of [["start","開始画像を元に描く","Edit the starting still"],
      ["direct","独立して新規生成","Generate independently"],["with_reference","参照画像から生成","Generate with a reference"]])source.append(option(key,tr(ja,en)));
  source.value=snapshot?(snapshot.start_source?"start":snapshot.f.image_method):saved.source||"start";
  const model=field(p,t("profile"),"","select");
  for(const key of [QWEN21,GPT_IMAGE,ANIMA,ORIGINAL,HIDREAM])model.append(option(key,profileName(key)));
  const auto=option("auto","");model.prepend(auto);
  model.value=snapshot?.config?.profile||saved.profile||"auto";
  const prompt=field(p,tr("終了画像のプロンプト","Last-frame prompt"),snapshot?.f?.image_prompt??saved.prompt??"","textarea");
  let refs=[...(snapshot?.names||saved.refs||[])];
  const slots=el("div");p.append(slots);
  function show(){
    auto.textContent=tr("自動","Auto")+" · "+profileName(endProfile(s,source.value,"auto"));
    for(const o of model.options)o.disabled=o!==auto&&(source.value==="start"?![QWEN21,GPT_IMAGE].includes(o.value):source.value==="with_reference"&&o.value===ORIGINAL);
    if([...model.options].find(o=>o.value===model.value)?.disabled)model.value=QWEN21;
    const effective=endProfile(s,source.value,model.value);
    for(const b of seedButtons)b.hidden=effective===GPT_IMAGE;
    slots.hidden=source.value!=="with_reference";slots.replaceChildren();if(slots.hidden)return;
    if(!refs.length)refs.push("");
    refs.forEach((name,i)=>{
      const sel=field(slots,tr("参照画像 ","Reference ")+(i+1),"","select");
      sel.append(option("","—"));for(const n of state.refs)sel.append(option(n,n));
      sel.value=name;sel.onchange=()=>refs[i]=sel.value;
      if(refs.length>1)sel.parentElement.append(btn(tr("この参照を外す","Remove this reference"),()=>{refs.splice(i,1);show();},"small"));
    });
    if(effective!==ANIMA&&refs.length<10)slots.append(btn(tr("参照枠を追加","Add reference slot"),()=>{refs.push("");show();}));
  }
  source.onchange=show;model.onchange=show;
  const update=()=>({cut:s.id,original:s.end_settings,settings:{source:source.value,profile:model.value,
    prompt:prompt.value,refs:source.value==="with_reference"?refs.filter(Boolean):[]}});
  const submit=async fixed=>{if(await generate([s.id],fixed,null,"end",update()))closeDlg();};
  const seedButtons=[btn(t("seed"),()=>seedDialog(s,submit,"direct")),
    ...(take?.seed!=null?[btn(t("saveSame"),()=>submit([take.seed,take.editseed]))]:[])];
  show();
  actions(p,btn(t("save"),async()=>{await act("end-settings",update());await refresh(true);closeDlg();}),
    ...seedButtons,
    btn(tr("保存して終了画像を生成","Save and generate last frame"),()=>submit(null),"primary"));
  ready();
}
function edit(s, snapshot = null, take = null) {
  const p = openDlg(s.id + " · " + t("edit")),
    f = snapshot?.f || s.f;
  const ready=frameEditorTabs(p,s,"start",()=>act("scene",sceneUpdate()));
  const profile = field(p, t("profile"), "", "select");
  const initial = f.image_profile || "generic-image";
  [...new Set(["project", QWEN21, GPT_IMAGE, ORIGINAL, ANIMA, HIDREAM, "generic-image", initial])].forEach(key => profile.append(option(key,profileName(key))));
  profile.value = initial;
  const method = field(p, t("method"), "", "select");
  ["direct", "with_reference", "add_subject", "replace_subject"].forEach(k => method.append(option(k, t(k))));
  method.value = f.image_method;
  const prompt = field(p, t("prompt"), f.image_prompt, "textarea"),
    ep = field(p, t("editPrompt"), f.image_edit_prompt, "textarea");
  const animaInitial = {...(snapshot?.anima || s.anima)};
  // A candidate stores resolved generation settings. Scene inheritance belongs to the current scene.
  if (s.anima?.enhancer) animaInitial.enhancer = s.anima.enhancer;
  else delete animaInitial.enhancer;
  const animaControls = animaSelectionFields(p, animaInitial, true);
  const qwen = enhancerFields(p,QWEN21,s.qwen_enhancer,state.configs[QWEN21]?.enhancer,true);
  const effective=()=>profile.value==="project"?(state.image_default||QWEN21):profile.value;
  const usesQwen = () => [QWEN21,"generic-image"].includes(effective());
  const dialect = el("p", "info", tr(
    "HiDreamはお試し対応です。英語で指示し、参照を image 1 / image 2 の順で説明します。例: Replace the person in image 1 with the person from image 2. Keep the background and pose of image 1. Preserve the face and hairstyle of image 2. Qwen用の文は自動変換しません。",
    "HiDream trial: write instructions in English and describe references as image 1 / image 2 in input order. Example: Replace the person in image 1 with the person from image 2. Keep the background and pose of image 1. Preserve the face and hairstyle of image 2. Qwen prompts are not automatically converted."));
  p.append(dialect);
  const animaHint = el("p", "info", tr(
    "Animaは人物参照1枚から完成した場面を直接描きます。背景の下絵は不要です。画像プロンプトには英語で場所・姿勢・構図・光を指定してください。参照番号や人物を差し替える指示は不要です。別モデルの文は自動変換しません。",
    "Anima draws the finished scene from one character reference. No base image is needed. Describe the setting, pose, framing and light in English in the still prompt. No image-number tokens or replacement instructions are needed. Prompts from other models are not translated automatically."));
  p.append(animaHint);
  const reset = btn(t("resetPrompts"), () => {
    prompt.value = s.prompt_defaults.image_prompt;
    ep.value = s.prompt_defaults.image_edit_prompt;
    prompt.focus();
  }, "small");
  reset.title = t("resetHint");
  p.append(reset);
  const panel = el("div");
  p.append(panel);
  const hint = el("p", "info", t("declaredHint"));
  let slots = [...(snapshot?.names || s.refs)];
  const slotLabel = i => effective() === ANIMA ? tr("人物参照", "Character reference") : effective() === HIDREAM ? "image " + i : "<image" + i + ">";
  function slotDraw() {
    animaControls.show(effective(), method.value);
    qwen.panel.hidden = !usesQwen();
    ep.parentElement.hidden = !["add_subject", "replace_subject"].includes(method.value);
    panel.replaceChildren();
    panel.hidden = method.value === "direct";
    if (panel.hidden) return;
    panel.append(el("strong", "grouphead", t("slots")));
    if (f.reference_assets || f.image_bindings) panel.append(el("p", "meta", t("declared") + "\n" + [f.reference_assets, f.image_bindings].filter(Boolean).join("\n")));
    const two = method.value !== "with_reference";
    if (two) panel.append(hint, el("p", "info", slotLabel(1) + "  " + t("baseSlot")));
    if (!slots.length) slots.push("");
    slots.forEach((name, i) => {
      const s = el("select");
      s.append(option("", t("selectRef")));
      state.refs.forEach(x => s.append(option(x, x)));
      s.value = name;
      s.onchange = () => slots[i] = s.value;
      const l = line(panel, el("span", "", slotLabel(i + (two ? 2 : 1))), s, btn("−", () => {
        slots.splice(i, 1);
        slotDraw();
      }));
      l.classList.add("refslot");
    });
    const addReference = btn(t("addslot"), () => {
      slots.push("");
      slotDraw();
    }, "small");
    addReference.disabled = slots.length >= (effective() === ANIMA ? 1 : two ? 9 : 10);
    panel.append(addReference);
    if (!state.refs.length) panel.append(el("p", "info", t("anyRefs")));
  }
  method.onchange = slotDraw;
  const cloudHint=el("p","info",tr("GPT Imageは直接生成と参照生成に対応します。文章と入力画像をOpenAIに送信し、API利用料がかかります。","GPT Image supports direct and reference modes. Prompts and images go to OpenAI and incur API costs."));
  p.append(cloudHint);
  function showMethod(switching=false) {
    const cloud=effective()===GPT_IMAGE;
    cloudHint.hidden=!cloud;
    for(const b of seedButtons)b.hidden=cloud;
    runButton.textContent=cloud?tr("保存して生成","Save and generate"):t("saveRoll");
    dialect.hidden = effective() !== HIDREAM;
    animaHint.hidden = effective() !== ANIMA;
    for (const item of method.options) item.disabled = (cloud || effective() === ANIMA) && ["add_subject", "replace_subject"].includes(item.value);
    if (switching && (cloud || effective() === ANIMA) && ["add_subject", "replace_subject"].includes(method.value)) method.value = "with_reference";
    method.disabled = effective() === ORIGINAL && (switching || method.value==="direct");
    if (switching && method.disabled) method.value = "direct";
    if(effective()===ORIGINAL)for(const item of method.options)item.disabled=item.value!=="direct";
    slotDraw();
  }
  let previousProfile = initial;
  profile.onchange = () => {
    if ([ANIMA,GPT_IMAGE].includes(effective()) && ["add_subject","replace_subject"].includes(method.value)
        && !confirm(tr("参照つき一段階生成に切り替えます。保存すると2段階目の編集文が外れます。必要な指示を開始画像の文にまとめ、参照番号を確認してください。切り替えますか？",
          "Switch to a single reference pass? Saving will remove the second edit prompt. Combine the instructions and review the reference numbers before saving."))) {
      profile.value=previousProfile;
      return;
    }
    previousProfile=profile.value;
    showMethod(true);
  };
  const ctrl = field(p, t("controls"), f.image_controls || "");
  p.append(el("p", "info", t("afterEdit")));
  function sceneUpdate() {
    if([...method.options].some(o=>o.value===method.value&&o.disabled))
      throw Error(tr("選んだモデルに対応する生成方式に変更してください。","Choose a method supported by this model."));
    if (effective() === ANIMA && method.value === "with_reference" && slots.length !== 1) throw Error(tr("Animaの人物参照は1枚にしてください", "Select exactly one character reference for Anima"));
    if (method.value !== "direct" && slots.some(x => !x)) throw Error(t("selectRef"));
    const bound = method.value === "direct" ? [] : slots;
    const changeRefs = snapshot || method.value !== f.image_method || profile.value !== initial || effective() === ORIGINAL || bound.join("\n") !== s.refs.join("\n");
    const two = ["add_subject", "replace_subject"].includes(method.value);
    const fields = {
      image_method: method.value,
      image_prompt: prompt.value,
      image_edit_prompt: two ? ep.value : "",
      image_profile: profile.value,
      image_controls: ctrl.value
    };
    if (changeRefs) {
      fields.reference_assets = bound.join(" / ");
      fields.image_bindings = bound.map((x, i) => "<image" + (i + (two ? 2 : 1)) + "> = " + x).join(" / ");
    }
    return {
      cut: s.id,
      original: s.f,
      fields,
      ...(effective() === ANIMA ? {anima:animaControls.value(), original_anima:s.anima || {}} : {}),
      ...(usesQwen() ? {qwen_enhancer:qwen.value(), original_qwen_enhancer:s.qwen_enhancer} : {}),
      refs: bound
    };
  }
  async function submit(fixed) {
    if(await generate([s.id], fixed, sceneUpdate()))closeDlg();
  }
  const buttons = [btn(t("save"), async () => {
    await act("scene", sceneUpdate());
    await refresh(true);
    closeDlg();
    toast(t("saved"));
  }), btn(t("seed"), () => seedDialog(s, submit, method.value))];
  if (take?.seed != null && take?.editseed != null) buttons.push(btn(t("saveSame"), () => submit([take.seed, take.editseed])));
  const seedButtons=buttons.slice(1);
  const runButton=btn(t("saveRoll"), () => submit(null), "primary");
  buttons.push(runButton);
  showMethod();
  actions(p, ...buttons);
  ready();
}
function seedDialog(s, submit, method) {
  const p = openDlg(s.id + " · " + t("seed"));
  p.append(el("p", "info", t("seedhelp")));
  const a = field(p, t("baseSeed"), "1"),
    b = field(p, t("editSeed"), "1");
  b.parentElement.hidden = !["add_subject","replace_subject"].includes(method);
  actions(p, btn(t("useSeed"), async () => {
    if (!a.value.trim() || !b.value.trim()) throw Error(t("seed"));
    await submit([Number(a.value), Number(b.value)]);
  }, "primary"));
}
function refsDialog() {
  const p = openDlg(t("assets"));
  p.append(el("p", "info", t("refsHint")));
  const ls = el("div", "reflist");
  state.refs.forEach(n => ls.append(el("span", "token", n)));
  p.append(ls);
  actions(p, btn(t("upload"), () => $("assets").click(), "primary"));
}
function endpointField(panel, key, label, current) {
  if (!state.endpoints) return field(panel, label, current);
  const input = field(panel, label, state.endpoints.overrides[key] || "");
  input.placeholder = state.endpoints.default;
  const hint = el("p", "info", tr("空欄は既定の接続先を使用", "Leave blank to use the default server") + " · " + state.endpoints.default);
  panel.append(hint);
  if (state.endpoints.overrides[key]) {
    const reset = btn(tr("個別指定を解除", "Clear override"), async () => {
      await request("/api/environment/inherit", {key});
      input.value = "";
      reset.remove();
      await refresh(true);
      input.placeholder = state.endpoints.default;
      toast(tr("既定の接続先に戻しました", "Now using the default server"));
    });
    hint.append(document.createTextNode(" "), reset);
  }
  return input;
}
function stillSizeControls(parent, profile) {
  const current = state.video.cfg.still_size || null;
  const workflowSize = state.workflow_sizes[profile];
  const landscape = [[512,288],[1024,576],[1536,864],[2048,1152],[2560,1440]];
  const classic = [[640,480],[768,576],[1024,768],[1280,960],[1536,1152]];
  const portrait = sizes => sizes.map(([w,h]) => [h,w]);
  const groups = [
    [tr("横長 16:9","Landscape 16:9"),landscape],
    [tr("縦長 9:16","Portrait 9:16"),portrait(landscape)],
    [tr("正方形 1:1","Square 1:1"),[512,640,768,896,1024,1280,1536].map(n => [n,n])],
    ["4:3",classic], ["3:4",portrait(classic)]
  ];
  const select = field(parent,tr("開始画像の出力サイズ（作品共通）","Still image size (project-wide)"),"","select");
  select.append(option("workflow",tr("モデルのワークフロー設定を使う","Use model workflow size")));
  for (const [label,sizes] of groups) {
    const group = el("optgroup");
    group.label = label;
    for (const size of sizes) group.append(option(size.join("x"),size.join(" × ")));
    select.append(group);
  }
  select.append(option("custom",tr("カスタム","Custom")));
  const key = current?.join("x");
  select.value = current ? ([...select.options].some(o => o.value === key) ? key : "custom") : "workflow";
  const dims = el("div","still-dimensions");
  parent.append(dims);
  const [width,height] = [tr("幅 (px)","Width (px)"),tr("高さ (px)","Height (px)")].map((label,i) => {
    const input = field(dims,label,(current || workflowSize)[i]);
    input.type = "number"; input.min = 64; input.max = 4096; input.step = 32;
    return input;
  });
  function sync() {
    const inherit = select.value === "workflow";
    if (select.value !== "custom") [width.value,height.value] = inherit ? workflowSize : select.value.split("x");
    width.disabled = height.disabled = inherit;
  }
  select.onchange = sync;
  width.oninput = height.oninput = () => { select.value = "custom"; };
  sync();
  actions(parent,btn(tr("画像サイズを保存","Save still size"),async () => {
    const inherit = select.value === "workflow";
    if (!inherit && (![width,height].every(n => n.value && n.reportValidity()))) {
      throw Error(tr("幅と高さは64〜4096の32の倍数で指定してください","Use multiples of 32 from 64 to 4096 for both dimensions"));
    }
    await request("/api/still-size",{pid,original:current,size:inherit ? null : [width.valueAsNumber,height.valueAsNumber]});
    await refresh(true); settings(profile); toast(tr("画像サイズを保存しました","Still size saved"));
  }));
}
function settings(selectedProfile) {
  const p = openDlg(t("imageSettings"));
  const profiles = [QWEN21, GPT_IMAGE, ORIGINAL, ANIMA, HIDREAM];
  const current=state.image_default||QWEN21;
  if(pid){
    const def=field(p,tr("作品の既定画像モデル","Default image model"),"","select");
    def.id="defaultStillModel";
    profiles.forEach(key=>def.append(option(key,profileName(key))));
    def.value=current;
    p.append(el("small","info",tr("「作品設定を使う」のシーンに適用します。個別指定・予約済みの生成は維持します。変更した設定は次の新規作品でも使います。",
      "Applies to scenes using project settings. Overrides and queued jobs stay unchanged. Changed preferences also apply to new projects.")));
    actions(p,btn(tr("既定モデルを保存","Save default model"),async()=>{
      const result=await act("image-default",{model:def.value,original:current});
      await refresh(true);settings(def.value);
      if(result.warnings?.length)alert(result.warnings.join("\n"));else toast(t("saved"));
    }));
  }
  const renderer = field(p,tr("モデル別の詳細設定","Model-specific settings"), "", "select");
  profiles.forEach(key => renderer.append(option(key,profileName(key))));
  renderer.value = profiles.includes(selectedProfile) ? selectedProfile : current;
  const modelFields = el("div");
  p.append(modelFields);
  function showFields() {
    modelFields.replaceChildren();
    const profile = renderer.value;
    if (profile===GPT_IMAGE){perform(()=>gptControls(modelFields));return;}
    const config = state.configs[profile];
    if (pid) stillSizeControls(modelFields, profile);
    const url = endpointField(modelFields, profile, "ComfyUI URL", config.url);
    actions(modelFields, btn(t("connected"), async () => {
      await request("/api/connect", {profile, url: url.value});
      verified = true;
      await refresh(true);
      settings(profile);
      toast(t("connectedOK"));
    }));
    if (profile === ANIMA && pid) animaProjectControls(modelFields, config);
    if (profile === QWEN21 && pid) {
      const qwen=enhancerFields(modelFields,profile,config.enhancer,null,false);
      actions(modelFields,btn(tr("作品設定を保存","Save project settings"),async()=>{
        await act("qwen-enhancer",{original:config.enhancer,selection:qwen.value()});
        await refresh(true);settings(profile);toast(t("saved"));
      }));
    }
    workflowControls(modelFields, profile, url, config, () => settings(profile));
  }
  renderer.onchange = showFields;
  showFields();
}
async function switchTo(id) {
  if(typeof timelinePreview!=="undefined") timelinePreview?.pause();
  pid = id;
  marked.clear();
  lastState = "";
  await refresh(true);
}
function newProject() { portableNewProject(); }
function importer() {
  if (!pid) {
    importNew = true;
    $("files").click();
    return;
  }
  const p = openDlg(t("import"));
  p.append(el("p", "info", t("importInfo")));
  p.append(el("p","info",tr("スキルの初回制作ZIPは工程②でまとめて読み込めます。CSVを単独で読み込む場合は、続けて同じセットのMV用SRTを登録してください。SRT適用後の通常読み込みでは区切りを保持します。",
    "Import the skill's planning ZIP in step 2. When importing a cut sheet separately, follow it with the matching MV SRT. Normal imports preserve an applied SRT's timing.")));
  actions(p, btn(t("chooseFile"), () => {
    importNew = false;
    $("files").click();
  }, "primary"));
  timelineRecoveryControl(p);
}
$("files").onchange = () => perform(async () => {
  const f = $("files").files[0];
  if (!f) return;
  $("files").value = "";
  const raw = await f.text();
  if (!pid || importNew) {
    importNew = false;
    portableNewProject({name:f.name.replace(/\.[^.]+$/, ""),raw,filename:f.name});
    return;
  } else {
    const result = await act("import", {raw,filename:f.name});
    cutinBoard=result.ids.length>0&&result.ids.every(id=>state.cutins?.some(s=>s.id===id));
    marked = new Set(result.ids);
    await refresh(true);
  }
  closeDlg();
  toast(t("imported"));
});
$("assets").onchange = () => perform(async () => {
  const files = [...$("assets").files];
  $("assets").value = "";
  for (const f of files) {
    await uploadProjectReference(pid, f);
  }
  await refresh(true);
  refsDialog();
});
$("settings").onclick = settings;
$("new").onclick = newProject;
$("import").onclick = importer;
$("start").onclick = ()=>pid?chooseInitialBundle():portableNewProject();
$("startImages").onclick = ()=>startFromBundle(false);
$("refs").onclick = refsDialog;
$("lang").onclick = () => {
  en = !en;
  localStorage.setItem("studio:lang", en ? "en" : "ja");
  draw();
};
$("project").onchange = () => {
  const value=$("project").value;
  if(editMode&&manualEdit.draft){
    $("project").value=pid;
    return manualEdit.guard(()=>value==="__open__"?portableOpenProject():switchTo(value));
  }
  if(value==='__open__'){$("project").value=pid;portableOpenProject();}
  else perform(() => switchTo(value));
};
$("allcheck").onchange = () => {
  marked = $("allcheck").checked ? new Set(displayedScenes().map(s => s.id)) : new Set();
  draw();
};
$("batch").onclick = () => confirmRun([...marked].filter(id=>!boardScenes().find(s=>s.id===id)?.t2v));
$("allrun").onclick = () => confirmRun(boardScenes().filter(s=>!s.t2v).map(s => s.id));
$("chooseLatest").onclick = () => perform(async () => {
  const button = $("chooseLatest");
  button.disabled = true;
  try {
    const result = await act("choose-latest",cutinBoard?{cutins:true}:{});
    await refresh(true);
    const summary=[result.count + t("latestChosen")];
    if(result.fallback)summary.push(tr("ファイル不足で以前の候補を採用 ","Missing files, used earlier takes ")+result.fallback);
    if(result.unavailable)summary.push(tr("画像が見つからず未採用 ","No file available, skipped ")+result.unavailable);
    toast(summary.join(" · "));
  } catch (error) {
    draw();
    throw error;
  }
});
$("stop").onclick = () => perform(async () => {
  if (confirm(t("confirmStop"))) {
    await act("stop");
    await refresh();
  }
});
async function downloadZip(r, filename) {
  if (!r.ok) throw Error((await r.json()).error);
  const saved=r.headers?.get("X-MV-Saved-Path");
  if(saved){await r.arrayBuffer();savedFile(decodeURIComponent(saved));return;}
  const url = URL.createObjectURL(await r.blob());
  const a = el("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
$("export").onclick = () => perform(async () => {
  if (state.cuts.some(s => !s.chosen && !s.t2v) && !confirm(t("partial"))) return;
  const result=await act("projects/export-stills");savedFile(result.path);
});
window.addEventListener("focus", pollState);
$("dialog").addEventListener("close",stopDialogMedia);
$("dialog").addEventListener("cancel",stopDialogMedia);
if(typeof setupProjects==="function") setupProjects();
if(typeof setupStudioExit==="function") setupStudioExit();
perform(() => refresh(true));
setInterval(() => document.querySelectorAll(".elapsed").forEach(updateElapsed), 1000);
setInterval(pollState, 1800);
