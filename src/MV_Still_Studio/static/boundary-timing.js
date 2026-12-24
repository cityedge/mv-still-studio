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

function undoCutLabel(video){
  if(video.undoCut==="split")return tr("直前の分割を戻す","Undo last split");
  if(video.undoCut==="merge")return tr("直前の結合を戻す","Undo last merge");
  return tr("直前の境界移動を戻す","Undo last boundary move");
}
async function reviewCut(panel,video,move,back){
  const anchor=panel.firstChild;
  const owner=pid,summary=await V("cut-review",move);
  if(owner!==pid||!$("dialog").open||anchor!==panel.firstChild)return;
  if(video.revision!==state.video.revision)throw Error(tr("カット表を開き直してください","Reopen the cut sheet"));
  const {kind,left,right,first,edge,end,fps}=summary;
  const split=kind==="split",undo=kind==="undo",merge=kind==="merge";
  const p=openDlg(undo?undoCutLabel(video):tr("カット変更の確認","Review cut changes"));
  const seconds=n=>(n/fps).toFixed(3)+" s";
  const before=left+" · "+seconds(edge-first),after=left+" · "+seconds(end-first);
  const pair=before+" ＋ "+right+" · "+seconds(end-edge);
  p.append(el("h3","",end<edge?before+" → "+after+" ＋ "+right+" · "+seconds(edge-end):pair+" → "+after));
  let copy,policy,restore;
  if(undo){
    p.append(el("p","",tr("カット表と元の採用を復元します。後から生成した候補と自由配置は残ります。企画確定は戻りません。",
      "Restore the cut sheet and original picks. Later takes and free placements stay. The plan remains finalized.")));
    if(summary.undo_kind==="split")p.append(el("p","warn",right+tr(" は非表示になり、その素材は保管されます。"," will be hidden with its media retained.")));
    if(summary.edited){
      restore=field(p,tr("カット変更後に同期配置が変更されています","Synced placement was edited later"),"","select");
      restore.append(option("keep",tr("新しいトリム・固定・ロックを維持","Keep newer trims, pin and lock")),
        option("restore",tr("カット変更前の状態を復元","Restore earlier trim, pin and lock")));
    }
  }else if(split){
    p.append(el("p","",tr("前半は現在の文と素材を使います。後半には生成設定を引き継ぎ、開始画像・動画の採用は空にします。",
      "Keep the original prompts and footage on the first half. Copy settings to the second half without a chosen start or video.")));
    const label=el("label","checkline");copy=el("input");copy.type="checkbox";
    label.append(copy,document.createTextNode(tr("後半にも画像・動画の文をコピー","Copy still and video prompts to the second half")));p.append(label);
    if(summary.flf)p.append(el("p","info",tr("FLF2Vの開始は前半、終了は後半に残ります。分割点の両側の画像を新しく用意してください。",
      "Keep the outer first and last frames. Prepare both new frames at the split.")));
  }else if(merge){
    p.append(el("p","",left+tr(" の入力方式・設定・文を使い、歌詞をつなぎます。演出を再確認してください。"," keeps its input mode, settings and prompts. Check direction for both lyrics.")),
      el("p","info",right+tr(" の素材・採用・同期配置は退避します。自由配置は変わりません。"," and its picks, media and synced edits are retained off the board. Free clips stay in place.")));
    if(summary.flf)p.append(el("p","info",summary.last_image?tr("後ろの採用終了画像を引き継ぎます。","Inherit the second cut’s chosen last frame."):tr("結合後の終了画像を用意してください。","Choose a new last frame.")));
    if(summary.missing.length){
      const names={rough_pick:tr("ラフ","Rough"),draft_pick:tr("1パス","Pass 1"),final_pick:tr("完成","Final"),upscale_pick:tr("超解像","Upscale")};
      p.append(el("p","warn",summary.missing.map(k=>names[k]).join(" · ")+tr(" は新区間を覆えないため採用を解除します。必要に応じて再生成してください。",
        " cannot cover the new interval. These picks will be cleared. Regenerate as needed.")));
    }
  }
  for(const row of summary.sync){
    const edits=[row.pinned&&tr("固定","Pinned"),row.locked&&tr("ロック","Locked"),row.trimmed&&tr("トリム","Trim"),row.priority&&tr("優先区間","Priority")].filter(Boolean);
    if(edits.length)p.append(el("p","info",row.scene+" · "+edits.join(" · ")));
  }
  if(!undo&&summary.conflict){
    if(summary.long)p.append(el("p","warn",tr("新しい終点より長い生成テイクがあります。","A generated take extends beyond the new end.")));
    policy=field(p,tr("前側の同期配置","First synced placement"),"","select");
    policy.append(option("keep",tr("長尺・編集済み範囲を維持（必要時はテイクを固定）","Keep extensions and edited range, pinning the take if needed")),
      option("adjust",tr("新しい枠に合わせる（トリム・固定・ロックを解除）","Follow new bounds and clear trims, pin and lock")));
    p.append(el("p","info",tr("優先区間と効果の指定は残し、表示可能な区間だけに適用します。","Priority and transition settings remain and apply where visible.")));
  }
  const accept=btn(undo?tr("変更を戻す","Restore cuts"):split?tr("分割する","Split cut"):tr("結合する","Merge cuts"),async()=>{
    if(owner!==pid)throw Error(tr("作品を開き直してください","Reopen project"));
    const data={...move,cut_token:summary.token,copy_text:!!copy?.checked,policy:policy?.value||"keep",
      restore_sync:restore?.value==="restore"};
    if(!video.plan.confirmed)return confirmPlan(p,video,data);
    await V("cut-change",data);closeDlg();await refresh(true);
  },"primary");
  actions(p,btn(t("cancel"),back||closeDlg),accept);
}
function cutRequest(video,kind){
  return {kind,revision:video.revision,audio:video.audioKey,fps:video.cfg.fps};
}
function boundaryTimingDialog(left,mode="",initial=null) {
  const right=state.cuts.find(s=>s.id===left.frame_window.next);
  const video=state.video,{revision,audioKey,cfg,vocals,undoBoundary}=video,owner=pid,fps=cfg.fps;
  const first=left.frame_window.start,limit=left.frame_window.end;
  const adjacent=right&&limit===right.frame_window.start&&Number(left.f.end_ms)===Number(right.f.start_ms);
  const split=mode==="split"||!adjacent,last=split?limit:right.frame_window.end,edge=split?Math.floor((first+last)/2):limit;
  const p=openDlg(left.id+" · "+tr("カット編集","Edit cut"));
  const bar=el("div","cut-edit-tools");p.append(bar);
  const tab=(label,fn,active=false)=>bar.append(btn(label,fn,active?"on":""));
  if(adjacent)tab(tr("境界移動","Move boundary")+" → "+right.id,()=>boundaryTimingDialog(left),!split);
  if(limit-first>=2)tab(tr("このシーンを分割","Split this scene"),()=>boundaryTimingDialog(left,"split"),split);
  if(adjacent&&!state.project?.readonly)tab(tr("結合","Merge")+" → "+right.id,
    ()=>reviewCut(p,video,{...cutRequest(video,"merge"),cut:left.id,next:right.id},()=>boundaryTimingDialog(left)));
  if(video.undoCut&&!state.project?.readonly)tab(undoCutLabel(video),()=>reviewCut(p,video,cutRequest(video,"undo")));
  if(last-first<2){
    p.append(el("p","info",tr("分割には2フレーム以上が必要です。","Splitting requires at least two frames.")));return;
  }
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
    for(const [n,color] of [[split?-1:edge,"#c4c7ca"],[frame,"#ffbc72"]]){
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
      listenable(true);draw();info.textContent=split?tr("橙色が分割点です。波形をクリックして移動できます。","Click the waveform to move the orange split point."):tr("灰色は保存済みの境界、橙色は試聴する境界です。","Gray marks the saved boundary. Orange marks the audition boundary.");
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
  const save=btn(split?tr("分割内容を確認","Review split"):t("save"),async()=>{
    if(owner!==pid)throw Error(tr("プロジェクトが変わりました","Project changed"));
    if(split)return reviewCut(p,video,{...cutRequest(video,"split"),cut:left.id,frame},()=>boundaryTimingDialog(left,"split",frame));
    const move={cut:left.id,next:right.id,frame,fps,audio:audioKey,revision};
    if(!video.plan.confirmed){stop();return confirmPlan(p,video,move);}
    await V("boundary-shift",move);
    closeDlg();await refresh(true);
  },"primary");
  const buttons=[btn(tr("閉じる","Close"),closeDlg),save];
  if(!state.project?.readonly&&undoBoundary?.[0]===left.id&&undoBoundary[1]===right?.id){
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
    leftNote.textContent=impact(left,[first,frame]);rightNote.textContent=split?"":impact(right,[frame,last]);
    label.textContent+=" · "+((frame-first)/fps).toFixed(3)+" s ＋ "+((last-frame)/fps).toFixed(3)+" s";
    save.disabled=(!split&&frame===edge)||!!state.project?.readonly;
    if(to<=from||frame-fps<from&&from>first||frame+fps>to&&to<last)loadWave();else draw();
  }
  slider.oninput=()=>change(Number(slider.value));
  canvas.onclick=e=>{const rect=canvas.getBoundingClientRect();change(Math.round(from+(to-from)*(e.clientX-rect.left)/rect.width));};
  source.onchange=()=>{stop();loadWave();};change(initial??edge);
}
