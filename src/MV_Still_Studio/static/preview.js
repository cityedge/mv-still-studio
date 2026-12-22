"use strict";
let timelinePreview=null;
function updatePreview() {
  if(typeof requestAnimationFrame!=="function") return;
  if(!timelinePreview) timelinePreview=new TimelinePreview($("preview"));
  timelinePreview.update(previewWorkspace(state));
}
// Neighbouring footage has independent players so a seek cannot move the main video.
class BoundaryPreview {
  constructor(stage){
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
      if(Object.keys(scene.color).length){
        plate.grade??=new SceneColorView(this.stage);
        plate.grade.canvas.remove();plate.grade.set(m,scene.color);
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
      if(!m||m.tagName!=="VIDEO"||m.readyState<1)return;
      const play=running&&!sample.hold;
      if(!play)m.pause();
      if(!m.seeking&&Math.abs(m.currentTime-sample.time)>(play&&!m.paused?1.5:.45)/this.fps)m.currentTime=sample.time;
      if(play&&m.paused&&m.readyState>=2)m.play().catch(()=>{});
    };
    return plate;
  }
  paintSource(canvas,source){
    const ctx=canvas.getContext("2d"),w=canvas.width,h=canvas.height;
    ctx.fillStyle="black";ctx.fillRect(0,0,w,h);
    if(!source||source.seeking||source.readyState<2||source.error)return;
    const iw=source.videoWidth||source.naturalWidth||source.width,ih=source.videoHeight||source.naturalHeight||source.height;
    if(!iw||!ih)return;
    const scale=Math.min(w/iw,h/ih);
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
    if(!edge||frame<edge.start||!(player.expanded||!player.collapsed)){this.canvas.hidden=true;return;}
    const outgoing=frame<edge.at,plate=this.plates[outgoing?1:0];
    plate?.update((frame+.5)/this.fps,player.running&&!player.buffering);
    const m=plate?.media;
    const live=(!player.image.hidden?player.image:player.active);
    const still=plate?.grade&&!plate.grade.canvas.hidden?plate.grade.canvas:m;
    const moving=player.colorView.canvas.hidden?live:player.colorView.canvas;
    const native=this.stage.classList.contains("native-size");
    const scale=native?Math.min((live?.videoWidth||live?.naturalWidth||this.width)/this.width,
      (live?.videoHeight||live?.naturalHeight||this.height)/this.height):
      Math.min(1,devicePixelRatio*this.stage.clientWidth/this.width,devicePixelRatio*this.stage.clientHeight/this.height);
    const w=Math.max(1,Math.round(this.width*scale)),h=Math.max(1,Math.round(this.height*scale));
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
      Object.assign(this.canvas.style,{width:w+"px",height:h+"px",left:(live?.offsetLeft||0)+"px",top:(live?.offsetTop||0)+"px"});
    }else if(this.canvas.style.width)this.canvas.removeAttribute("style");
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
  constructor(root) {
    this.root=root;this.position=0;this.duration=0;this.scenes=[];this.running=false;this.buffering=false;
    this.signature="";this.mediaKey="";this.active=null;this.zoom=1;this.fitTrack=false;this.stamp=performance.now();
    this.collapsed=localStorage.getItem("studio:previewCollapsed")==="1";
    const head=el("div","preview-head");this.heading=el("strong");this.current=el("span","preview-current");
    this.collapse=btn("",()=>{
      this.collapsed=!this.collapsed;localStorage.setItem("studio:previewCollapsed",this.collapsed?"1":"0");
      if(this.collapsed)this.pause();else {this.labels();this.mark(true,true);}
    });
    this.collapse.setAttribute("aria-controls","previewBody");
    this.expand=btn("",()=>{if(!this.expander)this.expander=new ExpandedPreview(this);this.expander.open();});this.expand.id="expandPreview";
    this.generate=$("generatePreviewVideo");this.generate.onclick=confirmPreviewVideo;
    this.exportResults=$("previewVideoResults");this.exportResults.onclick=()=>perform(previewExportsDialog);
    head.append(this.heading,this.current,this.collapse);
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
    this.colorView=new SceneColorView(this.stage);
    this.transitions=new BoundaryPreview(this.stage);
    this.audio=el("audio");this.audio.preload="auto";
    this.audio.onloadedmetadata=()=>{this.updateDuration();this.seek(this.position);};
    this.audio.onended=()=>{this.audioDone=true;this.stamp=performance.now();};
    this.audio.onerror=()=>{this.pause();this.warning.textContent=tr("原曲を読み込めません。素材メニューで確認してください。","Cannot load the song. Check Materials.");};
    const controls=el("div","preview-controls");
    this.playButton=btn("",()=>this.latest?.editing&&manualEdit.trial?manualEdit.stopTrial():this.running?this.pause():this.play(),"primary");this.playButton.id="previewPlay";
    this.prev=btn("",()=>this.step(-1));this.next=btn("",()=>this.step(1));
    this.time=el("span","preview-time");
    this.seekbar=el("input","preview-seek");this.seekbar.id="previewSeek";this.seekbar.type="range";this.seekbar.min=0;this.seekbar.step=.001;
    this.seekbar.oninput=()=>this.seek(Number(this.seekbar.value));
    this.mute=btn("",()=>{this.audio.muted=!this.audio.muted;this.labels();});
    controls.append(this.playButton,this.expand,this.prev,this.next,this.time,this.seekbar,this.mute);
    const tools=el("div","preview-track-tools");this.caption=el("small","info");
    this.follow=el("input");this.follow.type="checkbox";this.follow.checked=true;
    this.follow.onchange=()=>{if(this.follow.checked)this.mark(true);};
    this.followText=el("span");const followLabel=el("label","selection");followLabel.append(this.follow,this.followText);
    // These synchronous controls manage their own disabled state at the zoom limits.
    this.less=el("button","","−");this.more=el("button","","＋");this.less.type=this.more.type="button";
    this.less.onclick=()=>this.resizeTrack(this.zoom/Math.SQRT2);this.more.onclick=()=>this.resizeTrack(this.zoom*Math.SQRT2);
    tools.append(followLabel,this.caption,this.less,this.more);
    this.scroll=el("div","preview-track-scroll");this.track=el("div","preview-track");this.cursor=el("div","preview-cursor");
    this.scroll.tabIndex=0;this.scroll.setAttribute("role","region");
    this.scroll.append(this.track);this.warning=el("p","preview-warning");this.warning.setAttribute("role","status");
    this.body=el("div","preview-body");this.body.id="previewBody";this.sidebar=el("div","preview-sidebar");
    const navigation=el("div","preview-navigation");navigation.append(controls,tools,this.scroll,this.warning);
    this.sidebar.append(navigation);this.body.append(this.stage,this.sidebar);
    root.append(head,this.body,this.audio);
    this.trackObserver=new ResizeObserver(()=>this.resizeTrack(this.fitTrack?0:this.zoom));
    this.trackObserver.observe(this.scroll);
    const tick=now=>{this.tick(now);requestAnimationFrame(tick);};requestAnimationFrame(tick);
  }
  labels() {
    this.heading.textContent=this.latest?.editing?tr("MV編集プレビュー","Edit preview"):tr("生成プレビュー","Generation preview");
    this.collapse.textContent=this.collapsed?tr("プレビューを開く","Show preview"):tr("プレビューをたたむ","Collapse preview");
    this.collapse.setAttribute("aria-expanded",String(!this.collapsed));this.body.hidden=this.collapsed&&!this.expanded;
    this.expand.textContent=tr("拡大プレビュー","Expand preview");this.expand.disabled=!this.duration;this.expand.hidden=!!this.expanded;
    this.exportLabels();this.expander?.labels();
    this.root.classList.toggle("preview-collapsed",this.collapsed);
    this.playButton.textContent=this.running?tr("❚❚ 一時停止","❚❚ Pause"):tr("▶ 再生","▶ Play");
    this.prev.textContent="|◀";this.prev.title=tr("最初のシーンの先頭へ","Go to first scene start");this.prev.setAttribute("aria-label",this.prev.title);
    this.next.textContent="▶|";this.next.title=tr("最後のシーンの先頭へ","Go to last scene start");this.next.setAttribute("aria-label",this.next.title);
    this.prev.disabled=this.next.disabled=!this.scenes.length;
    this.mute.textContent=this.audio.muted?tr("消音中","Muted"):tr("音声 ON","Sound on");this.mute.setAttribute("aria-pressed",String(this.audio.muted));
    this.seekbar.setAttribute("aria-label",tr("曲全体の再生位置","Song playback position"));
    this.scroll.setAttribute("aria-label",tr("シーン一覧（左右スクロール）","Scenes (scroll horizontally)"));
    this.followText.textContent=tr("ボードを自動追従","Follow scene board");
    this.less.title=tr("時間軸を縮小","Zoom out timeline");this.more.title=tr("時間軸を拡大","Zoom in timeline");
    this.less.setAttribute("aria-label",this.less.title);this.more.setAttribute("aria-label",this.more.title);
    this.caption.textContent=tr("超解像 → 完成（取り込みを含む）→ 1パス → ラフ · 各段階で採用、なければ最新を再生","Upscale → final (including imports) → pass 1 → rough · adopted, otherwise latest in each stage");
    if(this.latest?.editing)this.caption.textContent=tr("保存した配置・カラー・切替を再生","Saved placements, colors and transitions");
    if(this.latest?.editing&&manualEdit.trial)this.caption.textContent=tr("仮試写中 · 未保存","Test playback · not saved");
    this.scroll.title=this.caption.textContent;
    this.paint();
  }
  update(data) {
    this.latest=data;
    const audioKey=data.video?.audioKey||"",identity=data.pid+"/"+audioKey+(data.editing?"/edit":"");
    if(this.identity!==identity) {
      if(this.expanded)this.expander.close(false);
      this.colorView.set(null);
      this.transitions.reset();
      this.running=false;this.buffering=false;this.audio.pause();this.videos.forEach(v=>{
        v.pause();v.dataset.key="";v.dataset.failed="";v.removeAttribute("src");v.load();
      });
      this.position=0;this.identity=identity;this.mediaKey="";this.signature="";this.audioDone=false;this.hasAudio=!!audioKey;
      if(audioKey) this.audio.src="/api/preview-audio?"+new URLSearchParams({pid:data.pid,key:audioKey,...(data.editing?{edit:1}:{})});
      else this.audio.removeAttribute("src");
      this.audio.load();this.stamp=performance.now();
    }
    this.root.hidden=!data.cuts.length;
    if(!this.running) this.apply(data);
    this.labels();this.mark(false,true);
  }
  apply(data) {
    const cfg=data.video?.cfg||{}, plan=previewPlan(data.cuts,cfg.fps||24);
    const signature=JSON.stringify([plan,cfg.fps,cfg.width,cfg.height,cfg.canvas_size]);
    if(signature!==this.signature) {
      this.signature=signature;this.scenes=plan.scenes;this.invalid=plan.invalid;
      this.transitions.configure(this.scenes,cfg);
      this.mediaKey="";this.updateDuration();this.display(true,false);
    }
  }
  exportLabels() {
    const items=state.video?.exports||[],running=items.find(x=>x.mode==='preview'&&x.status==='running');
    this.generate.hidden=!!this.latest?.editing;
    this.generate.textContent=running?.cancelling?tr("プレビュー動画の取り消し待ち…","Cancelling preview video…"):
      running?tr("プレビュー動画を生成中…","Generating preview video…"):tr("プレビュー動画を生成","Generate preview video");
    this.generate.disabled=!pid||previewExportPending||!!running||!this.hasAudio||!this.scenes.length||!!this.invalid?.length||!!state.project?.readonly;
    this.exportResults.textContent=tr("プレビュー動画の生成結果","Preview video results");this.exportResults.disabled=!pid||!items.some(x=>x.mode==='preview');
  }
  updateDuration() {
    // Both editing tracks use the same whole-frame end, even for a fractional song tail.
    const edit=this.latest?.editing&&this.latest.edit;
    this.duration=edit?.total?edit.total/edit.cfg.fps:
      Math.max(0,...this.scenes.map(x=>x.end),Number.isFinite(this.audio.duration)?this.audio.duration:0);
    this.position=Math.min(this.position,this.duration);this.seekbar.max=this.duration||1;this.seekbar.disabled=!this.duration;
    this.playButton.disabled=!this.duration||!!this.invalid?.length;this.buildTrack();this.paint();
  }
  buildTrack() {
    this.track.replaceChildren();
    for(const scene of this.scenes) {
      const b=el("button","preview-block "+scene.source.kind);
      b.type="button";
      b.onclick=e=>{
        const rect=b.getBoundingClientRect();
        const ratio=e.detail&&rect.width?Math.max(0,Math.min(1,(e.clientX-rect.left)/rect.width)):0;
        const time=scene.start+ratio*(scene.end-scene.start);
        if(this.latest?.editing)manualEdit.seek(Math.floor(time*this.latest.video.cfg.fps));
        else this.seek(time);
      };
      if(scene.thumbnail) {
        const img=el("img");img.src=mediaURL(scene.thumbnail);img.alt="";img.loading="lazy";img.draggable=false;
        img.onerror=()=>{img.hidden=true;};b.append(img);
      }
      const label=el("span","preview-block-label"),number=el("b"),duration=el("small");
      number.textContent=String(scene.num).padStart(2,"0");duration.textContent=(scene.end-scene.start).toFixed(1)+"s";
      label.append(number,duration);b.append(label);
      b.dataset.cut=scene.id;b.title=scene.id+" · "+this.format(scene.start)+" – "+this.format(scene.end)+" · "+scene.label;
      b.setAttribute("aria-label",tr("シーン ","Scene ")+scene.num+" · "+scene.id);
      b.style.left=100*scene.start/this.duration+"%";b.style.width=100*(scene.end-scene.start)/this.duration+"%";
      this.track.append(b);
    }
    this.track.append(this.cursor);this.resizeTrack(this.fitTrack?0:this.zoom);this.mark(false,true);
  }
  resizeTrack(zoom) {
    // Default: 32 px/sec; zoom out to fit the song, or in by one doubling.
    const width=this.scroll.clientWidth,base=this.duration*32;
    if(!width)return; // Preserve scale while the preview is collapsed.
    if(!base){this.track.style.width="100%";this.less.disabled=this.more.disabled=true;return;}
    const minimum=width/base,maximum=Math.max(2,minimum);
    this.zoom=Math.max(minimum,Math.min(maximum,zoom));
    this.fitTrack=this.zoom<=minimum+1e-9;
    this.track.style.width=this.fitTrack?"100%":base*this.zoom+"px";
    this.less.disabled=this.fitTrack;this.more.disabled=this.zoom>=maximum-1e-9;
    const trackWidth=this.fitTrack?width:base*this.zoom;
    for(const b of this.track.querySelectorAll(".preview-block")) {
      const pixels=parseFloat(b.style.width)*trackWidth/100;
      b.classList.toggle("narrow",pixels<60);b.classList.toggle("tiny",pixels<24);
    }
    if(this.fitTrack)this.scroll.scrollLeft=0;
    else this.revealCursor();
    this.mark(false,true);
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
    if(this.hasAudio&&!this.audio.paused&&!this.audioDone) this.position=this.audio.currentTime;
    this.running=false;this.audio.pause();this.videos.forEach(v=>v.pause());this.buffering=false;
    if(this.latest) this.apply(this.latest);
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
  revealCursor() {
    if(!this.duration||!this.scroll.clientWidth)return;
    const x=this.track.clientWidth*this.position/this.duration;
    if(x<this.scroll.scrollLeft||x>=this.scroll.scrollLeft+this.scroll.clientWidth)
      this.scroll.scrollLeft=x-this.scroll.clientWidth/3;
  }
  seek(time) {
    this.position=Math.max(0,Math.min(Number(time)||0,this.duration));this.stamp=performance.now();
    if(this.hasAudio&&this.audio.readyState) {
      this.audioDone=this.position>=this.audio.duration;
      this.audio.currentTime=Math.min(this.position,this.audio.duration);
    }
    this.display(true);this.syncVideo(true);this.paint(true);this.mark(true);this.revealCursor();this.resumeAudio();
  }
  step(direction) {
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
    const key=(scene?.id||"gap")+"/"+url;this.scene=scene;
    if(key!==this.mediaKey) {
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
      this.applyColor();
    }
    this.syncVideo(force);
    this.transitions.draw(this);
  }
  videoError() {
    this.mediaError=true;this.active.hidden=true;this.active.pause();this.setBuffer(false);
    if(this.scene?.source.fallback) {this.image.src=mediaURL(this.scene.source.fallback);this.image.alt=this.scene.id;this.image.hidden=false;}
    else this.blank.hidden=false;
    this.applyColor();this.paint();
  }
  applyColor(){
    const source=!this.image.hidden?this.image:this.active&&!this.active.hidden?this.active:null;
    this.colorView.set(source,this.scene?.color||{});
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
      if(following)this.revealCursor();
    }
    this.root.dataset.time=this.position.toFixed(3);this.root.dataset.running=String(this.running);
    this.root.dataset.kind=this.scene?.source.kind||"empty";
    this.time.textContent=this.format(this.position)+" / "+this.format(this.duration);
    this.seekbar.value=this.position;this.cursor.style.left=(this.duration?100*this.position/this.duration:0)+"%";
    const s=this.scene,kind=s?.source.mode==='upscale'?tr("超解像","Upscaled"):s?.source.kind==='video'?modeName(s.source.mode):s?.source.kind==='image'?tr("静止画","Still"):tr("音声のみ","Audio only");
    this.current.textContent=s?.source.kind==="black"?tr("黒画面","Black"):s?(s.scene||s.id)+" · "+kind+" · "+s.label:tr("シーンのない区間","Between scenes");
    if(this.expanded)this.expander.current.textContent=this.current.textContent;
    this.current.title=this.current.textContent;
    this.blank.textContent=tr("画像・動画なし · 音声のみ","No visuals · audio only");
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
    const scene=previewSceneAt(this.scenes,this.position),id=scene?.id||"";
    if(this.marked===id&&!force&&!follow) return;
    this.marked=id;
    const list=this.latest?.editing?$("editList"):$("rows");
    for(const row of list?.querySelectorAll(this.latest?.editing?".edit-row":".row")||[]) {
      const active=row.dataset.cut===(this.latest?.editing?id.split("~")[0]:id);row.classList.toggle("playing-scene",active);
      if(active&&follow&&this.follow.checked) {
        const a=row.getBoundingClientRect(),b=list.getBoundingClientRect();
        if(a.top<b.top||a.bottom>b.bottom) list.scrollTop+=a.top-b.top-8;
      }
      for(const card of row.querySelectorAll(".tile")) card.classList.toggle("previewing",active&&card.dataset.job===scene?.source.job);
    }
    for(const b of this.track.querySelectorAll(".preview-block")) {
      b.classList.toggle("current",b.dataset.cut===id);b.setAttribute("aria-current",b.dataset.cut===id?"true":"false");
      if(!this.latest?.editing&&b.dataset.cut===id&&follow) {
        const a=b.getBoundingClientRect(),r=this.scroll.getBoundingClientRect();
        if(a.left<r.left||a.right>r.right) this.scroll.scrollLeft+=a.left-r.left-20;
      }
    }
  }
}
