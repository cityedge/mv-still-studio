"use strict";
function workspaceHeader() {
  const controls=[
    ["projectAssets","原曲・SRT・画像セット","Song, SRT & image bundle",()=>videoSettings("assets")],
    ["folderStills","フォルダーから静止画を取り込む","Import stills from folder",()=>importSceneMedia(null,"image")],
    ["folderClips","フォルダーから動画を取り込む","Import clips from folder",()=>importSceneMedia(null,"video")],
    ["environmentSettings","導入環境・ComfyUI接続先","Environment & ComfyUI servers",openEnvironmentSettings],
    ["projectVideoSettings","動画生成設定","Video generation settings",()=>videoSettings("model")],
    ["videoExport","シーン別WAVを書き出す","Export scene WAVs",()=>sceneAudioControls(openDlg(tr("シーン別WAV","Scene WAVs")))],
    ["fileUpscale","単体動画の超解像","Upscale a video file",fileUpscaleDialog],
    ["separateVocals","原曲のボーカル分離（Demucs）","Separate song vocals (Demucs)",vocalSeparationDialog],
    ["clipUpscale","採用動画の超解像","Upscale adopted clips",()=>upscaleDialog()],
    ["gpuRelease","GPUメモリを解放","Release GPU memory",memoryDialog]
  ];
  for(const id of ["editExportRule","generatePreviewVideo","previewVideoResults","finalVideoExport"])$(id).hidden=!editMode;
  $("finalVideoExport").textContent=tr("本番MP4を書き出す","Export final MP4");
  $("finalVideoExport").disabled=!!state.project?.readonly;
  $("finalVideoExport").onclick=()=>perform(exportsDialog);
  for(const [id,ja,eng,fn] of controls) {
    const b=$(id);b.textContent=tr(ja,eng);b.onclick=()=>perform(fn);
    b.disabled=["projectVideoSettings","videoExport","clipUpscale","separateVocals"].includes(id)&&!pid;
    if(id==="folderStills"||id==="folderClips")b.disabled=!boardScenes().length||!!state.project?.readonly;
  }
  for(const menu of document.querySelectorAll(".appmenu")) {
    menu.onclick=e=>{if(e.target.closest("button")) menu.open=false;};
    menu.ontoggle=()=>{if(menu.open) for(const other of document.querySelectorAll(".appmenu")) if(other!==menu) other.open=false;};
  }
}
function candidatePreview(simple,label,open,makeMedia) {
  const button=btn(simple?label:"",open,simple?"candidate-open":"thumb");
  button.title=label;
  if(!simple)button.append(makeMedia());
  return button;
}
function videoCandidatePreview(simple,src,label,open) {
  return candidatePreview(simple,label,open,()=>{
    const video=el("video");
    video.muted=true;video.preload="metadata";video.src=src+"#t=0.01";
    return video;
  });
}
function compactCandidate(box,job,openFromCard=null) {
  box.dataset.job=job;
  const meta=el("div","cardmeta");
  const children=Array.from(box.children);
  if(openFromCard) {
    box.classList.add("simple-card");
    box.onclick=e=>{if(!e.target.closest("button,input,select,textarea,a,label"))perform(openFromCard);};
    meta.append(...children);
  } else {
    for(const child of children.slice(1))meta.append(child);
  }
  box.append(meta);
  return box;
}

