"use client";

import { useEffect, useRef, useState } from "react";
import { getJobApplications, listHunt, validateCompetencyFramework } from "./api";
import { createInterview, getInterview, listInterviews, sameInterviewGuide, updateInterview } from "./interviewApi";
import { InterviewCandidateResults } from "./InterviewResults";
import { InterviewerAssignmentPanel } from "./InterviewerAssignmentPanel";
import { localInterviewInput, utcInterviewInstant, interviewEditInstant } from "./interviewTime";

function makeEditor(record) {
  return { scheduled: localInterviewInput(record.scheduled_at), duration: String(record.duration_minutes), interviewer: record.interviewer_name, status: record.status, notes: record.notes,
    answers: Object.fromEntries(record.answers.map(a => [a.question_id, a.answer])),
    evaluations: Object.fromEntries(record.framework.competencies.map(c => { const e = record.evaluations.find(x => x.competency_name === c.name); return [c.name, { rating: e?.rating === null || e?.rating === undefined ? "" : String(e.rating), evidence: e?.evidence || "", note: e?.note || "" }]; })) };
}
function editPayload(editor, record) {
  const duration = Number(editor.duration);
  if (!Number.isInteger(duration) || duration < 1 || duration > 480 || !editor.interviewer.trim()) throw new Error("Enter an interviewer and a duration from 1 to 480 minutes.");
  const answers = record.questions.flatMap(q => { const answer = (editor.answers[q.id] || "").trim(); return answer ? [{question_id:q.id, answer}] : []; });
  const evaluations = [];
  for (const c of record.framework.competencies) {
    const e = editor.evaluations[c.name], text = e.rating.trim(), rating = text === "" ? null : Number(text);
    if (rating !== null && (!Number.isInteger(rating) || rating < 0 || rating > 100 || !e.evidence.trim())) throw new Error("Every human rating must be a whole number from 0 to 100 and include recorded evidence.");
    if (rating !== null || e.evidence.trim() || e.note.trim()) evaluations.push({competency_name:c.name,rating,evidence:e.evidence.trim(),note:e.note.trim()});
  }
  return {scheduled_at:interviewEditInstant(editor.scheduled,record.scheduled_at), duration_minutes:duration, interviewer_name:editor.interviewer.trim(), status:editor.status, notes:editor.notes.trim(), answers, evaluations};
}

