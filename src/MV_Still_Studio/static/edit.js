"use strict";
// Navigation is transient. Entering the editor never changes project data or the queue.
let editMode=false,editOwner="",editSignature="",rawPreview=false,generatedLayout=null;
let boardFocus="",boardAnchor=null;
const activeLayout=()=>rawPreview?generatedLayout:state.edit;

function previewedScene(){
  if(!timelinePreview?.scenes?.length)return null;
  // The visible segment can be a cut-in over a different sync guide.
  const {position,duration,scenes}=timelinePreview;
  const time=duration&&position>=duration?duration-1e-6:position;
  const layout=activeLayout(),frame=time*(layout?.cfg?.fps||state.video.cfg.fps);
  const id=previewSceneAt(scenes,time)?.scene||
    layout?.guides?.find(g=>g.start<=frame&&frame<g.end)?.scene;
  return allScenes().find(s=>s.id===id);
}

function switchPhase(mode,focus=null){
  if(editMode&&mode!=="edit"&&manualEdit.draft)return manualEdit.guard(()=>switchPhase(mode,focus));
  const editing=mode==="edit";
  if(editing&&!editMode){
    boardAnchor={position:captureBoardPosition(),strips:new Map([...$("rows").querySelectorAll(".strip")].map(n=>[n.dataset.id,n.scrollLeft]))};
  }
  if(editMode&&!editing){
    timelinePreview?.pause();
    manualEdit.remember();
  }
  const returning=editMode&&!editing&&!focus&&mode===boardView;
  editMode=editing;editOwner=pid;
  boardFocus=focus?.id||"";
  if(!editing){
    if(focus&&cutinBoard!==!!focus.f.cutin_ms){cutinBoard=!!focus.f.cutin_ms;marked.clear();}
    if(mode!==boardView||!returning)viewByCut.clear();
    boardView=mode;
    if(focus)viewByCut.set(pid+"/"+focus.id,mode);
  }
  draw();
  if(focus){
    const row=[...$("rows").children].find(r=>r.dataset.cut===focus.id);
    row?.scrollIntoView({block:"center"});
    row?.querySelector(".scene-jump")?.focus({preventScroll:true});
  }else if(returning&&boardAnchor){
    restoreBoardPosition(boardAnchor.position);
    for(const n of $("rows").querySelectorAll(".strip"))n.scrollLeft=boardAnchor.strips.get(n.dataset.id)||0;
  }
}

function sceneMenu(s){
  const panel=openDlg(s.id+" · "+(s.f.lyric||s.f.shot_ja||tr("シーン","Scene")));
  const check=btn(tr("MV編集で確認","View in MV edit"),()=>{
    closeDlg();switchPhase("edit");
    manualEdit.locate(s);
  },"primary");
  check.id="viewInEdit";
  const rename=btn(tr("カットイン設定","Cut-in settings"),()=>cutinDialog(s));
  const remove=btn(tr("カットインを削除…","Delete cut-in…"),()=>videoCleanupDialog("cutin",s.id),"danger");
  remove.id="deleteCutin";
  rename.disabled=remove.disabled=!!state.project?.readonly;
  actions(panel,btn(t("cancel"),closeDlg),...(s.f.cutin_ms?[remove,rename,cutinRangeButton(s)]:[]),check);
}
function sourceButtons(host,id){
  const s=allScenes().find(s=>s.id===id);
  if(!s)return;
  for(const [mode,label] of [["image",tr("静止画へ","Stills")],["video",tr("動画へ","Video")]]){
    const b=btn(label,()=>switchPhase(mode,s),"source-jump");
    b.dataset.mode=mode;b.title=id+" · "+label;host.append(b);
  }
}

