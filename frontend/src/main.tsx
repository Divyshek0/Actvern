import React,{useEffect,useState} from "react";
import {createRoot} from "react-dom/client";
import {UserManager,WebStorageStateStore} from "oidc-client-ts";
import "./style.css";
import "./local.css";
import {DrainCheck, Operator, Recovery} from "./Operator";

type Runtime={version:number;epoch:number;paused:boolean;action_limit:number;chat_limit:number;actions_used:number;chats_used:number;window_resets_at:number};
type Config={model_enabled:boolean;oidc:null|{issuer:string;client_id:string;audience:string;scope:string}};
type Workspace={files_enabled?:boolean;id:string;name:string;admin_expires_at:string};
type Agent={id:string;name:string;grants:string[];expires_at:string;active:boolean;revoked:boolean;credential_epoch:number};
type Policy={update_status:string|null;version:number;policy_version:string;rules:Record<string,string>;baseline:Record<string,string>;updated_at:string};
type PolicyHistory={update_status:string|null;version:number;rules:Record<string,string>;created_at:string;actor:string};
type Sample={request_id:string;action:string;next_status:string|null;recorded_decision:string;current_decision:string;candidate_decision:string;current_reason:string;candidate_reason:string;changed:boolean;expected?:string;passed?:boolean};
type Preview={samples:number;changed:number;executed_tools:number;current_version:number;requests:Sample[];cases:Sample[]};
export type RequestRow={approval_reason?:string;policy_version:string;id:string;agent_id:string;action:string;status:string;decision:string;created_at:string;approval_expires_at:string|null;customer_id:string|null;next_status:string|null;result:unknown;tool_args:unknown};
type EvidenceKey={algorithm:string;fingerprint:string;public_key:string};
type EvidenceBundle={key:EvidenceKey;manifest:{workspace_id:string;event_count:number;next_before:number|null};signature:string};
type AuditPage={snapshot:number;next_before:number|null;events:AuditEvent[]};
type ToolDiscovery={paused:boolean;policy_version:string;tools:{name:string;action:string;decision:string;description:string}[]};
export type AuditEvent={seq:number;request_id:string|null;event:string;actor:string;created_at:string;details:Record<string,unknown>};
type LabResult={reply?:string;actions?:unknown[];status?:string;decision?:string;result?:unknown;id?:string};
type Section="Overview"|"Agents"|"Policies"|"Approvals"|"Audit"|"Playground";
const grants=["customer.read","customer.update","customer.delete","system.time","math.calculate"];
const nav:[Section,string][]=[["Overview","▦"],["Agents","◈"],["Policies","◇"],["Approvals","✓"],["Audit","≡"],["Playground","▷"]];
const details:Record<string,string>={"file.list":"List untrusted disposable filenames","file.read":"Read untrusted disposable text","file.create":"Create a real disposable file after approval","customer.read":"Read a synthetic record","customer.update":"Request a synthetic record update","customer.delete":"Always denied by base policy","system.time":"Read current UTC time","math.calculate":"Run bounded arithmetic"};
type ReviewPage={rows:RequestRow[];pending:number;unknown:number;next:string|null};
const emptyReview:ReviewPage={rows:[],pending:0,unknown:0,next:null};
type Checkpoint={token:string;payload:Record<string,unknown>};
class RequestError extends Error {
 constructor(message:string,readonly status:number){super(message)}
}
export async function api<T>(path:string, token="",method="GET",body?:unknown):Promise<T>{
 const response=await fetch(path,{method,signal:AbortSignal.timeout(65000),headers:{...(token?{Authorization:`Bearer ${token}`}:{}),...(body!==undefined?{"Content-Type":"application/json"}:{})},...(body!==undefined?{body:JSON.stringify(body)}:{})});
 if(!response.ok){let message=`Request failed (${response.status})`;try{const x=await response.json();if(typeof x.detail==="string")message=x.detail;else if(x.detail)message="Request validation failed";}catch{}throw new RequestError(message,response.status);}
 return response.json();
}
function stamp(value:string|null){if(!value)return "—";return new Date(value).toLocaleString(undefined,{month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",second:"2-digit"});}
function badge(value:string){return <span className={`badge ${value==="outcome_unknown"||value.includes("denied")||value==="inactive"?"bad":value.includes("pending")||value.includes("approval_required")?"warn":value.includes("executed")||value==="active"||value==="allow"?"good":"neutral"}`}>{value.replaceAll("_"," ")}</span>}
function oidcManager(c:NonNullable<Config["oidc"]>){return new UserManager({authority:c.issuer,client_id:c.client_id,redirect_uri:window.location.origin+"/oidc/callback",response_type:"code",scope:`openid ${c.scope}`,automaticSilentRenew:false,monitorSession:false,userStore:new WebStorageStateStore({store:sessionStorage})});}
const local = window.location.pathname === "/local";
function App(){
 const [code,setCode]=useState(""),[savedProfile,setSavedProfile]=useState(false),[ending,setEnding]=useState(false);
 async function pair(){
    const session=await api<{admin:string;saved:boolean}>("/api/local/pair",code.trim(),"POST");
    setCode("");setSavedProfile(session.saved);
    setAdmin(session.admin);
    await connect(session.admin);
 }
 async function stop(){
    const consequence=savedProfile?"The database stays on this device.":"This discards the temporary database, including its audit trail.";
    if(!window.confirm("Stop Actvern? "+consequence))return;
    await api("/api/local/stop",admin,"POST");
    disconnect();setEnding(true);
 }
 const [review,setReview]=useState(emptyReview),[cursors,setCursors]=useState<string[]>([]);
 const [decisionCheck,setDecisionCheck]=useState("");
 const [checkpoint,setCheckpoint]=useState<Checkpoint|null>(null);
 const [config,setConfig]=useState<Config|null>(null),[admin,setAdmin]=useState(""),[ws,setWs]=useState<Workspace|null>(null);
 const [rootToken,setRootToken]=useState(""),[workspaceName,setWorkspaceName]=useState("Demo workspace"),[existing,setExisting]=useState(""),[ssoWorkspace,setSsoWorkspace]=useState("");
 const [section,setSection]=useState<Section>("Overview"),[agents,setAgents]=useState<Agent[]>([]),[requests,setRequests]=useState<RequestRow[]>([]),[audit,setAudit]=useState<AuditEvent[]>([]);
 const [agentName,setAgentName]=useState("Demo agent"),[selected,setSelected]=useState<string[]>(local?["customer.read"]:["customer.read","customer.update","system.time","math.calculate"]),[ttl,setTtl]=useState(3600);
 const [agentToken,setAgentToken]=useState(""),[activeAgent,setActiveAgent]=useState(""),[lastMinted,setLastMinted]=useState(""),[manualToken,setManualToken]=useState("");
 const [action,setAction]=useState("customer.read"),[nextStatus,setNextStatus]=useState("inactive"),[operation,setOperation]=useState("add"),[left,setLeft]=useState(2),[right,setRight]=useState(3);
 const [prompt,setPrompt]=useState("What time is it in UTC?"),[result,setResult]=useState<LabResult|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const [updateStatus,setUpdateStatus]=useState("");
 const [policy,setPolicy]=useState<Policy|null>(null),[draftRules,setDraftRules]=useState<Record<string,string>>({}),[history,setHistory]=useState<PolicyHistory[]>([]),[preview,setPreview]=useState<Preview|null>(null);
 const [saved,setSaved]=useState<{id:string;name:string}[]>([]),[savedId,setSavedId]=useState("");
 const [evidenceKey,setEvidenceKey]=useState<EvidenceKey|null>(null);
 const [auditView,setAuditView]=useState<AuditPage|null>(null),[auditFilters,setAuditFilters]=useState({event:"",request_id:"",actor:""}),[appliedFilters,setAppliedFilters]=useState({event:"",request_id:"",actor:""});
 const [discovery,setDiscovery]=useState<ToolDiscovery|null>(null);
 const [runtime,setRuntime]=useState<Runtime|null>(null),[actionLimit,setActionLimit]=useState(120),[chatLimit,setChatLimit]=useState(10);
 const [health,setHealth]=useState<"checking"|"ready"|"unavailable">("checking");
 const [identitySubject,setIdentitySubject]=useState("");
 const [membershipId,setMembershipId]=useState("");
 async function pageReview(stack:string[]){
    const after=stack.at(-1);
    const page=await api<ReviewPage>("/api/requests/review"+(after?"?after="+encodeURIComponent(after):""),admin);
    setReview(page);setCursors(stack);
 }
 async function refresh(credential=admin){if(!credential)return;const [a,r,l,w,p,h,rt,q]=await Promise.all([api<Agent[]>("/api/agents",credential),api<RequestRow[]>("/api/requests",credential),api<AuditEvent[]>("/api/audit",credential),api<Workspace>("/api/workspace",credential),api<Policy>("/api/policies",credential),api<PolicyHistory[]>("/api/policies/history",credential),api<Runtime>("/api/runtime",credential),api<ReviewPage>("/api/requests/review",credential)]);setReview(q);setCursors([]);setDecisionCheck("");setAgents(a);setRequests(r);setAudit(l);setWs(w);setPolicy(p);setHistory(h);setRuntime(rt);}
 async function connect(token:string){await refresh(token);setAdmin(token);setSection("Overview");setNotice("Workspace connected.");}
 async function task(fn:()=>Promise<void>){setBusy(true);setError("");setNotice("");try{await fn()}catch(e){setError(e instanceof Error?e.message:"An unexpected error occurred")}finally{setBusy(false)}}
 useEffect(()=>{api<Config>("/api/config").then(async c=>{setConfig(c);if(window.location.pathname==="/oidc/callback"&&c.oidc){
    await task(async()=>{const manager=oidcManager(c.oidc!);const user=await manager.signinRedirectCallback();const state=user.state as {workspace?:string}|undefined;
    if(!state?.workspace)throw new Error("Missing workspace binding");
    try{const response=await api<{admin_token:string}>("/api/oidc/exchange",user.access_token,"POST",{workspace_id:state.workspace});await connect(response.admin_token);}finally{await manager.removeUser();window.history.replaceState({},"","/");}});
 }}).catch(e=>setError(e.message));},[]);
 useEffect(()=>{let stopped=false;let timer:number|undefined;
    async function checkHealth(){if(ending)return;try{const r=await fetch("/health",{cache:"no-store",signal:AbortSignal.timeout(4000)});if(!r.ok)throw new Error("Unavailable");const h=await r.json();if(!stopped)setHealth(h.status==="ok"?"ready":"unavailable");}catch{if(!stopped)setHealth("unavailable");}finally{if(!stopped)timer=window.setTimeout(checkHealth,10000);}}
    void checkHealth();return()=>{stopped=true;window.clearTimeout(timer);};
 },[ending]);
 useEffect(()=>{if(runtime){setActionLimit(runtime.action_limit);setChatLimit(runtime.chat_limit);}},[runtime?.version,ws?.id]);
 useEffect(()=>{setDiscovery(null)},[agentToken,policy?.version,runtime?.version]);
 useEffect(()=>{if(policy){setDraftRules(policy.rules);setUpdateStatus(policy.update_status||'');setPreview(null)}},[policy?.version,ws?.id]);
 const available=ws?.files_enabled?[...grants,"file.list","file.read","file.create"]:grants;
 const outstanding=review.pending+review.unknown,executed=requests.filter(r=>r.status==="executed").length,denied=requests.filter(r=>r.status==="denied").length;
 const topTitle={Overview:"Workspace overview",Agents:"Agent registry",Policies:"Policy studio",Approvals:"Approval inbox",Audit:"Audit trail",Playground:"Agent playground"}[section];
 function disconnect(){setDecisionCheck("");setReview(emptyReview);setCursors([]);setCheckpoint(null);setAdmin("");setWs(null);setAgents([]);setRequests([]);setAudit([]);setAgentToken("");setLastMinted("");setActiveAgent("");setManualToken("");setRootToken("");setResult(null);setExisting("");setNotice("");setError("");setPolicy(null);setDraftRules({});setHistory([]);setPreview(null);setSaved([]);setSavedId("");setRuntime(null);setAuditView(null);setAuditFilters({event:"",request_id:"",actor:""});setAppliedFilters({event:"",request_id:"",actor:""});setDiscovery(null);setEvidenceKey(null);}
 async function simulate(){
    const data=await api<Preview>("/api/policies/preview",admin,"POST",{rules:draftRules,update_status:updateStatus||null});
    if(data.current_version!==policy?.version)throw new Error("Policy changed. Refresh before previewing.");
    setPreview(data);
    setNotice("Simulation finished. No tools executed.");
 }
 function changeCase(row:Sample,remove=false){
    void task(async()=>{
      await api("/api/policies/cases/"+row.request_id,admin,remove?"DELETE":"PUT",remove?undefined:{expected:row.candidate_decision});
      setPreview(null);
      await simulate();
    });
 }
 function auditSearch(more=false,requestId?:string){void task(async()=>{const filters=requestId?{request_id:requestId,event:"",actor:""}:more?appliedFilters:auditFilters;
 const query=new URLSearchParams({limit:"50"});Object.entries(filters).forEach(([k,v])=>{if(v.trim())query.set(k,v.trim())});if(more&&auditView?.next_before){query.set("before",String(auditView.next_before));query.set("snapshot",String(auditView.snapshot));}const page=await api<AuditPage>("/api/audit/search?"+query,admin);if(requestId){setAuditFilters(filters);setSection("Audit")}setAppliedFilters({...filters});setAuditView(more&&auditView?{...page,events:[...auditView.events,...page.events]}:page);setNotice("Audit search loaded.");});}
 function showEvidenceKey(){void task(async()=>{setEvidenceKey(await api<EvidenceKey>("/api/audit/evidence/key",admin));});}
 function exportEvidence(){void task(async()=>{
    const key=await api<EvidenceKey>("/api/audit/evidence/key",admin);
    const query=new URLSearchParams({limit:"500"});
    if(auditView){Object.entries(appliedFilters).forEach(([k,v])=>{if(v.trim())query.set(k,v.trim())});query.set("snapshot",String(auditView.snapshot));}
    const bundle=await api<EvidenceBundle>("/api/audit/evidence?"+query,admin);
    if(bundle.key.fingerprint!==key.fingerprint||bundle.manifest.workspace_id!==ws?.id)throw new Error("Evidence key or workspace changed; refresh and retry");
    setEvidenceKey(key);
    const url=URL.createObjectURL(new Blob([JSON.stringify(bundle,null,2)],{type:"application/json"}));
    const link=document.createElement("a");link.href=url;link.download="actvern-audit-evidence.json";link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    setNotice(`Signed ${bundle.manifest.event_count} events.${bundle.manifest.next_before!==null?" More matches exist; this export is partial.":""} Record the fingerprint separately.`);
 });}
 function inspectTools(){void task(async()=>{setDiscovery(await api<ToolDiscovery>("/api/agent/tools",agentToken));setNotice("Current agent tool catalog loaded.");});}
 function saveRuntime(paused:boolean,limits=false){if(!runtime)return;void task(async()=>{const rt=await api<Runtime>("/api/runtime",admin,"PUT",{expected_version:runtime.version,paused,action_limit:limits?actionLimit:runtime.action_limit,chat_limit:limits?chatLimit:runtime.chat_limit});setRuntime(rt);setNotice(paused?"Workspace paused. Prior pending approvals cannot execute.":"Runtime controls saved.");await refresh();});}
 function mint(){void task(async()=>{const r=await api<{id:string;token:string}>("/api/agents",admin,"POST",{name:agentName,grants:selected.filter(g=>available.includes(g)),ttl_seconds:ttl});setAgentToken(r.token);setLastMinted(r.token);setActiveAgent(r.id);await refresh();setNotice("Agent created. Its token is shown once in this session.");})}
 async function recordAction(row:RequestRow,recovered=false){
    setResult(row);setCheckpoint(null);
    setNotice(recovered?"Original request found. No new action submitted.":"Gateway decision: "+row.decision);
    await refresh();
 }
 function runAction(){void task(async()=>{
    if(checkpoint)return;
    const payload:Record<string,unknown>={request_key:crypto.randomUUID(),action};
    if(action.startsWith("customer."))payload.customer_id="demo-001";
    if(action==="customer.update")payload.next_status=nextStatus;
    if(action==="math.calculate")payload.tool_args={operation,left,right};
    setResult(null);
    let row:RequestRow;
    try{
       row=await api<RequestRow>("/api/actions",agentToken,"POST",payload);
       if(!row?.id||!row.status)throw new Error();
    }catch(e){
       if(e instanceof RequestError&&[400,401,403,409,413,422,423,429].includes(e.status))throw e;
       setCheckpoint({token:agentToken,payload});return;
    }
    await recordAction(row);
 })}
 function lookup(){void task(async()=>{
    if(!checkpoint)return;
    const response=await api<{record:RequestRow|null}>("/api/actions/lookup",checkpoint.token,"POST",checkpoint.payload);
    if(!response.record){setError("No matching record is visible yet. Inspect the audit trail before taking further action.");return}
    await recordAction(response.record,true);
 })}
 function resolve(r:RequestRow,approve:boolean){void task(async()=>{
    let outcome:RequestRow;
    try{outcome=await api<RequestRow>("/api/approvals/"+r.id,admin,"POST",{approve})}
    catch{
       setDecisionCheck(r.id);
       setError("Decision response unavailable for "+r.id+". Check the inbox and audit before acting.");
       await refresh();return;
    }
    setResult(outcome);
    setNotice(outcome.status==="outcome_unknown"?"Outcome unknown. Stop and review the original request.":
       outcome.status==="denied"?(approve?"Approval blocked by the gateway. Check the audit reason.":"Request rejected."):"Approval processed.");
    setRequests(rows=>rows.map(item=>item.id===r.id?outcome:item));
    setReview(page=>({...page,rows:page.rows.filter(item=>item.id!==r.id)}));
    await refresh();
 })}
 function runChat(){void task(async()=>{setResult(await api<LabResult>("/api/chat",agentToken,"POST",{prompt}));await refresh();setNotice("Model turn recorded.");})}
 function loadSaved(){void task(async()=>{const list=await api<{id:string;name:string}[]>("/api/workspaces",rootToken);setSaved(list);setSavedId(list[0]?.id||"");setNotice(list.length?"Select a saved workspace to recover access.":"No saved workspaces yet.");})}
 function recover(){void task(async()=>{const r=await api<{admin_token:string}>(`/api/workspaces/${encodeURIComponent(savedId)}/recover`,rootToken,"POST");setRootToken("");await connect(r.admin_token);setNotice("Workspace recovered. Prior local admin sessions were revoked.");})}
 function register(){void task(async()=>{const r=await api<{admin_token:string}>("/api/workspaces",rootToken,"POST",{name:workspaceName});setRootToken("");await connect(r.admin_token);})}
 function attach(){void task(async()=>{await connect(existing);setExisting("");})}
 function sso(){void task(async()=>{if(!config?.oidc||!ssoWorkspace.trim())throw new Error("Enter your assigned workspace ID");await oidcManager(config.oidc).signinRedirect({state:{workspace:ssoWorkspace.trim()}});})}
 if(ending)return <main className="localPanel"><h1>Shutdown requested</h1><p>Close this tab. Wait for the launcher to finish before restarting.</p></main>;
 if(local&&!ws&&admin)return <main className="localPanel">
   <h1>Browser paired</h1><p>Keep this tab open. You can retry loading the workspace without another code.</p>
   {error&&<p role="alert">{error}</p>}
   <button className="primary" disabled={busy} onClick={()=>task(()=>connect(admin))}>Retry workspace load</button>
   <button className="secondary" disabled={busy} onClick={()=>task(stop)}>Stop Actvern</button>
 </main>;
 if(local&&!ws)return <main className="localPanel">
   <span className="eyebrow">ACTVERN / LOCAL LAB</span><h1>Pair this browser</h1>
   <p>Match this address to the desktop window or terminal. Enter the single-use code within two minutes.</p>
   <label>Pairing code<input type="password" autoComplete="off" maxLength={16} value={code} onChange={e=>setCode(e.target.value)}/></label>
   <button className="primary" disabled={busy||code.length!==16} onClick={()=>task(pair)}>Open local workspace</button>
   {error&&<p role="alert">{error}</p>}
   <p className="muted">Never enter a bootstrap secret here. Reloading loses the session. To reconnect, stop from the desktop window or press Ctrl+C in the terminal and restart.</p>
 </main>;
 if(!ws)return <div className="login"><div className="loginHero"><div className="logo"><i/>ACTVERN</div><span className="eyebrow">AGENT GOVERNANCE / LOCAL PROTOTYPE</span><h1>Give agents autonomy.<br/>Keep authority.</h1><p>Every tool request passes through an independent policy decision before it can act. Inspect permissions, approvals and outcomes in a single workspace.</p><div className="loginFlow"><span className="pill">Agent</span><span>→</span><span className="pill emphasis">Actvern gateway</span><span>→</span><span className="pill">Tool</span></div><p className="small muted">Safe local demo: synthetic records and bounded tools only.</p></div><div className="loginForms"><h2>Connect a workspace</h2><p className="muted">Create a new local workspace or reconnect with its active administrator credential.</p>{health==="unavailable"&&<div className="alert">Local service unavailable. Check the launcher and database. Do not retry sensitive requests until you verify their status.</div>}{error&&<div role="alert" className="alert">{error}</div>}<label>Workspace name<input aria-label="Workspace name" value={workspaceName} onChange={e=>setWorkspaceName(e.target.value)}/></label><label>Bootstrap credential<input type="password" aria-label="Bootstrap credential" value={rootToken} onChange={e=>setRootToken(e.target.value)}/></label><button className="primary wide" disabled={busy||!rootToken||!workspaceName} onClick={register}>Create workspace</button><button className="secondary wide recoverButton" disabled={busy||!rootToken} onClick={loadSaved}>Load saved workspaces</button>{saved.length>0&&<><label>Saved workspace<select value={savedId} onChange={e=>setSavedId(e.target.value)}>{saved.map(x=><option key={x.id} value={x.id}>{x.name} · {x.id.slice(0,8)}</option>)}</select></label><button className="secondary wide" disabled={busy||!rootToken||!savedId} onClick={recover}>Recover workspace access</button><p className="small muted">Recovery replaces previous local administrator sessions; records are preserved.</p></>}{notice&&<p className="notice" role="status">{notice}</p>}<div className="divider">OR CONNECT EXISTING</div><label>Workspace administrator token<input type="password" aria-label="Workspace administrator token" value={existing} onChange={e=>setExisting(e.target.value)}/></label><button className="secondary wide" disabled={busy||!existing} onClick={attach}>Connect workspace</button>{config?.oidc&&<><div className="divider">ENTERPRISE IDENTITY</div><label>Assigned workspace ID<input value={ssoWorkspace} onChange={e=>setSsoWorkspace(e.target.value)}/></label><button className="secondary wide" disabled={busy||!ssoWorkspace} onClick={sso}>Sign in with identity provider</button></>}</div></div>;
 return <div className="layout"><aside><div className="logo"><i/>ACTVERN</div><p className="sidecaption">LOCAL CONTROL PLANE</p><div className="workspace"><span className="avatar">{ws.name.slice(0,2).toUpperCase()}</span><div><strong>{ws.name}</strong><span>Local workspace</span></div></div><nav>{nav.map(([label,icon])=><button key={label} className={section===label?"selected":""} onClick={()=>setSection(label)}><span>{icon}</span>{label}{label==="Approvals"&&outstanding>0&&<b>{outstanding}</b>}</button>)}</nav><div className="asideBottom"><div className="small"><span className={`badge ${health==="ready"?"good":health==="unavailable"?"bad":"neutral"}`} aria-label="Local service health">{health==="ready"?"Database ready":health==="unavailable"?"Service unavailable":"Checking service"}</span></div>{!local&&<button className="secondary wide" disabled={busy} onClick={disconnect}>Disconnect</button>}</div></aside><main>{local&&<div className="localStrip"><div><strong>{savedProfile?"Saved profile":"Temporary workspace"} · SQLite</strong><br/>Synthetic tools only · {savedProfile?"Data retained":"Data discarded on stop"} · Keep this tab open</div><button className="secondary" disabled={busy} onClick={()=>task(stop)}>Stop Actvern</button></div>}<header><div><span className="eyebrow">ACTVERN / {section.toUpperCase()}</span><h1>{topTitle}</h1></div><div className="headActions"><span className="badge neutral">{config?.model_enabled?"Model configured":"Direct tools only"}</span><button className="secondary" onClick={()=>void task(async()=>{await refresh();setNotice("Workspace refreshed.");})} disabled={busy}>Refresh</button></div></header>{runtime?.paused&&<div className="alert">Workspace execution is paused. New actions and model turns are blocked. Administrators can still inspect records or resume.</div>}{health==="unavailable"&&<div className="alert">Local service unavailable. Verify the database and inspect the audit trail before retrying actions.</div>}{decisionCheck&&<div className="alert">Decision unconfirmed for {decisionCheck}. Refresh before making another decision.</div>}{error&&<div role="alert" className="alert">{error}</div>}{notice&&<div role="status" className="notice">{notice}</div>}
 {section==="Overview"&&<><div className="hero"><div><span className="eyebrow">POLICY ENFORCEMENT</span><h2>Agent actions, under your control.</h2><p>Inspect requests, approve sensitive changes and trace every outcome. {ws.files_enabled?"Disposable file access is enabled. Treat filenames and contents as untrusted.":"This workspace contains synthetic customer records only."}</p><button className="primary" onClick={()=>setSection("Playground")}>Open playground →</button></div><div className="diagram"><div>Agent request</div><span>↓</span><div className="emphasis">Policy decision</div><span>↓</span><div className="row"><span className="badge good">Allow</span><span className="badge warn">Hold</span><span className="badge bad">Deny</span></div></div></div><div className="metrics">{[[agents.filter(a=>a.active).length,"Active agents"],[outstanding,"Needs review"],[executed,"Recent executions"],[denied,"Recent denials"]].map(([n,label])=><div className="metric" key={label}><span>{label}</span><b>{n}</b></div>)}</div>{runtime&&<div className="panel"><div className="row headingRow"><h2>Runtime controls</h2><span className={`badge ${runtime.paused?"bad":"good"}`}>{runtime.paused?"Execution paused":"Execution enabled"}</span></div><p className="muted">Workspace-wide fixed-minute budgets across all agents. Pause invalidates existing pending approvals even after resuming. Claimed file operations and running provider calls cannot be recalled.</p>{runtime.paused&&<DrainCheck key={ws.id+runtime.version} admin={admin} request={api}/>}<div className="formGrid"><label>Tool requests per minute<input aria-label="Tool requests per minute" type="number" min={1} max={1000} value={actionLimit} onChange={e=>setActionLimit(Number(e.target.value))}/></label><label>Model turns per minute<input aria-label="Model turns per minute" type="number" min={1} max={120} value={chatLimit} onChange={e=>setChatLimit(Number(e.target.value))}/></label></div><p className="small">Latest observed usage: {runtime.actions_used}/{runtime.action_limit} tool requests · {runtime.chats_used}/{runtime.chat_limit} model turns. Refresh to update.</p><div className="row"><button className="secondary" disabled={busy||!Number.isInteger(actionLimit)||actionLimit<1||actionLimit>1000||!Number.isInteger(chatLimit)||chatLimit<1||chatLimit>120} onClick={()=>saveRuntime(runtime.paused,true)}>Save usage limits</button><button className={runtime.paused?"primary":"secondary"} disabled={busy} onClick={()=>saveRuntime(!runtime.paused)}>{runtime.paused?"Resume execution":"Emergency pause"}</button></div></div>}<div className="panel"><h2>Recent requests</h2><RequestTable rows={requests.slice(0,6)} resolve={resolve} trace={id=>auditSearch(false,id)} busy={busy||!!decisionCheck}/></div><div className="panel"><h2>Workspace information</h2><p className="muted">Workspace ID: <code>{ws.id}</code> · Administrator access expires {stamp(ws.admin_expires_at)}.</p></div></>}
 {section==="Agents"&&<><div className="panel"><h2>Register an agent</h2><p className="muted">Select explicit grants. Destructive tools are denied by the base policy regardless of grants.</p><div className="formGrid"><label>Agent name<input aria-label="Agent name" value={agentName} onChange={e=>setAgentName(e.target.value)}/></label><label>Token lifetime<select value={ttl} onChange={e=>setTtl(Number(e.target.value))}><option value={300}>5 minutes</option><option value={3600}>1 hour</option><option value={86400}>24 hours</option></select></label></div><div className="grantGrid">{available.map(g=><label className="grant" key={g}><input type="checkbox" checked={selected.includes(g)} onChange={e=>setSelected(e.target.checked?[...selected,g]:selected.filter(x=>x!==g))}/><div><code>{g}</code><span>{details[g]}</span></div></label>)}</div><button className="primary" disabled={busy||!agentName.trim()} onClick={mint}>Register agent</button>{lastMinted&&<div className="notice secretNotice">New agent token is available only in this session. <button className="secondary" onClick={()=>void navigator.clipboard.writeText(lastMinted).then(()=>setNotice("Agent token copied."),()=>setError("Clipboard unavailable. Use the playground in this session."))}>Copy token</button></div>}</div><div className="panel"><h2>Registered agents</h2>{agents.length===0?<p className="empty">No agents yet. Register one above.</p>:<div className="tableWrap"><table><thead><tr><th>Agent</th><th>Grants</th><th>Expires</th><th>Status</th><th>Action</th></tr></thead><tbody>{agents.map(a=><tr key={a.id}><td><strong>{a.name}</strong><br/><small>{a.id.slice(0,8)}</small></td><td>{a.grants.map(g=><code className="inline" key={g}>{g} </code>)}</td><td>{stamp(a.expires_at)}</td><td>{badge(a.active?"active":"inactive")}</td><td><div className="row"><button className="secondary" disabled={busy||a.revoked} onClick={()=>void task(async()=>{const r=await api<{id:string;token:string}>("/api/agents/"+a.id+"/rotate",admin,"POST",{ttl_seconds:ttl});setAgentToken(r.token);setLastMinted(r.token);setActiveAgent(r.id);await refresh();setNotice("Credential rotated; the previous token and held approvals can no longer be used.");})}>Rotate</button><button className="danger" disabled={busy||a.revoked} onClick={()=>void task(async()=>{await api("/api/agents/"+a.id+"/revoke",admin,"POST");if(a.id===activeAgent){setAgentToken("");setLastMinted("");setActiveAgent("");}await refresh();setNotice("Agent revoked.");})}>Revoke</button></div></td></tr>)}</tbody></table></div>}</div></>}
 {section==="Policies"&&policy&&<><div className="panel"><div className="row headingRow"><h2>Workspace policy editor</h2><span className="badge good">Version {policy.version}</span></div><p className="muted">Policies may tighten the built-in safety floor. Destructive operations cannot be enabled, and updates must require approval or be denied. Publishing a new policy invalidates previous held authorizations when resolved.</p>
 <label>Allowed customer update status
 <select disabled={busy} value={updateStatus} onChange={e=>{setUpdateStatus(e.target.value);setPreview(null)}}>
 <option value="">Either status</option><option value="active">Active only</option><option value="inactive">Inactive only</option>
 </select></label><p className="small">Other statuses are denied. Preview to run saved cases and compare recent decisions.</p><div className="tableWrap"><table><thead><tr><th>Tool</th><th>Base safety rule</th><th>Workspace rule</th></tr></thead><tbody>{available.map(g=><tr key={g}><td><code>{g}</code><br/><small>{details[g]}</small></td><td>{badge(policy.baseline[g])}</td><td><select disabled={busy} aria-label={"Policy "+g} value={draftRules[g]||policy.baseline[g]} onChange={e=>{setDraftRules({...draftRules,[g]:e.target.value});setPreview(null);}}>{["allow","approval_required","deny"].filter(v=>["allow","approval_required","deny"].indexOf(v)>=["allow","approval_required","deny"].indexOf(policy.baseline[g])).map(v=><option value={v} key={v}>{v.replaceAll("_"," ")}</option>)}</select></td></tr>)}</tbody></table></div><div className="row"><button className="secondary" disabled={busy} onClick={()=>void task(async()=>{await simulate();})}>Preview policy changes</button><button className="primary" disabled={busy||!preview} onClick={()=>void task(async()=>{await api("/api/policies",admin,"PUT",{rules:draftRules,update_status:updateStatus||null,expected_version:policy.version});await refresh();setNotice("Policy version published.");})}>Publish policy</button><button disabled={busy} className="secondary" onClick={()=>{setDraftRules(policy.rules);setUpdateStatus(policy.update_status||'');setPreview(null)}}>Reset draft</button></div></div>{preview&&<div className="panel"><h2>Safe policy simulation</h2><p>{preview.samples} historical requests · {preview.changed} decisions would change · {preview.executed_tools} tools executed.</p><p className="muted">Replay compares current and candidate policies using the agents’ current grants and credential state. It does not reproduce external effects or historic authorization context.</p>
 <h3>Saved cases · {preview.cases.filter(r=>!r.passed).length} failed</h3>
 <p>Saved cases keep the grant state at save time. Failures are advisory. Save a candidate decision as the expected result to check future drafts.</p>
 {preview.cases.length>0&&<DecisionTable rows={preview.cases} busy={busy} change={changeCase}/>}
 <h3>Recent requests</h3>
 <DecisionTable rows={preview.requests} busy={busy} change={changeCase} saved={preview.cases.map(c=>c.request_id)}/></div>}<div className="panel"><h2>Policy version history</h2>{history.map(h=><div className="historyRow" key={h.version}><strong>Version {h.version}</strong><small>{stamp(h.created_at)} · {h.actor.slice(0,10)}</small><pre>{JSON.stringify({rules:h.rules,update_status:h.update_status},null,2)}</pre></div>)}</div></>}
 {section==="Approvals"&&<div className="panel">
   <h2>Needs review</h2>
   <p className="muted">{review.pending} pending · {review.unknown} unknown · Page {cursors.length+1}. Refresh returns to the newest requests.</p>
   <p>Review the exact parameters before approving. To change an action, reject it and submit a new request.</p>
   {review.rows.filter(r=>r.status==="outcome_unknown").map(r=><Recovery key={r.id} row={r} admin={admin} request={api}/>)}
   <RequestTable rows={review.rows} resolve={resolve} trace={id=>auditSearch(false,id)} busy={busy||!!decisionCheck}/>
   <div className="row">
     {cursors.length>0&&<button className="secondary" disabled={busy} onClick={()=>task(()=>pageReview(cursors.slice(0,-1)))}>Newer requests</button>}
     {review.next&&<button className="secondary" disabled={busy} onClick={()=>task(()=>pageReview([...cursors,review.next!]))}>Older requests</button>}
   </div>
   <h2 className="spaced">Recent decisions</h2>
   <RequestTable rows={requests.filter(r=>r.status!=="pending"&&r.status!=="outcome_unknown")} resolve={resolve} trace={id=>auditSearch(false,id)} busy={busy||!!decisionCheck}/>
 </div>}
 {section==="Audit"&&<div className="panel"><div className="row headingRow"><h2>Workspace audit history</h2><button className="secondary" onClick={()=>{const url=URL.createObjectURL(new Blob([JSON.stringify(auditView?.events||audit,null,2)],{type:"application/json"}));const a=document.createElement("a");a.href=url;a.download="actvern-visible-audit.json";a.click();URL.revokeObjectURL(url);}}>Export visible JSON</button><button className="secondary" disabled={busy} onClick={exportEvidence}>Export signed evidence</button></div><p className="muted">Signed evidence contains up to 500 matching events from the current filter and sequence cutoff, signed by this installation. It verifies changes after export, not historical database integrity.</p><button className="secondary" disabled={busy} onClick={showEvidenceKey}>Show signing fingerprint</button>{evidenceKey&&<p className="small wrap">Trusted signing fingerprint (record separately): <code>{evidenceKey.fingerprint}</code></p>}<p className="muted">Search exact event type, request ID or actor. Search results use a sequence cutoff; export includes only loaded rows. Other workspaces are not visible.</p><div className="formGrid"><label>Event type<input aria-label="Event type" placeholder="policy.evaluated" value={auditFilters.event} onChange={e=>setAuditFilters({...auditFilters,event:e.target.value})}/></label><label>Request ID<input value={auditFilters.request_id} onChange={e=>setAuditFilters({...auditFilters,request_id:e.target.value})}/></label><label>Actor ID<input value={auditFilters.actor} onChange={e=>setAuditFilters({...auditFilters,actor:e.target.value})}/></label></div><div className="row"><button className="primary" disabled={busy} onClick={()=>auditSearch()}>Search audit</button><button className="secondary" disabled={busy} onClick={()=>{setAuditView(null);setAuditFilters({event:"",request_id:"",actor:""});setAppliedFilters({event:"",request_id:"",actor:""});}}>Clear search</button>{auditView?.next_before&&<button className="secondary" disabled={busy} onClick={()=>auditSearch(true)}>Load older results</button>}</div><p className="small">{(auditView?.events||audit).length} loaded events</p>{(auditView?.events||audit).length===0?<p className="empty">No events yet.</p>:<div className="tableWrap"><table><thead><tr><th>Event</th><th>Actor</th><th>Details</th><th>Time</th></tr></thead><tbody>{(auditView?.events||audit).map(a=><tr key={a.seq}><td><strong>{a.event}</strong><br/><small>{a.request_id?<button className="secondary" disabled={busy} onClick={()=>auditSearch(false,a.request_id!)}>Trace {a.request_id.slice(0,8)}</button>:"Workspace"}</small></td><td>{a.actor.slice(0,12)}</td><td><code className="wrap">{JSON.stringify(a.details)}</code></td><td>{stamp(a.created_at)}</td></tr>)}</tbody></table></div>}</div>}
 {section==="Playground"&&<><div className="panel"><h2>Agent session</h2>
 {checkpoint&&<section role="alert" className="alert">
    <strong>Response lost for {String(checkpoint.payload.action)}</strong>
    <p>Check the original request with its original agent. This only looks up the saved parameters. Reloading or disconnecting loses this tab’s checkpoint.</p>
    <div className="row">
      <button className="secondary" disabled={busy} onClick={lookup}>Check original request</button>
      <button className="secondary" disabled={busy} onClick={()=>{if(window.confirm("Forget this lookup? This cannot cancel a submitted action. Check audit records before starting new work."))setCheckpoint(null)}}>Forget lookup</button>
    </div>
 </section>}<p className="muted">{agentToken?activeAgent?"Using agent "+activeAgent.slice(0,8):"Using manually supplied credential":"Register an agent or enter an existing scoped token."}</p><div className="row"><input type="password" placeholder="Agent credential" aria-label="Agent credential" value={manualToken} onChange={e=>setManualToken(e.target.value)}/><button className="secondary" disabled={busy||!manualToken} onClick={()=>{setAgentToken(manualToken);setManualToken("");setActiveAgent("");setLastMinted("");setNotice("Credential loaded for this session.");}}>Use credential</button><button className="secondary" onClick={()=>setSection("Agents")}>Register an agent</button></div></div><div className="panel"><h2>Connect an external agent</h2><p className="muted">A local MCP bridge exposes the current agent’s permitted tool catalog without giving a model access to an administrator credential. Install the optional MCP dependencies and configure the scoped token privately.</p><button className="secondary" disabled={busy||!agentToken} onClick={inspectTools}>Discover permitted tools</button>{discovery&&<><p className="small">{discovery.paused?"Workspace paused; no executable tools.":"Policy "+discovery.policy_version}</p>{discovery.tools.map(tool=><div className="historyRow" key={tool.name}><strong>{tool.name}</strong>{badge(tool.decision)}<small>{tool.description}</small></div>)}</>}<p>Start with <code>python -m sdk.mcp_bridge</code> and set <code>ACTVERN_AGENT_TOKEN</code> and the loopback URL in your MCP client environment. See the repository README for setup.</p></div><div className="split"><div className="panel"><h2>Direct tool request</h2><label>Action<select aria-label="Action" value={action} onChange={e=>setAction(e.target.value)}>{grants.map(g=><option value={g} key={g}>{g}</option>)}</select></label><p className="small muted">{details[action]}</p>{action==="customer.update"&&<label>New status<select value={nextStatus} onChange={e=>setNextStatus(e.target.value)}><option>inactive</option><option>active</option></select></label>}{action==="math.calculate"&&<><label>Operation<select value={operation} onChange={e=>setOperation(e.target.value)}>{["add","subtract","multiply","divide"].map(x=><option key={x}>{x}</option>)}</select></label><div className="formGrid"><label>Left<input type="number" value={left} onChange={e=>setLeft(Number(e.target.value))}/></label><label>Right<input type="number" value={right} onChange={e=>setRight(Number(e.target.value))}/></label></div></>}<button className="primary" disabled={busy||!agentToken||!!checkpoint} onClick={runAction}>Run tool request</button></div><div className="panel"><h2>Chat with an agent</h2><p className="muted">Uses the configured model API and sends all tool requests through the same server-side gateway. Only synthetic records and bounded model tools are available.</p>{!config?.model_enabled&&<div className="alert">Model API is not configured. Direct tool requests still work.</div>}<label>Message<textarea rows={5} value={prompt} onChange={e=>setPrompt(e.target.value)}/></label><button className="primary" disabled={busy||!agentToken||!config?.model_enabled||!prompt.trim()} onClick={runChat}>Send to agent</button></div></div><div className="panel"><h2>Gateway result</h2>{result?.reply&&<p className="response">{result.reply}</p>}{result?.status&&badge(result.status)}<pre>{result?JSON.stringify(result,null,2):"Run an action to see its decision and result."}</pre><button className="secondary" onClick={()=>setSection("Approvals")}>View approval inbox</button></div></>}
 {config?.oidc&&section==="Overview"&&<div className="panel"><h2>OIDC membership provisioning</h2><p className="muted">The server validates signed access tokens and explicit workspace bindings. Only the independent bootstrap credential may provision or revoke memberships.</p><label>Bootstrap credential<input type="password" value={rootToken} onChange={e=>setRootToken(e.target.value)}/></label><label>OIDC subject<input value={identitySubject} onChange={e=>setIdentitySubject(e.target.value)}/></label><button className="secondary" disabled={busy||!rootToken||!identitySubject} onClick={()=>void task(async()=>{const r=await api<{id:string}>(`/api/workspaces/${ws.id}/identities`,rootToken,"POST",{subject:identitySubject});setRootToken("");setMembershipId(r.id);setNotice("Workspace identity bound.");await refresh();})}>Bind identity</button><label>Membership ID<input value={membershipId} onChange={e=>setMembershipId(e.target.value)}/></label><button className="danger" disabled={busy||!rootToken||!membershipId} onClick={()=>void task(async()=>{await api(`/api/workspaces/${ws.id}/identities/${encodeURIComponent(membershipId)}/revoke`,rootToken,"POST");setRootToken("");setNotice("Identity revoked.");await refresh();})}>Revoke membership</button></div>}
 <footer>Actvern · Local prototype · Not production security software</footer></main></div>;
}
function DecisionTable({rows,busy,change,saved=[]}:{rows:Sample[];busy:boolean;change:(row:Sample,remove?:boolean)=>void;saved?:string[]}){
 return <div className="tableWrap"><table>
 <thead><tr><th>Request</th><th>Recorded</th><th>Current</th><th>Candidate</th><th>Regression case</th></tr></thead>
 <tbody>{rows.map(r=><tr key={r.request_id}>
 <td>{r.action} {r.next_status}<br/><small>{r.request_id.slice(0,8)}</small></td>
 <td>{badge(r.recorded_decision)}</td>
 <td>{badge(r.current_decision)}<br/>{r.current_reason}</td>
 <td>{badge(r.candidate_decision)} {r.changed?"Changed":""}<br/>{r.candidate_reason}</td>
 <td>{r.expected?<><strong>{r.passed?"Pass":"Fail"}</strong> · Expected {badge(r.expected)}
 <button className="secondary" disabled={busy} onClick={()=>change(r,true)}>Remove case</button></>:
 saved.includes(r.request_id)?"Saved":<button className="secondary" disabled={busy} onClick={()=>change(r)}>Save candidate as expected</button>}</td>
 </tr>)}</tbody></table></div>
}
function DecisionControls({row,busy,resolve}:{row:RequestRow;busy:boolean;resolve:(row:RequestRow,accept:boolean)=>void}){
 const [now,setNow]=useState(Date.now);
 const expiry=Date.parse(row.approval_expires_at||"");
 const expired=!(expiry>now);
 useEffect(()=>{
    if(expired)return;
    const timer=window.setTimeout(()=>setNow(Date.now()),Math.max(0,expiry-Date.now()));
    return ()=>window.clearTimeout(timer);
 },[expiry,expired]);
 return <>
   <span className="small muted">{expired?"Expired":"Due "+stamp(row.approval_expires_at)}</span>
   <div className="row">
     <button className="approve" disabled={busy||expired} onClick={()=>resolve(row,true)}>Approve</button>
     <button className="danger" disabled={busy} onClick={()=>resolve(row,false)}>Reject</button>
   </div>
 </>;
}
function RequestTable({rows,resolve,busy,trace}:{rows:RequestRow[];trace:(id:string)=>void;resolve:(row:RequestRow,accept:boolean)=>void;busy:boolean}){return rows.length===0?<p className="empty">No requests yet.</p>:<div className="tableWrap"><table><thead><tr><th>Action</th><th>Parameters</th><th>Decision</th><th>Status</th><th>Approval</th></tr></thead><tbody>{rows.map(r=><tr key={r.id}><td><strong>{r.action}</strong><br/><small>{r.id} · Agent {r.agent_id} · {stamp(r.created_at)}</small><br/><button className="secondary" disabled={busy} onClick={()=>trace(r.id)}>View trace</button></td><td>{r.tool_args?<code className="wrap">{JSON.stringify(r.tool_args)}</code>:<>{r.customer_id||"—"}{r.next_status&&" → "+r.next_status}</>}</td><td>{badge(r.decision)}<br/><small>{r.approval_reason} · {r.policy_version}</small></td><td>{badge(r.status)}{r.status==="outcome_unknown"&&<p>Check the audit trail. Do not resubmit.</p>}</td><td>{r.status==="pending"?<><DecisionControls row={r} busy={busy} resolve={resolve}/></>:<>—</>}</td></tr>)}</tbody></table></div>}
const review = window.location.hash.match(/^#operator=([a-zA-Z0-9_-]+)$/);
if(review) window.history.replaceState(null,"","/");
createRoot(document.getElementById("root")!).render(review?<Operator ticket={review[1]} request={api}/>:<App/>);
