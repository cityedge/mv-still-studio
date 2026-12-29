"use strict";

const manualEdit=(()=>{
  let owner="",selected="",draft=null,trial=null,zoom=1,snap=true,bin=true,scroll=0,saving=false;
  let guideId="",showingRaw=false,savedSelection=null,viewport=null;
  let proposal=null,planTimer,dragging=false,abortDrag=null,hover=null,binDrag=null;
  let binOrigin="",binSearch="",binScroll=0;
  const current=()=>activeLayout(), fps=()=>current().cfg.fps;
  function reset(){
    abortDrag?.();
    observer?.disconnect();
    clearTimeout(planTimer);proposal=hover=binDrag=movingBlock=null;dragging=false;
    binOrigin=binSearch="";binScroll=0;
    owner=pid;draft=trial=savedSelection=viewport=null;selected=guideId="";scroll=0;zoom=1;bin=true;showingRaw=false;
  }
  function remember(){
    const box=$("editScroll");
    viewport=box?{x:box.scrollLeft,y:box.scrollTop,list:$("editList").scrollTop}:null;
  }
  const placement=()=>current()?.cuts.find(p=>p.id===selected);
  const head=()=>Math.min(current().total-1,Math.max(0,Math.round(timelinePreview.position*fps())));
  const time=f=>timelinePreview.format(f/fps());
  const readonly=()=>rawPreview||!!state.project?.readonly;
  const command=(action,body={})=>({pid,edit_revision:current().revision,action,...body});
  const barButton=(id,label,fn,disabled=false,cls="")=>{
    const b=btn(label,fn,cls);b.id=id;b.disabled=disabled;return b;
  };
  const framePct=n=>100*n/current().total+"%";
  function repaint(){
    editSignature="";drawEdit();
  }
  function resetTrial(){
    if(!trial)return;
    trial=null;
    timelinePreview.pause();
    updatePreview();
  }
  function stopTrial(){
    if(trial){resetTrial();renderControls();}
  }
  function cancel(){
    if(saving)return;
    clearTimeout(planTimer);
    timelinePreview.pause();trial=proposal=draft=null;updatePreview();repaint();
  }
  function guard(next){
    if(!draft)return next();
    if(saving||dragging)return;
    stopTrial();
    const panel=openDlg(tr("仮置き中の変更","Pending placement"));
    panel.append(el("p","",tr("仮置きはまだ保存されていません。確定するとMVに反映されます。",
      "The pending placement has not been saved. Apply it to include it in the MV.")));
    actions(panel,btn(tr("編集を続ける","Keep editing"),closeDlg),
      btn(tr("破棄して進む","Discard and continue"),()=>{closeDlg();cancel();return next();},"danger"),
      barButton("finishDraft",tr("確定して進む","Apply and continue"),async()=>{
        closeDlg();if(await commit())return next();
      },!!problem(draft),"primary"));
  }
  function payload(d){
    return {pid:d.pid,edit_revision:d.rev,action:d.duplicate?"duplicate":d.cut?"adjust":"insert",cut:d.duplicate||d.cut,job:d.job,
      start:d.start,end:d.end,offset:d.offset,...(d.targetTrack?{target_track:d.targetTrack}:{})};
  }
  // A tentative placement uses the same read-only composition as Save. Never
  // install a late response after a new gesture, a project switch or Cancel.
  function matches(d,request){
    return draft===d&&editMode&&pid===d.pid&&current()?.revision===d.rev&&
      d.start===request.start&&d.end===request.end&&d.offset===request.offset&&d.targetTrack===request.target_track;
  }
  function showPlan(plan){
    proposal=plan;
    if(!trial)updatePreview();
    drawTracks();
    revealPending();
  }
  function schedulePlan(d,invalid){
    clearTimeout(planTimer);
    proposal=null;
    if(invalid){updatePreview();return;}
    if(saving||dragging)return;
    const request=payload(d);
    planTimer=setTimeout(async()=>{
      try{
        const plan=await V("edit-plan",request);
        if(matches(d,request)&&!saving&&!dragging)showPlan(plan);
      }catch(error){
        if(matches(d,request)&&!saving&&!dragging){
          updatePreview();
          $("editNotice").textContent=error.message;
          $("editNotice").classList.add("warn");
        }
      }
    },55);
  }
  async function save(body,review=true){
    if(saving||readonly())return false;
    saving=true;clearTimeout(planTimer);
    const pending=draft;
    const directInsert=pending?.direct&&body.action==="insert";
    // Preserve the requested transition lengths. A drop may temporarily
    // cover an edge, but must not rewrite its effect to fit the insert.
    if(directInsert)body.shorten=false;
    let newGap;
    let dropNotice="";
    const inspector=pending&&$("editInspector");
    if(inspector)inspector.inert=true;
    try{
      resetTrial();timelinePreview.pause();
      if(review){
        let plan=await V("edit-plan",body);
        if(body.pid!==pid)return false;
        if(pending&&!matches(pending,body))return false;
        // Direct gestures stay at the pointer until the saved layout takes over.
        if(pending&&!pending.direct)showPlan(plan);
        if(!directInsert&&plan.shortened&&!confirm(plan.edge_notes.filter(n=>n.reason==="shortened").map(n=>editBoundary.reason(plan,n)).join("\n")+"\n"+
          tr("切替を一時的に短縮しますか？ キャンセルすると、元の長さが使えるまで効果を保留する案を表示します。",
          "Shorten temporarily? Cancel to review holding the effects until they fit."))){
          body.shorten=false;
          plan=await V("edit-plan",body);
          if(body.pid!==pid)return false;
          if(pending&&!pending.direct)showPlan(plan);
        }
        const holes=["adjust","roll","splice"].includes(body.action)?
          plan.gaps.filter(g=>g.mode==="empty"&&!current().gaps.some(h=>h.id===g.id&&h.mode==="empty")):[];
        const messages=[...plan.warnings];
        if(pending?.direct)newGap=holes[0];
        else messages.push(...holes.map(g=>tr("未配置になる区間 ","New gap ")+g.start+" – "+g.end+" f"));
        if(directInsert)dropNotice=messages.join("\n");
        else if(messages.length&&!confirm(messages.join("\n")+"\n"+tr("この変更を確定しますか？","Apply these changes?")))return false;
        body.warnings=plan.warnings;
        if(body.action==="swap-stage")body.token=plan.token;
      }
      const result=await saveEditChange(body);
      if(!result||body.pid!==pid)return false;
      draft=proposal=null;
      if(result.selected)selected=result.selected;
      await refresh(true);
      if(pending?.direct&&pid===body.pid&&(pending.targetTrack||placement()?.lane!==pending.dragRow?.lane))
        revealBlock($("editCanvas")?.querySelector(".edit-block.chosen"));
      if(newGap&&pid===body.pid)toast(tr("未配置の区間ができました · ","New gap · ")+newGap.start+" – "+newGap.end+" f");
      if(dropNotice&&pid===body.pid)toast(dropNotice);
      return true;
    }finally{
      saving=false;
      if(inspector)inspector.inert=false;
    }
  }
  function problem(d){
    if(d.dropError)return d.dropError;
    if(d.rev!==current().revision)return tr("他の操作で更新されました。仮置きを取り消してください。","Edit changed. Discard the pending placement.");
    if(![d.start,d.end,d.offset].every(Number.isInteger)||d.start<0||d.end>current().total||d.end<=d.start)
      return tr("曲内で1コマ以上選択してください","Select at least one frame within the song");
    if(d.mode!=="image"&&(d.offset<d.low||d.offset+d.end-d.start>d.high))
      return tr("素材の範囲外です。使用開始または長さを調整してください。","Adjust the source in or length to fit the footage.");
    return "";
  }
  async function commit(){
    if(!draft||dragging||problem(draft))return false;
    return save(payload(draft));
  }
  async function finishDirect(anchor){
    const d=draft;
    try{
      const error=problem(d);
      if(error)throw Error(error);
      await commit();
    }finally{
      // A declined sync conversion/upgrade or a rejected save must not leave
      // the user in the numeric editor's Apply/Cancel mode.
      if(draft===d&&d.pid===pid&&editMode){
        cancel();seek(anchor);
      }
    }
  }
  async function audition(){
    if(trial)return stopTrial();
    const d=draft;
    if(!d||problem(d))return;
    const request=payload(d);
    const plan=await V("edit-plan",{...request,audition:true});
    if(!matches(d,request)||saving||dragging)return;
    timelinePreview.pause();
    trial={edit:plan,end:d.end/fps()};
    updatePreview();
    timelinePreview.seek(d.start/fps());
    renderControls();
    await timelinePreview.play();
  }
  function seek(frame){
    stopTrial();timelinePreview.pause();
    frame=Math.min(current().total-1,Math.max(0,frame));
    timelinePreview.seek(frame/fps());
  }
  function reveal(frame){
    const lane=$("editCanvas"),box=$("editScroll");
    if(!lane||!box)return;
    const x=frame/current().total*lane.clientWidth;
    if(x<box.scrollLeft+8||x>box.scrollLeft+box.clientWidth-8)box.scrollLeft=x-box.clientWidth/3;
  }
  function revealPending(){
    revealBlock($("editCanvas")?.querySelector(".edit-block.pending"));
  }
  function revealBlock(block){
    const box=$("editScroll");
    if(!block||!box)return;
    if(block.offsetTop<box.scrollTop)box.scrollTop=Math.max(0,block.offsetTop-40);
    else if(block.offsetTop+block.offsetHeight>box.scrollTop+box.clientHeight)
      box.scrollTop=block.offsetTop+block.offsetHeight-box.clientHeight;
  }
  function select(p,jump=true){
    if(draft)return guard(()=>select(p,jump));
    guideId="";selected=p.id;
    if(jump!==false)seek(jump===true?p.start:jump);
    renderControls();
    for(const row of $("editList").children)row.classList.toggle("selected",row.dataset.cut===selected);
    drawTracks();
    const row=$("editList").querySelector(".selected");
    if(row)row.scrollIntoView({block:"nearest",inline:"nearest"});
  }
  function locate(s,frame){
    if(draft)return guard(()=>locate(s,frame));
    if(s.f?.cutin_ms&&rawPreview)switchMonitor(false);
    const edit=current(),id=s.id||s.scene;
    const guide=edit?.guides.find(g=>g.scene===id);
    const matches=edit?.cuts.filter(p=>p.scene===id)||[];
    const p=matches.find(p=>p.sync)||matches[0];
    if(s.f?.cutin_ms&&!p)return editMaterials(null,id);
    if(!edit)return;
    const at=frame??guide?.start??p?.start??Math.round(s.f.start_ms*fps()/1000);
    if(p){
      select(p,at);
      const block=[...$("editCanvas").querySelectorAll(".edit-block")].find(n=>n.dataset.id===p.id);
      if(block){
        const box=$("editScroll");
        if(block.offsetTop<box.scrollTop||block.offsetTop+block.offsetHeight>box.scrollTop+box.clientHeight)
          box.scrollTop=block.offsetTop-40;
      }
    }else{
      selected="";guideId=id;seek(at);repaint();
    }
  }
  function existing(p){
    return {cut:p.id,job:p.preview_source.job,scene:p.scene,mode:p.preview_source.mode,
      preview_source:p.preview_source,color:p.color,effects:p.effects,skip_global:p.skip_global,preset_override:p.preset_override,
      low:Math.min(p.low,p.offset),high:Math.max(p.high,p.offset+p.end-p.start),
      pid,rev:current().revision,start:p.start,end:p.end,offset:p.offset,
      original:[p.start,p.end]};
  }
  function materialLength(src){
    if(src.use_end!=null)return src.use_end-src.use_start;
    return src.mode==="image"?src.reference[1]-src.reference[0]:src.high;
  }
  async function insert(job,start=head(),drop=false,source=null){
    if(draft)return guard(()=>insert(job,start,drop));
    const req=command("material",{job});
    timelinePreview.pause();
    const anchor=head();
    const src=source||await V("edit-plan",req);
    if(req.pid!==pid||!editMode||readonly()||current()?.revision!==req.edit_revision||draft)return;
    const length=materialLength(src);
    const end=Math.min(current().total,start+length);
    const item=footageEntries().find(x=>x.job===job);
    const preview_source={job,mode:src.mode,url:item?.url,kind:src.mode==="image"?"image":"video",
      handles:src.handles,external:{duration:src.duration,fit:src.fit}};
    draft={...src,preview_source,start,end,offset:src.use_start??0,pid,rev:req.edit_revision,original:[start,start+length],direct:drop};
    // Keep the bin and scroll position intact through a direct drop.
    if(drop){
      renderControls();updateDraft();seek(start);
      await finishDirect(anchor);
    }else{
      repaint();seek(start);
    }
  }
  function reuse(p){
    const start=head(),end=Math.min(current().total,start+p.end-p.start);
    draft={...existing(p),cut:"",duplicate:p.id,start,end,original:[start,end]};
    timelinePreview.pause();repaint();reveal(start);
  }
  function solo(job,fromBin=false){
    stopTrial();
    const item=footageEntries(job)[0];
    if(!item)throw Error(tr("この素材は素材一覧にありません","This source is missing from the footage list"));
    const panel=openDlg(item.scene.id+" · "+item.label+" · "+tr("単独プレビュー","Source preview"));
    if(item.mode==="image"){
      const image=el("img");image.src=mediaURL(item.url);image.style.maxWidth="100%";panel.append(image);
    }else{
      const player=el("div",fromBin?"solo-player":"edit-player");panel.append(player);
      const v=mediaPlayer(player,item.url,fromBin);
      // A bin preview is independent of the selected placement and MV playhead.
      if(fromBin){
        const place=barButton("stageFootage",tr("再生位置に仮置き","Place at playhead"),()=>{
          closeDlg();return insert(job);
        },readonly());
        actions(panel,btn(tr("閉じる","Close"),closeDlg),place);
        return;
      }
      const use=btn(tr("このコマを使用開始にする","Set source in here"),()=>{
        const offset=Math.round(v.currentTime*fps());closeDlg();
        if(!draft)draft=existing(placement());
        resetTrial();draft.offset=offset;repaint();
      });
      if(v&&!readonly()&&!placement()?.locked)actions(panel,use);
    }
    actions(panel,btn(tr("閉じる","Close"),closeDlg));
  }
  function slide(d,start){
    const length=d.end-d.start;
    d.start=Math.max(0,Math.min(current().total-length,start));d.end=d.start+length;
  }
  function trim(d,edge,frame){
    if(edge==="start"){
      const start=Math.min(d.end-1,Math.max(0,frame));
      // A temporary still also needs the trim delta when replaced by a video.
      d.offset+=start-d.start;
      d.start=start;
    }else d.end=Math.max(d.start+1,Math.min(current().total,frame));
  }
  function updateDraft(){
    resetTrial();
    const d=draft,problemText=problem(d),info=$("editNotice");
    if(!d.direct)schedulePlan(d,problemText);
    drawTracks();
    // A wrapping warning would move the lane under the pointer.
    info.classList.toggle("warn",!!problemText&&!d.dropError);
    info.classList.toggle("bad-drop",!!d.dropError);
    const sourceTime=n=>(n<0?"−":"")+time(Math.abs(n));
    const hint=d.targetTrack?tr("自由段 ","Free track ")+d.dragRow.track_number+" · ":
      d.split?tr("離すと別の段へ · ","Release to split tracks · "):
      d.direct?tr("曲 ","Song "):tr("仮置き · 曲 ","Pending · Song ");
    info.textContent=problemText||hint+time(d.start)+" – "+time(d.end)+
      (d.mode==="image"?"":tr("  /  素材 ","  /  Source ")+sourceTime(d.offset)+" – "+sourceTime(d.offset+d.end-d.start));
    if(!d.direct)$("editCommit").disabled=$("editAudition").disabled=!!problemText;
    $("editLength").textContent=(d.end-d.start)+" f";
  }
  function renderControls(){
    const host=$("editInspector");
    if(!host)return;
    const p=placement(),d=draft||(p&&existing(p));
    host.replaceChildren();
    if(!d&&guideId){
      host.append(el("strong","",guideId),el("span","",tr("基準カット · 配置なし","Reference cut · no placement")));
      sourceButtons(host,guideId);return;
    }
    if(!d){
      host.append(el("span","info",tr("素材一覧から配置するか、時間軸のクリップを選択してください。","Add footage or select a clip on the timeline.")));return;
    }
    const busy=readonly()||d.direct||(!draft&&p?.locked),blank=d.mode==="empty";
    const name=el("strong","",d.scene);
    name.title=(d.cut||"")+" · "+d.job;
    host.append(name);
    if(!draft)sourceButtons(host,d.scene);
    if(rawPreview){
      host.append(el("span","",time(p.start)+" – "+time(p.end)+" · "+(blank?tr("未生成","Empty"):modeName(d.mode))));
      return;
    }
    if(!draft){
      const action=(id,text,active=false)=>{
        const b=barButton("edit-"+id,text,()=>save(command(id,{cut:p.id})),readonly()||p.locked&&id!=="lock");
        b.classList.toggle("on",active);host.append(b);
      };
      const synced=current().automatic&&p.sync;
      if(current().automatic)host.append(el("span","",synced?tr("同期","Sync"):tr("自由配置 ","Free ")+p.track_number));
      if(current().automatic&&!p.pinned&&(p.final_only||!blank&&allScenes().some(s=>s.id===p.scene&&s.final))){
        const toggle=barButton("edit-final-only",tr("完成版のみ","Final only"),()=>
          save(command("follow-stage",{cut:p.id,stage:p.final_only?"best":"final"})),busy);
        toggle.title=tr("オンで採用した完成動画を使用。オフで採用した超解像を優先します。","Use the adopted final. Turn off to prefer the adopted upscale.");
        toggle.classList.toggle("on",p.final_only);
        toggle.setAttribute("aria-pressed",String(p.final_only));host.append(toggle);
      }
      if(current().automatic&&p.temporary&&!p.pinned){
        host.append(el("span","info",tr("仮表示 · 完成動画または超解像を採用すると編集できます","Preview only · adopt a final or upscale to edit")));
        if(p.pending&&synced)action("reset-trim",tr("素材の尺に戻す","Reset trim"));
        return;
      }
      if(!blank||p.locked)action("lock",p.locked?tr("ロック解除","Unlock"):
        p.track?tr("段をロック","Lock track"):tr("編集ロック","Lock"),p.locked);
      if(current().automatic&&!blank)action("pin",p.pinned?tr("固定解除","Unpin"):tr("テイク固定","Pin take"),p.pinned);
      if(blank&&p.dormant&&!synced){
        host.append(el("span","info",p.pending||tr("休止中 · 再採用で復帰","Inactive · restored on adoption")));
        host.append(barButton("removeEdit",tr("配置を削除","Remove"),()=>save(command("remove",{cut:p.id})),busy,"danger"));
        return;
      }
      if(synced||!blank)action("hide",p.hidden?(synced?tr("同期に戻す","Restore sync"):p.track?tr("段を表示","Show track"):tr("表示","Show")):
        synced?tr("自動配置から除外","Exclude"):p.track?tr("段を非表示","Hide track"):tr("非表示","Hide"),p.hidden);
      if(p.track&&current().cuts.some(q=>q.track===p.track&&q.id!==p.id))action("new-track",tr("新しい段へ","New track"));
      if(p.pending&&synced)action("reset-trim",tr("素材の尺に戻す","Reset trim"));
    }
    if(!blank){
      function number(key,title,value,apply,disabled=false){
        const label=el("label","",title),n=el("input");
        n.title=title+tr("（フレーム）"," (frames)");n.type="number";n.step="1";n.value=value;n.id="edit-"+key;n.disabled=disabled||busy;
        n.oninput=()=>{
          if(saving)return;
          const value=n.valueAsNumber;
          if(!Number.isSafeInteger(value))return;
          apply(value);
          if(!draft){draft=d;repaintDraft(n.id);}
          for(const k of ["start","end","offset"])if(k!==key)$("edit-"+k).value=d[k];
          updateDraft();
          if(!problem(d))seek(key==="end"?d.end-1:d.start);
        };
        n.onchange=()=>{n.value=d[key];};
        label.append(n);host.append(label);
      }
      number("start",tr("曲上位置 (f)","Move (f)"),d.start,x=>slide(d,x));
      number("end",tr("終了","End"),d.end,x=>trim(d,"end",x));
      number("offset",tr("素材IN","Source in"),d.offset,x=>{d.offset=x;},d.mode==="image");
      const length=el("span","",(d.end-d.start)+" f");length.id="editLength";
      host.append(length);
      if(d.direct)return;
      for(const [edge,ja,eng] of [["start","頭をここへ","Trim in"],["end","末尾をここへ","Trim out"]]){
        host.append(barButton("trim-"+edge,tr(ja,eng),()=>{
          draft=d;trim(d,edge,head()+(edge==="end"?1:0));repaint();
        },busy));
      }
      host.append(btn(tr("単独試写","Solo"),()=>solo(d.job)));
    }
    if(draft){
      host.append(barButton("editAudition",trial?tr("試写終了","Stop test"):tr("仮試写","Test play"),audition),
        barButton("editCancel",tr("取消","Cancel"),cancel),
        barButton("editCommit",tr("確定","Apply"),commit,!!problem(d),"primary"));
    }else if(!busy){
      if(!blank){
        for(const [action,ja,eng] of [["front","前面へ","Front"],["back","背面へ","Back"],["restore","基準に戻す","Reset timing"]])
          if(action==="restore"?current().guides.some(g=>g.scene===p.scene):!current().automatic||!p.sync)
            host.append(barButton("edit-"+action,p.track&&action!=="restore"?
              (action==="front"?tr("段を前面へ","Raise track"):tr("段を背面へ","Lower track")):tr(ja,eng),
              ()=>save(command(action,{cut:p.id}))));
        host.append(barButton("reuseEdit",tr("再利用","Reuse"),()=>reuse(p)));
      }
      host.append(barButton("replaceEdit",blank?tr("素材を選択","Choose footage"):tr("差し替え","Replace"),()=>editMaterials(p)));
      if(!blank&&!(current().automatic&&p.sync))host.append(barButton("removeEdit",tr("配置を削除","Remove"),()=>save(command("remove",{cut:p.id})),false,"danger"));
    }
  }
  // Keep focus and the caret while numeric input enters the draft state.
  function repaintDraft(id){
    const original=$(id);
    repaint();
    const next=$(id);
    next.replaceWith(original);original.focus();
  }
  function snapFrame(frame,delta,bypass,exclude,anchor=head()){
    if(!snap||bypass)return frame;
    const limit=7*current().total/$("editCanvas").clientWidth;
    const points=[anchor,0,current().total];
    for(const p of [...current().guides,...current().cuts])if(!exclude||p.id!==exclude)points.push(p.start,p.end);
    let shift=limit+1;
    for(const x of points)for(const diff of [x-frame,x-frame-delta])
      if(Math.abs(diff)<Math.abs(shift))shift=diff;
    return frame+(Math.abs(shift)<=limit?shift:0);
  }
  // Inspect the exact source frame under the pointer. No server round trip,
  // audio seeking or timeline auto-scroll for every mouse move.
  function inspectFrame(d,frame){
    const rate=fps(),src=d.preview_source;
    const fit=src.timing_fit;
    const length=d.reference?d.reference[1]-d.reference[0]:
      fit?fit.origin[1]-fit.origin[0]:d.original[1]-d.original[0];
    const origin=d.start-d.offset;
    const clip={id:"drag-"+d.job,scene:d.scene,placement:d.cut||"pending",color:d.color,
      effects:d.effects,skip_global:d.skip_global,preset_override:d.preset_override,effect_window:{start:d.start,end:d.end},
      f:{start_ms:Math.round(d.start*1000/rate),end_ms:Math.round(d.end*1000/rate),section:time(frame)},
      preview_source:{...src,timing_fit:{origin:[origin,origin+length],target:[d.start,d.end],fps:rate}}};
    timelinePreview.position=frame/rate;
    timelinePreview.apply({...timelinePreview.latest,cuts:[clip]});
    timelinePreview.display(true,false);timelinePreview.paint();
  }
  function chooseTrack(d,y){
    const canvas=$("editCanvas"),pitch=parseFloat(canvas.style.getPropertyValue("--lane"));
    const lane=Math.floor((y-canvas.getBoundingClientRect().top-40)/pitch);
    if(lane===d.dragRow.lane)return;
    const members=current().cuts.filter(q=>q.lane===lane&&q.track&&!q.sync);
    if(!members.length){
      d.dropError=tr("自由段に移動してください","Drop on a free track");
      return;
    }
    d.dragRow={...d.dragRow,lane,track_number:members[0].track_number};
    d.targetTrack=members[0].track;
    if(members.some(q=>q.locked||q.hidden))
      d.dropError=tr("ロック中の段には移動できません","Track locked");
    else if(members.some(q=>q.start<d.end&&d.start<q.end))
      d.dropError=tr("移動先に別のクリップがあります","Destination occupied");
  }
  function drag(event,p){
    if(event.button!==0||readonly()||saving||abortDrag)return;
    event.preventDefault();
    const edge=event.target.dataset.trim,x=event.clientX,y=event.clientY;
    const box=$("editScroll"),startScroll=box.scrollLeft,scale=current().total/$("editCanvas").clientWidth;
    const previous=draft,initial=draft||existing(p);
    const vertical=!previous&&!edge&&current().automatic&&p.track&&!p.sync;
    const initialTop=box.scrollTop;
    const dragRow={id:p.id,lane:p.lane,sync:p.sync,track_number:p.track_number};
    timelinePreview.pause();
    const anchor=head(),grab=Math.max(0,Math.min(initial.end-initial.start-1,frameAt(x)-initial.start));
    // Keep capture on the scroll container while blocks are replaced. The
    // canvas owns a separate pointer gesture for ruler/waveform scrubbing.
    box.setPointerCapture(event.pointerId);
    let moved=false,lastX=x,lastY=y;
    function move(e){
      if(e.pointerId!==event.pointerId||!editMode||pid!==initial.pid)return;
      lastX=e.clientX;lastY=e.clientY;
      const across=vertical&&!e.shiftKey&&Math.abs(lastY-y+box.scrollTop-initialTop)>=5;
      const horizontal=Math.abs(lastX-x)>=3;
      if(!moved&&!horizontal&&!across)return;
      draft={...initial,direct:!previous,dragRow,originLane:p.lane};
      if(!moved){
        resetTrial();selected=initial.cut||selected;dragging=moved=true;
        clearTimeout(planTimer);proposal=null;
        renderControls();
      }
      const rect=box.getBoundingClientRect();
      if(horizontal){
        if(lastX<rect.left+18)box.scrollLeft-=16;
        if(lastX>rect.right-18)box.scrollLeft+=16;
      }
      if(across){
        if(lastY<rect.top+12)box.scrollTop-=10;
        if(lastY>rect.bottom-12)box.scrollTop+=10;
      }
      const n=Math.round((e.clientX-x+box.scrollLeft-startScroll)*scale);
      if(edge){
        let bound=snapFrame(initial[edge]+n,0,e.altKey,initial.cut,anchor);
        if(initial.mode!=="image"){
          const origin=initial.start-initial.offset;
          bound=edge==="start"?Math.max(bound,origin+initial.low):Math.min(bound,origin+initial.high);
        }
        trim(draft,edge,bound);
      }else if(e.shiftKey&&draft.mode!=="image"){
        draft.offset=Math.max(initial.low,Math.min(initial.high-(initial.end-initial.start),initial.offset-n));
      }else{
        // A vertical move must not snap to a nearby guide or the playhead.
        if(!across||horizontal&&n!==0)
          slide(draft,snapFrame(initial.start+n,initial.end-initial.start,e.altKey,initial.cut,anchor));
        if(across)chooseTrack(draft,lastY);
      }
      for(const k of ["start","end","offset"])$("edit-"+k).value=draft[k];
      updateDraft();
      if(!problem(draft))inspectFrame(draft,edge==="end"?draft.end-1:edge==="start"?draft.start:draft.start+grab);
    }
    function finish(e){
      if(e.pointerId!==event.pointerId)return;
      if(moved&&e.type==="pointerup"&&(lastX!==e.clientX||lastY!==e.clientY))move(e);
      if(box.hasPointerCapture(event.pointerId))box.releasePointerCapture(event.pointerId);
      window.removeEventListener("pointermove",move);
      window.removeEventListener("pointerup",finish);
      window.removeEventListener("pointercancel",finish);
      window.removeEventListener("blur",abort);
      dragging=false;abortDrag=null;
      if(!editMode||pid!==initial.pid)return;
      if(e.type==="pointercancel"||draft?.dropError||(moved&&!draft.targetTrack&&
          draft.start===initial.start&&draft.end===initial.end&&draft.offset===initial.offset)){
        if(e.type==="pointerup"&&draft?.dropError)toast(draft.dropError);
        draft=previous;proposal=null;updatePreview();seek(anchor);repaint();return;
      }
      if(!moved){
        if(!previous)select(p,frameAt(e.clientX));
        else seek(frameAt(e.clientX));
        return;
      }
      if(previous){
        timelinePreview.seek(timelinePreview.position,false);
        repaint();
      }else perform(()=>finishDirect(anchor));
    }
    function abort(){finish({pointerId:event.pointerId,type:"pointercancel"});}
    abortDrag=abort;
    window.addEventListener("pointermove",move);
    window.addEventListener("pointerup",finish);
    window.addEventListener("pointercancel",finish);
    window.addEventListener("blur",abort);
  }
  function frameAt(x){
    const r=$("editCanvas").getBoundingClientRect();
    return Math.max(0,Math.min(current().total-1,Math.floor((x-r.left)*current().total/r.width)));
  }
  let observer;
  // Keep one drop target below the sync group even before the first insert.
  // This placeholder is presentation only, never a placement in the project.
  function syncRows(edit){
    if(rawPreview)return 1;
    return Math.max(edit.automatic?1:0,...edit.cuts.filter(p=>p.sync&&p.lane!=null).map(p=>p.lane+1));
  }
  function freeDestination(edit,start,end){
    const base=syncRows(edit);
    const free=edit.cuts.filter(p=>!p.sync);
    const hits=p=>p.start<end&&start<p.end;
    if(!edit.automatic){
      const covered=free.filter(p=>p.lane!=null&&hits(p));
      return {lane:Math.max(base,...covered.map(p=>p.lane+1))};
    }
    // Match edit_ops._free_tracks. Only the frontmost free track can accept
    // a new insert without covering it with another track.
    const highest=Math.max(0,...free.map(p=>p.track_number||0));
    const front=free.filter(p=>p.track_number===highest);
    if(front.length&&front.every(p=>p.lane!=null&&!p.locked&&!hits(p)))
      return {lane:front[0].lane,track_number:highest};
    return {lane:Math.max(base,edit.lanes),track_number:highest+1};
  }
  function placementRows(edit){
    const items=edit.cuts.filter(p=>p.lane!=null);
    const base=syncRows(edit);
    const lanes=Math.max(edit.lanes,base+(readonly()?0:1),1);
    if(!draft)return {items,base,lanes};
    if(proposal){
      const target=items.find(p=>p.id===proposal.selected);
      return {items:items.filter(p=>p!==target),target,base,lanes};
    }
    const original=items.find(p=>p.id===draft.cut);
    const rest=items.filter(p=>p!==original);
    // Only horizontal gestures can split a row. A specific drop must fit.
    const target=(dragging&&draft.dragRow)||original||freeDestination(edit,draft.start,draft.end);
    draft.split=!!(dragging&&!draft.targetTrack&&!draft.dropError&&!target.sync&&rest.some(p=>
      p.lane===target.lane&&p.start<draft.end&&draft.start<p.end));
    return {items:rest,target,base,lanes:Math.max(lanes,target.lane+1)};
  }
  let movingBlock=null;
  function drawTracks(){
    const canvas=$("editCanvas");
    if(!canvas)return;
    const edit=proposal||current(),count=edit.total;
    const rows=placementRows(edit),lanes=Math.max(1,rows.lanes);
    // Fit a main and an insert at normal height. Extra rows scroll, never
    // shrink existing ones. Changing the height slider still resizes both.
    const pitch=Math.max(36,Math.min(58,Math.floor(($("editScroll").clientHeight-93)/2)));
    // A 50-shot MV should not reload every other thumbnail and waveform
    // for each pointer event. Only the dragged block and its extent change.
    if(dragging&&movingBlock?.canvas===canvas&&movingBlock.pitch===pitch&&
        movingBlock.lanes===lanes&&movingBlock.lane===rows.target?.lane){
      const {node,extent}=movingBlock;
      node.style.left=framePct(draft.start);
      node.style.width=framePct(draft.end-draft.start);
      node.classList.toggle("split",draft.split);
      node.classList.toggle("bad-drop",!!draft.dropError);
      node.dataset.error=draft.dropError||"";
      if(extent){
        const origin=draft.start-draft.offset;
        const a=Math.max(0,origin+draft.low),b=Math.min(count,origin+draft.high);
        extent.style.left=framePct(a);extent.style.width=framePct(Math.max(0,b-a));
      }
      return;
    }
    movingBlock=null;
    canvas.style.setProperty("--lane",pitch+"px");
    canvas.replaceChildren();
    canvas.style.width=Math.max(1,Math.round(edit.duration*54*zoom))+"px";
    const px=canvas.clientWidth||1000;
    const interval=[1,2,5,10,15,30,60,120,300].find(t=>t*px/edit.duration>68)||600;
    function span(cls,a,b,y,label){
      const node=el("div","lane-item "+cls,label);
      node.style.left=framePct(Math.max(0,a));node.style.top=y+"px";
      node.style.width=framePct(Math.max(0,Math.min(count,b)-Math.max(0,a)));
      canvas.append(node);return node;
    }
    for(let i=0;i<edit.duration;i+=interval)
      span("edit-tick",i*fps(),(i+interval)*fps(),0,Math.floor(i/60)+":"+String(i%60).padStart(2,"0"));
    for(const g of edit.guides){
      const guide=span("edit-guide",g.start,g.end,19,g.scene+" "+g.lyric);
      guide.title=g.scene+" "+g.lyric;
      guide.classList.toggle("chosen",g.scene===(placement()?.scene||guideId));
      guide.dataset.scene=g.scene;
      guide.tabIndex=0;guide.setAttribute("role","button");
      guide.onclick=e=>{e.stopPropagation();locate(g,frameAt(e.clientX));};
      guide.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();locate(g,g.start);}};
    }
    const items=rows.items;
    if(!rawPreview&&lanes>rows.base){
      const band=span("free-band",0,count,40+rows.base*pitch);
      band.style.height=(lanes-rows.base)*pitch+"px";
      if(!readonly()&&!items.some(p=>!p.sync)&&(!rows.target||rows.target.sync))
        band.append(el("span","",tr("自由配置 · 素材をここにドロップ","Free track · Drop footage here")));
    }
    for(const p of edit.playback)if(p.preview_source.mode==="empty"&&(rawPreview||rows.base))
      span("edit-hole",p.start,p.end,40,tr("空き","Empty"));
    const visible=new Map();
    for(const run of edit.playback){
      if(!visible.has(run.placement))visible.set(run.placement,[]);
      visible.get(run.placement).push(run);
    }
    function block(p,y,ghost=false){
      const active=draft?ghost:p.id===selected;
      const front=ghost||visible.has(p.id);
      const node=span("edit-block"+(front?" front":"")+(active?" chosen":"")+(ghost?" pending":""),p.start,p.end,y);
      node.dataset.id=p.id||"pending";
      const group=rawPreview?"":p.sync?(edit.automatic?tr("同期","Sync"):tr("本編","Main")):
        tr("自由","Free")+(p.track_number||"");
      if(group)node.classList.add(p.sync?"synced":"free");
      node.title=(group?group+" · ":"")+p.scene+"  "+time(p.start)+" – "+time(p.end)+"  ·  "+(p.end-p.start)+" f";
      const src=p.preview_source||edit.cuts.find(q=>q.id===p.cut)?.preview_source;
      if(src?.url){
        const img=el("img","edit-block-thumb");
        img.alt="";img.loading="lazy";img.draggable=false;
        img.src=mediaURL(src.kind==="image"?src.url.replace("/img/","/thumb/"):
          "/thumb/"+(src.mode==="upscale"?"upscaled":"videos")+"/"+src.job+".jpg");
        img.onerror=()=>img.remove();
        node.append(img);
        // A long, shallow crop can hide the subject, particularly in vertical videos.
        if((p.end-p.start)*px/count>=128){
          const still=img.cloneNode();
          still.className="edit-block-still";still.onerror=()=>still.remove();
          node.append(still);
        }
      }
      const badge=[Object.keys(p.effects||{}).length&&"FX",src?.mode&&modeName(src.mode),p.pinned&&tr("固定","Pinned"),p.locked&&tr("ロック","Locked"),
        p.provisional?tr("未採用","Unpicked"):p.temporary&&tr("仮","Temp"),(p.pending||p.missing)&&tr("要確認","Check")].filter(Boolean).join(" · ");
      node.title+=" · "+badge;
      node.append(el("span","",(group?group+" ":"")+p.scene+(front?"":" ▾")+"  "+badge));
      if(!ghost||proposal){
        // Shade only the frames hidden by a higher placement, including free cut-ins.
        let from=p.start;
        const cover=to=>{
          if(to<=from)return;
          const part=el("div","edit-covered");
          part.style.left=(from-p.start)*100/(p.end-p.start)+"%";
          part.style.width=(to-from)*100/(p.end-p.start)+"%";
          node.append(part);
        };
        for(const run of visible.get(p.id)||[]){
          if(run.fill)continue;
          cover(Math.min(run.start,p.end));from=Math.max(from,run.end);
        }
        cover(p.end);
      }
      if(!ghost&&p.sync)for(const s of edit.overlaps){
        if(s.cut!==p.id||!s.choices.includes(p.id))continue;
        const strip=el("div","priority-mark"+(s.visible===p.id?"":" covered"));
        strip.style.left=(s.start-p.start)*100/(p.end-p.start)+"%";
        strip.style.width=(s.end-s.start)*100/(p.end-p.start)+"%";
        node.append(strip);
      }
      if(!readonly()&&!p.locked&&!(current().automatic&&p.temporary)&&(!draft||ghost)){
        for(const edge of ["start","end"]){
          const grip=el("i");grip.dataset.trim=edge;
          grip.title=edge==="start"?tr("頭をトリム","Trim start"):tr("末尾をトリム","Trim end");
          node.append(grip);
        }
        node.onpointerdown=e=>drag(e,p);
      }else if(!draft)node.onclick=e=>select(p,frameAt(e.clientX));
      else node.onclick=e=>seek(frameAt(e.clientX));
      return node;
    }
    for(const p of items){
      const lane=p.lane;
      if(!draft&&!rawPreview&&p.id===selected&&p.preview_source.kind==="video"){
        const origin=p.start-p.offset;
        span("edit-extent",origin+p.low,origin+p.high,40+lane*pitch);
      }
      block(p,40+lane*pitch);
    }
    const y=40+pitch*lanes;
    if(draft&&rows.target){
      const d=draft;
      const at=40+rows.target.lane*pitch;
      span("edit-extent original",d.original[0],d.original[1],40+(d.originLane??rows.target.lane)*pitch);
      const extent=d.mode!=="image"&&span("edit-extent",d.start-d.offset+d.low,d.start-d.offset+d.high,at);
      const node=block({...rows.target,...d},at,true);
      node.classList.toggle("split",!!d.split);
      node.classList.toggle("bad-drop",!!d.dropError);
      node.dataset.error=d.dropError||"";
      if(dragging)movingBlock={canvas,pitch,lanes,lane:rows.target.lane,node,extent};
    }
    if(!rawPreview){
      editBoundary.track(canvas,edit,y);
      if(draft)for(const b of canvas.querySelectorAll("button"))b.disabled=true;
    }
    let height=y+(rawPreview?0:23);
    if(edit.audioKey&&!edit.audioMissing){
      const wave=span("edit-wave",0,count,height,"");wave.id="editWave";
      timelinePreview.paintWaveform();height+=30;
    }
    canvas.style.height=height+"px";
    const line=el("div","edit-playhead");line.id="editCursor";
    line.style.left=framePct(Math.min(count,timelinePreview.position*fps()));
    canvas.append(line);
  }
  function drawDrop(){
    const canvas=$("editCanvas"),src=binDrag?.src;
    if(!hover||!src||!canvas||binDrag.rev!==current()?.revision)return;
    const start=hover.at,end=Math.min(current().total,start+materialLength(src));
    const {lane}=freeDestination(current(),start,end);
    const pitch=parseFloat(canvas.style.getPropertyValue("--lane"));
    const y=40+lane*pitch;
    const hint=hover.hint??=el("div","lane-item drop-hint");
    const extra=lane>=Math.max(current().lanes,syncRows(current())+1);
    hint.classList.toggle("extra",extra);
    hint.textContent=src.scene+" · "+time(start);
    Object.assign(hint.style,{left:framePct(start),width:framePct(end-start),top:(extra?y-5:y)+"px"});
    if(!hint.isConnected)canvas.append(hint);
  }
  function endHover(){
    const previous=hover;hover=null;
    previous?.hint?.remove();
    if(previous&&previous.pid===pid&&editMode&&!draft)timelinePreview.seek(previous.time,false);
  }
  function footBin(){
    const list=el("div","foot-bin");
    const filter=el("input");filter.type="search";filter.placeholder=tr("素材を検索","Search footage");
    const entries=el("div","foot-items");
    const origin=el("select");
    origin.setAttribute("aria-label",tr("素材の種類","Source"));
    origin.append(option("all",tr("すべて","All")),option("main",tr("本編","Main")),option("extra",tr("カットイン","Cut-ins")));
    origin.value=binOrigin||(cutinBoard?"extra":"all");
    filter.value=binSearch;
    const search=el("div","bin-search");search.append(origin,filter);
    list.append(search,el("span","bin-help",tr("クリックで試写 · ドラッグで配置","Click to preview · Drag to place")),entries);
    for(const item of footageEntries()){
      const b=btn("",()=>solo(item.job,true),"foot-source");
      const label=item.scene.id+" · "+item.label+" · …"+item.job.slice(-5);
      const caption=item.scene.f.lyric||item.scene.f.shot_ja||"";
      b.title=label+"  "+caption;
      b.dataset.origin=item.scene.f.cutin_ms?"extra":"main";
      const img=el("img");img.loading="lazy";img.draggable=false;img.alt="";
      img.src=mediaURL(item.mode==="image"?item.url.replace("/img/","/thumb/"):
        "/thumb/"+(item.mode==="upscale"?"upscaled":"videos")+"/"+item.job+".jpg");
      const info=el("span");
      info.append(el("strong","",item.scene.id+" "+caption),el("small","",item.label));
      b.append(img,info);
      b.draggable=true;b.ondragstart=e=>{
        e.dataTransfer.setData("application/x-studio-take",item.job);e.dataTransfer.effectAllowed="copy";
        const req=binDrag={rev:current().revision};
        V("edit-plan",command("material",{job:item.job})).then(src=>{
          if(binDrag===req){req.src=src;drawDrop();}
        },()=>{}); // Drop retries and reports a missing source normally.
      };
      b.ondragend=()=>{binDrag=null;endHover();};
      entries.append(b);
    }
    origin.onchange=filter.oninput=()=>{
      binOrigin=origin.value;binSearch=filter.value;
      for(const b of entries.children)b.hidden=(origin.value!=="all"&&origin.value!==b.dataset.origin)||
        !b.title.toLowerCase().includes(filter.value.trim().toLowerCase());
    };
    filter.oninput();
    entries.onscroll=()=>{if(entries.isConnected)binScroll=entries.scrollTop;};
    return list;
  }
  function mount(panel,bar,rows){
    if(owner!==pid)reset();
    if(rawPreview!==showingRaw){
      if(rawPreview){
        savedSelection={selected,guideId};
        selected=current().guides.find(g=>g.start<=head()&&head()<g.end)?.scene||"";
        guideId="";
      }else if(savedSelection)({selected,guideId}=savedSelection);
      showingRaw=rawPreview;
    }
    const edit=current(),locked=readonly();
    if(!edit.guides.some(g=>g.scene===guideId))guideId="";
    if(!placement()&&!guideId)selected=edit.cuts.find(p=>p.preview_source.job)?.id||edit.cuts[0]?.id||"";
    const tools=el("div","edit-tools"),box=el("div","edit-scroll"),canvas=el("div","edit-canvas");
    const host=el("div","edit-inspector"),bottom=el("div","edit-bottom");
    host.id="editInspector";box.id="editScroll";canvas.id="editCanvas";
    box.tabIndex=0;box.setAttribute("aria-label",tr("MVタイムライン","MV timeline"));
    box.append(canvas);box.onscroll=()=>{if(editMode&&box.isConnected)scroll=box.scrollLeft;};
    box.onkeydown=e=>{
      if(e.target!==box||!["ArrowLeft","ArrowRight"].includes(e.key))return;
      e.preventDefault();seek(head()+(e.key==="ArrowLeft"?-1:1));
    };
    // Scrub on the ruler or waveform. Placement drags and guide selection remain separate.
    canvas.onpointerdown=e=>{
      if(e.button!==0||e.target.closest(".edit-block,.edit-guide,button"))return;
      e.preventDefault();box.focus({preventScroll:true});
      canvas.setPointerCapture(e.pointerId);
      seek(frameAt(e.clientX));
    };
    canvas.onpointermove=e=>{
      if(canvas.hasPointerCapture(e.pointerId)&&frameAt(e.clientX)!==head())seek(frameAt(e.clientX));
    };
    if(!locked&&!draft){
      canvas.ondragleave=e=>{
        if(!canvas.contains(e.relatedTarget))endHover();
      };
      canvas.ondragover=e=>{
        if(!e.dataTransfer.types.includes("application/x-studio-take"))return;
        e.preventDefault();e.dataTransfer.dropEffect="copy";
        const bounds=box.getBoundingClientRect();
        if(e.clientX<bounds.left+18)box.scrollLeft-=16;
        if(e.clientX>bounds.right-18)box.scrollLeft+=16;
        if(!hover){
          timelinePreview.pause();
          hover={pid,time:timelinePreview.position,anchor:head()};
        }
        const at=Math.min(edit.total-1,snapFrame(frameAt(e.clientX),0,e.altKey,"",hover.anchor));
        hover.at=at;drawDrop();
        if(at!==head())timelinePreview.seek(at/fps(),false);
      };
      canvas.ondrop=e=>{
        const id=e.dataTransfer.getData("application/x-studio-take");if(!id)return;
        e.preventDefault();
        const at=Math.min(edit.total-1,snapFrame(frameAt(e.clientX),0,e.altKey,"",hover?.anchor));
        const source=binDrag?.rev===current().revision&&binDrag.src?.job===id?binDrag.src:null;
        hover?.hint?.remove();hover=binDrag=null;
        perform(()=>insert(id,at,true,source));
      };
    }
    const notice=el("span","edit-notice",tr("ドラッグで移動 · 両端でトリム · Shiftでスリップ · Altで吸着解除",
      "Drag to move · trim edges · Shift slips · Alt disables snap"));
    notice.id="editNotice";
    if(rawPreview)notice.textContent=tr("生成素材 · 読み取り専用","Generated footage · read only");
    // The title line never moves when the track area grows or shrinks.
    const height=$("trackHeight");
    height.previousElementSibling.textContent=tr("トラック高","Track height");
    if(!height.oninput){
      height.value=localStorage.getItem("studio:trackHeight")||"26";
      height.oninput=()=>$("editWorkspace").style.setProperty("--track-height",height.value+"vh");
      height.onchange=()=>localStorage.setItem("studio:trackHeight",height.value);
      height.oninput();
    }
    const history=(action)=>()=>save(command(action),false);
    function scale(factor){
      const frame=head();
      const fit=box.clientWidth/(edit.duration*54);
      zoom=factor?Math.min(Math.max(64,fit*4),Math.max(fit,Math.max(zoom,fit)*factor)):0;
      drawTracks();box.scrollLeft=frame/edit.total*canvas.clientWidth-box.clientWidth/2;
    }
    const toggleSnap=btn(tr("吸着","Snap"),()=>{snap=!snap;toggleSnap.classList.toggle("on",snap);toggleSnap.setAttribute("aria-pressed",snap);});
    toggleSnap.classList.toggle("on",snap);toggleSnap.setAttribute("aria-pressed",snap);
    tools.append(btn("◀ 1f",()=>seek(head()-1)),btn("1f ▶",()=>seek(head()+1)));
    if(!rawPreview)tools.append(barButton("editUndo",tr("↶ 戻す","↶ Undo"),history("undo"),locked||!!draft||!edit.undo),
      barButton("editRedo",tr("↷ やり直す","↷ Redo"),history("redo"),locked||!!draft||!edit.redo),
      barButton("clearEditHistory",tr("履歴消去","Clear history"),()=>{if(confirm(tr(
        "元に戻す・やり直す履歴をすべて消します。履歴だけで使う素材は削除保護が外れます。素材自体は残ります。",
        "Clear all undo and redo history? Footage referenced only by history loses deletion protection. Files are kept.")))
        return save(command("clear-history",{confirm:true}),false);},locked||!!draft||!(edit.undo||edit.redo)),
      ...(edit.automatic?[]:[barButton("editFill",tr("空きに補充","Fill empty"),history("fill"),locked||!!draft)]),
      toggleSnap,barButton("editEdges",tr("境界一覧","Boundaries"),()=>editBoundary.list(edit),!!draft||
        !(edit.switches.length||edit.gaps.length||edit.overlaps.length||edit.edge_notes.length)));
    if(!rawPreview&&edit.automatic){
      const count=layout=>new Set(layout.cuts.filter(p=>p.track&&!p.hidden&&!p.locked).map(p=>p.track)).size;
      const before=count(edit);
      const compact=barButton("editCompact",tr("自由段を詰める","Compact free tracks"),async()=>{
        if(draft||!await save(command("compact-tracks"))||!current())return;
        const removed=before-count(current());
        toast(removed>0?tr("自由段を "+removed+" 段減らしました","Removed "+removed+" free track(s)"):
          tr("優先順を保って詰められる段はありません","No tracks can be combined without changing priority"));
        revealBlock($("editCanvas")?.querySelector(".edit-block.chosen"));
      },locked||!!draft||before<2);
      compact.title=tr("重なり順を維持して自由段を整理します。ロック中・非表示の段は越えません。",
        "Keep stacking order. Locked and hidden tracks stay separate.");
      tools.append(compact);
    }
    tools.append(notice,btn("−",()=>scale(Math.SQRT1_2)),btn(tr("全曲","Fit"),()=>scale(0)),btn("＋",()=>scale(Math.SQRT2)));
    if(edit.overlaps.length)tools.insertBefore(barButton("editOverlaps",tr("重なり ","Overlaps ")+edit.overlaps.length,
      ()=>editBoundary.nearest(edit,head()),!!draft),notice);
    const binVisible=bin&&(!draft||draft.direct)&&!locked;
    if(!locked){
      const toggle=barButton("editBin",tr("素材パネル","Media bin"),()=>{bin=!bin;repaint();},!!draft);
      toggle.setAttribute("aria-pressed",String(binVisible));
      bar.insertBefore(toggle,bar.children[2]);
    }
    if(draft){
      for(const b of [...bar.querySelectorAll("#arrangeEdit,#editMaterials,#swapStage,#editLatest,#globalColor,#globalColorEnabled"),...rows.querySelectorAll("button")])b.disabled=true;
    }
    if(binVisible)bottom.append(footBin());
    bottom.append(rows);
    const details=el("div","edit-details");
    details.append(host,bottom);
    const listTop=viewport?.list??$("editList")?.scrollTop??0;
    const vertical=viewport?.y??$("editScroll")?.scrollTop??0;
    scroll=viewport?.x??$("editScroll")?.scrollLeft??scroll;
    panel.replaceChildren(bar,details,tools,box);
    renderControls();
    if(draft)updateDraft();else drawTracks();
    observer?.disconnect();
    // ResizeObserver also fires upon subscription. Replacing the freshly
    // mounted blocks again can lose a second click or detach a drag target.
    let width=box.clientWidth,panelHeight=box.clientHeight;
    observer=new ResizeObserver(()=>{
      if(!box.isConnected||!editMode||!current()||(width===box.clientWidth&&panelHeight===box.clientHeight))return;
      width=box.clientWidth;panelHeight=box.clientHeight;
      drawTracks();
    });
    observer.observe(box);
    box.scrollLeft=scroll;box.scrollTop=vertical;
    if(draft)revealPending();
    const entries=bottom.querySelector(".foot-items");
    if(entries)entries.scrollTop=binScroll;
    rows.scrollTop=listTop;viewport=null;
    rows.querySelectorAll(".edit-row").forEach(row=>row.classList.toggle("selected",row.dataset.cut===selected));
  }
  function cursor(seconds,follow=false){
    if(!editMode||!current())return;
    const line=$("editCursor");
    if(line){
      const frame=Math.min(current().total,seconds*fps());
      line.style.left=framePct(frame);
      if(follow)reveal(frame);
    }
  }
  function tick(time){
    if(trial&&time>=trial.end){
      resetTrial();renderControls();return true;
    }
    return false;
  }
  function replacement(target,job){
    return save(command("replace",{cut:target.id,job}));
  }
  window.addEventListener("keydown",e=>{
    if(!editMode||!current()||readonly()||$("dialog").open||timelinePreview?.expanded||e.defaultPrevented)return;
    if(e.key==="Escape"&&abortDrag){e.preventDefault();abortDrag();return;}
    if(e.target.closest?.("input,textarea,select,[contenteditable=true]"))return;
    if(e.key==="Escape"&&draft){e.preventDefault();cancel();return;}
    if(draft||!(e.ctrlKey||e.metaKey)||e.altKey)return;
    const key=e.key.toLowerCase();
    if(key==="z"||key==="y"){
      e.preventDefault();
      $(key==="y"||e.shiftKey?"editRedo":"editUndo")?.click();
    }
  });
  return {mount,reset,remember,locate,guard,select,insert,replacement,cursor,tick,stopTrial,save,seek,
    get dragging(){return dragging;},
    get draft(){return draft;},get trial(){return trial?.edit;},
    get proposal(){return draft&&editMode&&!rawPreview&&current()?.revision===draft.rev?proposal:null;}};
})();
