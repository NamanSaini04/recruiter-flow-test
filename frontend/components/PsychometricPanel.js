"use client";

import { useEffect, useRef, useState } from "react";
import { getJobApplications, listHunt } from "./api";
import { listPsychometricTemplates, savePsychometricTemplate, createPsychometricAssignment, listPsychometricAssignments, rotatePsychometricCapability, revokePsychometricAssignment } from "./psychometricApi";
import { PsychometricCandidateResults } from "./PsychometricResults";

export function PsychometricPanel({job, token, disabled, onAuthError, onAccessDenied, accessEpoch}) {
  const scope = `${job.client_id}:${job.id}:${job.owner_id}:${token}`;
  const scopeRef = useRef(scope); scopeRef.current = scope;
  const latestEpoch = useRef(accessEpoch); latestEpoch.current = accessEpoch;
  const seq = useRef(0), lock = useRef(false), controller = useRef(null);
  const [stateScope,setStateScope] = useState(scope), [visibleEpoch,setVisibleEpoch] = useState(accessEpoch);
  const [templates,setTemplates]=useState(null), [templateId,setTemplateId]=useState(""), [label,setLabel]=useState(""), [kind,setKind]=useState("integrated"), [layer,setLayer]=useState("foundation");
  const [page,setPage]=useState(null), [candidate,setCandidate]=useState(null), [source,setSource]=useState("apply"), [assignments,setAssignments]=useState(null);
  const [link,setLink]=useState(""), [busy,setBusy]=useState(""), [error,setError]=useState(""), [notice,setNotice]=useState(""), [denied,setDenied]=useState(false), [unconfirmed,setUnconfirmed]=useState("");
  const selectedTemplate=templates?.find(t=>t.id===templateId);
  const sameFrozen=(a,b)=>["id","candidate_kind","candidate_id","template_id","template_version","template_kind","layer","source_version","source_kind","response_version"].every(key=>a[key]===b[key]);
  function clear() {setTemplates(null);setTemplateId("");setPage(null);setCandidate(null);setAssignments(null);setLink("");}
  useEffect(()=>{seq.current++;lock.current=false;clear();setStateScope(scope);setVisibleEpoch(accessEpoch);setBusy("");setError("");setNotice("");setDenied(false);setUnconfirmed("");return()=>{seq.current++;controller.current?.abort();};},[scope]);
  useEffect(()=>{if(visibleEpoch===accessEpoch)return;seq.current++;controller.current?.abort();lock.current=false;clear();setBusy("");setNotice("");setDenied(accessEpoch?.reason!=="unavailable");if(accessEpoch?.reason!=="unavailable")setUnconfirmed("");setError(accessEpoch?.reason==="unavailable"?"Candidate service is unavailable.":"Candidate access is unavailable. Reload the workspace.");setVisibleEpoch(accessEpoch);},[accessEpoch,visibleEpoch]);
  useEffect(()=>{if(!disabled)return;seq.current++;controller.current?.abort();lock.current=false;clear();setBusy("");setNotice("");},[disabled]);
  async function run(name, action) {
    if(lock.current||disabled||denied||!token||latestEpoch.current!==accessEpoch)return;
    lock.current=true;setBusy(name);setError("");setNotice("");const n=++seq.current;const abort=new AbortController();controller.current=abort;
    const current=()=>n===seq.current&&scopeRef.current===scope&&latestEpoch.current===accessEpoch;
    let timer;
    try {
      const deadline=new Promise((_,reject)=>{timer=setTimeout(()=>{abort.abort();const err=new Error("Request timed out.");err.code="PSYCHOMETRIC_TIMEOUT";reject(err);},15000);});
      await Promise.race([action(current,abort.signal),deadline]);
    }
    catch(err) {if(!current())return;
      if(err.code==="PSYCHOMETRIC_TIMEOUT"){seq.current++;lock.current=false;setBusy("");}
      if(name==="rotate"||name==="revoke"){setLink("");setAssignments(null);}
      if([401,403,404].includes(err.status)){clear();setUnconfirmed("");setDenied(true);onAccessDenied?.();if(err.status===401)onAuthError?.(err);setError("Candidate access is unavailable. Reload the workspace.");}
      else if(err.status===503){setLink("");setError("Psychometric assessments are disabled or unavailable.");}
      else {setError(name==="assign"?"Assignment could not be confirmed. Check the candidate's assignment history before issuing another link.":name==="rotate"||name==="revoke"?"The link change could not be confirmed. Refresh assignment history before retrying.":"The psychometric request could not be completed. Refresh and try again.");}
    } finally {clearTimeout(timer);if(current()){lock.current=false;setBusy("");}if(controller.current===abort)controller.current=null;}
  }
  async function loadTemplates(){await run("templates",async(current,signal)=>{const data=await listPsychometricTemplates(job.client_id,job.id,token,signal);if(current())setTemplates(data);});}
  async function saveTemplate(e){e.preventDefault();await run("save-template",async(current,signal)=>{const chosen=templates?.find(t=>t.id===templateId);const id=chosen?.id||globalThis.crypto?.randomUUID?.();if(!id)throw Error("Random ID unavailable");const saved=await savePsychometricTemplate(job.client_id,job.id,token,{template_id:id,expected_version:chosen?.version??0,kind,label:label.trim(),layer},signal);if(current()){setTemplateId(saved.id);setTemplates(null);setNotice("Template version saved. Reload templates before assigning.");}});}
  async function loadCandidates(nextSource=source,offset=0){await run(`load-${nextSource}`,async current=>{const result=nextSource==="apply"?await getJobApplications(job.client_id,job.id,token,offset):await listHunt(job.client_id,job.id,token,offset);if(current()){setSource(nextSource);setPage({source:nextSource,offset,has_more:result.has_more,items:(nextSource==="apply"?result.applications:result.candidates).map(x=>({id:x.id,label:nextSource==="apply"?x.candidate_name:x.source_title}))});setCandidate(null);setAssignments(null);setLink("");}});}
  async function loadAssignments(){if(!candidate)return;await run("assignments",async(current,signal)=>{const data=await listPsychometricAssignments(job.client_id,job.id,token,source,candidate.id,signal);if(current()){setAssignments(data);setLink("");}});}
  async function assign(){if(lock.current||disabled||denied||!candidate||!selectedTemplate||unconfirmed)return;const id=globalThis.crypto?.randomUUID?.();if(!id){setError("This browser cannot safely create an assignment.");return;}setUnconfirmed(id);await run("assign",async(current,signal)=>{const result=await createPsychometricAssignment(job.client_id,job.id,token,{assignment_id:id,candidate_kind:source,candidate_id:candidate.id,template_id:selectedTemplate.id,template_version:selectedTemplate.version},signal);if(current()){if(result.assignment.template_kind!==selectedTemplate.kind||result.assignment.layer!==selectedTemplate.layer||result.assignment.source_version!==selectedTemplate.source_version)throw new Error("Assignment template did not match.");setUnconfirmed("");setLink(`${window.location.origin}/psychometric#token=${encodeURIComponent(result.capability)}`);setAssignments(null);setNotice("Assessment assigned. The link is shown once; share it securely with the selected candidate.");}});}
  async function rotate(a){setLink("");await run("rotate",async(current,signal)=>{const result=await rotatePsychometricCapability(job.client_id,job.id,token,a.id,a.link_revision,a.response_version,signal);if(current()){if(!sameFrozen(a,result.assignment))throw new Error("Assignment changed.");setAssignments(old=>old.map(item=>item.id===a.id?{...item,...result.assignment}:item));setLink(`${window.location.origin}/psychometric#token=${encodeURIComponent(result.capability)}`);setNotice("A new link was issued. Previous responses remain unchanged, and any earlier link is no longer valid.");}});}
  async function revoke(a){setLink("");await run("revoke",async(current,signal)=>{const result=await revokePsychometricAssignment(job.client_id,job.id,token,a.id,a.link_revision,a.response_version,signal);if(current()){if(!sameFrozen(a,result))throw new Error("Assignment changed.");setAssignments(old=>old.map(item=>item.id===a.id?{...item,...result}:item));setLink("");setNotice("The assessment assignment was revoked.");}});}
  if(disabled)return <section aria-label="Psychometric assignment"><h3>Psychometric assessments</h3><p>Assessment controls are temporarily unavailable.</p></section>;
  if(stateScope!==scope||visibleEpoch!==accessEpoch)return <section aria-label="Psychometric assignment"><h3>Psychometric assessments</h3><p role="status">Refreshing candidate access…</p></section>;
  const inactive=disabled||denied||Boolean(busy)||!token;
  return <section aria-label="Psychometric assignment" style={{marginTop:32}}>
    <h3>Psychometric assessments</h3>
    <p><strong>Fictional demonstration assessments are not validated and are not for hiring.</strong> An authorized private source must be explicitly configured for any authored assessment content.</p>
    <p>Recruiters select and assign assessments. Results are indicative and not validated; they must never be the sole reason for rejection. Discuss results with the candidate. No hiring decision is automated.</p>
    <button type="button" disabled={inactive} onClick={loadTemplates}>Load assessment templates</button>
    {templates&&<><p>{templates.length===0?"No assessment templates are available.":"Select an existing template to assign it or create its next version."}</p><label>Assessment template <select value={templateId} disabled={inactive} onChange={e=>{const t=templates.find(x=>x.id===e.target.value);setTemplateId(e.target.value);if(t){setLabel(t.label);setLayer(t.layer);setKind(t.kind);}}}><option value="">New template</option>{templates.map(t=><option key={`${t.id}:${t.version}`} value={t.id}>{t.label} — {t.layer}, {t.kind}, version {t.version}; {t.source_kind === "fictional_demo" ? "FICTIONAL DEMONSTRATION ONLY; NOT VALIDATED; NOT FOR HIRING" : "authorized private source"}</option>)}</select></label></>}
    <form onSubmit={saveTemplate}>
      <label>Template label <input value={label} maxLength={150} disabled={inactive} onChange={e=>setLabel(e.target.value)} required /></label>{" "}
      <label>Assessment type <select value={kind} disabled={inactive||Boolean(selectedTemplate)} onChange={e=>setKind(e.target.value)}><option value="integrated">Integrated leadership and saboteur</option><option value="leadership">Leadership</option><option value="saboteur">Saboteur</option></select></label>{" "}
      <label>Assessment layer <select value={layer} disabled={inactive} onChange={e=>setLayer(e.target.value)}><option value="foundation">Foundation</option><option value="management">Management</option><option value="executive">Executive</option></select></label>{" "}
      <button type="submit" disabled={inactive||!label.trim()||templates===null}>{selectedTemplate?"Save new template version":"Create assessment template"}</button>
    </form>
    <p>Choose a saved candidate and explicitly assign the selected template version.</p>
    <button type="button" disabled={inactive} onClick={()=>loadCandidates("apply")}>Load APPLY candidates</button>{" "}<button type="button" disabled={inactive} onClick={()=>loadCandidates("hunt")}>Load HUNT candidates</button>
    {page&&<><label>Candidate <select aria-label="Candidate" value={candidate?.id||""} disabled={inactive} onChange={e=>{setCandidate(page.items.find(x=>x.id===e.target.value)||null);setAssignments(null);setLink("");}}><option value="">Select candidate</option>{page.items.map(x=><option key={x.id} value={x.id}>{x.label}{page.source==="hunt"?" (unverified profile title)":""}</option>)}</select></label>{page.items.length===0&&<p>No candidates on this page.</p>}<button type="button" disabled={inactive||page.offset===0} onClick={()=>loadCandidates(page.source,Math.max(0,page.offset-25))}>Previous candidates</button>{" "}<button type="button" disabled={inactive||!page.has_more} onClick={()=>loadCandidates(page.source,page.offset+25)}>More candidates</button></>}
    <p><button type="button" disabled={inactive||!candidate||!selectedTemplate||unconfirmed} onClick={assign}>Assign selected assessment</button>{" "}<button type="button" disabled={inactive||!candidate} onClick={loadAssignments}>Load assignment history</button></p>
    {unconfirmed&&<p>Assignment {unconfirmed} is unconfirmed. Do not issue a second assignment until an operator checks this ID in the candidate's history. Reloading this page loses the local ID and warning, so record the ID securely before reloading.</p>}
    {busy&&<p role="status">Working…</p>}{error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
    {link&&<div><label>Assessment link (shown once) <input readOnly value={link} aria-label="Assessment link (shown once)" /></label><p>This link grants access to this assessment. Share it securely; it will disappear when this panel is reset.</p><button type="button" onClick={()=>setLink("")}>Hide link</button></div>}
    {assignments&&<div><h4>Assignment history</h4>{assignments.length===0?<p>No assessments assigned.</p>:<ul>{assignments.map(a=><li key={a.id}>Assessment {a.id} — {a.status}; {a.source_kind === "fictional_demo" ? "FICTIONAL DEMONSTRATION ONLY; NOT VALIDATED; NOT FOR HIRING" : "authorized private source"}; {a.template_kind}, {a.layer}; template version {a.template_version}; response version {a.response_version}. {<button type="button" disabled={inactive} onClick={()=>rotate(a)}>{a.status==="pending"?"Issue replacement link":"Reopen for another response (previous results preserved)"}</button>}{a.status!=="revoked"&&<button type="button" disabled={inactive} onClick={()=>revoke(a)}>Revoke assignment</button>}</li>)}</ul>}</div>}
    {candidate&&<PsychometricCandidateResults clientId={job.client_id} jobId={job.id} candidateId={candidate.id} kind={source} token={token} disabled={inactive} onAuthError={onAuthError} onAccessDenied={onAccessDenied} />}
  </section>;
}
