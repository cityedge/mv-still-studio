"use strict";

// The monitor follows the trimmed placement, including stills, head/tail
// handles, holds and imported loops. Its clock never edits the song playhead.
function clipMonitor(cut,fps,stage,controls,show,resetMeter){
  const {start,end,preview_source:source}=cut,last=end-start-1;
  const scene={source,start:start/fps,end:end/fps};
  const at=Math.floor(timelinePreview.position*fps+1e-8)-start;
  let index=at>=0&&at<=last?at:0,media,url,request,anchor,playing=false;
  const slider=el("input","color-seek"),time=el("span","color-time");
  slider.type="range";slider.min=0;slider.max=last;slider.step=1;
  slider.setAttribute("aria-label",tr("配置内のコマ","Placement frame"));
  const play=btn("",()=>{
    if(playing)return pause();
    if(index===last)index=0;
    resetMeter();playing=true;anchor=performance.now()-index*1000/fps;tick(performance.now(),true);
  });
  function pause(redraw=true){
    const wasPlaying=playing;
    playing=false;cancelAnimationFrame(request);media?.pause?.();
    play.textContent=tr("▶ 再生","▶ Play");
    // Repaint the paused frame at full resolution without starting a seek
    // just before a PNG capture or a white-balance measurement.
    if(redraw&&wasPlaying)show(media,index,false);
  }
  function dispose(){
    if(!media)return;
    media.onloadedmetadata=media.onerror=null;
    media.pause?.();media.removeAttribute("src");media.load?.();media.remove();
  }
  function render(){
    const sample=previewSample(scene,(start+index+.1)/fps);
    if(sample.url!==url){
      dispose();url=sample.url;
      media=el(source.kind==="video"?"video":"img");
      if(source.kind==="video"){
        media.muted=true;media.playsInline=true;media.preload="auto";media.onloadedmetadata=render;
      }
      media.onerror=()=>{pause();time.textContent=tr("素材を読み込めません","Media unavailable");};
      stage.prepend(media);media.src=mediaURL(url);
    }
    if(media.tagName==="VIDEO"&&media.readyState>=1){
      const run=playing&&!sample.hold;
      if(!run)media.pause();
      if(Math.abs(media.currentTime-sample.time)>(run?1.5:.05)/fps)media.currentTime=sample.time;
      if(run&&media.paused)media.play().catch(()=>{});
    }
    slider.value=index;time.textContent=(index+1)+" / "+(last+1)+" f";
    show(media,index,playing);
  }
  function tick(now,initial=false){
    const previous=index;
    index=Math.min(last,Math.max(0,Math.floor((now-anchor)*fps/1000)));
    if(index===last)pause(false);
    else{
      play.textContent=tr("Ⅱ 停止","Ⅱ Pause");
      request=requestAnimationFrame(tick);
    }
    if(initial||index!==previous||!playing)render();
  }
  function seek(n){
    pause(false);resetMeter();index=Math.max(0,Math.min(last,n));render();
  }
  slider.oninput=()=>seek(slider.valueAsNumber);
  controls.append(slider,btn("◀ 1f",()=>seek(index-1)),play,btn("1f ▶",()=>seek(index+1)),time);
  pause();render();
  return {pause,seek,close(){pause(false);dispose();}};
}

