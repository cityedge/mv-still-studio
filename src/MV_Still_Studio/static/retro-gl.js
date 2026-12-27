"use strict";

// One WebGL 2 context shared by the player, both transition plates and the
// color dialogs. Textures stay on the GPU. Only the final pass flips Y.
// The STUDIO blocks are also compiled by retro_export.py. Keep texture
// bindings outside them so both renderers run identical color functions.
const retroFrame=(()=>{
const vertex=`#version 300 es
out highp vec2 pos;
void main(){
    pos=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
    gl_Position=vec4(2.*pos-1.,0.,1.);
}`;
const common=`#version 300 es
precision highp float;
precision highp int;
precision highp sampler2D;
in vec2 pos;
out vec4 result;
uniform sampler2D picture;
uniform sampler2D originalTex, signalTex, chromaTex;
uniform vec2 destination;
uniform int look;
uniform float strength, tone_strength, aberration, halation, red_bleed, tape, tube, edge;
vec3 sampleRGB(vec2 p){return texture(picture,p).rgb;}
vec2 pictureSize(){return vec2(textureSize(picture,0));}
vec2 signalSize(){return vec2(textureSize(signalTex,0));}
vec3 readSignal(vec2 p){return texture(signalTex,p).rgb;}
vec3 readChroma(vec2 p){return texture(chromaTex,p).rgb;}
vec3 readOriginal(vec2 p){return texture(originalTex,p).rgb;}
// STUDIO common
float sat1(float x){return clamp(x,0.,1.);}
float Y(vec3 c){return dot(c,vec3(.2126,.7152,.0722));}
// Above 100, increase the reach of spatial filters at the source. Never
// extrapolate a blurred image against the original (it reverses edges).
float reach(){return max(1.,strength);}
vec3 boostGrade(vec3 base,vec3 graded){
    if(strength<=1.)return graded;
    // Only the extra color shift rolls off as each channel approaches black or white.
    vec3 delta=(graded-base)*(strength-1.);
    vec3 room=max(vec3(0.),mix(graded,1.-graded,step(vec3(0.),delta)));
    return graded+delta*room/max(room+abs(delta),vec3(.000001));
}
vec2 pitch512(){
    vec2 size=pictureSize();
    return min(size.x,size.y)/(512.*size);
}
// END STUDIO
`;
const optics=`
// STUDIO optics
vec3 tone(vec3 c,vec3 low,vec3 high,float shape){
    vec3 t=clamp(c,0.,1.);
    return mix(low,high,t+shape*(2.*t-1.)*t*(1.-t));
}
vec3 colour(vec3 c){
    float y=Y(c);
    float g=sat1(4.*(c.g-.55*c.r-.45*c.b));
    float b=sat1(3.*(c.b-c.r));
    float r=sat1(4.*(c.r-c.g));
    float mids=4.*y*(1.-y);
    vec3 grey=vec3(y);
    if (look==1){
        // Warm whites, brass foliage and a soft curve in the highlights.
        vec3 z=mix(grey,c,1.12-.12*r);
        z+=vec3(.026,.004,-.035)*mids+g*vec3(.055,.003,-.035)+b*vec3(-.018,.022,.02);
        z+=vec3(.01,-.014,-.008)*r;
        return tone(z,vec3(.052,.042,.041),vec3(1.,.973,.903),.24);
    }
    if (look==2){
        // Cool green shadows with pinkish reds, pearl whites and powder blue.
        vec3 z=mix(grey,c,.84+.09*r);
        z+=g*vec3(-.065,.000,.108)+b*vec3(-.026,.012,.058)+r*vec3(.054,-.009,.036);
        z+=vec3(-.026,.010,.026)*mids;
        return tone(z,vec3(.055,.092,.114),vec3(.971,.981,.993),.18);
    }
    if (look==3){
        // Nonuniform dye loss between shadows and highlights.
        vec3 z=mix(grey,c,.67);
        z+=vec3(.027,-.021,-.043)*mids + vec3(.031,.006,-.034)*g;
        z+=vec3(.012,-.017,.002)*r;
        return tone(z,vec3(.214,.128,.116),vec3(.995,.935,.774),.07);
    }
    if (look==4){
        vec3 z=mix(grey,c,.86+.10*r);
        z+=vec3(-.012,.003,-.018)*mids;
        z+=vec3(.017,.000,-.034)*g+vec3(.036,-.005,-.003)*r+b*vec3(-.021,.029,-.029);
        z+=smoothstep(.50,.95,y)*vec3(.049,.022,-.023);
        return tone(z,vec3(.024,.058,.064),vec3(.98,.959,.866),.49);
    }
    return c;
}
vec4 filterPixel(vec2 uv){
    vec3 src=sampleRGB(uv);
    vec2 coord=uv*2.-1.;
    // Normalize the long edge so portrait and landscape have the same
    // fractional channel displacement at the corners.
    vec2 dims=pictureSize();
    vec2 axis=dims/max(dims.x,dims.y);
    float r2=dot(coord*axis,coord*axis);
    float r=sqrt(r2/dot(axis,axis));
    if(aberration>0.){
        vec2 jump=(uv-.5)*.038*aberration*r2*smoothstep(.15,.63,r)*reach();
        src.rb=vec2(sampleRGB(uv+jump).r,sampleRGB(uv-jump).b);
    }
    // TV presets use the display phosphor glow in the finishing pass.
    float haloStrength=look>=6?halation*(1.-tone_strength):halation;
    if(haloStrength>0.||red_bleed>0.){
        vec3 nearAvg=vec3(0.);
        float inner=0.,outer=0.;
        for(int i=0;i<16;i++){
            float a=2.3999632*float(i);
            vec2 d=vec2(cos(a),sin(a))*pitch512()*.5*sqrt((float(i)+.5)/16.)*reach();
            nearAvg+=sampleRGB(uv+d*1.65);
            inner+=smoothstep(.56,.98,Y(sampleRGB(uv+d*6.)));
            outer+=smoothstep(.63,.99,Y(sampleRGB(uv+d*16.)));
        }
        src=mix(src,nearAvg/16.,min(1.,.90*haloStrength*reach()));
        inner/=16.;outer/=16.;
        float halo=max(0.,inner-smoothstep(.56,.98,Y(src)))*.78+outer*.22;
        vec3 beforeGlow=src;
        src+=vec3(.225,.051,.014)*halo*(1.-src)*(5.*red_bleed);
        src+=vec3(.043,.038,.024)*outer*(1.-src)*(5.*haloStrength);
        src=boostGrade(beforeGlow,src);
    }
    vec3 c=colour(src);
    if(look==4)c*=1.-.172*smoothstep(.08,2.,dot(coord,coord));
    return vec4(boostGrade(src,mix(src,c,tone_strength)),1.);
}
// END STUDIO
`;

// Symmetric, luma-guided chroma filtering avoids a displaced blue stripe
// where the subject meets a dark background.
const videotape=`
// STUDIO videotape
vec4 filterPixel(vec2 p){
    vec3 src=sampleRGB(p);
    vec2 unit=pitch512()*reach();
    float y0=Y(src);
    float lum=0.,broad=0.,wt=0.,cw=0.;
    vec3 chroma=vec3(0.);
    for(int i=-12;i<=12;i++){
        float x=float(i)/12.;
        float w=exp(-3.5*x*x);
        lum+=Y(sampleRGB(p+unit*vec2(x*2.6,0.)))*w;
        broad+=Y(sampleRGB(p+unit*vec2(x*6.,0.)))*w;
        wt+=w;
        vec3 t=sampleRGB(p+unit*vec2(x*10.,0.));
        float dy=Y(t)-y0;
        float guided=w*exp(-42.*dy*dy);
        chroma+=(t-Y(t))*guided;
        cw+=guided;
    }
    lum/=wt;
    broad/=wt;
    float y=mix(y0,lum,.84)+clamp(.30*(lum-broad),-.014,.010);
    chroma=mix(src-y0,chroma/cw,.80);
    y=mix(y0,y,tape);
    chroma=mix(src-y0,chroma,tape);
    vec3 tinted=vec3(.054,.047,.075)+y*.875+chroma*vec3(1.03,.93,.98);
    float tint=look==5?tone_strength:look>=6?tape*tone_strength:0.;
    vec3 graded=clamp(mix(y+chroma,tinted,tint),0.,1.);
    return vec4(boostGrade(clamp(y+chroma,0.,1.),graded),1.);
}
// END STUDIO
`;

const signalPass=`
// STUDIO signal
vec4 filterPixel(vec2 uv){
    vec2 pitch=1./destination;
    vec3 signal=vec3(0.);
    float wt=0.;
    for(int j=-3;j<=3;j++)for(int i=-3;i<=3;i++){
        vec2 d=vec2(i,j)*.30;
        float w=exp(-2.5*dot(d,d));
        signal+=w*sampleRGB(uv+d*pitch);
        wt+=w;
    }
    return vec4(signal/wt,1.);
}
// END STUDIO
`;
const chromaPass=`
// STUDIO chroma
vec4 filterPixel(vec2 uv){
    vec3 u=vec3(0.);
    float wt=0.;
    for(int j=-3;j<=3;j++)for(int i=-5;i<=5;i++){
        vec2 d=vec2(i,j)*vec2(.25,.40);
        float w=exp(-1.96*dot(d,d));
        vec3 c=sampleRGB(uv+d/destination*reach());
        u+=w*c;
        wt+=w;
    }
    return vec4(u/wt,1.);
}
// END STUDIO
`;

const finish=`
// STUDIO finish
float spot(vec2 uv){
    vec2 size=signalSize();
    vec2 index=uv*size-.5;
    vec2 center=floor(index+.5);
    float power=0., wt=0.,light=0.,wsum=0.;
    for(int j=-3;j<=3;j++)for(int i=-3;i<=3;i++){
        vec2 q=center+vec2(i,j);
        vec2 d=q-index;
        vec3 src=readSignal((clamp(q,vec2(0.),size-1.)+.5)/size);
        float v=Y(src);
        // A wider spot for highlights. Unit-area approximation keeps solid fields even.
        float sigma=(.67+.22*smoothstep(.4,.97,v))*sqrt(reach());
        float r2=dot(d,d);
        float w=exp(-.5*r2/(sigma*sigma))/(sigma*sigma);
        float g=exp(-.20*r2);
        power+=w*v*v;
        wt+=w;
        light+=g*v*v;
        wsum+=g;
    }
    float y=sqrt(mix(power/wt,light/wsum,.09));
    return y;
}
vec3 displayRGB(vec2 uv,vec3 vhs){
    float vy=Y(vhs);
    vec2 pitch=pitch512();
    float ring1=0.,ring2=0.,hot=0.,farhot=0.,energy=0.;
    for(int i=0;i<12;i++){
        float a=6.283185307*float(i)/12.;
        vec2 d=pitch*vec2(cos(a),sin(a));
        float u=Y(sampleRGB(uv+1.55*d));
        float m=Y(sampleRGB(uv+3.8*d));
        float h=Y(sampleRGB(uv+8.*d));
        float f=Y(sampleRGB(uv+17.*d));
        ring1+=u/12.;
        ring2+=m/12.;
        energy+=abs(vy-u)/12.;
        hot+=smoothstep(.61,.94,h)/12.;
        farhot+=smoothstep(.69,.96,f)/12.;
    }
    float gate=smoothstep(.007,.038,energy);
    float detail=gate*(.58*(vy-ring1)+.42*(vy-ring2));
    float ink=gate*max(0.,ring1-vy);
    // Avoid tracing very high-contrast silhouettes with dark or bright outlines.
    float guard=1.-.76*smoothstep(.075,.18,energy);
    ink*=guard;
    float lightMask=1.-smoothstep(.45,.94,vy);
    float glow=(.62*hot+.38*farhot)*lightMask;
    float y=vy;
    vec3 chroma=vhs-vy;
    if(tube>0.){
        y=mix(vy,spot(uv),min(1.,.75*tube*reach()));
        vec3 col=readChroma(uv);
        chroma=mix(chroma,col-Y(col),smoothstep(0.,.48,tube*reach())*(.72-.36*gate));
    }
    bool coldLook=look==6, warmLook=look==8;
    float gain=coldLook?1.17:warmLook ? .76:.82;
    float low=coldLook?-.065:warmLook?-.048:-.049;
    float high=coldLook ? .050:warmLook ? .037:.036;
    float rim=coldLook ? .078:warmLook ? .04:.038;
    float relative=edge/(coldLook ? .80:warmLook ? .50:.55)*sqrt(reach());
    float lv=y+relative*(clamp(gain*detail,low,high)*guard-rim*(1.-exp(-(coldLook?12.:10.)*ink)));
    if(look<6)return lv+chroma;
    float skin=smoothstep(.017,.103,chroma.r-chroma.b)*smoothstep(.28,.59,vy);
    vec3 rgb;
    glow*=2.*halation*reach();
    if(look==6){
        float l=clamp((lv-.065)/.866,0.,1.);
        float floorLevel=.104+.836*(.73*l+.27*smoothstep(.02,.96,l));
        vec3 cold=mix(vec3(-.029,.023,.068),vec3(-.070,.031,.072),smoothstep(.2,.89,l));
        cold=mix(cold,vec3(.006,.014,.023),.78*skin);
        vec3 z=vec3(floorLevel)+cold+(1.50-.39*skin)*chroma;
        z+=vec3(-.28,.16,.065)*max(0.,chroma.b-chroma.r);
        rgb=z+vec3(.07,.12,.18)*glow;
    }else if(look==7){
        float x=clamp((lv-.078)/.846,0.,1.);
        float l=.016+.968*(.56*x+.44*smoothstep(.055,.924,x));
        vec3 colour=chroma*vec3(1.64,1.46,1.53)*(1.-.26*skin);
        colour+=vec3(.13,-.17,-.12)*max(0.,chroma.r);
        colour+=vec3(-.10,.09,-.14)*max(0.,chroma.g);
        vec3 tint=mix(vec3(-.008,.0,.009),vec3(.008,.019,.032),smoothstep(.30,.84,l));
        tint+=vec3(.008,.012,-.018)*skin;
        rgb=vec3(l)+colour+tint+glow*vec3(.17,.20,.28);
    }else{
        float x=clamp((lv-.052)/.925,0.,1.);
        float l=.048+.922*(.59*x+.41*smoothstep(.055,.915,x));
        vec3 tint=mix(vec3(.035,-.017,.012),vec3(.091,.027,-.071),smoothstep(.15,.78,l));
        tint+=skin*vec3(-.014,-.009,.028);
        vec3 z=vec3(l)+chroma*vec3(1.35,1.16,1.21)*(1.-.22*skin)+tint;
        z+=vec3(.00,.25,.05)*max(0.,chroma.b-chroma.r);
        rgb=z+vec3(.42,.21,.105)*glow;
    }
    // Ease into the display white to keep faces and shirts below clipping.
    vec3 top=max(vec3(0.),rgb-.883);
    rgb=min(rgb,vec3(.883))+.117*(1.-exp(-top/.117));
    return boostGrade(lv+chroma,mix(lv+chroma,clamp(rgb,0.,1.),tone_strength));
}
vec4 filterPixel(vec2 uv){
    vec3 c=sampleRGB(uv);
    if(tube>0.||edge>0.||look>=6)c=displayRGB(uv,c);
    return vec4(mix(readOriginal(uv),clamp(c,0.,1.),min(strength,1.)),1.);
}
// END STUDIO
`;

const ids={none:0,kodacolor:1,agfacolor:2,showa:3,cinema:4,vhs:5,heisei:6,crt:7,show:8};
const knobs=["strength","tone_strength","aberration","halation","red_bleed","tape","tube","edge"];
const samplers=["picture","originalTex","signalTex","chromaTex"];
class Renderer {
  constructor(){
    const canvas=this.canvas=document.createElement("canvas");
    const gl=this.gl=canvas.getContext("webgl2",{alpha:false,antialias:false,depth:false,stencil:false});
    if(!gl)throw Error("WebGL 2");
    this.fp=!!gl.getExtension("EXT_color_buffer_float");
    this.buf={};this.programs=new Map();
    this.vert=this.compile(vertex,gl.VERTEX_SHADER);
    gl.disable(gl.DITHER);
    this.upload=this.tex();
    this.limit=gl.getParameter(gl.MAX_TEXTURE_SIZE);
    canvas.addEventListener("webglcontextlost",e=>{e.preventDefault();unavailable();});
    canvas.addEventListener("webglcontextrestored",()=>{renderer=null;paint.unavailable=false;});
  }
  compile(src,type){
    const g=this.gl,x=g.createShader(type);
    g.shaderSource(x,src);g.compileShader(x);
    if(!g.getShaderParameter(x,g.COMPILE_STATUS))throw Error(g.getShaderInfoLog(x));
    return x;
  }
  program(code){
    if(this.programs.has(code))return this.programs.get(code);
    const g=this.gl,prog=g.createProgram();
    const coord=code===finish?"vec2(pos.x,1.-pos.y)":"pos";
    const fs=this.compile(common+code+"\nvoid main(){result=filterPixel("+coord+");}",g.FRAGMENT_SHADER);
    g.attachShader(prog,this.vert);g.attachShader(prog,fs);g.linkProgram(prog);g.deleteShader(fs);
    if(!g.getProgramParameter(prog,g.LINK_STATUS))throw Error(g.getProgramInfoLog(prog));
    g.useProgram(prog);
    const loc=name=>g.getUniformLocation(prog,name);
    samplers.forEach((name,i)=>g.uniform1i(loc(name),i));
    const pass={prog,look:loc("look"),destination:loc("destination"),
      sliders:knobs.map(k=>[k,loc(k)]).filter(([,v])=>v!==null)};
    this.programs.set(code,pass);
    return pass;
  }
  tex(){
    const g=this.gl,t=g.createTexture();g.bindTexture(g.TEXTURE_2D,t);
    g.texParameteri(g.TEXTURE_2D,g.TEXTURE_MIN_FILTER,g.LINEAR);g.texParameteri(g.TEXTURE_2D,g.TEXTURE_MAG_FILTER,g.LINEAR);
    g.texParameteri(g.TEXTURE_2D,g.TEXTURE_WRAP_S,g.CLAMP_TO_EDGE);g.texParameteri(g.TEXTURE_2D,g.TEXTURE_WRAP_T,g.CLAMP_TO_EDGE);
    return t;
  }
  target(key,w,h){
    const g=this.gl;let buff=this.buf[key];
    if(buff&&buff.w===w&&buff.h===h)return buff;
    if(buff){g.deleteTexture(buff.t);g.deleteFramebuffer(buff.f)}
    const t=this.tex(),f=g.createFramebuffer();
    g.texStorage2D(g.TEXTURE_2D,1,this.fp?g.RGBA16F:g.RGBA8,w,h);
    g.bindFramebuffer(g.FRAMEBUFFER,f);g.framebufferTexture2D(g.FRAMEBUFFER,g.COLOR_ATTACHMENT0,g.TEXTURE_2D,t,0);
    if(g.checkFramebufferStatus(g.FRAMEBUFFER)!==g.FRAMEBUFFER_COMPLETE)throw Error('framebuffer');
    return this.buf[key]={w,h,t,f};
  }
  render(input,r,w,h){
    const g=this.gl,cs=this.canvas,look=ids[r.tone];
    if(g.isContextLost()||Math.max(input.videoWidth||input.width,input.videoHeight||input.height,w,h)>this.limit)
      throw Error("WebGL context or texture size");
    if(cs.width!==w||cs.height!==h){cs.width=w;cs.height=h;}
    g.activeTexture(g.TEXTURE0);g.bindTexture(g.TEXTURE_2D,this.upload);
    g.texImage2D(g.TEXTURE_2D,0,g.RGBA,g.RGBA,g.UNSIGNED_BYTE,input);
    const draw=(code,inputs,key,width=w,height=h)=>{
      const pass=this.program(code);
      const dst=key?this.target(key,width,height):null;
      g.bindFramebuffer(g.FRAMEBUFFER,dst?.f||null);
      g.useProgram(pass.prog);g.viewport(0,0,width,height);
      inputs.forEach((tex,i)=>{g.activeTexture(g.TEXTURE0+i);g.bindTexture(g.TEXTURE_2D,tex);});
      g.uniform1i(pass.look,look);
      g.uniform2f(pass.destination,width,height);
      for(const [k,loc] of pass.sliders)g.uniform1f(loc,r[k]/100);
      g.drawArrays(g.TRIANGLES,0,3);
      return dst?.t;
    };
    let current=this.upload;
    if((look>0&&look<=4)||r.aberration||r.red_bleed||(r.halation&&(look<6||r.tone_strength<100)))
      current=draw(optics,[current],"optics");
    if(r.tape||look===5)current=draw(videotape,[current],"tape");
    let signal=current,chroma=current;
    if(r.tube){
      const [x,y]=w>=h?[560,384]:[384,560];
      signal=draw(signalPass,[current],"signal",x,y);
      chroma=draw(chromaPass,[signal],"chroma",x/4,y/2);
    }
    draw(finish,[current,this.upload,signal,chroma]);
    return cs;
  }
}
let renderer;
function unavailable(error){
  if(paint.unavailable)return;
  paint.unavailable=true;
  if(error)console.warn("Retro preview",error);
  toast(tr("WebGL 2を利用できないため、レトロを省略して表示します。","WebGL 2 unavailable. Previewing without Retro."));
}
function paint(input,r,w,h){
  if(paint.unavailable)return null;
  try{
    renderer??=new Renderer();
    return renderer.render(input,r,w,h);
  }catch(error){
    unavailable(error);
    return null;
  }
}
return paint;
})();
