"use client";

import { useEffect, useRef, useState } from "react";
import { createManagerInvitation, listManagerInvitations, listOwnerManagerFeedback, listManagerHistory, managerUiAllowed, revokeManagerInvitation } from "./managerApi";
import { managerAttemptStore } from "./managerAttempts";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const equalId = (a,b) => typeof a === "string" && typeof b === "string" && a.toLowerCase() === b.toLowerCase();

// Invitation codes are shown once and held in memory only. This panel never
// sends email or invites an external user; only fictional local accounts are
// supported by the separate server and database development gates.
export function ManagerAssignments({job, token, snapshot, disabled, onAuthError, onAccessDenied}) {
  const scope = `${job.client_id}:${job.id}:${job.owner_id}:${snapshot?.release_id || ""}:${token}`;
  const scopeRef = useRef(scope); scopeRef.current = scope;
  const disabledRef = useRef(disabled); disabledRef.current = disabled;
  const seq = useRef(0), locked = useRef(false), controller = useRef(null), revokeAttempt = useRef(null), recoveryStore = useRef(null);
  const [enabled,setEnabled] = useState(false), [stateScope,setStateScope] = useState(scope);
  const [manager,setManager] = useState(""), [code,setCode] = useState(""), [unconfirmed,setUnconfirmed] = useState("");
  const [access,setAccess] = useState(null), [feedback,setFeedback] = useState(null), [history,setHistory] = useState(null);
  const [busy,setBusy] = useState(""), [error,setError] = useState(""), [notice,setNotice] = useState(""), [denied,setDenied] = useState(false);
  const [recoveryReady,setRecoveryReady]=useState(false),[unconfirmedVersion,setUnconfirmedVersion]=useState(null);
  useEffect(() => { setEnabled(managerUiAllowed(window.location)); }, []);
  useEffect(() => {
    let cancelled=false; seq.current++; locked.current=false; revokeAttempt.current=null; recoveryStore.current=null; setRecoveryReady(false); setStateScope(scope);
    setManager(""); setCode(""); setUnconfirmed(""); setAccess(null); setFeedback(null); setHistory(null);
    setBusy(""); setError(""); setNotice(""); setDenied(false);
    managerAttemptStore({ownerId:job.owner_id,clientId:job.client_id,jobId:job.id}).then(store=>{const existing=store.read();if(cancelled||scopeRef.current!==scope)return;recoveryStore.current=store;setUnconfirmed(existing?.id||"");setUnconfirmedVersion(existing?.version||null);setRecoveryReady(true);}).catch(()=>{if(!cancelled)setError("Invitation recovery is unavailable. Enable session storage and reload before issuing an invitation.");});
    return () => {cancelled=true;seq.current++; controller.current?.abort(); controller.current=null;};
  },[scope]);
  useEffect(() => { if (!disabled) return; seq.current++; controller.current?.abort(); locked.current=false; revokeAttempt.current=null;
    setCode(""); setAccess(null); setFeedback(null); setHistory(null); setBusy(""); setNotice(""); },[disabled]);

  async function run(label, action) {
    if (!enabled || disabled || denied || !token || !snapshot || locked.current) return;
    locked.current=true; setBusy(label); setError(""); setNotice("");
    const n=++seq.current, abort=new AbortController(); controller.current=abort;
    const current=()=>n===seq.current && scopeRef.current===scope && !disabledRef.current;
    let timer;
    try {
      const timeout=new Promise((_,reject)=>{timer=setTimeout(()=>{abort.abort();const e=new Error("Timed out");e.code="MANAGER_TIMEOUT";reject(e);},15000);});
      await Promise.race([action(current,abort.signal),timeout]);
    } catch (err) {
      if (!current()) return;
      if(err.code==="MANAGER_TIMEOUT"){seq.current++;locked.current=false;setBusy("");}
      setCode(""); setFeedback(null); setHistory(null);
      if ([401,403,404].includes(err.status)) {setAccess(null);setDenied(true);setUnconfirmed("");revokeAttempt.current=null;onAccessDenied?.();if(err.status===401)onAuthError?.(err);setError("Manager access is unavailable. Reload the workspace.");}
      else if (err.status===503) {setAccess(null);onAccessDenied?.("unavailable");setError("Manager access is disabled or unavailable.");}
      else if(label==="revoke" && err.status===409) {revokeAttempt.current=null;setAccess(null);setError("Access changed before revocation. Reload access history before submitting a new revocation.");}
      else if(label==="invite" && err.status===409) setError("An invitation or access grant may already exist. Load access history and resolve it before trying again.");
      else setError(label==="invite" ? "The invitation could not be confirmed. Inspect its ID in access history before creating another." : label==="revoke" ? "The revocation could not be confirmed. Retry the same request or refresh access history." : "The manager request could not be completed. Please retry.");
    } finally { clearTimeout(timer); if (current()) {locked.current=false;setBusy("");} if(controller.current===abort)controller.current=null; }
  }
  async function create() {
    if (!UUID.test(manager) || unconfirmed || !recoveryReady || !recoveryStore.current) {setError("Enter a fictional local manager's Auth user ID and resolve any unconfirmed invitation.");return;}
    let attempt;try{attempt=recoveryStore.current.reserve(snapshot.version);}catch{setRecoveryReady(false);setError("Invitation recovery is unavailable. Reload before issuing an invitation.");return;}
    const inviteId=attempt.id; setUnconfirmed(inviteId); setUnconfirmedVersion(attempt.version);setCode("");
    await run("invite",async(current,signal)=>{
      const data=await createManagerInvitation(job.client_id,job.id,job.owner_id,snapshot.version,manager,inviteId,token,signal);
      if(current()){recoveryStore.current.clear(attempt);setCode(data.code);setUnconfirmed("");setUnconfirmedVersion(null);setAccess(null);setNotice("Invitation prepared for this exact released version. The local-only code is shown once.");}
    });
  }
  async function loadAccess() {
    await run("access",async(current,signal)=>{
      const rows=await listManagerInvitations(job.client_id,job.id,job.owner_id,snapshot.version,token,signal);
      if(current()){setAccess(rows);setCode("");if(unconfirmed && rows.some(row=>equalId(row.id,unconfirmed) && row.state==="revoked")){recoveryStore.current.clear({id:unconfirmed,version:unconfirmedVersion});setUnconfirmed("");setUnconfirmedVersion(null);}
        if(revokeAttempt.current && rows.some(row=>equalId(row.id,revokeAttempt.current.id) && row.state==="revoked")){revokeAttempt.current=null;setNotice("This invitation/access grant was revoked.");}}
    });
  }
  async function revoke(row) {
    if (!globalThis.crypto?.randomUUID) {setError("This browser cannot safely revoke access.");return;}
    if (!revokeAttempt.current) revokeAttempt.current={id:row.id,requestId:globalThis.crypto.randomUUID(),row};
    const attempt=revokeAttempt.current;
    if (!equalId(attempt.id,row.id)) {setError("Resolve the previous revocation first.");return;}
    await run("revoke",async(current,signal)=>{
      const result=await revokeManagerInvitation(job.client_id,job.id,job.owner_id,snapshot.version,attempt.row,attempt.requestId,token,signal);
      if(current()){revokeAttempt.current=null;setAccess(old=>old?.map(item=>equalId(item.id,result.id)?result:item));if(equalId(unconfirmed,result.id)){recoveryStore.current.clear({id:unconfirmed,version:unconfirmedVersion});setUnconfirmed("");setUnconfirmedVersion(null);}setNotice("This invitation/access grant was revoked.");}
    });
  }
  async function loadFeedback() {
    await run("feedback",async(current,signal)=>{
      const [rows, grants]=await Promise.all([
        listOwnerManagerFeedback(job.client_id,job.id,snapshot.version,token,signal),
        listManagerInvitations(job.client_id,job.id,job.owner_id,snapshot.version,token,signal),
      ]);
      for (const row of rows) {
        const invitation=grants.find(item=>equalId(item.id,row.invitation_id));
        const candidate=snapshot.items.find(item=>item.kind===row.candidate_kind && equalId(item.id,row.candidate_id));
        if (!invitation || !equalId(invitation.manager_id,row.actor_id) || !candidate) throw new Error("Invalid feedback scope.");
      }
      if(current())setFeedback(rows);
    });
  }
  async function loadHistory(){await run("history",async(current,signal)=>{const rows=await listManagerHistory(job.client_id,job.id,snapshot.version,token,signal);if(current())setHistory(rows);});}

  if (!snapshot) return null;
  if (!enabled) return <section aria-label="Manager assignments"><h4>Manager assignments</h4><p>Isolated-development manager access is disabled.</p></section>;
  if (disabled || stateScope!==scope) return <section aria-label="Manager assignments"><h4>Manager assignments</h4><p role="status">Manager controls are unavailable.</p></section>;
  const inactive=disabled||denied||Boolean(busy)||!token;
  return <section aria-label="Manager assignments" style={{marginTop:24}}>
    <h4>Fictional local manager assignments — version {snapshot.version}</h4>
    <p>Use a pre-existing fictional local Auth account only. No email, invitation delivery or external sharing is configured. Access covers this released version only; the manager does not make an automated hiring decision.</p>
    <p><a href="/manager" target="_blank" rel="noopener noreferrer">Open local manager workspace</a></p>
    <label>Fictional manager Auth user ID <input value={manager} maxLength={36} disabled={inactive||Boolean(unconfirmed)||Boolean(revokeAttempt.current)} onChange={event=>setManager(event.target.value.trim())} /></label>{" "}
    <button type="button" disabled={inactive||!recoveryReady||Boolean(unconfirmed)||Boolean(revokeAttempt.current)||!UUID.test(manager)} onClick={create}>Prepare local invitation</button>{" "}
    <button type="button" disabled={inactive} onClick={loadAccess}>Load access history</button>{" "}
    <button type="button" disabled={inactive} onClick={loadFeedback}>Load manager feedback</button>{" "}
    <button type="button" disabled={inactive} onClick={loadHistory}>Load manager audit history</button>
    {unconfirmed && <div role="alert"><p>Invitation {unconfirmed} for version {unconfirmedVersion} is unconfirmed. Its code cannot be recovered. Load access history or use the metadata-only controls to revoke it before preparing another. If it is not listed yet, the old request may still create an unusable pending invitation; check history later and revoke it.</p><button type="button" disabled={inactive} onClick={()=>{try{recoveryStore.current.clear({id:unconfirmed,version:unconfirmedVersion});setUnconfirmed("");setUnconfirmedVersion(null);setNotice("You may prepare a new invitation. The earlier request may still create a pending invitation; check history and revoke it if it appears.");}catch{setRecoveryReady(false);setError("Invitation recovery is unavailable. Reload and inspect access metadata.");}}}>Acknowledge and allow a new invitation</button></div>}
    {code && <div><label>Fictional local invitation code (shown once) <input aria-label="Fictional local invitation code (shown once)" value={code} readOnly /></label><p>The code is held only in this panel's memory. Do not send it outside the isolated test environment.</p></div>}
    {busy && <p role="status">Working…</p>}{error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
    {access && <div><h5>Access for this release</h5>{access.length===0?<p>No manager access assigned.</p>:<ul>{access.map(item=><li key={item.id}>Invitation {item.id}; Manager {item.manager_id}: {item.state}, revision {item.revision}; invitation expires {new Date(item.expires_at).toLocaleString()} (pending redemption only).{" "}{item.state!=="revoked" && <button type="button" disabled={disabled||denied||Boolean(busy)||Boolean(revokeAttempt.current && !equalId(revokeAttempt.current.id,item.id))} onClick={()=>revoke(item)}>{revokeAttempt.current && equalId(revokeAttempt.current.id,item.id)?"Retry same revocation":"Revoke access"}</button>}</li>)}</ul>}</div>}
    {feedback && <div><h5>Manager feedback</h5>{feedback.length===0?<p>No feedback submitted.</p>:feedback.map(item=><section key={`${item.invitation_id}:${item.candidate_kind}:${item.candidate_id}:${item.revision}`}><p>{item.candidate_kind.toUpperCase()} {item.candidate_id}; manager {item.actor_id}; feedback revision {item.revision} at {new Date(item.created_at).toLocaleString()}.</p><p style={{whiteSpace:"pre-wrap"}}>Strengths: {item.strengths || "Not provided"}</p><p style={{whiteSpace:"pre-wrap"}}>Concerns: {item.concerns || "Not provided"}</p><p style={{whiteSpace:"pre-wrap"}}>Questions: {item.questions || "Not provided"}</p></section>)}</div>}
    {history && <div><h5>Manager audit history</h5>{history.length===0?<p>No manager events recorded.</p>:<ul>{history.map(event=><li key={event.id}>{event.action}; actor {event.actor_id}; {new Date(event.created_at).toLocaleString()}{event.candidate_id?`; candidate ${event.candidate_id}`:""}{event.revision===null?"":`; revision ${event.revision}`}</li>)}</ul>}</div>}
  </section>;
}
