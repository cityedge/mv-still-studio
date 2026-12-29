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
uniform float lens_soft, lens_shade, flare;
vec3 sampleRGB(vec2 p){return texture(picture,p).rgb;}
vec2 pictureSize(){return vec2(textureSize(picture,0));}
vec2 signalSize(){return vec2(textureSize(signalTex,0));}
vec3 readSignal(vec2 p){return texture(signalTex,p).rgb;}
vec3 readChroma(vec2 p){return texture(chromaTex,p).rgb;}
vec3 readOriginal(vec2 p){return texture(originalTex,p).rgb;}
// STUDIO common
float sat1(float x){return clamp(x,0.,1.);}
float Y(vec3 c){return dot(c,vec3(.2126,.7152,.0722));}
bool tvLook(){return look>=6&&look<=8;}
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
// Sample all three channels on the same disk. No barrel distortion or change of framing.
vec3 oldGlass(vec2 p,vec2 jump,float r2,vec3 sharp){
    float radius=smoothstep(.045,1.18,r2)*lens_soft*3.15*reach();
    if(radius==0.)return sharp;
    vec3 c=vec3(0.);
    for(int i=0;i<19;++i){
        float a=float(i)*2.39996323;
        vec2 s=p+vec2(cos(a),sin(a))*sqrt((float(i)+.5)/19.)*radius*pitch512()*.5;
        c+=vec3(sampleRGB(s+jump).r,sampleRGB(s).g,sampleRGB(s-jump).b);
    }
    return mix(sharp,c/19.,.87);
}
#ifdef STUDIO_WIDE_GLOW
// Film test 03. Sample the ungraded image to avoid lighting up the halo itself.
vec3 wideGlow(vec2 p,vec3 src){
    float tiny=0.,mediumG=0.,wide=0.;
    vec3 soft=vec3(0.);
    for(int i=0;i<144;i++){
        float u=(float(i)+.5)/144.;
        float a=float(i)*2.39996323;
        vec2 d=vec2(cos(a),sin(a))*pitch512()*.5*sqrt(u)*reach();
        vec3 v=sampleRGB(p+d*17.);
        float y1=Y(v),y2=Y(sampleRGB(p+d*52.)),y3=Y(sampleRGB(p+d*138.));
        float w=(1.-u)*2./144.;
        tiny+=w*smoothstep(.68,.96,y1);
        mediumG+=w*smoothstep(.705,.95,y2);
        wide+=w*smoothstep(.72,.96,y3);
        soft+=w*(v-y1);
    }
    float lum=Y(src);
    vec3 c=src+.90*flare*(soft-(src-lum));
    float film=tiny*(1.-smoothstep(.45,.98,lum));
    float bloom=mediumG*(1.-.94*smoothstep(.30,1.,lum));
    float air=wide*(1.-.86*smoothstep(.35,.99,lum));
    vec3 light=vec3(2.7,1.28,.52)*film+vec3(2.8,.68,.18)*bloom
               +vec3(1.4,.20,.045)*air+vec3(.46,.36,.22)*wide;
    return 1.-(1.-c)*exp(-light*flare*reach());
}
#endif
vec4 filterPixel(vec2 uv){
    vec3 src=sampleRGB(uv);
    vec2 coord=uv*2.-1.;
    // Normalize the long edge so portrait and landscape have the same
    // fractional channel displacement at the corners.
    vec2 dims=pictureSize();
    vec2 axis=dims/max(dims.x,dims.y);
    float r2=dot(coord*axis,coord*axis);
    float r=sqrt(r2/dot(axis,axis));
    vec2 jump=(uv-.5)*.038*aberration*r2*smoothstep(.15,.63,r)*reach();
    if(aberration>0.){
        src.rb=vec2(sampleRGB(uv+jump).r,sampleRGB(uv-jump).b);
    }
    if(lens_soft>0.)src=oldGlass(uv,jump,r2,src);
    // TV presets use the display phosphor glow in the finishing pass.
    float haloStrength=tvLook()?halation*(1.-tone_strength):halation;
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
    #ifdef STUDIO_WIDE_GLOW
    src=wideGlow(uv,src);
    #endif
    vec3 c=colour(src);
    if(look==4)c*=1.-.172*smoothstep(.08,2.,dot(coord,coord));
    c=boostGrade(src,mix(src,c,tone_strength));
    c*=1.-.147*lens_shade*reach()*smoothstep(.18,1.32,r2);
    return vec4(c,1.);
}
// END STUDIO
`;
// Compile the large-radius kernel only for recipes that actually use it.
const glowingOptics="#define STUDIO_WIDE_GLOW\n"+optics;
const stock=`
// STUDIO stock
// Pixel-local grades from MV Clip Studio Web (color-presets.js, modern).
// Evaluate directly on the GPU for both preview and export. Do not quantize
// the input to a LUT or apply a spatial effect just for selecting a tone.
float contrastCurve(float l,float k){return l+k*(2.*l-1.)*l*(1.-l);}
vec3 modernGrade(vec3 c){
    float y=Y(c),mid=4.*y*(1.-y);
    float light=smoothstep(.22,.93,y),dark=1.-smoothstep(.07,.67,y);
    float warm=smoothstep(.015,.145,c.r-c.b)*smoothstep(.002,.078,c.r-c.g)*smoothstep(.12,.5,y);
    float leaf=smoothstep(.005,.19,c.g-dot(c.rb,vec2(.6,.4)));
    float blue=smoothstep(.01,.27,c.b-c.r);
    vec3 chroma=c-y,graded;
    if(look==12){ // teal
        float cool=(1.-.94*warm)*(.86*dark+.57*mid);
        graded=contrastCurve(y,.34)+(.93+.08*warm-.36*leaf)*chroma+
            vec3(-.101*cool-.07*leaf+.043*warm*mid,.041*cool+.003*warm*mid,.062*cool+.18*leaf-.043*warm*mid-.017*light);
    }else if(look==13){ // silver
        graded=.26*y+.74*smoothstep(.09,.91,y)+(.32+.08*mid)*chroma+mid*vec3(-.011,.001,.009);
    }else if(look==14){ // slate
        graded=.048+.868*contrastCurve(y,.19)+(.34+.34*warm)*chroma+
            vec3(-.046*mid+.032*warm,.017*dark,.036*mid+.023*dark-.031*warm);
    }else if(look==15){ // pastel
        graded=.17+.815*y+.076*mid+.71*chroma+vec3(.018*mid,.004*light,.018*dark);
    }else if(look==16){ // amber
        graded=.035+.91*contrastCurve(y,.33)+(.86-.2*leaf)*chroma+
            vec3(.102*mid+.062*light+.033*dark,-.027*dark+.009*light,.049*dark-.10*mid-.093*light+.046*warm);
    }else if(look==17){ // moon
        graded=.014+.862*pow(max(0.,y),1.37)+(.49+.13*warm)*chroma+
            vec3(-.075*mid+.018*warm,.014*mid+.046*light,.067*dark+.178*mid+.117*light);
    }else if(look==18){ // neon
        float cool=(1.-warm)*(.52*mid+.48*blue+.53*leaf);
        graded=contrastCurve(y,.49)+(1.17-.22*warm-.42*leaf)*chroma+
            vec3(.091*dark+.065*warm*mid-.13*cool,-.068*mid+.107*cool,.094*dark+.123*mid+.103*leaf);
    }else if(look==19){ // aqua
        graded=.019+.981*contrastCurve(y,.12)+.058*mid+(1.02-.38*leaf)*chroma+
            vec3(-.086*mid*(1.-warm)-.047*leaf,.034*mid*(1.-warm)+.025*leaf,.083*mid*(1.-.75*warm)+.218*leaf+.022*dark);
    }else if(look==20){ // rose
        graded=.115+.875*y+.043*mid+(.60-.18*leaf)*chroma+
            vec3(.082*mid+.024*light,-.028*mid-.038*leaf,.046*mid+.061*dark+.116*leaf);
    }else if(look==21){ // selective red: boost from luminance to keep neutrals neutral
        float red=smoothstep(.104,.245,c.r-max(c.g,c.b))*
            (1.-smoothstep(.14,.46,abs(c.g-c.b)/max(.01,c.r-min(c.g,c.b))));
        graded=contrastCurve(y,.28)+red*1.38*chroma;
    }else{ // ink: increase contrast along the original two-colour ramp
        float t=smoothstep(.035,.975,y);
        return vec3(.036,.078,.201)+vec3(.959,.751,.443)*contrastCurve(t,reach()-1.);
    }
    return boostGrade(look==21?vec3(y):c,clamp(graded,0.,1.));
}
vec3 blur9(vec2 p,vec2 d){
    vec3 a=sampleRGB(p)*4.;
    a+=2.*(sampleRGB(p+vec2(d.x,0.))+sampleRGB(p-vec2(d.x,0.))
           +sampleRGB(p+vec2(0.,d.y))+sampleRGB(p-vec2(0.,d.y)));
    a+=sampleRGB(p+d)+sampleRGB(p-d)+sampleRGB(p+d*vec2(-1.,1.))+sampleRGB(p-d*vec2(-1.,1.));
    return a/16.;
}
vec4 filterPixel(vec2 p){
    vec3 src=sampleRGB(p);
    vec2 unit=pitch512()*reach(),axis=2.*p-1.;
    float corners=smoothstep(.30,1.95,dot(axis,axis));
    vec3 resultColor;
    if(look>=12){
        resultColor=modernGrade(src);
    }else if(look==9){
        vec3 b=mix(src,blur9(p,unit*1.15),.64);
        float y=Y(b);
        float l=.105+.795*(.82*y+.18*smoothstep(.015,1.,y));
        vec3 tint=mix(vec3(.000,.012,-.006),vec3(.052,.031,-.065),smoothstep(.05,.87,y));
        vec3 c=(l+tint+(b-y)*vec3(.77,.72,.63))*(1.-corners*.14);
        resultColor=boostGrade(b,c);
    }else{
        // Increase contrast changes above 100 in luminance only, keeping neutrals neutral.
        float y,l;
        if(look==10){
            float v=Y(blur9(p,unit*vec2(1.45,1.05)));
            float w=Y(blur9(p,unit*vec2(3.3,2.2)));
            y=.20*Y(src)+.59*v+.21*w;
            l=.107+.782*y+.048*max(0.,w-.58);
        }else{
            y=dot(src,vec3(.32,.60,.08));
            l=(.012+.982*(.48*y+.52*smoothstep(.038,.967,y)))*(1.-.32*corners);
        }
        resultColor=boostGrade(vec3(y),vec3(l));
    }
    return vec4(mix(src,clamp(resultColor,0.,1.),tone_strength),1.);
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
    float tint=look==5?tone_strength:tvLook()?tape*tone_strength:0.;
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
    if(!tvLook())return lv+chroma;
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
    if(tube>0.||edge>0.||tvLook())c=displayRGB(uv,c);
    return vec4(mix(readOriginal(uv),clamp(c,0.,1.),min(strength,1.)),1.);
}
// END STUDIO
`;

const ids={none:0,kodacolor:1,agfacolor:2,showa:3,cinema:4,vhs:5,heisei:6,crt:7,show:8,archive:9,mono_tv:10,classic:11,
  teal:12,silver:13,slate:14,pastel:15,amber:16,moon:17,neon:18,aqua:19,rose:20,scarlet:21,ink:22};
const knobs=["strength","tone_strength","aberration","halation","red_bleed","tape","tube","edge","lens_soft","lens_shade","flare"];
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
      for(const [k,loc] of pass.sliders)g.uniform1f(loc,(r[k]??0)/100);
      g.drawArrays(g.TRIANGLES,0,3);
      return dst?.t;
    };
    let current=this.upload;
    const television=look>=6&&look<=8;
    if((look>0&&look<=4)||r.aberration||r.red_bleed||r.lens_soft||r.lens_shade||r.flare||
       (r.halation&&(!television||r.tone_strength<100)))
      current=draw(r.flare?glowingOptics:optics,[current],"optics");
    if(look>=9&&r.tone_strength)current=draw(stock,[current],"stock");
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
  toast(tr("WebGL 2を利用できないため、映像プリセットを省略して表示します。","WebGL 2 unavailable. Previewing without video presets."));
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
