"use strict";

function firstHalfButton(clip){
  const b=btn(tr("前半1/2クリップを生成","Slow first half to 0.5×"),async()=>{
    const owner=pid;
    await V("slow-half",{job:clip.job,kind:"final"});
    if(owner!==pid)return;
    if(b.isConnected)closeDlg();
    await refresh(true);
    toast(tr("前半を0.5倍速にした完成候補を予約しました","Queued a half-speed first half as a final candidate"));
  });
  b.disabled=!!(state.project?.readonly||clip.stale||clip.short||clip.fps!==state.video.cfg.fps);
  b.title=state.project?.readonly?tr("読み取り専用です","Read-only project"):
    b.disabled?tr("現在の尺・音源・FPSで使える2パス完成動画を選んでください。","Choose a two-pass final with current timing, audio and FPS."):
    tr("映像の前半をコマ補間で0.5倍速にし、同じ尺の完成候補をこのシーンに追加します。音声と採用は変わりません。",
      "Interpolate the first half at 0.5× as a new final of the same length in this scene. Keeps audio and the current selection.");
  return b;
}

function slowButton(clip,kind="final"){
  const b=btn(tr("スロー動画を作成","Create slow motion"),async()=>{
    const source={job:clip.job,kind},owner=pid;
    const info=await V("slow-info",source);
    if(owner===pid&&b.isConnected&&$("dialog").open)clipRangeDialog(source,info);
  });
  b.disabled=!!state.project?.readonly;
  b.title=tr("区間を指定して、別のカットインを作成します。","Select a range to create a separate cut-in.");
  return b;
}

function cutinRangeButton(scene){
  const item=footageEntries("",[scene])[0],range=scene.f.cutin_range;
  const detail=item?tr("新しい配置で使う範囲を指定","Set the default range for new placements"):
    tr("完成動画か超解像を採用してください","Adopt a final or upscale first");
  const button=sceneSetting(tr("使用範囲","Range"),async()=>{
    const source={job:item.job,kind:item.mode},owner=pid;
    const info=await V("cutin-range",source);
    if(owner===pid)clipRangeDialog(source,info,true);
  },!!range,detail+(range?" · "+(range.start+1)+"–"+range.end+" f":""),"cutin-range");
  button.disabled=!item||!!state.project?.readonly;
  return button;
}

