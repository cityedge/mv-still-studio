"use strict";
const upscaleSrc = (job,download=false) => mediaURL("/upscaled/"+job+".mp4"+(download?"?download=1":""));
function upscaleModelField(p,cfg) {
  const label=el("label","field",tr("超解像モデル","Upscaling model")),select=el("select");
  select.setAttribute("aria-label",tr("超解像モデル","Upscaling model"));
  for(const item of cfg.models) select.append(option(item.id,(en?item.label_en:item.label_ja)+" · "+item.id+(item.ready===false?tr("（未導入）"," (not installed)"):"")));
  select.value=cfg.model;label.append(select);p.append(label);return select;
}
function remoteUpscaler(id) {
  return id==="kandinsky-vsr-fast" || id==="efrlfn-x4";
}
function framingLabel(value) {
  if(value==="cover")return tr("中央クロップ","Center crop");
  if(value==="contain")return tr("黒帯あり","Black bars");
  return tr("同じ縦横比","Same aspect ratio");
}
function upscaleFraming(panel,cfg,model) {
  const title=tr("縦横比が違うとき","When aspect ratios differ");
  const select=field(panel,title,"","select");
  select.setAttribute("aria-label",title);
  select.append(option("cover",tr("画面を埋める（中央クロップ）","Fill frame (center crop)")),
    option("contain",tr("全体を収める（黒帯あり）","Fit entire image (black bars)")));
  select.value=cfg.framing||"cover";
  const text=el("p","info");
  panel.append(text);
  function update(){
    text.textContent=select.value==="cover"?
      tr("中央を残し、上下または左右の端を切り取ります。","Crops the top and bottom or sides, keeping the center."):
      tr("映像全体を残し、上下または左右の余白を黒帯で埋めます。","Keeps the full image and adds black bars above and below or on both sides.");
  }
  let byModel=cfg.framing_by_model;
  select.addEventListener("change",()=>{byModel=false;update();});
  model.addEventListener("change",()=>{
    if(byModel)select.value=cfg.models.find(m=>m.id===model.value).legacy_framing;
    update();
  });
  update();
  return ()=>byModel?null:select.value;
}
function upscaleSizeField(panel,cfg,title,model) {
  const select=field(panel,title,"","select");
  select.setAttribute("aria-label",title);
  for(const size of cfg.sizes) select.append(option(size.join("x"),size.join(" × ")));
  function factors(){
    const selected=select.value;
    select.querySelectorAll("[data-factor]").forEach(o=>o.remove());
    const extra=cfg.models.find(m=>m.id===model.value)?.extra_sizes||[];
    for(const dims of extra){
      const o=option(dims.join("x"),"WQHD · "+dims.join(" × "));
      o.dataset.factor="size";select.append(o);
    }
    for(const n of (model.value==="kandinsky-vsr-fast"?[2,2.25,4]:[2])){
      const key=n+"x",dims=cfg.factor_sizes?.[key]||cfg.inputDims?.map(v=>Math.max(2,2*Math.round(v*n/2)));
      const name=cfg.double_size?tr("作品サイズの"+n+"倍",n+"× project size"):tr("入力動画の"+n+"倍",n+"× input size");
      const o=option(key,name+(dims?" ("+dims.join(" × ")+")":""));o.dataset.factor=key;select.append(o);
    }
    select.value=selected;
    if(select.selectedIndex<0)select.value="2x";
  }
  factors();model.addEventListener("change",factors);
  select.refreshFactors=factors;
  select.value=typeof cfg.size==="string"?cfg.size:cfg.size.join("x");
  return select;
}
function upscaleSizeValue(select) {
  return select.value.endsWith("x")?select.value:select.value.split("x").map(Number);
}
function kandinskyFhdField(panel,cfg,model,size) {
  const title=tr("KandinskyのフルHD方式","Kandinsky Full HD mode");
  const select=field(panel,title,"","select");
  select.setAttribute("aria-label",title);
  select.append(option("2x",tr("高速 · 2倍 → フルHD","Fast · 2× → Full HD")),
    option("2.25x",tr("従来 · 2.25倍 → フルHD","Original · 2.25× → Full HD")));
  select.value=cfg.kandinsky_fhd||"2x";
  select.parentElement.append(el("small","info",tr(
    "896×512の素材では、2倍は少し拡大、2.25倍は少し縮小して仕上げます。",
    "For an 896×512 source, the final resize enlarges the 2× result slightly and reduces the 2.25× result.")));
  function update(){
    const visible=model.value==="kandinsky-vsr-fast"&&["1920x1080","1080x1920"].includes(size.value);
    select.parentElement.style.display=visible?"":"none";
    select.disabled=!visible;
  }
  model.addEventListener("change",update);
  size.addEventListener("change",update);
  update();
  return ()=>select.disabled?{}:{kandinsky_fhd:select.value};
}
function upscaleModelLabel(job) {
  if(job.model!=="kandinsky-vsr-fast"||!job.scale)return job.model;
  const fhd=["1920x1080","1080x1920"].includes(job.size.join("x"));
  const mode=fhd && job.scale===2?tr("（高速）"," (fast)"):
    fhd && job.scale===2.25?tr("（従来）"," (original)"):"";
  return "Kandinsky · "+job.scale+tr("倍","×")+mode;
}
function upscaleRuntime(panel,cfg,model) {
  const exe=field(panel,tr("Real-ESRGAN実行ファイル（空欄で標準）","Real-ESRGAN executable (blank for default)"),cfg.executable);
  const info=el("p","info"),guide=el("a","",tr("モデル配置・導入ガイド","Model placement and installation guide"));
  guide.href="/MODEL_INVENTORY.md";guide.download="MODEL_INVENTORY.md";panel.append(info,guide);
  function update(){
    const remote=remoteUpscaler(model.value);
    exe.parentElement.style.display=remote?"none":"";
    guide.hidden=!remote;
    info.textContent=model.value==="efrlfn-x4"?tr(
      "黒帯の追加や画質変更には最新版のノードが必要です。既定のComfyUIに Install_EfRLFN.cmd で導入・更新し、models/upscale_models に EfRLFN-4x-model.pt を配置してComfyUIを再起動してください。接続先 ",
      "For black bars or custom quality, update via Install_EfRLFN.cmd, place EfRLFN-4x-model.pt in models/upscale_models and restart the default ComfyUI server. Server ")+cfg.server:
      remote?tr("Kandinsky高速版は既定のComfyUIで処理します。導入環境でノード・モデル・Tritonを確認できます。接続先 ",
      "Kandinsky runs on the default ComfyUI server. Check nodes, weights and Triton in Environment. Server ")+cfg.server:
      (cfg.models.find(x=>x.id===model.value)?.ready?tr("Real-ESRGAN 導入済み","Real-ESRGAN installed"):
        tr("Install_RealESRGAN.cmd を実行するか、実行ファイルを指定してください。","Run Install_RealESRGAN.cmd or enter the executable path."));
  }
  model.addEventListener("change",update);update();return exe;
}
// Scene upscaling and full conversion share project settings. Standalone files have their own.
function qualitySummary(q={mode:"crf",value:16}) {
  const value=q.mode==="vbr"||q.mode==="cbr"?q.value/1000+" Mbps":q.value;
  return q.mode.toUpperCase()+" "+value;
}
function videoQualityFields(panel,cfg={},standalone=false) {
  const block=el("div"),row=el("div","still-dimensions"),hint=el("p","info");
  panel.append(block);block.append(row,hint);
  const mode=field(row,tr("映像の画質指定","Video rate control"),"","select");
  mode.append(option("crf",tr("CRF · 一定品質","CRF · Constant quality")),
    option("cqp",tr("CQP · 固定量子化","CQP · Constant QP")),
    option("vbr",tr("VBR · 可変ビットレート","VBR · Variable bitrate")),
    option("cbr",tr("CBR · 固定ビットレート","CBR · Constant bitrate")));
  const values={crf:16,cqp:20,vbr:12,cbr:12};
  const selected=cfg.quality||{mode:"crf",value:16};
  const byRate=m=>m==="vbr"||m==="cbr";
  mode.value=selected.mode;
  values[mode.value]=selected.value/(byRate(mode.value)?1000:1);
  const slot=el("div");row.append(slot);
  let input;
  function update(){
    const m=mode.value,rate=byRate(m);
    slot.replaceChildren();
    const label=rate?tr("映像ビットレート","Video bitrate")+" (Mbps)":m.toUpperCase()+" (0–51)";
    input=field(slot,label,String(values[m]));
    input.setAttribute("aria-label",label);
    Object.assign(input,{type:"number",min:rate?"0.1":"0",max:rate?"200":"51",step:rate?"0.001":"1"});
    input.oninput=()=>{values[m]=input.value;};
    const note=rate?tr("0.1～200 Mbps。VBRは目標平均、CBRは固定。短い区間では実測値が前後します。","0.1–200 Mbps. VBR targets an average, CBR a fixed rate. Short segments may vary."):
      tr("小さい値ほど高画質。従来の設定はCRF 16です。0は容量が大きく、一部プレーヤーで再生できません。","Lower values increase quality. Default CRF 16. Zero produces large files with limited player support.");
    hint.textContent=note+(standalone?"":tr(" シーン超解像と本番の「変換して結合」で共有します。"," Shared by scene upscaling and final conversion."));
  }
  mode.onchange=update;update();
  return {block,read(){
    const rate=byRate(mode.value);
    if(!input.value||!input.reportValidity())throw Error(tr("画質の数値を確認してください","Check the video quality value"));
    return {quality:{mode:mode.value,value:rate?Math.round(Number(input.value)*1000):Number(input.value)}};
  }};
}
function audioDeliveryFields(panel,cfg={},standalone=false) {
  const row=el("div","still-dimensions"),hint=el("p","info");
  panel.append(row,hint);
  const mode=field(row,tr("音声","Audio"),"","select");
  mode.setAttribute("aria-label",tr("音声","Audio"));
  if(standalone)mode.append(option("keep",tr("自動（コピー優先）","Auto (prefer copy)")));
  mode.append(option("copy",tr("原音源コピー","Copy original audio")),option("aac",tr("AAC変換","Encode AAC")));
  if(standalone)mode.append(option("none",tr("映像のみ","Video only")));
  mode.value=cfg.audio_mode||(standalone?"keep":"aac");
  const kbps=field(row,tr("AACビットレート","AAC bitrate"),"","select");
  for(const n of [128,192,256,320])kbps.append(option(String(n),n+" kbps"));
  kbps.value=String(cfg.audio_kbps||256);
  function update(){
    kbps.parentElement.style.display=mode.value==="aac"?"":"none";
    hint.textContent=({
      keep:tr("先頭の音声がAAC・MP3・ALACならコピー、その他はAAC 256 kbpsに変換します。","Copies the first AAC, MP3 or ALAC track, otherwise encodes AAC at 256 kbps."),
      copy:(standalone?tr("先頭の音声をコピー。","Copies the first track. "):tr("作品内の登録時の原曲ファイルを使います。","Uses the original song stored in the project. "))+
        tr("AAC・MP3・ALACに対応。コピーできない場合は停止します。","AAC, MP3 or ALAC only. Stops if copying is unavailable."),
      aac:standalone?tr("先頭の音声をAACに変換します。","Encodes the first track as AAC."):tr("登録した原曲から全曲を一度だけ変換します。","Encodes the entire registered song once."),
      none:""
    })[mode.value];
  }
  mode.onchange=update;update();
  return ()=>({audio_mode:mode.value,audio_kbps:Number(kbps.value)});
}
function upscaleDialog(entries=null,adoptedOnly=false) {
  const cfg=state.video.postprocess;
  const p=openDlg(tr("動画の超解像","Video upscaling"));
  p.append(el("p","info",adoptedOnly?tr("採用した完成動画・取り込み動画のうち、未処理のものだけを超解像します。","Upscale only adopted final or imported clips without an upscale."):
    tr("完成動画・取り込み動画を超解像します。各シーンの採用済み完成動画を優先し、未採用なら最新の完成候補を使います。",
    "Upscale final or imported clips. Each scene uses its adopted final clip or its latest completed candidate.")));
  const model=upscaleModelField(p,cfg);
  p.append(el("p","info","H.264 · "+state.video.cfg.fps+" fps"));
  const size=upscaleSizeField(p,cfg,tr("MVの出力サイズ","MV output size"),model);
  const fhd=kandinskyFhdField(p,cfg,model,size);
  const framing=upscaleFraming(p,cfg,model);
  p.append(el("p","info",tr("取り込み動画はタイムラインの尺・FPSに合わせます。",
    "Imported clips follow the timeline duration and FPS.")));
  const quality=videoQualityFields(p,cfg);
  const exe=upscaleRuntime(p,cfg,model);
  const save=async()=>V("post-settings",{...quality.read(),...fhd(),size:upscaleSizeValue(size),framing:framing(),executable:exe.value,model:model.value});
  const queue=async items=>{
    await save();const result=await V("post-enqueue",{entries:items});
    changeView("video");await refresh(true);closeDlg();toast(result.count+tr("件の超解像を予約"," upscales queued"));
  };
  if(entries) {
    const list=el("div","generation-plan");
    for(const item of entries) {
      const scene=boardScenes().find(s=>s.id===item.id);
      list.append(el("p","",item.id+" · "+(scene?.final===item.source?tr("採用した完成動画","Adopted final clip"):tr("未採用の完成候補","Unadopted final clip"))+" · …"+item.source.slice(-8)));
    }
    p.append(list);
    actions(p,btn(tr("超解像を開始","Start upscaling"),()=>queue(entries),"primary"));
  } else {
    const adopted=boardScenes().filter(s=>s.upscale_source).map(s=>({id:s.id,source:s.upscale_source.job}));
    const selected=adopted.filter(s=>marked.has(s.id));
    const all=btn(tr("全シーンの完成動画を超解像","Upscale all final clips")+" ("+adopted.length+")",()=>queue(adopted),"primary");
    const part=btn(tr("選択シーンの完成動画を超解像","Upscale selected final clips")+" ("+selected.length+")",()=>queue(selected));
    all.disabled=!adopted.length;part.disabled=!selected.length;
    actions(p,all,part);
    p.append(el("p","info",tr("完成動画または取り込み動画のあるシーンが対象です。完了後、動画ボードで超解像版を採用してください。",
      "Applies to scenes with a final or imported clip. Adopt the upscaled results on the video board when complete.")));
  }
  actions(p,btn(t("save"),async()=>{await save();await refresh(true);closeDlg();}));
}
function upscaleDetails(s,x) {
  const p=openDlg(s.id+" · "+tr("超解像と元動画","Upscaled and original"));
  if(x.size)p.append(el("p","info",[upscaleModelLabel(x),x.size.join("×"),framingLabel(x.framing),qualitySummary(x.quality)].join(" · ")));
  if(x.status==="done") {
      if(x.missing_file) p.append(el("p","warn",tr("超解像MP4が見つかりません。","The upscaled MP4 is missing.")));
      else {
        p.append(el("h3","",tr("超解像","Upscaled")));mediaPlayer(p,upscaleSrc(x.job));
        actions(p,videoChoice(s,x,{upscale:true,detail:true}));
      }
      if(x.source_available!==false){p.append(el("h3","",tr("元動画","Original")));mediaPlayer(p,videoSrc(x.source),false);}
      else p.append(el("p","info",tr("元動画のファイルが見つかりません。","The source video file is missing.")));
      if(!x.missing_file) {
        const a=el("a","","MP4 ↓");a.href=upscaleSrc(x.job,true);p.append(a);
        actions(p,lastFrameButton(s,{mode:"upscale",job:x.job}),slowButton(x,"upscale"));
      }
  } else if(x.status==="running"||x.status==="queued") videoDetailProgress(p,s,x,"upscales");
  else p.append(el("p","info",x.detail||t(x.status)));
  actions(p,btn(diagnosticName(),()=>diagnosticsDialog(x.job)),candidateDeleteButton("upscale",x));
}
function upscaleCard(s,x,strip,simple=false) {
  const chosen=s.upscaled===x.job;
  const box=el("div","tile vcard"+(chosen?" chosen":""));
  // Look up current progress when opening a card retained across polling updates.
  const inspect=()=>{
    const scene=boardScenes().find(c=>c.id===s.id)||s;
    return upscaleDetails(scene,scene.upscales.find(c=>c.job===x.job)||x);
  };
  if(x.status==="done") {
    if(x.missing_file) box.append(btn(tr("詳細","Details"),inspect));
    else box.append(videoCandidatePreview(simple,upscaleSrc(x.job),tr("超解像を再生・比較","Play and compare upscale"),inspect));
    box.append(videoChoice(s,x,{upscale:true}));
  } else if (x.status==="running"||x.status==="queued") {
    const pending=btn("",inspect,"pending video-pending");videoProgressContent(pending,x);box.append(pending);
  } else box.append(el("p",x.status==="failed"?"warn":"info",x.detail||t(x.status)));
  box.append(el("small","",tr("超解像","Upscaled")+" · "+x.size.join("×")+(x.framing&&x.framing!=="same"?" · "+framingLabel(x.framing):"")));
  if(x.status!=="done")box.append(btn(tr("詳細","Details"),inspect));
  if(x.model) box.append(el("small","",upscaleModelLabel(x)));
  if(x.elapsed_ms!=null) box.append(el("small","",(x.elapsed_ms/1000).toFixed(1)+tr("秒"," s")));
  if(x.missing_file) box.append(el("small","warn",tr("超解像MP4が見つかりません","Upscaled MP4 missing")));
  else if(x.short)box.append(el("small","warn",tr("尺不足・要再生成","Too short · regenerate")));
  else if(x.stale) box.append(el("small","warn",tr("元動画・ファイル・タイミングを確認","Check source, file and timing")));
  if(x.timing_fit&&!x.short) box.append(el("small","",x.timing_fit.keep_end?tr("同期配置で長尺を維持","Extension kept in sync track"):timingFitText(x.timing_fit)));
  strip.append(compactCandidate(box,x.job,simple?inspect:null));
}

