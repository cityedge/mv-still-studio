"use strict";

// IDs are stable. Only loading a preset copies its starting values.
// In particular, reopening a project never reapplies the preset.
const retroPresets={
  teal:["ティール＆オレンジ","Teal & Orange","青緑の影と暖かい肌色。","Teal shadows and warm skin.",{}],
  silver:["銀残し風","Bleach Bypass","彩度を落とし、黒と反射を強調します。","Muted colors with deep blacks and bright reflections.",{}],
  slate:["シネマティック低彩度","Muted Cinema","青灰色の中に肌や灯りの暖色を残します。","Quiet blue-grays with warmth in faces and lamps.",{}],
  pastel:["パステル調","Pastel","影を明るくし、元の色を淡く見せます。","Lifted shadows and soft colors.",{}],
  amber:["琥珀の夕映え","Amber Hour","蜂蜜色の光と赤紫の影。","Honey-colored light and plum shadows.",{}],
  moon:["月明かり","Moonlight","中間調を深い青に寄せ、明るい光を残します。","Deep blue midtones with soft pools of light.",{}],
  neon:["ネオンナイト","Neon Night","紫の影と鮮やかなシアン。","Violet shadows and electric cyan accents.",{}],
  aqua:["夏の透明感","Summer Air","すっきりした白と水色寄りの緑や空。","Clean whites, turquoise greens and bright skies.",{}],
  rose:["桜霞","Rose Mist","薄紫の影と桜色の光。","Lilac shadows and blush highlights.",{}],
  scarlet:["赤だけを残す","Selective Red","赤に近い部分だけに色を残します。赤みの強い肌にも反応します。","Isolate red shades. Reddish skin may also retain color.",{}],
  ink:["二色刷り・紺と杏","Navy & Apricot","明暗を紺と杏色のグラデーションに置き換えます。","Map dark to light tones onto a navy to apricot gradient.",{}],
  kodacolor:["コダカラー風","Kodacolor","暖かい肌とクリーム色の白。木々は黄緑に。","Warm skin, creamy whites and golden greens.",{}],
  agfacolor:["アグファカラー風","Agfacolor","青緑の影と淡い青。肌にはほのかなピンクを残します。","Teal shadows, soft blues and rosy skin.",{}],
  showa:["昭和の退色プリント","Faded Showa print","赤茶に浮く黒と黄ばんだ白。彩度を低く抑えます。","Faded colors, reddish blacks and yellowed whites.",{}],
  cinema:["1970年代・映画風","1970s cinema","緑の影と暖色の光。周辺を暗くし、光の縁をにじませます。","Green shadows, warm highlights and a gentle vignette.",{halation:20,red_bleed:20}],
  archive:["昭和の記録映像","Showa documentary","黒を浮かせた黄緑寄りの退色。細部と四隅をやわらげます。","Faded yellow-green color, lifted blacks and softened detail.",{}],
  mono_tv:["昭和の白黒テレビ","Showa black-and-white TV","明暗差を抑え、横方向に少し強くぼかした白黒映像。","Soft monochrome with gentle contrast and horizontal blur.",{}],
  classic:["クラシック映画","Classic cinema","髪の黒を締め、肌の明るさを引き立てる白黒映画風。","Monochrome with rich blacks, luminous faces and darkened corners.",{}],
  old_lens:["オールドレンズ","Vintage lens","周辺にぼけとRGBのずれを加え、四隅を暗くします。色調は後から選べます。","Soft edges, RGB fringing and corner falloff. Choose a tone to add color.",{tone:"none",aberration:12,lens_soft:100,lens_shade:100}],
  halation:["ハレーション","Halation","映画風の色調に、明部から広がる赤橙色の光を重ねます。","Wide amber and red glow around highlights over a cinema print.",{tone:"cinema",halation:20,red_bleed:20,flare:100}],
  vhs:["VHSテープ","VHS tape","輪郭を保ちながら色を横に広げます。テレビの混色はオフです。","Horizontal color bleed with protected edges. No tube mixing.",{tape:100}],
  heisei:["平成ビデオ","Heisei video","青白い白と浮いた黒。細部の輪郭を強く出します。","Cool whites, lifted blacks and sharp detail.",{tape:100,tube:48,edge:80,halation:50}],
  crt:["家庭のブラウン管","Home CRT","締まった黒と明るい白。鮮やかな色をやわらかく混ぜます。","Deep blacks, bright whites and softly blended, vivid colors.",{tape:100,tube:60,edge:55,halation:50}],
  show:["歌番組の録画","Music show recording","赤紫の影と暖かい発光。古い歌番組を録画した雰囲気に。","Magenta shadows and the warm glow of a vintage music show.",{tape:100,tube:74,edge:50,halation:50}]
};
const retroGroups=[
  ["フィルム・写真","Film & photography",["kodacolor","agfacolor","showa","cinema","archive"]],
  ["モノクロ","Monochrome",["mono_tv","classic"]],
  ["テレビ・ビデオ","TV & video",["vhs","heisei","crt","show"]],
  ["シネマ","Cinema",["teal","silver","slate"]],
  ["ムード","Mood",["pastel","amber","moon","neon","aqua","rose"]],
  ["特殊表現","Special effects",["scarlet","ink"]],
  ["レンズ・光学","Lens & optics",["old_lens","halation"]]
];
const extraOptics=["lens_soft","lens_shade","flare"];
function retroDefaults(key="none"){
  return {version:1,enabled:key!=="none",preset:key,tone:key,strength:100,tone_strength:100,
    aberration:0,halation:0,red_bleed:0,tape:0,tube:0,edge:0,lens_soft:0,lens_shade:0,flare:0,...retroPresets[key]?.[4]};
}

