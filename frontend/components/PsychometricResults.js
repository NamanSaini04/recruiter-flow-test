"use client";

import { useEffect, useRef, useState } from "react";
import { listPsychometricAssignments, psychometricHistory } from "./psychometricApi";

export function PsychometricResult({ result }) {
  if (!result || typeof result !== "object") return <p>No completed assessment result is available.</p>;
  const leadership = result.leadership, saboteur = result.saboteur;
  return <div>
    <p>Source: {typeof result.source === "string" ? result.source : "Not recorded"}; layer: {typeof result.layer === "string" ? result.layer : "Not recorded"}; source version: {typeof result.source_version === "string" ? result.source_version : "Not recorded"}; result schema version: {result.schema_version ?? "Not recorded"}.</p>
    <p><strong>{result.source_version === "fictional-demo-v1" ? "Fictional demonstration only; not validated; not for hiring." : "Indicative, not validated."}</strong> Discuss results with the candidate; they must never be the sole reason for rejection. Recruiters make all decisions.</p>
    {leadership && <section><h6>Leadership situational judgement</h6>
      <p>Core index: {leadership.core_index ?? "Unavailable"}; comparison value: {leadership.comparison_index ?? "Unavailable"}; band: {leadership.band || "Unavailable"}.</p>
      {Array.isArray(leadership.dimensions) && leadership.dimensions.length > 0 && <ul>{leadership.dimensions.map((d,i) => <li key={i}>{d.dimension}: {d.score}</li>)}</ul>}
    </section>}
    {saboteur && <section><h6>Saboteur self-ratings</h6>
      {saboteur.judge && <p>{result.source_version === "fictional-demo-v1" ? "Demonstration Judge item" : "Judge"}: {saboteur.judge.rating} / 5 ({saboteur.judge.band}).</p>}
      {Array.isArray(saboteur.patterns) && <ul>{saboteur.patterns.map((p,i) => <li key={i}>{p.pattern}: {p.rating} / 5 ({p.band})</li>)}</ul>}
      <p>{saboteur.no_dominant_pattern ? "No dominant pattern identified." : Array.isArray(saboteur.top_patterns) && saboteur.top_patterns.length ? `Top patterns: ${saboteur.top_patterns.join(", ")}.` : "Top patterns are unavailable."}</p>
      {saboteur.ties_unresolved && <p>Ties remain unresolved; they have not been interpreted automatically.</p>}
      <p>Confidence: {saboteur.confidence || "Indicative"}.</p>
    </section>}
    {!leadership && !saboteur && <p>No scored result is available for this assessment.</p>}
  </div>;
}

// Manually loaded so an unavailable/disabled psychometric service never
// prevents existing assessment scorecards and comparisons from loading.
export function PsychometricCandidateResults({clientId, jobId, candidateId, kind, token, disabled, onAuthError, onAccessDenied}) {
  const scope = `${clientId}:${jobId}:${kind}:${candidateId}:${token}`;
  const currentScope = useRef(scope); currentScope.current = scope;
  const seq = useRef(0), lock = useRef(false), controller = useRef(null);
  const [loaded, setLoaded] = useState(null), [history, setHistory] = useState(null), [busy, setBusy] = useState(false), [error, setError] = useState("");
  useEffect(() => { seq.current++; lock.current=false; setLoaded(null); setHistory(null); setBusy(false); setError(""); return () => {seq.current++;controller.current?.abort();}; },[scope]);
  useEffect(() => {if (!disabled) return; seq.current++; controller.current?.abort(); lock.current=false; setLoaded(null); setHistory(null); setBusy(false); setError("");},[disabled]);
  async function run(action) {
    if (lock.current || disabled || !token) return;
    lock.current=true;setBusy(true);setError("");const n=++seq.current; const abort=new AbortController();controller.current=abort;
    try { await action(() => n===seq.current && currentScope.current===scope, abort.signal); }
    catch (err) {
      if(n!==seq.current || currentScope.current!==scope)return;
      setLoaded(null);setHistory(null);
      if([401,403,404].includes(err.status)) {setLoaded(null);setHistory(null);onAccessDenied?.();if(err.status===401)onAuthError?.(err);}
      setError(err.status===503 ? "Psychometric assessments are disabled or unavailable." : [401,403,404].includes(err.status) ? "Psychometric access is unavailable." : "Could not load psychometric assessments. Please retry.");
    } finally {if(n===seq.current&&currentScope.current===scope){lock.current=false;setBusy(false);}if(controller.current===abort)controller.current=null;}
  }
  const safe = !disabled && loaded?.scope===scope ? loaded.items : null;
  return <section aria-label="Psychometric assessments">
    <h5>Psychometric assessments</h5>
    <p>Separate from competency and AI scores; indicative and subject to human review.</p>
    <button type="button" disabled={disabled||busy||!token} onClick={() => run(async (current,signal) => {const items=await listPsychometricAssignments(clientId,jobId,token,kind,candidateId,signal);if(current()){setLoaded({scope,items});setHistory(null);}})}>{busy ? "Loading…" : "Load psychometric assessments"}</button>
    {error&&<p role="alert">{error}</p>}
    {safe && safe.length===0&&<p>No psychometric assessments assigned.</p>}
    {safe && safe.map(assignment => <section key={assignment.id}>
      <p>Assessment {assignment.id}: {assignment.status}; {assignment.source_kind === "fictional_demo" ? "FICTIONAL DEMONSTRATION ONLY; NOT VALIDATED; NOT FOR HIRING" : "authorized private source"}; {assignment.template_kind}, {assignment.layer}; template version {assignment.template_version}; response version {assignment.response_version}.</p>
      {assignment.response_version === 0 && <p>No response has been submitted; no result is available.</p>}
      {assignment.response_version > 0 && assignment.status !== "completed" && <p>A prior response exists in version history; the assignment is currently {assignment.status}. Review the historical result in context.</p>}
      {assignment.status === "completed" && assignment.response_version > 0 && <PsychometricResult result={assignment.latest_result} />}
      <button type="button" disabled={disabled||busy} onClick={() => run(async (current,signal)=>{const value=await psychometricHistory(clientId,jobId,token,assignment.id,signal);if(value.assignment.candidate_kind!==kind||value.assignment.candidate_id!==candidateId||value.assignment.template_id!==assignment.template_id||value.assignment.template_version!==assignment.template_version||value.assignment.template_kind!==assignment.template_kind||value.assignment.layer!==assignment.layer||value.assignment.source_version!==assignment.source_version)throw new Error("Invalid assessment history scope.");if(current())setHistory({scope,assignmentId:assignment.id,value});})}>View response and audit history</button>
      {!disabled&&history?.scope===scope&&history.assignmentId===assignment.id&&<div><h6>Response versions</h6>{history.value.versions.length===0?<p>No responses submitted.</p>:history.value.versions.map(v=><details key={v.version}><summary>Version {v.version}, {v.submitted_at}</summary><PsychometricResult result={v.result} />{Array.isArray(v.responses)&&<ul>{v.responses.map((r,i)=>{const item=history.value.items.find(x=>x.id===r.item_id);const response=item?.part==="A"?item.options.find(o=>o.id===r.value)?.text:String(r.value);return <li key={i}>{item?.stem || "Question unavailable"}: {response || "Response unavailable"}</li>;})}</ul>}</details>)}<h6>Audit history</h6>{history.value.events.length===0?<p>No audit events.</p>:<ul>{history.value.events.map((event,i)=><li key={i}>{event.action} — {event.created_at}</li>)}</ul>}</div>}
    </section>)}
  </section>;
}
