"use strict";
const diagnosticName=()=>tr("生成診断","Generation diagnostics");
function diagnosticStage(row) {
  if(row.family==="image")return tr("静止画","Still");
  if(row.family==="post")return tr("超解像","Upscale");
  if(row.mode==="direct")return modeName("direct");
  return ({rough:tr("ラフ","Rough"),draft:tr("1パス","Pass 1"),final:tr("2パス","Pass 2")})[row.mode]||row.mode||"—";
}
const diagnosticTime=value=>value==null?"—":(value/1000).toFixed(2)+" s";
const diagnosticGiB=value=>value==null?"—":(value/2**30).toFixed(2)+" GiB";
async function diagnosticExport(format,job="",panel=null) {
  const result=await act("diagnostics/export",{format,job});
  if(!panel?.isConnected)return;
  const row=el("div","diagnostic-download");
  const a=el("a","",tr("保存済み · ダウンロード ","Saved · download ")+format.toUpperCase());
  a.href=mediaURL(result.url);a.download="";row.append(a,btn(tr("保存先を開く","Show in folder"),()=>act("projects/reveal",{relative:result.path})));
  row.append(el("small","project-path",result.path));panel.append(row);
}
async function diagnosticsDialog(job="") {
  const owner=pid,dialog=openDlg(diagnosticName()),p=el("div");
  dialog.append(p);
  p.append(el("p","info",tr("生成条件を変えずに自動記録します。未取得は「—」。メモリとコンソールログには同じPC・接続先の他の処理も含まれます。",
    "Recorded automatically without changing generation settings. Unavailable values are —. Memory and console logs may include other work on the same host or server.")));
  const setup=el("p","info");
  p.append(setup);
  async function readRecords() {
    const data=await request(job?"/api/diagnostics?job="+encodeURIComponent(job):"/api/diagnostics");
    if(owner!==pid||!p.isConnected)return null;
    setup.textContent=data.websocket_client
      ?tr("websocket-client 導入済み。ComfyUIとの接続時にノード・ステップ時間を記録します。",
          "websocket-client is installed. Node and step timings are recorded when Studio can connect to ComfyUI.")
      :tr("websocket-client を利用できません。基本記録（生成条件・総時間・取得できたメモリとログ）は利用できます。ノード・ステップ時間も記録するには、Start.cmd と同じ場所の Install_Diagnostics.cmd を実行し、次の生成前にStudioを再起動してください。",
          "websocket-client is unavailable. Basic records include generation settings, total time, and available memory samples and logs. To add node and step timings, run Install_Diagnostics.cmd next to Start.cmd and restart Studio before the next generation.");
    return data.records;
  }
  if(!owner) {
    p.append(el("p","",tr("記録を見るにはプロジェクトを開いてください。","Open a project to view its generation records.")));
    await readRecords();return;
  }
  if(job) {
    const records=await readRecords();
    if(!records)return;
    if(!records.length)p.append(el("p","info",tr("この候補の診断記録はありません。","No diagnostics recorded for this candidate.")));
    const b=btn(tr("この候補のログZIPを保存","Save this candidate’s log ZIP"),()=>diagnosticExport("zip",job,p));b.disabled=!!state.project?.readonly||!records.length;
    actions(p,btn(tr("一覧へ","All records"),()=>diagnosticsDialog()),b);
    for(const row of records){
      const details=el("details"),label=el("summary","",(row.cut||"—")+" · "+diagnosticStage(row)+" · "+row.started_at);
      const raw=el("pre","recipe");raw.textContent=JSON.stringify(row,null,2);details.append(label,raw);p.append(details);
    }
    return;
  }
  const controls=el("div","diagnostic-controls"),filter=el("input"),reload=btn(tr("更新","Refresh"),load);
  filter.type="search";filter.placeholder=tr("シーン・段階・モデル・Seedを絞り込み","Filter by scene, stage, model or seed");filter.setAttribute("aria-label",filter.placeholder);
  controls.append(filter,reload);p.append(controls);
  const csv=btn(tr("全記録の比較CSVを保存","Save comparison CSV (all)"),()=>diagnosticExport("csv","",p));
  const zip=btn(tr("全記録のログZIPを保存","Save log ZIP (all)"),()=>diagnosticExport("zip","",p));
  csv.disabled=zip.disabled=!!state.project?.readonly;actions(p,csv,zip);
  const count=el("p","info"),scroll=el("div","diagnostic-table"),table=el("table"),head=el("thead"),body=el("tbody");
  const headings=tr(["日時／シーン","段階／Seed","結果／全体時間","サンプラー時間¹","VRAM最大²","記録"],
    ["Time / scene","Stage / seed","Status / total","Sampler time¹","Peak VRAM²","Record"]);
  const hr=el("tr");for(const text of headings)hr.append(el("th","",text));head.append(hr);table.append(head,body);scroll.append(table);p.append(count,scroll);
  p.append(el("p","info",tr("¹ サンプラーノードの観測時間。ロード時間を含む場合があります。² ComfyUIの先頭デバイス。Windows専用／共有メモリの推移、ノード・ステップ時間、ログ原文はZIP内。",
    "¹ Observed sampler-node time may include model loading. ² First ComfyUI device. The ZIP includes Windows dedicated/shared memory, node/step timing and original logs.")));
  let rows=[];
  function render(){
    const query=filter.value.trim().toLocaleLowerCase();
    const visible=rows.filter(r=>[r.cut,diagnosticStage(r),r.seed,...(r.models||[])].join(" ").toLocaleLowerCase().includes(query));
    count.textContent=visible.length+tr(" 件（更新後の生成のみ）"," records (generations after this update)");body.replaceChildren();
    for(const row of visible){
      const r=el("tr"),cell=()=>{const c=el("td");r.append(c);return c;};
      cell().append(el("span","",row.cut||"—"),el("small","",new Date(row.started_at).toLocaleString(en?"en-US":"ja-JP")));
      const stage=cell();stage.append(el("span","",diagnosticStage(row)),el("small","",String(row.seed??"—")));stage.title=(row.models||[]).join("\n");
      const status=({done:tr("完了","Complete"),failed:tr("失敗","Failed"),cancelled:tr("中断","Cancelled"),running:tr("実行中／未完了","Running / unfinished"),incomplete:tr("未完了","Incomplete")})[row.status]||row.status;
      cell().append(el("span",row.status==='failed'?"warn":"",status),el("small","",diagnosticTime(row.elapsed_ms)));
      cell().textContent=diagnosticTime(row.sampling_ms);cell().textContent=diagnosticGiB(row.peaks?.comfy_primary_vram_used_bytes);
      cell().append(btn(tr("詳細","Details"),()=>diagnosticsDialog(row.job)));body.append(r);
    }
  }
  async function load(){
    reload.disabled=true;
    try{const records=await readRecords();if(records){rows=records;render();}}
    finally{reload.disabled=false;}
  }
  filter.oninput=render;await load();
}