function globalColorTabs(layout,basic,saved,display){
  const settings=el("div","look-settings"),tabs=el("div","look-tabs");
  const base=btn(tr("基本","Basic"),()=>select(false)),retro=btn(tr("映像プリセット","Video presets"),()=>select(true));
  const editor=presetPanel(retro,saved,display),panel=editor.panel;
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
  select(!!saved?.version);
  return editor;
}

// Library keys belong only to the selector. A project always owns its values.
let userVideoPresets={};
const videoPresetKeys=Object.keys(retroDefaults()).filter(k=>k!=="enabled");
// Populate placement labels on startup. A damaged library must not block a
// project from opening or playing. The preset panel reports any read error.
window.addEventListener("DOMContentLoaded",async()=>{
  const previous=userVideoPresets;
  try{
    const {presets}=await act("video-presets",{action:"list"});
    if(userVideoPresets===previous)userVideoPresets=presets;
  }catch{/* Report in the editor, where the library is used. */}
});
function matchesVideoPreset(recipe,reference){
  return videoPresetKeys.every(k=>(recipe[k]??0)===(reference[k]??0));
}
function matchingVideoPreset(recipe){
  return recipe?.version&&Object.keys(userVideoPresets).find(id=>
    matchesVideoPreset(recipe,userVideoPresets[id].recipe));
}
function presetTitle(recipe){
  const id=matchingVideoPreset(recipe);
  if(id)return userVideoPresets[id].name;
  const info=retroPresets[recipe?.preset];
  return info?tr(info[0],info[1]):tr("カスタム","Custom");
}

