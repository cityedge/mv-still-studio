"use strict";

// Tone IDs are stable. Only loading a preset copies its starting values.
// In particular, reopening a project never reapplies the preset.
const retroPresets={
  kodacolor:["コダカラー風","Kodacolor","暖かい肌とクリーム色の白。木々は黄緑に。","Warm skin, creamy whites and golden greens.",{}],
  agfacolor:["アグファカラー風","Agfacolor","青緑の影と淡い青。肌にはほのかなピンクを残します。","Teal shadows, soft blues and rosy skin.",{}],
  showa:["昭和の退色プリント","Faded Showa print","赤茶に浮く黒と黄ばんだ白。彩度を低く抑えます。","Faded colors, reddish blacks and yellowed whites.",{}],
  cinema:["1970年代・映画風","1970s cinema","緑の影と暖色の光。周辺を暗くし、光の縁をにじませます。","Green shadows, warm highlights and a gentle vignette.",{halation:20,red_bleed:20}],
  vhs:["VHSテープ","VHS tape","輪郭を保ちながら色を横に広げます。テレビの混色はオフです。","Horizontal color bleed with protected edges. No tube mixing.",{tape:100}],
  heisei:["平成ビデオ","Heisei video","青白い白と浮いた黒。細部の輪郭を強く出します。","Cool whites, lifted blacks and sharp detail.",{tape:100,tube:48,edge:80,halation:50}],
  crt:["家庭のブラウン管","Home CRT","締まった黒と明るい白。鮮やかな色をやわらかく混ぜます。","Deep blacks, bright whites and softly blended, vivid colors.",{tape:100,tube:60,edge:55,halation:50}],
  show:["歌番組の録画","Music show recording","赤紫の影と暖かい発光。古い歌番組を録画した雰囲気に。","Magenta shadows and the warm glow of a vintage music show.",{tape:100,tube:74,edge:50,halation:50}]
};
function retroDefaults(key="none"){
  return {version:1,enabled:key!=="none",preset:key,tone:key,strength:100,tone_strength:100,
    aberration:0,halation:0,red_bleed:0,tape:0,tube:0,edge:0,...retroPresets[key]?.[4]};
}

function globalColorTabs(layout,basic,saved,display){
  const settings=el("div","look-settings"),tabs=el("div","look-tabs"),panel=el("div","color-sliders retro-panel");
  const base=btn(tr("基本","Basic"),()=>select(false)),retro=btn(tr("レトロ","Retro"),()=>select(true));
  base.id="globalBasicTab";retro.id="globalRetroTab";
  function select(active){
    base.setAttribute("aria-pressed",!active);retro.setAttribute("aria-pressed",active);
    basic.hidden=active;panel.hidden=!active;
  }
  tabs.onkeydown=e=>{
    if(!["ArrowLeft","ArrowRight"].includes(e.key))return;
    e.preventDefault();e.stopPropagation();
    select(e.target===base);(e.target===base?retro:base).focus();
  };
  tabs.append(base,retro);settings.append(tabs,basic,panel);layout.append(settings);
  const r={...retroDefaults(),...saved},sync=[];
  const tools=el("div","color-tools"),use=el("label","color-flip"),enabled=el("input");
  enabled.type="checkbox";enabled.id="retroEnabled";
  enabled.onchange=()=>{
    if(enabled.checked&&pristine())load("kodacolor");
    else{r.enabled=enabled.checked;changed();}
  };
  use.append(enabled,tr("レトロを適用","Apply retro"));
  tools.append(use,btn(tr("レトロをリセット","Reset retro"),()=>load("none")));
  panel.append(tools);
  function menu(parent,id,title,empty){
    const row=el("label","retro-select",title),control=el("select");
    control.id=id;control.append(option("none",empty));
    for(const [key,[ja,en]] of Object.entries(retroPresets))control.append(option(key,tr(ja,en)));
    row.append(control);parent.append(row);return control;
  }
  const preset=menu(panel,"retroPreset",tr("プリセット","Preset"),tr("プリセットを選択","Choose preset"));
  preset.firstChild.disabled=true;
  preset.onchange=()=>load(preset.value);
  const hint=el("div","retro-hint");
  panel.append(hint);
  const details=el("details"),summary=el("summary","",tr("詳細調整","Fine adjustments"));
  details.append(summary);
  function controls(parent,rows,max=100){
    colorSliders(parent,r,sync,adjust,false,null,{controls:rows.map(row=>[...row,0,max]),keepZero:true});
  }
  controls(panel,[["strength","効き具合","Strength"]],150);
  const tone=menu(details,"retroTone",tr("色調","Tone"),tr("なし","None"));
  tone.onchange=()=>{r.tone=tone.value;adjust();};
  controls(details,[["tone_strength","色調の濃さ","Tone strength"]]);
  details.append(el("div","retro-group",tr("光学効果","Optics")));
  controls(details,[["aberration","RGB色収差","RGB shift"],["halation","ハレーション","Halation"],["red_bleed","赤にじみ","Red bleed"]]);
  details.append(el("div","retro-group",tr("映像信号","Video signal")));
  controls(details,[["tape","VHS色にじみ","VHS bleed"],["tube","テレビ混色","Tube mixing"],["edge","輪郭強調","Edge detail"]]);
  panel.append(details);
  const note=el("div","retro-note",tr("レトロを含むMP4の書き出しにはVulkanとlibplacebo対応のFFmpegが必要です。「出力区間を事前確認」で動作を確認できます。",
    "Exporting with Retro requires Vulkan and FFmpeg with libplacebo. Use “Check output segments” to test support."));
  panel.append(note);
  function update(){
    const ref=retroDefaults(r.preset),info=retroPresets[r.preset];
    const custom=Object.keys(ref).some(k=>k!=="enabled"&&r[k]!==ref[k]);
    enabled.checked=r.enabled;
    summary.textContent=custom?tr("詳細調整 · 調整済み","Fine adjustments · Modified"):tr("詳細調整","Fine adjustments");
    hint.textContent=info?tr(info[2],info[3]):tr("詳細調整から、色調を変えずに光学効果だけを使うこともできます。",
      "Use fine adjustments to add optical effects without changing the tone.");
    hint.textContent+=tr(" 効き具合は標準100、最大150です。"," Strength defaults to 100 and goes up to 150.");
    retro.classList.toggle("configured",retroActive(r));
  }
  function changed(){update();display();}
  function adjust(){r.enabled=true;changed();}
  function syncAll(){
    preset.value=r.preset;tone.value=r.tone;
    for(const show of sync)show();
  }
  function load(key){Object.assign(r,retroDefaults(key));syncAll();changed();}
  function pristine(){return Object.entries(retroDefaults()).every(([k,v])=>r[k]===v);}
  syncAll();update();select(!!saved?.version);
  return {settings:()=>pristine()?{}:{...r}};
}
