"use strict";
const sceneColorControls=[
  ["temperature","色温度","Temperature",-150,150],["saturation","彩度","Saturation",-100,100],
  ["hue","色合い","Hue",-180,180],["brightness","明るさ","Brightness",-100,100],
  ["gamma","ガンマ","Gamma",-100,100],["contrast","コントラスト","Contrast",-100,100],
  ["sepia","セピア","Sepia",0,100],
  ["soft_fine","前段ソフト","Fine soft focus",0,100],["soft","ソフトフォーカス","Soft focus",0,100],
  ["vignette","ビネット","Vignette",0,100]
];
const gammaCurves=new Map();
function gradeGamma(ctx,w,h,value){
  if(!gammaCurves.has(value)){
    const exponent=2**(-value/100);
    gammaCurves.set(value,Uint8ClampedArray.from({length:256},(_,i)=>255*(i/255)**exponent));
  }
  const curve=gammaCurves.get(value),frame=ctx.getImageData(0,0,w,h),pixels=frame.data;
  for(let i=0;i<pixels.length;i+=4){
    pixels[i]=curve[pixels[i]];pixels[i+1]=curve[pixels[i+1]];pixels[i+2]=curve[pixels[i+2]];
  }
  ctx.putImageData(frame,0,0);
}
let vignetteMask, dialogColorView;
function loadVignette(){
  if(!vignetteMask){
    vignetteMask=new Image();
    vignetteMask.src="/scene-vignette.png";
  }
  return vignetteMask;
}
const flipHorizontalLabel=()=>tr("左右反転","Flip horizontally");

