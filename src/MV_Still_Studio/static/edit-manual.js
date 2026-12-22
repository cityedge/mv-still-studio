"use strict";

// Playback is resolved on the server. These local intervals are only drag feedback.
function editConflicts(cuts,exclude){
  const spans=cuts.filter(p=>p.id!==exclude&&p.preview_source.job).sort((a,b)=>a.start-b.start);
  const result=[];
  for(let i=0;i<spans.length;i++){
    for(let j=i+1;j<spans.length&&spans[j].start<spans[i].end;j++){
      const a=spans[j].start,b=Math.min(spans[i].end,spans[j].end);
      if(a<b)result.push([a,b]);
    }
  }
  return result;
}

const manualEdit=(()=>{
  let owner="",selected="",draft=null,trial=null,zoom=1,snap=true,bin=false,scroll=0,saving=false;
  const current=()=>state.edit, fps=()=>current().cfg.fps;
  const placement=()=>current()?.cuts.find(p=>p.id===selected);
  const head=()=>Math.min(current().total-1,Math.max(0,Math.round(timelinePreview.position*fps())));
  const time=f=>timelinePreview.format(f/fps());
  const readonly=()=>!!state.project?.readonly;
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
    resetTrial();draft=null;repaint();
  }
  function guard(next){
    if(!draft)return next();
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
      start:d.start,end:d.end,offset:d.offset};
  }
  async function save(body,review=true){
    if(saving||readonly())return false;
    saving=true;
    try{
      resetTrial();timelinePreview.pause();
      if(review){
        let plan=await V("edit-plan",body);
        if(body.pid!==pid)return false;
        if(plan.shortened&&!confirm(tr("短くなった区間に合わせて切替を短縮しますか？ キャンセルで該当する効果を解除する案に変更します。",
          "Shorten transitions to fit? Cancel to review removing them instead."))){
          body.shorten=false;
          plan=await V("edit-plan",body);
          if(body.pid!==pid)return false;
        }
        if(plan.warnings.length&&!confirm(plan.warnings.join("\n")+"\n"+tr("この変更を確定しますか？","Apply these changes?")))return false;
        body.warnings=plan.warnings;
        if(body.action==="swap-stage")body.token=plan.token;
      }
      const result=await V("edit-save",body);
      if(body.pid!==pid)return false;
      draft=null;
      if(result.selected)selected=result.selected;
      await refresh(true);
      return true;
    }finally{saving=false;}
  }
  function problem(d){
    if(d.rev!==current().revision)return tr("他の操作で更新されました。仮置きを取り消してください。","Edit changed. Discard the pending placement.");
    if(![d.start,d.end,d.offset].every(Number.isInteger)||d.start<0||d.end>current().total||d.end<=d.start)
      return tr("曲内で1コマ以上選択してください","Select at least one frame within the song");
    const conflict=d.blocks.find(([a,b])=>a<d.end&&b>d.start);
    if(conflict)return tr("3本が重なります。移動またはトリムしてください ","Three clips overlap. Move or trim ")+time(conflict[0])+" – "+time(conflict[1]);
    if(d.mode!=="image"&&(d.offset<d.low||d.offset+d.end-d.start>d.high))
      return tr("素材の範囲外です。使用開始または長さを調整してください。","Adjust the source in or length to fit the footage.");
    return "";
  }
  async function commit(){
    if(!draft||problem(draft))return false;
    return save(payload(draft));
  }
  async function audition(){
    if(trial)return stopTrial();
    const d=draft;
    if(!d||problem(d))return;
    const request=payload(d);
    const plan=await V("edit-plan",{...request,audition:true});
    if(draft!==d||pid!==d.pid||d.rev!==current().revision||request.start!==d.start||
        request.end!==d.end||request.offset!==d.offset)return;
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
  function select(p,jump=true){
    if(draft)return guard(()=>select(p,jump));
    selected=p.id;
    if(jump!==false)seek(jump===true?p.start:jump);
    renderControls();
    for(const row of $("editList").children)row.classList.toggle("selected",row.dataset.cut===selected);
    drawTracks();
  }
  function existing(p){
    return {cut:p.id,job:p.preview_source.job,scene:p.scene,mode:p.preview_source.mode,
      low:Math.min(p.low,p.offset),high:Math.max(p.high,p.offset+p.end-p.start),
      pid,rev:current().revision,start:p.start,end:p.end,offset:p.offset,
      blocks:editConflicts(current().cuts,p.id),original:[p.start,p.end]};
  }
  async function insert(job,start=head(),drop=false){
    if(draft)return guard(()=>insert(job,start,drop));
    const req=command("material",{job});
    timelinePreview.pause();
    const src=await V("edit-plan",req);
    if(req.pid!==pid||!editMode||current()?.revision!==req.edit_revision||draft)return;
    const length=src.mode==="image"?src.reference[1]-src.reference[0]:src.high;
    const end=Math.min(current().total,start+length);
    const blocks=editConflicts(current().cuts,"");
    const conflict=blocks.find(([a,b])=>a<end&&b>start);
    draft={...src,start,end,offset:0,pid,rev:req.edit_revision,original:[start,start+length],blocks};
    if(conflict&&conflict[0]>start)draft.end=conflict[0];
    repaint();seek(start);
    if(drop&&!conflict&&end===start+length&&!problem(draft))await commit();
  }
  function reuse(p){
    const start=head(),end=Math.min(current().total,start+p.end-p.start);
    const blocks=editConflicts(current().cuts,"");
    const conflict=blocks.find(([a,b])=>a<end&&b>start);
    draft={...existing(p),cut:"",duplicate:p.id,start,end,original:[start,end],blocks};
    if(conflict&&conflict[0]>start)draft.end=conflict[0];
    timelinePreview.pause();repaint();reveal(start);
  }
  function solo(job){
    stopTrial();
    const item=footageEntries().find(x=>x.job===job);
    if(!item)throw Error(tr("この素材は素材一覧にありません","This source is missing from the footage list"));
    const panel=openDlg(item.scene.id+" · "+tr("素材単独","Source preview"));
    if(item.mode==="image"){
      const image=el("img");image.src=mediaURL(item.url);image.style.maxWidth="100%";panel.append(image);
    }else{
      const player=el("div","edit-player");panel.append(player);mediaPlayer(player,item.url,false);
      const v=player.querySelector("video");
      const use=btn(tr("このコマを使用開始にする","Set source in here"),()=>{
        const offset=Math.round(v.currentTime*fps());closeDlg();
        if(!draft)draft=existing(placement());
        resetTrial();draft.offset=offset;repaint();
      });
      if(v&&!readonly())actions(panel,use);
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
      if(d.mode!=="image")d.offset+=start-d.start;
      d.start=start;
    }else d.end=Math.max(d.start+1,Math.min(current().total,frame));
  }
  function updateDraft(){
    resetTrial();
    drawTracks();
    const d=draft,problemText=problem(d),info=$("editNotice");
    info.classList.toggle("warn",!!problemText);
    const sourceTime=n=>(n<0?"−":"")+time(Math.abs(n));
    info.textContent=problemText||tr("仮置き · 曲 ","Pending · Song ")+time(d.start)+" – "+time(d.end)+
      (d.mode==="image"?"":tr("  /  素材 ","  /  Source ")+sourceTime(d.offset)+" – "+sourceTime(d.offset+d.end-d.start));
    $("editCommit").disabled=$("editAudition").disabled=!!problemText;
    $("editLength").textContent=(d.end-d.start)+" f";
  }
  function renderControls(){
    const host=$("editInspector");
    if(!host)return;
    const p=placement(),d=draft||(p&&existing(p));
    host.replaceChildren();
    if(!d){
      host.append(el("span","info",tr("素材一覧から配置するか、時間軸のクリップを選択してください。","Add footage or select a clip on the timeline.")));return;
    }
    const busy=readonly(),blank=d.mode==="empty";
    const name=el("strong","",d.scene);
    name.title=(d.cut||"")+" · "+d.job;
    host.append(name);
    if(!blank){
      function number(key,title,value,apply,disabled=false){
        const label=el("label","",title),n=el("input");
        n.title=title+tr("（フレーム）"," (frames)");n.type="number";n.step="1";n.value=value;n.id="edit-"+key;n.disabled=disabled||busy;
        n.oninput=()=>{
          const value=n.valueAsNumber;
          if(!Number.isSafeInteger(value))return;
          apply(value);
          if(!draft){draft=d;repaintDraft(n.id);}
          for(const k of ["start","end","offset"])if(k!==key)$("edit-"+k).value=d[k];
          updateDraft();
        };
        n.onchange=()=>{n.value=d[key];};
        label.append(n);host.append(label);
      }
      number("start",tr("曲上位置 (f)","Move (f)"),d.start,x=>slide(d,x));
      number("end",tr("終了","End"),d.end,x=>trim(d,"end",x));
      number("offset",tr("素材IN","Source in"),d.offset,x=>{d.offset=x;},d.mode==="image");
      const length=el("span","",(d.end-d.start)+" f");length.id="editLength";
      host.append(length);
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
          if(action!=="restore"||current().guides.some(g=>g.scene===p.scene))
            host.append(barButton("edit-"+action,tr(ja,eng),()=>save(command(action,{cut:p.id}))));
        host.append(barButton("reuseEdit",tr("再利用","Reuse"),()=>reuse(p)));
      }
      host.append(barButton("replaceEdit",blank?tr("素材を選択","Choose footage"):tr("差し替え","Replace"),()=>editMaterials(p)));
      if(!blank)host.append(barButton("removeEdit",tr("配置を削除","Remove"),()=>save(command("remove",{cut:p.id})),false,"danger"));
    }
  }
  // Keep focus and the caret while numeric input enters the draft state.
  function repaintDraft(id){
    const original=$(id);
    repaint();
    const next=$(id);
    next.replaceWith(original);original.focus();
  }
  function snapFrame(frame,delta,bypass,exclude){
    if(!snap||bypass)return frame;
    const limit=7*current().total/$("editCanvas").clientWidth;
    const points=[head(),0,current().total];
    for(const p of [...current().guides,...current().cuts])if(!exclude||p.id!==exclude)points.push(p.start,p.end);
    let shift=limit+1;
    for(const x of points)for(const diff of [x-frame,x-frame-delta])
      if(Math.abs(diff)<Math.abs(shift))shift=diff;
    return frame+(Math.abs(shift)<=limit?shift:0);
  }
  function drag(event,p){
    if(event.button!==0||readonly()||saving)return;
    event.preventDefault();
    const edge=event.target.dataset.trim,x=event.clientX;
    const box=$("editScroll"),startScroll=box.scrollLeft,scale=current().total/$("editCanvas").clientWidth;
    const previous=draft,initial=draft||existing(p);
    let moved=false;
    timelinePreview.pause();
    function move(e){
      if(!moved&&Math.abs(e.clientX-x)<3)return;
      if(!moved){
        resetTrial();selected=initial.cut||selected;moved=true;
      }
      const rect=box.getBoundingClientRect();
      if(e.clientX<rect.left+18)box.scrollLeft-=16;
      if(e.clientX>rect.right-18)box.scrollLeft+=16;
      const n=Math.round((e.clientX-x+box.scrollLeft-startScroll)*scale);
      draft={...initial};
      if(edge)trim(draft,edge,snapFrame(initial[edge]+n,0,e.altKey,initial.cut));
      else if(e.shiftKey&&draft.mode!=="image")draft.offset-=n;
      else slide(draft,snapFrame(initial.start+n,initial.end-initial.start,e.altKey,initial.cut));
      renderControls();updateDraft();
    }
    function finish(e){
      window.removeEventListener("pointermove",move);
      window.removeEventListener("pointerup",finish);
      window.removeEventListener("pointercancel",finish);
      if(e.type==="pointercancel"){draft=previous;repaint();return;}
      if(!moved){
        if(!previous)select(p,frameAt(e.clientX));
        else seek(frameAt(e.clientX));
        return;
      }
      repaint();
      if(!previous&&!problem(draft))perform(commit);
    }
    window.addEventListener("pointermove",move);
    window.addEventListener("pointerup",finish);
    window.addEventListener("pointercancel",finish);
  }
  function frameAt(x){
    const r=$("editCanvas").getBoundingClientRect();
    return Math.max(0,Math.min(current().total-1,Math.floor((x-r.left)*current().total/r.width)));
  }
  function drawTracks(){
    const canvas=$("editCanvas");
    if(!canvas)return;
    const edit=current(),count=edit.total;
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
    }
    for(const p of edit.playback)if(p.preview_source.mode==="empty")
      span("edit-hole",p.start,p.end,40,tr("空き","Empty"));
    const ends=[0,0],items=edit.cuts.filter(p=>p.preview_source.job);
    function block(p,y,ghost=false){
      const active=draft?ghost:p.id===selected;
      const front=ghost||!items.some(q=>q.start<p.end&&q.end>p.start&&q.rank>p.rank);
      const node=span("edit-block"+(front?" front":"")+(active?" chosen":"")+(ghost?" pending":""),p.start,p.end,y);
      node.dataset.id=p.id||"pending";
      node.title=p.scene+"  "+time(p.start)+" – "+time(p.end)+"  ·  "+(p.end-p.start)+" f";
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
      node.append(el("span","",p.scene+(front?"":"  ▾")));
      if(!readonly()&&(!draft||ghost)){
        for(const edge of ["start","end"]){
          const grip=el("i");grip.dataset.trim=edge;
          grip.title=edge==="start"?tr("頭をトリム","Trim start"):tr("末尾をトリム","Trim end");
          node.append(grip);
        }
        node.onpointerdown=e=>drag(e,p);
      }else if(!draft)node.onclick=e=>select(p,frameAt(e.clientX));
      if(!ghost&&draft?.cut===p.id)node.classList.add("was");
    }
    for(const p of items){
      const lane=ends[0]<=p.start?0:1;ends[lane]=p.end;
      if(!draft&&p.id===selected&&p.preview_source.kind==="video"){
        const origin=p.start-p.offset;
        span("edit-extent",origin+p.low,origin+p.high,40+lane*29);
      }
      block(p,40+lane*29);
    }
    const y=ends[1]?98:69;
    if(draft){
      const d=draft;
      span("edit-extent original",d.original[0],d.original[1],y);
      if(d.mode!=="image")span("edit-extent",d.start-d.offset+d.low,d.start-d.offset+d.high,y);
      block(d,y,true);
      for(const [a,b] of d.blocks)span("edit-conflict",a,b,y);
    }
    if(!draft)editBoundary.track(canvas,edit,y);
    canvas.style.height=(y+(draft?29:23))+"px";
    const line=el("div","edit-playhead");line.id="editCursor";
    line.style.left=framePct(Math.min(count,timelinePreview.position*fps()));
    canvas.append(line);
  }
  function footBin(){
    const list=el("div","foot-bin");
    const filter=el("input");filter.type="search";filter.placeholder=tr("素材を検索・時間軸へドラッグ","Search or drag footage to timeline");
    const entries=el("div","foot-items");
    const origin=el("select");
    origin.setAttribute("aria-label",tr("素材の種類","Source"));
    origin.append(option("all",tr("すべて","All")),option("main",tr("本編","Main")),option("extra",tr("カットイン","Cut-ins")));
    origin.value=cutinBoard?"extra":"all";
    const search=el("div","bin-search");search.append(origin,filter);
    list.append(search,entries);
    for(const item of footageEntries()){
      const b=btn("",()=>insert(item.job),"foot-source");
      const label=item.scene.id+" · "+item.label+" · …"+item.job.slice(-5);
      b.title=label+"  "+(item.scene.f.lyric||item.scene.f.shot_ja||"");
      b.dataset.origin=item.scene.f.cutin_ms?"extra":"main";
      const img=el("img");img.loading="lazy";img.draggable=false;img.alt="";
      img.src=mediaURL(item.mode==="image"?item.url.replace("/img/","/thumb/"):
        "/thumb/"+(item.mode==="upscale"?"upscaled":"videos")+"/"+item.job+".jpg");
      b.append(img,el("span","",(item.adopted?"✓ ":"")+label));
      b.draggable=true;b.ondragstart=e=>{e.dataTransfer.setData("application/x-studio-take",item.job);e.dataTransfer.effectAllowed="copy";};
      entries.append(b);
    }
    origin.onchange=filter.oninput=()=>{
      for(const b of entries.children)b.hidden=(origin.value!=="all"&&origin.value!==b.dataset.origin)||
        !b.title.toLowerCase().includes(filter.value.trim().toLowerCase());
    };
    filter.oninput();
    return list;
  }
  function mount(panel,bar,rows){
    if(owner!==pid){
      owner=pid;draft=trial=null;selected="";scroll=0;zoom=1;bin=false;
    }
    const edit=current(),locked=readonly();
    if(!placement())selected=edit.cuts.find(p=>p.preview_source.job)?.id||edit.cuts[0]?.id||"";
    const tools=el("div","edit-tools"),box=el("div","edit-scroll"),canvas=el("div","edit-canvas");
    const host=el("div","edit-inspector"),bottom=el("div","edit-bottom");
    host.id="editInspector";box.id="editScroll";canvas.id="editCanvas";
    box.append(canvas);box.onscroll=()=>{if(box.isConnected)scroll=box.scrollLeft;};
    canvas.onclick=e=>{if(!e.target.closest(".edit-block,button"))seek(frameAt(e.clientX));};
    if(!locked&&!draft){
      canvas.ondragleave=e=>{
        if(!canvas.contains(e.relatedTarget))cursor(timelinePreview.position);
      };
      canvas.ondragover=e=>{
        if(!e.dataTransfer.types.includes("application/x-studio-take"))return;
        e.preventDefault();e.dataTransfer.dropEffect="copy";
        $("editCursor").style.left=framePct(snapFrame(frameAt(e.clientX),0,e.altKey));
      };
      canvas.ondrop=e=>{
        const id=e.dataTransfer.getData("application/x-studio-take");if(!id)return;
        e.preventDefault();
        perform(()=>insert(id,Math.min(edit.total-1,snapFrame(frameAt(e.clientX),0,e.altKey)),true));
      };
    }
    const notice=el("span","edit-notice",tr("ドラッグで移動 · 両端でトリム · Shiftでスリップ · Altで吸着解除",
      "Drag to move · trim edges · Shift slips · Alt disables snap"));
    notice.id="editNotice";
    const history=(action)=>()=>save(command(action),false);
    function scale(factor){
      const frame=head();
      const fit=box.clientWidth/(edit.duration*54);
      zoom=factor?Math.min(Math.max(64,fit*4),Math.max(fit,Math.max(zoom,fit)*factor)):0;
      drawTracks();box.scrollLeft=frame/edit.total*canvas.clientWidth-box.clientWidth/2;
    }
    const toggleSnap=btn(tr("吸着","Snap"),()=>{snap=!snap;toggleSnap.classList.toggle("on",snap);toggleSnap.setAttribute("aria-pressed",snap);});
    toggleSnap.classList.toggle("on",snap);toggleSnap.setAttribute("aria-pressed",snap);
    tools.append(barButton("editUndo",tr("↶ 戻す","↶ Undo"),history("undo"),locked||!!draft||!edit.undo),
      barButton("editRedo",tr("↷ やり直す","↷ Redo"),history("redo"),locked||!!draft||!edit.redo),
      barButton("clearEditHistory",tr("履歴消去","Clear history"),()=>{if(confirm(tr(
        "元に戻す・やり直す履歴をすべて消します。履歴だけで使う素材は削除保護が外れます。素材自体は残ります。",
        "Clear all undo and redo history? Footage referenced only by history loses deletion protection. Files are kept.")))
        return save(command("clear-history",{confirm:true}),false);},locked||!!draft||!(edit.undo||edit.redo)),
      barButton("editFill",tr("空きに補充","Fill empty"),history("fill"),locked||!!draft),
      btn("−",()=>scale(Math.SQRT1_2)),btn(tr("全曲","Fit"),()=>scale(0)),btn("＋",()=>scale(Math.SQRT2)),toggleSnap,
      btn("◀ 1f",()=>seek(head()-1)),btn("1f ▶",()=>seek(head()+1)),barButton("editEdges",tr("境界一覧","Boundaries"),()=>editBoundary.list(edit),!!draft||
        !(edit.switches.length||edit.gaps.length)),notice);
    if(!locked)bar.insertBefore(barButton("editBin",tr("素材パネル","Media bin"),()=>{bin=!bin;repaint();},!!draft,bin?"on":""),bar.children[2]);
    if(draft){
      for(const b of [...bar.querySelectorAll("#arrangeEdit,#editMaterials,#swapStage"),...rows.querySelectorAll("button")])b.disabled=true;
    }
    if(bin&&!draft&&!locked)bottom.append(footBin());
    bottom.append(rows);
    panel.replaceChildren(bar,tools,box,host,bottom);
    renderControls();
    if(draft)updateDraft();else drawTracks();
    box.scrollLeft=scroll;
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
    if(!editMode||!current()||readonly()||$("dialog").open||timelinePreview?.expanded||
       e.defaultPrevented||e.target.closest?.("input,textarea,select,[contenteditable=true]"))return;
    if(e.key==="Escape"&&draft){e.preventDefault();cancel();return;}
    if(draft||!(e.ctrlKey||e.metaKey)||e.altKey)return;
    const key=e.key.toLowerCase();
    if(key==="z"||key==="y"){
      e.preventDefault();
      $(key==="y"||e.shiftKey?"editRedo":"editUndo")?.click();
    }
  });
  return {mount,guard,select,insert,replacement,cursor,tick,stopTrial,save,seek,
    get draft(){return draft;},get trial(){return trial?.edit;}};
})();
