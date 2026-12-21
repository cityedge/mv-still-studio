"use strict";
function workspaceHeader() {
  const controls=[
    ["projectAssets","原曲・SRT・画像セット","Song, SRT & image bundle",()=>videoSettings("assets")],
    ["folderStills","フォルダーから静止画を取り込む","Import stills from folder",()=>importSceneMedia(null,"image")],
    ["folderClips","フォルダーから動画を取り込む","Import clips from folder",()=>importSceneMedia(null,"video")],
    ["environmentSettings","導入環境・ComfyUI接続先","Environment & ComfyUI servers",openEnvironmentSettings],
    ["projectVideoSettings","動画生成設定","Video generation settings",()=>videoSettings("model")],
    ["videoExport","動画・WAVを書き出す","Export video / WAV",exportsDialog],
    ["fileUpscale","単体動画の超解像","Upscale a video file",fileUpscaleDialog],
    ["separateVocals","原曲のボーカル分離（Demucs）","Separate song vocals (Demucs)",vocalSeparationDialog],
    ["clipUpscale","採用動画の超解像","Upscale adopted clips",()=>upscaleDialog()],
    ["gpuRelease","GPUメモリを解放","Release GPU memory",memoryDialog]
  ];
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

async function vocalSeparationDialog() {
  const owner=pid, p=openDlg(tr("原曲のボーカル分離（Demucs）","Separate song vocals (Demucs)"));
  const song=el("strong","",state.video.audio||tr("原曲未登録","No project song"));
  const status=el("p","info"), path=el("code"), install=el("p","info");
  p.append(song,el("p","info",tr("曲全体を一度分離します。使いたいシーンの「LTX」→「歌唱ガイド音源」で分離ボーカルを選んでください。プレビューと完成MVには原曲が流れます。",
    "Separate the whole song once. Choose Isolated vocals under LTX → Singing guide audio for each scene. Previews and the finished MV play the original mix.")),status,path,install);
  let current;
  const active=()=>pid===owner&&status.isConnected&&$("dialog").open;
  const start=btn(tr("ボーカルを分離","Separate vocals"),async()=>{
    if(!active())return;
    start.disabled=true;
    try {await V("vocal-separate",{pid:owner,audio:current.audio});} finally {if(active())await update();}
  },"primary");
  start.disabled=true;
  actions(p,start,btn(tr("閉じる","Close"),closeDlg));
  const labels={none:tr("未作成","Not yet separated"),running:tr("分離中… この画面は閉じられます。","Separating… You can close this dialog."),
    done:tr("分離ボーカルを使用できます。","Isolated vocals are ready."),failed:tr("分離に失敗しました。","Separation failed."),missing:tr("分離WAVが見つかりません。","Vocal WAV is missing.")};
  async function update(){
    const result=await V("vocal-status",{pid:owner});
    if(!active())return;
    current=result;
    status.textContent=(labels[current.status]||"")+" "+(current.detail||"");
    path.textContent=current.stem?"generated/stems/"+current.stem:"";
    install.textContent=current.installed||current.stem?"":tr("分離するには Install_Demucs.cmd を実行してください。","Run Install_Demucs.cmd to enable separation.");
    start.disabled=!!state.project?.readonly||!current.audio||!current.installed||["running","done"].includes(current.status);
    if(current.status==="running")setTimeout(()=>{if(active())update().catch(fault);},1500);
    else if(state.video.vocals?.status!==current.status)await refresh(true);
  }
  await update();
}
function stopDialogMedia() {
  if(typeof editBoundary!=="undefined")editBoundary.dispose();
  if(typeof disposeBoundaryTiming==="function")disposeBoundaryTiming();
  if(typeof dialogColorView!=="undefined"&&dialogColorView){dialogColorView.close();dialogColorView=null;}
  for(const media of $("dialog").querySelectorAll("video,audio")) media.pause();
}
