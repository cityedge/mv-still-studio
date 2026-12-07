"use strict";
const sceneColorControls=[
  ["mono","モノクロ","Monochrome",0,100],["sepia","セピア","Sepia",0,100],
  ["temperature","色温度（← 寒色 ／ 暖色 →）","Temperature (← Cool / Warm →)",-100,100],
  ["hue","色合い","Hue",-180,180],["brightness","明るさ","Brightness",-100,100],
  ["contrast","コントラスト","Contrast",-100,100],["soft","ソフトフォーカス","Soft focus",0,100],
  ["vignette","ビネット","Vignette",0,100]
];
let vignetteMask, dialogColorView;
const flipHorizontalLabel=()=>tr("左右反転","Flip horizontally");

// The normal, expanded and settings previews use the same renderer. A neutral
// scene displays its original HTML media element without allocating frame buffers.
class SceneColorView {
  constructor(stage){
    this.stage=stage;
    this.revision=0;
    this.canvas=el("canvas","scene-color-layer");this.canvas.hidden=true;
    stage.append(this.canvas);
    this.frame=()=>{this.frameId=null;this.draw();this.schedule();};
    this.changed=()=>{this.draw();this.schedule();};
    this.resize=new ResizeObserver(this.changed);
    this.events=["load","loadeddata","play","pause","seeked","error"];
  }
  set(source,color={}){
    if(!Object.keys(color).length)source=null;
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
    const v=this.source;
    if(v?.tagName!=="VIDEO"||v.paused||v.ended||this.frameId!=null)return;
    this.frameId=v.requestVideoFrameCallback?v.requestVideoFrameCallback(this.frame):requestAnimationFrame(this.frame);
  }
  draw(){
    const src=this.source,c=this.color;
    if(!src)return;
    const iw=src.videoWidth||src.naturalWidth, ih=src.videoHeight||src.naturalHeight;
    if(!iw||!ih||src.error||src.readyState<2||!this.stage.clientWidth){this.canvas.hidden=true;return;}
    const native=this.stage.classList.contains("native-size");
    const ratio=native?1:Math.min(1,devicePixelRatio*this.stage.clientWidth/iw,devicePixelRatio*this.stage.clientHeight/ih);
    const w=Math.max(1,Math.round(iw*ratio)),h=Math.max(1,Math.round(ih*ratio));
    const canvas=this.canvas;
    if(native){
      Object.assign(canvas.style,{width:iw+"px",height:ih+"px",left:src.offsetLeft+"px",top:src.offsetTop+"px"});
    }else if(canvas.style.width)canvas.removeAttribute("style");
    if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h;}
    const ctx=canvas.getContext("2d");
    const filters=[];
    if(c.mono)filters.push("grayscale("+c.mono+"%)");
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
    if(c.soft){
      this.blur??=new SoftFocus();
      picture=this.blur.render(picture,picture===src?iw:w,picture===src?ih:h,w,h,c.soft/100,.012*Math.min(w,h));
    }
    if(c.temperature){
      // Canvas multiply can only attenuate. Normalize the RGB gains to their
      // peak, then restore that gain before applying the other color filters.
      const shift=.003*c.temperature, peak=1+Math.abs(shift);
      this.balanced??=document.createElement("canvas");
      if(this.balanced.width!==w||this.balanced.height!==h){this.balanced.width=w;this.balanced.height=h;}
      const balance=this.balanced.getContext("2d");
      balance.drawImage(picture,0,0,w,h);
      balance.save();balance.globalCompositeOperation="multiply";
      const channels=[1+shift,1,1-shift].map(gain=>Math.round(255*gain/peak));
      balance.fillStyle="rgb("+channels.join(",")+")";balance.fillRect(0,0,w,h);balance.restore();
      picture=this.balanced;filters.unshift("brightness("+peak+")");
    }
    ctx.save();
    if(c.flip_horizontal){ctx.translate(w,0);ctx.scale(-1,1);}
    ctx.globalCompositeOperation="copy";ctx.filter=filters.join(" ")||"none";ctx.drawImage(picture,0,0,w,h);ctx.restore();
    if(c.vignette){
      if(!vignetteMask){vignetteMask=new Image();vignetteMask.src="/scene-vignette.png";}
      if(vignetteMask.complete&&vignetteMask.naturalWidth){
        ctx.save();ctx.globalCompositeOperation="multiply";ctx.globalAlpha=c.vignette/100;
        ctx.drawImage(vignetteMask,0,0,w,h);ctx.restore();
      }else if(!vignetteMask.complete){
        vignetteMask.addEventListener("load",this.changed,{once:true});
      }
    }
    canvas.hidden=false;this.revision++;
  }
  close(){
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

function sceneColorDialog(s){
  const owner=pid, original=s.color||{}, values={...original}, readonly=!!state.project?.readonly;
  const panel=openDlg(s.id+" · "+tr("カラー","Color"));
  const src=previewSource(s), layout=el("div","color-editor"), sliders=el("div","color-sliders");
  const visual=el("div"), stage=el("div","preview-stage color-stage");
  visual.append(stage);layout.append(visual,sliders);panel.append(layout);
  const view=new SceneColorView(stage);dialogColorView=view;
  let asset;
  function display(){
    view.set(asset,{...values});
  }
  if(src.kind==="video"||src.kind==="image"){
    asset=el(src.kind==="video"?"video":"img");stage.prepend(asset);
    asset.onerror=()=>{
      if(asset.tagName==="VIDEO"&&src.fallback){
        asset.remove();asset=el("img");stage.prepend(asset);asset.src=mediaURL(src.fallback);display();
      }else{view.set(null);stage.textContent=tr("素材を読み込めません","Media unavailable");}
    };
    if(src.kind==="video"){
      asset.muted=true;asset.playsInline=true;asset.preload="auto";
      const video=asset,seek=el("input","color-seek");seek.type="range";seek.min=0;seek.max=0;seek.step="any";seek.value=0;
      seek.setAttribute("aria-label",tr("確認フレーム","Preview frame"));
      video.onloadedmetadata=()=>{
        seek.max=Math.max(0,video.duration-.001);
        if(timelinePreview?.scene?.id===s.id)video.currentTime=Math.min(Number(seek.max),timelinePreview.active?.currentTime||0);
      };
      seek.oninput=()=>{video.currentTime=Number(seek.value);};
      video.ontimeupdate=()=>{seek.value=video.currentTime;};
      visual.append(seek);
    }
    asset.src=mediaURL(src.url);
  }else stage.append(el("div","preview-blank",tr("画像・動画なし","No visual yet")));
  const mirror=el("input"),mirrorLabel=el("label","checkline");
  mirror.type="checkbox";mirror.disabled=readonly;mirror.checked=!!values.flip_horizontal;
  mirror.onchange=()=>{
    if(mirror.checked)values.flip_horizontal=1;else delete values.flip_horizontal;
    display();
  };
  mirrorLabel.append(mirror,flipHorizontalLabel());sliders.append(mirrorLabel);
  const knobs=[()=>{mirror.checked=!!values.flip_horizontal;}];
  for(const [key,ja,label,min,max] of sceneColorControls){
    const row=el("label","color-control"),slider=el("input"),output=el("output");
    slider.type="range";slider.min=min;slider.max=max;slider.step=1;slider.disabled=readonly;slider.dataset.color=key;
    const show=()=>{slider.value=values[key]||0;output.value=slider.value+(key==="hue"?"°":"%");};
    slider.oninput=()=>{const n=Number(slider.value);if(n)values[key]=n;else delete values[key];show();display();};
    row.append(el("span","",tr(ja,label)),slider,output);sliders.append(row);show();knobs.push(show);
  }
  display();
  const reset=btn(tr("すべて元に戻す","Reset all to neutral"),()=>{
    for(const key of Object.keys(values))delete values[key];knobs.forEach(show=>show());display();
  });
  const save=btn(t("save"),async()=>{
    if(owner!==pid)throw Error(tr("プロジェクトが変わりました","Project changed"));
    await V("scene-color",{pid:owner,cut:s.id,color:values,original});closeDlg();await refresh(true);
  },"primary");
  reset.disabled=save.disabled=readonly;actions(panel,reset,btn(t("cancel"),closeDlg),save);
}
