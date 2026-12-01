"use strict";
const upscaleSrc = (job,download=false) => mediaURL("/upscaled/"+job+".mp4"+(download?"?download=1":""));
function upscaleModelField(p,cfg) {
  const label=el("label","field",tr("超解像モデル","Upscaling model")),select=el("select");
  select.setAttribute("aria-label",tr("超解像モデル","Upscaling model"));
  for(const item of cfg.models) select.append(option(item.id,(en?item.label_en:item.label_ja)+" · "+item.id+(item.ready?"":tr("（未導入）"," (not installed)"))));
  select.value=cfg.model;label.append(select);p.append(label);return select;
}
function upscaleSizeField(panel,cfg,title) {
  const select=field(panel,title,"","select");
  select.setAttribute("aria-label",title);
  for(const size of cfg.sizes) select.append(option(size.join("x"),size.join(" × ")));
  select.append(option("2x",cfg.double_size
    ? tr("作品サイズの2倍","2× project size")+" ("+cfg.double_size.join(" × ")+")"
    : tr("入力動画の2倍","2× input size")));
  select.value=cfg.size==="2x"?"2x":cfg.size.join("x");
  return select;
}
function upscaleSizeValue(select) {
  return select.value==="2x"?"2x":select.value.split("x").map(Number);
}
function upscaleDialog(entries=null) {
  const cfg=state.video.postprocess;
  const p=openDlg(tr("動画の超解像","Video upscaling"));
  p.append(el("p","info",tr("2パス・取り込み動画をReal-ESRGANで超解像します。各シーンの採用済み完成動画を優先し、未採用なら最新の完成候補を使います。",
    "Upscale pass-2 or imported clips with Real-ESRGAN. Each scene uses its adopted final clip or its latest completed candidate.")));
  const model=upscaleModelField(p,cfg);
  p.append(el("p","info","H.264 · "+state.video.cfg.fps+" fps"));
  const size=upscaleSizeField(p,cfg,tr("MVの出力サイズ","MV output size"));
  p.append(el("p","info",tr("構図と尺を保ち、必要な余白は黒帯にします。取り込み動画はタイムラインの尺・FPSに合わせます。",
    "Preserves composition and duration, adding black bars where needed. Imported clips follow the timeline duration and FPS.")));
  const exe=field(p,tr("Real-ESRGAN実行ファイル（空欄で標準の導入先）","Real-ESRGAN executable (blank for the installed default)"),cfg.executable);
  p.append(el("p",cfg.ready?"info":"warn",cfg.ready
    ? tr("導入済み。ComfyUIの追加ノードは不要です。","Installed. No ComfyUI custom nodes required.")
    : tr("Install_RealESRGAN.cmd を実行してください。別の導入先があれば上で指定できます。",
      "Run Install_RealESRGAN.cmd, or enter an existing installation above.")));
  const save=async()=>V("post-settings",{size:upscaleSizeValue(size),executable:exe.value,model:model.value});
  const queue=async items=>{
    await save();const result=await V("post-enqueue",{entries:items});
    changeView("video");await refresh(true);closeDlg();toast(result.count+tr("件の超解像を予約"," upscales queued"));
  };
  if(entries) {
    const list=el("div","generation-plan");
    for(const item of entries) {
      const scene=state.cuts.find(s=>s.id===item.id);
      list.append(el("p","",item.id+" · "+(scene?.final===item.source?tr("採用した完成動画","Adopted final clip"):tr("未採用の完成候補","Unadopted final clip"))+" · …"+item.source.slice(-8)));
    }
    p.append(list);
    actions(p,btn(tr("超解像を開始","Start upscaling"),()=>queue(entries),"primary"));
  } else {
    const adopted=state.cuts.filter(s=>s.upscale_source).map(s=>({id:s.id,source:s.upscale_source.job}));
    const selected=adopted.filter(s=>marked.has(s.id));
    const all=btn(tr("全シーンの完成動画を超解像","Upscale all final clips")+" ("+adopted.length+")",()=>queue(adopted),"primary");
    const part=btn(tr("選択シーンの完成動画を超解像","Upscale selected final clips")+" ("+selected.length+")",()=>queue(selected));
    all.disabled=!adopted.length;part.disabled=!selected.length;
    actions(p,all,part);
    p.append(el("p","info",tr("2パスまたは取り込み動画のあるシーンが対象です。完了後、動画ボードで超解像版を採用してください。",
      "Applies to scenes with a pass-2 or imported clip. Adopt the upscaled results on the video board when complete.")));
  }
  actions(p,btn(t("save"),async()=>{await save();await refresh(true);closeDlg();}));
}
function upscaleDetails(s,x) {
  const p=openDlg(s.id+" · "+tr("超解像と元動画","Upscaled and original"));
  if(x.status==="done") {
      p.append(el("h3","",tr("超解像","Upscaled")));mediaPlayer(p,upscaleSrc(x.job));
      if(x.source_available!==false){p.append(el("h3","",tr("元動画","Original")));mediaPlayer(p,videoSrc(x.source),false);}
      else p.append(el("p","info",tr("元動画は削除済みです。超解像版と生成元の記録は残っています。","The source clip was removed. The upscale and its generation record are retained.")));
      const a=el("a","","MP4 ↓");a.href=upscaleSrc(x.job,true);p.append(a);
      actions(p,lastFrameButton(s,{mode:"upscale",job:x.job}));
  } else if(x.status==="running"||x.status==="queued") videoDetailProgress(p,s,x,"upscales");
  else p.append(el("p","info",x.detail||t(x.status)));
  actions(p,btn(diagnosticName(),()=>diagnosticsDialog(x.job)),candidateDeleteButton("upscale",x));
}
function upscaleCard(s,x,strip,simple=false) {
  const chosen=s.upscaled===x.job;
  const box=el("div","tile vcard"+(chosen?" chosen":""));
  // Look up current progress when opening a card retained across polling updates.
  const inspect=()=>upscaleDetails(s,state.cuts.find(c=>c.id===s.id)?.upscales.find(c=>c.job===x.job)||x);
  if(x.status==="done") {
    box.append(videoCandidatePreview(simple,upscaleSrc(x.job),tr("超解像を再生・比較","Play and compare upscale"),inspect));
    const pick=choiceButton(chosen,async()=>{await V("post-pick",{job:x.job,clear:chosen});await refresh();toast(t(chosen?"unchosen":"restored"));});
    pick.disabled=x.stale&&!chosen;box.append(pick);
  } else if (x.status==="running"||x.status==="queued") {
    const pending=btn("",inspect,"pending video-pending");videoProgressContent(pending,x);box.append(pending);
  } else box.append(el("p",x.status==="failed"?"warn":"info",x.detail||t(x.status)));
  box.append(el("small","",tr("超解像","Upscaled")+" · "+x.size.join("×")));
  if(x.status!=="done")box.append(btn(tr("詳細","Details"),inspect));
  if(x.model) box.append(el("small","",x.model));
  if(x.elapsed_ms!=null) box.append(el("small","",(x.elapsed_ms/1000).toFixed(1)+tr("秒"," s")));
  if(x.stale) box.append(el("small","warn",tr("元動画・ファイル・タイミングを確認","Check source, file and timing")));
  strip.append(compactCandidate(box,x.job,simple?inspect:null));
}

