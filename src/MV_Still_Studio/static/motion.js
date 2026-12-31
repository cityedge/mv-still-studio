"use strict";
const viewByCut = new Map();
let boardView = "image";
const boardDisplay={sort:"standard",filter:{image:"all",video:"all"},simple:false,scene:"all"};
const sceneFiltered=()=>!editMode&&boardView==="video"&&boardDisplay.scene!=="all";
function displayedScenes(){
  if(!sceneFiltered())return boardScenes();
  return boardScenes().filter(s=>{
    if(s.upscaled)return false;
    if(boardDisplay.scene==="final")return true;
    if(s.final)return false;
    if(boardDisplay.scene==="draft")return true;
    if(s.draft)return false;
    return boardDisplay.scene==="rough"||!s.rough;
  });
}
const tr = (ja,eng) => en ? eng : ja;
const V = (name,body={}) => act("motion/"+name,body);
const videoView = s => viewByCut.get(pid+"/"+s.id) || boardView;
const videoSrc = id => mediaURL("/videos/"+id+".mp4");
function modeName(mode) {
  if(mode==="slow")return tr("スロー 0.5倍","Slow motion 0.5×");
  if(mode==="direct") return tr("完成・フル解像度8ステップ","Final · full-resolution 8 steps");
  if(mode==="image") return tr("静止画","Still image");
  if(mode==="rough") return tr("ラフ試写","Quick preview");
  if(mode==="upscale") return tr("超解像","Upscale");
  return mode==="draft"?tr("1パス生成","Pass 1"):tr("2パス完成","Pass 2 final");
}
function roughLabel() {
  return modeName("rough")+" · "+state.video.roughSize.join("×");
}