// Reuse the server's review-MP4 choices. This is a view, never a saved edit.
function generationLayout(data){
  const cfg=data.video.cfg,fps=cfg.fps,plan=previewPlan(data.cuts,fps);
  if(plan.invalid.length||!plan.scenes.length)return null;
  const byId=new Map(data.cuts.map(s=>[s.id,s]));
  const guides=[],cuts=plan.scenes.map(item=>{
    const s=byId.get(item.id),start=Math.round(item.start*fps),end=Math.round(item.end*fps);
    const src={...item.source,mode:item.source.mode||item.source.kind};
    const chosen=src.mode==="image"?s.chosen:src.mode==="upscale"?s.upscaled:s[src.mode];
    const f={start_ms:s.f.start_ms,end_ms:s.f.end_ms,lyric:item.label};
    guides.push({scene:s.id,start,end,...f});
    return {id:s.id,placement:s.id,scene:s.id,f,start,end,offset:0,low:0,high:end-start,color:{},
      lane:src.job?0:null,preview_source:src,provisional:!!src.job&&chosen!==src.job};
  });
  const song=data.edit&&data.video.audioKey===data.edit.audioKey?data.edit.duration:timelinePreview?.masterLength(data);
  const total=Math.max(cuts.at(-1).end,Math.round((song||0)*fps));
  return {cuts,playback:cuts,guides,lanes:cuts.some(p=>p.lane!=null)?1:0,total,duration:total/fps,
    cfg,audioKey:data.video.audioKey,overlaps:[],switches:[],edge_notes:[],gaps:[],unapplied:[]};
}
function switchMonitor(raw){
  if(raw===rawPreview)return;
  if(manualEdit.draft)return manualEdit.guard(()=>switchMonitor(raw));
  timelinePreview.pause();
  rawPreview=raw;editSignature="";
  draw();
}
function previewWorkspace(data){
  const edit=manualEdit.trial||manualEdit.proposal||activeLayout();
  return {...data,editing:true,raw:rawPreview,edit,cuts:edit?.playback||[],video:{...data.video,
    audioKey:edit&&!edit.audioMissing?edit.audioKey:"",cfg:edit?.cfg||data.video.cfg}};
}

function editSummary(edit){
  const placed=edit.cuts.filter(x=>!x.hidden&&x.preview_source.job);
  const count=placed.length,empty=edit.playback.filter(x=>x.preview_source.mode==="empty").length;
  const temp=placed.filter(x=>x.temporary).length,missing=placed.filter(x=>x.missing).length;
  const up=placed.filter(x=>x.preview_source.mode==="upscale").length;
  return [tr("配置 ","Placed ")+count,up?tr("超解像 ","Upscaled ")+up:"",
    up&&count-up?tr("その他の素材 ","Other footage ")+(count-up):"",
    temp?tr("仮素材 ","Temporary ")+temp:"",empty?tr("未配置 ","Unfilled ")+empty:"",
    edit.inactive_edges?tr("切替保留 ","Pending transitions ")+edit.inactive_edges:"",
    edit.edge_notes?.some(n=>n.reason==="shortened")?tr("切替短縮あり","Shortened transitions"):"",
    missing?tr("不足 ","Missing ")+missing:"",edit.cfg.canvas_size.join("×"),edit.cfg.fps+" fps"].filter(Boolean).join(" · ");
}

function skippedEffects(edit){
  const list=edit?.unapplied||[];
  if(!list.length)return "";
  const items=list.map(([id,kind])=>id+" "+(kind==="color"?tr("カラー","Color"):tr("切替","Transition")));
  return tr("引き継げない旧設定 ","Unmatched previous effects ")+list.length+" · "+items.join(", ");
}

function swapStageDialog(){
  const owner=pid,revision=state.edit.revision,p=openDlg(tr("仕上げを一括変更","Change finishing stage"));
  p.append(el("p","",tr("配置・トリム・カラー・切替を保って、同じ動画の完成版と超解像版を入れ替えます。動画生成側の採用は変わりません。",
    "Switch between finals and their upscales. Keep placements, trims, color, transitions and generation selections.")),
    el("p","info",state.edit.automatic?tr("採用済みの同じテイクだけを対象にします。固定中・ロック中・尺不足の配置は維持します。",
    "Only matching adopted takes are used. Pinned, locked and short clips are skipped."):
    tr("同じ元動画の超解像が複数ある場合は採用版、次に最新の順で選びます。尺が足りない配置や対応する素材がない配置はそのまま残します。",
    "Prefer the adopted upscale, then the latest for the same take. Unavailable or too short replacements are skipped.")));
  const swap=stage=>async()=>{
    if(pid!==owner)return;
    closeDlg();
    await manualEdit.save({pid,edit_revision:revision,action:"swap-stage",stage});
  };
  actions(p,btn(t("cancel"),closeDlg),btn(tr("完成に戻す","Use finals"),swap("final")),
    btn(tr("超解像に差し替え","Use upscales"),swap("upscale"),"primary"));
}

