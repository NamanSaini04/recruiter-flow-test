"use client";

import { useEffect, useRef, useState } from "react";
import { getInterviewHistory, listInterviews } from "./interviewApi";
import { interviewerUiAllowed } from "./interviewerApi";
import { listOwnerInterviewScores } from "./interviewerOwnerApi";

// These are separately versioned, live interviewer records. They are never
// inserted into a released shortlist snapshot by this read-only view.
export function SeparateInterviewerScores({clientId, jobId, record, token, disabled, onAuthError, onAccessDenied}) {
  const [enabled, setEnabled] = useState(false), [loaded, setLoaded] = useState(null), [busy, setBusy] = useState(false), [error, setError] = useState("");
  const sequence = useRef(0), controller = useRef(null), lock = useRef(false);
  const identity = JSON.stringify([clientId, jobId, record.id, record.candidate_kind, record.candidate_id,
    record.revision, record.created_by, record.framework_revision, record.framework, token]);
  const latest = useRef(identity); latest.current = identity;
  const blocked = useRef(Boolean(disabled)); blocked.current = Boolean(disabled);
  const scopeEpoch = useRef({identity, value:0}), disabledEpoch = useRef({disabled:Boolean(disabled), value:0});
  if (scopeEpoch.current.identity !== identity) scopeEpoch.current = {identity, value:scopeEpoch.current.value + 1};
  if (disabled && !disabledEpoch.current.disabled) disabledEpoch.current.value++;
  disabledEpoch.current.disabled = Boolean(disabled);
  useEffect(() => { setEnabled(interviewerUiAllowed(window.location)); }, []);
  useEffect(() => {
    sequence.current++; controller.current?.abort(); controller.current = null; lock.current = false;
    setLoaded(null); setBusy(false); setError("");
    return () => { sequence.current++; controller.current?.abort(); };
  }, [identity, disabled]);
  async function load(offset = 0) {
    if (!enabled || disabled || !token || lock.current) return;
    lock.current = true; setBusy(true); setError(""); setLoaded(null);
    const n = ++sequence.current, abort = new AbortController(); controller.current = abort;
    const epoch = scopeEpoch.current.value, disabledVersion = disabledEpoch.current.value;
    const current = () => n === sequence.current && latest.current === identity && !blocked.current &&
      scopeEpoch.current.value === epoch && disabledEpoch.current.value === disabledVersion;
    try {
      const scope = {owner_id:record.created_by, client_id:clientId, job_id:jobId, interview_id:record.id, candidate_kind:record.candidate_kind};
      const page = await listOwnerInterviewScores(token, scope, record.framework, offset, abort.signal);
      if (current()) setLoaded({identity, epoch, disabledVersion, ...page, offset});
    } catch (err) {
      if (!current()) return;
      setLoaded(null);
      if ([401,403].includes(err.status)) { onAccessDenied?.(); if (err.status === 401) onAuthError?.(err); }
      setError(err.status === 503 ? "Separate interviewer scorecards are disabled or unavailable." :
        [401,403,404].includes(err.status) ? "Separate interviewer scorecards are unavailable for this interview." : "Separate interviewer scorecards could not be loaded. Please retry.");
    } finally {
      if (current()) { lock.current = false; setBusy(false); }
      if (controller.current === abort) controller.current = null;
    }
  }
  if (!enabled) return null;
  const page = !disabled && loaded?.identity === identity && loaded.epoch === scopeEpoch.current.value &&
    loaded.disabledVersion === disabledEpoch.current.value ? loaded : null;
  return <section aria-label="Separate interviewer scorecards">
    <h6>Separate interviewer scorecards</h6>
    <p>Live, separately attributed human ratings on a 1–5 scale. Each entry is a saved version; the same interviewer may have multiple versions. Missing ratings remain unavailable; these are not combined with AI scores or used to make a hiring decision. They are not captured in released shortlist snapshots.</p>
    <button type="button" disabled={disabled || busy || !token} onClick={() => load()}>{busy ? "Loading scorecards…" : "Load separate interviewer scorecards"}</button>
    {busy && <p role="status">Loading separate interviewer scorecards…</p>}{error && <p role="alert">{error}</p>}
    {page && <>{page.items.length === 0 ? <p>No separate interviewer scorecards available.</p> : page.items.map(card => <section key={`${card.assignment_id}:${card.revision}`}>
      <p>Interviewer {card.interviewer_id}; version {card.revision}; recorded {new Date(card.created_at).toLocaleString()}.</p>
      <ul>{record.framework.competencies.map(c => { const evaluation = card.evaluations.find(item => item.competency_name === c.name); return <li key={c.name}><strong>{c.name}:</strong> {evaluation ? `${evaluation.rating} / 5 (interviewer)` : "Not rated"}{evaluation && <><p style={{whiteSpace:"pre-wrap"}}>Evidence: {evaluation.evidence}</p><p style={{whiteSpace:"pre-wrap"}}>Note: {evaluation.note || "None"}</p></>}</li>; })}</ul>
    </section>)}
      <button type="button" disabled={busy || page.offset === 0} onClick={() => load(Math.max(0, page.offset - 25))}>Previous separate scorecards</button>{" "}<button type="button" disabled={busy || !page.has_more} onClick={() => load(page.offset + 25)}>More separate scorecards</button>
    </>}
  </section>;
}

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
  const disabledRef = useRef(Boolean(disabled)); disabledRef.current = Boolean(disabled);
  const scopeEpoch = useRef({scope, value:0}), disabledEpoch = useRef({disabled:Boolean(disabled), value:0});
  if (scopeEpoch.current.scope !== scope) { scopeEpoch.current = {scope, value:scopeEpoch.current.value + 1}; lock.current = false; }
  if (disabled && !disabledEpoch.current.disabled) { disabledEpoch.current.value++; lock.current = false; }
  disabledEpoch.current.disabled = Boolean(disabled);
  const [loaded, setLoaded] = useState(null), [history, setHistory] = useState(null), [busy, setBusy] = useState(""), [error, setError] = useState(""), [denied, setDenied] = useState(false);
  useEffect(() => { sequence.current++; lock.current = false; setLoaded(null); setHistory(null); setBusy(""); setError(""); setDenied(false); return () => { sequence.current++; controller.current?.abort(); }; }, [scope]);
  useEffect(() => { if (!disabled) return; sequence.current++; controller.current?.abort(); lock.current = false; setLoaded(null); setHistory(null); setBusy(""); setError(""); }, [disabled]);
  async function run(label, action) {
    if (lock.current || disabled || denied || !token) return;
    lock.current = true; setBusy(label); setError(""); const n = ++sequence.current, abort = new AbortController(); controller.current = abort;
    const epoch = scopeEpoch.current.value, disabledVersion = disabledEpoch.current.value;
    const current = () => n === sequence.current && scopeRef.current === scope && !disabledRef.current &&
      scopeEpoch.current.value === epoch && disabledEpoch.current.value === disabledVersion;
    try { await action(current, abort.signal, epoch, disabledVersion); }
    catch (err) {
      if (!current()) return;
      if ([401,403,404].includes(err.status)) { setLoaded(null); setHistory(null); setDenied(true); onAccessDenied?.(); if (err.status === 401) onAuthError?.(err); }
      else { setLoaded(null); setHistory(null); }
      setError(err.status === 503 ? "Interview management is disabled or unavailable." : [401,403,404].includes(err.status) ? "Interview access is unavailable. Reload the workspace." : "Interview records could not be loaded. Please retry.");
    } finally { if (current()) { lock.current = false; setBusy(""); } if (controller.current === abort) controller.current = null; }
  }
  async function load(offset = 0) {
    await run("list", async (current, signal, epoch, disabledVersion) => { const page = await listInterviews(clientId, jobId, token, kind, candidateId, offset, signal); if (current()) { setLoaded({scope, epoch, disabledVersion, ...page, offset}); setHistory(null); } });
  }
  async function open(record, offset = 0) {
    await run("history", async (current, signal, epoch, disabledVersion) => { const data = await getInterviewHistory(clientId, jobId, token, record.id, {kind,candidateId}, offset, signal); if (current()) setHistory({scope, epoch, disabledVersion, id:record.id, ...data, offset}); });
  }
  const page = !disabled && loaded?.scope === scope && loaded.epoch === scopeEpoch.current.value && loaded.disabledVersion === disabledEpoch.current.value ? loaded : null;
  return <section aria-label="Interview records">
    <h5>Interview records</h5>
    {shortlistDraft && <p>These are live interview records for draft review. Enhanced releases can capture interview records when the relevant gates are enabled; legacy and previously released snapshots retain only what they captured. Review the selected release before exporting.</p>}
    <p>Human interview evaluations are separate from AI scores; recruiters make decisions.</p>
    <button type="button" disabled={disabled || denied || Boolean(busy) || !token} onClick={() => load()}>{busy === "list" ? "Loading interviews…" : "Load interview records"}</button>
    {busy === "history" && <p role="status">Loading interview history…</p>}{error && <p role="alert">{error}</p>}
    {page && <>{page.interviews.length === 0 ? <p>No interviews recorded.</p> : page.interviews.map(record => <section key={record.id}><InterviewRecordView record={record} />
      <SeparateInterviewerScores clientId={clientId} jobId={jobId} record={record} token={token} disabled={disabled || denied || Boolean(busy)} onAuthError={onAuthError} onAccessDenied={onAccessDenied} />
      <button type="button" disabled={disabled || denied || Boolean(busy)} onClick={() => open(record)}>View interview version history</button>
      {!disabled && history?.scope === scope && history.epoch === scopeEpoch.current.value && history.disabledVersion === disabledEpoch.current.value && history.id === record.id && <div><h6>Version history</h6>{history.versions.length === 0 && <p>No versions available.</p>}{history.versions.map(v => <details key={v.revision}><summary>Version {v.revision}: {v.action}; recruiter {v.actor_id}; {new Date(v.created_at).toLocaleString()}</summary><InterviewRecordView record={v.record} /></details>)}
        <button type="button" disabled={Boolean(busy) || history.offset === 0} onClick={() => open(record, Math.max(0, history.offset - 25))}>Previous interview versions</button>{" "}<button type="button" disabled={Boolean(busy) || !history.has_more} onClick={() => open(record, history.offset + 25)}>More interview versions</button></div>}</section>)}
      <button type="button" disabled={Boolean(busy) || page.offset === 0} onClick={() => load(Math.max(0, page.offset - 25))}>Previous interviews</button>{" "}<button type="button" disabled={Boolean(busy) || !page.has_more} onClick={() => load(page.offset + 25)}>More interviews</button></>}
  </section>;
}