function mediaPlayer(p,src,autoplay=true) {
  const v=el("video","viewer");
  v.controls=true;
  v.autoplay=autoplay;v.loop=false;v.playsInline=true;
  v.preload="metadata";
  v.src=mediaURL(src);
  p.append(v);
  if(autoplay&&v.play) v.play().catch(()=>{});
  return v;
}
function localFile(p,label,accept,onFile) {
  const input=el("input");
  input.type="file"; input.accept=accept; input.hidden=true;
  input.onchange=()=>perform(async()=>{
    const file=input.files[0];
    input.value="";
    if(file) await onFile(file);
  });
  const button=btn(label,()=>input.click());
  p.append(input,button);
  return button;
}
async function binary(name,file,project=pid,options={}) {
  const q=new URLSearchParams({pid:project,name:file.name,...options});
  const r=await fetch("/api/motion/"+name+"?"+q,{method:"POST",headers:{"X-Still-Studio":"1"},body:file});
  const j=await r.json(); if(!r.ok) throw Error(j.error);
  return j;
}
function changeView(mode) {
  switchPhase(mode,editMode&&mode!=="edit"?previewedScene():null);
}
function videoHeader() {
  const tools=$("vtools");
  const v=state.video;
  if(!v) return;
  tools.replaceChildren();
  if(pid && allScenes().length) {
    boardDisplayControls();
    tools.append(btn(tr("静止画","Stills"),()=>changeView("image"),!editMode&&boardView==="image"?"on":""),
      btn(tr("動画","Video"),()=>changeView("video"),!editMode&&boardView==="video"?"on":""),
      btn(tr("MV編集","MV edit"),()=>changeView("edit"),editMode?"on":""));
  }
  const gpuInfo=$("gpuInfo");
  gpuInfo.textContent=v.gpu.message||"";
  gpuInfo.classList.toggle("warn",!!v.gpu.blocked);
  if(v.gpu.blocked) gpuInfo.append(btn(tr("解放を再試行","Retry release"),async()=>{await V("resume"); await refresh(true);}));
}
function queueOrderDialog(){
  const owner=pid,p=openDlg(tr("動画の生成順","Video queue order"));
  const jobs=allScenes().flatMap(s=>s.clips||[]).filter(x=>x.status==="queued");
  p.append(el("p","",tr("待機中  ","Waiting  ")+["2.5","2.3"].map(v=>"LTX "+v+" × "+jobs.filter(x=>x.model===v).length).join("  ·  ")));
  const select=field(p,tr("この作品の生成順","Order for this project"),"","select");
  select.append(option("auto",tr("自動（使用中のモデルを優先）","Auto (current model first)")),
    option("2.5",tr("LTX 2.5を優先","LTX 2.5 first")),option("2.3",tr("LTX 2.3を優先","LTX 2.3 first")),
    option("fifo",tr("予約順","First queued first")));
  select.value=state.video.queuePolicy;
  p.append(el("p","info",tr("実行中の処理は続け、次の取り出しから反映します。静止画や超解像をまたがず、同じモデル内では予約順を保ちます。",
    "Changes apply to the next dispatch. Running jobs continue. Videos keep their order within each model and never jump past stills or upscales.")));
  actions(p,btn(t("cancel"),closeDlg),btn(t("save"),async()=>{
    if(owner!==pid)return;
    await V("queue-policy",{policy:select.value});
    closeDlg();await refresh(true);
  },"primary"));
}
function boardDisplayControls() {
  const sort=$("boardSort"),filter=$("boardFilter"),simple=$("boardSimple");
  const scene=$("sceneFilter");
  $("sceneFilterLabel").hidden=boardView!=="video"||editMode;
  if(scene.dataset.lang!==String(en)){
    scene.replaceChildren(option("all",tr("全部","All")),option("final",tr("超解像未採用","No upscale")),
      option("draft",tr("採用1パス以下","Pass 1 or below")),option("rough",tr("採用ラフ以下","Rough or below")),
      option("none",tr("動画未採用","None adopted")));
    scene.dataset.lang=String(en);
  }
  scene.value=boardDisplay.scene;
  scene.onchange=()=>{boardFocus="";boardDisplay.scene=scene.value;draw();$("rows").scrollTop=0;};
  const menuKey=boardView+":"+en;
  if(filter.dataset.menu!==menuKey) {
    filter.replaceChildren(option("all",tr("全部","All")));
    if(boardView==="video")filter.append(option("upscale",tr("超解像のみ","Upscale only")),
      option("final",tr("完成のみ","Final only")),option("draft",tr("1パスのみ","Pass 1 only")),option("rough",tr("ラフのみ","Rough only")));
    filter.append(option("adopted",tr("採用のみ","Adopted only")),option("unadopted",tr("不採用のみ","Unadopted only")));
    filter.dataset.menu=menuKey;
  }
  sort.value=boardDisplay.sort;
  filter.value=boardDisplay.filter[boardView];
  simple.checked=boardDisplay.simple;
  sort.onchange=()=>{boardDisplay.sort=sort.value;redrawCandidateStrips();};
  filter.onchange=()=>{boardFocus="";boardDisplay.filter[boardView]=filter.value;redrawCandidateStrips();};
  simple.onchange=()=>{boardDisplay.simple=simple.checked;redrawCandidateStrips();};
}
function redrawCandidateStrips() {
  const position=captureBoardPosition();
  updateSceneRows(false);
  restoreBoardPosition(position);
}
function memoryDialog() {
  const g=state.video.gpu;
  const p=openDlg(tr("GPUメモリを解放","Release GPU memory"));
  p.append(el("p","info",tr("生成の切り替え時は自動で解放します。手動で解放する接続先を選んでください。実行中のジョブは完了を待ちます。","A switch releases the previous engine automatically. Select a server for manual release after the active job finishes.")));
  if(g.blocked && g.releasing) {
    p.append(btn(tr("停止済みの接続先として待機を解除","Mark server stopped and continue"),async()=>{
      if(!confirm(g.releasing+"\n"+tr("このComfyUIプロセスを終了済みですか？","Has this ComfyUI process already exited?"))) return;
      await V("server-stopped",{url:g.releasing});closeDlg();await refresh(true);
    }));
  }
  const defaultURL=state.endpoints?.default || state.video.cfg.url;
  const urls=[...new Set([defaultURL,...Object.values(state.endpoints?.overrides || {}),state.video.cfg.url,
    ...Object.values(state.configs).map(x=>x.url),g.server].filter(Boolean))];
  const picks=urls.map(url=>{
    const l=el("label","checkline"),i=el("input");
    i.type="checkbox"; i.checked=url===(g.server||defaultURL);
    const roles=[];
    if(url===defaultURL) roles.push(tr("既定", "default"));
    if(url===g.server) roles.push(tr("直前に使用", "last used"));
    l.append(i,document.createTextNode(" "+url+(roles.length?" ("+roles.join(" / ")+")":"")));
    p.append(l); return [url,i];
  });
  actions(p,btn(tr("解放する","Release"),async()=>{
    await V("release",{urls:picks.filter(x=>x[1].checked).map(x=>x[0])}); closeDlg(); await refresh(true);
  },"primary"));
}
function cutinImportSummary(data){
  const group=data.cutins;
  if(!group)return "";
  const kept=group.kept.length?tr(" · 既存を保持 "," · Kept existing ")+group.kept.join(", "):"";
  return tr("カットイン追加 ","Cut-ins added ")+group.added.length+
    (group.filled.length?tr(" · 採用画像を反映 "," · Stills applied ")+group.filled.length:"")+kept;
}
function bundleImageSummary(p,result){
  const image=result.image_settings;
  if(!image)return;
  p.append(el("h3","",t("imageSettings")));
  if(!image.applied){
    p.append(el("p","info",tr("制作中の作品の設定を維持しました。","Kept existing project settings.")));
  }else{
    const v=image.values;
    const sources={chat:tr("このチャット","Chat"),studio:"Studio",external:tr("外部","External")};
    if(image.source)p.append(el("p","info",tr("企画時の画像作成先　","Planned image source · ")+sources[image.source]));
    function detail(key,label,value,model){
      const planned=image.specified.includes(key);
      if(!planned&&model&&v.default_model!==model)return;
      const source=planned?tr("企画指定","Plan"):tr("作品の初期値","Project default");
      p.append(el("div","",label+"　"+value+" · "+source));
    }
    const enhancer=tr("エンハンサー","Enhancer");
    detail("default_model",tr("Studioでの生成先","Studio model"),profileName(v.default_model));
    detail("qwen_enhancer","Qwen Image 2.1 "+enhancer,enhancerName(QWEN21,v.qwen_enhancer.preset),QWEN21);
    detail("anima_enhancer","Anima "+enhancer,enhancerName(ANIMA,v.anima_enhancer.preset),ANIMA);
    detail("anima_adapter",tr("Animaの参照","Anima reference"),v.anima_adapter==="snapref"?"SnapRef":"Ref-Adapter v2",ANIMA);
    const [model,quality]=v.gpt_preset.split("-");
    detail("gpt_preset","GPT Image 2.6",gptName("-"+model,quality),GPT_IMAGE);
  }
  for(const message of image.warnings)p.append(el("p","bad",message));
  p.append(btn(t("imageSettings"),()=>settings()));
}
function bundleVideoSummary(p,result){
  bundleImageSummary(p,result);
  const settings=result.video_settings;
  if(!settings)return;
  if(!settings.applied){
    p.append(el("p","info",tr("制作中の作品のため、ZIPの動画生成設定は適用せず、作品の設定を維持しました。",
      "Kept the existing project's video settings. The ZIP settings were skipped.")));
    return;
  }
  const {values:v,specified,scenes}=settings;
  p.append(el("h3","",tr("動画生成設定","Video generation settings")));
  const rows=[
    ["default_model",tr("モデル","Model"),"LTX "+v.default_model],
    ["default_finish",tr("完成方式","Final method"),finishLabel(v.default_finish)],
    ["fps","FPS",v.fps],
    ["pre_frames",tr("前の余裕","Pre-roll frames"),v.pre_frames],
    ["tail_loss_frames",tr("後の余裕","Tail frames"),v.tail_loss_frames],
    ["ltx_enhancer",tr("エンハンサー","Enhancer"),enhancerName("ltx25",v.ltx_enhancer.preset)]
  ];
  for(const [key,label,value] of rows){
    const source=specified.includes(key)?tr("企画指定","Plan"):tr("作品の初期値","Project default");
    p.append(el("div","",label+"　"+value+" · "+source));
  }
  for(const model of ["2.3","2.5"]){
    const ids=Object.keys(scenes).filter(id=>scenes[id]===model);
    if(ids.length)p.append(el("p","info",tr("個別指定","Scene override")+" · LTX "+model+"　"+ids.join(", ")));
  }
  actions(p,btn(tr("動画生成設定","Video settings"),()=>videoSettings()),
    btn(tr("導入環境を確認","Check environment"),openEnvironmentSettings));
}
function imageBundleResult(result){
  const message=result.count+tr(" シーンの完成画像セットを読み込みました"," scenes imported from image set");
  if(!result.video_settings&&!result.image_settings)return toast(message+(result.cutins?" · "+cutinImportSummary(result):""));
  const p=openDlg(tr("完成画像セットZIPの読み込み結果","Image set ZIP imported"));
  p.append(el("p","",message));
  if(result.cutins)p.append(el("p","info",cutinImportSummary(result)));
  bundleVideoSummary(p,result);
  actions(p,btn(tr("閉じる","Close"),closeDlg,"primary"));
}
function confirmBundleUpgrade(review,options){
  if(state.project?.format_version!==1||!review.cutins?.added.length)return true;
  if(!confirm(editUpgradeNotice()))return false;
  options.upgrade="1";
  return true;
}
// Keep the progress window alive across the new-project dialog and board refresh.
async function withBundleProgress(file,initial,run){
  const dlg=el("dialog","bundle-progress");
  const title=initial?tr("企画ZIPを開いています","Opening planning ZIP"):tr("完成画像セットZIPを開いています","Opening image set ZIP");
  dlg.setAttribute("aria-label",title);
  const status=el("div"),bar=el("progress"),elapsed=el("span","elapsed");
  status.setAttribute("role","status");bar.setAttribute("aria-label",title);
  elapsed.dataset.startedAt=Date.now()/1000;updateElapsed(elapsed);
  dlg.append(el("h3","",title),el("p","info",file.name),bar,status,elapsed);
  dlg.oncancel=e=>e.preventDefault();
  dlg.onkeydown=e=>{
    e.stopPropagation();
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="s")e.preventDefault();
  };
  const progress={
    creating(){status.textContent=tr("プロジェクトを作成中…","Creating project…");},
    read(target,options){
      status.textContent=options.preview?tr("ZIPの内容を確認中…","Checking ZIP contents…"):
        initial?tr("カット表・字幕・参照画像を読み込み中…","Importing scenes, subtitles and references…"):
        tr("シーンと画像を登録中…","Importing scenes and images…");
      return binary("bundle",file,target,options);
    },
    display(){status.textContent=tr("シーンボードを表示中…","Loading the scene board…");}
  };
  document.body.append(dlg);
  try{dlg.showModal();return await run(progress);}
  finally{dlg.close();dlg.remove();}
}
function startFromBundle(initial){
  const owner=pid,input=el("input");
  input.type="file";input.accept=".zip";
  input.onchange=()=>perform(async()=>{
    const file=input.files[0];
    if(!file||owner!==pid)return;
    const load=create=>withBundleProgress(file,initial,async progress=>{
      if(create){
        progress.creating();
        if(!await create())return;
      }
      if(initial)return importPlanningZip(progress,pid);
      const target=pid, review=await progress.read(target,{preview:"1"});
      if(pid!==target||review.current.scenes)throw Error(tr("空の作品で開いてください","Open in an empty project"));
      const options={confirmation:review.confirmation};
      if(!confirmBundleUpgrade(review,options))return;
      const result=await progress.read(target,options);
      if(pid!==target)return;
      progress.display();
      cutinBoard=false;closeDlg();await refresh(true);
      if(pid===target)imageBundleResult(result);
    });
    if(pid)return load();
    portableNewProject({name:file.name.replace(/\.zip$/i,"")},load);
  });
  input.click();
}
function chooseInitialBundle() {
  return startFromBundle(true);
}
async function importPlanningZip(progress,target){
    const options={initial:"1"};
    if(state.project?.format_version===1){
      const review=await progress.read(target,{...options,preview:"1"});
      if(pid!==target||!confirmBundleUpgrade(review,options))return;
      options.confirmation=review.confirmation;
    }
    const result=await progress.read(target,options);
    if(pid!==target)return;
    progress.display();
    cutinBoard=false;
    await refresh(true);
    if(pid!==target)return;
    const p=openDlg(tr("初回制作ZIPの読み込み結果","Planning ZIP imported"));
    const summary=workflowSummary(state);
    p.append(el("p","",result.count+tr(" シーン · ZIP内の参照画像 "," scenes · references from ZIP: ")+result.references),
      el("p","",tr("静止画の参照割り当て済み：","Stills with references bound: ")+summary.referenceReady+" / "+summary.referenceTotal));
    if(result.cutins)p.append(el("p","info",cutinImportSummary(result)));
    if(result.supplement)p.append(el("p","info",tr("既存のシーン設定・候補・採用を保持しました。","Existing scene settings, candidates and selections were preserved.")));
    bundleVideoSummary(p,result);
    for(const s of summary.unresolvedReferences)p.append(el("p","info",s.id+" · "+(s.f.image_bindings||s.f.reference_assets||tr("参照先を確認してください","Check reference assignment"))));
    if(!summary.audio)actions(p,btn(tr("原曲を登録","Add song audio"),()=>videoSettings("assets")));
    actions(p,btn(tr("閉じる","Close"),closeDlg,"primary"));
}
function bundleControls(p) {
  if(pid&&!state.project?.readonly)p.append(btn(tr("初回制作ZIPを読み込む","Import planning ZIP"),chooseInitialBundle));
  localFile(p,tr("完成画像セットZIPを開く","Open cut bundle ZIP"),".zip",async f=>{
    const target=pid;
    const load=async(progress,review)=>{
      if(pid!==target)return;
      const options=review?{confirmation:review.confirmation}:{};
      if(review&&!confirmBundleUpgrade(review,options))return;
      const result=await progress.read(target,options);
      if(pid!==target)return;
      progress.display();
      cutinBoard=false;
      await switchTo(result.pid);closeDlg();
      if((result.video_settings||result.image_settings)&&pid===result.pid)imageBundleResult(result);
      else if(result.cutins)toast(cutinImportSummary(result));
    };
    if(!target)return withBundleProgress(f,false,load);
    const input=p.querySelector('input[type="file"]');
    const review=await withBundleProgress(f,false,async progress=>{
      const data=await progress.read(target,{preview:"1"});
      if(!input.isConnected||!$("dialog").open||pid!==target)return;
      if(!data.current.scenes)return load(progress,data);
      return data;
    });
    if(!review)return;
    const reviewPanel=openDlg(tr("完成画像セットでシーンを置き換える","Replace scenes from image bundle"));
    const old=review.current;
    reviewPanel.append(el("p","",tr("現在の作品","Current project")+" · "+state.project.name),
      el("p","",tr("置き換える内容","To replace")+" · "+old.scenes+tr(" シーン、静止画候補 "," scenes, stills ")+old.images+
        tr("、動画候補 ",", clips ")+old.videos+tr("、超解像候補 ",", upscales ")+old.upscales),
      el("p","",f.name+" · "+review.count+tr(" シーン、採用画像 "," scenes, adopted stills ")+review.images),
      el("p","info",review.srt?tr("字幕はZIP内のmv.srtに切り替えます。","The ZIP’s mv.srt will replace the timeline."):
        tr("ZIPにmv.srtがありません。以前の字幕対応を解除します。","No mv.srt in this ZIP. The previous subtitle mapping will be cleared.")),
      el("p","info",tr("本編のシーン設定・採用・書き出し履歴も置き換えます。カットイン、原曲・参照素材・作品全体の設定と、既存のファイルは保持します。",
        "Main scene settings, selections and export history will be reset. Cut-ins, song, references, project settings and existing files are kept.")));
    if(review.cutins)reviewPanel.append(el("p","info",cutinImportSummary(review)));
    actions(reviewPanel,btn(t("cancel"),closeDlg),btn(tr("現在のシーンを置き換えて読み込む","Replace current scenes and import"),
      ()=>withBundleProgress(f,false,progress=>load(progress,review)),"primary"));
  });
  if(!pid) return;
  p.append(el("h3","",tr("原曲とタイムライン","Song and timeline")));
  p.append(el("p","info",tr("初回制作ZIPからカット表・MV用SRT・参照画像をまとめて読み込み、原曲を登録します。",
    "Import the planning ZIP for the cut sheet, MV SRT and references, then add your song.")));
}
function subtitleControls(p,v) {
  const path=field(p,tr("MV用SRTパス（プロジェクト内は相対パス）","MV SRT path (relative inside project)"),v.srtPath);
  p.append(el("p","info",v.revision?tr("読込版 ","Revision ")+v.revision.slice(0,8):tr("MV用SRTを登録してください","Add your MV SRT")));
  actions(p,btn(tr("SRT更新","Reload SRT"),()=>readSrt({path:path.value.trim()},false)),
    btn(tr("対応を確認","Review mapping"),()=>readSrt({path:path.value.trim()},true)));
  localFile(p,tr("MV用SRTファイルを選ぶ","Choose MV SRT file"),".srt",async f=>readSrt({raw:await f.text(),path:""},false));
  p.append(el("h3","",tr("区切り・シーン対応の復旧","Recover scene timing and mapping")));
  p.append(el("p","info",tr("間違ったSRTを適用したときは直前へ戻すか、工程6の全曲cuts.csvから復元します。通常のCSV読み込みでは、適用済みのSRT区切りは戻りません。",
    "Undo an incorrect SRT, or restore from the complete step-6 cuts.csv. Normal CSV import does not restore timing after an SRT has been applied.")));
  timelineRecoveryControl(p);
}
function videoSettings(section="all", editingModel=null) {
  const v=state.video,c=v.cfg,locked=v.plan?.confirmed;
  const assets=locked?tr("原曲・カット表","Song & cut sheet"):tr("原曲・SRT・画像セット","Song, SRT & image bundle");
  const p=openDlg(section==="assets"?assets:section==="model"?tr("動画生成設定","Video generation settings"):tr("素材・動画設定","Assets & video settings"));
  if(section!=="model") {
    if(locked)planStatus(p,v);else bundleControls(p);
    if(!pid)return;
    p.append(el("p","info",v.audio||tr("原曲を登録してください","Add an audio master")));
    localFile(p,tr("原曲を選ぶ","Choose audio"),".mp3,.wav,.m4a,.flac,.ogg,.aac",async f=>{
      await binary("audio",f); await refresh(true); videoSettings(section);
    });
    if(!locked)subtitleControls(p,v);
    if(v.undo) p.append(btn(locked?undoCutLabel(v):tr("区切り・対応を1つ前に戻す","Undo last timing/mapping change"),async()=>{
      if(v.undoCut)return reviewCut(p,v,cutRequest(v,"undo"));
      await V("undo",{revision:v.revision});await refresh(true);videoSettings(section);
    }));
    sceneAudioControls(p);
  }
  if(section==="assets"||!pid) return;
  p.append(el("h3","","LTX 2.3 / 2.5 · I2V / FLF2V / T2V"));
  const defaultModel=field(p,tr("プロジェクトの既定モデル","Project default model"),"","select");
  for(const v of ["2.5","2.3"])defaultModel.append(option(v,"LTX "+v));
  defaultModel.value=c.default_model||"2.3";
  p.append(el("p","info",tr("各シーンでモデルを上書きできます。変更は新しい生成に適用され、過去の動画や採用は保持します。",
    "Each scene can override the model. Changes apply to new generations; existing videos and choices are kept.")));
  const finish=field(p,tr("プロジェクトの既定の完成方式","Project default final generation method"),"","select");
  finish.append(option("final",finishLabel("final")),option("direct",finishLabel("direct")));
  finish.value=c.default_finish||"final";
  p.append(el("p","info",tr("LTX 2.3・2.5共通です。シーンごとに今回の生成方式を変更できます。",
    "Applies to both LTX 2.3 and 2.5. You can choose another method for an individual run.")));
  const url=endpointField(p,"video",tr("動画用ComfyUI","Video ComfyUI URL"),c.url);
  p.append(el("h3","","LTX 2.3 / 2.5"));
  const enhancement=enhancerFields(p,"ltx25",c.ltx_enhancer,null,false);
  p.append(el("p","info",tr("動画の生成先にあるQwen3-VLを使います。LTX 2.3では、Qwen3-VLがない場合にGemma 3を使います。",
    "Uses Qwen3-VL on the video server. LTX 2.3 uses Gemma 3 if Qwen3-VL is unavailable.")));
  const presets=v.resolutionPresets, current=[c.width,c.height].join("x");
  const currentGroup=Object.keys(presets).find(key=>presets[key].some(pair=>pair.join("x")===current))||"custom";
  const aspect=field(p,tr("動画の画面比","Video aspect ratio"),"","select");
  const sel=field(p,tr("本番サイズ","Final resolution"),"","select");
  for(const key of Object.keys(presets)){
    const [w,h]=key.split(":").map(Number);
    const shape=w===h?tr("正方形","Square"):w>h?tr("横長","Landscape"):tr("縦長","Portrait");
    aspect.append(option(key,shape+" · "+key));
  }
  const customLabel=tr("カスタム","Custom");
  aspect.append(option("custom",customLabel));
  const dims=el("div","still-dimensions"); p.append(dims);
  let customEdited=currentGroup==="custom";
  const fields=[tr("幅 (px)","Width (px)"),tr("高さ (px)","Height (px)")].map((label,i)=>{
    const input=field(dims,label,[c.width,c.height][i]);
    input.type="number";input.min=64;input.max=4096;input.step=2;input.required=true;
    input.oninput=()=>{customEdited=true;show();};
    return input;
  });
  const effective=el("p","info"); p.append(effective);
  effective.setAttribute("aria-live","polite");
  const sizeHint=tr("MP4の本番サイズは幅・高さとも64〜4096の偶数で入力してください。","Enter even dimensions from 64 to 4096 for the MP4 canvas.");
  function size(){
    return sel.value==="custom"?fields.map(input=>Number(input.value)):sel.value.split("x").map(Number);
  }
  function valid(pair){
    return pair.join("x")===current||pair.every(n=>Number.isInteger(n)&&n>=64&&n<=4096&&n%2===0);
  }
  function show() {
    dims.hidden=sel.value!=="custom";
    const pair=size();
    if(dims.hidden&&!customEdited)fields.forEach((input,i)=>{input.value=pair[i];});
    if(!valid(pair)){effective.textContent=sizeHint;return;}
    const [w,h]=pair, [ew,eh]=pair.map(n=>Math.floor(n/64)*64);
    const passes=finish.value==="direct"
      ?finishLabel("direct")+" · "+ew+" × "+eh
      :tr("通常倍率の1パス ","Pass 1 at 1× ")+ew/2+" × "+eh/2+tr("　／　LTX完成 ","   /   LTX final ")+ew+" × "+eh;
    const parts=[passes];
    if(!dims.hidden){
      const canvas=pair.join("x")===current?(c.canvas_size||[ew,eh]):pair;
      parts.unshift(tr("作品サイズ ","Project canvas ")+canvas.join(" × "));
      parts.push(w===ew&&h===eh?tr("LTX生成時の切り捨てなし","No trimming for LTX generation"):
        tr("LTX生成時の切り捨て　幅 ","Trimmed for LTX generation: width ")+(w-ew)+" px"+tr("、高さ ",", height ")+(h-eh)+" px");
    }
    effective.textContent=parts.join(" · ");
  }
  function showGroup(){
    const pairs=presets[aspect.value]||[];
    sel.replaceChildren(...pairs.map(pair=>option(pair.join("x"),pair.join(" × "))),option("custom",customLabel));
    const defaults={"16:9":"896x512","9:16":"512x896","1:1":"640x640"};
    sel.value=pairs.length?(aspect.value===currentGroup?current:(defaults[aspect.value]||pairs[0].join("x"))):"custom";
    show();
  }
  aspect.value=currentGroup;aspect.onchange=showGroup;
  sel.onchange=()=>{if(sel.value==="custom"){aspect.value="custom";showGroup();}else show();};
  finish.onchange=show;defaultModel.onchange=show;showGroup();
  const fps=field(p,"FPS",c.fps),pre=field(p,tr("前の余裕（フレーム）","Pre-roll frames"),String(c.pre_frames)),
    tail=field(p,tr("後の余裕（フレーム）","Tail frames"),String(c.tail_loss_frames));
  p.append(el("p","info",tr("2パス方式の生成倍率は各シーンのLTXボタンで選べます。フル解像度8ステップはLTXの完成寸法で直接生成します。",
    "Choose the two-pass generation scale with each scene’s LTX button. Full-resolution 8-step generation uses the LTX final dimensions directly.")));
  const editing=field(p,tr("設定ワークフローを編集するモデル","Model to configure with a workflow"),"","select");
  for(const v of ["2.5","2.3"])editing.append(option(v,"LTX "+v));
  editing.value=editingModel||c.default_model||"2.3";
  const workflow=el("div");p.append(workflow);
  const showWorkflow=()=>{
    workflow.replaceChildren();
    const bundle=c.models?.[editing.value]||c;
    workflowControls(workflow,editing.value==="2.5"?"ltx25":"ltx23",url,{...c,...bundle,workflow_settings:bundle.workflow_settings},()=>videoSettings(section,editing.value));
  };
  editing.onchange=showWorkflow;showWorkflow();
  p.append(el("p","info",tr("モデル、完成方式、FPS、前後の余裕、エンハンサー（指示を含む）は、今回変更した項目だけを新規作品の初期値にも使います。",
    "Changes to the model, final generation method, FPS, pre-roll, tail frames and enhancer (including instructions) also become defaults for new projects.")));
  actions(p,btn(t("save"),async()=>{
    const pair=size(),[width,height]=pair;
    if(!valid(pair))throw Error(sizeHint);
    await V("settings",{url:url.value,...(pair.join("x")===current?{}:{width,height}),fps:fps.value,pre_frames:pre.value,
       tail_loss_frames:tail.value,default_model:defaultModel.value,default_finish:finish.value,
       ltx_enhancer:enhancement.value(),original_ltx_enhancer:c.ltx_enhancer});
    closeDlg(); await refresh(true);
  },"primary"));
}
async function readSrt(input,force) {
  const diff=await V("srt",input);
  const apply=async mapping=>{
    await V("srt",{apply:true,raw:diff.raw,path:diff.path,revision:diff.revision,mapping});
    await refresh(true);closeDlg();toast(tr("タイムラインを更新しました","Timeline updated"));
  };
  if(!force&&!diff.structural) return apply(diff.mapping);
  const p=openDlg(tr("字幕とシーンの対応","Map cues to scenes"));
  const fmt=x=>"#"+x.num+" · "+sceneTiming(x.start,x.end)+" · "+x.text;
  p.append(el("p","info",diff.structural?tr("区切りまたは歌詞が現在のカット表と異なります。工程6のMV用SRTか確認してください。字幕番号だけでは対応を決めません。",
    "Timing or lyrics differ from the current cut table. Check that this is the step-6 MV SRT. Cue numbers alone do not identify scenes."):
    tr("MV用SRTの各区間と、プロンプトを持つシーンの対応を確認します。","Review how MV SRT intervals map to scenes and their prompts.")));
  p.append(el("p","info",tr("右側でプロンプト・候補を引き継ぐシーンを選びます。空欄は新規シーンです。非表示の旧シーンも選べます。",
    "Choose the scene whose prompts and takes should be retained, or create a new scene. Archived scenes are also available.")));
  const first=field(p,tr("旧番号の開始","First old cue number"),"1"), delta=field(p,tr("この番号以降を移動（例 +1）","Shift these old cues by (e.g. +1)"),"1");
  const fields=[];
  const table=el("div","maptable");
  diff.new.forEach((cue,i)=>{
    const row=el("div","maprow"),choice=el("select");
    choice.append(option("",tr("新規シーン","New scene")));
    diff.old.forEach(old=>choice.append(option(old.id,old.id+(old.archived?tr("（非表示）"," (archived)"):"")+" · "+fmt(old)+(old.shot?" · "+old.shot:""))));
    choice.value=diff.mapping[i]; fields.push(choice);
    row.append(el("span","",fmt(cue)),choice);table.append(row);
  });
  actions(p,btn(tr("範囲に適用","Apply range"),()=>{
    const start=Number(first.value),d=Number(delta.value);
    if(!Number.isInteger(start)||!Number.isInteger(d)) throw Error("Invalid range");
    const map=new Map(diff.old.filter(x=>!x.archived).map(x=>[x.num>=start?x.num+d:x.num,x.id]));
    diff.new.forEach((x,i)=>fields[i].value=map.get(x.num)||"");
    summary();
  }));
  p.append(table);
  const warning=el("p","info"),confirm=el("input"),check=el("label","checkline");confirm.type="checkbox";
  check.append(confirm,document.createTextNode(tr(" MV用SRTとシーンの対応を確認しました"," I checked the MV SRT and scene mapping")));
  const submit=btn(tr("対応を確定","Apply mapping"),()=>apply(fields.map(x=>x.value)),"primary");submit.disabled=true;
  confirm.onchange=()=>submit.disabled=!confirm.checked;
  const summary=()=>{
    const ids=fields.map(x=>x.value),removed=diff.old.filter(x=>!x.archived&&!ids.includes(x.id));
    warning.textContent=tr("新規 ","New: ")+ids.filter(x=>!x).length+tr("件 ／ 非表示になる旧シーン "," / Existing scenes to archive: ")+removed.length+tr("件（候補は保持）"," (takes retained)");
    confirm.checked=false;submit.disabled=true;
  };
  table.addEventListener("change",summary);summary();
  p.append(warning,check);
  actions(p,btn(tr("キャンセル","Cancel"),closeDlg),submit);
}