function editUpgradeNotice(){
  if(!(state.project?.format_version<3))return "";
  return tr(
    "保存すると、この作品はStudio 3.1以前で開けなくなります。更新前のDBと.mvprojを _studio/before-v3 に退避します。素材は複製しません。旧版でも使う場合は、先に「名前を付けて保存」でコピーを作ってください。",
    "After saving, Studio 3.1 and earlier cannot open this project. The database and .mvproj will be backed up under _studio/before-v3. Media files are not duplicated. To keep using an earlier version, first make a copy with Save As.");
}

async function saveEditChange(body){
  const notice=editUpgradeNotice();
  if(notice&&!confirm(notice+"\n\n"+tr("同じフォルダーで形式を更新しますか？","Upgrade this folder?")))return null;
  const result=await V("edit-save",{...body,upgrade:!!notice});
  if(body.pid===pid&&result.backup)toast(tr("形式を更新しました。退避先 ","Upgraded. Backup in ")+result.backup);
  return result;
}

function arrangeDialog(){
  const owner=pid,old=state.edit?.virtual?null:state.edit,notice=editUpgradeNotice(),upgrade=!!notice;
  const p=openDlg(old?tr("MVを再配置","Rebuild edit"):tr("MVの初期配置","Start an edit"));
  const source=field(p,tr("使う素材","Choose footage"),"","select");source.id="editSource";
  for(const [id,ja,eng] of [
    ["auto","自動配置（採用の変更に追従）","Automatic · follow adopted takes"],
    ["final","採用した完成動画","Adopted finals"],
    ["prefer","採用した超解像を優先し、残りは採用した完成動画","Prefer adopted upscales, then adopted finals"],
    ["preview","生成素材（ラフ・1パス・静止画を含む）","Generated footage including roughs, first passes and stills"],
    ["empty","空から開始","Start empty"]])source.append(option(id,tr(ja,eng)));
  source.value=old?.policy||"auto";
  const stats=el("strong","edit-stats"),note=el("p","info"),list=el("div","edit-plan");
  p.append(stats,note,list);
  if(old)p.append(el("p","warn",tr(
    "保存すると配置・個別カラー・エフェクト・適用除外・切替を置き換えます。全体カラー、素材と採用は残ります。「戻す」で復元できます。",
    "Saving replaces placements, individual colors, effects, exclusions and transitions. Global color, sources and picks are kept. You can undo this.")));
  if(upgrade)p.append(el("p","warn",notice));
  const agree=el("input");agree.type="checkbox";agree.id="confirmEditChange";
  if(old||upgrade){
    const label=el("label","selection");
    const message=old&&upgrade?tr("同じフォルダーで形式を更新し、現在の編集を置き換える","Upgrade this folder and replace the current edit"):
      old?tr("現在の編集を置き換える","Replace current edit"):tr("同じフォルダーで形式を更新する","Upgrade this folder");
    label.append(agree,el("span","",message));
    p.append(label);
  }
  let plan=null,seq=0,pending=false;
  const save=btn(tr("配置を保存","Save layout"),()=>{},"primary");save.id="saveArrangement";
  function enable(){save.disabled=!plan||pending||!!state.project?.readonly||((old||upgrade)&&!agree.checked);}
  agree.onchange=enable;
  async function review(){
    const n=++seq;
    plan=null;agree.checked=false;enable();list.replaceChildren();note.textContent="";
    stats.textContent=tr("素材を確認中…","Checking footage…");
    try{
      const next=await V("edit-plan",{pid:owner,source:source.value});
      if(n!==seq||!stats.isConnected||owner!==pid)return;
      plan=next;stats.textContent=editSummary(plan);
      note.textContent=source.value==="auto"?tr("同期・自由配置とも採用に追従します。自由配置は超解像・完成の採用がなくなると休止し、再採用で同じ位置に戻ります。固定テイクは維持します。",
        "Synced and free clips follow selections. Free placements sleep until a final or upscale is adopted again. Pinned takes stay fixed."):
        source.value==="empty"?tr("空の編集を保存します。あとから本編を一括配置できます。","Save an empty edit and populate it later."):
        tr("配置したテイクと時刻は固定されます。未配置の区間は本番書き出し前に埋めてください。",
           "Placed takes and timing stay fixed. Fill empty slots before final export.");
      if(plan.unapplied.length)list.append(el("div","warn",skippedEffects(plan)));
      for(const item of plan.cuts){
        const src=item.preview_source,blank=src.mode==="empty";
        list.append(el("div",blank||item.temporary?"warn":"",item.scene+"   "+(blank?tr("未配置","Unfilled"):modeName(src.mode)+" · …"+src.job.slice(-6))+"   "+item.f.lyric));
      }
    }catch(error){if(n===seq)stats.textContent=error.message;}
    enable();
  }
  save.onclick=()=>perform(async()=>{
    if(owner!==pid||save.disabled)return;
    pending=true;source.disabled=true;enable();
    try{
      const result=await V("edit-save",{action:"arrange",pid:owner,edit_revision:old?.revision||"",
        token:plan.revision,source:source.value,replace:!!old,upgrade});
      if(owner!==pid)return;
      if(stats.isConnected)closeDlg();
      await refresh(true);
      toast(result.backup?tr("形式を更新しました。退避先 ","Upgraded. Backup in ")+result.backup:tr("配置を保存しました","Layout saved"));
    }finally{pending=false;source.disabled=false;enable();}
  });
  source.onchange=review;actions(p,btn(t("cancel"),closeDlg),save);return review();
}

