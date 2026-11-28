"use strict";
let timelinePreview=null;
function updatePreview() {
  if(typeof requestAnimationFrame!=="function") return;
  if(!timelinePreview) timelinePreview=new TimelinePreview($("preview"));
  timelinePreview.update(state);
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
    this.generate=btn("",generatePreviewVideo);this.generate.id="generatePreviewVideo";this.generate.onclick=()=>perform(generatePreviewVideo);
    this.exportResults=btn("",previewExportsDialog);this.exportResults.id="previewVideoResults";
    head.append(this.heading,this.current,this.generate,this.exportResults,this.expand,this.collapse);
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
    this.audio=el("audio");this.audio.preload="auto";
    this.audio.onloadedmetadata=()=>{this.updateDuration();this.seek(this.position);};
    this.audio.onended=()=>{this.audioDone=true;this.stamp=performance.now();};
    this.audio.onerror=()=>{this.pause();this.warning.textContent=tr("原曲を読み込めません。素材メニューで確認してください。","Cannot load the song. Check Materials.");};
    const controls=el("div","preview-controls");
    this.playButton=btn("",()=>this.running?this.pause():this.play(),"primary");this.playButton.id="previewPlay";
    this.prev=btn("",()=>this.step(-1));this.next=btn("",()=>this.step(1));
    this.time=el("span","preview-time");
    this.seekbar=el("input","preview-seek");this.seekbar.id="previewSeek";this.seekbar.type="range";this.seekbar.min=0;this.seekbar.step=.001;
    this.seekbar.oninput=()=>this.seek(Number(this.seekbar.value));
    this.mute=btn("",()=>{this.audio.muted=!this.audio.muted;this.labels();});
    controls.append(this.playButton,this.prev,this.next,this.time,this.seekbar,this.mute);
    const tools=el("div","preview-track-tools");this.caption=el("small","info");
    this.follow=el("input");this.follow.type="checkbox";this.follow.checked=true;
    this.follow.onchange=()=>{if(this.follow.checked)this.mark(true);};
    this.followText=el("span");const followLabel=el("label","selection");followLabel.append(this.follow,this.followText);
    // These synchronous controls manage their own disabled state at the zoom limits.
    this.less=el("button","","−");this.more=el("button","","＋");this.less.type=this.more.type="button";
    this.less.onclick=()=>this.resizeTrack(this.zoom/2);this.more.onclick=()=>this.resizeTrack(this.zoom*2);
    tools.append(this.caption,followLabel,this.less,this.more);
    this.scroll=el("div","preview-track-scroll");this.track=el("div","preview-track");this.cursor=el("div","preview-cursor");
    this.scroll.tabIndex=0;this.scroll.setAttribute("role","region");
    this.scroll.append(this.track);this.warning=el("p","preview-warning");this.warning.setAttribute("role","status");
    this.body=el("div","preview-body");this.body.id="previewBody";this.sidebar=el("div","preview-sidebar");
    const navigation=el("div","preview-navigation");navigation.append(controls,tools,this.scroll,this.caption,this.warning);
    this.sidebar.append(navigation);this.body.append(this.stage,this.sidebar);
    root.append(head,this.body,this.audio);
    this.trackObserver=new ResizeObserver(()=>this.resizeTrack(this.fitTrack?0:this.zoom));
    this.trackObserver.observe(this.scroll);
    const tick=now=>{this.tick(now);requestAnimationFrame(tick);};requestAnimationFrame(tick);
  }
  labels() {
    this.heading.textContent=tr("タイムラインプレビュー","Timeline preview");
    this.collapse.textContent=this.collapsed?tr("プレビューを開く","Show preview"):tr("プレビューをたたむ","Collapse preview");
    this.collapse.setAttribute("aria-expanded",String(!this.collapsed));this.body.hidden=this.collapsed&&!this.expanded;
    this.expand.textContent=tr("拡大プレビュー","Expand preview");this.expand.disabled=!this.duration;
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
    this.caption.textContent=tr("超解像 → 完成（2パス・取り込み）→ 1パス → ラフ · 各段階で採用、なければ最新を再生","Upscale → final (pass 2 or imported) → pass 1 → rough · adopted, otherwise latest in each stage");
    this.paint();
  }
  update(data) {
    this.latest=data;
    const audioKey=data.video?.audioKey||"",identity=data.pid+"/"+audioKey;
    if(this.identity!==identity) {
      if(this.expanded)this.expander.close(false);
      this.colorView.set(null);
      this.running=false;this.buffering=false;this.audio.pause();this.videos.forEach(v=>{
        v.pause();v.dataset.key="";v.dataset.failed="";v.removeAttribute("src");v.load();
      });
      this.position=0;this.identity=identity;this.mediaKey="";this.signature="";this.audioDone=false;this.hasAudio=!!audioKey;
      if(audioKey) this.audio.src="/api/preview-audio?"+new URLSearchParams({pid:data.pid,key:audioKey});
      else this.audio.removeAttribute("src");
      this.audio.load();this.stamp=performance.now();
    }
    this.root.hidden=!data.cuts.length;
    if(!this.running) this.apply(data);
    this.labels();this.mark(false,true);
  }
  apply(data) {
    const plan=previewPlan(data.cuts,data.video?.cfg.fps||24),signature=JSON.stringify(plan);
    if(signature!==this.signature) {
      this.signature=signature;this.scenes=plan.scenes;this.invalid=plan.invalid;
      this.mediaKey="";this.updateDuration();this.display(true,false);
    }
  }
  exportLabels() {
    const items=state.video?.exports||[],running=items.some(x=>x.mode==='preview'&&x.status==='running');
    this.generate.textContent=running?tr("プレビュー動画を生成中…","Generating preview video…"):tr("プレビュー動画を生成","Generate preview video");
    this.generate.disabled=previewExportPending||running||!this.hasAudio||!this.scenes.length||!!this.invalid?.length||!!state.project?.readonly;
    this.exportResults.textContent=tr("生成結果","Results");this.exportResults.hidden=!items.some(x=>x.mode==='preview');
  }
  updateDuration() {
    this.duration=Math.max(0,...this.scenes.map(x=>x.end),Number.isFinite(this.audio.duration)?this.audio.duration:0);
    this.position=Math.min(this.position,this.duration);this.seekbar.max=this.duration||1;this.seekbar.disabled=!this.duration;
    this.playButton.disabled=!this.duration||!!this.invalid?.length;this.buildTrack();this.paint();
  }
  buildTrack() {
    this.track.replaceChildren();
    for(const scene of this.scenes) {
      const b=btn("",()=>this.seek(scene.start),"preview-block "+scene.source.kind);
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
  seek(time) {
    this.position=Math.max(0,Math.min(Number(time)||0,this.duration));this.stamp=performance.now();
    if(this.hasAudio&&this.audio.readyState) {
      this.audioDone=this.position>=this.audio.duration;
      this.audio.currentTime=Math.min(this.position,this.audio.duration);
    }
    this.display(true);this.syncVideo(true);this.paint();this.mark(true);this.resumeAudio();
  }
  step(direction) {
    const target=direction>0?this.scenes.at(-1):this.scenes[0];
    if(target)this.seek(target.start);
  }
  loadVideo(v,scene) {
    const key=scene.id+"/"+scene.source.url;
    if(v.dataset.key!==key) {
      v.pause();v.dataset.key=key;v.dataset.failed="";v.src=mediaURL(scene.source.url);v.load();
    }
  }
  display(force=false,follow=true) {
    const scene=previewSceneAt(this.scenes,this.position),source=scene?.source;
    const key=(scene?.id||"gap")+"/"+(source?.url||"");this.scene=scene;
    if(key!==this.mediaKey) {
      this.mediaKey=key;this.mediaError=false;this.imageError=false;this.shortClip=false;
      this.videos.forEach(v=>{v.pause();v.hidden=true;});this.active=null;this.image.hidden=true;this.blank.hidden=true;
      if(source?.kind==="video") {
        const candidate=this.videos.find(v=>v.dataset.key===scene.id+"/"+source.url)||this.videos[0];
        this.active=candidate;this.loadVideo(candidate,scene);candidate.hidden=false;
        if(candidate.dataset.failed) this.videoError();else this.setBuffer(candidate.readyState<2);
        const next=this.scenes.find(s=>s.start>=scene.end&&s.source.kind==="video");
        if(next) this.loadVideo(this.videos.find(v=>v!==candidate),next);
      } else {
        this.setBuffer(false);
        if(source?.kind==="image") {this.image.src=mediaURL(source.url);this.image.alt=scene.id;this.image.hidden=false;}
        else this.blank.hidden=false;
      }
      this.mark(follow,true);this.paint();
      this.applyColor();
    }
    this.syncVideo(force);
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
    const local=Math.max(0,this.position-this.scene.start);
    const asset=this.scene.source.external;
    const duration=Math.min(v.duration,asset?.duration||v.duration);
    const loop=asset?.fit==="loop"&&duration>0;
    const target=loop?local%duration:Math.min(local,Math.max(0,duration-.0001));
    this.shortClip=!loop&&local>=duration&&this.position<this.scene.end;
    if(!v.seeking&&(force||this.shortClip||Math.abs(v.currentTime-target)>.14)) {
      if(Math.abs(v.currentTime-target)>(this.shortClip ? .002 : .025)) v.currentTime=target;
    }
    if(this.running&&!this.buffering&&!this.shortClip&&v.readyState>=2) {if(v.paused)v.play().catch(()=>{});}
    else v.pause();
  }
  tick(now) {
    const dt=Math.min(.25,(now-this.stamp)/1000);this.stamp=now;
    if(this.running&&!this.buffering) {
      if(this.hasAudio&&!this.audioDone) {if(!this.audio.paused)this.position=this.audio.currentTime;}
      else this.position=Math.min(this.duration,this.position+dt);
      this.display();this.paint();
      if(this.position>=this.duration-.005) {this.position=this.duration;this.pause();}
    }
  }
  paint() {
    this.root.dataset.time=this.position.toFixed(3);this.root.dataset.running=String(this.running);
    this.root.dataset.kind=this.scene?.source.kind||"empty";
    this.time.textContent=this.format(this.position)+" / "+this.format(this.duration);
    this.seekbar.value=this.position;this.cursor.style.left=(this.duration?100*this.position/this.duration:0)+"%";
    const s=this.scene,kind=s?.source.mode==='upscale'?tr("超解像","Upscaled"):s?.source.kind==='video'?modeName(s.source.mode):s?.source.kind==='image'?tr("静止画","Still"):tr("音声のみ","Audio only");
    this.current.textContent=s?s.id+" · "+kind+" · "+s.label:tr("シーンのない区間","Between scenes");
    if(this.expanded)this.expander.current.textContent=this.current.textContent;
    this.current.title=this.current.textContent;
    this.blank.textContent=tr("画像・動画なし · 音声のみ","No visuals · audio only");
    const message=this.invalid?.length?tr("時刻が未設定・重複のシーン：","Missing or overlapping timing: ")+this.invalid.join(", ")
      :this.imageError?tr("画像を読み込めません。音声のみ再生します。","Image unavailable; playing audio only.")
      :this.mediaError?tr("動画を読めないため開始画像を表示しています。","Video unavailable; showing the starting still.")
      :this.buffering?tr("映像を読み込み中…","Loading video…")
      :s?.source.stale?tr("この動画は以前の時刻・音源で生成されています。","This clip was generated with earlier timing or audio.")
      :this.shortClip?tr("動画の末尾を静止表示しています。","Holding the last frame of a shorter clip.")
      :!this.hasAudio?tr("原曲未登録 · 無音プレビュー","No song loaded · silent preview"):"";
    this.warning.textContent=message;this.warning.hidden=!message;
  }
  mark(follow=false,force=false) {
    const scene=previewSceneAt(this.scenes,this.position),id=scene?.id||"";
    if(this.marked===id&&!force&&!follow) return;
    this.marked=id;
    for(const row of $("rows").querySelectorAll(".row")) {
      const active=row.dataset.cut===id;row.classList.toggle("playing-scene",active);
      if(active&&follow&&this.follow.checked) {
        const a=row.getBoundingClientRect(),b=$("rows").getBoundingClientRect();
        if(a.top<b.top||a.bottom>b.bottom) $("rows").scrollTop+=a.top-b.top-8;
      }
      for(const card of row.querySelectorAll(".tile")) card.classList.toggle("previewing",active&&card.dataset.job===scene?.source.job);
    }
    for(const b of this.track.querySelectorAll(".preview-block")) {
      b.classList.toggle("current",b.dataset.cut===id);b.setAttribute("aria-current",b.dataset.cut===id?"true":"false");
      if(b.dataset.cut===id&&follow) {
        const a=b.getBoundingClientRect(),r=this.scroll.getBoundingClientRect();
        if(a.left<r.left||a.right>r.right) this.scroll.scrollLeft+=a.left-r.left-20;
      }
    }
  }
}
