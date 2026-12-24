"use strict";
// Same red/blue scale and robust bright-region estimator as MV Clip Studio Web.
// The meter observes ungraded pixels and never changes the scene settings.
const sceneTemperatureGain=.003;
const sceneTemperature=(()=>{
  // Solve R*(1+gain*t) = B*(1-gain*t). The meter shows the opposite of t.
  function estimate(r,b){
    if(!(r+b>0))return null;
    return Math.round((r-b)/((r+b)*sceneTemperatureGain));
  }
  function median(a){
    a.sort((x,y)=>x-y);
    const mid=a.length>>1;
    return a.length%2?a[mid]:(a[mid-1]+a[mid])/2;
  }
  function spotSample(data){
    const red=[],blue=[];
    for(let i=0;i<data.length;i+=4){
      if(data[i+3]<128)continue;
      red.push(data[i]);blue.push(data[i+2]);
    }
    if(!red.length)return null;
    const r=median(red),b=median(blue);
    return r+b<32||Math.max(r,b)>=250?null:estimate(r,b);
  }

  // Adapt WB QuickFix's bright, low-texture regions and robust color center
  // to a small playback sample. Work in the same RGB space as the slider.
  function weightedMedian(blocks,key){
    const sorted=blocks.slice().sort((a,b)=>a[key]-b[key]);
    let remaining=sorted.reduce((sum,p)=>sum+p.weight,0)/2;
    for(const p of sorted)if((remaining-=p.weight)<=0)return p[key];
  }
  function autoSample({data,width,height}){
    const blocks=[],size=6;
    for(let y=0;y<height;y+=size)for(let x=0;x<width;x+=size){
      let r=0,g=0,b=0,count=0,sum=0,squares=0;
      const bottom=Math.min(y+size,height),right=Math.min(x+size,width);
      for(let j=y;j<bottom;j++)for(let i=x;i<right;i++){
        const k=(j*width+i)*4,R=data[k],G=data[k+1],B=data[k+2];
        if(data[k+3]<128||Math.max(R,G,B)>=250||R+B<32)continue;
        const l=.299*R+.587*G+.114*B;
        r+=R;g+=G;b+=B;sum+=l;squares+=l*l;count++;
      }
      if(count<(bottom-y)*(right-x)*.4)continue;
      const light=sum/count,texture=Math.sqrt(Math.max(0,squares/count-light*light));
      const chroma=3*(Math.max(r,g,b)-Math.min(r,g,b))/(r+g+b);
      if(light<18||chroma>1.4)continue;
      // Include both ratios so a colored object with equal red and blue is not mistaken for gray.
      blocks.push({r,b,light,chroma,texture,u:Math.log((r+count)/(g+count)),v:Math.log((b+count)/(g+count))});
    }
    if(!blocks.length)return null;
    const percentile=(items,key,q)=>items.map(p=>p[key]).sort((a,b)=>a-b)[Math.floor((items.length-1)*q)];
    const floor=percentile(blocks,'light',.6);
    const bright=blocks.filter(p=>p.light>=floor);
    const limit=Math.max(.22,percentile(bright,'chroma',.72));
    const candidates=bright.filter(p=>p.chroma<=limit);
    for(const p of candidates)p.weight=p.light**2/((1+p.texture/24)*(1+(p.chroma/.45)**2));
    const u=weightedMedian(candidates,'u'),v=weightedMedian(candidates,'v');
    for(const p of candidates)p.distance=Math.hypot(p.u-u,p.v-v);
    const center=weightedMedian(candidates,'distance');
    for(const p of candidates)p.deviation=Math.abs(p.distance-center);
    const cutoff=Math.max(.055,center+4.15*weightedMedian(candidates,'deviation'));
    let red=0,blue=0;
    for(const p of candidates)if(p.distance<=cutoff){
      red+=p.weight*p.r/(p.r+p.b);
      blue+=p.weight*p.b/(p.r+p.b);
    }
    return estimate(red,blue);
  }

  return {autoSample,spotSample};
})();