function footageEntries(soloJob="",scenes=allScenes()){
  const entries=[];
  for(const scene of scenes){
    const videos=orderedVideos(scene);
    for(const job of soloJob?[soloJob]:[scene.upscaled,scene.final]){
      if(!job)continue;
      const item=videos.find(x=>x.job===job&&x.status==="done"&&!x.missing_file);
      if(!item||(item.kind==="upscale"&&(item.short||item.stale)))continue;
      const up=item.kind==="upscale",mode=up?"upscale":item.mode;
      entries.push({scene,mode,label:modeName(item.slow?"slow":item.generation_method||mode),job,adopted:job===scene[up?"upscaled":mode],
        url:(up?"/upscaled/":"/videos/")+job+".mp4"});
      break;
    }
    if(soloJob){
      const item=orderedStills(scene).find(x=>x.job===soloJob&&x.image&&!x.missing_file);
      if(item)entries.push({scene,mode:"image",label:modeName("image"),job:item.job,url:"/img/"+item.image});
    }
  }
  return entries;
}

function editMaterials(target=null,scene=""){
  const panel=openDlg(target?target.scene+" · "+tr("差し替える素材","Replacement footage"):tr("素材一覧","Footage"));
  const placed=new Set((state.edit?.cuts||[]).map(c=>c.preview_source.job));
  const entries=footageEntries().filter(item=>!scene||item.scene.id===scene);
  if(target)entries.sort((a,b)=>Number(b.scene.id===target.scene)-Number(a.scene.id===target.scene));
  let active=null;
  const add=btn(target?tr("この素材に差し替える","Replace with this take"):tr("再生位置に仮置き","Place at playhead"),()=>{
    if(!active)return;
    closeDlg();
    return target?manualEdit.replacement(target,active.job):manualEdit.insert(active.job);
  },"primary");
  add.id="placeFootage";
  const origin=field(panel,tr("素材の種類","Source"),"","select");
  origin.id="editMaterialOrigin";
  origin.append(option("all",tr("すべて","All")),option("main",tr("本編","Main")),option("extra",tr("カットイン","Cut-ins")));
  origin.value=!target&&cutinBoard?"extra":"all";
  const filter=field(panel,tr("絞り込み","Filter"),"","select");
  filter.id="editMaterialFilter";
  filter.append(option("all",tr("採用動画（超解像優先）","Adopted videos (upscale first)")),
    option("unused",tr("未配置","Unused")));
  for(const key of ["upscale","final"])
    filter.append(option(key,key==="final"?tr("完成動画","Final clips"):modeName(key)));
  const player=el("div","edit-player"),list=el("div","edit-materials");
  panel.append(player,list);
  function preview(item,b){
    active=item;add.disabled=item.job===target?.preview_source.job;
    list.querySelector(".on")?.classList.remove("on");b.classList.add("on");
    player.querySelector("video")?.pause();
    player.replaceChildren();
    if(item.mode==="image"){
      const image=el("img");image.alt=item.scene.id;image.src=mediaURL(item.url);player.append(image);
    }else mediaPlayer(player,item.url,false);
  }
  function drawList(){
    active=null;add.disabled=true;
    player.querySelector("video")?.pause();player.replaceChildren();list.replaceChildren();
    for(const item of entries){
      if(origin.value!=="all"&&origin.value!==(item.scene.f.cutin_ms?"extra":"main"))continue;
      const used=placed.has(item.job),key=filter.value;
      if(!(key==="all"||key===item.mode||(key==="unused"&&!used)))continue;
      const b=btn("",()=>preview(item,b),"edit-jump");
      const img=el("img");img.alt="";img.loading="lazy";
      img.src=mediaURL(item.mode==="image"?item.url.replace("/img/","/thumb/"):
        "/thumb/"+(item.mode==="upscale"?"upscaled":"videos")+"/"+item.job+".jpg");
      const name=el("div","edit-name");
      name.append(el("strong","",item.scene.id+" · "+item.label+" · …"+item.job.slice(-8)),
        el("small","",[item.adopted?tr("採用","Adopted"):"",used?tr("配置済み","Placed"):"",item.scene.f.lyric||item.scene.f.shot_ja].filter(Boolean).join(" · ")));
      b.append(img,name);list.append(b);
      if(list.childElementCount===1)preview(item,b);
    }
    if(!list.childElementCount)list.append(el("p","info",tr("該当する採用動画がありません。動画生成で完成動画か超解像を採用してください。","No matching selections. Adopt a final or upscale in Video generation.")));
  }
  origin.onchange=filter.onchange=drawList;drawList();
  actions(panel,btn(tr("閉じる","Close"),closeDlg),...(state.edit&&!rawPreview&&!state.project?.readonly?[add]:[]));
}