function clipEffectTabs(layout,sliders,use,fx,span,display,seek,readonly,meter,fps,edit,cut){
  const settings=el("div","look-settings"),tabs=el("div","look-tabs"),editor=el("div","fx-editor");
  const color=btn(tr("カラー","Color"),()=>select(0));
  const look=btn(tr("映像プリセット","Video presets"),()=>select(1));
  const effects=btn(tr("エフェクト","Effects"),()=>select(2));
  color.id="colorTab";look.id="clipPresetTab";effects.id="effectsTab";
  const presetsUI=presetPanel(look,cut.preset_override,display,edit,readonly);
  const buttons=[color,look,effects],panels=[sliders,presetsUI.panel,editor];
  function select(active){
    meter.mode(false);
    buttons.forEach((button,i)=>{
      button.setAttribute("aria-pressed",i===active);
      panels[i].hidden=i!==active;
    });
  }
  tabs.onkeydown=event=>{
    if(!["ArrowLeft","ArrowRight"].includes(event.key))return;
    event.preventDefault();event.stopPropagation();
    const active=(buttons.indexOf(event.target)+(event.key==="ArrowRight"?1:2))%3;
    select(active);buttons[active].focus();
  };
  tabs.append(...buttons);settings.append(tabs,...panels,use);layout.append(settings);select(0);
  const modes={none:tr("なし","None"),in:tr("先頭","Start"),out:tr("末尾","End"),
    both:tr("先頭 ＋ 末尾","Both ends"),full:tr("全体","Full clip")};
  const names={brightness:tr("明るさ","Brightness"),soft:tr("ソフト","Soft focus"),saturation:tr("彩度","Saturation")};
  const presets={
    zoomIn:{zoomEnd:115},zoomOut:{zoomStart:115},
    left:{xStart:100,xEnd:0},right:{xStart:0,xEnd:100},
    up:{yStart:100,yEnd:0},down:{yStart:0,yEnd:100}
  };
  const cameraOptions={none:modes.none,zoomIn:tr("ズームイン","Zoom in"),zoomOut:tr("ズームアウト","Zoom out"),
    left:tr("左へパン","Pan left"),right:tr("右へパン","Pan right"),up:tr("上へパン","Pan up"),
    down:tr("下へパン","Pan down"),custom:tr("カスタム","Custom")};
  function preset(name,ease="smooth"){
    const zoom=["left","right","up","down"].includes(name)?110:100;
    return {zoomStart:zoom,zoomEnd:zoom,xStart:50,xEnd:50,yStart:50,yEnd:50,ease,...presets[name]};
  }
  function menu(id,label,items,value,change){
    const row=el("label","fx-head",label),node=el("select");
    for(const [k,text] of Object.entries(items))node.append(option(k,text));
    node.id=id;node.value=value;node.disabled=readonly;node.onchange=()=>change(node.value);
    row.append(node);return row;
  }
  function field(id,name,obj,key,lo,hi,range,changed){
    const node=el("input");node.type=range?"range":"number";node.id=id;
    node.min=lo;node.max=hi;node.step=1;node.value=obj[key];node.disabled=readonly;
    node.setAttribute("aria-label",name);node.title=name+" ("+lo+" – "+hi+")";
    const hint=()=>{
      if(key.endsWith("Frames"))node.title=name+" · "+(obj[key]/fps).toFixed(3)+" s";
    };
    hint();
    node.oninput=()=>{
      if(!node.validity.valid||!Number.isInteger(node.valueAsNumber))return;
      obj[key]=node.valueAsNumber;hint();changed?.();update();
    };
    node.onblur=()=>node.value=obj[key];
    return node;
  }
  const timing=el("span","fx-timing");
  const bands=el("div","fx-bands");
  layout.querySelector(".color-seek").after(bands);
  function drawBands(){
    bands.replaceChildren();
    let short=false;
    for(const key of [...Object.keys(names),"camera"]){
      const e=fx[key];
      if(!e)continue;
      const bar=el("div","fx-"+key),title=names[key]||tr("カメラ","Camera");
      bar.title=title;
      function mark(start,end){
        const range=el("span");
        range.style.left=start*100+"%";range.style.width=(end-start)*100+"%";bar.append(range);
      }
      if(key==="camera"||e.mode==="full")mark(0,1);
      else{
        if((e.mode==="out"?0:e.inFrames)+(e.mode==="in"?0:e.outFrames)>span)short=true;
        const {head,tail}=effectLengths(e,span);
        if(!span)mark(0,1);
        if(head)mark(0,head/span);
        if(tail)mark(1-tail/span,1);
      }
      bands.append(bar);
    }
    timing.textContent=short?tr("尺に合わせて短縮中","Shortened to fit"):"";
    effects.classList.toggle("configured",!!Object.keys(fx).length);
  }
  function update(){drawBands();display();}
  const endpoints=el("div","fx-endpoints");
  endpoints.append(btn(tr("先頭へ","To start"),()=>seek(0)),btn(tr("末尾へ","To end"),()=>seek(span)),timing);
  const reset=btn(tr("エフェクトをリセット","Reset effects"),()=>{
    for(const k of Object.keys(fx))delete fx[k];
    draw();update();
  });
  reset.disabled=readonly;
  function draw(){
    editor.replaceChildren(endpoints);
    for(const [key,label] of Object.entries(names)){
      const e=fx[key],prefix="fx-"+key;
      const group=el("div","fx-group");
      const mode=menu(prefix,label,modes,e?.mode||"none",value=>{
        if(value==="none")delete fx[key];
        else{
          const extreme=key==="soft"?100:-100;
          const normal=key==="brightness"?0:Number($("grade-"+key).value);
          fx[key]=e&&value!=="full"&&e.mode!=="full"?{...e,mode:value}:
            {mode:value,start:extreme,end:value==="full"?normal:extreme,inFrames:12,outFrames:12};
        }
        draw();update();
      });
      mode.title=key==="brightness"?tr("−100で黒、0で補正後の色、＋100で白","−100 black, 0 graded, +100 white"):
        key==="soft"?tr("0でオフ、100で最大。前段ソフトは変化しません","0 off, 100 maximum. Fine soft focus stays constant."):
        tr("−100で白黒、0で元の彩度","−100 monochrome, 0 source saturation");
      group.classList.add("fx-"+key);
      group.append(mode);editor.append(group);
      if(!e)continue;
      for(const first of [true,false]){
        if(e.mode===(first?"out":"in"))continue;
        const k=first?"start":"end",text=first?tr("開始","Start"):tr("終了","End"),row=el("div","fx-line");
        const id=prefix+"-"+k,name=label+" "+text,min=key==="soft"?0:-100;
        const range=field(id+"Slider",name,e,k,min,100,true,()=>number.value=e[k]);
        const number=field(id,name,e,k,min,100,false,()=>range.value=e[k]);
        row.append(el("span","",text),range,number);
        if(e.mode!=="full")row.append(field(id+"Frames",name+tr(" フレーム"," frames"),e,
          first?"inFrames":"outFrames",1,9999,false),el("span","","f"));
        group.append(row);
      }
    }
    const c=fx.camera,group=el("div","fx-group");
    const selected=c?Object.keys(presets).find(name=>Object.entries(preset(name,c.ease)).every(([k,v])=>c[k]===v))||"custom":"none";
    const camera=menu("fx-camera",tr("カメラ","Camera"),cameraOptions,selected,value=>{
      if(value==="none")delete fx.camera;
      else if(!c||value!=="custom")fx.camera=preset(value,c?.ease);
      draw();if(value==="custom")$("fx-camera").value=value;
      update();
    });
    group.classList.add("fx-camera");
    editor.append(group);group.append(camera);
    if(c){
      const grid=el("div","fx-camera-grid");
      grid.append(el("span","","%"),el("span","",tr("開始","Start")),el("span","",tr("終了","End")));
      for(const [key,label] of [["zoom",tr("拡大率","Zoom")],["x",tr("X位置","X")],["y",tr("Y位置","Y")]]){
        grid.append(el("span","",label));
        for(const end of ["Start","End"]){
          const k=key+end,z=key==="zoom";
          grid.append(field("fx-"+k,label+" "+(end==="Start"?tr("開始","Start"):tr("終了","End")),
            c,k,z?100:0,z?400:100,false,()=>$("fx-camera").value="custom"));
        }
      }
      group.append(grid,menu("fx-ease",tr("動き","Motion"),{smooth:tr("なめらか","Smooth"),linear:tr("等速","Linear")},
        c.ease,value=>{c.ease=value;update();}));
    }
    editor.append(reset);
  }
  draw();drawBands();
  return presetsUI;
}

