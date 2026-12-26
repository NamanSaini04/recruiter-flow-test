"use client";

import { useEffect, useRef, useState } from "react";
import { listManagerOffboarding, managerUiAllowed, revokeManagerOffboarding } from "./managerApi";

// This recovery surface never receives manager identity, candidate data or a
// snapshot. Database authorization remains the source of truth.
export function ManagerOffboarding({job, token, disabled, onAuthError}) {
  const scope=`${job.client_id}:${job.id}:${job.owner_id}:${token}`;
  const disabledRef=useRef(disabled);
  const scopeRef=useRef({value:scope});
  if(scopeRef.current.value!==scope || (disabled && !disabledRef.current))scopeRef.current={value:scope};
  disabledRef.current=disabled;
  const scopeIdentity=scopeRef.current;
  const seq=useRef(0), lock=useRef(false), controller=useRef(null), attempt=useRef(null);
  const [enabled,setEnabled]=useState(false), [view,setView]=useState({scope:scopeIdentity,version:"",page:null,error:"",notice:"",busy:""});
  useEffect(()=>{setEnabled(process.env.NEXT_PUBLIC_MANAGER_OFFBOARDING_DEV_ENABLED==="true" && managerUiAllowed(window.location));},[]);
  useEffect(()=>{seq.current++;controller.current?.abort();lock.current=false;attempt.current=null;setView({scope:scopeIdentity,version:"",page:null,error:"",notice:"",busy:""});return()=>{seq.current++;controller.current?.abort();};},[scopeIdentity]);
  useEffect(()=>{if(disabled){seq.current++;controller.current?.abort();lock.current=false;attempt.current=null;setView({scope:scopeIdentity,version:"",page:null,error:"",notice:"",busy:""});}},[disabled,scopeIdentity]);
  const shown=view.scope===scopeIdentity?view:{scope:scopeIdentity,version:"",page:null,error:"",notice:"",busy:""};
  const valid=/^[1-9]\d*$/.test(shown.version) && Number(shown.version)<=2147483647;
  async function run(label,action){
    if(!enabled||disabled||!token||lock.current)return;
    lock.current=true;const n=++seq.current, abort=new AbortController();controller.current=abort;
    const current=()=>n===seq.current&&scopeRef.current===scopeIdentity&&!disabledRef.current;
    setView(old=>({...old,busy:label,error:"",notice:""}));let timer;
    try {await Promise.race([action(current,abort.signal),new Promise((_,reject)=>{timer=setTimeout(()=>{abort.abort();const error=new Error("Timeout");error.code="OFFBOARDING_TIMEOUT";reject(error);},15000);})]);}
    catch(err){if(!current())return;
      if(err.code==="OFFBOARDING_TIMEOUT"){seq.current++;lock.current=false;setView(old=>({...old,busy:"",error:label==="revoke"?"Revocation could not be confirmed. Retry the same request or reload metadata.":"Offboarding metadata is unavailable. Retry when available."}));return;}
      if([401,403,404].includes(err.status)){attempt.current=null;setView(old=>({...old,page:null,error:"Offboarding access is unavailable."}));if(err.status===401)onAuthError?.(err);}
      else if(label==="revoke"&&err.status===409){attempt.current=null;setView(old=>({...old,page:null,error:"Access changed. Reload metadata before revoking."}));}
      else if(err.status===503){setView(old=>({...old,page:null,error:label==="revoke"?"Revocation could not be confirmed. Retry the same request or reload metadata.":"Offboarding metadata is unavailable. Retry when available."}));}
      else setView(old=>({...old,error:label==="revoke"?"Revocation could not be confirmed. Retry the same request or reload metadata.":"Offboarding metadata is unavailable. Retry when available."}));
    } finally {clearTimeout(timer);if(current()){lock.current=false;setView(old=>({...old,busy:""}));}if(controller.current===abort)controller.current=null;}
  }
  async function load(offset=0){if(!valid)return;const version=Number(shown.version);await run("list",async(current,signal)=>{const page=await listManagerOffboarding(job.client_id,job.id,version,offset,token,signal);if(current()){if(attempt.current&&page.items.some(row=>row.id===attempt.current.row.id&&row.state==="revoked"))attempt.current=null;setView(old=>({...old,page:{...page,offset},notice:""}));}});}
  async function revoke(row){if(!globalThis.crypto?.randomUUID){setView(old=>({...old,error:"This browser cannot safely revoke access."}));return;}
    if(!attempt.current)attempt.current={row,requestId:globalThis.crypto.randomUUID()};const pending=attempt.current;
    if(pending.row.id!==row.id){setView(old=>({...old,error:"Resolve the previous revocation first."}));return;}
    await run("revoke",async(current,signal)=>{const result=await revokeManagerOffboarding(job.client_id,job.id,pending.row,pending.requestId,token,signal);if(current()){attempt.current=null;setView(old=>({...old,page:old.page?{...old.page,items:old.page.items.map(item=>item.id===result.id?result:item)}:null,notice:"Manager access revoked."}));}});
  }
  if(!enabled)return null;
  if(disabled||view.scope!==scopeIdentity)return <section aria-label="Manager offboarding recovery"><h4>Manager offboarding recovery</h4><p role="status">Unavailable.</p></section>;
  return <section aria-label="Manager offboarding recovery"><h4>Fictional local manager offboarding recovery</h4>
    <p>For a current job owner after the manager role cutover. This lists only opaque invitation IDs, states and revisions; identify the intended invitation before revoking. Candidate evidence and manager identities are not shown.</p>
    <p>After an uncertain request, retry the same request or reload metadata. A request still in flight may finish later; check again. Closing this page or changing the workspace context loses its retry ID.</p>
    <label>Offboarding release version <input inputMode="numeric" maxLength={10} value={shown.version} disabled={Boolean(shown.busy)||Boolean(attempt.current)} onChange={e=>setView(old=>({...old,version:e.target.value,page:null,error:"",notice:""}))} /></label>{" "}
    <button type="button" disabled={Boolean(shown.busy)||!valid} onClick={()=>load(0)}>Load offboarding metadata</button>
    {shown.busy&&<p role="status">Working…</p>}{shown.error&&<p role="alert">{shown.error}</p>}{shown.notice&&<p role="status">{shown.notice}</p>}
    {attempt.current&&(!shown.page||!shown.page.items.some(row=>row.id===attempt.current.row.id&&row.state!=="revoked"))&&<button type="button" disabled={Boolean(shown.busy)} onClick={()=>revoke(attempt.current.row)}>Retry same offboarding revocation</button>}
    {shown.page&&<>{shown.page.items.length===0?<p>No access records on this page.</p>:<ul>{shown.page.items.map(row=><li key={row.id}>Invitation {row.id}; {row.state}; revision {row.revision}. {row.state!=="revoked"&&<button type="button" disabled={Boolean(shown.busy)||Boolean(attempt.current&&attempt.current.row.id!==row.id)} onClick={()=>revoke(row)}>{attempt.current?.row.id===row.id?"Retry same offboarding revocation":"Revoke opaque manager access"}</button>}</li>)}</ul>}
      <button type="button" disabled={Boolean(shown.busy)||shown.page.offset===0||Boolean(attempt.current)} onClick={()=>load(Math.max(0,shown.page.offset-50))}>Previous offboarding records</button>{" "}<button type="button" disabled={Boolean(shown.busy)||!shown.page.has_more||Boolean(attempt.current)} onClick={()=>load(shown.page.offset+50)}>More offboarding records</button></>}
  </section>;
}