let vocalDialogView=null;
function vocalLabel(v) {
  if(!v)return "";
  if(v.status==="running"){
    const {phase,percent}=v.progress||{};
    if(phase==="prepare")return tr("ボーカル分離 準備中","Preparing vocals");
    if(phase==="normalize")return tr("ボーカル音声変換中","Converting vocals");
    if(phase==="verify"||percent===100)return tr("ボーカル保存中","Saving vocals");
    return tr("ボーカル分離中","Separating vocals")+(Number.isFinite(percent)?" "+percent+"%":"");
  }
  return {done:tr("✓ ボーカル分離完了","✓ Vocals ready"),failed:tr("！ボーカル分離失敗","! Separation failed"),
    missing:tr("！分離WAVなし","! Vocal WAV missing")}[v.status]||"";
}
function vocalElapsed(v){
  const elapsed=el("span","elapsed");
  elapsed.dataset.startedAt=v.progress.started_at;
  updateElapsed(elapsed);
  return elapsed;
}
function updateVocalViews(){
  const v=state.video?.vocals,label=vocalLabel(v);
  if(pid&&label){
    let button=$("vocalStatus");
    if(!button){
      button=btn("",vocalSeparationDialog);
      button.id="vocalStatus";
      $("projectStatus").append(button);
    }
    button.dataset.status=v.status;
    button.title=tr("ボーカル分離の詳細を開く","View vocal separation details");
    button.replaceChildren(label);
    if(v.progress?.started_at)button.append(vocalElapsed(v));
  }
  if(v&&vocalDialogView)vocalDialogView(v,label);
}
function vocalSeparationDialog() {
  const owner=pid, p=openDlg(tr("原曲のボーカル分離（Demucs）","Separate song vocals (Demucs)"));
  const song=el("strong"),status=el("strong"),bar=el("progress"),hint=el("div","info"),detail=el("div","vocal-detail");
  const panel=el("div","vocal-progress");
  bar.max=100;
  bar.setAttribute("aria-label",tr("Demucsの分離工程","Demucs separation progress"));
  panel.append(status,bar,hint,detail);
  p.append(song,el("p","info",tr("曲全体を一度分離します。使いたいシーンの「LTX」→「歌唱ガイド音源」で分離ボーカルを選んでください。プレビューと完成MVには原曲が流れます。",
    "Separate the whole song once. Choose Isolated vocals under LTX → Singing guide audio for each scene. Previews and the finished MV play the original mix.")),panel);
  let sending=false;
  const start=el("button","primary");
  start.onclick=()=>perform(async()=>{
    if(sending||start.disabled||pid!==owner)return;
    sending=start.disabled=true;
    try{
      await V("vocal-separate",{pid:owner,audio:state.video.vocals.audio});
      if(pid===owner)await refresh();
    }finally{
      sending=false;
      if(pid===owner&&start.isConnected)updateVocalViews();
    }
  });
  actions(p,start,btn(tr("閉じる","Close"),closeDlg));
  vocalDialogView=(v,label)=>{
    if(pid!==owner||!status.isConnected||!$("dialog").open)return;
    const running=v.status==="running",ready=v.status==="done",pct=v.progress?.percent;
    song.textContent=state.video.audio||tr("原曲未登録","No project song");
    panel.dataset.status=v.status;
    status.replaceChildren(label||tr("未作成","Not yet separated"));
    if(v.progress?.started_at)status.append(vocalElapsed(v));
    bar.hidden=!running;
    if(Number.isFinite(pct)&&pct<100)bar.value=pct;
    else bar.removeAttribute("value");
    hint.textContent=running?tr("この画面を閉じても処理は続きます。Studio上部の分離状況から再び開けます。","You can close this dialog. Separation continues. Click the status at the top to return.")
      :!v.installed&&!ready?tr("分離するには Install_Demucs.cmd を実行してください。","Run Install_Demucs.cmd to enable separation."):"";
    hint.hidden=!hint.textContent;
    detail.textContent=v.stem?"generated/stems/"+v.stem:v.detail||"";
    detail.hidden=!detail.textContent;
    start.textContent=["failed","missing"].includes(v.status)?tr("再試行","Retry"):tr("ボーカルを分離","Separate vocals");
    start.hidden=running||ready;
    start.disabled=sending||!!state.project?.readonly||!v.audio||!v.installed||running||ready;
  };
  updateVocalViews();
}
function stopDialogMedia() {
  if(typeof closeDeliveryPreview==="function")closeDeliveryPreview();
  vocalDialogView=null;
  if(typeof editBoundary!=="undefined")editBoundary.dispose();
  if(typeof disposeBoundaryTiming==="function")disposeBoundaryTiming();
  if(typeof dialogColorView!=="undefined"&&dialogColorView){dialogColorView.close();dialogColorView=null;}
  for(const media of $("dialog").querySelectorAll("video,audio")) media.pause();
}
