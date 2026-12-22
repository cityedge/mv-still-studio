"use strict";
// Keep the generation board mounted, including its selection and scroll position.
let editMode=false, editOwner="", editSignature="";
const editPositions=new Map();
function switchPhase(mode){
  if(editMode&&mode!=="edit"&&manualEdit.draft)return manualEdit.guard(()=>switchPhase(mode));
  const editing=mode==="edit";
  const switched=editing!==editMode;
  if(switched&&timelinePreview){
    timelinePreview.pause();
    editPositions.set(pid+"/"+editMode,timelinePreview.position);
  }
  editMode=editing;editOwner=pid;
  if(!editing){boardView=mode;viewByCut.clear();}
  draw();
  if(switched&&timelinePreview&&editPositions.has(pid+"/"+editing))
    timelinePreview.seek(editPositions.get(pid+"/"+editing));
}

function previewWorkspace(data){
  if(!editMode)return {...data,cuts:data.cuts.map(s=>({...s,color:{},boundary:null}))};
  const edit=manualEdit.trial||data.edit;
  return {...data,editing:true,cuts:edit?.playback||edit?.cuts||[],video:{...data.video,
    audioKey:edit&&!edit.audioMissing?edit.audioKey:"",cfg:edit?.cfg||data.video.cfg}};
}

function editSummary(edit){
  const count=edit.cuts.filter(x=>x.preview_source.job).length,empty=edit.playback.filter(x=>x.preview_source.mode==="empty").length;
  const temp=edit.cuts.filter(x=>x.temporary).length,missing=edit.cuts.filter(x=>x.missing).length;
  const up=edit.cuts.filter(x=>x.preview_source.mode==="upscale").length;
  return [tr("配置 ","Placed ")+count,up?tr("超解像 ","Upscaled ")+up:"",
    up&&count-up?tr("その他の素材 ","Other footage ")+(count-up):"",
    temp?tr("仮素材 ","Temporary ")+temp:"",empty?tr("未配置 ","Unfilled ")+empty:"",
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
    el("p","info",tr("同じ元動画の超解像が複数ある場合は採用版、次に最新の順で選びます。尺が足りない配置や対応する素材がない配置はそのまま残します。",
    "Prefer the adopted upscale, then the latest for the same take. Unavailable or too short replacements are skipped.")));
  const swap=stage=>async()=>{
    if(pid!==owner)return;
    closeDlg();
    await manualEdit.save({pid,edit_revision:revision,action:"swap-stage",stage});
  };
  actions(p,btn(t("cancel"),closeDlg),btn(tr("完成に戻す","Use finals"),swap("final")),
    btn(tr("超解像に差し替え","Use upscales"),swap("upscale"),"primary"));
}

