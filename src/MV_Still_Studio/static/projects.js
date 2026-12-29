"use strict";
let projectBusy=false;
function mediaURL(path) {
  if(!pid) return path;
  const [base,hash]=path.split("#",2);
  if(/[?&]pid=/.test(base)) return path;
  return base+(base.includes("?")?"&":"?")+"pid="+encodeURIComponent(pid)+(hash===undefined?"":"#"+hash);
}
async function projectAction(operation,body={}) {
  if(projectBusy) return;
  projectBusy=true;
  try {return await act("projects/"+operation,body);}
  finally {projectBusy=false;}
}
function fitSelector(panel,current="hold") {
  const select=field(panel,tr("動画がシーンより短いとき","When the clip is shorter than the scene"),"", "select");
  select.append(option("hold",tr("最後のフレームを保持","Hold last frame")),option("loop",tr("ループ","Loop")));
  select.value=current;return select;
}
// Files arrive in ascending filename order; reserve all numbered matches before filling gaps.
function folderAssignments(files,scenes) {
  const reserved=new Map();
  const plan=files.map(file=>{
    const stem=file.name.replace(/\.[^.]*$/,"").normalize("NFKC").toLowerCase();
    const tokens=stem.split(/[^a-z0-9]+/);
    let matches=scenes.filter(s=>s.id.toLowerCase()===stem||tokens.includes(s.id.toLowerCase()));
    // After a merge or split a retired ID's digits can be another scene's number.
    if(tokens.some(token=>/^(?:c|ki)\d+$/.test(token)&&!matches.some(s=>s.id.toLowerCase()===token))){
      return {id:"",reason:"unmatched"};
    }
    const numbers=stem.match(/\d+/g)||[];
    const labeled=[...stem.matchAll(/(?:^|[^a-z0-9])(?:scene|cut|c)[_ -]*(\d+)(?![a-z0-9])/g)].map(m=>m[1]);
    const candidates=labeled.length?labeled:numbers;
    if(!matches.length && candidates.length===1){
      matches=scenes.filter(s=>Number(s.num??s.order)===Number(candidates[0]));
    }
    const id=matches.length===1?matches[0].id:"";
    for(const match of matches)reserved.set(match.id,(reserved.get(match.id)||0)+1);
    return {id,reason:id?"number":matches.length||numbers.length?"unmatched":"name"};
  });
  const free=scenes.filter(s=>!reserved.has(s.id));
  let next=0;
  for(const row of plan){
    if(row.id && reserved.get(row.id)>1){row.id="";row.reason="duplicate";}
    if(row.reason==="name")row.id=free[next++]?.id||"";
  }
  return plan;
}
function importSceneMedia(scene,kind) {
  const projectId=pid,isVideo=kind==="video";
  const title=(cutinBoard?tr("カットイン · ","Cut-ins · "):"")+(isVideo?tr("動画を取り込む","Import video"):tr("静止画を取り込む","Import still"));
  const folder=!scene;
  const panel=openDlg(folder?$(isVideo?"folderClips":"folderStills").textContent:scene.id+" · "+title);
  panel.append(el("p","info",isVideo?tr("H.264 MP4・WebM。音声は原曲を使います。","H.264 MP4 or WebM. The timeline uses the song audio."):tr("PNG・JPEG・WebP","PNG, JPEG or WebP")));
  const paths=folder?field(panel,tr("素材フォルダー（直下のファイル）","Media folder (files directly inside)"),""):
    field(panel,tr("素材のパス（複数は1行ずつ）","Media paths (one per line)"),"","textarea");
  paths.placeholder=folder?"素材":isVideo?"素材/C001.mp4":"素材/C001.png";
  const preview=async()=>{
    const values=paths.value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
    const {files}=folder?await act("projects/media-folder",{pid:projectId,kind,folder:paths.value}):
      await act("projects/media-inspect",{pid:projectId,kind,paths:values});
    if(!paths.isConnected||!$("dialog").open||pid!==projectId)return;
    const p=openDlg(title);
    const plan=folder?folderAssignments(files,boardScenes()):null;
    const reasons={number:tr("番号・ID一致","Number / ID match"),name:tr("名前順","Filename order"),duplicate:tr("対象が重複","Conflicting match"),unmatched:tr("番号を確認","Check number")};
    if(folder)p.append(el("p","info",tr("対応を確認してください。番号・IDを優先し、番号のないファイルは名前順で空きシーンに割り当てました。","Review the assignments. Numbers and IDs take priority; unnumbered files fill remaining scenes in filename order.")));
    const mapping=files.map((file,index)=>{
      const select=field(p,file.name+(plan?" · "+reasons[plan[index].reason]:""),"","select");
      select.append(option("",folder?tr("取り込まない","Skip"):tr("シーンを選ぶ","Choose scene")),...boardScenes().map(s=>option(s.id,s.id+" · "+(s.f.lyric||s.f.section||s.f.shot_ja||""))));
      if(plan)select.value=plan[index].id;
      else if(files.length===1)select.value=scene.id;
      else{
        const tokens=file.name.split(/[^a-z0-9]+/i).map(v=>v.toLowerCase());
        const matches=boardScenes().filter(s=>tokens.includes(s.id.toLowerCase()));
        select.value=matches.length===1?matches[0].id:"";
      }
      p.append(el("small","project-path",file.path+" · "+(file.bytes/1048576).toFixed(2)+" MiB · "+(file.outside?tr("作品内にコピー","Copy into project"):tr("直接参照","Use in place"))));
      return {file,select};
    });
    const fit=isVideo&&!cutinBoard?fitSelector(p):null;
    if(isVideo&&cutinBoard)p.append(el("p","info",tr("動画は元の長さで取り込みます。","Imported clips retain their full length.")));
    const selected=()=>mapping.filter(row=>!folder||row.select.value);
    const summary=el("p","info");p.append(summary);
    const submit=async adopt=>{
      const rows=selected();
      const outside=rows.some(row=>row.file.outside);
      const entries=rows.map(({file,select})=>({path:file.path,id:select.value}));
      if(entries.some(e=>!e.id)||new Set(entries.map(e=>e.id)).size!==entries.length)
        throw Error(tr("各ファイルに別々のシーンを指定してください。","Choose a distinct scene for each file."));
      commit.disabled=true;
      if(choose)choose.disabled=true;
      try{
        const result=await act("projects/media-import",{pid:projectId,kind,entries,fit:fit?.value||"hold",copy_outside:outside,adopt});
        closeDlg();await refresh(true);
        toast(adopt?result.adopted+tr("件の開始画像を採用"," first frames adopted"):result.count+tr("件の候補を追加"," candidates added"));
      }finally{update();}
    };
    const commit=btn("",()=>submit(false),"primary");
    const choose=isVideo?null:btn(tr("登録して採用","Register and adopt"),()=>submit(true),"primary");
    if(choose)choose.title=tr("指定した各シーンの開始画像に採用します。終了画像は変更しません。","Adopt as the first frame of each selected scene. Last frames stay unchanged.");
    const update=()=>{
      const rows=selected(),copies=rows.filter(row=>row.file.outside);
      summary.textContent=rows.length+" / "+files.length+tr(" 件を登録"," files to register")+
        (copies.length?" · "+tr("作品内にコピー ","Copy into project ")+(copies.reduce((n,row)=>n+row.file.bytes,0)/1048576).toFixed(2)+" MiB":"");
      commit.textContent=copies.length?tr("作品外の素材をコピーして登録","Copy outside files and register"):tr("候補に登録","Register candidates");
      commit.disabled=!rows.length;
      if(choose)choose.disabled=!rows.length;
    };
    mapping.forEach(({select})=>select.onchange=update);update();
    actions(p,btn(t("cancel"),closeDlg),commit,...(choose?[choose]:[]));
  };
  actions(panel,btn(folder?tr("フォルダーを選ぶ…","Browse folders…"):tr("ファイルを選ぶ…","Browse files…"),async()=>{
    const result=await act("projects/browse",{pid:projectId,kind:folder?"media-folder":kind,language:en?"en":"ja"});
    const chosen=folder?result.path:result.paths.join("\n");
    if(chosen){paths.value=chosen;await preview();}
  }),btn(tr("登録内容を確認","Review import"),preview));
}
function savedFile(path) {
  const p=openDlg(tr("プロジェクト内に保存しました","Saved in project"));
  const output=el("p","project-path",state.project.folder+"/"+path);p.append(output);
  actions(p,btn(tr("フォルダーで表示","Show in folder"),()=>act("projects/reveal",{relative:path})),btn(t("cancel"),closeDlg));
}
function projectFolder(p,label,value="") {
  const n=field(p,label,value);n.id="projectFolder";n.placeholder="F:\\MV\\My Song";
  actions(p,btn(tr("フォルダーを選ぶ…","Browse folders…"),async()=>{
    const r=await act("projects/browse",{kind:"folder",language:en?"en":"ja"});if(r.path)n.value=r.path;
  }));
  return n;
}
function portableNewProject(extra={},withCreation=null) {
  const p=openDlg(t("new"));
  p.append(el("p","info",tr("このフォルダーにプロジェクトファイルと素材・生成物を保存します。フォルダーごと移動できます。",
    "This folder holds the project file, materials and generated media. Move the whole folder to relocate the project.")));
  const name=field(p,t("name"),extra.name||"");name.id="projectName";
  const folder=projectFolder(p,tr("保存先のプロジェクトフォルダー","Project folder"));
  const create=async()=>{
    const r=await projectAction("create",{...extra,name:name.value,folder:folder.value});
    if(!r)return false;
    closeDlg();await switchTo(r.pid);
    return pid===r.pid;
  };
  actions(p,btn(t("make"),()=>withCreation?withCreation(create):create(),"primary"));name.focus();
}
function portableOpenProject(initial="") {
  if(typeof initial!=="string")initial="";
  const p=openDlg(tr("プロジェクトを開く","Open project"));
  const path=field(p,tr("プロジェクトファイル（.mvproj）","Project file (.mvproj)"),initial);path.id="projectPath";
  actions(p,btn(tr("ファイルを選ぶ…","Browse files…"),async()=>{
    const r=await act("projects/browse",{kind:"project",language:en?"en":"ja"});if(r.path)path.value=r.path;
  }),btn(tr("開く","Open"),()=>openProjectPath(path.value),"primary"));
  if(state.recent?.length){
    p.append(el("h3","",tr("最近使ったプロジェクト","Recent projects")));
    const list=el("div","recent-projects");
    for(const recent of state.recent){
      const b=btn(recent.name,()=>openProjectPath(recent.path));b.title=recent.path;
      b.append(el("small","project-path",recent.path));list.append(b);
    }p.append(list);
  }
}
function drawProjectHome() {
  const home=$("projectHome");home.hidden=!!pid;
  if(pid)return;
  home.replaceChildren();
  const heading=el('div','home-heading'),titles=el('div');
  titles.append(el('h1','',tr('最近使ったプロジェクト','Recent projects')),
    el('p','',tr('作品を選んで、制作を続ける。','Choose a project to continue.')));
  const controls=el('div','actions');
  const open=btn(tr('プロジェクトを開く…','Open project…'),()=>portableOpenProject());open.id='homeOpen';
  const create=btn(tr('＋ 新規プロジェクト','＋ New project'),()=>portableNewProject(),'primary');create.id='homeNew';
  const plan=btn(tr("企画ZIPから…","From planning ZIP…"),()=>startFromBundle(true));
  const images=btn(tr("完成画像セットZIPから…","From image set ZIP…"),()=>startFromBundle(false));
  plan.id="homePlan";images.id="homeImages";
  controls.append(open,plan,images,create);
  heading.append(titles,controls);home.append(heading);
  drawEnvironment(home);
  const grid=el('div','project-grid');grid.id='recentProjects';
  const recent=state.home?.recent||[];
  const duration=s=>Math.floor(s/60)+':'+String(Math.floor(s%60)).padStart(2,'0');
  const picture=(src)=>{
    const box=el('div','home-cover');box.append(el('span','', '▥'));
    if(src){const im=el('img');im.alt='';im.src=src;im.loading='lazy';im.onerror=()=>im.remove();box.append(im);}
    return box;
  };
  for(const r of recent){
    const card=btn('',()=>openProjectPath(r.path),'project-card');
    card.dataset.key=r.key;card.title=r.path;
    const body=el('div','project-card-body');body.append(el('strong','',r.name));
    const details=r.available===false ? tr('作品情報を一時的に読み取れません','Project details temporarily unavailable')
                                      : r.scenes+tr(' シーン · ',' scenes · ')+duration(r.seconds);
    body.append(el('span','info',details));
    const folder=el('span','project-path',r.path.replace(/[/\\][^/\\]+$/,''));body.append(folder);
    card.append(picture(r.cover),body);grid.append(card);
  }
  if(!recent.length){const empty=el('div','home-no-recent');empty.append(el('h2','',tr('まだプロジェクトがありません','No recent projects yet')),
    el('p','',tr('新規作成するか、保存済みの .mvproj を開いてください。',
      'Create a project or open an existing .mvproj file.')));grid.append(empty);}
  home.append(grid);
}
async function openProjectPath(path) {
  const r=await projectAction("open",{path});if(r){closeDlg();await switchTo(r.pid);}
}
async function portableSave() {
  if(!pid)return portableNewProject();
  const r=await projectAction("save");if(r){await refresh(true);toast(tr("プロジェクトを保存しました","Project saved"));}
}
function portableSaveAs() {
  const p=openDlg(tr("名前を付けて保存","Save as"));
  p.append(el("p","info",tr("素材・履歴を含む独立したコピーを、空のフォルダーに作成します。元の作品も残ります。",
    "Create an independent copy with all media and history in an empty folder. The original project is retained.")));
  const name=field(p,t("name"),state.project.name+tr(" コピー"," copy"));name.id="projectName";
  const folder=projectFolder(p,tr("新しいプロジェクトフォルダー","New project folder"));
  actions(p,btn(t("save"),async()=>{
    const r=await projectAction("save-as",{name:name.value,folder:folder.value});
    if(r){closeDlg();await switchTo(r.pid);toast(t("saved"));}
  },"primary"));
}
function projectMaterials() {
  const p=openDlg(tr("資料をプロジェクトへコピー","Copy materials into project"));
  p.append(el("p","info",tr("歌詞・企画書などのファイルを、そのまま inputs フォルダーにコピーします。カット表やSRTの適用には「素材」メニューを使います。",
    "Copy lyrics, plans or other files into inputs. Use Materials to apply cut sheets and SRT timelines.")));
  const path=field(p,tr("元ファイルの絶対パス","Source file absolute path"),"");
  actions(p,btn(tr("コピー","Copy"),async()=>{const r=await act("projects/import-file",{path:path.value});savedFile(r.path);},"primary"));
}
function projectHeader() {
  $("studioExit").textContent=tr("Studioを終了","Exit Studio");
  const p=state.project,readonly=!!p?.readonly;
  $("projectMenuLabel").textContent=tr("プロジェクト","Project");
  const labels={projectNew:t("new"),projectOpen:tr("開く…","Open…"),projectSave:tr("保存 · Ctrl+S","Save · Ctrl+S"),
    projectSaveAs:tr("名前を付けて保存…","Save as…"),projectClose:tr("閉じる","Close"),
    projectFolderShow:tr("フォルダーを開く","Show folder"),projectMaterials:tr("資料をコピー…","Copy materials…"),
    projectRequirements:tr("必要なモデル・機能…","Required models & features…")};
  Object.entries(labels).forEach(([id,label])=>$(id).textContent=label);
  $("projectSave").disabled=!p||readonly;
  $("start").disabled=readonly;
  $("startImages").disabled=readonly;
  for(const id of ["projectSaveAs","projectClose","projectFolderShow","projectRequirements"])$(id).disabled=!p;
  $("projectSaveAs").disabled=!p||readonly;
  $("projectMaterials").disabled=!p||readonly;
  $("generationDiagnostics").textContent=diagnosticName();
  for(const id of ["settings","import","projectAssets"])$(id).disabled=!p||readonly;
  const locked=state.video?.plan?.confirmed;
  $("projectAssets").textContent=locked?tr("原曲・カット表","Song & cut sheet"):tr("原曲・SRT・画像セット","Song, SRT & image bundle");
  for(const id of ["import","export"]){
    if(locked)$(id).disabled=true;
    $(id).title=locked?tr("企画確定済みのため一括連携は終了しました","Plan finalized. Bulk handoff has ended."):"";
  }
  const status=$("projectStatus");status.replaceChildren();status.hidden=!p;
  if(p){
    const label=readonly?tr("読み取り専用（別のStudioで使用中）","Read-only (open in another Studio)"):tr("自動保存","Autosaved");
    status.append(el("span",readonly?"readonly":"",label),el("span","project-path",p.path));
    status.title=p.path+" · "+p.saved_at;
    if(state.missing?.length)status.append(el("span","readonly",tr("不足素材 ","Missing assets: ")+state.missing.length));
    updateVocalViews();
  }
  if(readonly){
    for(const id of ["refs","import","chooseLatest","batch","allrun","stop","settings","projectAssets","projectVideoSettings","clipUpscale","videoExport","export","fileUpscale"])
      if($(id))$(id).disabled=true;
    $("rows").querySelectorAll("button").forEach(b=>{if(!b.classList.contains("thumb")&&!b.classList.contains("scene-jump")&&!b.closest(".candidate-nav"))b.disabled=true;});
  }
}
function setupProjects() {
  window.addEventListener("beforeunload",e=>{
    if(editMode&&manualEdit.draft){e.preventDefault();e.returnValue="";}
  });
  window.addEventListener("click",e=>{
    if(!editMode||!manualEdit.draft)return;
    const b=e.target.closest("#projectNew,#projectOpen,#projectClose,#projectSaveAs,#studioExit,#new");
    if(!b)return;
    e.preventDefault();e.stopImmediatePropagation();
    manualEdit.guard(()=>b.click());
  },true);
  $("generationDiagnostics").onclick=()=>perform(()=>diagnosticsDialog());
  $("projectNew").onclick=()=>portableNewProject();$("projectOpen").onclick=portableOpenProject;
  $("projectSave").onclick=()=>perform(portableSave);$("projectSaveAs").onclick=portableSaveAs;
  $("projectClose").onclick=()=>perform(async()=>{
    timelinePreview?.pause();const r=await projectAction("close");if(r)await switchTo(r.pid);
  });
  $("projectFolderShow").onclick=()=>perform(()=>act("projects/reveal"));
  $("projectMaterials").onclick=projectMaterials;
  $("projectRequirements").onclick=projectRequirementsDialog;
  window.addEventListener("keydown",event=>{
    if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==="s"){
      event.preventDefault();if(!state.project?.readonly)perform(portableSave);
    }
  });
}

