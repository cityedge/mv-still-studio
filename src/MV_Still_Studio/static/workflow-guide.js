"use strict";

// Progress never advances or closes a handoff implicitly.
function workflowSummary(data) {
  const cuts=data.cuts||[],total=cuts.length,done=x=>x.status==="done"&&!x.stale;
  const still=s=>(s.takes||[]).filter(x=>["done","imported"].includes(x.status)&&x.image);
  const count=fn=>cuts.filter(fn).length;
  const planned=(data.cutins||[]).filter(s=>s.f.cutin_plan);
  const video=(mode,picked=false)=>count(s=>(s.clips||[]).some(x=>done(x)&&x.mode===mode&&(!picked||x.job===s[mode])));
  const referenceScenes=cuts.filter(s=>!s.t2v&&s.f.image_method&&s.f.image_method!=="direct");
  const unresolvedReferences=referenceScenes.filter(s=>!s.refs?.length||s.refs.some(r=>!(data.refs||[]).includes(r)));
  const referenceReady=referenceScenes.length-unresolvedReferences.length;
  return {total,plannedCutins:planned.length,readyCutins:planned.filter(s=>s.t2v||(s.chosen&&(!s.flf2v||s.end_chosen))).length,
    audio:!!data.video?.audioKey,srt:!!data.video?.revision,referenceTotal:referenceScenes.length,referenceReady,
    unresolvedReferences,images:count(s=>still(s).length>0),chosenImages:count(s=>still(s).some(x=>x.job===s.chosen)&&
      (!s.flf2v||still(s).some(x=>x.job===s.end_chosen))),textScenes:count(s=>s.t2v),
    prompts:count(s=>s.video_prompt_ready===true),pending:cuts.filter(s=>s.video_prompt_ready!==true),
    reviewed:count(s=>s.reviewed),rough:video("rough"),draft:video("draft"),final:video("final"),chosenFinal:video("final",true),
    upscales:count(s=>(s.upscales||[]).some(done)),chosenUpscales:count(s=>(s.upscales||[]).some(x=>done(x)&&x.job===s.upscaled)),
    output:data.video?.final_output||(data.video?.exports||[]).find(x=>x.mode==="final")||null};
}

let workflowGuide=null;
function planStatus(panel,video){
  const plan=video.plan;
  panel.append(el("h3","",tr("企画確定済み · Studio用カット表","Plan finalized · Studio cut sheet")),
    el("p","info",tr("一括連携は終了しました。画像や動画の取り込み、シーンごとのプロンプト編集は引き続き使えます。",
      "Bulk handoff has ended. You can still import media and edit prompts scene by scene.")));
  const origin=plan.origin==="srt"?tr("MV用SRT原本","Original MV SRT"):tr("初期記録（原本を特定できず）","Initial snapshot (original unavailable)");
  const details=el("details","plan-sheet");
  details.append(el("summary","",origin+" · "+tr("字幕との対応を見る","Show cue mapping")));
  const byNum=new Map(plan.source.map(c=>[c.num,c]));
  const range=(a,b)=>[a,b].map(n=>(n/1000).toFixed(3)).join(" – ")+" s";
  details.append(el("p","info",tr("現在のカット → 時間が重なる底本の字幕","Current cuts → overlapping source cues")));
  for(const s of state.cuts){
    const row=el("div","plan-cut");
    row.append(el("strong","",s.id+" · "+range(s.f.start_ms,s.f.end_ms)));
    const nums=plan.links[s.id]||[];
    if(!nums.length)row.append(el("div","info",tr("該当なし","No matching cue")));
    for(const num of nums){
      const cue=byNum.get(num);
      row.append(el("div","info","#"+num+" · "+range(cue.start,cue.end)+"　"+cue.text));
    }
    details.append(row);
  }
  panel.append(details);
}