function arrangeDialog(){
  const owner=pid,old=state.edit,upgrade=state.project.format_version===1;
  const p=openDlg(old?tr("MVを再配置","Rebuild edit"):tr("MVの初期配置","Start an edit"));
  const source=field(p,tr("使う素材","Choose footage"),"","select");source.id="editSource";
  for(const [id,ja,eng] of [
    ["final","採用した完成動画","Adopted finals"],
    ["prefer","採用した超解像を優先し、残りは採用した完成動画","Prefer adopted upscales, then adopted finals"],
    ["preview","生成プレビューの素材（ラフ・1パス・静止画を含む）","Generation preview including roughs, first passes and stills"],
    ["empty","空から開始","Start empty"]])source.append(option(id,tr(ja,eng)));
  source.value=old?.policy||"final";
  const stats=el("strong","edit-stats"),note=el("p","info"),list=el("div","edit-plan");
  p.append(stats,note,list);
  if(old)p.append(el("p","warn",tr(
    "保存すると現在の配置・カラー・切替を置き換えます。元の素材と採用は残ります。「戻す」で復元できます。",
    "Saving replaces the current placements, colors and transitions. Source files and choices are kept. You can undo this.")));
  if(upgrade)p.append(el("p","warn",tr(
    "初回保存でこの作品をv3形式に更新します。更新後はv2.6で開けません。更新前のDBと.mvprojは _studio/before-v3 に退避します。素材は複製しません。",
    "First save upgrades this project in place. v2.6 cannot open it afterwards. The previous database and marker are backed up under _studio/before-v3. Media files are not duplicated.")));
  const agree=el("input");agree.type="checkbox";agree.id="confirmEditChange";
  if(old||upgrade){
    const label=el("label","selection");label.append(agree,el("span","",old?tr("現在の編集を置き換える","Replace current edit"):tr("同じフォルダーで形式を更新する","Upgrade this folder")));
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
      note.textContent=source.value==="empty"?tr("空の編集を保存します。あとから本編を一括配置できます。","Save an empty edit and populate it later."):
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

function footageEntries(){
  const entries=[];
  for(const scene of allScenes()){
    for(const item of orderedVideos(scene)){
      if(item.status!=="done"||item.missing_file)continue;
      const up=item.kind==="upscale",mode=up?"upscale":item.mode;
      entries.push({scene,mode,label:modeName(item.slow?"slow":item.generation_method||mode),job:item.job,adopted:item.job===scene[up?"upscaled":mode],
        url:(up?"/upscaled/":"/videos/")+item.job+".mp4"});
    }
    for(const item of orderedStills(scene)){
      if(!item.image||item.missing_file)continue;
      entries.push({scene,mode:"image",label:modeName("image"),job:item.job,adopted:[scene.chosen,scene.end_chosen].includes(item.job),
        url:"/img/"+item.image});
    }
  }
  return entries;
}

function editMaterials(target=null){
  const panel=openDlg(target?target.scene+" · "+tr("差し替える素材","Replacement footage"):tr("素材一覧","Footage"));
  const placed=new Set((state.edit?.cuts||[]).map(c=>c.preview_source.job));
  const entries=footageEntries();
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
  filter.append(option("all",tr("全テイク","All takes")),option("chosen",tr("採用","Adopted")),
    option("unused",tr("未配置","Unused")));
  for(const key of ["upscale","final","draft","rough","image"])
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
      if(!(key==="all"||key===item.mode||(key==="chosen"&&item.adopted)||(key==="unused"&&!used)))continue;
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
    if(!list.childElementCount)list.append(el("p","info",tr("該当する素材はありません","No matching footage")));
  }
  origin.onchange=filter.onchange=drawList;drawList();
  actions(panel,btn(tr("閉じる","Close"),closeDlg),...(state.edit&&!state.project?.readonly?[add]:[]));
}

function drawEdit(){
  const panel=$("editWorkspace");
  $("loaded").classList.toggle("editing",editMode);
  panel.hidden=!editMode;
  if(!editMode){editSignature="";return;}
  const edit=state.edit,readonly=!!state.project?.readonly;
  $("boardTitle").textContent=tr("MV編集","MV edit");
  $("summary").textContent=edit?editSummary(edit):tr("配置を準備","Prepare the layout");
  const sources=new Map(allScenes().map(s=>[s.id,s]));
  const signature=JSON.stringify([pid,en,readonly,edit,state.video.audioKey,state.video.cfg.fps,
    allScenes().map(s=>[s.id,s.chosen,s.draft,s.rough,s.final,s.upscaled,s.f.start_ms,s.f.end_ms,s.f.shot_ja]),
    footageEntries().map(item=>item.job)]);
  if(editSignature===signature)return;
  editSignature=signature;
  const top=el("div","edit-bar"),rows=el("div","edit-list");rows.id="editList";
  const arrange=btn(edit?tr("再配置…","Rebuild…"):tr("初期配置…","Arrange…"),arrangeDialog,edit?"":"primary");
  arrange.id="arrangeEdit";arrange.disabled=readonly;
  const materials=btn(tr("素材一覧","Footage"),editMaterials);materials.id="editMaterials";
  const create=btn(tr("＋ カットインを作成","＋ Create cut-in"),()=>cutinDialog());
  create.id="editNewCutin";create.disabled=readonly;
  top.append(arrange,materials,create);
  if(edit){
    const swap=btn(tr("仕上げを一括変更…","Change finishing stage…"),swapStageDialog);
    swap.id="swapStage";swap.disabled=readonly;top.append(swap);
  }
  const message=edit?.audioMissing?tr("編集で使う原曲がありません","Edit soundtrack missing"):
    edit&&(edit.audioKey!==state.video.audioKey||edit.cfg.fps!==state.video.cfg.fps)?
      tr("生成側の原曲またはFPSが変わりました。編集では保存時の設定を使用します。","Generation song or FPS changed. Using saved edit settings."):
    tr("採用を変えても、保存した配置は変わりません。","Changing adopted takes leaves saved placements intact.");
  top.append(el("span",edit?.audioMissing?"warn":"info",message));
  if(edit?.unapplied.length){
    const detail=el("details","edit-unapplied");
    detail.append(el("summary","warn",tr("未反映の旧設定 ","Unmatched effects ")+edit.unapplied.length),
      el("p","info",skippedEffects(edit)));
    top.append(detail);
  }
  if(edit?.cuts.length){
    const output=btn(tr("本番MP4…","Export MP4…"),exportsDialog,"primary");
    output.disabled=readonly;top.append(output);
  }
  if(!edit?.cuts.length){
    const empty=el("div","edit-empty");
    empty.append(el("h2","",edit?tr("空のタイムライン","Empty timeline"):tr("採用した動画を曲順に並べる","Arrange your footage in song order")),
      el("p","info",tr("配置後も静止画・動画に戻って素材を作れます。配置ごとのカラーと切替はここで調整します。",
        "Return to generation at any time. Adjust placement colors and transitions here.")));
    rows.append(empty);
  }
  for(const cut of edit?.cuts||[]){
    const src=cut.preview_source,s=sources.get(cut.scene),blank=src.mode==="empty";
    if(blank&&!edit.playback.some(p=>p.scene===cut.scene&&p.preview_source.mode==="empty"))continue;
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
    if(cut.temporary)badges.push(tr("仮素材","Temporary"));
    const guide=edit.guides.find(g=>g.scene===cut.scene);
    if(!s?.f.cutin_ms&&(!s||!guide||Number(s.f.start_ms)!==guide.start_ms||Number(s.f.end_ms)!==guide.end_ms))badges.push(tr("基準時刻に変更あり","Timing changed"));
    if((choice&&choice!==src.job)||(s?.upscaled&&src.mode!=="upscale"&&edit.policy==="prefer"))badges.push(tr("別の採用あり","Other take adopted"));
    if(!blank&&!edit.playback.some(p=>p.placement===cut.id))badges.push(tr("他の配置が前面","Covered"));
    const kind=el("div","edit-kind");
    kind.append(el("span",blank||cut.missing?"warn":"",blank?tr("未配置","Unfilled"):cut.missing?
      tr("素材がありません","Missing media"):modeName(src.mode)+" · …"+src.job.slice(-8)));
    if(badges.length)kind.append(el("small","warn",badges.join(" · ")));
    if(!cut.missing&&src.mode==="final"){
      const clip=s?.clips?.find(x=>x.job===src.job);
      if(clip?.slow||clip?.generation_method==="direct")
        kind.firstChild.textContent=modeName(clip.slow?"slow":"direct")+" · …"+src.job.slice(-8);
    }
    const color=btn(tr("カラー","Color"),()=>sceneColorDialog(cut,edit),"edit-action");
    color.disabled=readonly||blank||cut.missing;color.classList.toggle("on",!!Object.keys(cut.color).length);
    row.append(kind,color);
    const menu=editBoundary.row(edit,cut);
    if(menu)row.append(menu);
    rows.append(row);
  }
  const scroll=$("editList")?.scrollTop||0;
  if(edit)manualEdit.mount(panel,top,rows);else panel.replaceChildren(top,rows);
  rows.scrollTop=scroll;
  timelinePreview?.mark(false,true);
}
