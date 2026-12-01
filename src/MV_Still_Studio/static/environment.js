"use strict";
// A browser-session inventory, independent of project state and generation settings.
const environmentView={urls:null,loading:false,busy:false,report:null,error:"",expanded:true,connectionsOpen:false,openRows:new Set()};
const environmentLabel=status=>({available:tr("利用可能な構成", "Configuration available"),needs_setup:tr("追加導入が必要", "Needs setup"),unknown:tr("未確認", "Not checked")})[status];
function environmentRequirements(parent,items){
  const list=el("ul","environment-requirements");
  for(const item of items){
    const row=el("li",item.status),mark=el("span","",item.status==="present"?"✓ ":"• ");
    row.append(mark,document.createTextNode(item.name));
    if(item.folder)row.append(el("small","",item.folder));
    if(item.package){
      const source=el(item.url?"a":"small","",item.package);if(item.url){source.href=item.url;source.target="_blank";source.rel="noopener";}row.append(source);
    }
    if(item.status==="unknown")row.append(el("small","",item.reason?item.reason[en?1:0]:tr("ローダー未導入のためモデル一覧は未確認", "Model inventory unavailable without its loader")));
    if(item.found?.length)row.append(el("small","",item.found.join(" / ")));
    list.append(row);
  }
  parent.append(list);
}
function environmentFeature(row){
  const card=el("details","environment-feature");card.dataset.feature=row.id;card.open=environmentView.openRows.has(row.id);
  card.ontoggle=()=>card.open?environmentView.openRows.add(row.id):environmentView.openRows.delete(row.id);
  const summary=el("summary"),name=el("span","environment-name");name.append(el("strong","",row.label));
  if(row.subtitle)name.append(el("small","",row.subtitle[en?1:0]));
  const status=el("span","environment-status "+row.status,environmentLabel(row.status));summary.append(name,status);card.append(summary);
  const checks=[...(row.servers||[{url:tr("このPC・StudioのPython環境", "This PC / Studio Python environment"),status:row.status,requirements:row.requirements}])];
  if(row.local_requirements?.length)checks.push({url:tr("このPCの音源処理", "Audio processing on this PC"),
    status:row.local_requirements.every(x=>x.status==="present")?"available":"needs_setup",requirements:row.local_requirements});
  for(const check of checks){
    const section=el("div","environment-server");section.append(el("p","",check.url+" · "+environmentLabel(check.status)));
    if(check.status==="unknown"&&!check.requirements.length)section.append(el("p","info",tr("接続できないため、導入の有無を判定していません。", "Could not connect; installation status is unknown.")));
    else{
      const missing=check.requirements.filter(x=>x.status!=="present"),present=check.requirements.filter(x=>x.status==="present");
      if(missing.length){section.append(el("p","info",tr("この構成を使うために必要：", "Needed for this configuration:")));environmentRequirements(section,missing);}
      if(present.length){const installed=el("details");installed.append(el("summary","info",tr("確認できたもの ","Found: ")+present.length));environmentRequirements(installed,present);section.append(installed);}
    }
    card.append(section);
  }
  if(!checks.length)card.append(el("p","info",tr("確認するComfyUIの接続先を指定してください。", "Enter a ComfyUI URL to check.")));
  if(row.install)card.append(el("p","info",tr("導入：", "Install: ")+row.install));
  if(row.setup_note)card.append(el("p","info",tr(...row.setup_note)));
  return card;
}
function openEnvironmentSettings(){
  if(pid){
    const content=openDlg($("environmentSettings").textContent);
    drawEnvironment(content);
  }else{
    $("environmentPanel").scrollIntoView({block:"nearest"});
    $("environmentCheck").focus();
  }
}
function redrawEnvironment(){
  const panel=$("environmentPanel");if(panel)renderEnvironment(panel);
}
async function loadEnvironmentURLs(){
  if(environmentView.loading||environmentView.urls!==null)return;
  environmentView.loading=true;
  try{const result=await request("/api/environment");environmentView.urls=result.urls.join("\n");}
  catch(error){environmentView.error=error.message;}
  finally{environmentView.loading=false;redrawEnvironment();}
}
async function checkEnvironment(){
  if(environmentView.busy)return;
  environmentView.busy=true;environmentView.error="";environmentView.report=null;environmentView.expanded=true;redrawEnvironment();
  try{
    const urls=environmentView.urls===null?undefined:environmentView.urls.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
    environmentView.report=await request("/api/environment/check",{urls});
  }catch(error){environmentView.error=error.message;}
  finally{environmentView.busy=false;redrawEnvironment();}
}
function drawEnvironment(host){
  const panel=$("environmentPanel")||el("section","environment-panel");
  panel.id="environmentPanel";
  host.append(panel);
  renderEnvironment(panel);
}
function renderEnvironment(panel){
  const view=environmentView;panel.replaceChildren();
  const head=el("div","environment-heading"),titles=el("div");
  if(!panel.closest("dialog"))titles.append(el("h2","",tr("導入環境", "Installed environment")));
  if(state.endpoints?.default)titles.append(el("strong","",tr("既定の接続先","Default server")+" · "+state.endpoints.default));
  titles.append(el("p","info",tr("使うモデル・機能だけを導入すればOK。未導入の追加機能は異常ではありません。",
    "Install only the models and features you need. Missing optional components are not errors.")));
  const check=btn(view.busy?tr("確認中…", "Checking…"):view.report?tr("再確認", "Check again"):tr("使える機能を確認", "Check available features"),checkEnvironment);
  const inventory=el("a","",tr("AIに渡すモデル配置一覧（Markdown）", "Download model inventory for AI (.md)"));
  inventory.href="/MODEL_INVENTORY.md";inventory.download="MODEL_INVENTORY.md";
  check.id="environmentCheck";check.disabled=view.busy;head.append(titles,inventory,check);panel.append(head);
  const connection=el("details","environment-connections");connection.open=view.connectionsOpen;connection.ontoggle=()=>view.connectionsOpen=connection.open;
  connection.append(el("summary","info",tr("確認するComfyUIの接続先", "ComfyUI servers to check")));
  const urls=field(connection,tr("URL（1行1件・最大6件）", "URLs (one per line, up to six)"),view.urls||"","textarea");
  urls.id="environmentURLs";urls.rows=2;urls.disabled=view.busy||view.loading;urls.oninput=()=>view.urls=urls.value;
  connection.append(el("p","info",tr("既定と個別指定の接続先を初期表示します。確認後、稼働中の行から既定を指定できます。このPCの全作品で、接続先を個別指定していないモデルに適用されます。空欄ならこのPCのツールだけ確認します。",
    "Starts with the default server and any overrides. Check the URLs, then choose a running server as the default for all projects on this PC. Model-specific overrides take priority. Leave blank to check only local tools.")));
  panel.append(connection);
  const message=el("p","info");message.setAttribute("role","status");panel.append(message);
  if(view.busy)message.textContent=tr("モデル一覧とノード定義を取得中です。モデルのロードや生成は行いません。", "Reading model and node inventories. No model loading or generation.");
  if(view.error)message.textContent=tr("確認を完了できませんでした：", "Check could not finish: ")+view.error;
  if(view.report){
    const report=view.report,available=report.features.filter(x=>x.status==="available").length;
    message.textContent=tr("利用可能な構成 ", "Available configurations: ")+available+tr(" 件 · 確認時刻 ", " · Checked ")+new Date(report.checked_at).toLocaleTimeString(en?"en-US":"ja-JP");
    const toggle=btn(view.expanded?tr("一覧をたたむ", "Hide inventory"):tr("一覧を開く", "Show inventory"),()=>{view.expanded=!view.expanded;redrawEnvironment();});head.append(toggle);
    if(view.expanded){
      for(const server of report.servers){
        const row=el("div","environment-server-choice");
        const line=el("details","environment-connection-status");line.append(el("summary","info",server.url+" · "+(server.connected?tr("確認時に稼働中", "Running at last check"):tr("稼働を確認できず", "Could not verify at last check"))));
        if(server.detail)line.append(el("p","info",server.detail));
        row.append(line);
        if(server.url===state.endpoints?.default){
          row.append(el("span","info",tr("既定の接続先", "Default server")));
        }else if(server.connected){
          row.append(btn(tr("既定の接続先に指定", "Set as default server"),async()=>{
            await request("/api/environment/default",{url:server.url});
            await refresh(true);
            if($("dialog").open && $("content").contains(panel))redrawEnvironment();
            toast(tr("既定の接続先を保存しました", "Default server saved"));
          }));
        }
        panel.append(row);
      }
      panel.append(el("p","environment-note",tr("Studioの標準構成を確認しています。別の量子化・ファイル名は設定ワークフローで選択してください。利用可能は構成の確認であり、VRAM容量・生成品質・実行成功の保証ではありません。",
        "Checks Studio's standard bundles. Select other quantizations or filenames in a settings workflow. Availability confirms components, not VRAM capacity, quality or successful inference.")));
      const groups={image:tr("静止画", "Still images"),video:tr("動画", "Video"),optional:tr("任意の追加機能", "Optional features"),local:tr("音源・書き出し・超解像", "Audio, export & upscaling")};
      const columns=el("div","environment-groups");
      for(const [key,title] of Object.entries(groups)){const group=el("section");group.append(el("h3","",title));for(const row of report.features.filter(x=>x.group===key))group.append(environmentFeature(row));columns.append(group);}
      panel.append(columns);
    }
  }
  if(view.urls===null&&!view.loading&&!view.error)loadEnvironmentURLs();
}
