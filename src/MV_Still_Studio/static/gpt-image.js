"use strict";
const GPT_IMAGE="gpt-image-2.6";
function gptName(model,quality){
  return (model?.endsWith("-sunburst")?"Sunburst":"Flare")+" "+quality;
}
function gptLink(parent,url,label){
  const a=el("a","",label);
  a.href="https://platform.openai.com/"+url;a.target="_blank";a.rel="noopener noreferrer";
  parent.append(a);
}
function gptLinks(p){
  const links=el("p","info");
  gptLink(links,"settings/organization/billing/credit-grants",tr("残クレジットと期限","Credit grants"));
  links.append(" · ");
  gptLink(links,"usage",tr("利用額（Spend）","Usage & spend"));
  links.append(" · ");
  gptLink(links,"settings/organization/billing/",tr("請求履歴","Billing"));
  p.append(links);
}
function gptConfirm(q,editing=false){
  const c=q.config, name=gptName(c.model,c.quality);
  return confirm([
    "GPT Image 2.6 · "+name+" · "+c.still_size.join(" × "),
    tr("対象 ","Scenes ")+q.scenes.slice(0,10).join(", ")+(q.scenes.length>10?" …":""),
    editing ? tr("修正版1枚・修正元の画像1枚","1 edit from 1 source image") :
    tr("生成 "+q.count+"枚、入力画像 延べ"+q.refs+"枚（開始画像を含む場合があります）",
       q.count+" outputs, "+q.refs+" image inputs including any paired first frames"),
    tr("出力分の概算 ","Estimated output cost ")+"$"+q.output_usd.toFixed(4)+tr(" ＋ 文章・画像の入力料金"," + text and image input costs"),
    tr("プロンプトと必要な画像をOpenAIへ送信します。特典残高を超えると有料枠が使われる場合があります。予約しますか？",
       "Send prompts and required images to OpenAI? Paid usage may apply after credits run out.")
  ].join("\n\n"));
}
function gptDetails(p,snap){
  const u=snap.gpt_usage;
  if(u){
    p.append(el("strong","grouphead",tr("API使用量","API usage")),
      el("p","meta",tr("入力テキスト ","Text input ")+(u.text??"—")+tr(" · 入力画像 "," · Image input ")+(u.images??"—")+
        tr(" · 出力画像 "," · Image output ")+(u.output??"—")+tr(" トークン"," tokens")+
        (u.usd!=null?tr("\n標準料金で約 $","\nEstimated at standard rates $")+u.usd.toFixed(6):"")));
  }
  gptLinks(p);
}
async function gptControls(host){
  const panel=el("div");
  host.append(panel);
  const status=await act("gpt-status");
  if(!panel.isConnected)return;
  const preset=state.gpt?.preset||"flare-high";
  panel.append(el("p","info",tr("任意機能 · OpenAI Images APIを使用します。ComfyUIは不要です。","Optional · OpenAI Images API. No ComfyUI required.")));
  if(pid){
    const quality=field(panel,tr("作品共通のモデルと画質","Project model and quality"),"","select");
    for(const value of ["flare-high","sunburst-medium","sunburst-high","sunburst-xhigh"]){
      const [model,q]=value.split("-");
      quality.append(option(value,gptName("-"+model,q)+(value==="flare-high"?tr("（標準）"," (default)"):"")));
    }
    quality.value=preset;
    const size=status.size?.join(" × ")||tr("未対応の画面比","Unsupported aspect ratio");
    panel.append(el("p","info",tr("保存サイズ ","Native size ")+size+tr(" · 作品の静止画の縦横比を使います。Seed指定はありません。"," · Uses the still aspect ratio. Seed control is unavailable.")));
    const scope=field(panel,tr("シーンへの適用","Apply to scenes"),"","select");
    scope.append(option("none",tr("画質だけ保存（シーンのモデルは維持）","Quality only (keep scene models)")),
      option("marked",tr("選択シーンの開始・終了をGPT Imageに変更","Use GPT Image for selected first/last frames")),
      option("all",tr("全シーンの開始・終了をGPT Imageに変更","Use GPT Image for all first/last frames")));
    panel.append(el("small","info",tr("個別に変えるにはシーンの「画像の文・参照」で生成先を選びます。保存だけでは生成しません。","Change individual models in Image prompt & refs. Saving settings does not generate images.")));
    actions(panel,btn(tr("作品設定を保存","Save project settings"),async()=>{
      const ids=scope.value==="none"?[]:boardScenes().filter(s=>!s.t2v&&(scope.value==="all"||marked.has(s.id))).map(s=>s.id);
      if(scope.value!=="none"&&!ids.length)throw Error(tr("対象シーンがありません","No applicable scenes"));
      if(ids.length&&!confirm(tr(ids.length+"シーンの生成モデルを変更します。FLF2Vの終了画像も対象です。既存の候補と予約は維持します。", "Change models for "+ids.length+" scenes including FLF2V last frames? Existing takes and jobs stay unchanged.")))return;
      await act("gpt-settings",{preset:quality.value,original:preset,ids});
      await refresh(true);settings(GPT_IMAGE);toast(t("saved"));
    },"primary"));
    const u=status.usage;
    panel.append(el("p","meta",tr("この作品の記録（削除済み候補を含む）","Project history including deleted takes")+
      " · "+u.count+tr("件"," requests")+" · "+tr("概算 $","est. $")+u.usd.toFixed(5)+
      (u.count>u.priced?tr("（金額未取得分を除く）"," (excluding unpriced calls)"):"")));
  }
  panel.append(el("p","info",tr("実際の残高・請求はOpenAIの対象組織でご確認ください。","Check the linked OpenAI organization for remaining credit and billing.")));
  gptLinks(panel);
  panel.append(el("strong","grouphead",status.registered?tr("キー登録済み（通信未確認）","Key saved (offline check)"):tr("APIキー未登録","No API key saved")));
  const notes=el("p","info",tr("利用者ご自身の","Use your own "));
  gptLink(notes,"api-keys",tr("プロジェクトAPIキー","project API key"));
  notes.append(tr("を登録。画像の生成と編集に書き込み権限が必要です。Windows資格情報に保存し、このユーザーの全作品で使用します。"," with image generation and editing permissions. Stored in Windows Credential Manager for this user across projects."));
  panel.append(notes);
  const key=field(panel,tr("新しいキー","New key"),"");
  key.type="password";key.autocomplete="new-password";key.spellcheck=false;key.placeholder="sk-…";
  async function change(action){
    if(action==="save"&&!key.value.trim())throw Error(tr("キーを入力してください","Enter a key"));
    if(status.registered&&!confirm(action==="remove"?tr("このPCのStudio用キーを登録解除しますか？ OpenAI側のキーは残ります。","Forget the key locally? This does not revoke it on OpenAI."):tr("このPCのStudio用キーを上書きしますか？","Replace this user's saved key?")))return;
    try{await request("/api/gpt-key",{action,key:action==="save"?key.value.trim():""});}
    finally{key.value="";}
    settings(GPT_IMAGE);
  }
  actions(panel,...(status.registered?[btn(tr("登録解除","Forget key"),()=>change("remove"))]:[]),
    btn(tr("キーを登録","Save key"),()=>change("save")));
}
