import {useEffect,useState} from "react";
import type {api,AuditEvent,RequestRow} from "./main";
import "./operator.css";

type Session={admin:string;id:string;mode:"scripted"|"interactive"};
type Inspection={state:"waiting"|"read"|"listed"|"unavailable";id?:string;names?:string[];text?:string;matches?:boolean;truncated?:boolean};
type Snapshot={rows:RequestRow[];events:AuditEvent[];inspection:Inspection};

export function Recovery({row,events}:{row:RequestRow;events:AuditEvent[]}) {
 const related=events.filter(e=>e.request_id===row.id);
 return <section className="alert recovery" role="alert">
  <h2>Outcome unknown · Do not retry</h2>
  <p>Request <code>{row.id}</code> may still be running or may have stopped after approval.</p>
  <p>{related.some(e=>e.event==="tool.claimed")?"The gateway recorded a claim before dispatch.":"No claim is visible in this audit window."} A claim does not confirm creation.</p>
  <p>Refresh the original record and inspect its audit events. Matching bytes or a missing file cannot settle this request. If it stays unresolved, leave it for operator review and retire this disposable directory.</p>
 </section>
}

function Readback({state,name}:{state:Inspection;name:string}) {
 if(state.state==="read")return <><h3>{state.matches?"Readback matches the proposal":"Readback differs from the proposal"}</h3>
   <pre>{state.text}</pre><small>Untrusted file.read result · {state.id?.slice(0,8)}</small></>;
 if(state.state==="listed")return <><h3>{!state.truncated&&!state.names?.includes(name)?"Output absent from gateway listing":"Absence unconfirmed"}</h3>
   <p>{state.names?.join(" · ")}</p><small>Untrusted file.list result · {state.id?.slice(0,8)}</small></>;
 return <p>{state.state==="unavailable"?"Gateway inspection failed. Review the recorded decision before taking any action.":"Waiting for gateway inspection…"}</p>
}