function projectRequirementsDialog() {
  const projectId=pid,host=openDlg(tr("必要なモデル・機能","Required models & features")),p=el('div','project-requirements');
  host.append(p);
  p.append(el('p','info',tr(
    'このプロジェクトで生成・再開するときの必要構成です。完成済みの画像・動画の閲覧や再生には、生成モデルは不要です。',
    'Components needed to generate or resume this project. Viewing completed images and videos does not require their generation models.')));
  const controls=el('div','actions'),status=el('p','info'),list=el('div');status.setAttribute('role','status');
  const recheck=btn(tr('設定と環境を再確認','Refresh settings & environment'),()=>load(true));recheck.id='projectRequirementsRefresh';
  controls.append(recheck);p.append(controls,status,list);
  p.append(el('p','environment-note',tr(
    '開いた時点の情報です。モデル・ノード一覧を読むだけで、生成・設定変更は行いません。VRAM容量や生成の成功、素材・プロンプトの準備状況を保証するものではありません。',
    'A snapshot taken when opened. Reads inventories only; no generation or settings changes. Does not verify VRAM, inference success, or media and prompt readiness.')));
  const live=()=>p.isConnected&&pid===projectId&&$('dialog').open;
  const label=s=>s==='review'?tr('構成・再開データを確認','Review configuration / resume data'):environmentLabel(s);
  const titles={image:tr('静止画 · 現在の設定','Still images · current settings'),video:tr('動画 · 現在の設定で新規生成','Video · generate with current settings'),
    resume:tr('保存済み1パス · 第2パスの再開','Saved pass 1 · resume pass 2'),post:tr('超解像・書き出し','Upscaling & export')};
  function draw(report){
    list.replaceChildren();
    list.append(el('p','info',tr('対象：','Scope: ')+report.scene_count+tr(' シーン · 動画の既定モデル LTX ',' scenes · default video model LTX ')+report.default_model));
    for(const server of report.servers.filter(s=>!s.connected)){
      const note=el('details','environment-connection-status');note.append(el('summary','info',server.url+' · '+tr('未接続・導入状況は未確認','Offline / inventory unknown')),
        el('p','info',server.detail||''));list.append(note);
    }
    for(const [group,title] of Object.entries(titles)){
      const section=el('section');section.append(el('h3','',title));
      if(group==='resume')section.append(el('p','info',tr(
        '生成当時の保存ワークフローを確認します。現在のモデルや人物参照設定を変えても、再開に必要な構成は変わりません。',
        'Uses the workflow saved at generation time. Changing the current model or character reference does not change resume requirements.')));
      if(group==='post')section.append(el('p','info',tr('超解像は、実行する場合に選択中のモデルが必要です。','The selected upscaler is needed only when running upscaling.')));
      const rows=report.rows.filter(r=>r.group===group);
      if(!rows.length)section.append(el('p','info',tr('該当なし','None')));
      for(const row of rows){
        const card=el('details','environment-feature');card.dataset.requirement=row.id;card.dataset.group=group;
        const summary=el('summary'),name=el('span','environment-name');
        let suffix='';
        if(group==='video')suffix=tr(' · 1パス〜2パス',' · passes 1–2');
        if(row.method)suffix=' · '+({direct:'T2I',with_reference:tr('参照I2I','Reference I2I'),add_subject:'T2I → I2I',replace_subject:'T2I → I2I'}[row.method]||row.method);
        if(row.purpose)suffix=row.purpose==='upscale'?tr(' · 超解像（任意）',' · upscale (optional)'):tr(' · 音源処理・書き出し',' · audio processing / export');
        name.append(el('strong','',row.label+suffix));
        name.append(el('small','requirement-scenes',tr('使用シーン：','Scenes: ')+(row.scenes.join(', ')||'—')));
        if(row.origins?.some(o=>o.changed))name.append(el('small','requirement-changed',tr('現在のシーン設定と異なる構成を含みます','Includes configurations different from current scene settings')));
        summary.append(name,el('span','environment-status '+row.status,label(row.status)));card.append(summary);
        const body=el('div','environment-server');
        if(row.url)body.append(el('p','',tr('生成先：','Destination: ')+row.url));
        for(const issue of row.issues||[])body.append(el('p','requirement-issue',issue));
        for(const note of row.notes||[])body.append(el('p','info',note));
        if(row.origins?.length){
          const origins=el('ul','requirement-origins');
          for(const o of row.origins){
            const item=el('li','',o.scene+' · #'+o.number+(o.selected?tr(' · 採用1パス',' · adopted pass 1'):'')+
              (o.reference?tr(' · 参照：',' · reference: ')+o.reference:''));item.title=o.job;
            if(o.changed)item.append(el('small','requirement-changed',tr('現在：','Current: ')+o.current+tr('（モデル・機能・参照指定に差あり）',' (model, feature or reference differs)')));
            origins.append(item);
          }body.append(origins);
        }
        const needs=[...row.requirements,...(row.local_requirements||[])];
        const missing=needs.filter(n=>n.status==='missing'),unknown=needs.filter(n=>n.status==='unknown'),present=needs.filter(n=>n.status==='present');
        if(missing.length){body.append(el('p','',tr('不足しているもの','Missing components')));environmentRequirements(body,missing);}
        if(unknown.length){body.append(el('p','',tr('必要構成（導入状況は未確認）','Required components (inventory unknown)')));environmentRequirements(body,unknown);}
        if(present.length){const found=el('details');found.append(el('summary','info',tr('確認できたもの：','Found: ')+present.length));environmentRequirements(found,present);body.append(found);}
        card.append(body);section.append(card);
      }list.append(section);
    }
  }
  async function load(check){
    recheck.disabled=true;
    status.textContent=check?tr('現在の生成先を確認中…（モデルはロードしません）','Checking configured destinations… (no model loading)'):tr('プロジェクトを確認中…','Reading project…');
    try{
      const report=await request('/api/projects/requirements',{pid:projectId,check_environment:check});
      if(!live())return;
      draw(report);
      status.textContent=tr('設定の集計：','Settings snapshot: ')+new Date(report.snapshot_at).toLocaleTimeString(en?'en-US':'ja-JP')+
        (report.checked_at?tr(' · 環境確認済み（未接続の生成先を除く）',' · environment checked (except offline destinations)'):'');
    }catch(error){if(live())status.textContent=error.message;}
    finally{if(live())recheck.disabled=false;}
  }
  // Show dependencies promptly, even if the configured ComfyUI is offline.
  void load(false).then(()=>{if(live())return load(true);});
}