function drawEdit(){
  const panel=$("editPanels");
  $("loaded").classList.toggle("editing",editMode);
  $("editWorkspace").hidden=!editMode;
  if(!editMode){editSignature="";return;}
  const edit=activeLayout(),readonly=!!state.project?.readonly;
  $("boardTitle").textContent=tr("MV編集","MV edit");
  $("summary").textContent=rawPreview?tr("生成素材 · 読み取り専用","Generated footage · read only"):
    edit?editSummary(edit):tr("配置を準備","Prepare the layout");
  const sources=new Map(allScenes().map(s=>[s.id,s]));
  const signature=JSON.stringify([pid,en,readonly,rawPreview,edit,state.video.audioKey,state.video.cfg.fps,
    allScenes().map(s=>[s.id,s.chosen,s.draft,s.rough,s.final,s.upscaled,s.f.start_ms,s.f.end_ms,s.f.shot_ja]),
    footageEntries().map(item=>item.job)]);
  if(editSignature===signature)return;
  editSignature=signature;
  const top=el("div","edit-bar"),rows=el("div","edit-list");rows.id="editList";
  const arrange=btn(edit&&!edit.virtual?tr("再配置…","Rebuild…"):tr("初期配置…","Arrange…"),arrangeDialog,edit?"":"primary");
  arrange.id="arrangeEdit";arrange.disabled=readonly;
  const materials=btn(tr("素材一覧","Footage"),editMaterials);materials.id="editMaterials";
  const create=btn(tr("＋ カットインを作成","＋ Create cut-in"),()=>cutinDialog());
  create.id="editNewCutin";create.disabled=readonly;
  if(!rawPreview)top.append(arrange,materials,create);
  if(edit?.automatic){
    const label=el("label","selection"),latest=el("input");
    latest.type="checkbox";latest.id="editLatest";latest.checked=edit.latest;latest.disabled=readonly;
    latest.onchange=()=>perform(async()=>{
      const value=latest.checked;latest.checked=edit.latest;latest.disabled=true;
      try{await manualEdit.save({action:"latest",pid,edit_revision:edit.revision,value},false);}
      finally{latest.disabled=readonly;}
    });
    label.append(latest,el("span","",tr("同期に未採用の最新候補も仮表示","Preview unpicked takes on sync tracks")));
    label.title=tr("各段階で採用がない場合に最新の候補を使います。採用状態は変わりません。","Use the latest available take at each unpicked stage. Selections stay unchanged.");
    top.append(label);
  }
  if(edit&&!rawPreview){
    const swap=btn(tr("仕上げを一括変更…","Change finishing stage…"),swapStageDialog);
    swap.id="swapStage";swap.disabled=readonly;top.append(swap);
    top.append(globalColorButton(edit,readonly));
  }
  const message=rawPreview?tr("各段階の採用または最新候補を試写 · 編集の配置や効果は含みません","Adopted or latest takes by stage · no layout or effects"):
    !edit?tr("原曲と本編カットの時刻を確認してください","Check the song and main scene timings"):
    edit.audioMissing?tr("編集で使う原曲がありません","Edit soundtrack missing"):
    edit&&(edit.audioKey!==state.video.audioKey||edit.cfg.fps!==state.video.cfg.fps)?
      tr("生成側の原曲またはFPSが変わりました。編集では保存時の設定を使用します。","Generation song or FPS changed. Using saved edit settings."):
    edit?.automatic?(edit.virtual?tr("自動配置 · 未保存","Auto layout · unsaved"):tr("同期・自由配置とも採用に追従","Synced and free clips follow selections")):
    tr("採用を変えても、保存した配置は変わりません。","Changing adopted takes leaves saved placements intact.");
  top.append(el("span",edit?.audioMissing?"warn":"info",message));
  if(edit?.unapplied.length){
    const detail=el("details","edit-unapplied");
    detail.append(el("summary","warn",tr("未反映の旧設定 ","Unmatched effects ")+edit.unapplied.length),
      el("p","info",skippedEffects(edit)));
    top.append(detail);
  }
  if(state.edit||state.cuts.length){
    const output=btn(tr("本番MP4…","Export MP4…"),exportsDialog,"primary");
    const review=btn(tr("確認用MP4…","Review MP4…"),confirmPreviewVideo);
    review.id="reviewEdit";review.disabled=$("generatePreviewVideo").disabled;
    top.append(review);
    output.disabled=readonly;top.append(output);
  }
  if(!edit?.cuts.length){
    const empty=el("div","edit-empty");
    if(!edit){
      const setup=btn(tr("原曲・SRTを登録…","Add song and SRT…"),()=>videoSettings("assets"),"primary");
      setup.disabled=readonly;
      empty.append(el("p","",tr("原曲と時刻付きのカットを登録すると、自動配置で試写できます。","Add a song and timed cuts to preview the auto layout.")),setup);
    }else empty.append(el("h2","",tr("空のタイムライン","Empty timeline")),
      el("p","info",tr("配置後も静止画・動画に戻って素材を作れます。配置ごとのカラーと切替はここで調整します。",
        "Return to generation at any time. Adjust placement colors and transitions here.")));
    rows.append(empty);
  }
  for(const cut of edit?.cuts||[]){
    const src=cut.preview_source,s=sources.get(cut.scene),blank=src.mode==="empty";
    if(!rawPreview&&blank&&!edit.automatic&&!edit.playback.some(p=>p.scene===cut.scene&&p.preview_source.mode==="empty"))continue;
    const row=el("div","edit-row");row.dataset.cut=cut.id;
    const jump=btn("",()=>manualEdit.select(cut),"edit-jump");
    if(src.kind!=="empty"){
      const img=el("img");img.alt="";img.loading="lazy";img.src=mediaURL(src.kind==="image"?src.url.replace("/img/","/thumb/"):
        "/thumb/"+(src.mode==="upscale"?"upscaled":"videos")+"/"+src.job+".jpg");jump.append(img);
    }
    const title=el("div","edit-name");
    title.append(el("strong","",cut.scene+"  "+(s?.f.cutin_ms?s.f.shot_ja:cut.f.lyric)),
      el("small","",timelinePreview.format(cut.f.start_ms/1000)+" – "+timelinePreview.format(cut.f.end_ms/1000)+"  ·  "+cut.id));
    jump.append(title);row.append(jump);
    const choice=blank?s?.final:src.mode==="upscale"?s?.upscaled:src.mode==="image"?s?.chosen:s?.[src.mode];
    const badges=[];
    if(cut.skip_global)badges.push(tr("全体の基本色を除外","Global basic color off"));
    const customPreset=cut.preset_override!==undefined&&cut.preset_override!=="inherit";
    if(customPreset)badges.push(retroActive(cut.preset_override)?presetTitle(cut.preset_override):tr("プリセットなし","No preset"));
    if(Object.keys(cut.effects||{}).length)badges.push(tr("エフェクト","Effects"));
    if(cut.track)badges.push(tr("自由配置 ","Free ")+cut.track_number);
    if(cut.hidden)badges.push(edit.automatic&&cut.sync?tr("除外中","Excluded"):tr("非表示","Hidden"));
    if(cut.pinned)badges.push(tr("テイク固定","Pinned"));
    else if(cut.final_only)badges.push(tr("完成版のみ","Final only"));
    const inactive=cut.dormant&&!cut.sync;
    if(inactive&&!cut.pending)badges.push(tr("再採用で復帰","Restored on adoption"));
    if(cut.locked)badges.push(tr("編集ロック","Locked"));
    if(cut.pending)badges.push(tr("追従保留 · ","Pending · ")+cut.pending);
    if(cut.provisional)badges.push(tr("未採用・仮表示","Unpicked preview"));
    else if(cut.temporary)badges.push(tr("仮素材","Temporary"));
    const guide=edit.guides.find(g=>g.scene===cut.scene);
    if(!s?.f.cutin_ms&&(!s||!guide||Number(s.f.start_ms)!==guide.start_ms||Number(s.f.end_ms)!==guide.end_ms))badges.push(tr("基準時刻に変更あり","Timing changed"));
    if((choice&&choice!==src.job)||(s?.upscaled&&src.mode!=="upscale"&&edit.policy==="prefer"))badges.push(tr("別の採用あり","Other take adopted"));
    if(!blank&&!cut.hidden&&!edit.playback.some(p=>p.placement===cut.id))badges.push(tr("他の配置が前面","Covered"));
    const kind=el("div","edit-kind");
    kind.append(el("span",blank||cut.missing?"warn":"",inactive?tr("休止中","Inactive"):blank?tr("未配置","Unfilled"):cut.missing?
      tr("素材がありません","Missing media"):modeName(src.mode)+" · …"+src.job.slice(-8)));
    if(badges.length)kind.append(el("small","warn",badges.join(" · ")));
    if(!cut.missing&&src.mode==="final"){
      const clip=s?.clips?.find(x=>x.job===src.job);
      if(clip?.slow||clip?.generation_method==="direct")
        kind.firstChild.textContent=modeName(clip.slow?"slow":"direct")+" · …"+src.job.slice(-8);
    }
    row.append(kind);
    if(!rawPreview&&!inactive){
      const color=btn(tr("カラー","Color"),()=>sceneColorDialog(cut,edit),"edit-action");
      color.title=tr("カラーとエフェクト","Color and effects");
      color.disabled=readonly||blank||cut.missing||cut.locked||edit.automatic&&cut.temporary;
      color.classList.toggle("on",!!Object.keys(cut.color).length||!!Object.keys(cut.effects||{}).length||!!cut.skip_global||customPreset);
      row.append(color);
      const menu=editBoundary.row(edit,cut);
      if(menu)row.append(menu);
    }
    rows.append(row);
  }
  if(edit)manualEdit.mount(panel,top,rows);else panel.replaceChildren(top,rows);
  timelinePreview?.mark(false,true);
}