let fileUpscaleInput="";
function fileUpscaleProgress(parent,job) {
  const detail=job.detail||"";
  const processing=detail.match(/^(?:(\d+\/\d+) · )?区間 \/ Frames (\d+)–(\d+) \/ (\d+) · (.+)$/);
  const assembling=detail.match(/^(?:(\d+\/\d+) · )?作品サイズで結合 \/ Assembling · (\d+)–(\d+)\/(\d+)$/);
  const range=processing||assembling;
  if(job.status!=="running" || !range) {
    videoProgressContent(parent,job);
    return;
  }
  const [,ordinal,first,last,total]=range;
  // The running 2.2 worker only reports frame ranges in its original 96-frame groups.
  const number=ordinal || Math.ceil(Number(first)/96)+"/"+Math.ceil(Number(total)/96);
  const partialBaseGroup=(Number(first)-1)%96!==0 || (Number(last)%96!==0 && last!==total);
  const group=(!ordinal && partialBaseGroup)
    ? tr("基本区間","Base segment") : tr("区間","Segment");
  parent.append(el("strong","",group+" "+number+"　"+tr("フレーム ","Frames ")+first+"–"+last+" / "+total));
  let phase=processing ? processing[5].replace(/^(?:Kandinsky|EfRLFN) · /,"") : "作品サイズで結合 / Assembling";
  phase=phase.replace(/ · (\d+\/\d+)$/,(_,count)=>" · "+tr("区間内 ","Within segment ")+count);
  const line=el("div","video-job-detail-inline");
  videoProgressContent(line,{...job,detail:phase});
  parent.append(line);
}

