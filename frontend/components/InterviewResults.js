"use client";

import { useEffect, useRef, useState } from "react";
import { getInterviewHistory, listInterviews } from "./interviewApi";

export function InterviewRecordView({ record }) {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || "device local time";
  return <div>
    <p>Interview {record.id}; version {record.revision}; {record.status}. Scheduled {new Date(record.scheduled_at).toLocaleString()} ({zone}, browser local time; {record.duration_minutes} minutes).</p>
    <p>Interviewer name recorded by recruiter: {record.interviewer_name}. Identity and attribution are not independently verified. Created by recruiter {record.created_by}; last recorded by recruiter {record.updated_by}.</p>
    <p>Captured approved framework revision {record.framework_revision}; approved by {record.framework_approved_by} at {new Date(record.framework_approved_at).toLocaleString()}.</p>
    <h6>Approved competency guide</h6>
    <ul>{record.framework.competencies.map(c => <li key={c.name}>{c.name} ({c.weight}% captured weight): {c.description}</li>)}</ul>
    <h6>Structured questions and recorded answers</h6>
    <ol>{record.questions.map(q => { const a = record.answers.find(x => x.question_id === q.id); return <li key={q.id}><strong>{q.competency_name}:</strong> {q.question}<p style={{whiteSpace:"pre-wrap"}}>Recorded answer: {a?.answer || "Not recorded"}</p></li>; })}</ol>
    <p style={{whiteSpace:"pre-wrap"}}>Interview notes: {record.notes || "None recorded"}</p>
    <h6>Human interview evaluations</h6>
    <p>Recorded interview data: {record.evaluations.filter(e => e.rating !== null).length} of {record.framework.competencies.length} competencies rated; {record.answers.length} of {record.questions.length} structured questions answered. These counts describe recorded information, not candidate quality.</p>
    <p>Recruiter-entered interview observations; the interviewer's identity and the evidence are not independently verified. Ratings are not validated and remain separate from AI and recruiter-adjusted assessment scores.</p>
    <p>The captured interview framework may differ from earlier assessment frameworks. Matching names or numerical scales do not establish equivalent criteria.</p>
    <ul>{record.framework.competencies.map(c => { const e = record.evaluations.find(x => x.competency_name === c.name); return <li key={c.name}><strong>{c.name}:</strong> {!e ? "No evaluation recorded" : e.rating === null ? "No rating" : `${e.rating} / 100 (human-entered)`}{e && <><p style={{whiteSpace:"pre-wrap"}}>Recorded evidence: {e.evidence || "Not recorded"}</p><p style={{whiteSpace:"pre-wrap"}}>Evaluation note: {e.note || "None"}</p></>}</li>; })}</ul>
  </div>;
}

// Explicit load keeps this optional feature separate from existing scorecards,
// comparison and immutable shortlist releases when its gate is unavailable.
export function InterviewCandidateResults({clientId, jobId, candidateId, kind, token, disabled, onAuthError, onAccessDenied, shortlistDraft = false}) {
  const scope = `${clientId}:${jobId}:${kind}:${candidateId}:${token}`;
  const scopeRef = useRef(scope); scopeRef.current = scope;
  const sequence = useRef(0), lock = useRef(false), controller = useRef(null);
  const [loaded, setLoaded] = useState(null), [history, setHistory] = useState(null), [busy, setBusy] = useState(""), [error, setError] = useState(""), [denied, setDenied] = useState(false);
  useEffect(() => { sequence.current++; lock.current = false; setLoaded(null); setHistory(null); setBusy(""); setError(""); setDenied(false); return () => { sequence.current++; controller.current?.abort(); }; }, [scope]);
  useEffect(() => { if (!disabled) return; sequence.current++; controller.current?.abort(); lock.current = false; setLoaded(null); setHistory(null); setBusy(""); setError(""); }, [disabled]);
  async function run(label, action) {
    if (lock.current || disabled || denied || !token) return;
    lock.current = true; setBusy(label); setError(""); const n = ++sequence.current, abort = new AbortController(); controller.current = abort;
    const current = () => n === sequence.current && scopeRef.current === scope;
    try { await action(current, abort.signal); }
    catch (err) {
      if (!current()) return;
      if ([401,403,404].includes(err.status)) { setLoaded(null); setHistory(null); setDenied(true); onAccessDenied?.(); if (err.status === 401) onAuthError?.(err); }
      else { setLoaded(null); setHistory(null); }
      setError(err.status === 503 ? "Interview management is disabled or unavailable." : [401,403,404].includes(err.status) ? "Interview access is unavailable. Reload the workspace." : "Interview records could not be loaded. Please retry.");
    } finally { if (current()) { lock.current = false; setBusy(""); } if (controller.current === abort) controller.current = null; }
  }
  async function load(offset = 0) {
    await run("list", async (current, signal) => { const page = await listInterviews(clientId, jobId, token, kind, candidateId, offset, signal); if (current()) { setLoaded({scope, ...page, offset}); setHistory(null); } });
  }
  async function open(record, offset = 0) {
    await run("history", async (current, signal) => { const data = await getInterviewHistory(clientId, jobId, token, record.id, {kind,candidateId}, offset, signal); if (current()) setHistory({scope, id:record.id, ...data, offset}); });
  }
  const page = !disabled && loaded?.scope === scope ? loaded : null;
  return <section aria-label="Interview records">
    <h5>Interview records</h5>
    {shortlistDraft && <p>These are live interview records for draft review. Enhanced releases can capture interview records when the relevant gates are enabled; legacy and previously released snapshots retain only what they captured. Review the selected release before exporting.</p>}
    <p>Human interview evaluations are separate from AI scores; recruiters make decisions.</p>
    <button type="button" disabled={disabled || denied || Boolean(busy) || !token} onClick={() => load()}>{busy === "list" ? "Loading interviews…" : "Load interview records"}</button>
    {busy === "history" && <p role="status">Loading interview history…</p>}{error && <p role="alert">{error}</p>}
    {page && <>{page.interviews.length === 0 ? <p>No interviews recorded.</p> : page.interviews.map(record => <section key={record.id}><InterviewRecordView record={record} />
      <button type="button" disabled={disabled || denied || Boolean(busy)} onClick={() => open(record)}>View interview version history</button>
      {!disabled && history?.scope === scope && history.id === record.id && <div><h6>Version history</h6>{history.versions.length === 0 && <p>No versions available.</p>}{history.versions.map(v => <details key={v.revision}><summary>Version {v.revision}: {v.action}; recruiter {v.actor_id}; {new Date(v.created_at).toLocaleString()}</summary><InterviewRecordView record={v.record} /></details>)}
        <button type="button" disabled={Boolean(busy) || history.offset === 0} onClick={() => open(record, Math.max(0, history.offset - 25))}>Previous interview versions</button>{" "}<button type="button" disabled={Boolean(busy) || !history.has_more} onClick={() => open(record, history.offset + 25)}>More interview versions</button></div>}</section>)}
      <button type="button" disabled={Boolean(busy) || page.offset === 0} onClick={() => load(Math.max(0, page.offset - 25))}>Previous interviews</button>{" "}<button type="button" disabled={Boolean(busy) || !page.has_more} onClick={() => load(page.offset + 25)}>More interviews</button></>}
  </section>;
}