function timelineRecoveryControl(p) {
  localFile(p,tr("cuts.csvから区切り・対応を復元…","Restore timing/mapping from cuts.csv…"),".csv,.json",async f=>{
    const raw=await f.text(),diff=await V("timeline-restore",{raw,filename:f.name});
    const d=openDlg(tr("カット表から復元","Restore from cut table"));
    d.append(el("p","info",tr("全 ","Restore ")+diff.new.length+tr("シーンの順序・時刻・歌詞・表示状態をcut_idで復元します。プロンプト、生成済み候補、採用状態は保持します。",
      " scenes by cut_id: order, timing, lyrics and visibility. Prompts, generated takes and choices are retained.")));
    d.append(el("p","info",tr("再表示 ","Reactivate: ")+diff.reactivated.length+tr("件 ／ 非表示 "," / Archive: ")+diff.removed.length+tr("件。復元後も1つ前へ戻せます。",". This recovery can also be undone.")));
    const table=el("div","maptable");
    diff.new.forEach((cue,i)=>{
      const old=diff.old.find(x=>x.id===diff.mapping[i]),row=el("div","maprow");
      row.append(el("span","",diff.mapping[i]+" · "+sceneTiming(cue.start,cue.end)+" · "+cue.text),el("span","",old?.shot||""));table.append(row);
    });d.append(table);
    actions(d,btn(tr("キャンセル","Cancel"),closeDlg),btn(tr("このカット表で復元","Restore this cut table"),async()=>{
      const result=await V("timeline-restore",{raw,filename:f.name,apply:true,revision:diff.revision});
      cutinBoard=false;
      marked=new Set(result.ids);await refresh(true);closeDlg();toast(tr("区切りとシーン対応を復元しました","Scene timing and mapping restored"));
    },"primary"));
  });
}
function videoPrompt(s) {
  const p=openDlg(s.id+" · "+tr("動画プロンプト","Video prompt"));
  const f=field(p,tr("生成に送る文","Prompt sent to the model"),s.f.video_prompt||"","textarea");
  const profile=field(p,tr("動画の生成先","Video profile"),s.f.video_profile||"");
  p.append(el("p","info",tr("LTXの生成先は ltx2-i2v（空欄も可）です。入力方式はシーンカードで選びます。FLF2Vでは、開始画像から終了画像までの人物やカメラの動きを指定してください。",
    "Use the ltx2-i2v profile or leave it blank. Choose the input mode on the scene card. For FLF2V, describe how the subject and camera move between the two frames.")));
  const controls=field(p,tr("追加指示","Video controls"),s.f.video_controls||"","textarea");
  p.append(el("p","info",tr("追加指示は自動適用されません。ローカル生成する場合は、必要事項を上の文や素材・動画設定へ反映してから、この欄を空にしてください。",
    "Video controls are not applied automatically. For local rendering, transfer the required instructions to the prompt or Assets & video settings, then clear this field.")));
  p.append(el("p","info",s.f.video_direction_ja||s.f.shot_ja||""),el("p","info",s.t2v?tr("T2V：冒頭の構図、人物、背景、動きを文で指定します。","T2V: describe the opening composition, subject, setting and motion."):s.reviewed?tr("採用画像で確認済み","Verified for chosen still"):tr("仮プロンプト・画像未確認","Provisional · chosen still unverified")));
  const verify=el("input"),l=el("label","checkline");
  verify.type="checkbox";verify.disabled=!s.chosen;
  l.append(verify,document.createTextNode(tr(" 現在の採用画像で確認済みにする"," Mark verified against the chosen still")));
  p.append(l);
  actions(p,btn(t("save"),async()=>{await V("prompt",{cut:s.id,text:f.value,original:s.f.video_prompt||"",verify:verify.checked,
    video_profile:profile.value,video_controls:controls.value,
    original_video_profile:s.f.video_profile||"",original_video_controls:s.f.video_controls||""});closeDlg();await refresh(true);},"primary"));
}
function generationName(mode) {
  if(mode==="project_final")return tr("完成まで生成（作品の既定）","Generate final (project default)");
  return mode==="final"?tr("完成まで生成（2パス）","Generate final (2 passes)"):modeName(mode);
}
function finishLabel(mode) {
  return mode==="direct"?tr("フル解像度8ステップ","Full resolution · 8 steps"):tr("2パス（8＋3ステップ）","Two passes (8 + 3 steps)");
}
function quickVideoButton(label,mode,entry,cls="",hint="",reviewQuick=false,baseMode=mode) {
  const group=el("span","seed-split");
  const quick=btn(label,()=>queueVideos(mode,[entry],reviewQuick,{baseMode}),cls);
  quick.title=hint;
  const review=btn("▾",()=>queueVideos(mode,[entry],true,{openSeeds:true,baseMode}));
  review.title=label+" · "+(baseMode==="draft"?tr("生成方式・本数・Seed設定","Generation method, count and seed"):tr("Seedを指定して生成","Set seed for this run"))+(entry.draft?"":tr("・生成尺"," · Duration"));
  review.setAttribute("aria-label",review.title);
  group.append(quick,review);
  return group;
}
function seedLabel(key,mode) {
  if(mode==="direct")return "Seed";
  if(mode==="rough")return tr("ラフSeed","Rough seed");
  return key==="seed"?tr("第1パスSeed","Pass 1 seed"):tr("第2パスSeed","Pass 2 seed");
}
function reviewSeeds(list,item,mode,expanded,initial) {
  const row=el("div","review-seeds"),summary=el("span"),panel=el("div","seed-fields"),inputs=[];
  const toggle=btn(tr("Seed設定","Set seed"),()=>show(panel.hidden));
  function show(open) {
    panel.hidden=!open;
    toggle.setAttribute("aria-expanded",String(open));
  }
  const keys=mode==="final"?["seed","pass2_seed"]:["seed"];
  for(const key of keys) {
    if(item.route==="draft"&&key==="seed")continue;
    const input=field(panel,seedLabel(key,mode),String(initial[key]??""));
    input.inputMode="numeric";
    input.placeholder=item[key]==null?tr("ランダム","Random"):String(item[key]);
    input.oninput=describe;
    inputs.push([key,input]);
  }
  function describe() {
    const edits=Object.fromEntries(inputs.map(([key,input])=>[key,input.value.trim()]));
    summary.textContent=keys.map(key=>{
      const value=edits[key]||(item[key]??tr("ランダム（予約時）","Random when queued"));
      const fixed=key==="seed"&&item.route==="draft"?tr("（固定）"," (fixed)"):"";
      return seedLabel(key,mode)+" "+value+fixed;
    }).join(" · ");
  }
  describe();show(expanded||keys.some(key=>initial[key]!=null));
  row.append(summary,toggle);list.append(row,panel);
  return ()=>{
    const edits={};
    for(const [key,input] of inputs) {
      const value=input.value.trim();
      if(!value)continue;
      if(!/^[0-9]+$/.test(value)||!Number.isSafeInteger(Number(value))) {
        show(true);input.focus();
        throw Error(item.id+" · "+seedLabel(key,mode)+tr("は0〜9007199254740991の整数で指定してください"," must be an integer from 0 to 9007199254740991"));
      }
      edits[key]=Number(value);
    }
    return edits;
  };
}
function sourceVideoButton(entry,draftLabel,directLabel,cls="",hint="",review=false) {
  const direct=state.video.cfg.default_finish==="direct";
  return quickVideoButton(direct?directLabel:draftLabel,direct?"direct":"draft",entry,cls,hint,review,"draft");
}
async function queueVideos(mode,entries,review=false,{openSeeds=false,initial={},baseMode=mode,batch=false,adoptedOnly=false}={}) {
  const owner=pid;
  const readers=new Map();
  const durations=new Map();
  const revised=()=>entries.map(x=>durations.has(x.id)?{...x,end_frame:durations.get(x.id)}:x);
  let p,method,quantity;
  const count=()=>quantity?Number(quantity.querySelector("input:checked").value):entries.length;
  const edits=()=>Object.fromEntries(Array.from(readers,([id,read])=>[id,{
    ...read(),...(quantity&&count()>1?{variations:count()}:{})
  }]));
  const reopen=(next,requests)=>queueVideos(next,requests,true,{openSeeds,initial:edits(),baseMode,batch,adoptedOnly});
  if(review&&!adoptedOnly&&["draft","final","project_final"].includes(baseMode)&&entries.length===1&&!entries[0].draft) {
    p=openDlg(generationName(mode));
    method=field(p,tr("今回の生成方式","Generation method for this run"),"","select");
    if(baseMode==="draft")method.append(option("draft",generationName("draft")));
    method.append(option("final",finishLabel("final")),option("direct",finishLabel("direct")));
    method.value=mode==="project_final"?state.video.cfg.default_finish||"final":mode;
    method.onchange=()=>perform(async()=>{
      const next=method.value;
      method.value=mode==="project_final"?state.video.cfg.default_finish||"final":mode;
      await reopen(next,revised());
    });
  }
  const plan=await V("render-plan",{mode,entries});
  if(pid!==owner||(method&&(!method.isConnected||!$("dialog").open)))return;
  const firstMode=plan.entries[0].mode||mode;
  if(method)method.value=firstMode;
  const start=async()=>{
    if(pid!==owner)throw Error(tr("プロジェクトが変わりました。開き直してください","Project changed; reopen this action"));
    const overrides=edits(),specified=entries.map(entry=>({...entry,...overrides[entry.id]}));
    const edited=Object.values(overrides).some(values=>Object.keys(values).length);
    const confirmed=edited?await V("render-plan",{pid:owner,mode,entries:specified,base_plan_token:plan.token}):plan;
    if(pid!==owner)throw Error(tr("プロジェクトが変わりました","Project changed"));
    const result=await V("render",{pid:owner,mode,entries:specified,plan_token:confirmed.token,acknowledge_unadopted:plan.warnings.length>0,
      acknowledge_model:plan.entries.some(x=>x.model_changed),acknowledge_input:plan.entries.some(x=>x.input_changed)});
    changeView("video");
    await refresh(true);toast(result.count+tr("本を予約"," clips queued"));
  };
  if(!review&&!plan.warnings.length&&!plan.entries.some(x=>x.length_changed||x.span?.crossed.length||x.padding_changed||x.model_changed||x.reference_changed||x.input_changed||x.pair_changed||x.scale_changed||x.guide_changed))return start();
  const actionName=adoptedOnly&&mode==="final"?tr("第2パスのみ生成","Generate pass 2 only"):generationName(mode);
  if(!p)p=openDlg(actionName);
  if(firstMode!=="draft")p.append(el("p","info",plan.entries.every(item=>(item.mode||mode)==="direct")
    ?tr("作品サイズで8ステップ生成し、完成候補に保存します。ラフから生成する場合は、そのSeedを引き継ぎます。","Generate eight steps at project resolution and save a final candidate. Generating from a rough clip inherits its seed.")
    :tr("1パスの仕上げには元のモデル・プロンプト・参照画像を使います。Best Face IDは両方の強度を引き継ぎ、MSRは仕上げ予約時の第2パスGuide強度を使います。ラフから続けるときは、元のモデル・入力と現在のプロンプトを使い、Seedは空欄ならラフから引き継ぎます。",
    "Finishing pass 1 keeps its model, prompt, reference image and both Best Face ID strengths. The MSR pass 2 guide strength is set when you queue the finish. Continuing a rough uses its model and input with the current prompt. Leave the seed blank to keep the rough seed.")));
  if(firstMode==="draft"&&!batch&&entries.length===1){
    const title=tr("1パスの予約本数","Pass 1 variations");
    quantity=el("div","draft-count");
    quantity.setAttribute("role","radiogroup");quantity.setAttribute("aria-label",title);
    quantity.append(el("span","",title));
    for(let n=1;n<=4;n++){
      const label=el("label"),radio=el("input");
      radio.type="radio";radio.name="draftCount";radio.value=String(n);
      radio.checked=n===Number(initial[entries[0].id]?.variations||1);
      label.append(radio,String(n));quantity.append(label);
    }
    const note=el("p","info",plan.entries[0].route==="rough"
      ?tr("ラフのモデルと入力、現在の動画プロンプトを使います。1本目はSeedが空欄ならラフと同じSeed、2本目以降はランダムです。",
        "Use the rough’s model and input with the current prompt. Leave the seed blank to reuse the rough seed for the first clip. Additional clips use random seeds.")
      :tr("各候補を別々のランダムSeedで生成します。Seedを指定すると1本目に使います。",
        "Each clip gets a different random seed. If you specify a seed, it applies to the first clip."));
    p.append(note);
    quantity.onchange=()=>{if(!durations.size)run.textContent=runLabel();};
  }
  const plans=el("div","generation-plan");
  for(const item of plan.entries) {
    const itemMode=item.mode||mode;
    const list=el("section","scene-plan");
    list.setAttribute("aria-label",item.id);
    plans.append(list);
    const route=item.route==="draft"?tr("この1パスの続き → 第2パスのみ","Continue this pass 1 → pass 2 only")
      :item.route==="rough"?tr("ラフから → ","From rough → ")+(itemMode==="final"?tr("1パス＋第2パス","pass 1 + pass 2"):modeName(itemMode))
      :tr("新規生成","Generate from scratch");
    const finishText=["final","direct"].includes(itemMode)?" · "+finishLabel(itemMode):"";
    list.append(el("p","",item.id+" · LTX "+(item.model||"2.3")+" · "+(item.flf2v?"FLF2V":item.t2v?"T2V":"I2V")+finishText+(itemMode==="direct"?" · "+item.size.join("×"):itemMode==="rough"?"":" · "+scaleLabel(item.scale))+" · "+route));
    readers.set(item.id,reviewSeeds(list,item,itemMode,openSeeds,initial[item.id]||{}));
    if(item.reference?.enabled)list.append(el("p","info",msrReferenceText(item.reference)));
    if(item.reference_changed)list.append(el("p","warn",tr("現在の人物参照と1パス生成時の条件が異なります。この候補の仕上げには元の参照画像・第1パスの結果を使います。",
      "This scene’s character reference differs from the saved pass 1. Finishing this candidate keeps its original reference and first-pass result.")));
    list.append(el("p","info",guideSummary(item)));
    const scene=allScenes().find(s=>s.id===item.id);
    if(scene?.frame_window&&item.span&&state.video.audioKey){
      const {start,end,fps,total,crossed}=item.span,guide=scene.frame_window;
      const request=entries.find(x=>x.id===item.id),resume=item.route==="draft";
      const summary=el("p","info",tr("生成区間 ","Render interval ")+(start/fps).toFixed(3)+" – "+(end/fps).toFixed(3)+" s · "+((end-start)/fps).toFixed(3)+" s · "+(end-start)+" f"+
        (crossed.length?tr(" · またぐカット "," · Spans ")+crossed.join(", "):""));
      list.append(summary);
      const audition=el("div");list.append(audition);
      if(end>guide.end||resume)auditionScene(audition,scene,item.span,resume?item.source:"",[item.use_vocals?"vocals":"mix"]);
      if(!request.draft&&guide.end<total){
        const tools=el("details","render-span");list.append(tools);
        tools.open=end>guide.end&&!resume;
        tools.append(el("summary","",tr("この生成だけ尺を延長","Extend this render only")));
        const base=guide.end-guide.start,max=total-guide.start;
        const duration=field(tools,tr("生成尺（秒）","Duration (s)"),((end-guide.start)/fps).toFixed(3));
        duration.type="number";duration.step="any";duration.min=(base/fps).toFixed(3);duration.max=(max/fps).toFixed(3);
        const reset=btn(tr("基準尺","Guide length"),()=>set(base));
        const next=state.cuts.find(s=>s.id===guide.next)?.frame_window;
        const row=el("div","cut-edit-tools");row.append(reset);
        if(next&&next.end<=total)row.append(btn(tr("次のカット末まで","Through next cut"),()=>set(next.end-guide.start)));
        const note=el("p","info",tr("開始位置と後続カットは変わりません。延長時は1パスから生成します。","Keeps the start and all other cuts. Extending starts a new render."));
        tools.append(row,note);
        function set(frames){
          duration.value=(frames/fps).toFixed(3);duration.oninput();
        }
        duration.oninput=()=>{
          const frames=Math.round(duration.valueAsNumber*fps),valid=Number.isFinite(frames)&&frames>=base&&frames<=max;
          const changed=!valid||guide.start+frames!==end;
          if(changed)durations.set(item.id,valid?guide.start+frames:null);else durations.delete(item.id);
          for(const player of audition.querySelectorAll("audio"))player.pause();
          summary.hidden=audition.hidden=changed;
          note.textContent=!valid?tr("基準尺から曲末までの範囲で指定してください。","Choose a duration from guide length to song end."):
            changed?tr("再確認すると新しい区間を試聴できます。","Review again to audition the new interval."):tr("確認済みの生成尺です。","Reviewed duration.");
          run.textContent=durations.size?tr("生成区間を再確認","Review new interval"):runLabel();
          run.disabled=Array.from(durations.values()).includes(null)||(!durations.size&&!!unchecked?.());
        };
      }
    }
    if(item.model_changed||item.input_changed||item.pair_changed||item.reference_changed||item.scale_changed||item.guide_changed||item.length_changed){
      if(item.length_changed)list.append(el("p","warn",tr("生成尺が変わっています。仕上げには保存済み1パスの尺を使います。","The requested length has changed. Finishing uses the saved first pass duration.")));
      if(item.pair_changed)list.append(el("p","warn",tr("現在の採用・入力方式と異なります。この候補を作ったときの画像で続けます。","The input selection has changed. Continuing uses this candidate’s original frames.")));
      if(item.guide_changed)list.append(el("p","warn",tr("保存済み1パスの音源で仕上げます。現在の音源を試すには1パスから生成してください。",
        "Finishing uses the guide from the saved first pass. Start from pass 1 to try the current guide.")));
      if(item.scale_changed)list.append(el("p","warn",tr("保存済み1パスの倍率と作品サイズで仕上げます。現在の設定を使うには1パスから生成してください。",
        "Finishing uses the saved scale and project resolution. Start a new pass 1 to use the current settings.")));
      if(item.model_changed)list.append(el("p","warn",tr("シーンの指定はLTX ","Scene requests LTX ")+item.requested_model+tr("ですが、元の候補を続けるためLTX ","; continuing this candidate uses LTX ")+item.model+tr("を使用します。",".")));
      if(item.input_changed)list.append(el("p","warn",tr("元の候補の入力方式を引き継ぎます。","Continuing uses the original candidate’s input mode.")));
      if(!adoptedOnly)list.append(btn(item.id+tr("を現在の設定で最初から生成"," · Start fresh with current settings"),()=>{
        if(pid!==owner)throw Error(tr("プロジェクトが変わりました","Project changed"));
        return reopen(mode,revised().map(x=>x.id===item.id?{id:x.id,restart:true,...(x.end_frame?{end_frame:x.end_frame}:{})}:x));
      }));
    }
    if(item.padding)list.append(el("p",item.padding_changed?"warn":"info",
      paddingText(item.padding,item.fps)+(item.route==='draft'?tr(" · 元の1パスの設定を使用"," · Uses the original pass-1 settings"):"")));
    if(item.padding_changed)list.append(el("p","warn",tr("現在のシーン設定とは異なります。変更した追加フレームを使うには、1パスから生成し直してください。",
      "These differ from the current scene settings. Generate a new pass 1 to use the changed extra frames.")));
  }
  p.append(plans);
  const runLabel=()=>firstMode==="direct"&&entries.length===1?plan.entries[0].size.join("×")+tr("・8ステップで完成を生成"," · Generate 8-step final"):actionName+" × "+count();
  let unchecked;
  const run=btn(runLabel(),async()=>{
    if(durations.size)return reopen(mode,revised());
    await start();closeDlg();
  },"primary");
  if(plan.warnings.length) {
    p.append(el("p","warn",plan.warnings.join(", ")+tr("：完成した1パス候補がありますが、採用されていません。今回の生成では使わず、1パス目から作り直します。候補を引き継ぐ場合は、キャンセルして採用してください。",
      ": completed pass-1 candidates exist but are not adopted. This run will start again from pass 1. To continue an existing candidate, cancel and adopt it first.")));
    const check=el("input");check.type="checkbox";check.id="confirmUnadoptedDraft";run.disabled=true;
    unchecked=()=>!check.checked;
    check.onchange=()=>run.disabled=durations.size?Array.from(durations.values()).includes(null):!check.checked;
    const label=el("label","checkline");label.append(check,el("span","",tr("既存の1パス候補を使わず生成する","Generate without using the existing pass-1 candidates")));p.append(label);
  }
  actions(p,btn(tr("キャンセル","Cancel"),closeDlg),...(quantity?[quantity]:[]),run);
}
function videoBatch(mode,scope="selected") {
  const all=scope!=="selected",adoptedOnly=scope==="adopted";
  if(mode==="upscale") {
    const scenes=displayedScenes().filter(s=>s.upscale_source&&(!adoptedOnly||s.upscale_source.job===s.final)&&(all
      ?!s.upscales?.some(x=>x.source===s.upscale_source.job&&!x.stale&&["queued","running","done"].includes(x.status))
      :marked.has(s.id)));
    if(!scenes.length&&adoptedOnly)throw Error(tr("未処理の採用済み完成動画がありません","No adopted final clips awaiting upscale"));
    if(!scenes.length)throw Error(tr("超解像できる完成動画がありません","No final clips to upscale"));
    return upscaleDialog(scenes.map(s=>({id:s.id,source:s.upscale_source.job})),adoptedOnly);
  }
  if(adoptedOnly){
    // Pin the parent including an explicitly extended render. A scene ID alone
    // can start a fresh render at the guide length or use the direct final route.
    const pass1=mode==="draft",previous=pass1?"rough":"draft",next=pass1?"draft":"final";
    const entries=[];
    for(const s of displayedScenes()){
      const source=s.clips.find(x=>x.mode===previous&&x.job===s[previous]);
      if(!source||source.status!=="done"||source.missing_file||source.stale||source.short||
        source.timing_fit||source.length_changed)continue;
      if(pass1 ? !s.f.video_prompt?.trim() : !source.cached)continue;
      if(s.clips.some(x=>x.mode===next&&(pass1?x.source_rough:x.parent)===source.job&&
        (["queued","running"].includes(x.status)||x.status==="done"&&!x.stale&&!x.missing_file&&!x.short)))continue;
      entries.push({id:s.id,[previous]:source.job});
    }
    if(!entries.length)throw Error(pass1
      ?tr("1パスを生成できる未処理の採用ラフがありません","No adopted roughs ready for pass 1")
      :tr("仕上げ可能な未処理の採用1パスがありません。中間データと尺も確認してください。","No adopted pass 1 ready to finish. Check saved checkpoints and timing."));
    return queueVideos(next,entries,true,{batch:true,adoptedOnly:true});
  }
  const entries=displayedScenes().filter(s=>{
    if(!all) return marked.has(s.id);
    const finish=mode==="project_final"||mode==="final";
    const resume=finish&&(mode==="final"||state.video.cfg.default_finish!=="direct")&&s.draft&&
      !s.clips.find(x=>x.job===s.draft&&(x.timing_fit||x.extended_frames||x.length_changed));
    const rough=mode!=="rough"&&s.clips.find(x=>x.job===s.rough&&x.status==="done"&&!x.timing_fit&&!x.extended_frames);
    const t2v=rough?!!rough.t2v:!!s.t2v;
    const still=rough?rough.source:s.chosen;
    const end=rough?rough.end_still:(s.flf2v?s.end_chosen:null);
    const ready=resume?s.clips.some(x=>x.job===s.draft&&x.cached&&!x.stale):(still||t2v)&&(rough||!s.flf2v||end)&&s.f.video_prompt;
    return ready&&!s.clips.some(x=>x.mode===(finish?"final":mode)&&!x.stale&&!x.changed&&!x.timing_fit&&
      ["queued","running","done"].includes(x.status)&&(resume?x.parent===s.draft:
        !!x.t2v===t2v&&(t2v||x.source===still)&&(x.end_still||null)===(end||null)&&(rough?x.source_rough===rough.job:!x.source_rough)));
  }).map(s=>({id:s.id}));
  if(!entries.length) throw Error(tr("対象シーンがありません","No matching scenes"));
  return queueVideos(mode,entries,true,{batch:true});
}
function lastFrameButton(scene, source) {
  const window=scene.frame_window, owner=pid;
  const label=window?.next
    ?tr("最終フレーム → "+window.next+" の画像候補","Last frame → "+window.next+" stills")
    :tr("最終フレームをPNG保存","Save last frame as PNG");
  const button=btn(label,async()=>{
    const panel=openDlg(label),progress=el("p","info",tr("上映区間の最終フレームを抽出中…","Extracting the final frame of the scene…"));
    panel.append(progress);
    let result;
    try {
      result=await act("projects/last-frame",{pid:owner,cut:scene.id,job:source.job,
        kind:source.mode==="upscale"?"upscale":"video",window,fit:source.external?.fit||"hold"});
      if(pid!==owner)return;
      await refresh(true);
    } catch(error) {
      if(pid===owner&&progress.isConnected){progress.remove();throw error;}
      return;
    }
    if(pid!==owner||!$("dialog").open||!progress.isConnected)return;
    const next=state.cuts.find(s=>s.id===result.next);
    const take=next?.takes.find(t=>t.job===result.job);
    if(take) {
      await inspect(next,take);
      toast(next.id+tr(" の取り込み候補に保存しました"," · saved as an imported still"));
    } else savedFile(result.path);
  });
  button.disabled=!source?.job||!window||!!state.project?.readonly;
  button.title=window?.next?tr("上映区間の末尾をPNGで保存し、次のシーンに未採用の候補として追加します","Save the final displayed frame as a PNG and add it to the next scene without adopting it")
    :tr("作品フォルダーにPNGを保存します","Save a PNG in the project folder");
  return button;
}
function sceneSetting(label,action,active,detail,cls="") {
  const button=btn(label,action,cls);
  button.dataset.active=String(!!active);
  button.title=(active?tr("設定中 · ","Active · "):"")+detail;
  button.setAttribute("aria-description",button.title);
  return button;
}
function sceneActionGroup(label,cls) {
  const group=el("div","scene-button-line "+cls);
  group.setAttribute("role","group");
  group.setAttribute("aria-label",label);
  const heading=el("span","scene-group-label",label);
  heading.setAttribute("aria-hidden","true");
  group.append(heading);
  return group;
}
function sceneControls(s,video,utilities,tools) {
  const switchView=btn(video?tr("静止画へ","Stills"):tr("動画へ","Video"),()=>{
    viewByCut.set(pid+"/"+s.id,video?"image":"video");draw();
  });
  const importButton=btn(video?tr("動画を取り込む","Import video"):tr("静止画を取り込む","Import still"),
    ()=>importSceneMedia(s,video?"video":"image"));
  utilities.append(switchView);
  if(video) {
    const menu=el("div","scene-assets");
    menu.popover="auto";
    const opener=el("button","scene-assets-toggle",tr("素材","Assets"));
    opener.type="button";
    opener.popoverTargetElement=menu;
    menu.append(importButton,lastFrameButton(s,s.preview_source?.kind==="video"?s.preview_source:null));
    menu.onclick=e=>{if(e.target.closest("button"))menu.hidePopover();};
    utilities.append(opener,menu);
  } else utilities.append(importButton);

  const generateRow=sceneActionGroup(tr("生成","Generate"),"scene-generate");
  const settings=sceneActionGroup(tr("設定","Settings"),"scene-settings");
  const mode=s.flf2v?"FLF2V":s.t2v?"T2V":"I2V";
  const toggle=sceneSetting(mode,()=>sceneInputDialog(s),mode!=="I2V",tr("動画の入力方式を選択","Choose video input mode"));
  toggle.setAttribute("aria-pressed",String(mode!=="I2V"));
  if(video) {
    const upscale=btn(tr("超解像","Upscale"),()=>upscaleDialog([{id:s.id,source:s.upscale_source.job}]));
    upscale.disabled=!s.upscale_source;
    if(upscale.disabled)upscale.title=tr("完成動画または取り込み動画が必要です","Requires a final or imported clip");
    generateRow.append(quickVideoButton(tr("ラフ","Quick"),"rough",{id:s.id}),
      btn(tr("1パス生成","Pass 1"),()=>queueVideos("draft",[{id:s.id}],true)),
      btn(tr("完成まで生成","Generate final"),()=>queueVideos("project_final",[{id:s.id}],true)),upscale);
    const version=s.video_model?.effective||state.video.cfg.default_model||"2.3",scale=s.video_scale||1;
    const unavailable=(s.saved_video_scale??1)!==scale;
    const model=sceneSetting("LTX "+version+(scale!==1?" · "+scaleLabel(scale):""),()=>sceneModelDialog(s),
      s.video_model?.override||unavailable||scale!==1||s.use_vocals,
      (s.video_model?.override?tr("シーン指定","Scene override"):tr("作品の既定","Project default"))+" · LTX "+version+" · "+scaleLabel(scale)+
      (unavailable?tr("（この作品サイズでは保存済みの倍率を使用できません）"," (saved scale unavailable at this project size)"):""));
    const ref=s.video_reference;
    const missingRef=ref?.enabled && !state.refs.includes(ref.name);
    const reference=sceneSetting(missingRef?tr("人物参照・画像未登録","Character ref · missing image"):tr("人物参照","Character ref"),()=>sceneReferenceDialog(s),ref?.enabled,
      missingRef?tr("素材の参照画像に登録してください：","Register this reference image: ")+ref.name:
      (version==="2.3"?"Best Face ID":"MSR")+" · "+(ref?.enabled?ref.name:tr("人物参照","Character reference")),"reference-button");
    const padding=s.video_padding;
    const frames=sceneSetting(tr("追加フレーム","Extra frames"),()=>scenePaddingDialog(s),
      Object.values(padding?.overrides||{}).some(n=>n!=null),padding?paddingText(padding.effective):tr("作品の既定","Project default"),"padding-button");
    settings.append(btn(tr("動画の文","Video prompt"),()=>videoPrompt(s)),toggle,model,reference,frames);
    if(s.f.cutin_ms)settings.append(cutinRangeButton(s));
  } else {
    const create=btn(tr("開始画像を生成","Generate still"),()=>generate([s.id]));
    create.title=imageProfile(s)===GPT_IMAGE?tr("予約前にAPI料金の目安を確認します","Review estimated API charges before queuing"):t("queueMore");
    generateRow.append(create,stillMenu(tr("生成する画像を選択","Choose frame to generate"),[
      btn(tr("終了画像を生成","Generate last frame"),()=>s.end_settings?.prompt?generate([s.id],null,null,"end"):endDialog(s))]));
    const usesRefs=["with_reference","add_subject","replace_subject"].includes(s.f.image_method);
    settings.append(sceneSetting(t("edit"),()=>edit(s),usesRefs,
      [profileName(imageProfile(s)||"generic-image"),t(s.f.image_method||"direct"),...(usesRefs?s.refs||[]:[])].join(" · ")),toggle);
  }
  if(video&&s.frame_window&&(state.video.revision||state.video.plan?.ready)){
    const boundary=sceneSetting(tr("カット編集","Edit cut"),()=>boundaryTimingDialog(s),false,
      s.id+(s.frame_window.next?" → "+s.frame_window.next:""),"scene-boundary-button");
    boundary.setAttribute("aria-haspopup","dialog");settings.append(boundary);
  }
  tools.append(generateRow,settings);
}
function sceneInputDialog(s){
  if(s.f.cutin_ms)return cutinDialog(s);
  const p=openDlg(s.id+" · "+tr("動画の入力方式","Video input mode"));
  const current=s.flf2v?"flf2v":s.t2v?"t2v":"i2v", mode=field(p,tr("入力方式","Input mode"),"","select");
  for(const [k,ja,en] of [["i2v","開始画像","First frame"],["t2v","画像なし","Text only"],["flf2v","開始＋終了画像","First and last frames"]]){
    mode.append(option(k,k.toUpperCase()+" · "+tr(ja,en)));
  }
  mode.value=current;
  const pair=el("div");p.append(pair);
  function show(){
    pair.replaceChildren();pair.hidden=mode.value!=="flf2v";if(pair.hidden)return;
    const row=el("div","line");pair.append(row);
    for(const [key,label] of [["chosen",tr("開始画像","First frame")],["end_chosen",tr("終了画像","Last frame")]]){
      const take=s.takes.find(x=>x.job===s[key]),col=el("div");
      col.append(el("strong","",label));
      if(take?.image){const img=el("img","asset-preview");img.src=mediaURL("/thumb/"+take.image);img.alt=label;img.style.cssText="display:block;width:112px;height:76px;object-fit:contain";col.append(img);}
      else col.append(el("p","info",tr("未採用","Not chosen")));
      row.append(col);
    }
    pair.append(el("p","info",tr("開始・終了画像は、前後の余白を含む生成クリップの両端に適用されます。","Guides apply to the first and last generated frames, including extra frames.")));
  }
  mode.onchange=show;show();
  const save=async()=>{await V("scene-input",{cut:s.id,original:current,mode:mode.value,chosen:s.chosen});await refresh(true);closeDlg();};
  actions(p,btn(tr("保存して静止画へ","Save and open stills"),async()=>{await save();viewByCut.set(pid+"/"+s.id,"image");draw();}),btn(t("save"),save,"primary"));
}
const transitionLabels={
  cut:["カット","Cut"],fade:["クロスフェード","Crossfade"],
  fade_white:["白を経由","Fade through white"],fade_black:["黒を経由","Fade through black"],fade_blur:["ぼかしクロスフェード","Blur crossfade"],
  wipe_left:["ワイプ ←","Wipe left"],wipe_right:["ワイプ →","Wipe right"],
  wipe_up:["ワイプ ↑","Wipe up"],wipe_down:["ワイプ ↓","Wipe down"],
  slide_left:["スライドイン ←","Slide in ←"],slide_right:["スライドイン →","Slide in →"],
  slide_up:["スライドイン ↑","Slide in ↑"],slide_down:["スライドイン ↓","Slide in ↓"],
  push_left:["プッシュ ←","Push left"],push_right:["プッシュ →","Push right"],
  push_up:["プッシュ ↑","Push up"],push_down:["プッシュ ↓","Push down"],center_open:["中央開き","Open from center"]
};
function transitionName(effect){
  const labels=transitionLabels[effect];
  return labels?tr(...labels):effect;
}
function transitionFields(panel,original){
  const effect=field(panel,tr("切り替え方","Transition"),"","select");
  effect.append(option("cut",transitionName("cut")));
  const fades=el("optgroup"),wipes=el("optgroup");
  fades.label=tr("フェード系","Fades");wipes.label=tr("ワイプ系","Wipes and motion");
  for(const key of Object.keys(transitionLabels)){
    if(key!=="cut")(key.startsWith("fade")?fades:wipes).append(option(key,transitionName(key)));
  }
  effect.append(fades,wipes);
  effect.value=original.effect;
  const length=field(panel,tr("長さ（フレーム）","Duration (frames)"),original.frames);
  length.type="number";length.min=2;length.max=original.max_frames;length.step=1;length.required=true;
  effect.onchange=()=>{length.disabled=effect.value==="cut";};effect.onchange();
  return {effect,length};
}
function sceneBoundaryDialog(s){
  const original=s.boundary,owner=pid,revision=state.video.revision;
  const panel=openDlg(s.id+" → "+original.to+" · "+tr("次の境界","Next boundary"));
  panel.append(btn(tr("境界のタイミングを調整…","Adjust boundary timing…"),()=>boundaryTimingDialog(s)));
  const {effect,length}=transitionFields(panel,original);
  panel.append(el("p","info",tr("矢印は境界や映像が動く向きです。効果は境界の前後にかかり、曲と各シーンの開始時刻はそのままです。",
    "The arrows show which way the wipe edge or picture moves. The transition spans the boundary and keeps the song and scene starts in sync.")));
  const save=btn(t("save"),async()=>{
    if(pid!==owner)throw Error(tr("プロジェクトが変わりました","Project changed"));
    if(!length.disabled&&!length.reportValidity())return;
    const change={cut:s.id,effect:effect.value,frames:length.disabled?original.frames:length.valueAsNumber};
    await V("scene-transition",{...change,original,revision});
    closeDlg();await refresh(true);
  },"primary");
  save.disabled=!!state.project?.readonly;actions(panel,btn(t("cancel"),closeDlg),save);
}
function scaleLabel(scale) {return scale==="max"?"MAX":(scale??1)+"×";}
function auditionScene(panel,scene,span=scene.frame_window,draft="",sources=["mix","vocals"]){
  const {start,end,fps}=span;
  const owner=pid,key=state.video.audioKey;
  const bar=el("div","scene-audition"),audio=el("audio");
  audio.controls=true;audio.preload="none";audio.hidden=true;
  const play=source=>{
    if(owner!==pid||key!==state.video.audioKey)return;
    for(const other of $("dialog").querySelectorAll("audio"))other.pause();
    audio.hidden=false;
    audio.src="/api/boundary-audio?"+new URLSearchParams({pid:owner,key,fps,source,start,end,cut:scene.id,...(draft?{draft}:end>scene.frame_window.end?{extend:1}:{})});
    for(const b of bar.querySelectorAll("button"))b.classList.toggle("on",b.dataset.source===source);
    audio.play().catch(e=>{if(e.name!=="AbortError"&&audio.isConnected)toast(tr("試聴できません。音源と区間を確認してください","Check audio and scene timing."));});
  };
  for(const source of sources){
    const b=btn("▶ "+(source==="mix"?tr("原音","Original"):tr("分離ボーカル","Vocals")),()=>play(source));
    b.dataset.source=source;
    if(source==="vocals"&&!state.video.vocals?.stem){
      b.disabled=true;b.title=tr("ツール → 原曲のボーカル分離（Demucs）で作成します","Use Tools → Separate song vocals first.");
    }
    bar.append(b);
  }
  bar.append(audio);panel.append(bar);
}
function guideSummary(clip){
  return clip.cutin_ms?tr("カットイン · 無音 · ","Cut-in · Silent · ")+clip.cutin_ms/1000+" s":
    tr("歌唱ガイド音源 · ","Singing guide audio · ")+guideLabel(clip.use_vocals);
}
function guideLabel(vocals) {return vocals?tr("分離ボーカル（Demucs）","Isolated vocals (Demucs)"):tr("原曲","Original mix");}
function sceneModelDialog(s) {
  const owner=pid,original=s.video_model?.override||"",cfg=state.video.cfg;
  const p=openDlg(s.id+" · "+tr("動画生成設定","Video generation settings"));
  const model=field(p,tr("このシーンのモデル","Model for this scene"),"","select");
  model.append(option("",tr("プロジェクトの既定：LTX ","Project default: LTX ")+(cfg.default_model||"2.3")));
  for(const v of ["2.5","2.3"])model.append(option(v,"LTX "+v));
  model.value=original;
  const enhancement=enhancerFields(p,"ltx25",s.ltx_enhancer,cfg.ltx_enhancer,true);
  const sizes=state.video.pass1Sizes, scale=field(p,tr("生成倍率","Generation scale"),"","select");
  const maxAlias=[1.5,2].find(n=>sizes[n]&&sizes.max&&sizes[n].join()===sizes.max.join());
  for(const n of [1,1.5,2,"max"]){
    if(!sizes[n]||(n==="max"&&maxAlias))continue;
    let label=n===1?tr("通常（1×）","Standard (1×)"):scaleLabel(n);
    if(n===maxAlias)label+=" (MAX)";
    const value=n===maxAlias&&s.video_scale==="max"?"max":String(n);
    scale.append(option(value,label+" · "+sizes[n].map(v=>v*2).join(" × ")));
  }
  const unavailable=s.saved_video_scale!==s.video_scale;
  if(unavailable){
    // Keep the stored preference on a model-only save. Standard remains selectable explicitly.
    const current=option("",tr("現在は通常","Currently standard")+" · "+sizes[1].map(n=>n*2).join(" × "));
    current.hidden=true;current.disabled=true;scale.prepend(current);
  }
  scale.value=unavailable?"":String(s.video_scale);
  const dims=el("p","info");p.append(dims);
  const showSizes=()=>{
    const first=sizes[scale.value]||sizes[1], second=first.map(n=>n*2), delivery=sizes[1].map(n=>n*2);
    dims.textContent=tr("1パス ","Pass 1 ")+first.join("×")+tr(" → 2パス "," → Pass 2 ")+second.join("×")
      +tr(" → 保存 "," → Save ")+delivery.join("×");
  };
  scale.onchange=showSizes;showSizes();
  const audioKey=state.video.audioKey;
  const guide=field(p,tr("歌唱ガイド音源","Singing guide audio"),"","select");
  const vocals=option("vocals",guideLabel(true));
  vocals.disabled=state.video.vocals?.status!=="done";
  guide.append(option("mix",guideLabel(false)),vocals);guide.value=s.use_vocals?"vocals":"mix";
  if(!s.f.cutin_ms&&s.frame_window&&audioKey){
    p.append(el("p","info",tr("このシーンを試聴できます。試聴だけでは上の選択は変わりません。",
      "Audition this scene. Listening keeps the selection above unchanged.")));
    auditionScene(p,s);
  }
  if(s.f.cutin_ms){
    guide.parentElement.hidden=true;
    p.append(el("p","info",guideSummary(s.f)));
  }else p.append(el("p","info",vocals.disabled
    ? tr("「ツール → 原曲のボーカル分離」で現在の曲を分離すると選べます。","Use Tools → Separate song vocals for the current song to enable this option.")
    : tr("新しいラフ・1パスの生成に使います。保存済み1パスの仕上げは元のガイド音源を引き継ぎます。","Applies to new roughs and first passes. A saved first pass retains its original guide audio.")));
  if(unavailable)p.append(el("p","info",scaleLabel(s.saved_video_scale)+tr(" はこの作品サイズでは使えないため、現在は通常倍率です。「通常」を選んで保存すると以前の倍率指定を解除できます。",
    " · The saved scale is unavailable at this resolution. Select Standard and save to clear the previous setting.")));
  p.append(el("p","info",tr("倍率は新しい1パスから適用します。保存済み1パスの仕上げでは、生成時の倍率を引き継ぎます。",
    "The scale applies from a new pass 1. Finishing a saved pass 1 uses its recorded scale.")));
  p.append(el("p","info",tr("採用したラフや1パスの続きを作るときは、その候補のモデルを使います。シーンの指定モデルが変わっている場合は生成前に選択できます。",
    "Continuing an adopted rough or pass 1 uses its original model. If the scene now uses a different model, you can choose which to use before generation.")));
  const save=btn(t("save"),async()=>{
    if(pid!==owner)throw Error(tr("プロジェクトが変わりました","Project changed"));
    const selected=scale.value==="max"?"max":Number(scale.value);
    const changes=scale.value!==""&&selected!==s.saved_video_scale?{scale:selected,original_scale:s.saved_video_scale}:{};
    Object.assign(changes,{ltx_enhancer:enhancement.value(),original_ltx_enhancer:s.ltx_enhancer});
    if((guide.value==="vocals")!==!!s.use_vocals)Object.assign(changes,{use_vocals:guide.value==="vocals",original_vocals:!!s.use_vocals,audio:audioKey});
    await V("scene-model",{cut:s.id,model:model.value,original,...changes});closeDlg();await refresh(true);
  },"primary");save.disabled=!!state.project?.readonly;
  actions(p,btn(t("cancel"),closeDlg),save);
}
function msrReferenceText(ref) {
  if(ref.face_id_guidance!=null)return "Best Face ID · "+ref.name+" · LoRA "+ref.face_id_lora_strength+
    tr(" ／ 参照強度 "," / Reference guidance ")+ref.face_id_guidance;
  const first=tr("人物参照MSR：","Character reference MSR: ")+ref.name+" · "+tr("第1パス ","Pass 1 ")+ref.msr_guide1_strength;
  return ref.msr_guide2_strength==null?first:first+tr("／第2パス "," / Pass 2 ")+ref.msr_guide2_strength;
}
async function sceneReferenceDialog(s) {
  const owner=pid,original=s.video_reference||{enabled:false,name:""},readonly=!!state.project?.readonly;
  const model=s.video_model?.effective||state.video.cfg.default_model||"2.3";
  const faceID=model==="2.3",method=faceID?"Best Face ID":"MSR";
  const p=openDlg(s.id+" · "+tr("人物参照","Character reference")+" "+method);
  p.append(el("p","info",faceID?tr("LTX 2.3用です。正面に近い顔が大きく写った画像を1枚選びます。最も大きな顔を中心に自動で切り抜きます。",
    "For LTX 2.3. Choose a clear, nearly frontal portrait. The largest detected face is cropped automatically."):
    tr("LTX 2.5の任意機能です。必要なシーンだけで使ってください。人物が似る一方、画質やカメラの動きが変わる場合があります。",
    "Optional for LTX 2.5. Use on scenes that need it. Identity may improve while picture quality or camera motion can change.")));
  const enabled=el("input");enabled.type="checkbox";enabled.id="msr-enabled";enabled.checked=original.enabled;enabled.disabled=true;
  const label=el("label","checkline");label.append(enabled,el("span","",tr(" このシーンで人物参照を使う", " Use character reference for this scene")));p.append(label);
  const reference=field(p,faceID?tr("顔の参照画像","Face reference"):tr("参照画像1枚（pic1）","Reference image (pic1)"),"","select");reference.id="msr-reference";
  const names=()=>{reference.replaceChildren(option("",tr("画像を選択","Select an image")));for(const n of state.refs)reference.append(option(n,n));};
  names();if(original.name&&!state.refs.includes(original.name))reference.append(option(original.name,original.name+tr("（未登録）"," (missing)")));reference.value=original.name;
  const preview=el("img","msr-reference-preview");preview.alt=tr("選択した人物参照","Selected character reference");
  const show=()=>{
    preview.hidden=!reference.value||!state.refs.includes(reference.value);
    // A successful upload can replace the image under the same name.
    if(!preview.hidden)preview.src="/api/reference-image?"+new URLSearchParams({pid:owner,name:reference.value,v:Date.now()});
  };
  const selectReference=()=>{
    show();
    if(!reference.value)enabled.checked=false;
    else if(!preview.hidden&&available)enabled.checked=true;
    sync();
  };
  reference.onchange=selectReference;show();p.append(preview);
  const upload=readonly?null:localFile(p,tr("参照画像を登録","Upload reference image"),".png,.jpg,.jpeg,.webp",async file=>{
    if(pid!==owner)throw Error(tr("プロジェクトが変わりました","Project changed"));
    uploading=true;sync();
    try {
      await uploadProjectReference(owner,file);
      await refresh(true);if(!reference.isConnected||pid!==owner)return;
      names();reference.value=file.name;selectReference();
    } finally {uploading=false;sync();}
  });
  const guides=el("div","msr-guide-fields"),inputs={};
  const defaults=faceID?{face_id_lora_strength:0.8,face_id_guidance:1}:state.video.cfg.models["2.5"].options;
  const fields=faceID?[["face_id_lora_strength",tr("LoRA強度","LoRA strength"),0,2],
                       ["face_id_guidance",tr("参照強度","Reference guidance"),1,10]]:
                      [["msr_guide1_strength",tr("第1パスのGuide強度","Pass 1 guide strength"),0,1],
                       ["msr_guide2_strength",tr("第2パスのGuide強度","Pass 2 guide strength"),0,1]];
  for(const [key,title,min,max] of fields){
    const input=field(guides,title,String(original[key]??""));
    input.type="number";input.min=min;input.max=max;input.step="0.01";input.id=key;
    input.placeholder=String(defaults[key]);inputs[key]=input;
  }
  if(faceID){
    p.append(guides,el("p","info",tr("空欄はLoRA 0.8、参照強度 1.0。どちらも両パス共通です。参照強度を1.0より上げると、追加計算で生成時間が延びます。",
      "Blank fields use LoRA 0.8 and guidance 1.0 for both passes. Guidance above 1.0 adds computation and takes longer.")),
      el("p","info",tr("保存済み1パスの仕上げには、生成時の参照画像と強度を使います。変更を反映するには最初から生成してください。",
      "Finishing a saved pass 1 keeps its original reference and strengths. Generate from scratch to use new settings.")));
  }else{
  p.append(guides,el("p","info",tr("空欄のパスにはプロジェクトの設定値（欄内に表示）を使います。","An empty field uses the project value shown in that field.")));
  p.append(el("p","info",tr("第2パスの強度を変えて保存し、同じ候補の「この1パスを仕上げる」を押すと、元の参照画像と1パスの結果を使って比較できます。動画プロンプトでは参照人物を pic1 として指示できます。",
    "To compare pass 2 strengths, save a new value and choose “Finish this pass 1” on the same candidate. It reuses the original reference image and pass-1 result. You can refer to the person as pic1 in the video prompt.")));
  }
  const status=el("p","info"),links=el("p","info");p.append(status,links);
  let available=false,checking=false,uploading=false;
  const sync=()=>{
    const busy=checking||uploading;
    reference.disabled=save.disabled=readonly||busy;
    if(upload)upload.disabled=busy;
    enabled.disabled=readonly||busy||(!enabled.checked&&!available);
    for(const input of Object.values(inputs))input.disabled=readonly||!enabled.checked;
  };
  enabled.onchange=sync;
  const check=async()=>{
    if(uploading||checking)return;
    checking=true;available=false;sync();
    status.textContent=tr("導入状況を確認中…","Checking installation…");
    let result;
    try {
      result=await V("msr-status",{pid:owner,model});
      available=!!result.available;
    } finally {checking=false;sync();}
    if(!reference.isConnected||pid!==owner)return;
    status.className=available?"info":"warn";
    status.textContent=available?method+tr(" のノード・LoRAを確認しました。"," nodes and LoRA are available."):result.unreachable?tr("ComfyUIに接続できません。通常のプロジェクト閲覧はできます。","ComfyUI is unreachable. Project viewing remains available."):
      method+tr(" は未導入です。有効なシーンの生成は開始されません。不足："," is unavailable. Reference-enabled scenes cannot render. Missing: ")+result.missing.join(", ");
    links.replaceChildren();
    if(faceID&&!available)links.append(document.createTextNode(result.install+tr(" で単独ノードと顔検出器を導入します。ComfyUI側にOpenCVが必要です。"," installs the standalone nodes and detector. OpenCV is required in ComfyUI.")),el("br"));
    const resources=faceID?[[method+" LoRA",result.models_url]]:[["ComfyUI-LTX2.5-MSR",result.nodes_url],["MSR LoRA",result.models_url]];
    for(const [text,url] of resources){const a=el("a","",text);a.href=url;a.target="_blank";a.rel="noopener";if(links.lastElementChild?.tagName==="A")links.append(" · ");links.append(a);}
    if(!available)links.append(el("br"));
    if(!available)links.append(document.createTextNode(tr("LoRAはComfyUIのmodels/lorasへ配置し、ノード導入後に再起動してください。","Place the LoRA in ComfyUI models/loras and restart after installing the nodes.")));
  };
  const save=btn(t("save"),async()=>{
    if(pid!==owner)throw Error(tr("プロジェクトが変わりました","Project changed"));
    if(enabled.checked&&!original.enabled&&!available)throw Error(tr("人物参照の導入状況を確認してください","Check character reference installation"));
    const updated={...original,enabled:enabled.checked,name:reference.value};
    if(enabled.checked)for(const [key,input] of Object.entries(inputs)){
      if(!input.reportValidity())return;
      if(input.value==="")delete updated[key];
      else updated[key]=input.valueAsNumber;
    }
    await V("scene-reference",{pid:owner,cut:s.id,original,reference:updated});
    closeDlg();await refresh(true);
  },"primary");save.disabled=readonly;
  actions(p,btn(tr("導入状況を再確認","Check installation again"),check),btn(t("cancel"),closeDlg),save);
  await check();
}
function paddingText(values,fps=null) {
  const value=n=>String(n)+(fps?" ("+(n/fps).toFixed(2)+"s)":"");
  return tr("前 ","Pre ")+value(values.pre_frames)+tr("／後 "," / Tail ")+value(values.tail_loss_frames);
}
function scenePaddingDialog(s) {
  const owner=pid,cfg=state.video.cfg;
  const original=s.video_padding?.overrides||{pre_frames:null,tail_loss_frames:null};
  const p=openDlg(s.id+" · "+tr("追加フレーム","Extra frames"));
  p.append(el('p','info',tr('このシーンの新しい生成に使用します。全体設定・予約済み候補・既存の動画は変更しません。',
    'Applies to new generations of this scene. Global settings, queued candidates and existing videos are preserved.')));
  const inputs={};
  for(const [key,label] of [['pre_frames',tr('前の追加フレーム','Pre-roll extra frames')],['tail_loss_frames',tr('後ろの追加フレーム','Tail extra frames')]]){
    const group=el('div','padding-field'),heading=el('strong','',label),inherit=el('input');inherit.type='checkbox';inherit.id='inherit-'+key;inherit.checked=original[key]===null;
    const line=el('label','checkrow');line.append(inherit,el('span','',tr(' 全体設定を使う',' Use global settings')));
    const input=field(group,tr('フレーム数','Frames'),String(original[key]??cfg[key]));input.id='padding-'+key;input.type='number';input.min=0;input.max=250;input.step=1;input.required=true;
    const hint=el('p','info');
    const update=()=>{input.disabled=inherit.checked;if(inherit.checked)input.value=cfg[key];hint.textContent=input.value+tr('フレーム = ',' frames = ')+(Number(input.value)/cfg.fps).toFixed(2)+tr('秒',' s')+' ('+cfg.fps+' fps) · '+tr('全体：','Global: ')+cfg[key];};
    inherit.onchange=update;input.oninput=update;update();group.prepend(heading,line);group.append(hint);p.append(group);inputs[key]={inherit,input};
  }
  const draft=s.clips.find(x=>x.job===s.draft&&x.status==='done');
  if(draft?.padding)p.append(el('p','info',tr('採用1パスの生成時：','Adopted pass 1 was generated with: ')+paddingText(draft.padding,draft.fps)));
  p.append(el('p','info',tr('第2パスだけの再開では、元の1パスの追加フレーム数を引き継ぎます。生成後は元のシーン尺に切り出します。追加分だけ生成の負荷が増えます。',
    'Resuming pass 2 keeps the original pass-1 padding. Output is trimmed to the original scene duration. Extra frames increase rendering work.')));
  const save=btn(t('save'),async()=>{
    if(owner!==pid)throw Error(tr('プロジェクトが変わりました','Project changed'));
    const padding={};for(const [key,{inherit,input}] of Object.entries(inputs)){
      const value=Number(input.value);
      if(!inherit.checked&&(!input.value.trim()||!Number.isInteger(value)||value<0||value>250))throw Error(tr('追加フレームは0〜250の整数を入力してください','Enter an integer from 0 to 250'));
      padding[key]=inherit.checked?null:value;
    }
    await V('scene-padding',{pid:owner,cut:s.id,padding,original});closeDlg();await refresh(true);
  },'primary');save.disabled=!!state.project?.readonly;
  actions(p,btn(t('cancel'),closeDlg),save);
}
function draftButtons(s,tk) {
  const last=s.flf2v&&(tk.job===s.end_chosen||(tk.still_role==="end"&&tk.job!==s.chosen));
  const entry=last?{id:s.id,end_still:tk.job}:{id:s.id,still:tk.job};
  return [quickVideoButton(modeName("rough"),"rough",entry,"draftbtn",roughLabel()),
    sourceVideoButton(entry,last?tr("この終了画像で1パス生成","Pass 1 with this last frame"):tr("この画像で1パス生成","Pass 1 from this still"),
      last?tr("この終了画像でフル8完成","8-step final with this last frame"):tr("この画像でフル8完成","8-step final from this still"),"draftbtn")];
}
function clipSeedRow(parent,key,value,mode) {
  const row=el("div","clip-seed");
  const number=el("code","",value==null?tr("未記録","Not recorded"):String(value));
  row.append(el("span","",seedLabel(key,mode)),number);
  if(value!=null) {
    const copy=btn(tr("コピー","Copy"),async()=>{
      try {
        await navigator.clipboard.writeText(String(value));
        toast(tr("Seedをコピーしました","Seed copied"));
      } catch {
        const range=document.createRange(),selection=window.getSelection();
        range.selectNodeContents(number);
        selection.removeAllRanges();selection.addRange(range);
        toast(tr("Seedを選択しました。Ctrl+Cでコピーできます","Seed selected. Press Ctrl+C to copy."));
      }
    });
    copy.setAttribute("aria-label",seedLabel(key,mode)+tr("をコピー"," · Copy"));
    row.append(copy);
  }
  parent.append(row);
}
function videoPhase(detail) {
  if (!detail || detail === "prepare") return t("prepare");
  const [phase, ...counts] = detail.split(" · ");
  const [ja, english] = phase.split(" / ");
  return [english ? tr(ja, english) : ja, ...counts].join(" · ");
}