// The normal, expanded and settings previews use the same renderer. A neutral
// scene displays its original HTML media element without allocating frame buffers.
class SceneColorView {
  constructor(stage,quality=null){
    this.stage=stage;
    this.quality=quality;
    this.revision=0;
    this.canvas=el("canvas","scene-color-layer");this.canvas.hidden=true;
    stage.append(this.canvas);
    this.frame=()=>{this.frameId=null;this.draw();this.schedule();};
    this.changed=()=>{this.draw();this.schedule();};
    this.resize=new ResizeObserver(this.changed);
    // Managed players render both layers on the same clock. A second
    // requestVideoFrameCallback would bypass the playback budget.
    this.events=quality?["load","loadeddata","seeked","error"]:["load","loadeddata","play","pause","seeked","error"];
  }
  setFrame(source,scene,frame,master){
    const window=scene?.window;
    if(!window)frame=this.quality?.playing&&source?.tagName==="VIDEO"?this.quality.sampleFrame:0;
    const key=this.quality?.playing?this.quality.mode+this.quality.level:"";
    if(this.lastScene===scene&&this.lastFrame===frame&&this.lastMaster===master&&this.lastSource===source&&this.lastQuality===key)return;
    this.lastQuality=key;
    this.lastScene=scene;this.lastFrame=frame;this.lastMaster=master;this.lastSource=source;
    this.set(source,scene?clipGrade(scene.color,scene.effects,frame-(window?.start||0),
      window?window.end-window.start-1:0,placementGrade(master,scene.skipGlobal,scene.presetOverride)):{});
  }
  set(source,color={}){
    if(!this.meter&&!Object.keys(color).length)source=null;
    if(this.source===source&&this.color===color)return;
    if(this.source!==source){
      const old=this.source;
      if(old){
        for(const name of this.events)old.removeEventListener(name,this.changed);
        if(this.frameId!=null){
          if(old.cancelVideoFrameCallback)old.cancelVideoFrameCallback(this.frameId);
          else cancelAnimationFrame(this.frameId);
        }
      }
      this.frameId=null;this.source=source;this.canvas.hidden=true;
      if(source){
        this.resize.observe(this.stage);
        for(const name of this.events)source.addEventListener(name,this.changed);
      }else this.resize.disconnect();
    }
    this.color=color;
    if(source)this.changed();
  }
  schedule(){
    if(this.quality)return;
    const v=this.source;
    if(v?.tagName!=="VIDEO"||v.paused||v.ended||this.frameId!=null)return;
    this.frameId=v.requestVideoFrameCallback?v.requestVideoFrameCallback(this.frame):requestAnimationFrame(this.frame);
  }
  draw(){
    const src=this.source,c=this.color;
    if(!src)return;
    const iw=src.videoWidth||src.naturalWidth, ih=src.videoHeight||src.naturalHeight;
    if(!iw||!ih||src.error||src.readyState<2||!this.stage.clientWidth){this.canvas.hidden=true;return;}
    if(this.meter){
      this.meter.camera=c.camera;
      this.meter.measure(src,iw,ih);
    }
    if(!Object.keys(c).length){this.canvas.hidden=true;return;}
    const native=this.stage.classList.contains("native-size");
    const ratio=this.quality?this.quality.ratio(iw,ih):native?1:Math.min(1,devicePixelRatio*this.stage.clientWidth/iw,devicePixelRatio*this.stage.clientHeight/ih);
    const w=Math.max(1,Math.round(iw*ratio)),h=Math.max(1,Math.round(ih*ratio));
    const canvas=this.canvas;
    if(native){
      Object.assign(canvas.style,{width:iw+"px",height:ih+"px",left:src.offsetLeft+"px",top:src.offsetTop+"px"});
    }else if(canvas.style.width)canvas.removeAttribute("style");
    canvas.dataset.reduced=ratio<1?"1":"0";
    if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h;}
    this.paint(canvas,src,c,iw,ih);
    canvas.hidden=false;this.revision++;
  }
  paint(canvas,src,c,iw,ih){
    const {width:w,height:h}=canvas;
    if(c.camera){
      this.crop??=document.createElement("canvas");
      if(this.crop.width!==w||this.crop.height!==h){this.crop.width=w;this.crop.height=h;}
      const ctx=this.crop.getContext("2d"),{zoom,x,y}=c.camera,sw=iw*100/zoom,sh=ih*100/zoom;
      ctx.fillStyle="black";ctx.fillRect(0,0,w,h);
      ctx.drawImage(src,(iw-sw)*x/100,(ih-sh)*y/100,sw,sh,0,0,w,h);
      src=this.crop;iw=w;ih=h;
    }
    const retro=c.master?.retro;
    const direct=retro&&src.tagName==="VIDEO"&&Object.keys(c.master).length===1&&
      Object.keys(c).every(k=>k==="master"||k==="fade");
    if(c.master&&!direct){
      this.local??=document.createElement("canvas");
      if(this.local.width!==w||this.local.height!==h){this.local.width=w;this.local.height=h;}
      this.grade(this.local,src,c,iw,ih);
      this.grade(canvas,this.local,c.master,w,h);
    }else if(!direct)this.grade(canvas,src,c,iw,ih);
    if(retro){
      const image=retroFrame(direct?src:canvas,retro,w,h);
      if(image)canvas.getContext("2d").drawImage(image,0,0,w,h);
      else if(direct)this.grade(canvas,src,c,iw,ih);
    }
    if(c.fade){
      const ctx=canvas.getContext("2d");
      ctx.save();ctx.globalAlpha=Math.abs(c.fade)/100;
      ctx.fillStyle=c.fade<0?"black":"white";ctx.fillRect(0,0,w,h);ctx.restore();
    }
  }
  grade(canvas,src,c,iw,ih){
    const {width:w,height:h}=canvas,ctx=canvas.getContext("2d");
    const filters=[];
    if(c.saturation<0)filters.push("grayscale("+(-c.saturation)+"%)");
    if(c.saturation>0)filters.push("saturate("+(100+c.saturation)+"%)");
    if(c.sepia)filters.push("sepia("+c.sepia+"%)");
    if(c.hue)filters.push("hue-rotate("+c.hue+"deg)");
    if(c.brightness)filters.push("brightness("+(100+c.brightness)+"%)");
    if(c.contrast)filters.push("contrast("+(100+c.contrast)+"%)");
    let picture=src;
    if(src.tagName==="IMG"){
      this.matte??=document.createElement("canvas");
      if(this.matte.width!==w||this.matte.height!==h){this.matte.width=w;this.matte.height=h;}
      const matte=this.matte.getContext("2d");
      matte.fillStyle="black";matte.fillRect(0,0,w,h);matte.drawImage(src,0,0,w,h);
      picture=this.matte;
    }
    if(c.soft_fine){
      this.fineBlur??=new SoftFocus();
      picture=this.fineBlur.render(picture,picture===src?iw:w,picture===src?ih:h,w,h,c.soft_fine/100,.003*Math.min(w,h));
    }
    if(c.soft){
      this.blur??=new SoftFocus();
      picture=this.blur.render(picture,picture===src?iw:w,picture===src?ih:h,w,h,c.soft/100,.012*Math.min(w,h));
    }
    if(c.temperature){
      // Canvas multiply can only attenuate. Normalize the RGB gains to their
      // peak, then restore that gain before applying the other color filters.
      const shift=sceneTemperatureGain*c.temperature, peak=1+Math.abs(shift);
      this.balanced??=document.createElement("canvas");
      if(this.balanced.width!==w||this.balanced.height!==h){this.balanced.width=w;this.balanced.height=h;}
      const balance=this.balanced.getContext("2d");
      balance.drawImage(picture,0,0,w,h);
      balance.save();balance.globalCompositeOperation="multiply";
      const channels=[1+shift,1,1-shift].map(gain=>Math.round(255*gain/peak));
      balance.fillStyle="rgb("+channels.join(",")+")";balance.fillRect(0,0,w,h);balance.restore();
      picture=this.balanced;filters.unshift("brightness("+Math.min(peak,1.3)+")");
    }
    ctx.save();
    if(c.flip_horizontal){ctx.translate(w,0);ctx.scale(-1,1);}
    ctx.globalCompositeOperation="copy";ctx.filter=filters.join(" ")||"none";ctx.drawImage(picture,0,0,w,h);ctx.restore();
    if(c.gamma)gradeGamma(ctx,w,h,c.gamma);
    if(c.vignette){
      loadVignette();
      if(vignetteMask.complete&&vignetteMask.naturalWidth){
        ctx.save();ctx.globalCompositeOperation="multiply";ctx.globalAlpha=c.vignette/100;
        ctx.drawImage(vignetteMask,0,0,w,h);ctx.restore();
      }else if(!vignetteMask.complete){
        vignetteMask.addEventListener("load",this.changed,{once:true});
      }
    }
  }
  close(){
    this.monitor?.close();
    this.meter?.close();
    this.set(null);this.resize.disconnect();vignetteMask?.removeEventListener("load",this.changed);
  }
}
class SoftFocus {
  render(src,iw,ih,w,h,strength,sigma){
    const p=Math.ceil(4*sigma);
    this.padded??=document.createElement("canvas");this.mixed??=document.createElement("canvas");
    if(this.padded.width!==w+2*p||this.padded.height!==h+2*p){
      this.padded.width=w+2*p;this.padded.height=h+2*p;
    }
    if(this.mixed.width!==w||this.mixed.height!==h){this.mixed.width=w;this.mixed.height=h;}
    const edge=this.padded.getContext("2d"), mix=this.mixed.getContext("2d");
    // Repeat the outermost pixels; blurring transparent edges gives a dark border.
    for(const [sx,sw,x,dw] of [[0,1,0,p],[0,iw,p,w],[iw-1,1,p+w,p]])
      for(const [sy,sh,y,dh] of [[0,1,0,p],[0,ih,p,h],[ih-1,1,p+h,p]])
        edge.drawImage(src,sx,sy,sw,sh,x,y,dw,dh);
    mix.drawImage(src,0,0,w,h);
    mix.save();mix.globalAlpha=strength;mix.filter="blur("+sigma+"px)";
    mix.drawImage(this.padded,-p,-p);mix.restore();
    return this.mixed;
  }
}

