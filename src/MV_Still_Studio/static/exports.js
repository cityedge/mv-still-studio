"use strict";
let activeExportView=null,exportSeen=new Map(),exportStatusKey="",previewExportPending=false;
const exportName=mode=>mode==="final"?tr("本番MP4","Final MP4"):tr("プレビュー動画","Preview video");
function exportResult(item,compact=false) {
  const row=el("div","export-result");row.dataset.job=item.job;row.dataset.status=item.status;
  const status=item.status==="done"?tr("完了","Complete"):item.status==="failed"?tr("失敗","Failed"):
    item.status==="cancelled"?tr("取り消し済み","Cancelled"):item.cancelling?tr("取り消し待ち","Cancelling"):tr("書き出し中…","Exporting…");
  const other=item.other_edit&&item.status==="done"&&item.available;
  const title=el("strong",other||item.status==="failed"?"warn":"",exportName(item.mode)+" · "+(other?tr("別の版","Other version"):status));
  if(other)title.title=tr("現在のMV編集とは別の出力です。","This file was not exported from the current edit.");
  row.append(title);
  if(item.status==="running"&&item.cancellable&&!state.project?.readonly){
    const owner=pid;
    row.append(btn(tr("書き出しを取消","Cancel export"),async()=>{
      if(owner!==pid||!confirm(tr("現在の処理区間が終わったら書き出しを取り消しますか？ 編集と過去のMP4は残ります。",
        "Cancel after the current step? Your edit and earlier MP4s will be kept.")))return;
      await V("cancel-export",{pid:owner,job:item.job});await refresh(true);
    }));
  }
  if(item.status==="done"&&item.available!==false) {
    row.append(btn(tr("再生","Play"),()=>{const panel=openDlg(exportName(item.mode));mediaPlayer(panel,"/exports/"+item.job+".mp4");}));
    if(item.path)row.append(btn(tr("保存先を開く","Show in folder"),()=>act("projects/reveal",{relative:item.path})));
    if(!compact) {
      const a=el("a","","MP4 ↓");a.href=mediaURL("/exports/"+item.job+".mp4?download=1");row.append(a);
      if(item.path)row.append(el("small","export-path",item.path));
    }
  } else if(item.status==="done")row.append(el("small","warn",tr("保存ファイルが見つかりません","Output file is missing")));
  if(item.detail&&!item.cancelling&&(!compact||item.status!=="done"))row.append(el("small","export-detail "+(item.status==="failed"?"warn":"info"),
    item.status==="running"?videoPhase(item.detail):item.detail));
  return row;
}
function attachExportHistory(panel,mode=null) {
  const history=el("div","export-history");history.setAttribute("aria-live","polite");panel.append(history);
  activeExportView={owner:pid,history,mode,key:""};updateExportViews();
}
function updateExportViews() {
  const items=state.video?.exports||[],key=JSON.stringify([pid,en,items]);
  for(const item of items) {
    const id=pid+"/"+item.job,previous=exportSeen.get(id);
    if(previous==="running"&&item.status!=="running")toast(exportName(item.mode)+" · "+(item.status==="done"?tr("完了しました","Complete"):
      item.status==="cancelled"?tr("取り消しました","Cancelled"):tr("失敗しました。結果を確認してください","Failed; review the result")));
    exportSeen.set(id,item.status);
  }
  if(activeExportView&&$("dialog").open) {
    const view=activeExportView;
    if(view.owner!==pid){closeDlg();return;}
    if(view.key!==key) {
      const rows=items.filter(x=>!view.mode||x.mode===view.mode);
      view.history.replaceChildren(...rows.map(x=>exportResult(x)));
      if(!rows.length)view.history.append(el("p","info",tr("まだ書き出しはありません","No exports yet")));
      view.key=key;
    }
    if(view.button)view.button.disabled=items.some(x=>x.mode==='final'&&x.status==='running')||!!state.project?.readonly||!!view.missingReference?.();
  }
  const bar=$("exportStatus");
  if(bar&&key!==exportStatusKey) {
    const latest=["final","preview"].map(mode=>items.find(x=>x.mode===mode)).filter(Boolean);
    bar.replaceChildren(...latest.map(x=>exportResult(x,true)));bar.hidden=!latest.length;exportStatusKey=key;
  }
  if(typeof timelinePreview!=="undefined"&&timelinePreview)timelinePreview.exportLabels();
}
function confirmPreviewVideo() {
  const owner=pid, p=openDlg(tr("プレビュー動画を生成","Generate preview video"));
  const {scenes}=previewPlan(state.cuts,state.video.cfg.fps), count=kind=>scenes.filter(s=>s.source.kind===kind).length;
  p.append(el("strong","",tr("出力対象は生成素材です","Source: generated footage")));
  const videos=count("video"), images=count("image");
  p.append(el("p","",tr("動画 ","Videos ")+videos+tr(" · 静止画 "," · Stills ")+images+
    tr(" · 黒画面 "," · Black ")+(scenes.length-videos-images)),
    el("p","info",tr("本編全体を原曲に合わせて確認用MP4にします。超解像・完成・1パス・ラフの順で、各段階の採用または最新の候補を使います。MV編集の配置・カラー・切替は入りません。",
    "Render the entire song using adopted or latest upscales, finals, pass 1 clips, then roughs. MV edit placements, colors and transitions are excluded.")));
  const start=btn(tr("生成する","Generate"),async()=>{
    if(owner!==pid||$("generatePreviewVideo").disabled||!editMode)return;
    closeDlg();await generatePreviewVideo();
  },"primary");
  start.id="confirmPreviewVideo";
  actions(p,btn(t("cancel"),closeDlg),start);
}
async function generatePreviewVideo() {
  if(previewExportPending)return;
  previewExportPending=true;timelinePreview?.exportLabels();
  try {
    const result=await V("assemble",{mode:"preview"});await refresh(true);
    const job=state.video.exports.find(x=>x.job===result.job);
    toast(job?.status==='done'?tr("プレビュー動画が完成しました","Preview video complete"):
      job?.cancelling?tr("プレビュー動画の取り消し待ち…","Cancelling preview video…"):
      job?.status==='cancelled'?tr("プレビュー動画を取り消しました","Preview video cancelled"):
      job?.status==='failed'?tr("プレビュー動画の生成に失敗しました。結果を確認してください","Preview video failed; review the result"):
      tr("プレビュー動画を生成しています","Generating preview video"));
  }
  finally {previewExportPending=false;timelinePreview?.exportLabels();}
}
function previewExportsDialog() {
  const p=openDlg(tr("プレビュー動画の結果","Preview video results"));attachExportHistory(p,"preview");
}