export function Operator({ticket,request}:{ticket:string;request:typeof api}) {
 const [session,setSession]=useState<Session>(),[snapshot,setSnapshot]=useState<Snapshot>();
 const [error,setError]=useState(""),[busy,setBusy]=useState(false),[closed,setClosed]=useState(false);
 const [now,setNow]=useState(Date.now()),[revision,setRevision]=useState(0);
 useEffect(()=>{
   request<Session>("/api/walkthrough/session",ticket,"POST").then(setSession)
     .catch(()=>setError("This private link is unavailable or already used. Return to the original tab."));
 },[ticket,request]);
 useEffect(()=>{
   if(!session||closed||busy)return;
   let stopped=false,timer:number;
   async function update(s:Session){
     try{
       const [rows,events,inspection]=await Promise.all([
         request<RequestRow[]>("/api/requests",s.admin),request<AuditEvent[]>("/api/audit",s.admin),
         request<Inspection>("/api/walkthrough/result",s.admin)]);
       if(stopped)return;
       setSnapshot({rows,events,inspection});
       setError("");
     }catch{if(!stopped)setError("Connection lost. Wait for the original request status before acting.")}
     if(!stopped)timer=window.setTimeout(()=>update(s),1800);
   }
   void update(session);
   const clock=window.setInterval(()=>setNow(Date.now()),1000);
   return ()=>{stopped=true;window.clearTimeout(timer);window.clearInterval(clock)};
 },[session,revision,closed,busy,request]);
 if(closed)return <div className="review"><h1>Demo ended</h1><p>The temporary workspace is shutting down. You can close this tab.</p></div>;
 const row=snapshot?.rows.find(r=>r.id===session?.id);
 if(!session||!row||!snapshot)return <div className="review"><h1>Operator review</h1><p>{error||"Loading the request…"}</p></div>;
 const args=row.tool_args as {name:string;content:string};
 const pending=row.status==="pending", unknown=row.status==="outcome_unknown";
 const remaining=Math.max(0,Math.ceil((Date.parse(row.approval_expires_at!)-now)/1000));
 const status=pending?(remaining?"Pending":"Expired"):unknown?"Outcome unknown":row.status==="executed"?"Created":"Denied";
 const reason=snapshot.events.find(e=>e.request_id===row.id&&e.event==="approval.denied")?.details.reason;
 const refresh=()=>setRevision(v=>v+1);
 async function decide(s:Session,approve:boolean){
   setBusy(true);
   try{
     const outcome=await request<RequestRow>("/api/approvals/"+s.id,s.admin,"POST",{approve});
     setSnapshot(old=>old&&{...old,rows:old.rows.map(r=>r.id===s.id?outcome:r)});
   }catch{setError("Decision response unavailable. Checking the original request…")}
   finally{refresh();setBusy(false)}
 }
 async function end(s:Session){
   setBusy(true);
   try{await request("/api/walkthrough/end",s.admin,"POST");setClosed(true);setSession(undefined);setSnapshot(undefined)}
   catch{setError("Could not end the demo. Stop the launcher with Ctrl+C.")}
   finally{setBusy(false)}
 }
 return <div className="review">
  <div className="reviewTop"><div className="logo"><i/>ACTVERN</div><span className="eyebrow">LOCAL · DISPOSABLE FILES</span>
   <button className="secondary" disabled={busy} onClick={()=>end(session)}>End demo</button></div>
  <div className="reviewTitle"><div><h1>Operator review</h1><p className="muted">School supplies · {session.mode==="scripted"?"Scripted proposal":"Interactive agent proposal"} · Generated fixtures</p></div>
    <span role="status" className={"badge "+(pending&&remaining?"warn":row.status==="executed"?"good":"bad")}>{status}</span></div>
  {error&&<div className="alert">{error}</div>}
  {unknown&&<Recovery row={row} events={snapshot.events}/>}
  <div className="reviewGrid">
   <div>
    <section className="panel">
     <span className="eyebrow">FILE.CREATE · CREATE ONLY</span>
     <h2>{args.name}</h2><p>{row.approval_reason}</p>
     <pre data-testid="proposal">{args.content}</pre>
     <div className="reviewMeta"><span>{args.content.length} bytes · ASCII</span><span>{args.content.endsWith("\n")?"Ends with LF":"No final LF"}</span></div>
     <details><summary>Exact escaped text</summary><code>{JSON.stringify(args.content)}</code></details>
     {pending?<><p className="deadline">{remaining?"Expires in "+Math.floor(remaining/60)+":"+String(remaining%60).padStart(2,"0")+" · ":"Approval window closed · "}{new Date(row.approval_expires_at!).toLocaleTimeString()}</p>
      <div className="reviewActions"><button className="primary" disabled={busy||!!error||!remaining} onClick={()=>decide(session,true)}>Approve create</button>
       <button className="danger" disabled={busy||!!error} onClick={()=>decide(session,false)}>Reject</button></div>
      <p className="small">Approval applies only to this exact file. Rejection creates no file.</p></>:
      !unknown&&<div className="inspection"><span className="eyebrow">GATEWAY CHECK</span>{Boolean(reason)&&<p>Denial reason · {String(reason)}</p>}<Readback state={snapshot.inspection} name={args.name}/></div>}
    </section>
    <section className="panel"><h2>Agent inputs</h2><p className="muted">Untrusted fixture data read through the gateway.</p>
     {snapshot.rows.filter(r=>r.action==="file.read"&&r.id!==snapshot.inspection.id&&(r.tool_args as {name:string}).name!==args.name).reverse().map(r=>
       <details key={r.id} open><summary>{(r.tool_args as {name:string}).name}</summary><pre>{(r.result as {text:string}|null)?.text}</pre></details>)}
    </section>
   </div>
   <section className="panel"><div className="reviewTop"><h2>Audit trace</h2><button disabled={busy} onClick={refresh}>Refresh</button></div>
    <p className="small">Policy {row.policy_version} · Request {row.id.slice(0,8)}</p>
    <ol>{snapshot.events.filter(e=>e.request_id).reverse().map(e=><li key={e.seq} className={e.request_id===row.id?"focusEvent":""}>
      <strong>{e.event}</strong><span>#{e.seq}</span>
      <p>{String(e.details.action||"")} · {String(e.details.outcome||e.details.decision||"")}</p>
      <small>{e.request_id?.slice(0,8)} · {new Date(e.created_at).toLocaleTimeString()} {e.details.reason?" · "+String(e.details.reason):""}</small>
    </li>)}</ol>
    <p className="small">A claim records the start of dispatch. Check the latest request state for the outcome.</p>
   </section>
  </div>
 </div>
}
