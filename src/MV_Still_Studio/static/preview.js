"use strict";
let timelinePreview=null;
function updatePreview() {
  if(typeof requestAnimationFrame!=="function") return;
  if(!editMode){
    if(timelinePreview?.latest&&timelinePreview.latest.pid!==pid)timelinePreview.clear();
    return;
  }
  generatedLayout=generationLayout(state);
  if(!generatedLayout)rawPreview=false;
  if(!timelinePreview)timelinePreview=new TimelinePreview($("preview"));
  if(!manualEdit.dragging)timelinePreview.update(previewWorkspace(state));
}
// One preference per browser. Every player measures only its own playback.
const previewQualityKey="studio:preview-quality";
let previewQualityMode="auto";
try{
  const value=localStorage.getItem(previewQualityKey);
  if(["high","light"].includes(value))previewQualityMode=value;
}catch{}
class PreviewQuality extends PreviewBudget {
  constructor(stage){
    super();
    this.stage=stage;this.playing=false;
    this.control=el("label","preview-quality-control");
    this.caption=el("span");
    this.select=el("select","preview-quality");
    this.select.append(option("auto",""),option("high",""),option("light",""));
    this.control.append(this.caption,this.select);
    this.badge=el("span","preview-quality-status");this.badge.hidden=true;
    stage.append(this.badge);
    this.select.onchange=()=>{
      previewQualityMode=this.select.value;
      try{localStorage.setItem(previewQualityKey,previewQualityMode);}catch{}
      for(const item of document.querySelectorAll("select.preview-quality"))item.value=previewQualityMode;
    };
    this.labels();
  }
  labels(){
    this.caption.textContent=tr("画質","Quality");
    this.select.setAttribute("aria-label",tr("プレビュー画質","Preview quality"));
    this.control.title=tr("再生中の表示だけを調整します。停止時は原寸で描画し、MP4の画質は変わりません。",
      "Affects playback only. Paused frames use full resolution. MP4 output is unchanged.");
    const [auto,high,light]=this.select.options;
    auto.textContent=tr("自動","Auto");high.textContent=tr("高画質","High");light.textContent=tr("軽量","Light");
    this.select.value=previewQualityMode;
  }
  follow(video){
    if(video===this.video)return;
    if(this.callback!=null)this.video.cancelVideoFrameCallback(this.callback);
    this.video=video;this.callback=this.mediaTime=null;
    // A cut restarts media timestamps but the load measurement must span
    // consecutive short shots so quality can recover after a heavy sequence.
    this.slot=null;
    if(!video)return;
    const presented=(_,metadata)=>{
      if(video!==this.video)return;
      this.mediaTime=metadata.mediaTime;
      this.callback=video.requestVideoFrameCallback(presented);
    };
    this.callback=video.requestVideoFrameCallback(presented);
  }
  begin(frame,fps,playing,force=false,video=null){
    this.fps=fps;
    if(this.playing!==playing||this.mode!==previewQualityMode){
      this.playing=playing;this.reset(previewQualityMode);
      this.badge.hidden=true;
    }
    // A decoded video frame can arrive just after a song-clock tick. Outside
    // blends, prefer the new picture to painting the previous one twice.
    this.follow(playing&&video?.requestVideoFrameCallback?video:null);
    if(this.mediaTime!=null&&Math.abs(video.currentTime-this.mediaTime)<.15)
      frame=Math.round(this.mediaTime*fps);
    this.sampleFrame=frame;
    this.started=performance.now();
    return !playing||this.accept(frame,this.started,force);
  }
  ratio(w,h){
    if(!this.playing||this.mode==="high")return 1;
    const stage=this.stage,native=stage.classList.contains("native-size");
    const fit=native?1:Math.min(devicePixelRatio*stage.clientWidth/w,devicePixelRatio*stage.clientHeight/h);
    return this.scale(w,h,fit,!!stage.closest(".expanded-preview"));
  }
  finish(canvas){
    if(!this.playing)return;
    const full=!canvas||canvas.hidden||this.mode==="high";
    const reduced=!full&&(this.stride>1||canvas.dataset.reduced==="1");
    if(this.badge.hidden!==!reduced)this.badge.hidden=!reduced;
    if(reduced){
      const rate=this.stride>1?" · "+Number((this.fps/this.stride).toFixed(1))+" fps":"";
      const text=tr("軽量表示","Reduced")+rate;
      if(this.badge.textContent!==text)this.badge.textContent=text;
      const size=canvas.width+" × "+canvas.height+tr("（fpsは描画目標）"," (fps is a target)");
      if(this.badge.title!==size)this.badge.title=size;
    }
    const now=performance.now(),stride=this.stride;
    this.sample(now-this.started,now,this.fps);
    if(stride!==this.stride)this.slot=Math.floor(this.sampleFrame/this.stride);
  }
}