function videoProgressLabel(job) {
  if (job.status === "queued") return tr("Studioで順番待ち", "Queued in Studio");
  return videoPhase(job.detail);
}

function videoProgressContent(parent, job) {
  const label = el("strong", "stage video-progress-label", videoProgressLabel(job));
  label.dataset.job = job.job;
  parent.append(label);
  if (job.status === "running" && job.started_at) {
    const elapsed = el("span","elapsed");
    elapsed.dataset.startedAt = job.started_at;
    updateElapsed(elapsed);
    parent.append(elapsed);
  }
}

function videoDetailProgress(panel, scene, job, kind) {
  if(kind==="clips"&&job.missing_file)panel.append(el("p","warn",tr("動画ファイルが見つかりません","Video file missing")));
  if (!["queued", "running"].includes(job.status)) return;
  const line = el("div", "video-job-detail");
  Object.assign(line.dataset, {owner:pid, cut:scene.id, job:job.job, kind, status:job.status});
  videoProgressContent(line, job);
  if(job.status==="queued"&&!job.slow&&!state.project?.readonly){
    const owner=pid;
    const still=kind==="takes";
    const dependent=scene[kind].find(x=>x.status==="queued"&&(still?x.start_source===job.job:
      kind==="clips"&&x.parent===job.job&&x.mode==="final"));
    let label=tr("この生成予約だけを取り消す","Cancel only this queued job");
    if(dependent){
      label=still?tr("この開始画像と終了画像を取り消す","Cancel these first and last frames")
        :tr("この1パスと第2パスを取り消す","Cancel this pass 1 and its pass 2");
      line.append(el("small","warn",still
        ?tr("この開始画像を参照する終了画像の予約も取り消します。","The last frame that needs this first frame will also be cancelled.")
        :tr("この1パスに続く第2パスの予約も取り消します。","The dependent pass 2 will also be cancelled.")));
    }
    line.append(btn(label,async()=>{
      if(owner!==pid)return;
      const result=await V("cancel-queued",{job:job.job,kind,dependent:dependent?.job});
      if(owner!==pid)return;
      if(result.count&&line.isConnected)closeDlg();
      await refresh(true);
      if(owner===pid)toast(result.count===0
        ?tr("すでに順番待ちを終えたため、取り消せませんでした。","This job has already left the queue.")
        :result.count===1?tr("この予約を取り消しました。","Queued job cancelled.")
        :tr("連動する2件の予約を取り消しました。","Both linked jobs were cancelled."));
    },"danger"));
  }
  panel.append(line);
}

