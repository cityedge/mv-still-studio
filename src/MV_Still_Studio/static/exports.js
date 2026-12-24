"use strict";
let activeExportView=null,exportSeen=new Map(),exportStatusKey="",previewExportPending=false;
const exportName=mode=>mode==="final"?tr("本番MP4","Final MP4"):tr("プレビュー動画","Preview video");

let deliveryPreview=null;
function closeDeliveryPreview(){
  deliveryPreview?.close();
  deliveryPreview=null;
}

// Keep the export monitor independent of the board, its playhead and its raw/edited switch.
function outputMonitor(container,snapshot){
  const host=el("div","delivery-player"),screen=el("div","delivery-screen");
  container.append(host);
  const player=new TimelinePreview(host,true);
  player.stage.replaceWith(screen);screen.append(player.stage);
  const initial=timelinePreview?.latest?.pid===snapshot.pid?timelinePreview.position:0;
  let source="",dims=[16,9];
  function resize(){
    const [w,h]=dims,ratio=Math.min(screen.clientWidth/w,screen.clientHeight/h);
    if(!ratio)return;
    player.stage.style.width=w*ratio+"px";
    player.stage.style.height=h*ratio+"px";
    player.transitions.lastKey="";
    player.transitions.draw(player);
  }
  const observer=new ResizeObserver(resize);observer.observe(screen);
  function adopted(up){
    return snapshot.cuts.filter(c=>c.num!=null).map(c=>{
      const pick=up?c.upscaled:c.final;
      const candidates=(up?c.upscales:c.clips)?.filter(x=>x.job===pick&&!x.stale)||[];
      const preview_source=previewSource({takes:[],t2v:true,clips:up?[]:candidates,upscales:up?candidates:[]});
      return {...c,preview_source};
    });
  }
  function show(name,size,fit,zoom){
    dims=size;
    if(source!==name){
      const pos=source?player.position:initial;
      player.pause();source=name;
      const edit=name==="edit"?snapshot.edit:null;
      const video={...snapshot.video};
      if(edit){
        video.cfg=edit.cfg;
        video.audioKey=edit.audioMissing?"":edit.audioKey;
      }
      player.update({pid:snapshot.pid,raw:!edit,edit,video,
        cuts:edit?(edit.playback||edit.cuts):adopted(name==="upscaled")});
      player.seek(pos,false);
    }
    // Ordinary frames use the same fit and scale as the two input plates of a dissolve.
    player.stage.style.setProperty("--output-fit",fit);
    player.stage.style.setProperty("--output-zoom",zoom/100);
    Object.assign(player.transitions,{width:size[0],height:size[1],cover:fit==="cover",zoom:zoom/100});
    resize();
  }
  deliveryPreview={show,pause:()=>player.pause(),close(){observer.disconnect();player.dispose();}};
  return deliveryPreview;
}

function finalFraming(panel,changed){
  const fit=field(panel,tr("縦横比が違うとき","When aspect ratios differ"),"","select");
  fit.id="outputFit";
  fit.append(option("contain",tr("全体を収める（黒帯あり）","Fit entire image (black bars)")),
             option("cover",tr("画面を埋める（中央クロップ）","Fill frame (center crop)")));
  const row=el("div","delivery-zoom"),name=tr("全体の拡大率","Overall zoom");
  const title=el("label","",name+" (%)"),slider=el("input"),number=el("input");
  title.htmlFor="outputZoom";
  for(const [input,type,id] of [[slider,"range","outputZoom"],[number,"number","outputZoomValue"]]){
    Object.assign(input,{type,id,min:"100",max:"110",step:"0.1",value:"100"});
    input.setAttribute("aria-label",name);
  }
  function set(value){
    slider.value=String(value);number.value=slider.value;changed();
  }
  slider.oninput=()=>set(slider.value);
  number.oninput=()=>{
    if(number.value&&number.validity.valid)slider.value=number.value;
    changed();
  };
  fit.onchange=changed;
  row.append(title,slider,number,btn("102%",()=>set(102)),btn(tr("リセット","Reset"),()=>set(100)));
  panel.append(row,el("small","info",tr("映像に焼き込まれた黒帯には、102%を目安に中央を拡大します。全カットの端が切れるので、字幕や顔も確認してください。",
    "Try 102% for embedded bars. Check faces and captions at the edges of each shot.")));
  return {fit,slider,valid:()=>!!number.value&&number.validity.valid};
}

