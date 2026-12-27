"use strict";
// Board ordering remains independent of the preview's stage/adoption priority.
function orderedStills(scene) {
  const items=[...(scene.takes||[])].reverse();
  if(scene.chosen) items.sort((a,b)=>Number(b.job===scene.chosen)-Number(a.job===scene.chosen));
  return items;
}
function orderedVideos(scene) {
  return [...(scene.upscales||[]).map(x=>({...x,kind:"upscale"})),...(scene.clips||[]).map(x=>({...x,kind:"video"}))];
}
// Project only the board strip. Timeline playback, exports and actions read the original scene.
function visibleCandidates(scene,mode,sort,filter) {
  let items;
  if(mode==="video") {
    items=orderedVideos(scene);
    if(sort!=="standard") {
      // Within each source the standard array is newest first, including legacy untimed entries.
      if(sort==="oldest")items.reverse();
      const direction=sort==="newest"?-1:1;
      items.sort((a,b)=>direction*((a.created_us||0)-(b.created_us||0)));
    }
  } else if(sort==="standard") {
    items=orderedStills(scene);
  } else {
    // Takes are returned in SQLite insertion order, also for imported and older stills.
    items=[...(scene.takes||[])];
    if(sort==="newest")items.reverse();
  }
  if(filter==="all")return items;
  return items.filter(item=>{
    const stage=item.kind==="upscale"?"upscale":item.mode;
    if(filter==="adopted"||filter==="unadopted") {
      const pick=mode==="image"?scene.chosen:stage==="upscale"?scene.upscaled:scene[stage];
      return (pick===item.job||(mode==="image"&&scene.end_chosen===item.job))===(filter==="adopted");
    }
    return stage===filter;
  });
}
function previewSource(scene) {
  if(scene.preview_source)return scene.preview_source;
  const still=!scene.t2v&&orderedStills(scene).find(x=>x.image&&!x.missing_file&&(x.job===scene.chosen||(x.still_role!=="end"&&x.job!==scene.end_chosen)));
  const image=still?"/img/"+still.image:"";
  for(const mode of ["upscale","final","draft","rough"]) {
    const group=mode==="upscale"?scene.upscales||[]:(scene.clips||[]).filter(x=>x.mode===mode);
    const chosen=scene[mode==="upscale"?"upscaled":mode];
    if(mode!=="upscale"&&group.some(x=>x.job===chosen&&x.missing_file))continue;
    const items=group.filter(x=>x.status==="done"&&!x.short&&!x.missing_file&&!(x.stale&&(x.external||x.imported_source)));
    const video=items.find(x=>x.job===chosen)||items[0];
    if(video)return {kind:"video",url:(mode==="upscale"?"/upscaled/":"/videos/")+video.job+".mp4",
      job:video.job,mode,...(video.handles?{handles:video.handles}:{}),...(video.external?{external:video.external}:{}),...(video.timing_fit?{timing_fit:video.timing_fit}:{}),stale:!!video.stale,fallback:image};
  }
  return {kind:image?"image":"empty",url:image,job:still?.job||""};
}
function previewPlan(cuts,fps=24) {
  // Match Python round() in ltx.frame, including exact half-frame ties.
  const frame=ms=>{const n=Math.trunc(ms)*Math.trunc(fps)/1000,k=Math.floor(n);return n-k===.5?k+(k%2):Math.round(n);};
  const scenes=[],invalid=[];
  for(const s of cuts) {
    const a=Number(s.f.start_ms),b=Number(s.f.end_ms);
    if(s.f.start_ms==null||s.f.end_ms==null||s.f.start_ms===""||s.f.end_ms===""||!Number.isFinite(a)||!Number.isFinite(b)||a<0||b<=a) {invalid.push(s.id);continue;}
    const start=frame(a)/fps,end=frame(b)/fps;
    if(end<=start) {invalid.push(s.id);continue;}
    const still=!s.t2v&&orderedStills(s).find(x=>x.image&&!x.missing_file&&(x.job===s.chosen||(x.still_role!=="end"&&x.job!==s.end_chosen)));
    const source=previewSource(s);
    let thumbnail="";
    if(still) thumbnail="/thumb/"+still.image;
    else if(source.kind==="image"&&source.url) thumbnail=source.url.replace("/img/","/thumb/");
    else if(source.kind==="video") {
      const folder=source.mode==="upscale"?"upscaled":"videos";
      thumbnail="/thumb/"+folder+"/"+source.job+".jpg";
    }
    scenes.push({id:s.id,...(s.placement?{scene:s.scene}:{}),num:s.num||Number(s.f.order)||scenes.length+1,start,end,label:s.f.lyric||s.f.section||s.f.shot_ja||s.id,
      thumbnail,source,color:s.color||{},boundary:s.boundary||null,
      effects:s.effects,window:s.effect_window,skipGlobal:s.skip_global});
  }
  scenes.sort((a,b)=>a.start-b.start);
  for(let i=1;i<scenes.length;i++) if(scenes[i].start<scenes[i-1].end) invalid.push(scenes[i].id);
  return {scenes,invalid};
}
function retroActive(r){
  return !!(r?.enabled&&r.strength&&((r.tone!=="none"&&r.tone_strength)||
    r.aberration||r.halation||r.red_bleed||r.tape||r.tube||r.edge));
}
function globalGrade(color,retro){
  if(retroActive(retro))return {...color,retro};
  return Object.keys(color||{}).length?color:null;
}
function activeGlobalColor(edit){
  return edit?.global_enabled===false?null:globalGrade(edit?.global_color,edit?.retro);
}
function effectLengths(e,span){
  const head=e.mode==="out"?0:e.inFrames,tail=e.mode==="in"?0:e.outFrames;
  const scale=Math.min(1,span/(head+tail));
  return {head:head*scale,tail:tail*scale};
}
// Evaluate against the placement's trimmed frames, including when a cut-in
// hides some of them. Boundary handles clamp to the nearest effect endpoint.
function clipGrade(color,effects,frame,span,master){
  const out={...color},f=Math.max(0,Math.min(span,frame)),t=span?f/span:0;
  for(const [key,e] of Object.entries(effects||{})){
    if(key==="camera"){
      const p=e.ease==="smooth"?t*t*(3-2*t):t;
      const axis=k=>e[k+"Start"]+(e[k+"End"]-e[k+"Start"])*p;
      out.camera={zoom:axis("zoom"),x:color.flip_horizontal?100-axis("x"):axis("x"),y:axis("y")};
      continue;
    }
    const normal=key==="brightness"?0:color[key]||0;
    let value=normal;
    if(e.mode==="full")value=e.start+(e.end-e.start)*t;
    else if(!span)value=e.mode==="out"?e.end:e.start;
    else{
      const {head,tail}=effectLengths(e,span);
      if(head&&f<head)value=normal+(e.start-normal)*(1-f/head);
      else if(tail&&span-f<tail)value=normal+(e.end-normal)*(1-(span-f)/tail);
    }
    if(key==="saturation"&&out.sepia&&value<normal)out.sepia*=(100+value)/(100+normal);
    out[key==="brightness"?"fade":key]=value;
  }
  if(master)out.master=master;
  return out;
}
function previewSceneAt(scenes,time) {return scenes.find(s=>s.start<=time&&time<s.end)||null;}
function previewClipTime(source,local,duration){
  const fit=source.timing_fit,handles=source.handles||{};
  if(source.freeze)local=.5/fit.fps;
  if(fit)local+=(fit.target[0]-fit.origin[0])/fit.fps;
  duration=source.external?.duration??(fit?(fit.origin[1]-fit.origin[0])/fit.fps:duration);
  if(Math.abs(local)<1e-9)local=0;
  if(Math.abs(local-duration)<1e-9)local=duration;
  let url=source.url;
  if(local<0&&handles.before){
    url="/clip-handles/"+source.job+"/before.mp4";
    duration=handles.before/handles.fps;local+=duration;
  }else if(local>=duration&&handles.after){
    url="/clip-handles/"+source.job+"/after.mp4";
    local-=duration;duration=handles.after/handles.fps;
  }
  if(local>=0&&source.external?.fit==="loop"&&duration>0)local%=duration;
  return {url,time:Math.max(0,Math.min(local,duration-.0001)),hold:source.freeze?"freeze":local<0?"head":local>=duration?"tail":""};
}
function previewSample(scene,songTime){
  return previewClipTime(scene.source,songTime-scene.start,scene.end-scene.start);
}
if(typeof module!=="undefined") module.exports={orderedStills,orderedVideos,visibleCandidates,previewSource,previewPlan,previewSceneAt,clipGrade};