// Keep the color dialog and its unsaved preview intact while editing the library.
function videoPresetDialog(entries,selected,snapshot,done){
  const saving=!!snapshot,dlg=el("dialog","user-presets"),heading=el("h3","",
    saving?tr("ユーザープリセットとして保存","Save user preset"):tr("ユーザープリセットの管理","Manage user presets"));
  dlg.id="userPresets";heading.id="userPresetsTitle";dlg.setAttribute("aria-labelledby",heading.id);
  dlg.append(heading);
  const target=field(dlg,saving?tr("保存先","Save to"):tr("ユーザープリセット","User preset"),"","select");
  target.id="userPresetTarget";
  if(saving)target.append(option("",tr("新規登録","New preset")));
  for(const [id,item] of Object.entries(entries))target.append(option(id,item.name));
  if(!saving&&entries[selected])target.value=selected;
  const name=field(dlg,tr("登録名","Preset name"),"");
  name.id="userPresetName";name.maxLength=80;name.autocomplete="off";
  const help=el("p","info",saving?
    tr("映像プリセットの調整値を全作品で使えるように登録します。基本カラーとエフェクトは含みません。",
      "Save this video preset for all projects. Basic color and effects are excluded."):
    tr("登録名を変更・削除しても、作品に適用済みの映像は変わりません。",
      "Renaming or deleting a preset leaves existing projects unchanged."));
  const error=el("div","dlgerror");error.setAttribute("role","alert");
  dlg.append(help,error);
  let busy=false;
  async function submit(action){
    const id=target.value,original=entries[id];
    if(busy)return;
    if(action==="delete"&&!confirm(tr("「"+original.name+"」をユーザープリセットから削除しますか？",
      'Delete the user preset “'+original.name+'”?')))return;
    if(action==="overwrite"&&!confirm(tr("「"+original.name+"」の設定を上書きしますか？ 適用済みの作品は変わりません。",
      'Overwrite “'+original.name+'”? Existing projects will not change.')))return;
    busy=true;dlg.inert=true;error.textContent="";
    try{
      const result=await act("video-presets",{action,id,original,name:name.value,recipe:snapshot});
      dlg.close();
      done(result.presets,saving?result.id:selected,action);
    }catch(e){
      error.textContent=e.message;
    }finally{busy=false;dlg.inert=false;}
  }
  const accept=btn("",()=>submit(saving?(target.value?"overwrite":"add"):"rename"),"primary");
  accept.id="userPresetAccept";
  const remove=btn(tr("削除…","Delete…"),()=>submit("delete"),"danger");
  remove.id="userPresetDelete";
  actions(dlg,...(saving?[]:[remove]),btn(tr("キャンセル","Cancel"),()=>dlg.close()),accept);
  target.onchange=()=>{
    error.textContent="";
    name.parentElement.hidden=saving&&!!target.value;
    if(!saving)name.value=entries[target.value].name;
    accept.textContent=!saving?tr("名前を変更","Rename"):target.value?tr("上書き保存","Overwrite"):tr("登録","Save");
  };
  target.onchange();
  dlg.onkeydown=e=>{
    e.stopPropagation();
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="s")e.preventDefault();
    if(e.target===name&&e.key==="Enter"&&!e.isComposing){e.preventDefault();accept.click();}
  };
  dlg.oncancel=e=>{if(busy)e.preventDefault();};
  dlg.onclose=()=>dlg.remove();
  $("content").append(dlg);dlg.showModal();
  if(saving)name.focus();
}