let fileUpscaleInput="";
async function fileUpscaleDialog() {
  const initial=await V("file-post-state"),cfg=initial.config;
  const p=openDlg(tr("単体動画の超解像","Upscale a video file"));
  p.append(el("p","info",tr("完成済みMVなどの動画ファイルを処理します。プロジェクト・SRT・ComfyUIは不要です。元ファイルは変更しません。",
    "Process a finished MV or another video file. No project, SRT or ComfyUI required. The original file is preserved.")));
  const input=field(p,tr("入力動画の絶対パス","Input video absolute path"),fileUpscaleInput);
  input.setAttribute("aria-label",tr("入力動画の絶対パス","Input video absolute path"));
  const inputDouble=tr("入力動画の2倍","2× input size");
  input.oninput=()=>{fileUpscaleInput=input.value;size.querySelector('[value="2x"]').textContent=inputDouble;info.textContent="";};
  const info=el("p","info");p.append(info);
  async function inspect() {
    fileUpscaleInput=input.value;
    size.querySelector('[value="2x"]').textContent=inputDouble;
    info.textContent=tr("動画を確認中…","Inspecting video…");
    const path=input.value;
    const result=await V("file-post-inspect",{path}),v=result.video;
    if(input.value!==path)return;
    size.querySelector('[value="2x"]').textContent=inputDouble+" ("+(2*v.width)+" × "+(2*v.height)+")";
    const f=v.fps.split("/").map(Number),rate=f[0]/(f[1]||1);
    info.textContent=result.name+" · "+v.width+"×"+v.height+" · "+v.fps+" fps · "+(v.frames/rate).toFixed(2)+tr("秒"," s")+
      " · "+(result.audio.length?tr("音声 ","Audio ")+result.audio[0].codec_name:tr("音声なし","No audio"));
  }
  actions(p,btn(tr("動画を確認","Inspect video"),inspect));
  localFile(p,tr("動画ファイルを選ぶ","Choose video file"),".mp4,.m4v,.mov,.mkv,.webm,.avi",async file=>{
    info.textContent=tr("Studioにコピー中…","Copying into Studio…");
    const uploaded=await binary("file-post-upload",file,"");input.value=uploaded.path;await inspect();
  });
  p.append(el("p","info",tr("ファイル選択はStudioにコピー保存します。大きなMVは絶対パスを指定するとコピーを省けます。",
    "Choosing a file copies it into Studio. An absolute path avoids this copy for large MVs.")));
  const model=upscaleModelField(p,cfg);
  const size=upscaleSizeField(p,cfg,tr("出力サイズ","Output size"));
  const audioLabel=el("label","field",tr("音声","Audio")),audio=el("select");
  audio.setAttribute("aria-label",tr("音声","Audio"));
  audio.append(option("keep",tr("音声付き（先頭トラックを保持）","Include audio (first track)")),option("none",tr("映像のみ","Video only")));
  audio.value=cfg.audio_mode;audioLabel.append(audio);p.append(audioLabel);
  p.append(el("p","info",tr("元のFPS・尺・構図を保ち、必要な余白は黒帯にします。AAC・MP3・ALAC音声は無再圧縮で保持し、その他はAACに変換します。SDR・固定FPSの動画に対応します。",
    "Preserves FPS, duration and composition, adding black bars if needed. AAC, MP3 and ALAC audio is copied; other audio is converted to AAC. Supports SDR, constant-FPS video.")));
  const advanced=el("details"),summary=el("summary","",tr("実行環境","Runtime"));advanced.append(summary);p.append(advanced);
  const exe=field(advanced,tr("Real-ESRGAN実行ファイル（空欄で標準）","Real-ESRGAN executable (blank for default)"),cfg.executable);
  advanced.append(el("p","info",tr("未導入のモデルがある場合は Install_RealESRGAN.cmd を再実行してください。",
    "Run Install_RealESRGAN.cmd again if a model is missing.")));
  const history=el("div","file-upscale-history");
  async function update() {
    const data=await V("file-post-state");
    if(!history.isConnected) return;
    const signature=JSON.stringify(data.jobs);
    if(history.dataset.snapshot===signature) return;
    history.dataset.snapshot=signature;history.replaceChildren();
    history.append(el("h3","",tr("単体処理の履歴","File processing history")));
    if(!data.jobs.length) history.append(el("p","info",tr("まだ処理していません","No file jobs yet")));
    for(const job of data.jobs) {
      const block=el("div","file-upscale-job");block.dataset.job=job.job;block.dataset.status=job.status;
      block.append(el("strong","",job.name),el("p","info",job.model+" · "+job.size.join("×")+" · "+(job.audio_mode==="none"?tr("映像のみ","Video only"):tr("音声付き","With audio"))));
      const status={queued:tr("待機中","Queued"),running:tr("処理中","Processing"),done:tr("完了","Done"),failed:tr("失敗","Failed"),cancelled:tr("中止","Cancelled")};
      if (job.status==="running"||job.status==="queued") {
        const progress=el("div","video-job-detail-inline");
        videoProgressContent(progress,job);block.append(progress);
      } else block.append(el("p",job.status==="failed"?"warn":"info",job.detail||status[job.status]));
      if(job.elapsed_ms!=null) block.append(el("small","",(job.elapsed_ms/1000).toFixed(1)+tr("秒"," s")));
      if(job.status==="done") {
        const play=btn(tr("再生","Play"),()=>{
          const panel=openDlg(job.name);mediaPlayer(panel,upscaleSrc(job.job));
          actions(panel,btn(tr("単体処理に戻る","Back to file upscaling"),fileUpscaleDialog));
        });
        const download=el("a","","MP4 ↓");download.href=upscaleSrc(job.job,true);
        actions(block,play,download);
      }
      if(["running","queued"].includes(job.status)) {
        const cancel=btn(job.cancel_requested?tr("停止中…","Stopping…"):tr("この処理を中止","Cancel this job"),async()=>{await V("file-post-cancel",{job:job.job});await update();});
        cancel.disabled=job.cancel_requested;actions(block,cancel);
      }
      actions(block,btn(tr("この入力を再利用","Reuse this input"),()=>{input.value=job.path;fileUpscaleInput=job.path;return inspect();}));
      history.append(block);
    }
  }
  actions(p,btn(tr("超解像を開始","Start upscaling"),async()=>{
    await V("file-post-settings",{size:upscaleSizeValue(size),model:model.value,audio_mode:audio.value,executable:exe.value});
    fileUpscaleInput=input.value;
    await V("file-post-enqueue",{path:input.value});await update();toast(tr("超解像を予約しました","Upscaling queued"));
  },"primary"));
  p.append(history);await update();
  let polling=false;
  const timer=setInterval(async()=>{
    if(!history.isConnected||!$("dialog").open) {clearInterval(timer);return;}
    if(polling) return;
    polling=true;
    try {await update();} catch(e) {if(history.isConnected) fault(e);} finally {polling=false;}
  },1500);
}