function colorSliders(sliders,values,sync,display,readonly,meterRow,{controls=sceneColorControls,keepZero=false}={}){
  for(const [key,ja,enLabel,min,max] of controls){
    const row=el("div","color-control"),name=tr(ja,enLabel),label=el("label","",name);
    const slider=el("input"),number=el("input");
    slider.id="grade-"+key;label.htmlFor=slider.id;
    slider.type="range";number.type="number";number.setAttribute("aria-label",name);
    if(key==="temperature")label.title=tr("左は寒色、右は暖色。±100を超えると少し暗くなります","Cool to warm. Above ±100 the picture gets slightly darker.");
    if(key==="saturation")label.title=tr("−100でモノクロ、＋100で彩度2倍","−100 monochrome, +100 double saturation");
    if(key==="soft_fine")label.title=tr("細かな輪郭を先にぼかします。単独でも、下のソフトフォーカスと重ねても使えます。","Softens fine detail first. Use alone or together with Soft focus.");
    if(key==="soft")label.title=tr("広い範囲をぼかします。エフェクトの「ソフト」で変化するのはこちらです。","Wider blur. The Soft focus effect animates this control.");
    for(const input of [slider,number]){
      input.min=min;input.max=max;input.step=1;input.disabled=readonly;input.dataset.color=key;
    }
    function show(){slider.value=number.value=values[key]||0;}
    function change(n){
      if(n||keepZero)values[key]=n;else delete values[key];
      slider.value=n;display();
    }
    slider.oninput=()=>{change(slider.valueAsNumber);show();};
    number.oninput=()=>{if(number.validity.valid&&Number.isInteger(number.valueAsNumber))change(number.valueAsNumber);};
    number.onblur=()=>{
      if(Number.isFinite(number.valueAsNumber)&&!number.validity.valid)
        change(Math.max(min,Math.min(max,Math.round(number.valueAsNumber))));
      show();
    };
    row.append(label,slider,number);sliders.append(row);show();sync.push(show);
    if(key==="temperature"&&meterRow)sliders.append(meterRow);
  }
}