// The same recipe and all optical/signal controls are available at both levels.
function presetPanel(tab,saved,display,edit=null,readonly=false){
  const panel=el("div","color-sliders retro-panel"),r=retroDefaults(),sync=[];
  const mode=el("select"),status=el("div","retro-note");
  if(edit){
    const line=el("label","retro-select",tr("適用方法","Apply"));
    mode.id="clipPresetMode";
    mode.append(option("inherit",tr("全体に合わせる","Follow global")),
      option("none",tr("なし","None")),option("custom",tr("クリップ単位で指定","Set for this clip")));
    mode.onchange=()=>{
      if(mode.value==="custom"&&pristine()){
        const start=edit.retro?.version?edit.retro:retroDefaults("kodacolor");
        Object.assign(r,start,{enabled:true});
        selected=ready&&matchingVideoPreset(r)||"";syncAll();
      }
      changed();
    };
    line.append(mode);panel.append(line,status);
  }
  const tools=el("div","color-tools"),use=el("label","color-flip"),enabled=el("input");
  enabled.type="checkbox";enabled.id="retroEnabled";
  enabled.onchange=()=>{
    if(enabled.checked&&pristine())load("kodacolor");
    else{r.enabled=enabled.checked;changed();}
  };
  use.append(enabled,tr("映像プリセットを適用","Apply video preset"));
  tools.append(use,btn(tr("プリセットをリセット","Reset preset"),()=>{restore();display();}));
  panel.append(tools);
  function menu(parent,id,title,empty){
    const row=el("label","retro-select",title),control=el("select");
    control.id=id;control.append(option("none",empty));
    for(const [ja,en,keys] of retroGroups){
      const group=el("optgroup");
      group.label=tr(ja,en);
      for(const key of keys){
        const [name,english,,,defaults]=retroPresets[key];
        // A lens recipe has no tone of its own. Selecting a tone keeps the optics.
        if(id==="retroTone"&&defaults.tone!==undefined)continue;
        group.append(option(key,tr(name,english)));
      }
      if(group.childElementCount)control.append(group);
    }
    row.append(control);parent.append(row);return control;
  }
  const preset=menu(panel,"retroPreset",tr("プリセット","Preset"),tr("プリセットを選択","Choose preset"));
  preset.firstChild.disabled=true;
  let entries={},selected="",ready=false;
  const userGroup=el("optgroup");
  userGroup.label=tr("ユーザープリセット","User presets");
  preset.onchange=()=>{
    if(!preset.value.startsWith("user:"))return load(preset.value);
    selected=preset.value.slice(5);
    Object.assign(r,retroDefaults(),entries[selected].recipe,{enabled:true});
    syncAll();changed();
  };
  const library=el("div","preset-actions"),message=el("div","preset-message");
  message.setAttribute("role","status");
  const add=btn(tr("ユーザープリセットとして保存…","Save user preset…"),()=>openLibrary(true));
  const manage=btn(tr("管理…","Manage…"),()=>openLibrary(false));
  add.id="userPresetSave";manage.id="userPresetManage";
  library.append(message,add,manage);panel.append(library);
  function install(items,id,action){
    entries=userVideoPresets=items;
    userGroup.replaceChildren();
    for(const [key,item] of Object.entries(entries))userGroup.append(option("user:"+key,item.name));
    if(userGroup.childElementCount)preset.firstChild.after(userGroup);
    else userGroup.remove();
    ready=true;
    selected=entries[id]?id:matchingVideoPreset(r)||"";
    preset.value=selected?"user:"+selected:r.preset;
    update();
    if(action){
      message.classList.remove("warn");
      message.textContent=action==="delete"?tr("削除しました","Deleted"):
        action==="rename"?tr("変更しました","Renamed"):tr("登録しました","Saved");
    }
  }
  async function openLibrary(save){
    // Other open projects can change the library while this dialog is open.
    const {presets}=await act("video-presets",{action:"list"});
    if(!panel.isConnected||!$("dialog").open||panel.hidden||library.hidden)return;
    const keep=selected&&presets[selected]&&matchesVideoPreset(entries[selected].recipe,presets[selected].recipe);
    install(presets,keep?selected:"");
    if(!save&&!userGroup.childElementCount){
      message.textContent=tr("登録なし","No presets");
      return;
    }
    videoPresetDialog(entries,selected,save?recipe():null,install);
  }
  const hint=el("div","retro-hint");
  panel.append(hint);
  const details=el("details"),summary=el("summary","",tr("詳細調整","Fine adjustments"));
  details.append(summary);
  function controls(parent,rows,max=100){
    colorSliders(parent,r,sync,adjust,readonly,null,{controls:rows.map(row=>[...row,0,max]),keepZero:true});
  }
  controls(panel,[["strength","効き具合","Strength"]],150);
  const tone=menu(details,"retroTone",tr("色調","Tone"),tr("なし","None"));
  tone.onchange=()=>{r.tone=tone.value;adjust();};
  controls(details,[["tone_strength","色調の濃さ","Tone strength"]]);
  details.append(el("div","retro-group",tr("光学効果","Optics")));
  controls(details,[["aberration","RGB色収差","RGB shift"],["halation","ハレーション","Halation"],["red_bleed","赤にじみ","Red bleed"]]);
  controls(details,[["lens_soft","周辺ぼけ","Edge blur"],["lens_shade","周辺減光","Lens falloff"],["flare","広域ハレーション","Wide glow"]]);
  details.append(el("div","retro-group",tr("映像信号","Video signal")));
  controls(details,[["tape","VHS色にじみ","VHS bleed"],["tube","テレビ混色","Tube mixing"],["edge","輪郭強調","Edge detail"]]);
  panel.append(details);
  const note=el("div","retro-note",tr("映像プリセットの書き出しにはVulkanとlibplacebo対応のFFmpegが必要です。「出力区間を事前確認」で確認できます。",
    "Video presets require Vulkan and FFmpeg with libplacebo for export. Use “Check output segments” to test support."));
  panel.append(note);
  function update(){
    const ref=entries[selected]?.recipe||retroDefaults(r.preset),info=retroPresets[r.preset];
    const custom=!matchesVideoPreset(r,ref);
    add.disabled=readonly||!ready||pristine();
    manage.disabled=readonly||!ready||!userGroup.childElementCount;
    enabled.checked=r.enabled;
    summary.textContent=custom?tr("詳細調整 · 調整済み","Fine adjustments · Modified"):tr("詳細調整","Fine adjustments");
    hint.textContent=selected?tr("ユーザープリセット。調整しても登録内容は変わりません。",
      "User preset. Adjustments do not change the saved preset."):
      info?tr(info[2],info[3]):tr("詳細調整から、色調を変えずに光学効果だけを使うこともできます。",
      "Use fine adjustments to add optical effects without changing the tone.");
    if(!selected)hint.textContent+=tr(" 効き具合は標準100、最大150です。"," Strength defaults to 100 and goes up to 150.");
    if(edit){
      const own=mode.value==="custom",global=activeGlobalColor(edit)?.retro;
      for(const node of [...panel.children].slice(2))node.hidden=!own;
      status.textContent=own?tr("全体の指定を上書きします。オフでこの配置だけ効果なし。",
        "Replaces the global preset. Switching it off leaves this clip without a preset."):
        mode.value==="none"?tr("この配置には映像プリセットを適用しません。","This placement uses no preset."):
        tr("現在の全体設定　","Global setting · ")+(global?presetTitle(global)+" · "+global.strength:tr("なし","None"));
    }
    tab.classList.toggle("configured",edit?mode.value!=="inherit":retroActive(r));
  }
  function changed(){if(ready)message.textContent="";update();display();}
  function adjust(){r.enabled=true;changed();}
  function syncAll(){
    preset.value=selected?"user:"+selected:r.preset;tone.value=r.tone;
    for(const show of sync)show();
  }
  function load(key){selected="";Object.assign(r,retroDefaults(key));syncAll();changed();}
  function pristine(){return Object.entries(retroDefaults()).every(([k,v])=>r[k]===v);}
  function restore(value){
    const local=value&&value!=="inherit";
    if(edit)mode.value=local?"custom":value===null?"none":"inherit";
    Object.assign(r,retroDefaults(),local?value:{});
    selected=ready&&matchingVideoPreset(r)||"";
    if(ready)message.textContent="";
    syncAll();update();
  }
  restore(saved);
  act("video-presets",{action:"list"}).then(result=>{
    if(panel.isConnected)install(result.presets);
  }).catch(e=>{
    message.classList.add("warn");
    message.textContent=tr("ユーザープリセットの読み込みに失敗しました。","Could not load user presets. ")+e.message;
  });
  if(readonly)for(const node of panel.querySelectorAll("button,select,input"))node.disabled=true;
  function recipe(){
    if(edit&&mode.value!=="custom")return mode.value==="none"?null:undefined;
    if(!edit&&pristine())return {};
    const values={...r};
    // Do not add fields to an existing recipe just by opening the dialog.
    for(const k of extraOptics)if(!values[k])delete values[k];
    return values;
  }
  return {panel,settings:recipe,restore};
}
