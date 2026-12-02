let disposeBoundaryTiming = null;

function timingFitText(fit,clip={}) {
  const [a,b]=fit.origin,[start,end]=fit.target,parts=[];
  const note=(count,ja,en)=>{if(count>0)parts.push(tr(ja.replace("#",count),en.replace("#",count)));};
  const before=clip.handles?.before||0;
  const after=clip.external?Math.round(clip.external.duration*fit.fps)-(b-a):(clip.handles?.after||0);
  const head=Math.max(0,Math.min(end,a)-start);
  const tail=Math.max(0,end-Math.max(start,b));
  const realHead=Math.max(0,Math.min(end,a)-Math.max(start,a-before));
  const realTail=Math.max(0,Math.min(end,b+after)-Math.max(start,b));
  note(realHead,"前の素材を#f使用","use #f of preceding footage");
  note(head-realHead,"先頭#f保持","hold first frame for #f");
  note(Math.min(start,b)-a,"先頭#fカット","trim #f from start");
  note(b-Math.max(end,a),"末尾#fカット","trim #f from end");
  note(realTail,"後の素材を#f使用","use #f of following footage");
  if(clip.external?.fit==="loop")note(tail-realTail,"#fループ","loop for #f");
  else note(tail-realTail,"末尾#f保持","hold last frame for #f");
  return parts.join(" · ")||tr("調整なし","No adjustment");
}