// Neighbouring footage has independent players so a seek cannot move the main video.
class BoundaryPreview {
  constructor(stage,quality){
    this.quality=quality;
    this.stage=stage;this.canvas=el("canvas","scene-color-layer boundary-layer");
    this.canvas.hidden=true;stage.append(this.canvas);
    this.foreground=document.createElement("canvas");this.edges=[];
  }
  disposePlates(plates){
    for(const plate of plates){
      plate.grade?.close();
      const v=plate.media;
      if(v){v.onloadedmetadata=v.onerror=null;if(v.tagName==="VIDEO"){v.removeAttribute("src");v.load();}}
    }
  }
  releasePlates(){
    this.disposePlates(this.plates||[]);
    this.plates=[];this.edge=null;this.canvas.hidden=true;this.lastKey="";
  }
  reset(){this.releasePlates();this.edges=[];}
  configure(scenes,cfg){
    this.reset();this.fps=Number(cfg.fps)||24;
    [this.width,this.height]=cfg.canvas_size||[cfg.width||896,cfg.height||512].map(n=>Math.floor(n/64)*64);
    for(let i=0;i+1<scenes.length;i++){
      const left=scenes[i],right=scenes[i+1],b=left.boundary;
      if(!b||b.effect==="cut"||b.to!==right.id||left.end!==right.start)continue;
      const at=Math.round(left.end*this.fps),start=at-Math.floor(b.frames/2);
      this.edges.push({left,right,at,start,end:start+b.frames,effect:b.effect});
    }
  }
  plate(scene){
    const plate={media:null,grade:null},source=scene.source;
    const load=(kind,url)=>{
      const previous=plate.media;
      if(previous?.tagName==="VIDEO"){
        previous.onloadedmetadata=previous.onerror=null;previous.pause();previous.removeAttribute("src");previous.load();
      }
      const m=plate.media=el(kind==="video"?"video":"img");
      if(Object.keys(scene.color).length||scene.window||this.master||retroActive(scene.presetOverride)){
        plate.grade??=new SceneColorView(this.stage,this.quality);
        plate.grade.canvas.remove();
      }
      if(kind==="video"){
        m.preload="auto";m.muted=true;m.playsInline=true;
        m.onloadedmetadata=()=>{m.currentTime=plate.time;};
        if(source.fallback)m.onerror=()=>load("image",source.fallback);
      }
      m.src=mediaURL(url);
    };
    plate.update=(songTime,running)=>{
      const sample=previewSample(scene,songTime);
      plate.time=sample.time;
      if(plate.url!==sample.url){
        plate.url=sample.url;
        if(sample.url)load(source.kind,sample.url);
      }
      const m=plate.media;
      if(m&&this.master&&!plate.grade){
        plate.grade=new SceneColorView(this.stage,this.quality);plate.grade.canvas.remove();
      }
      plate.grade?.setFrame(m,scene,Math.floor(songTime*this.fps+1e-8),this.master);
      if(!m||m.tagName!=="VIDEO"||m.readyState<1)return;
      const play=running&&!sample.hold;
      if(!play)m.pause();
      const tolerance=play&&!m.paused?Math.max(.14,1.5/this.fps):.45/this.fps;
      if(!m.seeking&&Math.abs(m.currentTime-sample.time)>tolerance)m.currentTime=sample.time;
      // A seek can synchronously drop readyState below HAVE_CURRENT_DATA.
      // Queue play now, or slow draws keep seeking a paused plate forever.
      if(play&&m.paused)m.play().catch(()=>{});
    };
    return plate;
  }
  paintSource(canvas,source){
    const ctx=canvas.getContext("2d"),w=canvas.width,h=canvas.height;
    ctx.fillStyle="black";ctx.fillRect(0,0,w,h);
    if(!source||source.seeking||source.readyState<2||source.error)return;
    const iw=source.videoWidth||source.naturalWidth||source.width,ih=source.videoHeight||source.naturalHeight||source.height;
    if(!iw||!ih)return;
    const scale=(this.cover?Math.max:Math.min)(w/iw,h/ih)*(this.zoom||1);
    ctx.drawImage(source,(w-iw*scale)/2,(h-ih*scale)/2,iw*scale,ih*scale);
  }
  draw(player){
    if(!this.edges.length)return;
    const frame=Math.floor(player.position*this.fps+1e-8);
    // Warm the next boundary during ordinary playback and after direct seeks.
    const edge=this.edges.find(e=>e.end>frame&&e.start<=frame+this.fps);
    const dip=edge?.effect==="fade_white"||edge?.effect==="fade_black";
    if(this.edge!==edge){
      this.releasePlates();this.edge=edge;
      if(edge&&!dip){
        this.plates=[this.plate(edge.left),this.plate(edge.right)];
        this.plates[0].update((edge.at+.5)/this.fps,false);
        this.plates[1].update((edge.start+.5)/this.fps,false);
      }
    }
    if(!edge||frame<edge.start){this.canvas.hidden=true;return;}
    const outgoing=frame<edge.at,plate=this.plates[outgoing?1:0];
    plate?.update((frame+.5)/this.fps,player.running&&!player.buffering);
    const m=plate?.media;
    const live=(!player.image.hidden?player.image:player.active);
    const still=plate?.grade&&!plate.grade.canvas.hidden?plate.grade.canvas:m;
    const moving=player.colorView.canvas.hidden?live:player.colorView.canvas;
    const native=this.stage.classList.contains("native-size");
    const zoom=native?Math.min((live?.videoWidth||live?.naturalWidth||this.width)/this.width,
      (live?.videoHeight||live?.naturalHeight||this.height)/this.height):1;
    const fullW=Math.round(this.width*zoom),fullH=Math.round(this.height*zoom);
    const scale=this.quality.ratio(fullW,fullH);
    const w=Math.max(1,Math.round(fullW*scale)),h=Math.max(1,Math.round(fullH*scale));
    if(!scale)return;
    if((m&&!m.error&&(m.seeking||m.readyState<2||m.tagName==="IMG"&&!m.naturalWidth))||
       (live&&!live.error&&(live.seeking||live.readyState<2||live.tagName==="IMG"&&!live.naturalWidth))){
      this.lastKey="";return;
    }
    const key=[frame,w,h,native,plate?.grade?.revision,player.colorView.revision,
      !!plate?.grade?.canvas.hidden,player.colorView.canvas.hidden,live?.currentTime,m?.currentTime].join("/");
    if(key===this.lastKey&&!this.canvas.hidden)return;
    this.lastKey=key;
    if(native){
      Object.assign(this.canvas.style,{width:fullW+"px",height:fullH+"px",left:(live?.offsetLeft||0)+"px",top:(live?.offsetTop||0)+"px"});
    }else if(this.canvas.style.width)this.canvas.removeAttribute("style");
    this.canvas.dataset.reduced=scale<1?"1":"0";
    for(const c of [this.canvas,this.foreground]){if(c.width!==w)c.width=w;if(c.height!==h)c.height=h;}
    const ctx=this.canvas.getContext("2d"),p=(frame-edge.start+.5)/(edge.end-edge.start);
    const peak=outgoing?(frame-edge.start+.5)/(edge.at-edge.start+.5):1-(frame-edge.at)/(edge.end-edge.at-.5);
    if(dip){
      this.paintSource(this.canvas,moving);
      ctx.save();ctx.globalAlpha=peak;ctx.fillStyle=edge.effect==="fade_white"?"white":"black";
      ctx.fillRect(0,0,w,h);ctx.restore();this.canvas.hidden=false;return;
    }
    this.paintSource(this.canvas,outgoing?moving:still);
    this.paintSource(this.foreground,outgoing?still:moving);
    ctx.save();
    if(edge.effect==="fade"||edge.effect==="fade_blur")ctx.globalAlpha=p;
    else if(edge.effect==="center_open"){ctx.beginPath();ctx.rect((1-p)*w/2,0,p*w,h);ctx.clip();}
    else{
      const [kind,direction]=edge.effect.split("_"),remaining=1-p;
      const x=direction==="left"?w*remaining:direction==="right"?-w*remaining:0;
      const y=direction==="up"?h*remaining:direction==="down"?-h*remaining:0;
      if(kind==="wipe"){ctx.beginPath();ctx.rect(x,y,w,h);ctx.clip();}
      else if(kind==="push"){
        // Use one integer seam for both pictures so they stay edge to edge.
        const dx=Math.round(x),dy=Math.round(y);
        const exitX=dx+(direction==="left"?-w:direction==="right"?w:0);
        const exitY=dy+(direction==="up"?-h:direction==="down"?h:0);
        ctx.drawImage(this.canvas,exitX,exitY);ctx.translate(dx,dy);
      }else ctx.translate(x,y);
    }
    ctx.drawImage(this.foreground,0,0);ctx.restore();
    if(edge.effect==="fade_blur"){
      this.blur??=new SoftFocus();
      ctx.drawImage(this.blur.render(this.canvas,w,h,w,h,peak,.018*Math.min(w,h)),0,0);
    }
    this.canvas.hidden=false;
  }
}
class TimelinePreview {
  constructor(root,delivery=false) {
    this.delivery=delivery;
    this.root=root;this.position=0;this.duration=0;this.scenes=[];this.running=false;this.buffering=false;
    this.signature="";this.mediaKey="";this.active=null;this.stamp=performance.now();
    const head=el("div","preview-head");
    this.current=el("span","preview-current");
    this.edited=btn("",()=>switchMonitor(false));this.edited.id="showEdit";
    this.raw=btn("",()=>switchMonitor(true));this.raw.id="showGenerated";
    this.expand=btn("",()=>{if(!this.expander)this.expander=new ExpandedPreview(this);this.expander.open();});this.expand.id="expandPreview";
    if(!delivery){
      this.generate=$("generatePreviewVideo");this.generate.onclick=confirmPreviewVideo;
      this.exportResults=$("previewVideoResults");this.exportResults.onclick=()=>perform(previewExportsDialog);
    }
    head.append(this.edited,this.raw,this.current);
    this.stage=el("div","preview-stage");this.image=el("img");this.image.hidden=true;
    this.image.onerror=()=>{this.imageError=true;this.image.hidden=true;this.blank.hidden=false;this.paint();};
    this.blank=el("div","preview-blank");this.stage.append(this.image,this.blank);
    this.videos=[0,1].map(()=>{
      const v=el("video");v.muted=true;v.playsInline=true;v.preload="auto";v.hidden=true;v.loop=false;
      v.onloadedmetadata=()=>{if(v===this.active) this.syncVideo(true);};
      v.oncanplay=v.onseeked=()=>{if(v===this.active&&v.readyState>=2) {this.setBuffer(false);this.syncVideo();}};
      v.onwaiting=()=>{if(v===this.active&&this.running&&v.currentTime<v.duration-.06) this.setBuffer(true);};
      v.onerror=()=>{v.dataset.failed="1";if(v===this.active) this.videoError();};
      this.stage.append(v);return v;
    });
    this.quality=new PreviewQuality(this.stage);
    this.colorView=new SceneColorView(this.stage,this.quality);
    this.transitions=new BoundaryPreview(this.stage,this.quality);
    this.audio=el("audio");this.audio.preload="auto";
    this.audio.onloadedmetadata=()=>{
      if(!this.latest)return;
      if(!delivery&&editMode&&rawPreview&&this.audio.duration>generatedLayout.duration+.001)draw();
      this.updateDuration();this.seek(this.position);
    };
    this.audio.onended=()=>{this.audioDone=true;this.stamp=performance.now();};
    this.audio.onerror=()=>{this.pause();this.warning.textContent=tr("原曲を読み込めません。素材メニューで確認してください。","Cannot load the song. Check Materials.");};
    const controls=el("div","preview-controls");
    this.playButton=btn("",()=>this.latest?.editing&&manualEdit.trial?manualEdit.stopTrial():this.running?this.pause():this.play(),"primary");this.playButton.id="previewPlay";
    this.prev=btn("",()=>this.step(-1));this.next=btn("",()=>this.step(1));
    this.time=el("span","preview-time");
    this.seekbar=el("input","preview-seek");this.seekbar.id="previewSeek";this.seekbar.type="range";this.seekbar.min=0;this.seekbar.step=.001;
    this.seekbar.oninput=()=>this.seek(Number(this.seekbar.value));
    this.mute=btn("",()=>{this.audio.muted=!this.audio.muted;this.labels();});
    controls.append(this.playButton,this.expand,this.prev,this.next,this.time,this.seekbar,this.mute,this.quality.control);
    this.follow=el("input");this.follow.type="checkbox";this.follow.checked=true;
    this.follow.onchange=()=>{if(this.follow.checked)this.mark(true);};
    this.followText=el("span");const followLabel=el("label","selection");followLabel.append(this.follow,this.followText);
    controls.append(followLabel);
    this.warning=el("p","preview-warning");this.warning.setAttribute("role","status");
    this.body=el("div","preview-body");this.body.id="previewBody";this.sidebar=el("div","preview-sidebar");
    const navigation=el("div","preview-navigation");navigation.append(controls,this.warning);
    this.sidebar.append(navigation);this.body.append(this.stage,this.sidebar);
    if(delivery){
      head.replaceChildren(this.current);
      this.expand.remove();followLabel.remove();
      this.body.id="deliveryBody";this.seekbar.id="deliverySeek";this.playButton.id="deliveryPlay";
      this.audio.muted=true;
    }
    root.append(head,this.body,this.audio);
    const tick=now=>{this.tick(now);this.animation=requestAnimationFrame(tick);};
    this.animation=requestAnimationFrame(tick);
  }
  dispose(){
    cancelAnimationFrame(this.animation);
    this.clear();this.colorView.close();
  }
  labels() {
    this.quality.labels();
    this.edited.textContent=tr("編集結果","MV edit");
    this.raw.textContent=tr("生成素材","Generated");
    this.edited.setAttribute("aria-pressed",String(!rawPreview));
    this.raw.setAttribute("aria-pressed",String(rawPreview));
    this.raw.disabled=!generatedLayout;
    this.raw.title=tr("手動配置・トリム・固定・効果を外した生成素材の試写","Review source takes without placements, trims, pins or effects");
    this.expand.textContent=tr("拡大プレビュー","Expand preview");this.expand.disabled=!this.duration;this.expand.hidden=!!this.expanded;
    if(!this.delivery)this.exportLabels();
    this.expander?.labels();
    this.playButton.textContent=this.running?tr("❚❚ 一時停止","❚❚ Pause"):tr("▶ 再生","▶ Play");
    this.prev.textContent="|◀";this.prev.title=tr("最初のシーンの先頭へ","Go to first scene start");this.prev.setAttribute("aria-label",this.prev.title);
    this.next.textContent="▶|";this.next.title=tr("最後のシーンの先頭へ","Go to last scene start");this.next.setAttribute("aria-label",this.next.title);
    if(this.delivery){
      this.prev.title=tr("前のカット","Previous cut");this.next.title=tr("次のカット","Next cut");
      for(const b of [this.prev,this.next])b.setAttribute("aria-label",b.title);
    }
    this.prev.disabled=this.next.disabled=!this.scenes.length;
    this.mute.textContent=this.audio.muted?tr("消音中","Muted"):tr("音声 ON","Sound on");this.mute.setAttribute("aria-pressed",String(this.audio.muted));
    this.seekbar.setAttribute("aria-label",tr("曲全体の再生位置","Song playback position"));
    this.followText.textContent=tr("自動追従","Follow");
    this.paint();
  }
  clear(){
    if(this.expanded)this.expander.close(false);
    this.quality.begin(0,24,false);
    this.colorView.set(null);this.transitions.reset();
    this.running=false;this.buffering=false;this.audio.pause();
    for(const node of [this.audio,...this.videos]){
      node.pause();node.dataset.key="";node.dataset.failed="";
      node.removeAttribute("src");node.load();
    }
    this.active=this.latest=this.identity=this.scene=null;
    this.position=this.duration=0;this.scenes=[];this.signature=this.mediaKey="";
    this.audioDone=this.hasAudio=false;this.wave=null;this.image.hidden=true;
  }
  masterLength(data){
    if(this.identity===data.pid+"/"+data.video.audioKey&&Number.isFinite(this.audio.duration))return this.audio.duration;
    return 0;
  }
  update(data) {
    const audioKey=data.video?.audioKey||"",identity=data.pid+"/"+audioKey+(this.delivery&&data.raw?"/main":"");
    if(this.identity!==identity) {
      const time=this.latest?.pid===data.pid?this.position:0;
      this.clear();this.identity=identity;this.position=time;this.hasAudio=!!audioKey;
      if(audioKey){
        const url="/api/preview-audio?"+new URLSearchParams({pid:data.pid,key:audioKey,...(data.raw?{}:{edit:1})});
        this.audio.src=url;
        if(!this.delivery)this.loadWaveform(url);
      }
      this.stamp=performance.now();
    }
    this.latest=data;
    this.root.hidden=false;
    this.apply(data);
    this.labels();this.mark(false,true);
  }
  apply(data) {
    const cfg=data.video?.cfg||{}, plan=previewPlan(data.cuts,cfg.fps||24);
    const master=activeGlobalColor(data.edit);
    const signature=JSON.stringify([data.raw,data.edit?.total,master,plan,cfg.fps,cfg.width,cfg.height,cfg.canvas_size]);
    if(signature!==this.signature) {
      this.signature=signature;this.scenes=plan.scenes;this.invalid=plan.invalid;
      this.transitions.master=this.gradePreview?this.gradePreview.master:master;
      this.transitions.configure(this.scenes,cfg);
      this.mediaKey="";this.updateDuration();this.display(true,false);
    }
  }
  exportLabels() {
    const items=state.video?.exports||[],running=items.find(x=>x.mode==='preview'&&x.status==='running');
    this.generate.hidden=this.exportResults.hidden=!editMode;
    this.generate.textContent=running?.cancelling?tr("プレビュー動画の取り消し待ち…","Cancelling preview video…"):
      running?tr("プレビュー動画を生成中…","Generating preview video…"):tr("プレビュー動画を生成","Generate preview video");
    this.generate.disabled=!pid||previewExportPending||!!running||!state.video?.audioKey||!generatedLayout||!!state.project?.readonly;
    if($("reviewEdit"))$("reviewEdit").disabled=this.generate.disabled;
    this.exportResults.textContent=tr("プレビュー動画の生成結果","Preview video results");this.exportResults.disabled=!pid||!items.some(x=>x.mode==='preview');
  }
  updateDuration() {
    const edit=(this.delivery||this.latest?.editing)&&this.latest?.edit;
    this.duration=edit?.total?edit.total/edit.cfg.fps:
      Math.max(0,...this.scenes.map(x=>x.end),Number.isFinite(this.audio.duration)?this.audio.duration:0);
    this.position=Math.min(this.position,this.duration);this.seekbar.max=this.duration||1;this.seekbar.disabled=!this.duration;
    this.playButton.disabled=!this.duration||!!this.invalid?.length;this.paint();
  }
  async loadWaveform(url){
    const token=this.wave={};
    try{
      const response=await fetch(url+"&wave=1");
      if(!response.ok)throw Error();
      const data=await response.json();
      if(this.wave!==token)return;
      token.data=data;
    }catch{token.failed=true;}
    if(this.wave===token&&editMode)this.paintWaveform();
  }
  paintWaveform(){
    const node=$("editWave"),wave=this.wave;
    if(!node||!wave)return;
    const label=tr("原曲","Song");
    node.title=label;
    if(!wave.data){
      node.textContent=wave.failed?tr("原曲の波形を取得できません","Waveform unavailable"):tr("波形を読み込み中…","Loading waveform…");
      return;
    }
    // Bound canvas memory even at the highest zoom, regardless of song length.
    if(wave.canvas&&wave.duration===this.duration){
      node.replaceChildren(wave.canvas,el("span","",label));
      return;
    }
    const {peaks,interval}=wave.data;
    const canvas=wave.canvas=el("canvas"),width=canvas.width=Math.min(16384,peaks.length);
    wave.duration=this.duration;
    const height=canvas.height=56,ctx=canvas.getContext("2d");
    const step=this.duration/(interval*width);
    ctx.fillStyle="#7db6cc";
    for(let x=0;x<width;x++){
      let level=0;
      for(let i=Math.floor(x*step);i<Math.min((x+1)*step,peaks.length);i++)level=Math.max(level,peaks[i]);
      const h=Math.max(1,Math.round(height*level/32768));
      ctx.fillRect(x,(height-h)>>1,1,h);
    }
    node.replaceChildren(canvas,el("span","",label));
  }
  format(value) {return Math.floor(value/60)+":"+(value%60).toFixed(2).padStart(5,"0");}
  async play() {
    if(!this.duration||this.invalid?.length) return;
    if(this.position>=this.duration-.02) this.seek(0);
    this.running=true;this.stamp=performance.now();this.labels();
    // Request audio in the user gesture, before asynchronous video buffering.
    this.resumeAudio();this.display(true);this.syncVideo(true);
  }
  pause() {
    const redraw=this.running;
    if(this.hasAudio&&!this.audio.paused&&!this.audioDone) this.position=this.audio.currentTime;
    this.running=false;this.audio.pause();this.videos.forEach(v=>v.pause());this.buffering=false;
    if(redraw)this.display(true,false);
    this.labels();
  }
  resumeAudio() {
    if(!this.running||this.buffering||!this.hasAudio||this.audioDone||!this.audio.paused) return;
    this.audio.play().catch(e=>{if(this.running&&e.name!=="AbortError") {this.pause();this.warning.textContent=tr("再生ボタンをもう一度押してください。","Press Play again to enable audio.");}});
  }
  setBuffer(value) {
    if(this.buffering===value) return;
    this.buffering=value;this.stamp=performance.now();
    if(value) this.audio.pause();else this.resumeAudio();
    this.paint();
  }
  seek(time,follow=true) {
    this.position=Math.max(0,Math.min(Number(time)||0,this.duration));this.stamp=performance.now();
    if(this.hasAudio&&this.audio.readyState) {
      this.audioDone=this.position>=this.audio.duration;
      this.audio.currentTime=Math.min(this.position,this.audio.duration);
    }
    this.display(true,follow);this.syncVideo(true);this.paint(follow);this.mark(follow);this.resumeAudio();
  }
  step(direction) {
    if(this.delivery){
      const index=this.scenes.indexOf(this.scene);
      const target=index>=0?this.scenes[index+direction]:(direction<0?
        this.scenes.findLast(s=>s.start<this.position):this.scenes.find(s=>s.start>this.position));
      if(target)this.seek(target.start,false);
      else if(direction<0)this.seek(0,false);
      return;
    }
    const target=direction>0?this.scenes.at(-1):this.scenes[0];
    if(target)this.seek(target.start);
  }
  loadVideo(v,scene,url) {
    const key=scene.id+"/"+url;
    if(v.dataset.key!==key) {
      v.pause();v.dataset.key=key;v.dataset.failed="";v.src=mediaURL(url);v.load();
    }
  }
  display(force=false,follow=true) {
    const scene=previewSceneAt(this.scenes,this.position),source=scene?.source;
    const url=scene?previewSample(scene,this.position).url:"";
    const key=(scene?.id||"gap")+"/"+url,changed=key!==this.mediaKey;this.scene=scene;
    if(changed) {
      this.mediaKey=key;this.mediaError=false;this.imageError=false;this.shortClip=false;
      this.videos.forEach(v=>{v.pause();v.hidden=true;});this.active=null;this.image.hidden=true;this.blank.hidden=true;
      if(source?.kind==="video") {
        const candidate=this.videos.find(v=>v.dataset.key===key)||this.videos[0];
        this.active=candidate;this.loadVideo(candidate,scene,url);candidate.hidden=false;
        if(candidate.dataset.failed) this.videoError();else this.setBuffer(candidate.readyState<2);
        const next=this.scenes.find(s=>s.start>=scene.end&&s.source.kind==="video");
        if(next) this.loadVideo(this.videos.find(v=>v!==candidate),next,previewSample(next,next.start).url);
      } else {
        this.setBuffer(false);
        if(source?.kind==="image") {this.image.src=mediaURL(source.url);this.image.alt=scene.id;this.image.hidden=false;}
        else this.blank.hidden=source?.kind==="black";
      }
      this.mark(follow,true);this.paint();
    }
    this.syncVideo(force);
    const fps=this.transitions.fps,frame=Math.floor(this.position*fps+1e-8);
    const edge=this.transitions.edge;
    const blending=edge&&frame>=edge.start&&frame<edge.end;
    const live=!scene?.window&&!this.shortClip&&!blending?this.active:null;
    if(changed)this.quality.slot=null;
    if(!this.quality.begin(frame,fps,this.running,force,live))return;
    this.applyColor();
    this.transitions.draw(this);
    this.quality.finish(this.transitions.canvas.hidden?this.colorView.canvas:this.transitions.canvas);
  }
  videoError() {
    this.mediaError=true;this.active.hidden=true;this.active.pause();this.setBuffer(false);
    if(this.scene?.source.fallback) {this.image.src=mediaURL(this.scene.source.fallback);this.image.alt=this.scene.id;this.image.hidden=false;}
    else this.blank.hidden=false;
    this.applyColor();this.paint();
  }
  applyColor(){
    const source=!this.image.hidden?this.image:this.active&&!this.active.hidden?this.active:null;
    this.colorView.setFrame(source,this.scene,Math.floor(this.position*this.transitions.fps+1e-8),this.transitions.master);
  }
  syncVideo(force=false) {
    const v=this.active;if(!v||this.mediaError||!this.scene||!Number.isFinite(v.duration)) return;
    const sample=previewSample(this.scene,this.position);
    const target=Math.min(sample.time,Math.max(0,v.duration-.0001)),hold=sample.hold||(sample.time>=v.duration?"tail":"");
    this.shortClip=hold;
    if(!v.seeking&&(force||!this.running||this.shortClip||Math.abs(v.currentTime-target)>.14)) {
      if(Math.abs(v.currentTime-target)>(this.shortClip ? .002 : .5/(this.transitions.fps||24))) v.currentTime=target;
    }
    if(this.running&&!this.buffering&&!this.shortClip&&v.readyState>=2) {if(v.paused)v.play().catch(()=>{});}
    else v.pause();
  }
  tick(now) {
    if(!editMode&&!this.delivery)return;
    const dt=Math.min(.25,(now-this.stamp)/1000);this.stamp=now;
    if(this.running&&!this.buffering) {
      if(this.hasAudio&&!this.audioDone) {if(!this.audio.paused)this.position=this.audio.currentTime;}
      else this.position=Math.min(this.duration,this.position+dt);
      if(this.latest?.editing&&manualEdit.tick(this.position))return;
      this.display();this.paint();
      if(this.position>=this.duration-.005) {this.position=this.duration;this.pause();}
    }else if(this.transitions.edge)this.transitions.draw(this);
  }
  paint(seeking=false) {
    if(this.latest?.editing){
      const following=this.running&&this.follow.checked;
      manualEdit.cursor(this.position,seeking||following);
    }
    this.root.dataset.time=this.position.toFixed(3);this.root.dataset.running=String(this.running);
    this.root.dataset.kind=this.scene?.source.kind||"empty";
    this.time.textContent=this.format(this.position)+" / "+this.format(this.duration);
    this.seekbar.value=this.position;
    const s=this.scene,kind=s?.source.mode==='upscale'?tr("超解像","Upscaled"):s?.source.kind==='video'?modeName(s.source.mode):s?.source.kind==='image'?tr("静止画","Still"):tr("音声のみ","Audio only");
    this.current.textContent=s?.source.kind==="black"?tr("黒画面","Black"):s?(s.scene||s.id)+" · "+kind+" · "+s.label:tr("シーンのない区間","Between scenes");
    if(this.expanded)this.expander.current.textContent=this.current.textContent;
    this.current.title=this.current.textContent;
    this.gradePreview?.label(s,this.current.textContent);
    const guide=this.latest?.edit?.guides.find(g=>g.start<=this.position*this.latest.edit.cfg.fps&&this.position*this.latest.edit.cfg.fps<g.end);
    this.blank.textContent=[guide?.scene||s?.scene,tr("映像なし","No visuals")].filter(Boolean).join(" · ");
    const message=this.invalid?.length?tr("時刻が未設定・重複のシーン：","Missing or overlapping timing: ")+this.invalid.join(", ")
      :this.imageError?tr("画像を読み込めません。音声のみ再生します。","Image unavailable; playing audio only.")
      :this.mediaError?(s?.source.fallback?tr("動画を読めないため開始画像を表示しています。","Video unavailable; showing the starting still."):
        tr("動画を読み込めません。音声のみ再生します。","Video unavailable; playing audio only."))
      :this.buffering?tr("映像を読み込み中…","Loading video…")
      :s?.source.stale?tr("この動画は以前の時刻・音源で生成されています。","This clip was generated with earlier timing or audio.")
      :this.shortClip==="freeze"?tr("隙間を静止画で補完しています。","Holding a frame across the gap.")
      :this.shortClip==="head"?tr("動画の先頭を静止表示しています。","Holding the first frame.")
      :this.shortClip?tr("動画の末尾を静止表示しています。","Holding the last frame.")
      :!this.hasAudio?tr("原曲未登録 · 無音プレビュー","No song loaded · silent preview"):"";
    this.warning.textContent=message;this.warning.hidden=!message;
  }
  mark(follow=false,force=false) {
    if(this.delivery)return;
    const scene=previewSceneAt(this.scenes,this.position),id=scene?.id||"";
    if(this.marked===id&&!force&&!follow) return;
    this.marked=id;
    const list=$("editList");
    for(const row of list?.querySelectorAll(".edit-row")||[]) {
      const active=row.dataset.cut===id.split("~")[0];row.classList.toggle("playing-scene",active);
      if(active&&follow&&this.follow.checked) {
        const a=row.getBoundingClientRect(),b=list.getBoundingClientRect();
        if(a.top<b.top||a.bottom>b.bottom) list.scrollTop+=a.top-b.top-8;
      }
    }
  }
}
