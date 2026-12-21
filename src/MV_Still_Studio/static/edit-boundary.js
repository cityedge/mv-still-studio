"use strict";

// Menu identity is the ordered pair of placements. Only the player uses fragment IDs.
const editBoundary=(()=>{
  let release=null;
  function dispose(){release?.();release=null;}
  const at=(edit,n)=>timelinePreview.format(n/edit.cfg.fps)+" · "+n+" f";
  const footage=(edit,id)=>edit.cuts.find(p=>p.id===id);
  const scene=(edit,id)=>edit.playback.find(p=>p.id===id);
  const tag=p=>p.fill==="black"?tr("黒画面","Black"):p.scene+(p.fill?tr(" 静止"," Hold"):"");
  const pair=(edit,e)=>tag(scene(edit,e.left))+" → "+tag(scene(edit,e.right));
  const command=(edit,action,fields)=>({pid,action,edit_revision:edit.revision,...fields});
  const amount=e=>transitionName(e.effect)+(e.effect==="cut"?"":" · "+e.frames+" f");
  function role(edit,e){
    const l=footage(edit,e.cut),r=footage(edit,e.to);
    if(l&&r&&l.end>r.start)return r.rank>l.rank?tr("入り","In"):tr("戻り","Out");
    return tr("切替","Cut");
  }
  const modeName=m=>({empty:tr("未処理","Unfilled"),black:tr("黒画面","Black"),
    previous:tr("前の末尾で静止","Hold previous end"),next:tr("次の先頭で静止","Hold next start")})[m];

  function track(canvas,edit,y){
    const x=f=>(100*f/edit.total)+"%";
    for(const g of edit.gaps){
      const b=btn(modeName(g.mode),()=>gap(edit,g),"edge-gap"+(g.mode==="empty"?" open":""));
      b.title=at(edit,g.start)+" – "+at(edit,g.end)+" · "+modeName(g.mode);
      Object.assign(b.style,{left:x(g.start),width:x(g.end-g.start),top:y+"px"});
      canvas.append(b);
    }
    for(const e of edit.switches){
      const active=e.effect!=="cut",label=role(edit,e);
      if(active){
        const stripe=el("span","edge-range");
        Object.assign(stripe.style,{left:x(e.at-Math.floor(e.frames/2)),width:x(e.frames),top:y+"px"});
        canvas.append(stripe);
      }
      const b=el("button","edge-dot"+(active?" on":""),active?"◆":"◇");
      b.type="button";b.dataset.frame=e.at;
      Object.assign(b.style,{left:x(e.at),top:y+"px"});
      b.title=[at(edit,e.at),label,pair(edit,e),amount(e),tr("Ctrl+クリックでフェード追加・解除","Ctrl+click to add fade or clear effect")].join(" · ");
      b.setAttribute("aria-label",b.title);
      b.onclick=event=>{
        if(!(event.ctrlKey||event.metaKey)||state.project?.readonly||e.max_frames<2)return dialog(edit,e);
        perform(async()=>{
          if(await manualEdit.save(command(edit,"transition",{cut:e.cut,to:e.to,effect:active?"cut":"fade",
              frames:Math.min(8,e.max_frames)}),false))manualEdit.seek(e.at);
        });
      };
      canvas.append(b);
    }
  }
  function row(edit,cut){
    const items=edit.switches.filter(e=>e.cut===cut.id||e.to===cut.id);
    if(!items.length)return null;
    const active=items.filter(e=>e.effect!=="cut").length;
    const label=items.length===1?(active?transitionName(items[0].effect):tr("境界","Boundary")):
      tr("境界 ","Edges ")+active+" / "+items.length;
    const b=btn(label,()=>items.length===1?dialog(edit,items[0]):list(edit,items,cut),"edit-action"+(active?" on":""));
    b.title=items.map(e=>pair(edit,e)+" · "+amount(e)).join("\n");
    return b;
  }
  function list(edit,items=edit.switches,cut=null){
    const panel=openDlg((cut?cut.scene+" · ":"")+tr("境界一覧","Boundaries"));
    panel.append(el("p","info",tr("タイムラインの◇をクリックして個別に設定。Ctrl+クリックでクロスフェードを追加、効果があれば解除します。",
      "Click a timeline diamond to edit. Ctrl+click to add a crossfade or clear an existing effect.")));
    const box=el("div","edge-list");panel.append(box);
    for(const e of [...items,...(cut?[]:edit.gaps)].sort((a,b)=>(a.at??a.start)-(b.at??b.start))){
      const hole=e.at==null;
      const b=btn("",()=>hole?gap(edit,e):dialog(edit,e),hole?"gap":e.effect==="cut"?"":"on");
      b.append(el("small","",at(edit,e.at??e.start)),el("strong","",hole?
        tr("隙間 ","Gap ")+(e.end-e.start)+" f":pair(edit,e)),el("span","",hole?modeName(e.mode):role(edit,e)+" · "+amount(e)));
      box.append(b);
    }
  }
  function gap(edit,g){
    const p=openDlg(tr("隙間の補完","Fill gap")+" · "+(g.end-g.start)+" f");
    const l=footage(edit,g.left),r=footage(edit,g.right);
    p.append(el("p","", (l?.scene||"—")+"   "+at(edit,g.start)+"  →  "+at(edit,g.end)+"   "+(r?.scene||"—")));
    const mode=field(p,tr("表示方法","Fill with"),"","select");mode.id="gapMode";
    for(const key of ["empty",...(l?["previous"]:[]),...(r?["next"]:[]),"black"])mode.append(option(key,modeName(key)));
    mode.value=g.mode;
    p.append(el("p","info",tr("補完後は、実際に映像が切り替わる点に効果を設定できます。隙間の位置や長さを変えると補完は解除されます。",
      "After filling, set effects where the picture changes. Moving or resizing the gap clears its fill.")));
    const save=btn(t("save"),async()=>{
      if(await manualEdit.save(command(edit,"gap",{gap:g.id,mode:mode.value}))){
        closeDlg();manualEdit.seek(g.start);
      }
    },"primary");
    save.disabled=!!state.project?.readonly;actions(p,btn(t("cancel"),closeDlg),save);
  }
  // Same sample clock, color path and effect compositor as the main player.
  // Local players keep the project playhead and the saved transition unchanged.
  function monitor(panel,edit,e){
    const fps=edit.cfg.fps,{scenes}=previewPlan(edit.playback,fps);
    const l=scenes.find(p=>p.id===e.left),r=scenes.find(p=>p.id===e.right);
    const stage=el("div","edge-stage"),base=el("canvas");
    stage.append(base);panel.append(stage);
    const mixer=new BoundaryPreview(stage),plates=[mixer.plate(l),mixer.plate(r)];
    const audio=el("audio");
    if(!edit.audioMissing)audio.src="/api/preview-audio?"+new URLSearchParams({pid,key:edit.audioKey,edit:1});
    const range=el("input");range.type="range";range.step=1;
    range.setAttribute("aria-label",tr("試写位置","Preview frame"));
    const clock=el("span","edge-clock"),controls=el("div","edge-transport");
    const player={running:false,position:0,image:{hidden:true}};
    const bypass=btn(tr("効果なし","Bypass"),()=>{
      bypass.classList.toggle("on");
      bypass.setAttribute("aria-pressed",String(bypass.classList.contains("on")));
    });
    bypass.id="edgeBypass";bypass.setAttribute("aria-pressed","false");
    let start,end,frame=e.at,request,last,stamp,from,shown;
    const loop=btn("",()=>player.running?pause():play());loop.id="edgeLoop";
    const label=()=>loop.textContent=player.running?tr("■ 停止","■ Stop"):tr("▶ ループ試写","▶ Loop");
    function pause(){
      audio.pause();player.running=false;last=null;label();
      for(const plate of [...plates,...(mixer.plates||[])])plate.media?.pause?.();
    }
    function seek(n){
      pause();frame=Math.max(start,Math.min(end-1,n));
    }
    function play(){
      player.running=true;stamp=performance.now();from=frame;label();
      if(audio.readyState>=1&&!audio.error){
        audio.currentTime=frame/fps;
        audio.play().catch(()=>{});
      }
    }
    function tick(now){
      if(player.running){
        frame=Math.floor(!audio.paused?audio.currentTime*fps:from+(now-stamp)*fps/1000);
        if(frame>=end||audio.ended){seek(start);play();}
        frame=Math.max(start,frame);
      }
      if(frame!==shown){
        shown=frame;range.value=frame;clock.textContent=frame+" f";
        stage.dataset.frame=frame;
      }
      player.position=(frame+.5)/fps;
      const side=frame<e.at?0:1,plate=plates[side];
      if(last!==side)plates[1-side].media?.pause?.();
      last=side;
      plate.update(player.position,player.running);
      const src=player.active=plate.media;
      player.colorView=plate.grade||{canvas:{hidden:true}};
      const w=Math.max(1,Math.round(stage.clientWidth*devicePixelRatio)),h=Math.max(1,Math.round(stage.clientHeight*devicePixelRatio));
      const scale=Math.min(1,w/mixer.width,h/mixer.height);
      if(base.width!==Math.round(mixer.width*scale)||base.height!==Math.round(mixer.height*scale)){
        base.width=Math.round(mixer.width*scale);base.height=Math.round(mixer.height*scale);
      }
      if(!src||!src.seeking&&!(src.readyState<2))mixer.paintSource(base,player.colorView.canvas.hidden?src:player.colorView.canvas);
      mixer.draw(player);
      if(bypass.classList.contains("on"))mixer.canvas.hidden=true;
      request=requestAnimationFrame(tick);
    }
    range.oninput=()=>seek(range.valueAsNumber);
    controls.append(loop,btn("◀ 1f",()=>seek(frame-1)),range,btn("1f ▶",()=>seek(frame+1)),
      btn(tr("境界へ","To cut"),()=>seek(e.at)),bypass,clock);
    panel.append(controls);label();
    release=()=>{
      cancelAnimationFrame(request);pause();audio.removeAttribute("src");audio.load();
      mixer.reset();mixer.disposePlates(plates);
    };
    request=requestAnimationFrame(tick);
    return (effect,frames)=>{
      bypass.disabled=effect==="cut";bypass.classList.remove("on");bypass.setAttribute("aria-pressed","false");
      const length=effect==="cut"?0:frames;
      start=Math.max(Math.round(l.start*fps),e.at-Math.floor(length/2)-fps);
      end=Math.min(Math.round(r.end*fps),e.at+Math.ceil(length/2)+fps);
      range.min=start;range.max=end-1;
      l.boundary={effect,frames,to:r.id};
      mixer.configure([l,r],edit.cfg);
      seek(e.at);
    };
  }

  function dialog(edit,e){
    const left=scene(edit,e.left),right=scene(edit,e.right);
    const a=footage(edit,e.cut),b=footage(edit,e.to);
    const locked=!!state.project?.readonly, overlap=a&&b&&a.end>b.start;
    const panel=openDlg(pair(edit,e)+" · "+role(edit,e)+"   "+at(edit,e.at));
    const form=el("div","edge-form");panel.append(form);
    const redraw=monitor(form,edit,e);
    const controls=el("div","edge-options");form.append(controls);
    const {effect,length}=transitionFields(controls,e);
    effect.id="edgeEffect";length.id="edgeLength";
    const limit=el("span","info",tr("上限 ","Max ")+e.max_frames+" f");
    controls.append(limit);
    const note=el("div","edge-hint");form.append(note);
    const save=btn(t("save"),async()=>{
      if(!length.disabled&&!length.reportValidity())return;
      if(await manualEdit.save(command(edit,"transition",{cut:e.cut,to:e.to,effect:effect.value,
          frames:length.disabled?e.frames:length.valueAsNumber}),false)){
        closeDlg();manualEdit.seek(e.at);
      }
    },"primary");save.id="saveEdge";
    const changed=()=>effect.value!==e.effect||effect.value!=="cut"&&length.valueAsNumber!==e.frames;
    const extra=el("div","edge-trim");
    const meta=el("div","info");
    function update(){
      length.disabled=effect.value==="cut";
      const valid=e.max_frames>=2&&length.checkValidity();
      save.disabled=locked||!valid;
      effect.disabled=e.max_frames<2;
      for(const btn of extra.children)btn.disabled=locked||changed();
      if(!valid){
        redraw("cut",0);
        note.textContent=e.max_frames<2?tr("表示区間が1コマのためカットのみです。","A one-frame span only allows a cut."):
          tr("2コマから上限までの整数で指定してください。","Use whole frames from 2 to the maximum.");
        return;
      }
      const n=length.disabled?0:length.valueAsNumber;
      const before=Math.floor(n/2),after=n-before;
      const dip=["fade_black","fade_white"].includes(effect.value);
      const room=(s,frames)=>s.fill||s.preview_source.kind!=="video"?0:Math.max(0,frames);
      const tail=room(left,left.high-left.offset-(left.end-left.start));
      const head=room(right,right.offset-right.low);
      const margin=(s,n,m)=>s.fill||s.preview_source.kind!=="video"?tr("固定 ","Fixed ")+n+" f":
        tr("動画 ","Live ")+Math.min(n,m)+" f"+(n>m?(s.preview_source.external?.fit==="loop"&&s===left?
          tr(" ＋ ループ "," + Loop "):tr(" ＋ 静止 "," + Hold "))+(n-m)+" f":"");
      note.replaceChildren(el("span","",n?tr("効果区間 ","Effect ")+(e.at-before)+" – "+(e.at+after-1)+" f · "+(n/edit.cfg.fps).toFixed(2)+" s":
        tr("境界で直接切り替えます","Direct cut")));
      if(n&&!dip)note.append(el("span","",tr("前の延長 ","Tail ")+margin(left,after,tail)),
        el("span","",tr("次の先読み ","Head ")+margin(right,before,head)));
      redraw(effect.value,n);
    }
    effect.onchange=length.oninput=update;
    const lines=[tr("前の最終コマ ","Last ")+(e.at-1)+" f",tr("次の先頭 ","First ")+e.at+" f"];
    if(overlap)lines.push(tr("重複 ","Overlap ")+Math.max(a.start,b.start)+" – "+(Math.min(a.end,b.end)-1)+" f");
    meta.textContent=lines.join("  ·  ");
    if(a&&b){
      async function apply(action,args){
        if(await manualEdit.save(command(edit,action,args))){
          const next=state.edit.switches.find(s=>s.cut===e.cut&&s.to===e.to);
          manualEdit.seek(next?.at??e.at);
          if(next&&action==="roll")dialog(state.edit,next);
          else closeDlg();
        }
      }
      for(const shift of [-1,1])extra.append(btn((overlap?tr("前面の端","Front edge"):tr("境界","Cut"))+(shift<0?" −1 f":" ＋1 f"),
        ()=>apply("roll",{cut:e.cut,to:e.to,shift})));
      if(overlap){
        const [front,back]=a.rank>b.rank?[a,b]:[b,a];
        // Lower the inset to reveal its parent without hiding other insets.
        const nested=back.start<=front.start&&back.end>=front.end;
        extra.append(btn(back.scene+tr(" を前面へ"," to front"),()=>nested?
          apply("back",{cut:front.id}):apply("front",{cut:back.id})));
      }
      extra.title=tr("効果を変更中は保存後に調整できます。前後の素材に余裕が必要です。",
        "Save effect changes before trimming. Requires available source frames.");
    }
    form.append(meta,extra);
    update();
    actions(panel,btn(t("cancel"),closeDlg),save);
  }
  function preflight(panel,edit,options){
    let version=0;
    const result=el("div","edge-report"),button=btn(tr("出力区間を事前確認","Check output segments"),async()=>{
      const request=options(),token=++version;
      result.textContent=tr("素材を検査中…","Inspecting media…");
      try{
        const data=await V("edit-plan",command(edit,"preflight",{...request,source:"edit"}));
        if(!result.isConnected||version!==token)return;
        result.replaceChildren();
        const names={convert:tr("全変換","Convert all"),still:tr("静止画","Still"),black:tr("黒画面","Black"),
          color:tr("カラー","Color"),effect:tr("切替","Transition"),timing:tr("尺調整","Timing"),
          freeze:tr("静止","Hold"),format:tr("形式調整","Format")};
        const copies=data.items.filter(x=>!x.reasons.length).length;
        if(data.size)result.append(el("strong","",data.size.join("×")+" · "+data.fps+" fps · "+
          tr("コピー予定 ","Copy ")+copies+tr(" / 変換予定 "," / Encode ")+(data.items.length-copies)));
        for(const problem of data.problems)result.append(el("div","warn",problem));
        for(const row of data.items)result.append(el("div",row.temporary?"warn":"",[
          row.scene,row.id,row.frames+" f",row.temporary?tr("仮素材","Temporary"):"",
          row.reasons.map(key=>names[key]).join(" + ")||tr("コピー","Copy")].filter(Boolean).join(" · ")));
        result.append(el("small","",tr("変換後の映像形式は結合時に再確認します。","Output stream compatibility is verified when joining.")));
      }catch(error){if(version===token)result.textContent=error.message;}
    });
    button.id="checkEditExport";
    panel.append(button,result);
    return active=>{version++;button.hidden=!active;result.replaceChildren();};
  }
  return {dispose,track,row,list,preflight};
})();