function boundaryTimingDialog(left) {
  const right=state.cuts.find(s=>s.id===left.boundary.to);
  const {revision,audioKey,cfg,vocals,undoBoundary}=state.video,owner=pid,fps=cfg.fps;
  const first=left.frame_window.start,last=right.frame_window.end,edge=left.frame_window.end;
  const p=openDlg(left.id+" → "+right.id+" · "+tr("境界のタイミング","Boundary timing"));
  const source=field(p,tr("試聴音源","Audition source"),"","select");
  source.append(option("mix",guideLabel(false)));
  if(vocals?.stem)source.append(option("vocals",guideLabel(true)));
  const label=el("p"),canvas=el("canvas","boundary-wave");
  canvas.width=900;canvas.height=116;
  const slider=field(p,tr("境界位置（曲の先頭からのフレーム）","Boundary (frame from song start)"),edge);
  slider.type="range";slider.min=first+1;slider.max=last-1;slider.step=1;slider.value=edge;
  p.append(label,canvas);
  actions(p,btn(tr("−1フレーム","−1 frame"),()=>change(frame-1)),
    btn(tr("＋1フレーム","+1 frame"),()=>change(frame+1)));
  const info=el("p","info"),leftNote=el("div"),rightNote=el("div");
  let frame=edge,from=0,to=0,buffer=null,peaks=null,ctx=null,playing=null,request=null,closed=false;
  let audition=0;
  const stop=()=>{audition++;if(playing){playing.stop();playing=null;}};
  disposeBoundaryTiming=()=>{closed=true;request?.abort();stop();if(ctx)ctx.close().catch(()=>{});disposeBoundaryTiming=null;};
  function draw(){
    const g=canvas.getContext("2d"),w=canvas.width,h=canvas.height;
    g.fillStyle="#16191b";g.fillRect(0,0,w,h);
    g.fillStyle="#75b8ac";
    if(peaks)peaks.forEach((v,x)=>g.fillRect(x,(1-v)*h/2,1,Math.max(1,v*h)));
    for(const [n,color] of [[edge,"#c4c7ca"],[frame,"#ffbc72"]]){
      if(n>=from&&n<=to){g.fillStyle=color;g.fillRect(Math.min(w-2,(n-from)*w/(to-from)),0,2,h);}
    }
  }
  function listenable(ready){for(const b of listen)b.disabled=!ready;}
  async function loadWave(){
    request?.abort();const task=request=new AbortController();
    from=Math.max(first,frame-2*fps);to=Math.min(last,frame+2*fps);
    buffer=null;peaks=null;listenable(false);draw();
    info.textContent=audioKey?tr("波形を読み込み中…","Loading waveform…"):tr("試聴には原曲WAVが必要です。","Add a song WAV to audition.");
    if(!audioKey)return;
    try{
      ctx??=new AudioContext();
      const q=new URLSearchParams({pid:owner,key:audioKey,fps,source:source.value,start:from,end:to});
      const res=await fetch("/api/boundary-audio?"+q,{signal:task.signal});
      if(!res.ok)throw Error((await res.json()).error||res.statusText);
      const data=await ctx.decodeAudioData(await res.arrayBuffer());
      if(closed||task!==request)return;
      buffer=data;peaks=new Float32Array(canvas.width);
      for(let ch=0;ch<data.numberOfChannels;ch++){
        const samples=data.getChannelData(ch);
        for(let i=0;i<samples.length;i++){
          const x=Math.floor(i*peaks.length/samples.length);
          peaks[x]=Math.max(peaks[x],Math.abs(samples[i]));
        }
      }
      const peak=Math.max(.01,...peaks);
      peaks=peaks.map(value=>.9*value/peak);
      listenable(true);draw();info.textContent=tr("灰色は保存済みの境界、橙色は試聴する境界です。","Gray marks the saved boundary. Orange marks the audition boundary.");
    }catch(err){if(!closed&&task===request)info.textContent=tr("波形を読み込めません。","Waveform unavailable. ")+err.message;}
  }
  async function play(before,after){
    if(!buffer)return;
    stop();const turn=audition;await ctx.resume();if(closed||!buffer||turn!==audition)return;
    const a=Math.max(from,frame-before*fps),b=Math.min(to,frame+after*fps);
    playing=ctx.createBufferSource();playing.buffer=buffer;playing.connect(ctx.destination);
    playing.start(0,(a-from)/fps,(b-a)/fps);
  }
  const listen=[
    btn(tr("前を聴く","Play before"),()=>play(1,0)),
    btn(tr("後を聴く","Play after"),()=>play(0,1)),
    btn(tr("境界をまたいで聴く","Play across"),()=>play(1,1))
  ];
  actions(p,...listen,btn(tr("停止","Stop"),stop));
  p.append(info,leftNote,rightNote);
  function impact(s,target){
    const clip=s.preview_source;
    if(clip?.kind!=="video")return s.id+" · "+tr("新しい区間で生成","Generate using the new interval");
    if(clip.stale)return s.id+" · "+tr("旧条件のクリップを確認してください","Review the existing stale clip");
    return s.id+" · "+timingFitText({origin:clip.timing_fit?.origin||[s.frame_window.start,s.frame_window.end],target,fps},clip);
  }
  const save=btn(t("save"),async()=>{
    if(owner!==pid)throw Error(tr("プロジェクトが変わりました","Project changed"));
    await V("boundary-shift",{cut:left.id,next:right.id,frame,fps,audio:audioKey,revision});
    closeDlg();await refresh(true);
  },"primary");
  const buttons=[btn(tr("閉じる","Close"),closeDlg),save];
  if(!state.project?.readonly&&undoBoundary?.[0]===left.id&&undoBoundary[1]===right.id){
    buttons.unshift(btn(tr("直前の境界移動を戻す","Undo last boundary move"),async()=>{
      if(owner!==pid)throw Error(tr("プロジェクトが変わりました","Project changed"));
      await V("undo",{revision});closeDlg();await refresh(true);
    }));
  }
  actions(p,...buttons);
  function change(n){
    stop();frame=Math.max(first+1,Math.min(last-1,n));slider.value=frame;
    const delta=frame-edge;
    label.textContent=(frame/fps).toFixed(3)+" s · "+frame+"f ("+(delta>0?"+":"")+delta+"f)";
    leftNote.textContent=impact(left,[first,frame]);rightNote.textContent=impact(right,[frame,last]);
    save.disabled=frame===edge||!!state.project?.readonly;
    if(to<=from||frame-fps<from&&from>first||frame+fps>to&&to<last)loadWave();else draw();
  }
  slider.oninput=()=>change(Number(slider.value));
  canvas.onclick=e=>{const rect=canvas.getBoundingClientRect();change(Math.round(from+(to-from)*(e.clientX-rect.left)/rect.width));};
  source.onchange=()=>{stop();loadWave();};change(edge);
}