class SceneTemperatureMeter {
  constructor(stage,row,pause){
    this.stage=stage;
    this.canvas=document.createElement("canvas");
    this.ctx=this.canvas.getContext("2d",{willReadFrequently:true});
    this.marker=el("span","color-point");stage.append(this.marker);
    this.output=el("output","","—");
    const label=el("span","",tr("推定値","Estimate"));
    label.title=tr("白・グレーの赤と青の偏り＋色温度設定の目安です。測定だけでは補正しません。",
      "Red/blue bias plus the temperature setting. Measuring does not apply corrections.");
    this.auto=btn(tr("自動","Auto"),()=>this.mode(false));
    this.pick=btn(tr("スポイト","Pick"),()=>{pause();this.mode(!this.picking);});
    this.pick.title=tr("映像内の白やグレーの部分をクリックして測定","Click a white or gray area to sample it");
    const direction=el("span","color-direction",tr("← 寒色　暖色 →","← Cool / Warm →"));
    row.append(label,this.output,direction,this.auto,this.pick);
    stage.onclick=e=>this.select(e);
    this.mode(false);
  }
  close(){this.stage.onclick=null;this.src=null;}
  mode(picking){
    this.picking=picking;this.point=null;this.next=0;
    this.stage.classList.toggle("picking",picking);
    this.pick.setAttribute("aria-pressed",String(picking));
    this.auto.setAttribute("aria-pressed",String(!picking));
    this.marker.hidden=true;this.output.textContent="—";
    if(this.src&&!picking)this.measure(this.src,this.w,this.h);
  }
  rect(){
    const box=this.stage.getBoundingClientRect(),{clientWidth:w,clientHeight:h}=this.stage;
    const scale=Math.min(w/this.w,h/this.h);
    return {x:(w-this.w*scale)/2,y:(h-this.h*scale)/2,scale,
      left:box.left+this.stage.clientLeft,top:box.top+this.stage.clientTop};
  }
  select(e){
    if(!this.picking||!this.src)return;
    const {x,y,scale,left,top}=this.rect();
    const px=Math.floor((e.clientX-left-x)/scale),py=Math.floor((e.clientY-top-y)/scale);
    if(px<0||py<0||px>=this.w||py>=this.h)return;
    this.point={x:this.flip?this.w-1-px:px,y:py};
    this.measure(this.src,this.w,this.h);
  }
  measure(src,w,h){
    this.src=src;this.w=w;this.h=h;
    if(this.picking&&!this.point)return;
    const now=performance.now();
    if(src.tagName==="VIDEO"&&!src.paused&&now<this.next)return;
    this.next=now+125;
    const scale=Math.min(1,192/Math.max(w,h)),ctx=this.ctx,c=this.canvas;
    const sw=this.point?11:Math.max(1,Math.round(w*scale)),sh=this.point?11:Math.max(1,Math.round(h*scale));
    if(c.width!==sw||c.height!==sh){c.width=sw;c.height=sh;}
    ctx.clearRect(0,0,sw,sh);
    // The marker is in picture coordinates. Sample the original pixels under
    // it even when the effect crops and pans across the source.
    const camera=this.camera,zoom=camera?100/camera.zoom:1;
    const x=camera?(1-zoom)*camera.x*w/100:0,y=camera?(1-zoom)*camera.y*h/100:0;
    if(this.point){
      const rect=this.rect(),px=this.flip?w-1-this.point.x:this.point.x;
      this.marker.hidden=false;
      this.marker.style.left=rect.x+(px+.5)*rect.scale+"px";
      this.marker.style.top=rect.y+(this.point.y+.5)*rect.scale+"px";
      ctx.drawImage(src,5-Math.floor(x+(this.point.x+.5)*zoom),5-Math.floor(y+(this.point.y+.5)*zoom),w,h);
    }else ctx.drawImage(src,x,y,w*zoom,h*zoom,0,0,sw,sh);
    const frame=ctx.getImageData(0,0,sw,sh);
    const base=this.point?sceneTemperature.spotSample(frame.data):sceneTemperature.autoSample(frame);
    const n=base+(this.setting||0);
    this.output.textContent=base===null?"—":(n>0?"+":"")+n;
  }
}