function refreshVideoDetail() {
  if (!$("dialog").open) return;
  const line = $("content").querySelector(".video-job-detail");
  if (!line) return;
  const d = line.dataset;
  const scene = boardScenes().find(s => s.id === d.cut);
  const job = scene?.[d.kind]?.find(x => x.job === d.job);
  if (pid !== d.owner || !job) { closeDlg(); return; }
  if(d.kind==="takes"){
    if(job.status!==d.status)perform(()=>inspect(scene,job));
  } else if (!["queued", "running"].includes(job.status)) {
    perform(() => d.kind === "upscales" ? upscaleDetails(scene, job) : clipDialog(scene, job));
  } else if (job.status !== d.status) {
    d.status = job.status;
    line.replaceChildren();
    videoProgressContent(line, job);
  } else {
    const label = line.querySelector(".video-progress-label");
    const next = videoProgressLabel(job);
    if (label.textContent !== next) label.textContent = next;
  }
}

function videoChoice(scene,clip,{upscale=false,detail=false}={}){
  const owner=pid,chosen=clip.job===scene[upscale?"upscaled":clip.mode];
  const clear=chosen&&!detail;
  const choose=async()=>{
    if(pid!==owner)return;
    await V(upscale?"post-pick":"pick",{job:clip.job,clear});
    if(pid!==owner)return;
    if(detail&&button.isConnected)closeDlg();
    await refresh(true);
    if(pid===owner)toast(t(clear?"unchosen":"restored"));
  };
  const button=detail
    ?btn(chosen?tr("✓ 採用済み","✓ Adopted"):tr("この動画を採用","Adopt this clip"),choose,chosen?"":"primary")
    :choiceButton(chosen,choose);
  const unavailable=clip.status!=="done"||clip.missing_file||clip.short||(upscale&&clip.stale);
  button.disabled=!!(state.project?.readonly||(chosen?detail:unavailable));
  if(unavailable&&!chosen)button.title=tr("動画ファイル・尺・元動画を確認してください","Check the file, duration and source clip");
  return button;
}
function clipDialog(s,x) {
  if(x.slow)return slowClipDialog(s,x);
  if(x.repair)return repairedClipDialog(s,x);
  const p=openDlg(s.id+" · "+(x.external?tr("取り込み動画","Imported video"):"LTX "+(x.model||"2.3")+" · "+modeName(x.generation_method||x.mode)));
  videoDetailProgress(p,s,x,"clips");
  if(x.external) {
    if(!x.missing_file)mediaPlayer(p,videoSrc(x.job));
    p.append(el("p","info",x.external.path+" · "+x.external.duration.toFixed(2)+" s"));
    if(x.missing_file){actions(p,candidateDeleteButton("video",x));return;}
    const adopt=videoChoice(s,x,{detail:true});
    if(s.f.cutin_ms){
      p.append(el("p","info",tr("取り込んだ動画の長さは保持します。採用後に「使用範囲」で新規配置の初期値を指定し、MV編集で個別に調整できます。",
        "The original duration is kept. After adoption, set the default Range for new placements and adjust each placement in MV edit.")));
      actions(p,adopt,candidateDeleteButton("video",x),slowButton(x),faceRepairButton(s,x));return;
    }
    const fit=fitSelector(p,x.external.fit);
    const save=btn(t("save"),async()=>{
      await act("projects/media-fit",{job:x.job,fit:fit.value});closeDlg();await refresh(true);
    },"primary");
    save.disabled=!!state.project?.readonly;
    const frame=lastFrameButton(s,x);
    const cannotAdopt=adopt.disabled;
    fit.onchange=()=>{
      const changed=fit.value!==x.external.fit;
      frame.disabled=changed||!s.frame_window||!!state.project?.readonly;
      adopt.disabled=changed||cannotAdopt;
    };
    actions(p,adopt,candidateDeleteButton("video",x),frame,slowButton(x),faceRepairButton(s,x),save);return;
  }
  if(x.status==="done"&&!x.missing_file) {
    mediaPlayer(p,videoSrc(x.job));
    const buttons=[videoChoice(s,x,{detail:true}),lastFrameButton(s,x)];
    if(x.mode==="final"&&x.generation_method!=="direct")buttons.push(firstHalfButton(x));
    if(x.mode==="final")buttons.push(slowButton(x),faceRepairButton(s,x));
    actions(p,...buttons);
  }
  if(x.status==="failed") {
    p.append(el("p","warn",x.detail));
    const owner=pid, message=el("p","info");
    message.setAttribute("role","status");
    const find=btn(tr("生成済みの動画を探す","Find generated video"),async()=>{
      message.textContent=tr("プロジェクトとComfyUIの出力を確認中…","Checking the project and ComfyUI output…");
      try {
        const result=await V("recover-clip",{job:x.job});
        if(result.state==="done") {
          if(pid!==owner)return;
          await refresh(true);
          if(pid!==owner||!message.isConnected||!$("dialog").open)return;
          const scene=boardScenes().find(c=>c.id===s.id), clip=scene?.clips.find(c=>c.job===x.job);
          if(clip)await clipDialog(scene,clip);
          toast(tr("生成済みの動画を回収しました","Recovered the generated clip"));
        } else {
          const labels={
            running:tr("ComfyUIで生成中です。完了後にもう一度確認できます。","ComfyUI is still rendering. Check again after it finishes."),
            waiting:tr("ComfyUIで順番待ちです。完了後にもう一度確認できます。","The prompt is queued in ComfyUI. Check again after it finishes."),
            not_found:tr("この候補の完成MP4は見つかりませんでした。","No completed MP4 was found for this candidate."),
            no_submission:tr("この候補の動画と送信記録が見つかりませんでした。","No video or submission record was found for this candidate.")
          };
          message.textContent=labels[result.state];
        }
      } catch(error) {message.textContent=error.message;}
    });
    find.disabled=!!state.project?.readonly;
    actions(p,find);p.append(message);
  }
  const seeds=el("div","clip-seeds");p.append(seeds);
  if(x.generation_method==="direct")p.append(el("p","info",tr("作品サイズ ","Project size ")+x.size.join("×")));
  else if(x.mode!=="rough"&&!x.external)p.append(el("p","info",tr("生成時の倍率 ","Generation scale ")+scaleLabel(x.scale)));
  if(x.padding)p.append(el('p','info',tr('生成時の追加フレーム：','Extra frames used: ')+paddingText(x.padding,x.fps)));
  if(x.reference?.enabled)p.append(el('p','info',msrReferenceText(x.reference)));
  if(!x.external)p.append(el("p","info",guideSummary(x)));
  actions(p,btn(diagnosticName(),()=>diagnosticsDialog(x.job)),candidateDeleteButton("video",x));
  const details=el("pre","recipe");p.append(details);
  return V("clip",{job:x.job}).then(obj=>{
    if(obj.config?.enhancer){
      details.before(el("strong","grouphead",tr("元の動画プロンプト","Original video prompt")),el("p","meta",obj.prompt));
      const panel=el("div");details.before(panel);
      enhancementDetails(panel,"ltx25",obj.config.enhancer,obj.prompt_enhancement);
    }
    clipSeedRow(seeds,"seed",obj.seed??x.seed,x.generation_method||x.mode);
    if(x.mode==="final"&&!x.generation_method)clipSeedRow(seeds,"pass2_seed",obj.pass2_seed);
    details.textContent=JSON.stringify(obj,null,2);
  });
}
function latestClipCandidates(mode) {
  if(mode==="upscale")return boardScenes().filter(s=>!s.upscaled&&s.upscales?.some(x=>x.status==="done"&&!x.stale));
  return boardScenes().filter(s=>!s[mode]&&s.clips.some(x=>x.mode===mode&&x.status==="done"&&!x.stale&&!x.missing_file));
}
function chooseLatestVideos(mode) {
  const p=openDlg((mode==="final"?tr("完成動画","Final clips"):modeName(mode))+" · "+tr("最新の未採用を一括採用","Adopt latest where undecided"));
  p.append(el("p","info",tr("選んだ種類が未採用のシーンだけに、最新の完成候補を採用します。採用済みの候補は保持します。生成中・失敗・音源や区間が変わった候補は対象外です。",
    "Adopt the latest completed clip where the selected video type has no choice yet. Existing choices are kept. Pending, failed, and clips with outdated audio or timing are skipped.")));
  const adopt=async ids=>{
    const result=await V(mode==="upscale"?"post-latest":"choose-latest",{mode,...(ids?{ids}:{})});
    await refresh(true);closeDlg();toast(result.count+tr("シーンで最新動画を採用しました"," scenes updated with their latest video"));
  };
  const all=btn("",()=>adopt(cutinBoard?latestClipCandidates(mode).map(s=>s.id):null),"primary"),selected=btn("",()=>adopt(latestClipCandidates(mode).filter(s=>marked.has(s.id)).map(s=>s.id)));
  const show=()=>{
    const ready=latestClipCandidates(mode),count=ready.filter(s=>marked.has(s.id)).length;
    all.textContent=tr("全シーンに適用","Apply to all scenes")+" ("+ready.length+")";
    selected.textContent=tr("選択シーンに適用","Apply to selected scenes")+" ("+count+")";
    all.disabled=!ready.length||!!state.project?.readonly;selected.disabled=!count||!!state.project?.readonly;
  };
  show();actions(p,selected,all);
}
function videoStrip(s,strip,candidates) {
  candidates.forEach((x,index)=>{
    const simple=boardDisplay.simple&&index>0;
    if(x.kind==="upscale") {upscaleCard(s,x,strip,simple);return;}
    const mode=modeName(x.generation_method||x.mode);
    const chosen=x.job===s[x.mode];
    const box=el("div","tile vcard"+(chosen?" chosen":""));
    const open=()=>{const scene=boardScenes().find(c=>c.id===s.id)||s;return clipDialog(scene,scene.clips.find(c=>c.job===x.job)||x);};
    if(x.status==="done") {
      if(x.missing_file)box.append(btn(tr("動画なし · 詳細","Video missing · Details"),open,simple?"candidate-open":"pending"));
      else box.append(videoCandidatePreview(simple,videoSrc(x.job),tr("再生","Play"),open));
      const choice=videoChoice(s,x);
      choice.title=x.mode==="final"?tr("完成MVに使う候補","Candidate for the final MV"):tr("この描写を次の生成へ引き継ぐ","Use this depiction for the next generation");box.append(choice);
      if(x.mode==="final"&&!x.stale&&!x.missing_file) box.append(btn(tr("この動画を超解像","Upscale this clip"),()=>upscaleDialog([{id:s.id,source:x.job}])));
      if(x.mode==="draft"&&x.cached&&!x.stale) box.append(quickVideoButton(tr("この1パスを仕上げる","Finish this pass 1"),"final",{id:s.id,draft:x.job}));
      if(x.mode==="rough") {
        const hint=x.t2v?tr("このラフのモデル・Seedを使い、現在の動画プロンプトでT2Vを生成","Use this rough's model and seed for T2V with the current prompt"):tr("このラフのモデル・画像・Seedと、現在の動画プロンプト・モデル設定を使用","Use this rough's model, still and seed with the current prompt and model settings");
        box.append(sourceVideoButton({id:s.id,rough:x.job},tr("このラフから1パス生成","Pass 1 from this rough"),tr("このラフからフル8完成","8-step final from this rough"),"",hint));
      }
    } else if (x.status==="running"||x.status==="queued") {
      const pending=btn("",open,"pending video-pending");
      videoProgressContent(pending,x);box.append(pending);
    } else box.append(btn(t(({failed:"failed",cancelled:"cancelled"})[x.status]||x.status),open,"pending"));
    const caption=x.slow?modeName("slow")+" · "+(x.slow.first_half?tr("前半1/2","First half"):x.slow.cut):
      x.repair?"LTX "+x.model+" · "+tr("完成動画 · 顔補修","Final clip · Face repair"):
      x.external?tr("取り込み","Imported")+" · "+x.external.path.split("/").pop():
      "LTX "+(x.model||"2.3")+(x.end_still?" · FLF2V":x.t2v?" · T2V":" · I2V")+(x.reference?.enabled?(x.reference.face_id_guidance!=null?" · Best Face ID":" · MSR"):"")+" · "+mode+" · …"+String(x.seed).slice(-5);
    box.append(el("small","",caption));
    const stats=[];
    if(x.size) stats.push(x.size.join("×"));
    if(s.f.cutin_ms&&(x.external||x.cutin_ms))stats.push((x.external?.duration??x.cutin_ms/1000).toFixed(2)+" s");
    if(x.scale&&x.scale!==1) stats.push(scaleLabel(x.scale));
    if(x.steps) stats.push(x.steps+tr("ステップ"," steps"));
    if(x.elapsed_ms!=null) stats.push(tr("生成 ","Render ")+(x.elapsed_ms/1000).toFixed(1)+tr("秒"," s"));
    if(stats.length) box.append(el("small","",stats.join(" · ")));
    if(x.extended_frames)box.append(el("small","",tr("長尺 ","Extended ")+(x.extended_frames/(x.fps||state.video.cfg.fps)).toFixed(3)+" s"));
    if(x.missing_file)box.append(el("small","warn",chosen?tr("採用動画が見つかりません","Adopted video missing"):tr("動画ファイルが見つかりません","Video file missing")));
    else if(x.short)box.append(el("small","warn",tr("尺不足・要再生成","Too short · regenerate")));
    else if(x.stale) box.append(el("small","warn",tr("旧タイミング・音源","Old timing or audio")));
    if(x.timing_fit&&!x.short) box.append(el("small","",x.timing_fit.keep_end?tr("同期配置で長尺を維持","Extension kept in sync track"):timingFitText(x.timing_fit,x)));
    if(!x.external && !x.repair && !x.slow && (!!x.t2v!==!!s.t2v||!!x.end_still!==!!s.flf2v)) box.append(el("small","warn",tr("入力方式を変更済み","Input mode changed")));
    else if(x.end_still&&(x.end_still!==s.end_chosen||x.source!==s.chosen)) box.append(el("small","warn",tr("開始・終了画像の採用を変更済み","First/last selection changed")));
    else if(!x.external && !x.repair && !x.slow && s.chosen && x.source!==s.chosen) box.append(el("small","warn",tr("開始画像が別候補","Different starting still")));
    if(x.changed) box.append(el("small","warn",tr("生成条件に変更あり","Settings or prompt changed")));
    if(x.status==="done"&&x.mode==="draft"&&!x.cached) box.append(el("small","warn",tr("仕上げには1パスの再生成が必要","Re-run pass 1 to finish")));
    if(x.status==="failed") box.append(el("small","warn",x.detail));
    strip.append(compactCandidate(box,x.job,simple?open:null));
  });
}
function sceneAudioControls(p) {
  const cues = state.cuts.filter(s => s.num != null);
  const ready = Boolean(state.video.audio && state.video.revision && cues.length);
  const revision = state.video.revision;
  const projectId = pid;
  const song = state.projects.find(item => item.id === pid).name;
  const selection = [...marked];
  async function save(ids) {
    const body = {pid:projectId, revision};
    if (ids) body.ids = ids;
    const response = await fetch("/api/motion/scene-wavs", {
      method:"POST", headers:{"Content-Type":"application/json", "X-Still-Studio":"1"},
      body:JSON.stringify(body)
    });
    await downloadZip(response, "MV_scene_audio_" + song + ".zip");
  }
  p.append(el("h3","",tr("シーン別WAV（外部生成用）","Scene WAVs for external generation")));
  const all = btn(tr("全シーンのWAVを保存","Download all scene WAVs"), () => save());
  const selected = btn(tr("選択シーンのWAVを保存","Download selected scene WAVs") + " (" + selection.length + ")", () => save(selection));
  all.disabled = !ready;
  selected.disabled = !ready || !selection.length || selection.some(id => !cues.some(cue => cue.id === id));
  p.append(el("p","info",ready
    ? tr("保存済みの " + state.video.cfg.fps + " fps のカット境界で切り出し、ZIPにまとめます。",
         "Cuts use the saved " + state.video.cfg.fps + " fps timeline. WAV files download in a ZIP.")
    : tr("原曲とMV用SRTを登録してください。","Add the audio master and MV SRT.")));
  actions(p, all, selected);
}
function exportsDialog() {
  if(editMode&&manualEdit.draft)return manualEdit.guard(exportsDialog);
  const panel=openDlg(tr("本番MP4を書き出す","Export final MP4"));
  const layout=el("div","delivery-editor"),visual=el("div","delivery-visual"),p=el("div","delivery-settings");
  layout.append(visual,p);panel.append(layout);
  const monitor=outputMonitor(visual,state);
  const sourceLabel=el("label","field",tr("完成MVに使用する動画","Video source for final MV")),source=el("select");
  source.setAttribute("aria-label",tr("使用する動画","Video source"));
  source.append(option("original",tr("本編のみ · 採用した完成動画（MV編集なし）","Main scenes · adopted finals (no MV edit)")),
    option("upscaled",tr("本編のみ · 採用した超解像動画（MV編集なし）","Main scenes · adopted upscales (no MV edit)")));
  const saved=state.edit;
  const visible=saved?.playback||saved?.cuts;
  if(saved)source.prepend(option("edit",saved.virtual?tr("MV編集の自動配置","Auto layout"):tr("保存したMV編集","Saved MV edit")));
  source.value=saved?"edit":state.cuts.some(s=>s.upscaled)?"upscaled":"original";sourceLabel.append(source);p.append(sourceLabel);
  const incomplete=saved&&(!visible.length||saved.audioMissing||visible.some(s=>s.missing||s.preview_source.kind==="empty"));
  const stills=visible?.some(s=>s.preview_source.kind==="image");
  const summary=el("p","info"),target=el("strong");
  p.append(summary);
  const encodingLabel=el("label","field",tr("本番の結合方法","Final joining method")),encoding=el("select");
  encoding.setAttribute("aria-label",tr("本番の結合方法","Final joining method"));
  encoding.append(option("convert",tr("変換して結合（サイズ・画質を指定）","Convert and join (set size and quality)")),
    option("match",tr("基準シーンに合わせて結合（必要な区間だけ変換）","Match a reference scene (convert where needed)")),
    option("copy",tr("無劣化結合（形式不一致なら停止）","Lossless join (stop on incompatibility)")));
  encodingLabel.append(encoding);p.append(encodingLabel);
  const referencePanel=el("div");p.append(referencePanel);
  const reference=field(referencePanel,tr("結合の基準シーン","Reference scene for joining"),"","select");
  const sizePanel=el("div");p.append(sizePanel);
  const size=field(sizePanel,tr("今回の出力サイズ","Output size for this export"),"","select");
  size.id="editOutputSize";
  const custom=el("div","still-dimensions");
  const dimensions=[tr("幅 (px)","Width (px)"),tr("高さ (px)","Height (px)")].map((label,i)=>{
    const input=field(custom,label,"");
    Object.assign(input,{id:i?"outputHeight":"outputWidth",type:"number",min:"2",max:"8192",step:"2",required:true});
    input.setAttribute("aria-label",label);
    return input;
  });
  sizePanel.append(custom);
  const framePanel=el("div","delivery-framing");
  visual.append(framePanel);
  const framing=finalFraming(framePanel,()=>{compare=false;render();updateExportViews();});
  let compare=false;
  const compareButton=btn("",()=>{compare=!compare;render();});
  compareButton.id="compareOutput";
  const caption=el("div","delivery-caption");caption.append(target,compareButton);
  visual.prepend(caption);
  target.id="editOutputFormat";
  const exportNote=el("p","info");p.append(exportNote);
  const quality=videoQualityFields(p,state.video.postprocess);
  const audioPanel=el("div");p.append(audioPanel);
  const audio=audioDeliveryFields(audioPanel,state.video.postprocess);
  const pendingEffects=el("div","edge-notices");
  for(const n of saved?.edge_notes||[])pendingEffects.append(el("div","warn",editBoundary.reason(saved,n)));
  p.append(pendingEffects);
  const useEdit=()=>source.value==="edit";
  const customSize=()=>dimensions.map(el=>el.valueAsNumber);
  const videoSize=state.video.cfg.canvas_size||[state.video.cfg.width,state.video.cfg.height].map(n=>Math.floor(n/64)*64);
  const baseSize=()=>useEdit()?saved.cfg.canvas_size:source.value==="upscaled"?state.video.postprocess.output_size:videoSize;
  const selection=()=>size.value==="custom"?customSize():JSON.parse(size.selectedOptions[0].dataset.size);
  const validFrame=()=>encoding.value!=="convert"||(framing.valid()&&
    (size.value!=="custom"||dimensions.every(input=>input.validity.valid)));
  function conversion(){
    if(encoding.value!=="convert")return {};
    if(!validFrame())throw Error(tr("出力寸法と拡大率を確認してください","Check output dimensions and zoom"));
    const fromEdit=useEdit()&&size.selectedOptions[0].dataset.placement;
    return {output_fit:framing.fit.value,output_zoom:framing.slider.valueAsNumber,
      ...(fromEdit?{size_from:size.value}:{output_size:selection()})};
  }
  const options=()=>({encoding:encoding.value,...audio(),
    ...(encoding.value==="match"?{reference_scene:reference.value}:{}),
    ...conversion()});
  const report=saved&&editBoundary.preflight(p,saved,options);
  let formats,problem="",editModeChoice="convert",editRef;
  const placed=[...new Map(visible?.filter(x=>x.preview_source.job).map(x=>[x.placement,x])).values()];
  const counts=[
    [tr("超解像","Upscales"),placed.filter(x=>x.preview_source.mode==="upscale").length],
    [tr("完成","Finals"),placed.filter(x=>x.preview_source.mode==="final").length],
    [tr("仮素材","Temporary"),placed.filter(x=>x.temporary).length]];
  const editLabel=[tr("MV編集の表示対象","Visible footage"),...counts.filter(([,n])=>n).map(([label,n])=>label+" "+n)].join(" · ");
  const format=(dims,fps)=>dims.join("×")+" · "+fps+" fps";
  const blocked=()=>!validFrame()||useEdit()&&(incomplete||!formats||(encoding.value==="copy"&&formats.encoding!=="copy")
    ||(stills&&encoding.value!=="convert"));
  function render(){
    const edit=useEdit();
    const match=encoding.value==="match",convert=encoding.value==="convert";
    const waiting=edit&&!formats&&!incomplete;
    encoding.disabled=waiting;
    pendingEffects.hidden=!edit;
    if(report)report(edit&&!waiting&&validFrame());
    referencePanel.hidden=!match||waiting;
    quality.block.hidden=!convert;
    sizePanel.hidden=!convert||waiting;
    custom.hidden=size.value!=="custom";
    framePanel.hidden=!convert;
    compareButton.hidden=!convert;
    if(!convert)compare=false;
    compareButton.textContent=compare?tr("調整後に戻る","Show adjusted"):tr("調整前と比較","Compare original");
    compareButton.setAttribute("aria-pressed",String(compare));
    target.textContent="";
    summary.textContent=edit?editLabel:
      tr("本編の全シーンに採用が必要です。MV編集のカットイン・トリム・カラー・切替は含みません。",
         "Adopt a clip in every main scene. MV edit cut-ins, trims, grades and transitions are excluded.");
    exportNote.className=edit&&(problem||(!waiting&&blocked()))?"warn":"info";
    const ref=edit?formats?.references[reference.value]:mainRefs.get(reference.value);
    const dims=convert&&validFrame()?selection():match&&ref?ref.size:baseSize();
    const adjusted=convert&&validFrame()&&!compare;
    monitor.show(source.value,dims,adjusted?framing.fit.value:"contain",adjusted?framing.slider.valueAsNumber:100);
    if(!validFrame()){
      exportNote.className="warn";
      exportNote.textContent=tr("幅・高さは2～8192の偶数、拡大率は100～110%を0.1%単位で指定してください。",
        "Use even dimensions from 2 to 8192 and a zoom of 100–110% in 0.1% steps.");
      return;
    }
    if(!edit)target.textContent=tr("出力 ","Output ")+format(dims,match&&ref?ref.fps:state.video.cfg.fps);
    if(edit){
      if(incomplete){
        exportNote.textContent=tr("未配置または不足素材があります。MV編集で配置と素材を確認してください。","Review unfilled placements or missing files in MV edit.");
        return;
      }
      if(waiting){
        exportNote.textContent=problem||tr("使用する映像の寸法と形式を確認中…","Checking sizes and stream formats…");
        return;
      }
      if(!match||ref)target.textContent=tr("出力 ","Output ")+(match?format(ref.size,ref.fps):format(dims,saved.cfg.fps));
      if(blocked()){
        exportNote.textContent=stills?tr("静止画を含むため「変換して結合」を選択してください。","Choose Convert and join for still images."):
          tr("寸法や形式が揃っていません。「基準シーンに合わせて結合」または「変換して結合」を選択してください。",
             "Incompatible clips. Match a reference scene or convert the whole edit.");
        return;
      }
    }
    exportNote.textContent=match?
      tr("基準動画の寸法・FPSに合わせます。形式が違う区間と、トリムやカラー、切替などの編集区間だけを再圧縮します。縦横比が違う場合は余白が入ります。",
         "Use the reference clip’s size and frame rate. Re-encode only mismatched or edited segments, including trims, grades and transitions. Different aspect ratios are padded."):
      convert?tr("全編を指定画質で変換します。画面の調整は今回のMP4だけに適用されます。",
                 "Convert the whole MV at the selected quality. Framing applies only to this MP4."):
      tr("トリムやカラー、切替などの編集区間だけを再圧縮します。形式が揃わない場合は停止します。",
         "Re-encode only edited segments, including trims, grades and transitions. Stop on incompatible formats.");
    if(edit&&match&&!reference.value)exportNote.textContent=tr("基準にできる動画がありません。「変換して結合」を選択してください。",
      "No eligible reference video. Choose Convert and join.");
  }
  const mainRefs=new Map();
  function listReferences(){
    mainRefs.clear();
    const edit=useEdit(),upscaled=source.value==="upscaled";
    const choices=edit?visible.filter(s=>formats?.references[s.id]):state.cuts.filter(s=>{
      if(s.num==null)return false;
      const adopted=upscaled?s.upscaled:s.final;
      const clip=(upscaled?s.upscales:s.clips)?.find(x=>x.job===adopted&&x.status==="done"&&!x.stale);
      if(!clip)return false;
      mainRefs.set(s.id,{size:upscaled||clip.external||clip.slow?clip.size||baseSize():videoSize,
        fps:clip.external?.fps||clip.fps||state.video.cfg.fps});
      return true;
    }).sort((a,b)=>a.num-b.num);
    reference.replaceChildren(...choices.map(s=>{
      const ref=edit&&formats.references[s.id];
      return option(s.id,[edit&&s.scene,s.id,ref&&format(ref.size,ref.fps),s.f.lyric||s.f.section].filter(Boolean).join(" · "));
    }));
    if(edit&&(editRef||formats?.reference))reference.value=editRef||formats.reference;
    if(!choices.length)reference.append(option("",tr("基準にできる動画がありません","No eligible reference video")));
    reference.disabled=!choices.length;
  }
  const sizeChoices=new Map();
  let lastSource="";
  function listSizes(){
    if(lastSource)sizeChoices.set(lastSource,{value:size.value,custom:dimensions.map(input=>input.value)});
    lastSource=source.value;
    const options=new Map();
    function add(key,dims,label,placement=false){
      const text=dims.join("×"),o=option(key,text+" · "+label);
      o.dataset.size=JSON.stringify(dims);
      if(placement)o.dataset.placement="1";
      options.set(text,o);
    }
    if(useEdit()&&formats){
      for(const item of formats.sizes)add(item.from_id,item.size,tr("使用素材","Footage"),true);
    }
    add("canvas",baseSize(),useEdit()?tr("編集サイズ","Edit canvas"):tr("元の出力サイズ","Source size"),useEdit());
    for(const [w,h,label] of [[1280,720,"HD"],[1920,1080,"FHD"],[2560,1440,"WQHD"],[3840,2160,"4K UHD"]]){
      for(const pair of [[w,h],[h,w]]){
        if(!options.has(pair.join("×")))add(pair.join("x"),pair,label);
      }
    }
    for(const side of [960,1080,1440,1920]){
      if(!options.has(side+"×"+side))add(side+"x"+side,[side,side],tr("正方形","Square"));
    }
    size.replaceChildren(...options.values(),option("custom",tr("カスタム…","Custom…")));
    const previous=sizeChoices.get(lastSource);
    if(previous&&[...size.options].some(o=>o.value===previous.value))size.value=previous.value;
    dimensions.forEach((el,i)=>el.value=size.value==="custom"?previous.custom[i]:selection()[i]);
  }
  function showSource(){
    compare=false;
    encoding.value=useEdit()?editModeChoice:"convert";
    listSizes();listReferences();render();updateExportViews();
  }
  source.onchange=showSource;
  encoding.onchange=()=>{if(useEdit())editModeChoice=encoding.value;render();updateExportViews();};
  reference.onchange=()=>{if(useEdit())editRef=reference.value;render();updateExportViews();};
  size.onchange=()=>{
    compare=false;
    if(size.value!=="custom")dimensions.forEach((el,i)=>el.value=selection()[i]);
    render();updateExportViews();
  };
  for(const input of dimensions)input.oninput=()=>{compare=false;render();updateExportViews();};
  if(report)audioPanel.onchange=quality.block.onchange=()=>report(useEdit()&&!encoding.disabled&&validFrame());
  showSource();
  if(saved&&!incomplete){
    V("edit-plan",{action:"output-formats",edit_revision:saved.revision}).then(data=>{
      if(!target.isConnected)return;
      formats=data;
      if(lastSource==="edit")lastSource="";
      if(useEdit())showSource();
    }).catch(error=>{
      if(!target.isConnected)return;
      problem=error.message;if(useEdit())render();
    });
  }
  const live=el("div","delivery-live");live.setAttribute("role","status");
  attachExportHistory(p,null,live);
  const start=async()=>{
    monitor.pause();
    if(compare){compare=false;render();}
    const temporary=useEdit()&&visible.some(c=>c.temporary);
    if(temporary&&!confirm(tr("仮素材を含めて本番MP4を書き出しますか？","Export the final MP4 with temporary footage?")))return;
    await V("assemble",{mode:"final",...(useEdit()?{edit_revision:saved.revision,temporary}:{}),...options(),
      ...(encoding.value==="convert"?quality.read():{}),upscaled:source.value==="upscaled"});
    await refresh(true);};
  const run=btn(tr("本番MP4を書き出す","Export final MP4"),start,"primary");
  run.onclick=()=>perform(async()=>{run.disabled=true;try{await start();}finally{updateExportViews();}});
  activeExportView.button=run;
  activeExportView.missingReference=()=>blocked()||encoding.value==="match"&&!reference.value;
  actions(panel,btn(tr("閉じる","Close"),closeDlg),live,run);updateExportViews();
}
const cleanupName=kind=>({
  unadopted:tr("不採用を削除","Delete unadopted"),
  "unadopted-stills":tr("不採用の静止画を削除","Delete unadopted stills"),
  "cancelled-video":tr("取り消し・失敗を削除","Delete cancelled and failed"),
  "cancelled-stills":tr("取り消し・失敗を削除","Delete cancelled and failed"),
  "finished-bases":tr("仕上げ前を削除","Delete finished bases"),
  cutin:tr("カットインを削除","Delete cut-in"),
  single:tr("この候補を削除","Delete this candidate")
})[kind];
const cleanupSize=bytes=>(bytes/2**20).toLocaleString(en?"en-US":"ja-JP",{maximumFractionDigits:1})+" MiB";
function candidateDeleteButton(type,x) {
  const button=btn(tr("この候補を削除…","Delete this candidate…"),()=>videoCleanupDialog("single",{type,job:x.job}),"danger");
  button.disabled=!!state.project?.readonly||["queued","running"].includes(x.status);
  if(["queued","running"].includes(x.status))button.title=tr("予約・生成中は削除できません","Cannot delete while queued or running");
  return button;
}
async function videoCleanupDialog(kind,target=null) {
  const owner=pid,p=openDlg(cleanupName(kind));
  if(kind!=="single"&&kind!=="cutin")p.append(el("p","info",tr("プロジェクト全体が対象です。チェックしたシーンに限定しません。非表示のシーンも含みます。",
    "Applies to the whole project, including hidden scenes, regardless of scene checkboxes.")));
  p.append(el("p","info",kind==="cutin"
    ?target+" · "+(state.cutins.find(s=>s.id===target)?.f.shot_ja||"")+tr("　採用中の素材を含むすべての候補と、このカットインを削除します。"," · Remove this cut-in and all its candidates, including adopted takes.")
    :kind==="single"
    ?tr("選んだ候補だけを削除します。採用中なら、この候補の採用も解除します。",
      "Delete only this candidate. If adopted, its adoption is also cleared.")
    :kind==="cancelled-video"
    ?tr("取り消し・失敗したラフ・1パス・完成動画・超解像を削除します。ほかの候補を生成中でも実行できます。採用がないシーンも対象です。",
      "Remove cancelled and failed rough, pass-1, final and upscale candidates, even while other jobs are running. Includes scenes with no adopted clip.")
    :kind==="cancelled-stills"
    ?tr("取り消し・失敗した静止画候補を削除します。ほかの候補を生成中でも実行できます。採用がないシーンも対象です。",
      "Remove cancelled and failed still candidates, even while other jobs are running. Includes scenes with no adopted still.")
    :kind==="unadopted-stills"
    ?tr("通常は静止画が採用済みのシーンで、他の静止画候補を削除します。下の項目をオンにすると、採用がないシーンの候補も対象になります。取り消し・失敗は採用に関係なく削除します。",
      "By default, other stills are removed where a still is adopted. Enable the option below to include scenes with no adopted still. Cancelled and failed entries are included either way.")
    :kind==="unadopted"
    ?tr("ラフ・1パス・完成の段階ごとに不採用候補を削除します。下の項目をオンにすると、採用がない段階の候補も対象になります。取り消し・失敗は採用に関係なく削除します。",
      "Remove unadopted clips by stage (rough, pass 1 and final). Enable the option below to include stages with no adopted clip. Cancelled and failed entries are included either way.")
    :tr("完成した2パスの元になった1パスを削除します。元の1パスが採用済みでも削除し、その1パスの採用を解除します。",
      "Delete pass-1 bases that have a completed pass-2 result. An adopted pass-1 base is also deleted and its adoption is cleared.")));
  const preview=el("div");
  let include=null;
  if(kind==="unadopted"||kind==="unadopted-stills"){
    const label=el("label","checkline");
    include=el("input");include.type="checkbox";include.checked=false;
    label.append(include,el("span","",tr("採用がなくても削除","Delete even if none adopted")));p.append(label);
    include.onchange=()=>perform(review);
  }
  p.append(preview);
  function review(){
    const options={kind,target,pid:owner};
    if(include)options.include_unpicked=include.checked;
    return showCleanupPlan(preview,options,include,review);
  }
  await review();
}
async function showCleanupPlan(p,options,include,review) {
  const {kind,target,pid:owner}=options;
  const loading=el("p","info",tr("削除対象を確認中…","Checking cleanup candidates…"));p.replaceChildren(loading);
  let plan;
  try {
    plan=await V("cleanup-plan",options);
    if(options.include_unpicked && plan.include_unpicked!==true){
      throw Error(tr("起動中のStudioは「採用がなくても削除」の指定を確認できません。Studioを再起動して、この画面を開き直してください。",
        "The running Studio did not confirm the option to include unadopted stages. Restart Studio and reopen this dialog."));
    }
  } catch(error) {
    if(owner!==pid||!$("dialog").open||!loading.isConnected)return;
    loading.remove();
    const message=error.message||String(error);
    p.append(el("p","dlgerror",message.includes("Unknown video cleanup operation")
      ?tr("起動中のStudioが更新前のため、この削除操作に対応していません。生成・書き出しが終わってからStudioを再起動し、ブラウザを再読み込みしてください。削除は行っていません。",
        "The running Studio server predates this cleanup operation. After renders and exports finish, restart Studio and reload the browser. Nothing was deleted.")
      :tr("削除対象を確認できませんでした。削除は行っていません。\n","Could not check cleanup candidates. Nothing was deleted.\n")+message));
    actions(p,btn(t("cancel"),closeDlg),btn(tr("再試行","Retry"),review));
    return;
  }
  if(owner!==pid||!$("dialog").open||!loading.isConnected)return;
  loading.remove();
  const modes=kind.endsWith("-stills")?["image"]:kind==="single"?[]:["rough","draft","final"];
  if(kind==="cancelled-video")modes.push("upscale");
  for(const item of plan.entries)if(!modes.includes(item.mode))modes.push(item.mode);
  const counts=modes.map(mode=>(mode==="final"?tr("完成","Final"):modeName(mode))+" "+plan.entries.filter(x=>x.mode===mode).length);
  p.append(el("p","",counts.join(" · ")+" / "+cleanupSize(plan.bytes)));
  const cancelled=plan.entries.filter(x=>x.status==="cancelled").length;
  const failed=plan.entries.filter(x=>x.status==="failed").length;
  if(kind.startsWith("cancelled-")){
    if(!plan.count)p.append(el("p","info",tr("取り消し・失敗した候補はありません。","No cancelled or failed candidates.")));
    else {
      const retries=plan.entries.filter(x=>x.retry).length;
      p.append(el("p","info",tr("取り消し ","Cancelled ")+cancelled+tr(" · 失敗 "," · Failed ")+failed+
        (retries?tr(" · ファイル削除の再試行 "," · File removal retries ")+retries:"")));
    }
    if(failed&&kind==="cancelled-video")p.append(el("p","warn",tr("削除すると失敗カードから動画を回収できなくなります。タイムアウトの場合は先に「生成済みの動画を探す」をお試しください。",
      "Deleting a failed card removes its recovery option. After a timeout, try Find generated video first.")));
  }else if(cancelled)p.append(el("p","info",tr("取り消し済み ","Cancelled entries: ")+cancelled));
  if(plan.entries.some(x=>x.retained_inputs?.length))p.append(el("p","info",tr("単体超解像の入力素材として登録された元ファイルは残します。","Files registered as standalone-upscale inputs are retained.")));
  const list=el("div","cleanup-list");
  for(const item of plan.entries)list.append(el("p","",item.cut+" · "+(item.mode==="final"?tr("完成","Final"):modeName(item.mode))+" · …"+item.job.slice(-8)
    +(item.status==="failed"?tr(" · 失敗"," · Failed"):item.status==="cancelled"?" · "+t("cancelled"):"")
    +(item.adopted?tr("（採用中）"," (adopted)"):"")+(item.retry?tr("（ファイル削除を再試行）"," (retry file removal)"):"")));
  p.append(list);
  if(plan.protected?.length){
    if(plan.protected.some(x=>x.placement))p.append(el("p","warn",tr("MV編集で使用中の採用素材、固定テイク、固定配置とその履歴の素材は保持します。自動追従の仮表示は削除を妨げません。","Adopted footage in use, pinned takes and fixed layouts including their history are protected. Temporary automatic previews do not block deletion.")));
    if(plan.protected.some(x=>!x.placement))p.append(el("p","warn",tr("ラフ・1パスの続行に必要な開始画像・終了画像は保持します。削除する場合は、先にそれを使うラフ・1パス候補を整理してください。",
      "First and last frames used by a rough or pass-1 clip are kept. Remove those dependent candidates first to delete these stills.")));
    for(const item of plan.protected)if(item.placement)p.append(el("p","info",item.cut+" · …"+item.job.slice(-8)+" → "+item.placement));else p.append(el("p","info",item.cut+" · …"+item.job.slice(-8)+" → "+item.dependencies.map(x=>x.cut+" / "+modeName(x.mode)+" / …"+x.job.slice(-8)).join(", ")));
  }
  if(kind==="cutin"){
    if(plan.usage==="placed")p.append(el("p","warn",tr("MV編集で使用中です。休止中を含め、この素材の配置を先に削除してください。","Remove all placements of this cut-in in MV edit first, including inactive placements.")));
    else if(plan.usage==="history")p.append(el("p","warn",tr("MV編集の取り消し履歴に残っています。履歴から外れるまで待つか、不要な場合のみMV編集の「履歴消去」を行ってください。","Referenced by Undo/Redo. Wait until the entry expires, or clear MV edit history only if no longer needed.")));
    p.append(el("p","warn",tr("生成ファイルと再開用データも削除します。元に戻せません。取り込み元のファイルと書き出し済みのMVは残ります。","Generated files and resume data will be deleted permanently. Imported originals and exported MVs are kept.")));
  }else p.append(el("p","info",tr("対象の画像・動画ファイルと、この候補の再開用データを削除します。元に戻せません。生成条件・診断ログと、別候補として完成した動画・超解像は残します。",
    "Delete the listed image/video files and their resume data permanently. Generation records, diagnostics and other completed video/upscale candidates are retained.")));
  if(plan.blocked)p.append(el("p","warn",tr("生成・予約・書き出しが残っています。終了後に開き直してください。",
    "Renders, queued jobs or exports are still active. Open this dialog again when they finish.")));
  const run=btn(kind==="cutin"?tr(target+" を削除","Delete "+target):kind==="single"?tr("この候補を削除","Delete this candidate"):tr("全体から "+plan.count+" 件を削除","Delete "+plan.count+" entries project-wide"),async()=>{
    run.disabled=true;
    if(include)include.disabled=true;
    let result;
    try {
      result=await V("cleanup",{...options,token:plan.token});
      if(kind==="cutin"&&owner===pid){marked.delete(target);viewByCut.delete(owner+"/"+target);}
    } finally {
      if(include)include.disabled=false;
    }
    await refresh(true);
    if(owner!==pid||!run.isConnected||!$("dialog").open)return;
    const done=openDlg(cleanupName(kind));
    done.append(el("p","",(kind==="cutin"?target+tr(" を削除 · "," deleted · "):"")+result.count+tr(" 件を整理 · 解放 "," entries removed · Freed ")+cleanupSize(result.freed_bytes)));
    if(result.pending.length){
      done.append(el("p","warn",tr("使用中などの理由で削除できなかったファイルがあります。再生を閉じてから再試行してください。",
        "Some files could not be removed, for example because they are in use. Close playback and retry.")));
      const errors=el("pre","recipe");errors.textContent=result.pending.map(x=>x.path+"\n"+x.error).join("\n\n");done.append(errors);
      if(kind!=="cutin")actions(done,btn(tr("再試行","Retry"),()=>videoCleanupDialog(kind,target)));
      else done.append(el("p","info",tr("未削除のファイルは次回の不採用削除時に再試行します。","Pending files will be retried on the next unadopted cleanup.")));
    }
    actions(done,btn(t("cancel"),closeDlg));
  },"danger");
  run.disabled=(kind==="cutin"?!!plan.usage||plan.protected.length>0:!plan.count)||plan.blocked||!!state.project?.readonly;
  actions(p,btn(t("cancel"),closeDlg),run);
}
let batchVideoMode="project_final",batchVideoScope="selected";
function videoBar() {
  const bar=$("videoBatch");bar.replaceChildren();
  if(boardView==="video") {
    const mode=el("select"),scope=el("select");mode.setAttribute("aria-label",tr("動画の生成方法","Video generation method"));
    scope.setAttribute("aria-label",tr("生成対象","Generation scope"));
    const finish=option("project_final",generationName("project_final"));
    mode.append(option("rough",generationName("rough")),option("draft",generationName("draft")),finish,option("upscale",generationName("upscale")));
    const adopted=option("adopted",tr("未生成・未仕上げ（前段で採用）","Missing clips (adopted previous stage)"));
    scope.append(option("selected",tr("選択シーン","Selected scenes")),option("missing",tr("未生成・未仕上げ","Missing clips")),adopted);
    mode.value=batchVideoMode;scope.value=batchVideoScope;
    const syncScope=()=>{
      adopted.disabled=mode.value==="rough";
      if(adopted.disabled&&scope.value==="adopted")scope.value="selected";
      batchVideoMode=mode.value;batchVideoScope=scope.value;
      finish.textContent=scope.value==="adopted"?tr("採用1パスを仕上げる","Finish adopted pass 1"):generationName("project_final");
    };
    mode.onchange=scope.onchange=syncScope;syncScope();
    bar.append(mode,scope,btn(tr("生成を予約","Queue generation"),()=>videoBatch(mode.value,scope.value),"primary"));
    const adoption=el("span","stage-adoption");
    for(const [value,ja,eng] of [["rough","ラフ","Rough"],["draft","1パス","Pass 1"],["final","完成動画","final clips"],["upscale","超解像","Upscale"]]) {
      const latest=btn(tr(ja+"を一括採用…","Adopt "+eng+"…"),()=>chooseLatestVideos(value));
      latest.id="chooseLatestVideo-"+value;
      latest.title=tr("この段階が未採用のシーンに、最新の完成候補を採用","Adopt latest completed candidates where this stage is undecided");
      latest.disabled=!!state.project?.readonly||!latestClipCandidates(value).length;adoption.append(latest);
    }
    bar.append(adoption);
    const cleanup=el("span","video-cleanup");
    for(const kind of ["unadopted","finished-bases"]){
      const button=btn(cleanupName(kind)+"…",()=>videoCleanupDialog(kind));
      button.id="cleanup-"+kind;button.disabled=!!state.project?.readonly;
      button.title=tr("プロジェクト全体の不要な動画を整理","Clean up unnecessary videos across the project");cleanup.append(button);
    }
    bar.append(cleanup);
  } else {
    const cleanup=btn(tr("不採用を削除…","Delete unadopted…"),()=>videoCleanupDialog("unadopted-stills"));
    cleanup.id="cleanup-stills";cleanup.disabled=!!state.project?.readonly||!allScenes().length;
    cleanup.title=tr("プロジェクト全体の不採用静止画を整理","Clean up unadopted stills across the project");bar.append(cleanup);
  }
  const kind=boardView==="video"?"cancelled-video":"cancelled-stills";
  const cancelled=btn(cleanupName(kind)+"…",()=>videoCleanupDialog(kind));
  cancelled.id="cleanup-"+kind;cancelled.disabled=!!state.project?.readonly;
  bar.append(cancelled);
  for(const id of ["count","batch","allrun","chooseLatest"]) {
    const n=$(id);(id==="count"?n.parentElement:n).hidden=boardView==="video";
  }
}