// App exit is independent of closing the selected project.
let studioLifecycle="running";

function studioExitDialog() {
  const p=openDlg(tr("Studioを終了","Exit Studio"));
  p.append(el("p","",tr("保存済みの作業状態を記録して、Studioのサーバーを終了します。",
    "Record the autosaved work state and shut down the Studio server.")),
    el("p","info",tr("すべてのプロジェクトの生成・超解像・書き出しが完了している必要があります。待機中のジョブがある場合は、先に取り消してください。",
    "Rendering, upscaling and exports must be finished in all projects. Cancel any waiting jobs first.")),
    el("p","info",tr("ComfyUIは起動したままです。Studioの他のタブからも操作できなくなります。",
    "ComfyUI stays running. Other Studio tabs will also disconnect.")));
  const options=el("fieldset"), prompt=el("legend","",tr("終了前にVRAMを解放しますか？","Release VRAM before exiting?"));
  options.append(prompt,el("p","info",tr("接続先のComfyUIを確認中…","Checking ComfyUI endpoints…")));
  p.append(options);
  const selected=()=>Array.from(options.querySelectorAll("input:checked"),input=>input.value);
  const skipped=new Set();
  const recheck=btn(tr("接続先を再確認","Check endpoints again"),loadOptions);
  const cancel=btn(tr("戻る","Back"),closeDlg);
  const exit=btn(tr("解放せず終了","Exit without releasing"),()=>shutdown([]));
  const release=el("button","primary",tr("解放して終了","Release and exit"));
  release.type="button";release.onclick=()=>perform(()=>shutdown(selected()));
  release.disabled=true;
  options.onchange=({target})=>{
    if(target.checked)skipped.delete(target.value);else skipped.add(target.value);
    release.disabled=!selected().length;
  };
  actions(p,cancel,exit,release);
  async function loadOptions() {
    try {
      const {endpoints}=await request("/api/app/shutdown-options");
      if(!options.isConnected || studioLifecycle!=="running")return;
      options.replaceChildren(prompt);
      for(const {url,state} of endpoints) {
        if(state==="idle") {
          const label=el("label","checkline"),input=el("input");
          input.type="checkbox";input.value=url;input.checked=!skipped.has(url);
          label.append(input,document.createTextNode(" "+url));options.append(label);
        } else {
          options.append(el("p","info",url+" · "+(state==="busy"?tr("実行中・予約あり","Jobs running or queued"):
            tr("応答を確認できません","Unavailable"))));
        }
      }
      const available=endpoints.some(item=>item.state==="idle");
      release.disabled=!selected().length;release.hidden=!available;
      prompt.textContent=available?tr("終了前にVRAMを解放しますか？","Release VRAM before exiting?"):tr("ComfyUIの接続先","ComfyUI endpoints");
      exit.textContent=available?tr("解放せず終了","Exit without releasing"):tr("Studioを終了する","Shut down Studio");
      if(!available) options.append(el("p","info",tr("いま解放できる接続先はありません。","No idle ComfyUI endpoint is available.")));
      if(endpoints.some(item=>item.state!=="idle"))options.append(recheck);
    } catch(error) {
      if(options.isConnected && studioLifecycle==="running") {
        release.disabled=true;
        options.replaceChildren(prompt,el("p","info",tr("接続先を確認できませんでした。","Could not check endpoints.")+" "+error.message),recheck);
      }
    }
  }
  void loadOptions();
  async function shutdown(urls) {
    studioLifecycle="stopping";version++;
    options.disabled=true;cancel.disabled=true;exit.disabled=true;release.disabled=true;
    const close=$('dialog').querySelector('.dlghead button');close.disabled=true;
    const progress=el("p","info",urls.length?tr("保存してVRAMの解放を確認しています…","Saving and waiting for VRAM release…"):
      tr("保存状態を記録して終了しています…","Recording saved state and shutting down…"));
    p.querySelector('.dlgerror')?.remove();p.append(progress);
    try {
      await act("app/shutdown",{confirm:true,release_urls:urls});
    } catch(error) {
      studioLifecycle="running";progress.remove();options.disabled=false;cancel.disabled=false;close.disabled=false;exit.disabled=false;
      release.disabled=!selected().length;
      const message=error.message||String(error);
      p.append(el("p","dlgerror",/Unknown API|Not found/.test(message)?tr(
        "起動中のStudioには終了機能がまだありません。今回だけ黒いウィンドウのCtrl+Cで終了し、Start.cmdで起動し直してください。",
        "The running Studio does not support shutdown yet. This once, stop it with Ctrl+C in its console and restart with Start.cmd."):message));
      await loadOptions();
      return;
    }
    // Only treat a lost connection as success after the shutdown was acknowledged.
    let stopped=false;
    for(let i=0;i<20;i++) {
      try {
        const r=await fetch("/api/app/status",{cache:"no-store",signal:AbortSignal.timeout(2000)});
        if(!r.ok)break;
      } catch(error) {stopped=error.name!=="TimeoutError";break;}
      await new Promise(resolve=>setTimeout(resolve,300));
    }
    studioLifecycle="stopped";close.disabled=false;closeDlg();
    document.querySelector("header").inert=true;
    const main=document.querySelector("main"),panel=el("section","studio-ended");
    panel.append(el("h2","",stopped?tr("Studioを終了しました","Studio has stopped"):tr("終了要求を受け付けました","Shutdown requested")),
      el("p","",tr("このタブを閉じてください。再開するときはStart.cmdを起動してください。",
      "Close this tab. To reopen Studio, launch Start.cmd.")));
    main.replaceChildren(panel);clearTimeout(noticeTimer);$("notice").textContent="";
  }
}

function setupStudioExit() {
  $("studioExit").onclick=()=>perform(studioExitDialog);
  $("dialog").addEventListener("cancel",event=>{if(studioLifecycle!=="running")event.preventDefault();});
}