// Reuse the open dialog so cancelling leaves audition, slider and scroll intact.
function confirmPlan(panel,video,move=null){
  const owner=pid,notice=editUpgradeNotice(),box=el("section"),previous=[...panel.childNodes];
  const top=$("dialog").scrollTop;
  panel.replaceChildren(box);
  box.append(el("h3","",tr("企画を確定しますか？","Finalize the plan?")),
    el("p","",tr("これ以降はStudioでカット割りを変更できます。採用画像をスキルに戻す一括確認はここで終了します。",
      "Start editing cuts in Studio. This ends bulk review of adopted stills with the skill.")),
    el("p","warn",tr("確定は取り消せません。企画・完成画像セットZIP、CSV、JSON、SRTの再読み込みと以前の区切りへの復旧はできなくなります。",
      "This is permanent. You cannot reimport planning or image ZIPs, CSV, JSON or SRT, or restore earlier mappings.")),
    el("p","info",tr("元の字幕・制作済みの素材・MV編集は残ります。連携を続ける版も必要なら、先に「名前を付けて保存」でコピーしてください。",
      "Original subtitles, media and MV edits are kept. Use Save As first to keep a linked copy.")));
  if(move)box.append(el("p","",move.kind==="split"?move.cut+" · "+tr("分割","Split")+" · "+move.frame+" f":
    move.kind==="merge"?move.cut+" ＋ "+move.next+" · "+tr("結合","Merge"):move.cut+" → "+move.next+" · "+tr("境界を移動","Move boundary")+" · "+move.frame+" f"));
  if(!video.revision)box.append(el("p","info",tr("MV用SRTがないため、現在のカット表の時刻を初期記録にします。",
    "No MV SRT. Current cut times will become the initial snapshot.")));
  if(notice)box.append(el("p","warn",notice));
  const cancel=btn(tr("キャンセル","Cancel"),()=>{
    panel.replaceChildren(...previous);$("dialog").scrollTop=top;
  });
  const accept=btn(move?.kind?tr("企画を確定して変更を保存","Finalize and save changes"):move?tr("企画を確定して境界を保存","Finalize and save boundary"):tr("企画を確定して編集を開始","Finalize and start editing"),async()=>{
    if(owner!==pid)throw Error(tr("作品を開き直してください","Reopen your project"));
    accept.disabled=cancel.disabled=true;
    try{
      const result=await V(move?.kind?"cut-change":move?"boundary-shift":"plan-confirm",{...move,revision:video.revision,
        confirm_plan:true,plan_token:video.plan.token,upgrade:!!notice});
      if(owner!==pid)return;
      if(box.isConnected)closeDlg();
      await refresh(true);
      toast(tr("企画を確定しました","Plan finalized")+(result.backup?" · "+result.backup:""));
    }finally{accept.disabled=cancel.disabled=false;}
  },"primary");
  accept.id="confirmPlan";
  actions(box,cancel,accept);
  cancel.focus();
}