async function fileUpscaleDialog() {
  const initial=await V("file-post-state"),cfg=initial.config;
  const p=openDlg(tr("単体動画の超解像","Upscale a video file"));
  p.append(el("p","info",tr("完成済みMVなどの動画ファイルを処理します。プロジェクト・SRTは不要です。元ファイルは保持します。",
    "Process a finished MV or another video file without a project or SRT. The original file is preserved.")));
  const input=field(p,tr("入力動画の絶対パス","Input video absolute path"),fileUpscaleInput);
  input.setAttribute("aria-label",tr("入力動画の絶対パス","Input video absolute path"));
  input.oninput=()=>{fileUpscaleInput=input.value;cfg.inputDims=null;size.refreshFactors();info.textContent="";};
  const info=el("p","info");p.append(info);
  async function inspect() {
    fileUpscaleInput=input.value;
    cfg.inputDims=null;size.refreshFactors();
    info.textContent=tr("動画を確認中…","Inspecting video…");
    const path=input.value;
    const result=await V("file-post-inspect",{path}),v=result.video;
    if(input.value!==path)return;
    cfg.inputDims=[v.width,v.height];size.refreshFactors();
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
  const size=upscaleSizeField(p,cfg,tr("出力サイズ","Output size"),model);
  const fhd=kandinskyFhdField(p,cfg,model,size);
  const framing=upscaleFraming(p,cfg,model);
  const segmentHint=el("p","info",tr("動画を区間ごとにComfyUIへ転送します。中断後は履歴から再開できます。","Video is uploaded to ComfyUI in segments. Resume an interrupted job from its history."));
  p.append(segmentHint);
  const updateHint=()=>{segmentHint.hidden=!remoteUpscaler(model.value);};
  model.addEventListener("change",updateHint);updateHint();
  const quality=videoQualityFields(p,cfg,true);
  const audio=audioDeliveryFields(p,cfg,true);
  p.append(el("p","info",tr("SDR・固定FPSに対応し、元のFPSと尺を保ちます。","Preserves FPS and duration for SDR, constant-FPS video.")));
  const advanced=el("details"),summary=el("summary","",tr("実行環境","Runtime"));advanced.append(summary);p.append(advanced);
  const exe=upscaleRuntime(advanced,cfg,model);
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
      const audioInfo=job.result?.audio_codec||job.audio_mode;
      const label=({none:tr("映像のみ","Video only"),keep:tr("音声自動","Auto audio"),
        copy:tr("原音源コピー","Audio copy"),aac:"AAC "+(job.audio_kbps||256)+" kbps"})[audioInfo];
      block.append(el("strong","",job.name),el("p","info",[upscaleModelLabel(job),job.size.join("×"),framingLabel(job.framing),qualitySummary(job.quality),label].join(" · ")));
      const status={queued:tr("待機中","Queued"),running:tr("処理中","Processing"),done:tr("完了","Done"),failed:tr("失敗","Failed"),cancelled:tr("中止","Cancelled")};
      if (job.status==="running"||job.status==="queued") {
        const progress=el("div");
        fileUpscaleProgress(progress,job);block.append(progress);
      } else block.append(el("p",job.status==="failed"?"warn":"info",job.detail||status[job.status]));
      if(job.elapsed_ms!=null) block.append(el("small","",(job.elapsed_ms/1000).toFixed(1)+tr("秒"," s")));
      if(job.status==="done") {
        const play=btn(tr("再生","Play"),()=>{
          const panel=openDlg(job.name);mediaPlayer(panel,upscaleSrc(job.job));
          actions(panel,btn(tr("単体処理に戻る","Back to file upscaling"),fileUpscaleDialog));
        });
        const download=el("a","","MP4 ↓");download.href=upscaleSrc(job.job,true);
        actions(block,play,download,btn(tr("保存先を開く","Show in folder"),()=>act("projects/reveal",{file_job:job.job})));
      }
      if(["running","queued"].includes(job.status)) {
        const cancel=btn(job.cancel_requested?tr("停止中…","Stopping…"):tr("この処理を中止","Cancel this job"),async()=>{await V("file-post-cancel",{job:job.job});await update();});
        cancel.disabled=job.cancel_requested;actions(block,cancel);
      }
      if(remoteUpscaler(job.model) && ["failed","cancelled"].includes(job.status)) {
        actions(block,btn(tr("未完了の区間から再開","Resume unfinished segments"),async()=>{
          await V("file-post-resume",{job:job.job});await update();
        }));
      }
      actions(block,btn(tr("この入力を再利用","Reuse this input"),()=>{input.value=job.path;fileUpscaleInput=job.path;return inspect();}));
      history.append(block);
    }
  }
  actions(p,btn(tr("超解像を開始","Start upscaling"),async()=>{
    await V("file-post-settings",{...quality.read(),...audio(),...fhd(),size:upscaleSizeValue(size),framing:framing(),model:model.value,executable:exe.value});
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