function globalColorCommand(edit,changes){
  return {action:"global-color",pid,edit_revision:edit.revision,
    global_color_revision:edit.global_color_revision,...changes};
}

function globalColorButton(edit,readonly){
  const group=el("div","global-color-control"),toggle=el("input");
  const configured=!!activeGlobalColor({...edit,global_enabled:true});
  toggle.id="globalColorEnabled";toggle.type="checkbox";toggle.checked=!!activeGlobalColor(edit);
  toggle.disabled=readonly||!configured;
  toggle.title=tr("全体の基本カラーと映像プリセットを切り替えます。クリップ単位の指定は残ります。","Toggle global color and presets. Clip presets remain active.");
  toggle.setAttribute("aria-label",toggle.title);
  toggle.onchange=()=>perform(async()=>{
    const enabled=toggle.checked;toggle.checked=!enabled;toggle.disabled=true;
    try{await manualEdit.save(globalColorCommand(edit,{color:edit.global_color,enabled}),false);}
    finally{toggle.disabled=readonly||!configured;}
  });
  const open=btn(tr("全体カラー","Global color"),()=>globalColorDialog(edit),configured?"on":"");
  open.id="globalColor";open.disabled=readonly;
  group.append(toggle,open);return group;
}

// As in ExpandedPreview, move the actual preview into the dialog. Preserve
// the live media clock, grades and transitions without building another player.
function globalColorDialog(edit){
  const owner=pid,p=timelinePreview;
  const panel=openDlg(tr("全体カラー","Global color")),layout=el("div","color-editor global-editor");
  const visual=el("div","color-visual"),sliders=el("div","color-sliders"),tools=el("div","color-tools");
  const current=el("div","global-current"),status=el("span"),label=el("span");
  const values={...edit.global_color},sync=[];
  const basic=el("input"),useBasic=el("label","color-flip");
  basic.id="globalBasicEnabled";basic.type="checkbox";basic.checked=edit.basic_enabled!==false;
  basic.onchange=()=>change();
  useBasic.append(basic,tr("基本カラーを適用","Apply basic color"));
  let before=false;
  const preview={master:null,label(scene,text){
    label.textContent=text;
    const override=scene?.presetOverride;
    const missing=placementGrade(preview.master,scene?.skipGlobal,override)?.retro&&retroFrame.unavailable;
    const notes=[];
    if(before)notes.push(tr("全体カラーなし","Global color off"));
    else if(scene?.skipGlobal)notes.push(tr("基本カラー除外","Basic color excluded"));
    if(missing)notes.push(tr("WebGL 2が使えないため映像プリセットを省略","Preset skipped · WebGL 2 unavailable"));
    else if(override!==undefined&&override!=="inherit")
      notes.push(retroActive(override)?tr("個別 · ","Clip · ")+presetTitle(override):tr("プリセットなし","No preset"));
    status.textContent=notes.join(" · ")||tr("調整中","Preview");
    status.classList.toggle("warn",!!(notes.length&&!before||missing));
  }};
  p.gradePreview=preview;
  current.append(status,label);visual.append(current,p.body,tools);
  layout.append(visual);panel.append(layout);
  function redraw(){
    preview.master=before?null:globalGrade(basic.checked?{...values}:null,retro.settings());
    p.transitions.master=preview.master;
    p.display(true,false);p.paint();
  }
  dialogColorView={close(){
    p.pause();p.gradePreview=null;
    p.root.append(p.body,p.audio);
    p.transitions.master=activeGlobalColor(p.latest?.edit);
    p.display(true,false);p.paint();
  }};
  function jump(delta){
    const items=p.scenes.filter(s=>["video","image"].includes(s.source.kind));
    const target=delta<0?items.filter(s=>s.start<(p.scene?.start??p.position)).at(-1):items.find(s=>s.start>p.position);
    if(target)p.seek(target.start,false);
  }
  const compare=btn("",()=>{
    before=!before;showCompare();redraw();
  });
  function showCompare(){
    compare.textContent=before?tr("全体カラーに戻る","Show global color"):tr("全体カラー適用前を表示","Bypass global color");
    compare.setAttribute("aria-pressed",String(before));
  }
  compare.id="globalCompare";showCompare();
  tools.append(btn(tr("前のカット","Previous cut"),()=>jump(-1)),btn(tr("次のカット","Next cut"),()=>jump(1)),compare);
  function change(){before=false;showCompare();redraw();}
  const retro=globalColorTabs(layout,sliders,edit.retro,change);
  sliders.append(useBasic);
  colorSliders(sliders,values,sync,change,false);
  sliders.append(btn(tr("リセット","Reset"),()=>{
    for(const k of Object.keys(values))delete values[k];
    for(const show of sync)show();basic.checked=true;change();
  }));
  const controller=dialogColorView;
  const save=btn(tr("適用して保存","Apply and save"),async()=>{
    p.pause();layout.inert=true;
    try{
      if(pid!==owner||!await saveEditChange(globalColorCommand(edit,{
        color:values,basic_enabled:basic.checked,retro:retro.settings(),enabled:true})))return;
      if(dialogColorView===controller)closeDlg();
      if(pid===owner)await refresh(true);
    }finally{layout.inert=false;}
  },"primary");
  actions(panel,btn(tr("キャンセル","Cancel"),closeDlg),save);
  redraw();
}