function updateWorkflowGuide() {
  if(!workflowGuide)workflowGuide=new WorkflowGuide($("workflowGuide"));
  workflowGuide.update(state);
}
class WorkflowGuide {
  constructor(root) {
    this.root=root;this.cards=[];
    const head=el("div","workflow-heading");this.heading=el("strong");this.hint=el("small");head.append(this.heading,this.hint);
    this.flow=el("div","workflow-steps");this.flow.setAttribute("role","group");
    for(let i=0;i<6;i++) {
      const button=btn("",()=>this.open(i),"workflow-step");button.id="workflowStep"+(i+1);
      const number=el("span","workflow-number",String(i+1)),title=el("strong","workflow-title"),metric=el("span","workflow-metric"),note=el("small","workflow-note"),bar=el("span","workflow-meter"),fill=el("span");
      bar.setAttribute("aria-hidden","true");bar.append(fill);button.setAttribute("aria-haspopup","dialog");
      button.append(number,title,metric,note,bar);this.flow.append(button);this.cards.push({button,title,metric,note,fill});
    }
    root.append(head,this.flow);
  }
  titles() {return [tr("企画・カット割り","Plan & cuts"),tr("制作準備","Project setup"),tr("開始画像を作る","Create stills"),tr("動画指示を確認","Video prompts"),tr("動画クリップを作る","Create clips"),tr("MV編集・出力","Edit & export")];}
  outputStatus(p,compact=false) {
    if(!p.output)return compact?tr("未出力","Not yet"):tr("本番MP4 未出力","No final MP4 yet");
    if(p.output.status==="cancelled")return compact?tr("取消済み","Cancelled"):tr("本番MP4 取消済み","Final MP4 cancelled");
    if(p.output.cancelling)return tr("取消待ち","Cancelling");
    if(p.output.status==="running")return compact?tr("出力中","Exporting"):tr("本番MP4 書き出し中","Exporting final MP4");
    if(p.output.status==="done"){
      if(p.output.available&&p.output.other_edit)return compact?tr("別の版","Other edit"):tr("本番MP4 別の版","MP4 from other version");
      if(p.output.available)return compact?tr("保存済み","Saved"):tr("本番MP4 保存済み","Final MP4 saved");
      return compact?tr("ファイルなし","Missing"):tr("本番MP4 ファイルなし","Final MP4 missing");
    }
    return compact?tr("要確認","Check"):tr("本番MP4 要確認","Check final export");
  }
  metrics(p) {
    const ratio=n=>n+" / "+p.total;
    return [p.total?tr("カット表 ","Cut sheet: ")+p.total+tr(" シーン"," scenes"):tr("スキルから始める","Start with the skill"),
      (this.data.video?.plan?.confirmed?tr("音源・カット表 ","Audio / cuts: "):tr("音源・SRT ","Audio / SRT: "))+(Number(p.audio)+Number(p.srt))+" / 2",
      (p.textScenes?tr("画像採用・T2V ","Still or T2V: "):tr("採用 ","Adopted: "))+ratio(p.chosenImages+p.textScenes),
      this.data.video?.plan?.confirmed?tr("企画確定済み","Plan finalized"):
        (p.total&&p.prompts===p.total?tr("準備OK ","Ready: "):tr("準備 ","Ready: "))+ratio(p.prompts),
      tr("完成動画の採用 ","Final clips adopted: ")+ratio(p.chosenFinal),this.outputStatus(p)];
  }
  update(data) {
    this.data=data;this.progress=workflowSummary(data);
    this.root.hidden=typeof editMode!=="undefined"&&editMode;
    this.root.classList.toggle("workflow-standalone",!this.progress.total);
    this.heading.textContent=tr("制作フロー","Production flow");this.hint.textContent=tr("どの工程からでも · クリックで案内","Any stage · click for guidance");
    this.flow.setAttribute("aria-label",tr("MV制作の6ステップ","Six steps to make an MV"));
    const p=this.progress,titles=this.titles(),metrics=this.metrics(p),ratios=[p.total?1:0,(Number(p.audio)+Number(p.srt))/2,(p.chosenImages+p.textScenes)/(p.total||1),p.prompts/(p.total||1),p.chosenFinal/(p.total||1),p.output?.available&&!p.output.other_edit?1:0];
    const notes=[tr("スキルで準備","Plan with the skill"),tr("素材と生成設定を登録","Load assets & settings"),tr("生成 ","Generated: ")+p.images+" / "+p.total,tr("スキルと確認してください","Review with the skill"),tr("完成動画 ","Final clips: ")+p.final+" / "+p.total,tr("超解像採用 ","Upscales adopted: ")+p.chosenUpscales+" / "+p.total];
    const shortTitles=[tr("企画","Plan"),tr("準備","Setup"),tr("画像","Stills"),tr("指示","Prompts"),tr("動画","Clips"),tr("仕上げ","Export")];
    const shortMetrics=[String(p.total), (Number(p.audio)+Number(p.srt))+"/2",
      (p.chosenImages+p.textScenes)+"/"+p.total, p.prompts+"/"+p.total, p.chosenFinal+"/"+p.total,
      this.outputStatus(p,true)];
    if(data.video?.plan?.confirmed){
      notes[0]=tr("Studioでカット割りを管理","Cuts managed in Studio");
      shortMetrics[3]=tr("確定済み","Finalized");
      notes[3]=tr("動画指示 ","Prompts ")+p.prompts+" / "+p.total;
    }
    this.cards.forEach((c,i)=>{
      c.title.dataset.short=shortTitles[i];c.metric.dataset.short=shortMetrics[i];
      c.title.textContent=titles[i];c.metric.textContent=metrics[i];c.note.textContent=notes[i];c.fill.style.width=(ratios[i]*100)+"%";
      c.button.classList.toggle("ready",ratios[i]===1);c.button.title=(i+1)+". "+titles[i]+" · "+metrics[i]+" · "+notes[i];
      c.button.setAttribute("aria-label",c.button.title);});
    if(this.detail?.node.isConnected&&$("dialog").open) {
      if(this.detail.pid!==(data.pid||"")||this.detail.locked!==!!data.video?.plan?.confirmed){this.detail=null;closeDlg();}
      else this.paintDetail();
    }
  }
  open(index) {
    const p=openDlg((index+1)+". "+this.titles()[index]);
    const video=this.data.video,locked=video?.plan?.confirmed;
    const descriptions=[
      ["plan-music-videoスキルに歌詞・原歌詞SRT・曲尺を渡して企画とカット割りを作り、初回制作ZIPを受け取ります。",
       "Give the plan-music-video skill your lyrics, original lyric SRT and song duration. Agree on a plan and receive the planning ZIP."],
      ["スキルから受け取った初回制作ZIPをそのまま選びます。カット表・MV用SRT・参照画像が一緒に入り、参照は指定されたシーンに割り当てられます。次に原曲を登録し、画像・動画の生成設定を確認します。",
       "Choose the planning ZIP from the skill. Studio reads the cut sheet and MV SRT and assigns the included references to their scenes. Then add your song and check your image and video settings."],
      ["開始画像を生成・比較して採用します。左端の入力方式でFLF2Vを選んだシーンは終了画像も採用します。T2Vでは動画の文から試写できます。難しいシーンはスキルにその番号だけ別案を依頼し、updates.jsonで変更項目だけを取り込めます。",
       "Generate, compare and adopt a first frame. Select FLF2V on a scene card to also choose its last frame, or T2V to render from text. Ask the skill for an alternative to a difficult scene and import the changed fields through updates.json."],
      ["動作する動画プロンプトが全シーンにあれば準備OKです。工程6の仮案も含みます。採用画像を書き出してスキルへ渡し、構図・口元・動きを照合してください。返答のupdates.jsonだけを読み込めば、画像プロンプトを戻さず更新できます。",
       "This stage is ready when every scene has an executable video prompt, including provisional prompts from skill step 6. Export adopted stills for the skill to check framing, mouths and motion. Import only its updates.json to preserve your still-prompt edits."],
      ["ラフ → 1パス → 2パスを試し、好きな描写を段階ごとに採用します。採用ラフは画像・Seedを、採用1パスは潜在データを次へ引き継ぎます。シーンのLTXボタンでモデルと生成倍率を、追加フレームで前後の余白を変更できます。新しい文や倍率を反映するには1パスから生成し直します。",
       "Try rough → pass 1 → pass 2 and adopt the depiction you prefer at each stage. Adopted roughs carry their still and seed. Pass 1 carries its latent checkpoint. Use the scene’s LTX button for the model and generation scale, and Frame padding for the lead and tail. Generate a new pass 1 to apply a new prompt or scale."],
      ["必要なら完成動画（取り込みを含む）を超解像します。採用した候補を優先し、未採用なら最新の完成候補を使います。MV編集では制作途中から自動配置を試写できます。「生成素材」で元の映像と見比べながら、カラーと切替を調整し、本番MP4を書き出します。",
       "Optionally upscale final clips, including imports. Studio uses the adopted candidate, or the latest completed candidate if none is adopted. Preview the automatic layout in MV edit at any stage. Compare it with Generated footage, adjust colors and transitions, then export the final MP4."]
    ];
    if(locked&&index<4){
      if(index===3)planStatus(p,video);
      else p.append(el("p","info",tr("企画は確定済みです。カット割りはStudioで管理します。元の字幕との対応は工程④で確認できます。",
        "Plan finalized. Studio manages the cut sheet. Review the source cues in step 4.")));
    }else p.append(el("p","workflow-description",tr(...descriptions[index])));
    if(index===4)p.append(el("p","info",tr("後続の歌詞まで一続きで撮る場合は、生成確認の「この生成だけ尺を延長」を使います。基準を変える場合は「カット編集」で境界移動・分割・結合を選びます。最初の変更を保存すると企画が確定します。",
      "To continue a shot into later lyrics, choose Extend this render only during review. Use Edit cut to move a boundary, split or merge. Saving the first change finalizes the plan.")));
    const node=el("div","workflow-detail-progress");node.setAttribute("role","status");p.append(node);
    const help=el("p","info",tr("進捗はこのプロジェクトの記録から表示しています。どの工程の操作も、ほかの工程の完了を待つ必要はありません。","Progress reflects this project's records. You can work in any stage without completing the others first."));p.append(help);
    const actionsBox=el("div","actions workflow-actions");p.append(actionsBox);
    const add=(ja,eng,fn,needsProject=false)=>{const b=btn(tr(ja,eng),fn);b.disabled=needsProject&&!pid;actionsBox.append(b);return b;};
    const planningZip=()=>{
      if(locked)return;
      const b=add("初回制作ZIPを読み込む","Import planning ZIP",chooseInitialBundle,true);
      b.disabled=!!this.data.project?.readonly;
      if(!this.data.cuts.length)add("完成画像セットZIPを開く","Open image set ZIP",()=>startFromBundle(false)).disabled=b.disabled;
    };
    const control=(ja,eng,id)=>add(ja,eng,()=>{closeDlg();$(id).click();},true);
    const board=mode=>{closeDlg();changeView(mode);$("rows").focus();};
    if(index===0){add("新規プロジェクト","New project",newProject);planningZip();}
    if(index===1){planningZip();if(!pid)add("新規プロジェクト","New project",newProject);add(locked?"原曲・カット表":"音源・MV用SRT",locked?"Song & cut sheet":"Audio & MV SRT",()=>videoSettings("assets"),true);control("参照画像","References","refs");control("画像生成設定","Image settings","settings");add("動画生成設定","Video settings",()=>videoSettings("model"),true);if(!locked)add("CSV・JSONを個別に読み込む","Import individual CSV / JSON",importer,true);}
    if(index===2){add("静止画ボードへ","Go to stills",()=>board("image"),true);if(!locked)add("差分を読み込む","Import updates",importer,true);}
    if(index===3){
      if(!locked){
        const b=add("スキル用セットを書き出す","Export handoff for the skill",()=>{closeDlg();$("export").click();});
        b.disabled=!(this.progress.chosenImages||this.progress.textScenes||this.progress.readyCutins)||!!this.data.project?.readonly;
        add("updates.jsonを読み込む","Import updates.json",importer,true);
        const finish=add("企画を確定してカット編集を開始…","Finalize plan to edit cuts…",()=>confirmPlan(p,video));
        finish.id="finalizePlan";finish.disabled=!video?.plan?.ready||!!this.data.project?.readonly;
        if(!video?.plan?.ready)p.append(el("p","info",tr("企画の確定にはMV用SRTか、全カットに時刻のあるカット表が必要です。","Add an MV SRT or a complete timed cut sheet to finalize.")));
      }
      add("動画ボードへ","Go to video",()=>board("video"),true);
    }
    if(index===4){add("動画ボードへ","Go to video",()=>board("video"),true);add("動画生成設定","Video settings",()=>videoSettings("model"),true);}
    if(index===5){add("超解像の対象を選ぶ","Choose clips to upscale",()=>upscaleDialog(),true);add("MV編集へ","Go to MV edit",()=>board("edit"),true);}
    this.detail={node,index,pid:pid||"",locked:!!locked};this.paintDetail();
  }
  paintDetail() {
    const p=this.progress,{node,index}=this.detail,ratio=n=>n+" / "+p.total;
    const lines=[
      [p.total?tr("カット表：", "Cut sheet: ")+p.total+tr("シーン読込済み", " scenes loaded"):tr("カット表はまだ読み込まれていません。", "No cut sheet has been imported.")],
      [tr("音源：", "Audio: ")+(p.audio?tr("登録済み", "loaded"):tr("未登録", "missing")),tr("MV用SRT：", "MV SRT: ")+(p.srt?tr("登録済み", "loaded"):tr("未登録", "missing")),tr("参照登録済みのシーン：", "Scenes with references bound: ")+p.referenceReady+" / "+p.referenceTotal,tr("モデル・接続先の動作は生成設定で確認してください。", "Verify models and connections in generation settings.")],
      [tr("画像生成済み：", "Stills generated: ")+ratio(p.images),tr("画像採用済み：", "Stills adopted: ")+ratio(p.chosenImages),"T2V: "+p.textScenes],
      [tr("実行用動画プロンプト：", "Executable video prompts: ")+ratio(p.prompts),tr("採用画像との確認記録：", "Adopted-image review records: ")+ratio(p.reviewed),tr("スキルと画像・動きを確認してください。準備OKは画像確認済みを意味しません。", "Review images and motion with the skill. Ready does not mean image-reviewed.")],
      [tr("ラフ完成：", "Roughs done: ")+ratio(p.rough),tr("1パス完成：", "Pass 1 done: ")+ratio(p.draft),tr("完成動画／採用：", "Final clips / adopted: ")+p.final+" / "+p.chosenFinal+tr("（全", " (of ")+p.total+tr("シーン）", " scenes)")],
      [tr("超解像完成／採用：", "Upscales done / adopted: ")+p.upscales+" / "+p.chosenUpscales+tr("（全", " (of ")+p.total+tr("シーン）", " scenes)"),this.outputStatus(p),tr("書き出し後に素材を変更した場合は、完成MP4も確認してください。", "If you changed material after exporting, review the saved MP4 as well.")]
    ][index];
    if(p.plannedCutins&&[1,2,3].includes(index))lines.push(tr("企画カットイン（必要画像を採用済み、またはT2V）","Planned cut-ins (stills ready or T2V)")+" · "+p.readyCutins+" / "+p.plannedCutins);
    if(index===1&&this.data.video?.plan?.confirmed)lines[1]=tr("Studio用カット表：確定済み","Studio cut sheet: finalized");
    if(index===3){
      if(this.data.video?.plan?.confirmed)lines.pop();
      else lines.unshift(tr("企画連携中 · スキルとの一括確認が終わったら企画を確定できます。","Linked plan · Finalize when bulk review is complete."));
    }
    if((this.data.missing||[]).length)lines.push(tr("見つからない素材：", "Missing project assets: ")+this.data.missing.length);
    const signature=JSON.stringify([lines,index===3?p.pending.map(s=>[s.id,s.f.video_prompt,s.f.video_profile,s.f.video_controls]):[]]);
    if(node.dataset.signature===signature)return;node.dataset.signature=signature;node.replaceChildren(...lines.map(line=>el("p","",line)));
    if(index===3&&p.pending.length){
      const list=el("div","workflow-pending");
      for(const s of p.pending){const reason=!s.f.video_prompt?.trim()?tr("文が空です","empty prompt"):s.f.video_controls?.trim()?tr("追加指示を設定へ反映してください","move extra controls to settings"):tr("生成先をLTXに合わせてください","select the LTX prompt profile");list.append(btn(s.id+" · "+reason,()=>videoPrompt(s)));}
      node.append(list);
    }
  }
}
if(typeof module!=="undefined")module.exports={workflowSummary};