// Keep the controls and the board in place while only frame counts change.
function withoutExportProgress(item){
  if(!item?.progress)return item;
  const {progress,...base}=item;
  return base;
}
function exportProgress(node,data,compact){
  if(!data||node.dataKey===JSON.stringify(data))return;
  node.dataKey=JSON.stringify(data);
  const phaseLabel=task=>({
    inspect:tr("素材を確認中","Checking footage"),prepare:tr("区間を準備中","Preparing segment"),
    copy:tr("映像をコピー中","Copying video"),
    encode:task.graded?tr("カラー・効果を適用して変換中","Encoding with grades / effects"):tr("映像を変換中","Encoding video"),
    plate:tr("切替素材を準備中","Preparing transition footage")+" "+task.plate+"/"+data.plates,
    transition:tr("切替を合成中","Rendering transition"),
    check:tr("結合形式を確認中","Checking streams")+" "+data.checked+"/"+data.segments,
    mux:tr("映像と音声を結合中","Joining video and audio"),verify:tr("完成ファイルを確認中","Verifying output")
  })[task.phase];
  const tasks=data.active?.length?data.active:[data];
  const parallel=tasks.length>1;
  const describe=task=>[phaseLabel(task),task.segment&&tr("区間 ","Segment ")+task.segment,task.scene,
    task.count&&task.frame+"/"+task.count+" f"].filter(Boolean).join(" · ");
  const current=tasks.map(describe);
  const finished=tr("完了 ","Finished ")+data.completed+"/"+data.segments+tr(" 区間"," segments")+
    tr(" · 映像 "," · Video ")+data.frames.toLocaleString()+"/"+data.total.toLocaleString()+" f";
  const percent=el("strong","export-percent",tr("全体 約","Overall ~")+data.percent.toFixed(1)+"%");
  const bar=el("progress");bar.max=100;bar.value=data.percent;
  bar.setAttribute("aria-label",tr("本番MP4全体の進捗目安","Estimated final MP4 progress"));
  node.title=[finished,...current,tr("映像の処理量と結合工程からの概算です。","Estimated from video workload and joining steps.")].join("\n");
  const elapsed=el("span","elapsed");
  elapsed.dataset.startedAt=data.started_at;updateElapsed(elapsed);
  node.replaceChildren(percent,bar);
  if(!compact)node.append(el("span","",finished));
  node.append(elapsed);
  if(data.video_eta>0)node.append(el("span","export-eta",tr("映像処理 残り約 ","Video ETA ~")+clock(data.video_eta*1000)));
  const phase=el("span","export-phase");
  if(parallel){
    phase.append(el("strong","",tr("並列処理中","Parallel")));
    for(const task of tasks){
      const label=task.phase==="plate"?tr("切替素材 ","Plate ")+task.plate:task.scene||tr("区間 ","Segment ")+task.segment;
      phase.append(el("span","",compact?label:describe(task)));
    }
  }else phase.textContent=compact?[phaseLabel(data),data.scene].filter(Boolean).join(" · "):current[0];
  node.append(phase);
}
function exportResult(item,compact=false) {
  const row=el("div","export-result");row.dataset.job=item.job;row.dataset.status=item.status;
  const status=item.status==="done"?tr("完了","Complete"):item.status==="failed"?tr("失敗","Failed"):
    item.status==="cancelled"?tr("取り消し済み","Cancelled"):item.cancelling?tr("取り消し待ち","Cancelling"):tr("書き出し中…","Exporting…");
  const other=item.other_edit&&item.status==="done"&&item.available;
  const title=el("strong",other||item.status==="failed"?"warn":"",exportName(item.mode)+" · "+(other?tr("別の版","Other version"):status));
  if(other)title.title=tr("現在のMV編集とは別の出力です。","This file was not exported from the current edit.");
  row.append(title);
  if(item.status==="running"&&item.mode==="final"&&!item.cancelling){
    const meter=el("div","export-progress");
    row.append(meter);
    row.updateProgress=data=>exportProgress(meter,data,compact);
    row.updateProgress(item.progress);
  }
  if(item.status==="running"&&item.cancellable&&!state.project?.readonly){
    const owner=pid;
    row.append(btn(tr("書き出しを取消","Cancel export"),async()=>{
      if(owner!==pid||!confirm(item.mode==="final"?
        tr("この書き出しの処理をすべて停止しますか？ 編集と過去のMP4は残ります。",
           "Stop all work on this export? Your edit and earlier MP4s will be kept."):
        tr("現在の処理区間が終わったら書き出しを取り消しますか？ 編集と過去のMP4は残ります。",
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
function attachExportHistory(panel,mode=null,live=null) {
  const history=el("div","export-history");history.setAttribute("aria-live","polite");panel.append(history);
  activeExportView={owner:pid,history,mode,live,key:""};updateExportViews();
}
function updateExportViews() {
  const items=state.video?.exports||[],key=JSON.stringify([pid,en,items.map(withoutExportProgress)]);
  const running=items.find(x=>x.mode==="final"&&x.status==="running");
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
      if(view.live){
        view.live.hidden=!running;
        view.live.replaceChildren(...(running?[exportResult(running)]:[]));
      }
      const rows=items.filter(x=>(!view.mode||x.mode===view.mode)&&(!view.live||x!==running));
      view.history.replaceChildren(...rows.map(x=>exportResult(x)));
      if(!rows.length&&!running)view.history.append(el("p","info",tr("まだ書き出しはありません","No exports yet")));
      view.key=key;
    }
    if(view.button){
      view.button.hidden=!!(view.live&&running);
      view.button.disabled=!!running||!!state.project?.readonly||!!view.missingReference?.();
    }
    if(running)view.live?.firstElementChild?.updateProgress?.(running.progress);
  }
  const bar=$("exportStatus");
  if(bar&&key!==exportStatusKey) {
    const latest=["final","preview"].map(mode=>items.find(x=>x.mode===mode)).filter(Boolean);
    bar.replaceChildren(...latest.map(x=>exportResult(x,true)));bar.hidden=!latest.length;exportStatusKey=key;
  }
  if(running)bar?.firstElementChild?.updateProgress?.(running.progress);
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