export function InterviewPanel({ job, token, disabled, onAuthError, onAccessDenied, accessEpoch }) {
  const scope = `${job.owner_id}:${job.client_id}:${job.id}:${token}`, scopeRef = useRef(scope); scopeRef.current = scope;
  const latestEpoch = useRef(accessEpoch); latestEpoch.current = accessEpoch;
  const latestDisabled = useRef(disabled); latestDisabled.current = disabled;
  const sequence = useRef(0), lock = useRef(false), controller = useRef(null), pendingRef = useRef(null);
  const [stateScope,setStateScope] = useState(scope), [visibleEpoch,setVisibleEpoch] = useState(accessEpoch);
  const [page,setPage] = useState(null), [candidate,setCandidate] = useState(null), [source,setSource] = useState("apply"), [list,setList] = useState(null), [record,setRecord] = useState(null), [editor,setEditor] = useState(null);
  const [scheduled,setScheduled] = useState(""), [duration,setDuration] = useState("60"), [interviewer,setInterviewer] = useState(""), [questions,setQuestions] = useState({});
  const [pending,setPending] = useState(null), [busy,setBusy] = useState(""), [error,setError] = useState(""), [notice,setNotice] = useState(""), [denied,setDenied] = useState(false), [frameworkRefreshRequired,setFrameworkRefreshRequired] = useState(false);
  let framework = null;
  try { framework = validateCompetencyFramework(job.competency_framework); } catch {}
  const approved = Boolean(framework && Number.isSafeInteger(job.competency_revision) && job.competency_revision >= 0 && job.competency_approved_by === job.owner_id && typeof job.competency_approved_at === "string" && Number.isFinite(Date.parse(job.competency_approved_at)));
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || "your device's local time";
  function clearView() {setPage(null);setCandidate(null);setList(null);setRecord(null);setEditor(null);setQuestions({});setScheduled("");setDuration("60");setInterviewer("");}
  useEffect(() => { sequence.current++; lock.current = false; pendingRef.current = null; clearView(); setPending(null); setBusy(""); setError(""); setNotice(""); setDenied(false); setFrameworkRefreshRequired(false); setStateScope(scope); setVisibleEpoch(accessEpoch); return () => {sequence.current++;controller.current?.abort();}; }, [scope]);
  useEffect(() => { if (visibleEpoch === accessEpoch) return; sequence.current++; if(pendingRef.current && controller.current)pendingRef.current.uncertain=true;controller.current?.abort(); lock.current=false; clearView(); setBusy("");setNotice("");setDenied(accessEpoch?.reason !== "unavailable");if(accessEpoch?.reason !== "unavailable"){pendingRef.current=null;setPending(null);}setError(accessEpoch?.reason === "unavailable" ? "Candidate service is unavailable." : "Candidate access is unavailable. Reload the workspace.");setVisibleEpoch(accessEpoch); }, [accessEpoch, visibleEpoch]);
  useEffect(() => { if (!disabled) return; sequence.current++; if(pendingRef.current && controller.current)pendingRef.current.uncertain=true;controller.current?.abort(); lock.current=false; clearView();setBusy("");setNotice(""); }, [disabled]);
  async function run(label, action) {
    if(lock.current || disabled || denied || !token || latestEpoch.current !== accessEpoch) return;
    lock.current = true; setBusy(label);setError("");setNotice("");const n = ++sequence.current, abort = new AbortController(), attemptAtStart = pendingRef.current; controller.current = abort;
    const current = () => n === sequence.current && scopeRef.current === scope && latestEpoch.current === accessEpoch && !latestDisabled.current;
    try { await action(current, abort.signal); }
    catch(err) {
      if(!current())return;
      const attempt=pendingRef.current;
      if(err.status===422 && attempt && !attempt.uncertain && !attempt.writeConfirmed){pendingRef.current=null;setPending(null);setError("The interview was not saved. Review the fields and try again.");return;}
      if(err.status===409 && attempt && !attempt.uncertain && !attempt.writeConfirmed){
        pendingRef.current=null;setPending(null);setList(null);setRecord(null);setEditor(null);
        if(attempt.type==="create"){setFrameworkRefreshRequired(true);setError("The interview was not saved because the requisition or framework changed. Reload the workspace before scheduling.");}
        else setError("The interview was not saved because it changed. Load the candidate's interviews and open the current version before editing again.");
        return;
      }
      if(attempt)attempt.uncertain=true;
      if([401,403,404].includes(err.status)) {pendingRef.current=null;setPending(null);clearView();setDenied(true);onAccessDenied?.();if(err.status===401)onAuthError?.(err);setError("Interview access is unavailable. Reload the workspace.");}
      else if(err.status===503){setList(null);setRecord(null);setEditor(null);setError("Interview management is disabled or unavailable.");}
      else if(pendingRef.current) setError(err.status===409 ? "This interview or framework changed. The request remains frozen; review history before retrying." : "The request could not be confirmed. Retry the same request or inspect its ID before starting another.");
      else setError("The interview request could not be completed. Please retry.");
    } finally {if(!current() && attemptAtStart && pendingRef.current===attemptAtStart)attemptAtStart.uncertain=true;if(current()){lock.current=false;setBusy("");}if(controller.current===abort)controller.current=null;}
  }
  async function loadCandidates(nextKind=source,offset=0) {
    if(pendingRef.current)return;
    await run(`load-${nextKind}`,async current=>{const data=nextKind==="apply"?await getJobApplications(job.client_id,job.id,token,offset):await listHunt(job.client_id,job.id,token,offset);if(current()){setSource(nextKind);setPage({kind:nextKind,offset,has_more:data.has_more,items:(nextKind==="apply"?data.applications:data.candidates).map(x=>({id:x.id,label:nextKind==="apply"?x.candidate_name:x.source_title}))});setCandidate(null);setList(null);setRecord(null);setEditor(null);}});
  }
  async function loadRecords(offset=0) {
    if(!candidate)return;
    await run("list",async(current,signal)=>{const data=await listInterviews(job.client_id,job.id,token,source,candidate.id,offset,signal);if(current()){setList({...data,offset});setRecord(null);setEditor(null);}});
  }
  async function open(item) {
    if(pendingRef.current)return;
    await run("open",async(current,signal)=>{const data=await getInterview(job.client_id,job.id,token,item.id,{kind:source,candidateId:candidate.id},signal);if(current()){setRecord(data);setEditor(makeEditor(data));}});
  }
  async function executePending() {
    const attempt = pendingRef.current;
    if(!attempt)return;
    await run(attempt.type,async(current,signal)=>{
      let saved;
      if(attempt.type === "create") saved = await createInterview(job.client_id,job.id,token,attempt.body,signal);
      else {
        const old = await updateInterview(job.client_id,job.id,token,attempt.id,attempt.body,attempt.expected,signal);
        attempt.writeConfirmed=true;
        if(!sameInterviewGuide(attempt.baseline,old))throw new Error("Frozen guide changed.");
        saved = await getInterview(job.client_id,job.id,token,attempt.id,attempt.expected,signal);
        if(!sameInterviewGuide(attempt.baseline,saved))throw new Error("Frozen guide changed.");
      }
      if(current()){pendingRef.current=null;setPending(null);setList(null);setRecord(saved);setEditor(makeEditor(saved));setNotice(attempt.type === "create" ? "Interview saved. No calendar invitation, meeting or transcript was created." : "Interview version saved. AI scores and candidate stages are unchanged.");}
    });
  }
  async function schedule(e) {
    e.preventDefault(); if(pendingRef.current || frameworkRefreshRequired || !candidate || !approved || !framework)return;
    try {
      if(!globalThis.crypto?.randomUUID)throw new Error("A secure random ID is unavailable.");
      const minutes=Number(duration);if(!Number.isInteger(minutes)||minutes<1||minutes>480||!interviewer.trim())throw new Error("Enter an interviewer and a duration from 1 to 480 minutes.");
      const guide=framework.competencies.flatMap(c=>(questions[c.name]||[""]).map(text=>({id:crypto.randomUUID(),competency_name:c.name,question:text.trim()})));
      if(guide.length>30)throw new Error("A guide can contain at most 30 questions.");
      if(guide.some(q=>!q.question))throw new Error("Enter one question for every approved competency.");
      const body={interview_id:crypto.randomUUID(),candidate_kind:source,candidate_id:candidate.id,expected_framework_revision:job.competency_revision,scheduled_at:utcInterviewInstant(scheduled),duration_minutes:minutes,interviewer_name:interviewer.trim(),questions:guide};
      pendingRef.current={type:"create",id:body.interview_id,body};setPending({type:"create",id:body.interview_id});
      await executePending();
    } catch(err) {setError(err.message || "The interview could not be prepared.");}
  }
  async function save(e) {
    e.preventDefault();if(pendingRef.current||!record||!editor||record.status==="cancelled")return;
    try {
      if(!globalThis.crypto?.randomUUID)throw new Error("A secure random ID is unavailable.");
      const body={request_id:crypto.randomUUID(),expected_revision:record.revision,...editPayload(editor,record)};
      pendingRef.current={type:"update",id:record.id,body,expected:{kind:record.candidate_kind,candidateId:record.candidate_id},baseline:record};setPending({type:"update",id:record.id,requestId:body.request_id});
      await executePending();
    } catch(err) {setError(err.message || "The interview update could not be prepared.");}
  }
  if(disabled)return <section aria-label="Interview management"><h3>Interview management</h3><p>Interview controls are temporarily unavailable.</p></section>;
  if(stateScope!==scope||visibleEpoch!==accessEpoch)return <section aria-label="Interview management"><h3>Interview management</h3><p role="status">Refreshing candidate access…</p></section>;
  const inactive=disabled||denied||Boolean(busy)||!token, frozen=Boolean(pending);
  return <section aria-label="Interview management" style={{marginTop:32}}>
    <h3>Interview management</h3>
    <p>Recruiters record schedules and interviewer observations. Names and evidence are entered by the recruiter and are not independently verified. Human decisions remain separate from AI scores.</p>
    <p>Calendar, video and transcript integrations are not connected: no calendar event or invitation, video meeting or recording, or transcript is created or processed. Do not infer personality, suitability or protected characteristics from facial expressions or voice.</p>
    <p>Linked HUNT profiles and APPLY applications remain separate records, even when a recruiter asserts an identity link.</p>
    <button type="button" disabled={inactive||frozen} onClick={()=>loadCandidates("apply")}>Load APPLY interview candidates</button>{" "}<button type="button" disabled={inactive||frozen} onClick={()=>loadCandidates("hunt")}>Load HUNT interview candidates</button>
    {page&&<><label>Interview candidate <select value={candidate?.id||""} disabled={inactive||frozen} onChange={e=>{setCandidate(page.items.find(x=>x.id===e.target.value)||null);setList(null);setRecord(null);setEditor(null);}}><option value="">Select candidate</option>{page.items.map(x=><option key={x.id} value={x.id}>{x.label}{page.kind==="hunt"?" (unverified profile title)":""}</option>)}</select></label>{!page.items.length&&<p>No candidates on this page.</p>}<button type="button" disabled={inactive||frozen||page.offset===0} onClick={()=>loadCandidates(page.kind,Math.max(0,page.offset-25))}>Previous interview candidates</button>{" "}<button type="button" disabled={inactive||frozen||!page.has_more} onClick={()=>loadCandidates(page.kind,page.offset+25)}>More interview candidates</button></>}
    {candidate&&<><p>Selected {source.toUpperCase()} record {candidate.id}.</p><button type="button" disabled={inactive||frozen} onClick={()=>loadRecords()}>Load candidate interviews</button></>}
    {!approved&&<p>The active requisition needs an approved competency framework before an interview can be scheduled.</p>}
    {candidate&&approved&&framework&&<form onSubmit={schedule}>
      <h4>Schedule an interview</h4><p>Times use {zone}. The approved framework and questions are captured when this interview is created and cannot be edited later.</p>
      <label>Scheduled local time <input type="datetime-local" value={scheduled} required disabled={inactive||frozen} onChange={e=>setScheduled(e.target.value)} /></label>{" "}<label>Duration in minutes <input type="number" min="1" max="480" step="1" required value={duration} disabled={inactive||frozen} onChange={e=>setDuration(e.target.value)} /></label>{" "}<label>Interviewer name (recorded by recruiter) <input required maxLength={150} value={interviewer} disabled={inactive||frozen} onChange={e=>setInterviewer(e.target.value)} /></label>
      <h5>Approved competency guide — revision {job.competency_revision}</h5><p>Enter a question for each competency. This guide is an interview aid, not a judgment of the candidate.</p>
      {framework.competencies.map(c=>{const entries=questions[c.name]||[""];const total=framework.competencies.reduce((n,item)=>n+(questions[item.name]||[""]).length,0);return <fieldset key={c.name}><legend>{c.name} ({c.weight}%)</legend><p>{c.description}</p>{entries.map((question,index)=><div key={index}><label>Question {index+1} for {c.name}<textarea required maxLength={1000} value={question} disabled={inactive||frozen} onChange={e=>{const value=e.target.value;setQuestions(old=>({...old,[c.name]:entries.map((entry,i)=>i===index?value:entry)}));}} /></label>{entries.length>1&&<button type="button" disabled={inactive||frozen} onClick={()=>setQuestions(old=>({...old,[c.name]:entries.filter((_,i)=>i!==index)}))}>Remove question {index+1} for {c.name}</button>}</div>)}<button type="button" disabled={inactive||frozen||total>=30} onClick={()=>setQuestions(old=>({...old,[c.name]:[...entries,""]}))}>Add question for {c.name}</button></fieldset>;})}
      {frameworkRefreshRequired&&<p role="alert">Reload the workspace to refresh the requisition and approved framework before scheduling.</p>}
      <button type="submit" disabled={inactive||frozen||frameworkRefreshRequired}>Save interview schedule</button>
    </form>}
    {pending&&<><p role="alert">{pending.type === "create" ? `Interview ${pending.id}` : `Update ${pending.requestId} for interview ${pending.id}`} is unconfirmed. Retry uses the same ID and exact data. Reloading loses this in-memory retry; record the ID securely and inspect history before another request.</p><button type="button" disabled={inactive} onClick={executePending}>Retry same interview request</button></>}
    {busy&&<p role="status">Working on interview…</p>}{error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
    {list&&<div><h4>Candidate interviews</h4>{!list.interviews.length?<p>No interviews recorded.</p>:<ul>{list.interviews.map(x=><li key={x.id}>{x.status}; {new Date(x.scheduled_at).toLocaleString()}; recorded interviewer {x.interviewer_name}; version {x.revision}. <button type="button" disabled={inactive||frozen} onClick={()=>open(x)}>Open interview</button></li>)}</ul>}<button type="button" disabled={inactive||frozen||list.offset===0} onClick={()=>loadRecords(Math.max(0,list.offset-25))}>Previous candidate interviews</button>{" "}<button type="button" disabled={inactive||frozen||!list.has_more} onClick={()=>loadRecords(list.offset+25)}>More candidate interviews</button></div>}
    {record&&editor&&<form onSubmit={save}><h4>Interview {record.id} — version {record.revision}</h4>
      <p>{record.candidate_kind.toUpperCase()} record {record.candidate_id}; framework revision {record.framework_revision}, approved by {record.framework_approved_by} at {new Date(record.framework_approved_at).toLocaleString()}. Guide and questions are frozen. Times use {zone}; an unchanged scheduled instant is preserved exactly.</p>
      <label>Interview status <select value={editor.status} disabled={inactive||frozen||record.status==="cancelled"} onChange={e=>setEditor({...editor,status:e.target.value})}>{(record.status==="scheduled"?["scheduled","completed","cancelled"]:record.status==="completed"?["completed"]:["cancelled"]).map(s=><option key={s}>{s}</option>)}</select></label>{" "}
      <label>Scheduled local time <input type="datetime-local" required value={editor.scheduled} disabled={inactive||frozen||record.status==="cancelled"} onChange={e=>setEditor({...editor,scheduled:e.target.value})} /></label>{" "}<label>Duration in minutes <input type="number" min="1" max="480" step="1" required value={editor.duration} disabled={inactive||frozen||record.status==="cancelled"} onChange={e=>setEditor({...editor,duration:e.target.value})} /></label>{" "}<label>Interviewer name (recorded by recruiter) <input required maxLength={150} value={editor.interviewer} disabled={inactive||frozen||record.status==="cancelled"} onChange={e=>setEditor({...editor,interviewer:e.target.value})} /></label>
      <h5>Structured guide and answers</h5>{record.questions.map((q,index)=><label key={q.id} style={{display:"block"}}><strong>{q.competency_name}:</strong> {q.question}<textarea aria-label={`Recorded answer ${index+1} for ${q.competency_name}`} maxLength={2000} value={editor.answers[q.id]||""} disabled={inactive||frozen||record.status==="cancelled"} onChange={e=>setEditor({...editor,answers:{...editor.answers,[q.id]:e.target.value}})} /></label>)}
      <label>Interview notes <textarea maxLength={4000} value={editor.notes} disabled={inactive||frozen||record.status==="cancelled"} onChange={e=>setEditor({...editor,notes:e.target.value})} /></label>
      <h5>Human competency evaluations</h5><p>Record job-relevant human observations only. Do not infer personality, suitability or protected characteristics from facial expressions or voice. Optional human-entered 0–100 ratings are not validated and are not combined with AI scores. A rating requires recruiter-recorded evidence. No automated recommendation is made.</p>
      {record.framework.competencies.map(c=>{const v=editor.evaluations[c.name];return <fieldset key={c.name}><legend>{c.name} ({c.weight}% captured weight)</legend><p>{c.description}</p><label>Human rating for {c.name} (optional) <input type="number" min="0" max="100" step="1" value={v.rating} disabled={inactive||frozen||record.status==="cancelled"} onChange={e=>setEditor({...editor,evaluations:{...editor.evaluations,[c.name]:{...v,rating:e.target.value}}})} /></label><label>Recorded evidence for {c.name} <textarea maxLength={2000} value={v.evidence} disabled={inactive||frozen||record.status==="cancelled"} onChange={e=>setEditor({...editor,evaluations:{...editor.evaluations,[c.name]:{...v,evidence:e.target.value}}})} /></label><label>Evaluation note for {c.name} <textarea maxLength={2000} value={v.note} disabled={inactive||frozen||record.status==="cancelled"} onChange={e=>setEditor({...editor,evaluations:{...editor.evaluations,[c.name]:{...v,note:e.target.value}}})} /></label></fieldset>;})}
      {record.status==="cancelled"?<p>Cancelled interviews cannot be changed.</p>:<button type="submit" disabled={inactive||frozen}>Save interview version</button>}
    </form>}
    <InterviewerAssignmentPanel job={job} record={record} token={token} disabled={inactive} accessEpoch={accessEpoch} onAuthError={onAuthError} onAccessDenied={onAccessDenied} />
    {candidate&&<InterviewCandidateResults clientId={job.client_id} jobId={job.id} candidateId={candidate.id} kind={source} token={token} disabled={inactive} onAuthError={onAuthError} onAccessDenied={onAccessDenied} />}
  </section>;
}
