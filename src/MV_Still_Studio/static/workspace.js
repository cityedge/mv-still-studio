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
    ["clipUpscale","採用動画の超解像","Upscale adopted clips",()=>upscaleDialog()],
    ["gpuRelease","GPUメモリを解放","Release GPU memory",memoryDialog]
  ];
  for(const [id,ja,eng,fn] of controls) {
    const b=$(id);b.textContent=tr(ja,eng);b.onclick=()=>perform(fn);
    b.disabled=["projectVideoSettings","videoExport","clipUpscale"].includes(id)&&!pid;
    if(id==="folderStills"||id==="folderClips")b.disabled=!state.cuts.length||!!state.project?.readonly;
  }
  for(const menu of document.querySelectorAll(".appmenu")) {
    menu.onclick=e=>{if(e.target.closest("button")) menu.open=false;};
    menu.ontoggle=()=>{if(menu.open) for(const other of document.querySelectorAll(".appmenu")) if(other!==menu) other.open=false;};
  }
}
function compactCandidate(box,job) {
  box.dataset.job=job;
  const meta=el("div","cardmeta");
  // Keep the thumbnail/pending tile at left; all controls and metadata at right.
  const children=Array.from(box.children);
  for(const child of children.slice(1)) meta.append(child);
  box.append(meta);
  return box;
}
function stopDialogMedia() {
  if(typeof dialogColorView!=="undefined"&&dialogColorView){dialogColorView.close();dialogColorView=null;}
  for(const media of $("dialog").querySelectorAll("video,audio")) media.pause();
}
