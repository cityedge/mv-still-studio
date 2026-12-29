"use strict";

// Each switch belongs to an endpoint. Numbered fragments are playback-only.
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
  const address=e=>({cut:e.cut,to:e.to,edge:e.id,at:e.at});
  const name=(edit,id)=>footage(edit,id)?.scene||id;
  const range=(edit,s)=>at(edit,s.start)+" – "+at(edit,s.end);
  const relevant=(edit,cut)=>edit.overlaps.filter(s=>!cut||s.cut===cut.id||s.choices.includes(cut.id));
  const notes=(edit,cut)=>edit.edge_notes.filter(n=>!cut||n.cut===cut.id||n.to===cut.id);
  function reason(edit,n){
    const label={short:tr("尺不足で保留","On hold · too short"),hidden:tr("境界が隠れているため保留","On hold · covered or missing"),
      ambiguous:tr("境界を特定できず保留","On hold · ambiguous"),shortened:tr("短縮中","Shortened")}[n.reason];
    return [(n.at==null?"":at(edit,n.at)),name(edit,n.cut)+" → "+name(edit,n.to),amount(n),label,
      n.limit?(n.reason==="short"?tr("上限 ","Max "):"→ ")+n.limit+" f":""].filter(Boolean).join(" · ");
  }
  function role(edit,e){
    const l=footage(edit,e.cut),r=footage(edit,e.to);
    if(l&&r&&l.end>r.start){
      if(edit.automatic&&l.sync&&r.sync){
        if(edit.overlaps.some(s=>s.start===e.at&&s.cut===r.id))return tr("入り","In");
        if(edit.overlaps.some(s=>s.end===e.at&&s.cut===l.id))return tr("戻り","Out");
        return tr("切替","Cut");
      }
      return r.rank>l.rank?tr("入り","In"):tr("戻り","Out");
    }
    return tr("切替","Cut");
  }
  const modeName=m=>({empty:tr("未処理","Unfilled"),black:tr("黒画面","Black"),
    previous:tr("前の末尾で静止","Hold previous end"),next:tr("次の先頭で静止","Hold next start")})[m];

  function track(canvas,edit,y){
    const x=f=>(100*f/edit.total)+"%";
    for(const s of edit.overlaps){
      const b=btn(s.cut?name(edit,s.cut):tr("重なり","Overlap"),()=>priority(edit,s),
        "edge-overlap"+(s.cut?" manual":"")+(s.cut&&s.cut!==s.visible?" covered":""));
      b.title=range(edit,s)+" · "+s.choices.map(id=>name(edit,id)).join(" / ");
      b.setAttribute("aria-label",b.title);
      Object.assign(b.style,{left:x(s.start),width:x(s.end-s.start),top:y+"px"});
      canvas.append(b);
    }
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
        if(!(event.ctrlKey||event.metaKey)||state.project?.readonly||e.max_frames<2||e.ambiguous||
          footage(edit,e.cut)?.locked||footage(edit,e.to)?.locked)return dialog(edit,e);
        perform(async()=>{
          if(await manualEdit.save(command(edit,"transition",{...address(e),effect:active?"cut":"fade",
              frames:Math.min(8,e.max_frames)}),false))manualEdit.seek(e.at);
        });
      };
      canvas.append(b);
    }
  }
  function row(edit,cut){
    const items=edit.switches.filter(e=>e.cut===cut.id||e.to===cut.id);
    const more=relevant(edit,cut).length||notes(edit,cut).length;
    if(!items.length&&!more)return null;
    const active=items.filter(e=>e.effect!=="cut").length;
    const label=more?tr("境界・重なり","Edges & overlaps"):items.length===1?(active?transitionName(items[0].effect):tr("境界","Boundary")):
      tr("境界 ","Edges ")+active+" / "+items.length;
    const b=btn(label,()=>!more&&items.length===1?dialog(edit,items[0]):list(edit,items,cut),"edit-action"+(active?" on":""));
    b.title=items.map(e=>pair(edit,e)+" · "+amount(e)).join("\n");
    return b;
  }
  function list(edit,items=edit.switches,cut=null){
    const panel=openDlg((cut?cut.scene+" · ":"")+tr("境界一覧","Boundaries"));
    panel.append(el("p","info",tr("タイムラインの◇をクリックして個別に設定。Ctrl+クリックでクロスフェードを追加、効果があれば解除します。",
      "Click a timeline diamond to edit. Ctrl+click to add a crossfade or clear an existing effect.")));
    const box=el("div","edge-list");panel.append(box);
    const ranges=relevant(edit,cut);
    if(ranges.length)box.append(el("strong","",tr("重なり・表示優先","Overlaps and priority")));
    for(const s of ranges){
      const b=btn("",()=>priority(edit,s,cut?.id),"priority-row"+(s.cut?" manual":""));
      b.append(el("small","",s.start+" – "+s.end+" f"),
        el("strong","",s.choices.map(id=>name(edit,id)).join(" / ")||"—"),
        el("span","",s.cut?name(edit,s.cut)+(s.cut===s.visible?tr(" 優先"," first"):tr(" 保留"," on hold")):tr("自動","Auto")));
      box.append(b);
    }
    const held=notes(edit,cut);
    if(held.length)box.append(el("strong","",tr("保留・短縮中の切替","Pending or shortened transitions")));
    for(const n of held){
      const info=el("div","edge-note"),remove=btn(tr("設定を解除","Clear"),async()=>{
        if(await manualEdit.save(command(edit,"clear-edge",{edge:n.id}),false))closeDlg();
      });
      remove.disabled=!!(state.project?.readonly||footage(edit,n.cut)?.locked||footage(edit,n.to)?.locked);
      info.append(el("span","",reason(edit,n)),remove);box.append(info);
    }
    if((ranges.length||held.length)&&items.length)box.append(el("strong","",tr("表示中の境界","Visible switches")));
    for(const e of [...items,...(cut?[]:edit.gaps)].sort((a,b)=>(a.at??a.start)-(b.at??b.start))){
      const hole=e.at==null;
      const b=btn("",()=>hole?gap(edit,e):dialog(edit,e),hole?"gap":e.effect==="cut"?"":"on");
      b.append(el("small","",at(edit,e.at??e.start)),el("strong","",hole?
        tr("隙間 ","Gap ")+(e.end-e.start)+" f":pair(edit,e)),el("span","",hole?modeName(e.mode):role(edit,e)+" · "+amount(e)));
      box.append(b);
    }
  }
  function nearest(edit,frame){
    const distance=s=>Math.max(0,s.start-frame,frame-s.end+1);
    const s=edit.overlaps.reduce((a,b)=>distance(b)<distance(a)?b:a);
    priority(edit,s);
  }
  function frameInput(parent,id,label,value,min,max){
    const input=field(parent,label,"");
    Object.assign(input,{id,type:"number",min,max,step:1,required:true,value});
    return input;
  }
  function priority(edit,s,selected){
    const panel=openDlg(tr("重なり・表示優先","Overlap priority"));
    const select=field(panel,tr("重なり区間","Overlap"),"","select");
    select.id="overlapRange";
    for(const [i,t] of edit.overlaps.entries()){
      select.append(option(i,range(edit,t)+" · "+t.choices.map(id=>name(edit,id)).join(" / ")+
        (t.cut?" · "+name(edit,t.cut)+tr(" 優先"," first"):"")));
    }
    select.value=edit.overlaps.indexOf(s);
    select.onchange=()=>priority(edit,edit.overlaps[select.selectedIndex]);
    const cards=el("div","priority-cards");panel.append(cards);
    const form=el("div","edge-options");panel.append(form);
    const start=frameInput(form,"priorityStart",tr("開始コマ","Start frame"),s.start,s.start,s.end-1);
    const end=frameInput(form,"priorityEnd",tr("終了コマ（含まない）","End frame (exclusive)"),s.end,s.start+1,s.end);
    const info=el("p","info");panel.append(info);
    const busy=!!state.project?.readonly||!!footage(edit,s.cut)?.locked;
    let cut=s.choices.includes(selected)?selected:s.cut||s.visible;
    if(!s.choices.includes(cut))cut=s.choices[0];
    async function apply(id){
      if(!start.reportValidity()||!end.reportValidity())return;
      if(await manualEdit.save(command(edit,"priority",{cut:id,start:start.valueAsNumber,end:end.valueAsNumber}))){
        closeDlg();manualEdit.seek(start.valueAsNumber);
      }
    }
    const save=btn(tr("この区間で優先","Prioritize range"),()=>apply(cut),"primary");save.id="savePriority";
    const reset=btn(tr("自動に戻す","Reset to auto"),()=>apply(""));reset.id="resetPriority";
    const trim=btn(tr("ここで切り替え…","Cut here…"),()=>{
      const a=s.choices[0],b=s.choices[1];
      splice(edit,s.choices,a,cut!==a?cut:b,start.valueAsNumber);
    });
    trim.id="overlapCut";trim.hidden=s.choices.length<2;
    function update(){
      // A third take, free inset or existing rule can subdivide the two
      // selected clips' overlap. Allow one override across those subdivisions.
      let low=s.start,high=s.end;
      const eligible=t=>t?.choices.length>=2&&t.choices.includes(cut);
      if(eligible(s)){
        const i=edit.overlaps.indexOf(s);
        for(let j=i-1;j>=0&&edit.overlaps[j].end===low&&eligible(edit.overlaps[j]);j--)low=edit.overlaps[j].start;
        for(let j=i+1;j<edit.overlaps.length&&edit.overlaps[j].start===high&&eligible(edit.overlaps[j]);j++)high=edit.overlaps[j].end;
      }
      start.min=low;end.max=high;
      const a=start.valueAsNumber,b=end.valueAsNumber;
      const valid=start.checkValidity()&&end.checkValidity()&&a<b;
      const parts=edit.overlaps.filter(t=>t.start<b&&t.end>a);
      const locked=busy||parts.some(t=>footage(edit,t.cut)?.locked);
      for(const node of cards.children)node.setAttribute("aria-pressed",String(node.dataset.id===cut));
      reset.disabled=locked||!valid||!parts.some(t=>t.cut);
      save.disabled=locked||!valid||!eligible(s)||!!footage(edit,cut)?.locked;
      trim.disabled=!valid;
      info.textContent=(valid?range(edit,{start:a,end:b})+" · "+(b-a)+" f":tr("区間を確認してください","Check the selected range"))+" · "+
        (locked||footage(edit,cut)?.locked?tr("読み取り専用または編集ロック中","Read only or locked"):
        parts.some(t=>t.visible&&!t.choices.includes(t.visible))?tr("自由配置が前面です。優先指定はその下に残ります。","Free footage stays in front. Priority applies underneath."):
        s.cut&&!s.choices.includes(s.cut)?tr("指定先がないため保留中です。","Priority on hold. Target unavailable."):
        tr("指定範囲の外は変わりません。","Outside this range nothing changes."))+
        (low===s.start&&high===s.end?"":" · "+tr("拡張可能 ","Available ")+low+" – "+high+" f");
    }
    for(const id of s.choices){
      const p=footage(edit,id),src=p.preview_source;
      const card=btn("",()=>{cut=id;update();});
      card.dataset.id=id;
      const img=el("img");img.alt="";img.loading="lazy";
      if(src.url)img.src=mediaURL(src.kind==="image"?src.url.replace("/img/","/thumb/"):
        "/thumb/"+(src.mode==="upscale"?"upscaled":"videos")+"/"+src.job+".jpg");
      card.append(img,el("strong","",p.scene),el("small","",[
        s.visible===id?tr("表示中","Visible"):"",s.cut===id?tr("優先","Priority"):"",
        p.locked?tr("ロック","Locked"):""].filter(Boolean).join(" · ")||tr("背面","Behind")));
      cards.append(card);
    }
    start.oninput=end.oninput=update;
    actions(panel,btn(t("cancel"),closeDlg),trim,reset,save);update();
  }

  function splice(edit,ids,first,second,frame){
    const panel=openDlg(tr("同期クリップの切替位置","Synced cut point"));
    const form=el("div","edge-form"),choices=el("div","edge-options"),inputs=el("div","edge-options");
    const info=el("div","info"),screen=el("div","edge-form"),summary=el("div","info");
    form.append(choices,inputs,info,screen,summary);panel.append(form);
    const a=field(choices,tr("前の映像","Before"),"","select"),b=field(choices,tr("後の映像","After"),"","select");
    a.id="spliceFrom";b.id="spliceTo";
    for(const id of ids)for(const n of [a,b])n.append(option(id,name(edit,id)));
    a.value=first;b.value=second;
    const side=field(inputs,tr("調整する端","Trim"),"","select");
    side.id="spliceSide";
    side.append(option("both",tr("両方を揃える","Both edges")),option("left",tr("前の末尾のみ","Previous end only")),
      option("right",tr("後の先頭のみ","Next start only")));
    const pos=frameInput(inputs,"spliceFrame",tr("切替コマ","Cut frame"),frame,0,edit.total);
    let request=0;
    const args=()=>command(edit,"splice",{cut:a.value,to:b.value,side:side.value,at:pos.valueAsNumber});
    const save=btn(tr("切替位置を保存","Save cut point"),async()=>{
      if(await manualEdit.save(args())){closeDlg();manualEdit.seek(pos.valueAsNumber);}
    },"primary");save.id="saveSplice";
    function changed(clamp){
      dispose();screen.replaceChildren();summary.replaceChildren();
      const left=footage(edit,a.value),right=footage(edit,b.value),version=++request;
      const bounds=p=>p.preview_source.kind==="image"?[0,edit.total]:
        [Math.max(0,Math.min(p.start,p.start-p.offset+p.low)),Math.min(edit.total,Math.max(p.end,p.start-p.offset+p.high))];
      const lo=bounds(right)[0],hi=bounds(left)[1];
      pos.min=Math.max(side.value==="right"?0:left.start+1,side.value==="left"?0:lo);
      pos.max=Math.min(side.value==="left"?edit.total:right.end-1,side.value==="right"?edit.total:hi);
      if(clamp)pos.value=Math.max(+pos.min,Math.min(+pos.max,pos.valueAsNumber||0));
      const other=ids.filter(id=>id!==a.value&&id!==b.value).map(id=>name(edit,id));
      info.textContent=tr("指定可能 ","Allowed ")+pos.min+" – "+pos.max+" f"+
        (other.length?tr(" · 変更しない映像 "," · Untouched ")+other.join(" / "):"");
      save.disabled=true;
      if(a.value===b.value||!pos.checkValidity()){
        summary.textContent=tr("異なる2本と範囲内のコマを指定してください。","Select two distinct clips and a frame in range.");return;
      }
      summary.textContent=tr("試写を準備中…","Preparing preview…");
      const cmd=args();
      const timer=setTimeout(async()=>{
        try{
          const plan=await V("edit-plan",cmd);
          if(!form.isConnected||!$("dialog").open||version!==request)return;
          const edge=plan.switches.find(e=>e.at===cmd.at&&e.cut===cmd.cut&&e.to===cmd.to)||
            plan.switches.find(e=>e.at===cmd.at);
          const messages=[...plan.warnings];
          for(const g of plan.gaps)if(g.mode==="empty"&&g.start<=cmd.at&&g.end>=cmd.at)
            messages.push(tr("未配置 ","Unfilled ")+range(plan,g));
          if(edge){
            monitor(screen,plan,edge)(edge.effect,edge.frames);
            messages.unshift(pair(plan,edge)+" · "+at(plan,edge.at)+" · "+amount(edge));
          }else if(!messages.length)messages.push(tr("この位置では表示が切り替わりません。","No visible switch at this frame."));
          summary.textContent=messages.join(" · ");
          save.disabled=!!state.project?.readonly;
        }catch(error){if(form.isConnected&&version===request)summary.textContent=error.message;}
      },120);
      release=()=>clearTimeout(timer);
    }
    for(const n of [a,b,side])n.onchange=()=>changed(true);
    pos.oninput=()=>changed(false);
    inputs.append(btn("−1 f",()=>{pos.stepDown();changed(false);}),btn("+1 f",()=>{pos.stepUp();changed(false);}));
    actions(panel,btn(t("cancel"),closeDlg),save);changed(true);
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
    const quality=new PreviewQuality(stage),mixer=new BoundaryPreview(stage,quality),plates=[mixer.plate(l),mixer.plate(r)];
    mixer.master=activeGlobalColor(edit);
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
    let start,end,frame=e.at,request,last,stamp,from,shown,baseKey,baseMedia;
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
      request=requestAnimationFrame(tick);
      if(last!==side)quality.slot=null;
      if(!quality.begin(frame,fps,player.running))return;
      if(last!==side)plates[1-side].media?.pause?.();
      last=side;
      plate.update(player.position,player.running);
      const src=player.active=plate.media;
      player.colorView=plate.grade||{canvas:{hidden:true}};
      const scale=quality.ratio(mixer.width,mixer.height);
      if(!scale)return;
      if(base.width!==Math.round(mixer.width*scale)||base.height!==Math.round(mixer.height*scale)){
        base.width=Math.round(mixer.width*scale);base.height=Math.round(mixer.height*scale);
        base.dataset.reduced=scale<1?"1":"0";
      }
      const key=[frame,base.width,base.height,plate.grade?.revision,src?.currentTime,src?.naturalWidth,src?.readyState].join("/");
      if((src!==baseMedia||key!==baseKey)&&(!src||!src.seeking&&!(src.readyState<2))){
        mixer.paintSource(base,player.colorView.canvas.hidden?src:player.colorView.canvas);
        baseMedia=src;baseKey=key;
      }
      mixer.draw(player);
      if(bypass.classList.contains("on"))mixer.canvas.hidden=true;
      quality.finish(mixer.canvas.hidden?base:mixer.canvas);
    }
    range.oninput=()=>seek(range.valueAsNumber);
    controls.append(loop,btn("◀ 1f",()=>seek(frame-1)),range,btn("1f ▶",()=>seek(frame+1)),
      btn(tr("境界へ","To cut"),()=>seek(e.at)),bypass,clock,quality.control);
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
    const locked=!!(state.project?.readonly||a?.locked||b?.locked||e.ambiguous), overlap=a&&b&&a.end>b.start;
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
      if(await manualEdit.save(command(edit,"transition",{...address(e),effect:effect.value,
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
          const next=state.edit.switches.find(s=>s.id===e.id);
          manualEdit.seek(next?.at??e.at);
          if(next&&action==="roll")dialog(state.edit,next);
          else closeDlg();
        }
      }
      const synced=edit.automatic&&a.sync&&b.sync;
      const control=synced&&overlap?tr("切替点","Switch"):overlap?tr("前面の端","Front edge"):tr("境界","Cut");
      for(const shift of [-1,1])extra.append(btn(control+(shift<0?" −1 f":" ＋1 f"),
        ()=>apply("roll",{...address(e),shift})));
      if(synced){
        const s=edit.overlaps.find(s=>s.start<=e.at&&e.at<=s.end&&s.choices.includes(a.id)&&s.choices.includes(b.id));
        if(s)extra.append(btn(tr("表示優先…","Priority…"),()=>priority(edit,s)));
        const ids=Array.from(new Set([a.id,b.id,...edit.overlaps.filter(t=>t.start<=e.at&&e.at<=t.end).flatMap(t=>t.choices)]));
        extra.append(btn(tr("切替位置・トリム…","Cut point and trims…"),()=>splice(edit,ids,a.id,b.id,e.at)));
      }
      if(overlap&&!(edit.automatic&&(a.sync||b.sync))){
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
    for(const n of edit.edge_notes)if(n.id===e.id||e.ambiguous&&n.at===e.at)form.append(el("small","warn",reason(edit,n)));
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
          color:tr("カラー","Color"),global_color:tr("全体カラー","Global color"),retro:tr("映像プリセット","Video preset"),effects:tr("エフェクト","Effects"),
          effect:tr("切替","Transition"),timing:tr("尺調整","Timing"),
          freeze:tr("静止","Hold"),format:tr("形式調整","Format")};
        const copies=data.items.filter(x=>!x.reasons.length).length;
        if(data.size)result.append(el("strong","",data.size.join("×")+" · "+data.fps+" fps · "+
          tr("コピー予定 ","Copy ")+copies+tr(" / 変換予定 "," / Encode ")+(data.items.length-copies)));
        for(const problem of data.problems)result.append(el("div","warn",problem));
        for(const item of data.hidden_missing)result.append(el("div","info",tr("非表示の不足素材 ","Missing, not shown ")+item));
        for(const row of data.items)result.append(el("div",row.temporary?"warn":"",[
          row.scene,row.id,row.frames+" f",row.temporary?tr("仮素材","Temporary"):"",
          row.reasons.map(key=>names[key]).join(" + ")||tr("コピー","Copy"),
          row.resize?row.resize.join("×")+" → "+data.size.join("×"):""].filter(Boolean).join(" · ")));
        result.append(el("small","",tr("変換後の映像形式は結合時に再確認します。","Output stream compatibility is verified when joining.")));
      }catch(error){if(version===token)result.textContent=error.message;}
    });
    button.id="checkEditExport";
    panel.append(button,result);
    return active=>{version++;button.hidden=!active;result.replaceChildren();};
  }
  return {dispose,track,row,list,nearest,preflight,reason};
})();