function clipRangeDialog(source,info,usage=false){
  const {cut,frames,fps,target,size}=info,owner=pid;
  const minimum=usage?1:2;
  const panel=openDlg(cut+" · "+(usage?tr("使用範囲","Placement range")+" · "+modeName(source.kind):
    tr("スロー動画を作成","Create slow motion")+" · 0.5×"));
  const form=el("div","slow-editor");panel.append(form);
  const seconds=n=>(n/fps).toFixed(3);
  const span=n=>seconds(n)+" s · "+n+" f";
  const video=mediaPlayer(form,source.kind==="upscale"?upscaleSrc(source.job):videoSrc(source.job),false);
  video.muted=true;
  const current=el("span");
  line(form,el("span","",tr("元動画","Source")+"  "+span(frames)+" · "+size.join("×")+" · "+fps+" fps"),current);
  const presets=el("div","line slow-presets");form.append(presets);
  const half=Math.ceil(frames/2),locked=Math.ceil(target/2);
  const fit=el("input"),check=el("label","checkline");
  fit.type="checkbox";fit.id="slowFit";
  fit.disabled=locked<2||locked>frames||target<fps/10||target>fps*60;
  check.append(fit,document.createTextNode(tr("元のシーン尺に合わせる","Match scene length")+(target>0?"  "+span(target):"")));
  if(fit.disabled)check.append(el("small","warn",locked>frames?tr("元動画の長さが足りません","Source too short"):
    tr("この尺では使用できません","Unavailable for this duration")));
  const selection=el("div","slow-track"),bar=el("div"),head=el("i");
  selection.append(bar,head);
  if(!usage)form.append(check);
  form.append(selection);
  const controls=el("div","slow-fields");form.append(controls);
  const summary=el("strong","slow-summary");summary.setAttribute("role","status");form.append(summary);
  const name=usage?null:field(form,tr("素材名","Name"),"");
  if(name){name.maxLength=100;name.id="slowName";}
  const note=el("small","info",usage?tr("MV編集に新しく配置する区間です。生成尺や配置済みのクリップは変わりません。「全体」で指定を解除できます。",
    "Applies to new placements only. Generation length and existing placements stay unchanged. Full clears the range."):
    tr("元動画を等速で確認できます。指定区間をコマ補間し、無音のカットインとして追加します。MV編集の配置は変わりません。",
    "Preview the source at normal speed. Interpolate the selection into a silent cut-in. Existing placements stay unchanged."));
  form.append(note);
  if(usage&&info.adjusted)form.append(el("small","warn",tr(
    "保存した範囲をこの動画の尺に合わせて表示しています。保存するまで元の指定は残ります。",
    "Showing the range fitted to this take. Your previous setting is kept until you save.")));
  const agree=usage?null:cutinUpgrade(form);

  let start=info.start??0,end=info.end??frames,autoName="",looping=false,raf=0;
  const clamp=(n,min,max)=>Math.max(min,Math.min(max,n));
  const position=()=>clamp(Math.floor(video.currentTime*fps+1e-5),0,frames-1);
  const loop=btn("",()=>{
    if(looping){stop();return;}
    looping=true;loopLabel();video.currentTime=start/fps;
    return video.play().catch(error=>{stop();throw error;});
  });
  function loopLabel(){
    loop.textContent=looping?tr("停止","Stop"):tr("区間を繰り返し再生","Loop selection");
    loop.setAttribute("aria-pressed",String(looping));
  }
  function stop(){
    looping=false;video.pause();loopLabel();
  }
  function tick(){
    if(!video.isConnected||!$("dialog").open)return;
    if(looping&&!video.seeking&&(video.currentTime>=end/fps||video.currentTime<start/fps-0.001))
      video.currentTime=start/fps;
    head.style.left=position()/frames*100+"%";
    current.textContent=tr("現在 ","Now ")+(position()+1)+" f";
    if(!video.paused)raf=requestAnimationFrame(tick);
  }
  video.onplay=video.onseeked=()=>{cancelAnimationFrame(raf);tick();};
  video.onpause=()=>{
    if(!video.ended){looping=false;loopLabel();}
    cancelAnimationFrame(raf);
  };
  video.onended=()=>{
    if(looping&&video.isConnected&&$("dialog").open){
      video.currentTime=start/fps;
      video.play().catch(stop);
    }
  };
  loopLabel();tick();

  function endpoint(first){
    const label=first?tr("開始","Start"):tr("終了","End");
    const row=el("div","slow-point");controls.append(row);
    const range=el("input"),num=el("input"),time=el("input");
    range.type="range";num.type=time.type="number";
    num.id=(usage?"cutin":"slow")+(first?"In":"Out");range.id=num.id+"Range";time.id=num.id+"Time";
    for(const input of [num,time,range]){
      input.setAttribute("aria-label",label+(input===time?tr("（秒）"," (seconds)"):tr("（コマ）"," (frame)")));
      input.step=input===time?"0.001":"1";
    }
    const change=value=>{
      stop();
      if(first){
        start=clamp(value,0,fit.checked?frames-locked:end-minimum);
        if(fit.checked)end=start+locked;
      }else end=clamp(value,start+minimum,frames);
      update(first?start:end-1);
    };
    const set=btn(tr("現在位置","Use playhead"),()=>change(position()+(first?0:1)));
    set.setAttribute("aria-label",label+tr("を現在位置に設定"," at playhead"));
    row.append(el("span","",label),range,num,el("small","","f"),time,el("small","","s"),set);
    range.oninput=()=>change(+range.value-(first?1:0));
    num.onchange=()=>Number.isFinite(num.valueAsNumber)?change(Math.round(+num.value)-(first?1:0)):update();
    time.onchange=()=>Number.isFinite(time.valueAsNumber)?change(Math.round(+time.value*fps)):update();
    return ()=>{
      const min=first?1:start+minimum,max=first?(fit.checked?frames-locked+1:end-minimum+1):frames;
      // Both sliders use the entire source as their scale, even with length locked.
      num.min=min;num.max=max;num.value=first?start+1:end;
      range.min=1;range.max=frames;range.value=num.value;
      time.min=seconds(first?0:min);time.max=seconds(first?max-1:max);time.value=seconds(first?start:end);
      for(const input of [range,num,time,set])input.disabled=!first&&fit.checked;
    };
  }
  const drawIn=endpoint(true),drawOut=endpoint(false);
  const options=[tr("全体","Full"),tr("前半","First half"),tr("後半","Second half"),tr("指定区間","Custom")];
  const choices=options.map((label,i)=>{
    const b=btn(label,()=>{
      if(i===3){const n=$(usage?"cutinIn":"slowIn");n.focus();n.select();return;}
      stop();
      if(i===0)fit.checked=false;
      const length=i===0?frames:fit.checked?locked:Math.max(minimum,half);
      start=i===2?frames-length:0;
      end=start+length;
      update(start);
    });
    presets.append(b);return b;
  });
  presets.append(loop);
  fit.onchange=()=>{
    stop();
    if(fit.checked){
      start=end===frames&&start>0?frames-locked:Math.min(start,frames-locked);
      end=start+locked;
    }
    update(start);
  };
  const save=btn(usage?tr("使用範囲を保存","Save range"):tr("カットインを作成","Create cut-in"),async()=>{
    if(owner!==pid||!valid()||agree&&!agree.checked)return;
    stop();
    if(usage){
      await V("cutin-range-save",{...source,info,start,end});
      if(owner!==pid)return;
      closeDlg();await refresh(true);toast(cut+tr(" の使用範囲を保存しました"," range saved"));return;
    }
    const result=await V("slow-create",{...source,info,start,end,fit:fit.checked,name:name.value,upgrade:!!agree?.checked});
    if(owner!==pid)return;
    closeDlg();cutinBoard=true;marked.clear();
    if(!["final","all"].includes(boardDisplay.filter.video))boardDisplay.filter.video="all";
    if(boardDisplay.scene!=="final")boardDisplay.scene="all";
    switchPhase("video");
    await refresh(true);
    $("rows").querySelector('[data-cut="'+result.id+'"]')?.scrollIntoView({block:"nearest"});
    toast(result.id+tr(" のスロー動画を予約しました"," slow motion queued"));
  },"primary");
  save.id=usage?"saveCutinRange":"slowCreate";
  actions(panel,btn(t("cancel"),closeDlg),save);
  const length=()=>fit.checked?target:2*(end-start);
  const valid=()=>usage?start>=0&&start<end&&end<=frames:length()>=fps/10&&length()<=60*fps;
  function update(seek){
    drawIn();drawOut();
    if(seek!=null)video.currentTime=(seek+.1)/fps;
    bar.style.left=start/frames*100+"%";bar.style.width=(end-start)/frames*100+"%";
    const section=start===0&&end===frames?0:end-start===(fit.checked?locked:half)&&start===0?1:
      end-start===(fit.checked?locked:half)&&end===frames?2:3;
    choices.forEach((b,i)=>b.setAttribute("aria-pressed",String(i===section)));
    if(usage){
      summary.textContent=tr("使用範囲 ","Use ")+(start+1)+"–"+end+" f · "+span(end-start);
      save.disabled=!valid();return;
    }
    const label=cut+" "+modeName("slow")+" ("+options[section]+")";
    if(name.value===autoName)name.value=label;
    autoName=label;
    summary.textContent=tr("使用区間 ","Selection ")+span(end-start)+"  →  0.5×  "+span(length());
    summary.classList.toggle("warn",!valid());
    if(!valid())summary.textContent+=tr("　仕上がりを0.1～60秒にしてください"," · Choose 0.1–60 s output");
    save.disabled=!valid()||!!agree&&!agree.checked;
  }
  if(agree)agree.onchange=()=>update();
  update(usage?start:undefined);
}