function sceneColorDialog(s,edit=null){
  const owner=pid,original=s.color||{},readonly=!!state.project?.readonly;
  const cuts=edit?edit.cuts.filter(c=>c.preview_source.kind!=="empty"):state.cuts;
  const index=cuts.findIndex(c=>c.id===s.id),prev=cuts[index-1],next=cuts[index+1];
  const panel=openDlg((edit?s.scene+" · ":"")+s.id+" · "+(edit?tr("カラーとエフェクト","Color and effects"):tr("カラー","Color")));
  const layout=el("div","color-editor"),visual=el("div","color-visual"),stage=el("div","preview-stage color-stage");
  const sliders=el("div","color-sliders"),transport=el("div","color-transport"),tools=el("div","color-tools");
  visual.append(stage,transport,tools);layout.append(visual,sliders);panel.append(layout);
  const quality=edit?new PreviewQuality(stage):null;
  const view=new SceneColorView(stage,quality);dialogColorView=view;
  const src=previewSource(s),meterRow=el("div","color-meter"),sync=[];
  const values={...original},fx=structuredClone(s.effects||{}),include=el("input");
  include.type="checkbox";include.checked=!s.skip_global;include.disabled=readonly;
  include.id="applyGlobalColor";include.onchange=()=>display();
  let asset,before=false,saving=false,frame=0,presetEditor;
  function pause(){if(view.monitor)view.monitor.pause();else if(asset?.tagName==="VIDEO")asset.pause();}
  function grade(){
    const override=presetEditor?presetEditor.settings():s.preset_override;
    return before?{}:edit?clipGrade(values,fx,frame,s.end-s.start-1,
      placementGrade(activeGlobalColor(edit),!include.checked,override)):{...values};
  }
  const meter=view.meter=new SceneTemperatureMeter(stage,meterRow,pause);
  const compare=btn("",()=>display(!before));
  function display(raw=false){
    before=raw;
    compare.textContent=before?tr("補正後に戻る","Show edited"):tr("補正前を表示","Show original");
    compare.setAttribute("aria-pressed",String(before));
    meter.setting=before?0:values.temperature;
    meter.flip=!before&&values.flip_horizontal;
    meter.next=0;
    view.set(asset,grade());
  }
  function replace(settings){
    for(const key of Object.keys(values))delete values[key];
    Object.assign(values,settings);for(const update of sync)update();display();
  }
  const png=btn(tr("PNG保存","Save PNG"),async()=>{
    pause();
    const w=asset.videoWidth||asset.naturalWidth,h=asset.videoHeight||asset.naturalHeight;
    if(!w||!h||asset.seeking||asset.readyState<2)throw Error(tr("映像の読み込み中です","Waiting for media"));
    const c=el("canvas");c.width=w;c.height=h;
    const time=Math.round((asset.currentTime||0)*1000),current=grade();
    if(current.vignette||current.master?.vignette)await loadVignette().decode();
    if(dialogColorView!==view)return;
    view.paint(c,asset,current,w,h);
    const blob=await new Promise(resolve=>c.toBlob(resolve,"image/png"));
    if(!blob)throw Error(tr("PNGの作成に失敗しました","Could not create PNG"));
    const a=el("a");a.href=URL.createObjectURL(blob);a.download=s.id+"-"+time+"ms.png";
    a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  });
  png.title=tr("現在の表示を素材の元解像度で保存します","Download the displayed frame at source resolution");
  tools.append(compare,png);
  function videoControls(video){
    video.muted=true;video.playsInline=true;video.preload="auto";
    const seek=el("input","color-seek"),time=el("span","color-time"),play=btn("",()=>{
      if(!video.paused)return pause();
      if(video.currentTime>=last())video.currentTime=0;
      return video.play();
    });
    const fps=Number(src.external?.fps||src.handles?.fps||src.timing_fit?.fps||edit?.cfg.fps||state.video?.cfg?.fps)||24;
    const last=()=>Math.max(0,video.duration-.001);
    function jump(t){
      pause();meter.mode(false);
      if(Number.isFinite(video.duration))video.currentTime=Math.max(0,Math.min(last(),t));
    }
    function step(n,label){
      const b=btn(n<0?"◀|":"|▶",()=>{
        const frame=Math.floor(video.currentTime*fps+.0001)+n;
        // Seek inside the target frame to avoid rounding onto the preceding one.
        jump(frame<=0?0:(frame+.01)/fps);
      });
      b.title=label;b.setAttribute("aria-label",label);return b;
    }
    function update(){
      seek.value=video.currentTime;
      time.textContent=video.currentTime.toFixed(2)+" / "+(video.duration||0).toFixed(2)+" s";
      play.textContent=video.paused?tr("▶ 再生","▶ Play"):tr("Ⅱ 停止","Ⅱ Pause");
    }
    seek.type="range";seek.min=0;seek.max=0;seek.step="any";seek.value=0;
    seek.setAttribute("aria-label",tr("確認フレーム","Preview frame"));
    seek.oninput=()=>jump(Number(seek.value));
    video.onloadedmetadata=()=>{
      seek.max=last();
      if(timelinePreview?.scene?.id===s.id)video.currentTime=Math.min(last(),timelinePreview.active?.currentTime||0);
      update();
    };
    video.onplay=()=>{meter.mode(false);update();};
    video.onpause=video.ontimeupdate=video.onseeked=update;
    transport.append(seek,step(-1,tr("前のコマ","Previous frame")),play,step(1,tr("次のコマ","Next frame")),time);
    update();
  }
  function load(kind,url){
    if(kind==="empty"){
      compare.disabled=png.disabled=meter.pick.disabled=meter.auto.disabled=true;
      stage.append(el("div","preview-blank",tr("画像・動画なし","No visual yet")));return;
    }
    const item=asset=el(kind==="video"?"video":"img");
    stage.prepend(item);
    item.onerror=()=>{
      if(dialogColorView!==view||asset!==item)return;
      view.set(null);item.remove();transport.replaceChildren();asset=null;
      meter.src=null;meter.mode(false);
      load(kind==="video"&&src.fallback?"image":"empty",src.fallback);display();
    };
    if(kind==="video")videoControls(item);
    item.src=mediaURL(url);
  }
  if(edit){
    tools.append(quality.control);
    view.monitor=clipMonitor(s,edit.cfg.fps,stage,transport,(source,index,playing)=>{
      const changed=asset!==source;
      asset=source;frame=index;
      if(!quality.begin(index,edit.cfg.fps,playing,changed))return;
      view.set(source,grade());quality.finish(view.canvas);
    },()=>meter.mode(false));
  }else load(src.kind,src.url);
  colorSliders(sliders,values,sync,display,readonly,meterRow);
  const mirrorLabel=el("label","color-flip"),mirror=el("input");
  mirror.type="checkbox";mirror.disabled=readonly;
  mirror.onchange=()=>{
    if(mirror.checked)values.flip_horizontal=1;else delete values.flip_horizontal;
    display();
  };
  mirrorLabel.append(mirror,flipHorizontalLabel());
  sync.push(()=>{mirror.checked=!!values.flip_horizontal;});
  // In A → B → A, the second part of A follows B even if A is the first
  // item in the placement list. Keep previous/next navigation unchanged.
  const at=edit?Math.floor(timelinePreview.position*edit.cfg.fps+1e-8):0;
  const part=edit?.playback.find(p=>p.placement===s.id&&p.start<=at&&at<p.end)
    ||edit?.playback.find(p=>p.placement===s.id);
  const prior=part&&edit.playback.findLast(p=>p.end<=part.start&&p.placement!==s.id&&["image","video"].includes(p.preview_source.kind));
  const previous=part?cuts.find(c=>c.id===prior?.placement):prev;
  const copy=btn(tr("前のシーンからコピー","Copy previous colors"),()=>{
    if(previous){
      presetEditor?.restore(previous.preset_override);
      replace(previous.color||{});
    }
  });
  copy.disabled=readonly||!previous;
  copy.title=tr("左右反転を含む前のシーンの設定を読み込みます。保存するまで反映されません。",
    "Load all previous scene settings including mirroring. Save to apply.");
  if(edit)copy.title=tr("前の配置からカラー、左右反転、映像プリセットを読み込みます。","Copy colors, mirroring and the video preset from the previous placement.");
  const reset=btn(tr("リセット","Reset"),()=>{presetEditor?.restore();replace({});});
  if(edit)reset.title=tr("個別カラーを初期化し、映像プリセットを全体に合わせます。","Reset colors and follow the global preset.");
  const bottom=el("div","color-tools");bottom.append(mirrorLabel,reset,copy);sliders.append(bottom);
  if(edit){
    const use=el("label","color-flip");use.append(include,tr("全体の基本カラーを適用","Apply global basic color"));
    presetEditor=clipEffectTabs(layout,sliders,use,fx,s.end-s.start-1,display,view.monitor.seek,readonly,meter,edit.cfg.fps,edit,s);
  }
  replace(original);
  async function commit(target){
    if(saving||readonly)return;
    if(owner!==pid)throw Error(tr("プロジェクトが変わりました","Project changed"));
    saving=true;layout.inert=true;footer.inert=true;pause();
    try{
      if(edit){
        const override=presetEditor.settings();
        if(!await saveEditChange({pid:owner,action:"color",cut:s.id,color:values,effects:fx,
          skip_global:!include.checked,preset_override:override===undefined?"inherit":override,
          edit_revision:edit.revision}))return;
      }else await V("scene-color",{pid:owner,cut:s.id,color:values,original});
      await refresh(true);
      if(owner!==pid||dialogColorView!==view)return;
      const scene=target&&(edit?state.edit.cuts:state.cuts).find(c=>c.id===target.id);
      if(scene)sceneColorDialog(scene,edit?state.edit:null);else closeDlg();
    }finally{saving=false;layout.inert=false;footer.inert=false;}
  }
  const back=btn(tr("保存して前へ","Save & previous"),()=>commit(prev));
  const forward=btn(tr("保存して次へ","Save & next"),()=>commit(next));
  const save=btn(t("save"),()=>commit(),"primary");
  reset.disabled=save.disabled=readonly;back.disabled=readonly||!prev;forward.disabled=readonly||!next;
  actions(panel,btn(tr("キャンセル","Cancel"),closeDlg),back,save,forward);
  const footer=panel.lastElementChild;
}
