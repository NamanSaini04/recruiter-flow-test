"use client";

import { useEffect, useRef, useState } from "react";
import { listManagerInvitations, managerUiAllowed, revokeManagerInvitation } from "./managerApi";
import { managerAttemptStore } from "./managerAttempts";

// Metadata-only controls remain reachable when a captured assessment gate is
// closed and the associated released snapshot can no longer be read.
export function ManagerAccessControl({job,token,disabled,onAuthError,onAccessDenied}) {
  const scope=`${job.client_id}:${job.id}:${job.owner_id}:${token}`;
  const scopeRef=useRef(scope);scopeRef.current=scope;
  const disabledRef=useRef(disabled);disabledRef.current=disabled;
  const seq=useRef(0),locked=useRef(false),controller=useRef(null),attempt=useRef(null),recoveryStore=useRef(null);
  const [enabled,setEnabled]=useState(false),[stateScope,setStateScope]=useState(scope),[version,setVersion]=useState(""),[rows,setRows]=useState(null);
  const [busy,setBusy]=useState(""),[error,setError]=useState(""),[notice,setNotice]=useState(""),[denied,setDenied]=useState(false);
  const [unconfirmed,setUnconfirmed]=useState(null);
  useEffect(()=>{setEnabled(managerUiAllowed(window.location));},[]);
  useEffect(()=>{let cancelled=false;seq.current++;locked.current=false;attempt.current=null;recoveryStore.current=null;setUnconfirmed(null);setStateScope(scope);setVersion("");setRows(null);setBusy("");setError("");setNotice("");setDenied(false);managerAttemptStore({ownerId:job.owner_id,clientId:job.client_id,jobId:job.id}).then(store=>{const pending=store.read();if(cancelled||scopeRef.current!==scope)return;recoveryStore.current=store;setUnconfirmed(pending);if(pending)setVersion(String(pending.version));}).catch(()=>{if(!cancelled)setError("Invitation recovery is unavailable. Access metadata can still be loaded manually.");});return()=>{cancelled=true;seq.current++;controller.current?.abort();};},[scope]);
  useEffect(()=>{if(!disabled)return;seq.current++;controller.current?.abort();locked.current=false;attempt.current=null;setRows(null);setBusy("");setNotice("");},[disabled]);
  async function run(label,action){
    if(!enabled||disabled||denied||!token||locked.current)return;
    locked.current=true;setBusy(label);setError("");setNotice("");const n=++seq.current,abort=new AbortController();controller.current=abort;
    const current=()=>n===seq.current&&scopeRef.current===scope&&!disabledRef.current;let timer;
    try {const timeout=new Promise((_,reject)=>{timer=setTimeout(()=>{abort.abort();const e=new Error("Timed out");e.code="MANAGER_TIMEOUT";reject(e);},15000);});await Promise.race([action(current,abort.signal),timeout]);}
    catch(err){if(!current())return;if(err.code==="MANAGER_TIMEOUT"){seq.current++;locked.current=false;setBusy("");}
      if([401,403,404].includes(err.status)){setRows(null);attempt.current=null;setDenied(true);onAccessDenied?.();if(err.status===401)onAuthError?.(err);setError("Manager access is unavailable. Reload the workspace.");}
      else if(err.status===503){setRows(null);onAccessDenied?.("unavailable");setError("Manager access is disabled or unavailable.");}
      else if(label==="revoke"&&err.status===409){attempt.current=null;setRows(null);setError("Access changed before revocation. Reload access metadata before submitting a new revocation.");}
      else setError(label==="revoke"?"Revocation could not be confirmed. Retry the same request or reload access history.":"Access history could not be loaded. Please retry.");
    }finally{clearTimeout(timer);if(current()){locked.current=false;setBusy("");}if(controller.current===abort)controller.current=null;}
  }
  const parsed=Number(version), valid=/^[1-9]\d*$/.test(version)&&Number.isSafeInteger(parsed)&&parsed<=2147483647;
  async function load(){if(!valid)return;await run("list",async(current,signal)=>{const data=await listManagerInvitations(job.client_id,job.id,job.owner_id,parsed,token,signal);if(current()){setRows(data);const pending=recoveryStore.current?.read()||null;setUnconfirmed(pending);if(pending&&pending.version===parsed&&data.some(x=>x.id===pending.id&&x.state==="revoked")){recoveryStore.current.clear(pending);setUnconfirmed(null);}if(attempt.current&&data.some(x=>x.id===attempt.current.row.id&&x.state==="revoked")){attempt.current=null;setNotice("This invitation/access grant was revoked.");}}});}
  async function revoke(row){if(!globalThis.crypto?.randomUUID){setError("This browser cannot safely revoke access.");return;}
    if(!attempt.current)attempt.current={row,requestId:globalThis.crypto.randomUUID()};const saved=attempt.current;if(saved.row.id!==row.id){setError("Resolve the previous revocation first.");return;}
    await run("revoke",async(current,signal)=>{const result=await revokeManagerInvitation(job.client_id,job.id,job.owner_id,parsed,saved.row,saved.requestId,token,signal);if(current()){attempt.current=null;setRows(old=>old?.map(x=>x.id===result.id?result:x));const pending=recoveryStore.current?.read()||null;if(pending&&pending.id===result.id&&pending.version===parsed){recoveryStore.current.clear(pending);setUnconfirmed(null);}setNotice("This invitation/access grant was revoked.");}});
  }
  if(!enabled)return null;
  if(disabled||stateScope!==scope)return <section aria-label="Manager access controls"><h4>Manager access controls</h4><p role="status">Manager controls are unavailable.</p></section>;
  return <section aria-label="Manager access controls" style={{marginTop:24}}><h4>Fictional local manager access controls</h4>
    <p>List access metadata or revoke by released version, even when a captured assessment is unavailable. No candidate evidence is shown here.</p>
    {unconfirmed&&<p role="alert">Invitation {unconfirmed.id} for version {unconfirmed.version} is unconfirmed and its code cannot be recovered. Load access metadata and revoke it if present. If absent, the request may still create a pending invitation later; check again and revoke it.</p>}
    <label>Released version <input inputMode="numeric" value={version} maxLength={10} disabled={Boolean(busy)||denied||Boolean(attempt.current)} onChange={e=>{setVersion(e.target.value);setRows(null);}} /></label>{" "}
    <button type="button" disabled={Boolean(busy)||denied||!valid} onClick={load}>Load manager access metadata</button>
    {busy&&<p role="status">Working…</p>}{error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
    {rows&&<>{rows.length===0?<p>No manager access assigned for this version.</p>:<ul>{rows.map(row=><li key={row.id}>Invitation {row.id}; Manager {row.manager_id}; {row.state}; revision {row.revision}. {row.state!=="revoked"&&<button type="button" disabled={Boolean(busy)||denied||Boolean(attempt.current&&attempt.current.row.id!==row.id)} onClick={()=>revoke(row)}>{attempt.current&&attempt.current.row.id===row.id?"Retry same revocation":"Revoke manager access"}</button>}</li>)}</ul>}</>}
  </section>;
}