function slowClipDialog(scene,clip){
  const r=clip.slow,p=openDlg(scene.id+" · "+modeName("slow"));
  const duration=r.first_half?r.frames/r.fps:clip.cutin_ms/1000;
  videoDetailProgress(p,scene,clip,"clips");
  if(clip.status==="done"&&!clip.missing_file)mediaPlayer(p,videoSrc(clip.job));
  p.append(el("p","info",r.cut+" · "+(r.kind==="upscale"?tr("超解像","Upscaled"):tr("完成動画","Final"))+
    " · …"+r.job.slice(-8)+" · "+(r.start+1)+"–"+r.end+" f → "+duration.toFixed(3)+" s · "+r.fps+" fps"+
    (r.first_half?tr(" · 前半1/2・コマ補間"," · First half, interpolated"):"")+
    (r.fit?tr(" · 元のシーン尺"," · Matched scene length"):"")));
  if(clip.status==="done"){
    if(clip.missing_file){actions(p,candidateDeleteButton("video",clip));return;}
    actions(p,videoChoice(scene,clip,{detail:true}),candidateDeleteButton("video",clip),...(r.first_half?[lastFrameButton(scene,clip)]:[]),
      slowButton(clip),faceRepairButton(scene,clip));return;
  }
  const pending=["queued","running"].includes(clip.status);
  if(!pending)p.append(el("p","warn",clip.detail||t(clip.status)));
  const action=btn(pending?tr("この処理を中止","Cancel this job"):tr("同じ区間で再試行","Retry selection"),async()=>{
    await V(pending?"slow-cancel":"slow-retry",{job:clip.job});
    closeDlg();await refresh(true);
  });
  action.disabled=!!state.project?.readonly;
  actions(p,...(pending?[]:[candidateDeleteButton("video",clip)]),action);
}
