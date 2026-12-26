"use client";

import { useEffect, useRef, useState } from "react";
import { request } from "./api";
import { downloadManagerRelease, feedbackInput, getManagerGrant, listGrantFeedback, listManagerGrants, managerUiAllowed, redeemManagerInvitation, submitManagerFeedback, validManagerCode } from "./managerApi";
import { ShortlistCapturedItem } from "./ShortlistCapturedItem";

const same = (a,b) => typeof a === "string" && typeof b === "string" && a.toLowerCase() === b.toLowerCase();
const key = item => `${item.kind}:${item.id.toLowerCase()}`;

export function ManagerWorkspace() {
  const token = useRef(null), pending = useRef(null), seq = useRef(0), lock = useRef(false), controller = useRef(null);
  const [enabled,setEnabled] = useState(false), [signedIn,setSignedIn] = useState(false);
  const [email,setEmail] = useState(""), [password,setPassword] = useState(""), [code,setCode] = useState("");
  const [grants,setGrants] = useState(null), [selected,setSelected] = useState(null), [data,setData] = useState(null), [history,setHistory] = useState(null);
  const [chosen,setChosen] = useState([]), [candidate,setCandidate] = useState(""), [fields,setFields] = useState({strengths:"",concerns:"",questions:""});
  const [busy,setBusy] = useState(""), [error,setError] = useState(""), [notice,setNotice] = useState(""), [uncertain,setUncertain] = useState(false), [needsRefresh,setNeedsRefresh] = useState(false);
  function clearEvidence() {setGrants(null);setSelected(null);setData(null);setHistory(null);setChosen([]);setCandidate("");setFields({strengths:"",concerns:"",questions:""});pending.current=null;setUncertain(false);setNeedsRefresh(false);setCode("");}
  function clearSession() {token.current=null;setSignedIn(false);setPassword("");clearEvidence();}
  useEffect(()=>{setEnabled(managerUiAllowed(window.location));return()=>{seq.current++;controller.current?.abort();token.current=null;pending.current=null;};},[]);

  async function run(label, action) {
    if (!enabled || lock.current) return;
    lock.current=true;setBusy(label);setError("");setNotice("");const n=++seq.current, abort=new AbortController();controller.current=abort;
    const current=()=>n===seq.current;
    let timer;
    try {
      const timeout=new Promise((_,reject)=>{timer=setTimeout(()=>{abort.abort();const e=new Error("Timed out");e.code="MANAGER_TIMEOUT";reject(e);},15000);});
      await Promise.race([action(current,abort.signal),timeout]);
    } catch(err) {
      if(!current())return;
      if(err.code==="MANAGER_TIMEOUT"){seq.current++;lock.current=false;setBusy("");}
      if([401,403,404,503].includes(err.status)) {clearSession();setError(err.status===503?"Manager access is disabled or unavailable.":"Manager access is unavailable. Sign in again if appropriate.");}
      else if(label==="feedback") {
        if ([409,422].includes(err.status)) {pending.current=null;setUncertain(false);setNeedsRefresh(true);setError("Feedback was not confirmed. Reload feedback before editing or submitting again.");}
        else {setUncertain(true);setError("Feedback could not be confirmed. Retry the same request or reload the assigned release before starting again.");}
      } else if(label==="redeem") {setCode("");setGrants(null);setError("Invitation redemption could not be confirmed. Load assigned releases before trying again.");}
      else {if(label==="grant"||label==="feedback-list"){setData(null);setHistory(null);setChosen([]);setCandidate("");}setError(label==="login"?"Sign in could not be confirmed.":"The manager request could not be completed. Please retry.");}
    } finally {clearTimeout(timer);if(current()){lock.current=false;setBusy("");}if(controller.current===abort)controller.current=null;}
  }
  async function signIn(event) {
    event.preventDefault(); if(!enabled||!email.trim()||!password)return;
    const credential=password;setPassword("");
    await run("login",async(current,signal)=>{const result=await request("/session",{signal,body:{email:email.trim(),password:credential}});
      if(!result || typeof result.access_token!=="string" || !result.access_token || result.access_token.length>12000)throw new Error("Invalid session.");
      if(current()){token.current=result.access_token;clearEvidence();setSignedIn(true);setNotice("Signed in to the fictional local manager workspace.");}});
  }
  async function signOut() {
    const old=token.current, n=++seq.current;controller.current?.abort();controller.current=null;lock.current=false;setBusy("");clearSession();setError("");setNotice("Signed out locally. Server sign-out could not be confirmed.");
    if(!old)return;
    const abort=new AbortController(), timer=setTimeout(()=>abort.abort(),15000);
    try {await request("/logout",{token:old,body:{},signal:abort.signal});if(n===seq.current)setNotice("Signed out.");} catch { /* retain the explicit unconfirmed message */ } finally {clearTimeout(timer);}
  }
  async function redeem() {
    if(!token.current||!validManagerCode(code))return;const proof=code;setCode("");
    await run("redeem",async(current,signal)=>{const result=await redeemManagerInvitation(proof,token.current,signal);if(result.state!=="active")throw new Error("Invitation not active.");if(current()){setGrants(null);setNotice("Invitation redeemed. Load your assigned releases.");}});
  }
  async function loadGrants(){if(!token.current)return;setData(null);setHistory(null);setSelected(null);setChosen([]);setCandidate("");pending.current=null;setUncertain(false);setNeedsRefresh(false);await run("grants",async(current,signal)=>{const rows=await listManagerGrants(token.current,signal);if(current())setGrants(rows);});}
  async function openGrant(access){if(!token.current||access.state!=="active")return;setData(null);setHistory(null);setSelected(null);setChosen([]);setCandidate("");pending.current=null;setUncertain(false);setNeedsRefresh(false);await run("grant",async(current,signal)=>{
    const result=await getManagerGrant(access.id,token.current,signal);
    if(!same(result.access.manager_id,access.manager_id)||!same(result.access.owner_id,access.owner_id)||!same(result.access.client_id,access.client_id)||!same(result.access.job_id,access.job_id)||result.access.version!==access.version)throw new Error("Invalid grant scope.");
    const rows=await listGrantFeedback(result.access,token.current,signal);
    if(rows.some(row=>!result.release.items.some(item=>item.kind===row.candidate_kind&&same(item.id,row.candidate_id))))throw new Error("Invalid feedback candidate.");
    if(current()){setSelected(result.access);setData(result.release);setHistory(rows);setChosen([]);setCandidate("");setFields({strengths:"",concerns:"",questions:""});pending.current=null;setUncertain(false);setNeedsRefresh(false);}
  });}
  async function reloadFeedback(){if(!selected||!data||!token.current)return;await run("feedback-list",async(current,signal)=>{
    const rows=await listGrantFeedback(selected,token.current,signal);
    if(rows.some(row=>!data.items.some(item=>item.kind===row.candidate_kind&&same(item.id,row.candidate_id))))throw new Error("Invalid feedback candidate.");
    if(current()){setHistory(rows);pending.current=null;setUncertain(false);setNeedsRefresh(false);setNotice("Feedback history reloaded.");}
  });}
  async function submit(event){event.preventDefault();if(!data||!selected||!token.current||needsRefresh)return;
    const item=data.items.find(value=>key(value)===candidate);if(!item)return;
    if(!pending.current){if(!globalThis.crypto?.randomUUID){setError("This browser cannot safely submit feedback.");return;}
      const previous=(history||[]).filter(row=>row.candidate_kind===item.kind&&same(row.candidate_id,item.id));
      const expected=previous.reduce((max,row)=>Math.max(max,row.revision),0);
      try {pending.current=feedbackInput({request_id:globalThis.crypto.randomUUID(),expected_revision:expected,candidate_kind:item.kind,candidate_id:item.id,...fields});}
      catch(err){setError(err.message);return;}}
    const attempt=pending.current;
    await run("feedback",async(current,signal)=>{const saved=await submitManagerFeedback(selected,attempt,token.current,signal);if(current()){setHistory(old=>[...(old||[]).filter(x=>!same(x.request_id,saved.request_id)),saved]);pending.current=null;setUncertain(false);setFields({strengths:"",concerns:"",questions:""});setNotice("Feedback saved as a separate version. The released snapshot is unchanged.");}});
  }
  function toggle(item){const k=key(item);setChosen(old=>old.includes(k)?old.filter(x=>x!==k):old.length<4?[...old,k]:old);}
  async function download(format) {
    if(!selected||!data||!token.current)return;
    const access=selected, version=data.version;
    await run("export",async(current,signal)=>{
      const blob=await downloadManagerRelease(access,format,token.current,signal);
      if(!current())return;
      const url=URL.createObjectURL(blob), link=document.createElement("a");
      try {link.href=url;link.download=`shortlist-v${version}.${format}`;document.body.appendChild(link);link.click();}
      finally {link.remove();window.setTimeout(()=>URL.revokeObjectURL(url),1000);}
    });
  }
  if(!enabled)return <main style={{maxWidth:900,margin:"48px auto",padding:"0 24px"}}><h1>Manager workspace</h1><p role="status">Fictional local manager access is disabled or unavailable.</p></main>;
  return <main style={{maxWidth:1100,margin:"48px auto",padding:"0 24px"}}><meta name="referrer" content="no-referrer" /><h1>Fictional local manager workspace</h1>
    <p>Isolated development only. No email invitation or external sharing is configured. Human recruiters and hiring managers make all decisions.</p>
    {!signedIn ? <form onSubmit={signIn}><label>Fictional local email <input type="email" value={email} autoComplete="username" maxLength={320} disabled={Boolean(busy)} onChange={e=>setEmail(e.target.value)} required /></label>{" "}<label>Password <input type="password" value={password} autoComplete="current-password" disabled={Boolean(busy)} onChange={e=>setPassword(e.target.value)} required /></label>{" "}<button type="submit" disabled={Boolean(busy)}>{busy==="login"?"Signing in…":"Sign in"}</button></form> : <>
      <button type="button" onClick={signOut}>Sign out</button>
      <section aria-label="Manager invitations"><h2>Redeem a local invitation</h2><label>Invitation code <input value={code} autoComplete="off" spellCheck={false} maxLength={80} disabled={Boolean(busy)} onChange={e=>setCode(e.target.value.trim())} /></label>{" "}<button type="button" disabled={Boolean(busy)||!validManagerCode(code)} onClick={redeem}>Redeem invitation</button><p>The code stays in this page's memory; it is not sent through email or stored in the browser.</p></section>
      <button type="button" disabled={Boolean(busy)} onClick={loadGrants}>Load assigned releases</button>
      {grants && <section><h2>Assigned released shortlists</h2>{grants.length===0?<p>No assigned releases are available.</p>:<ul>{grants.map(access=><li key={access.id}>Version {access.version}; job {access.job_id}; {access.state}. {access.state==="active"&&<button type="button" disabled={Boolean(busy)} onClick={()=>openGrant(access)}>Open assigned release</button>}</li>)}</ul>}</section>}
      {data&&selected&&<section aria-label="Assigned release"><h2>Assigned shortlist version {data.version}</h2><p>Released {new Date(data.released_at).toLocaleString()} by recruiter {data.released_by}. This stored snapshot does not change when live candidate records change.</p><p>Shortlist note: {data.note || "None"}</p><p>Original AI scores, recruiter adjustments, interview evaluations and psychometric results are separate and advisory.</p>
        <p>Separately attributed interviewer scorecards are not included in this release or its PDF and Excel exports.</p>
        <button type="button" disabled={Boolean(busy)} onClick={()=>download("pdf")}>Download assigned version as PDF</button>{" "}<button type="button" disabled={Boolean(busy)} onClick={()=>download("xlsx")}>Download assigned version as Excel</button>
        {data.items.length===0?<p>No candidates are present in this release.</p>:<ul>{data.items.map(item=><li key={key(item)}><label><input type="checkbox" checked={chosen.includes(key(item))} disabled={Boolean(busy)||(!chosen.includes(key(item))&&chosen.length>=4)} onChange={()=>toggle(item)} /> {item.kind.toUpperCase()}: {item.label}{item.kind==="hunt"?" (unverified profile title)":""}</label><details><summary>View captured evidence for {item.label}</summary><ShortlistCapturedItem item={item} /></details></li>)}</ul>}
        <p>Select two to four candidates to compare. Matching competency names or scales do not imply equivalent criteria.</p>
        {chosen.length>=2&&<div style={{overflowX:"auto"}}><table><caption>Comparison of captured release evidence</caption><thead><tr>{chosen.map(k=>{const item=data.items.find(x=>key(x)===k);return <th scope="col" key={k}>{item.label}</th>;})}</tr></thead><tbody><tr>{chosen.map(k=>{const item=data.items.find(x=>key(x)===k);return <td key={k}><ShortlistCapturedItem item={item} /></td>;})}</tr></tbody></table></div>}
        <section aria-label="Manager feedback"><h3>Structured feedback</h3><p>Feedback is separate from the released snapshot and does not change candidate status or scores.</p><button type="button" disabled={Boolean(busy)} onClick={reloadFeedback}>Reload feedback history</button>
          {history&&<>{history.length===0?<p>No feedback submitted.</p>:<ul>{history.map(row=><li key={row.request_id}>{row.candidate_kind.toUpperCase()} {row.candidate_id}, revision {row.revision}, {new Date(row.created_at).toLocaleString()}: <span style={{whiteSpace:"pre-wrap"}}>Strengths: {row.strengths || "Not provided"}; Concerns: {row.concerns || "Not provided"}; Questions: {row.questions || "Not provided"}</span></li>)}</ul>}</>}
          <form onSubmit={submit}><label>Candidate <select value={candidate} disabled={Boolean(busy)||uncertain} onChange={e=>setCandidate(e.target.value)} required><option value="">Select candidate</option>{data.items.map(item=><option key={key(item)} value={key(item)}>{item.kind.toUpperCase()}: {item.label}</option>)}</select></label>
            {["strengths","concerns","questions"].map(name=><label key={name} style={{display:"block",marginTop:8}}>{name[0].toUpperCase()+name.slice(1)} <textarea maxLength={2000} value={fields[name]} disabled={Boolean(busy)||uncertain} onChange={e=>setFields(old=>({...old,[name]:e.target.value}))} /></label>)}
            <button type="submit" disabled={Boolean(busy)||needsRefresh||!candidate}>{busy==="feedback"?"Saving…":uncertain?"Retry same feedback":"Submit feedback"}</button></form>
        </section>
      </section>}
    </>}
    {busy&&<p role="status">{busy==="login"?"Signing in…":"Loading…"}</p>}{error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
  </main>;
}
