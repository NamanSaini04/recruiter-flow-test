"use client";

import { useEffect, useRef, useState } from "react";
import { assessmentProvenance } from "./assessmentProvenance";
import { generateHuntAssessment, getHuntAssessment, getHuntAssessmentHistory, overrideHuntScore } from "./api";
import { withOverrideProvenance } from "./overrideProvenance";
import { assessmentAttemptStore } from "./assessmentAttempts";

// These assessments use only separately supplied evidence, never discovery metadata.
export function HuntAssessment({ job, candidate, token, disabled, onRun }) {
  const [evidence, setEvidence] = useState("");
  const [attested, setAttested] = useState(false), [notSnippet, setNotSnippet] = useState(false);
  const [snapshot, setSnapshot] = useState(null), [status, setStatus] = useState(""), [error, setError] = useState("");
  const [versions, setVersions] = useState(null);
  const [checkedLatest, setCheckedLatest] = useState(false), [acceptNewAttempt, setAcceptNewAttempt] = useState(false);
  const [terminalAttempt, setTerminalAttempt] = useState(false);
  const [skill, setSkill] = useState(""), [score, setScore] = useState(""), [reason, setReason] = useState("");
  const attempt = useRef(null), generation = useRef(0);
  const recoveryStore = useRef(null), [recovery, setRecovery] = useState({ status: "loading" });
  const scope = `${job.owner_id}:${job.client_id}:${job.id}:${candidate.id}:${token}`;
  const scopeRef = useRef(scope); scopeRef.current = scope;
  useEffect(() => {
    let cancelled = false;
    generation.current++; attempt.current = null; setEvidence(""); setAttested(false); setNotSnippet(false);
    recoveryStore.current = null; setRecovery({ status: "loading", scope });
    setSnapshot(null); setVersions(null); setStatus(""); setError(""); setSkill(""); setScore(""); setReason(""); setCheckedLatest(false); setAcceptNewAttempt(false); setTerminalAttempt(false);
    assessmentAttemptStore({ ownerId: job.owner_id, clientId: job.client_id, jobId: job.id, candidateId: candidate.id, kind: "hunt" }).then(store => {
      const existing = store.read();
      if (cancelled || scopeRef.current !== scope) return;
      recoveryStore.current = store; attempt.current = existing ? { id: existing, evidence: null } : null; setRecovery({ status: "ready", scope });
    }).catch(() => { if (!cancelled && scopeRef.current === scope) setRecovery({ status: "error", scope }); });
    return () => { cancelled = true; generation.current++; };
  }, [scope]);

  async function run(label, action) {
    const version = generation.current;
    await onRun(async parentCurrent => {
      const current = () => parentCurrent() && generation.current === version && scopeRef.current === scope;
      if (!current()) return;
      setStatus(label); setError("");
      try { await action(current); }
      catch (err) {
        if (!current()) return;
        if ([401, 403, 404, 503].includes(err.status)) throw err;
        if (label === "generating") setTerminalAttempt(err.status === 409 && err.message === "Assessment request failed before dispatch. Reload before starting a new attempt.");
        setSnapshot(null);
        setError(err.status === 409
          ? "The assessment or request changed or is still pending. Load the assessment before retrying."
          : "The assessment action could not be confirmed. Load the assessment to check and retry when available.");
      } finally { if (current()) setStatus(""); }
    });
  }
  async function load(offset = 0, assessmentId = null) {
    await run("loading", async current => {
      setSnapshot(null);
      const data = await getHuntAssessment(job.client_id, job.id, candidate.id, token, offset, assessmentId);
      if (!current()) return;
      if (!assessmentId && attempt.current && data.assessment?.assessment_id === attempt.current.id) {
        try { recoveryStore.current.clear(attempt.current.id); } catch { setRecovery({ status: "error", scope }); throw new Error("Request recovery is unavailable."); }
        attempt.current = null; setEvidence(""); setAttested(false); setNotSnippet(false); setCheckedLatest(false); setAcceptNewAttempt(false); setTerminalAttempt(false);
      } else if (!assessmentId && attempt.current) { setCheckedLatest(true); setAcceptNewAttempt(false); }
      setSnapshot({ ...data, overrides:withOverrideProvenance(data.overrides,data.events,data.assessment,"hunt"), offset, selectedId: assessmentId });
    });
  }
  async function loadVersions(offset = 0) {
    await run("loading", async current => {
      const data = await getHuntAssessmentHistory(job.client_id, job.id, candidate.id, token, offset);
      if (current()) setVersions({ ...data, offset });
    });
  }
  async function generate(e) {
    e.preventDefault();
    if (disabled || recovery.scope !== scope || recovery.status !== "ready" || !attested || !notSnippet || !evidence.trim()) return;
    try {
      if (attempt.current) {
        if (recoveryStore.current.read() !== attempt.current.id) throw new Error();
        if (attempt.current.evidence === null) attempt.current = { ...attempt.current, evidence };
      } else attempt.current = { id: recoveryStore.current.reserve(), evidence };
    } catch { setRecovery({ status: "error", scope }); return; }
    const currentAttempt = attempt.current;
    setCheckedLatest(false); setAcceptNewAttempt(false); setTerminalAttempt(false);
    await run("generating", async current => {
      setSnapshot(null);
      const created = await generateHuntAssessment(job.client_id, job.id, candidate.id, token, currentAttempt.id, currentAttempt.evidence, true, true);
      if (!current()) return;
      const data = await getHuntAssessment(job.client_id, job.id, candidate.id, token);
      if (!current()) return;
      if (!data.assessment || data.assessment.assessment_id !== created.assessment.assessment_id) throw new Error("Assessment changed.");
      try { recoveryStore.current.clear(currentAttempt.id); }
      catch { setRecovery({ status: "error", scope }); throw new Error("Request recovery is unavailable."); }
      attempt.current = null; setEvidence(""); setAttested(false); setNotSnippet(false);
      setCheckedLatest(false); setAcceptNewAttempt(false); setTerminalAttempt(false);
      setSnapshot({ ...data, overrides:withOverrideProvenance(data.overrides,data.events,data.assessment,"hunt"), offset: 0, selectedId: null }); setVersions(null);
    });
  }
  async function override(e) {
    e.preventDefault();
    if (!snapshot?.assessment || snapshot.selectedId || !snapshot.is_latest || !/^\d+$/.test(score)) return;
    const original = snapshot.assessment.assessment_result.competencies.find(x => x.competency_name === skill);
    const previous = snapshot.overrides.find(x => x.competency_name === skill);
    if (!original) return;
    const assessmentId = snapshot.assessment.assessment_id;
    await run("saving", async current => {
      await overrideHuntScore(job.client_id, job.id, candidate.id, token, assessmentId, skill, previous?.score ?? original.score, previous?.event_id ?? null, Number(score), reason);
      if (!current()) return;
      setSnapshot(null);
      const data = await getHuntAssessment(job.client_id, job.id, candidate.id, token);
      if (!current()) return;
      if (data.assessment?.assessment_id !== assessmentId) throw new Error("Assessment changed.");
      setSnapshot({ ...data, overrides:withOverrideProvenance(data.overrides,data.events,data.assessment,"hunt"), offset: 0, selectedId: null }); setSkill(""); setScore(""); setReason("");
    });
  }
  const assessment = snapshot?.assessment;
  return <section aria-label="Independent HUNT assessment" style={{ marginTop: 16 }}>
    <h5>Independent HUNT assessment</h5>
    <p>Provide separate job-relevant evidence. Search results, profile titles, URLs and linked applications are not automatically used as evidence. The source is recruiter-attested and not independently verified. Recruiters make hiring decisions.</p>
    <p>Candidate assessment generation is currently unavailable pending privacy and authorization verification. Previously saved assessments remain available for recruiter review.</p>
    <form onSubmit={generate}>
      <label>Recruiter-supplied evidence<textarea required maxLength={10000} value={evidence} disabled={disabled || attempt.current?.evidence != null} onChange={e => setEvidence(e.target.value)} /></label>
      <label><input type="checkbox" checked={attested} disabled={disabled || attempt.current?.evidence != null} onChange={e => setAttested(e.target.checked)} /> I attest this is separately supplied, job-relevant evidence for this candidate.</label>
      <label><input type="checkbox" checked={notSnippet} disabled={disabled || attempt.current?.evidence != null} onChange={e => setNotSnippet(e.target.checked)} /> I confirm this evidence is not a search snippet or profile title.</label>
      <button disabled={disabled || recovery.scope !== scope || recovery.status !== "ready" || !evidence.trim() || !attested || !notSnippet}>{attempt.current ? "Retry HUNT assessment" : "Generate HUNT assessment"}</button>
    </form>
    {recovery.scope === scope && recovery.status === "error" && <p role="alert">Assessment request recovery is unavailable. Enable browser session storage and reload before generating.</p>}
    {attempt.current && <div><p>A request ID is saved for this recruiter and profile in this browser tab. Retry uses the same ID. A previous request might still complete; a request that remains pending requires operator reconciliation.</p>
      {attempt.current.evidence === null && <p>Re-enter the exact evidence supplied with the saved request. Evidence is never stored in the browser; the server checks it matches before retrying.</p>}
      {attempt.current.evidence !== null && <button type="button" disabled={disabled} onClick={() => { attempt.current = { id: attempt.current.id, evidence: null }; setEvidence(""); setAttested(false); setNotSnippet(false); setCheckedLatest(false); setAcceptNewAttempt(false); setTerminalAttempt(false); }}>Re-enter evidence for saved request</button>}
      {terminalAttempt && <p>The service confirmed this request failed before dispatch. Load the latest assessment before starting a new request.</p>}
      {terminalAttempt && checkedLatest && <><label><input type="checkbox" checked={acceptNewAttempt} disabled={disabled} onChange={e => setAcceptNewAttempt(e.target.checked)} /> I checked the latest HUNT assessment before starting a new request.</label>{" "}
        <button type="button" disabled={disabled || recovery.status !== "ready" || !acceptNewAttempt} onClick={() => { try { recoveryStore.current.clear(attempt.current.id); attempt.current = null; setCheckedLatest(false); setAcceptNewAttempt(false); setTerminalAttempt(false); } catch { setRecovery({ status: "error", scope }); } }}>Start a new HUNT assessment request</button></>}
    </div>}
    <button type="button" disabled={disabled} onClick={() => load(0)}>Load HUNT assessment</button>
    {" "}<button type="button" disabled={disabled} onClick={() => loadVersions(0)}>Load HUNT assessment versions</button>
    {versions && <div><p>Saved HUNT assessment versions</p><ul>{versions.assessments.map(v => <li key={v.assessment_id}><button type="button" disabled={disabled} onClick={() => load(0, v.assessment_id)}>View {new Date(v.generated_at).toLocaleString()} ({v.assessment_id})</button></li>)}</ul>
      <button type="button" disabled={disabled || versions.offset === 0} onClick={() => loadVersions(Math.max(0, versions.offset - 25))}>Previous HUNT versions</button>{" "}
      <button type="button" disabled={disabled || !versions.has_more} onClick={() => loadVersions(versions.offset + 25)}>More HUNT versions</button></div>}
    {status && <p role="status">{status === "generating" ? "Generating HUNT assessment..." : status === "saving" ? "Saving score override..." : "Loading HUNT assessment..."}</p>}
    {error && <p role="alert">{error}</p>}
    {!snapshot && !status && !error && <p>Assessment status and missing evidence have not been loaded. Load the assessment to review them.</p>}
    {snapshot && !assessment && <p>No saved HUNT assessment is available.</p>}
    {assessment && <div>
      <p><strong>{assessmentProvenance(assessment.model_id)}</strong></p>
      {(snapshot.selectedId || !snapshot.is_latest) && <p>Historical assessment view. Load the latest assessment to record an override.</p>}
      <p>Evidence source: recruiter-attested and not independently verified.</p>
      <p>Assessment version {assessment.version}; generated {new Date(assessment.generated_at).toLocaleString()} for recruiter {assessment.generated_by}. Model: {assessment.model_id}; rubric: {assessment.rubric_version}.</p>
      <p>Supplied evidence: <span style={{ whiteSpace: "pre-wrap" }}>{assessment.evidence_text}</span></p>
      <p>Original overall score: {assessment.overall_score === null ? "Not available — evidence is incomplete" : `${assessment.overall_score} / 100`}; original coverage: {assessment.coverage}%.</p>
      <p>Recruiter-adjusted overall score: {snapshot.adjusted_overall_score === null ? "Not available" : `${snapshot.adjusted_overall_score} / 100`}; adjusted coverage: {snapshot.adjusted_coverage}%.</p>
      <p>Overrides are human decisions and do not change the original assessment or evidence.</p>
      {assessment.assessment_result.competencies.map(item => <section key={item.competency_name}>
        <h6>{item.competency_name} ({snapshot.framework.competencies.find(c => c.name === item.competency_name).weight}% weight)</h6>
        <p>Original score: {item.score === null ? "Not available" : `${item.score} / 100`}. Rationale: {item.rationale}</p>
        {(() => { const manual = snapshot.overrides.find(o => o.competency_name === item.competency_name); return <p>Recruiter override: {manual ? `${manual.score} / 100` : "None"}. {manual && (manual.event ? <>Reason: {manual.event.reason}. Recruiter: {manual.event.actor_id}. {new Date(manual.event.created_at).toLocaleString()} (audit event {manual.event_id}).</> : <>Audit event {manual.event_id} is not on this history page; load another page to review its reason and author.</>)}</p>; })()}
        <strong>Supporting evidence</strong>
        {item.evidence.length ? <ul>{item.evidence.map((item, index) => <li key={index}>Recruiter-supplied, unverified: “{item.quote}”</li>)}</ul> : <p>No supporting evidence provided.</p>}
        <strong>Missing information</strong>{item.missing_evidence.length ? <ul>{item.missing_evidence.map((x, i) => <li key={i}>{x}</li>)}</ul> : <p>None reported.</p>}
      </section>)}
      {!snapshot.selectedId && snapshot.is_latest && <form onSubmit={override}>
        <label>Competency to override<select required value={skill} disabled={disabled} onChange={e => setSkill(e.target.value)}><option value="">Select competency</option>{assessment.assessment_result.competencies.map(x => <option key={x.competency_name}>{x.competency_name}</option>)}</select></label>
        <label>Override score<input type="number" min="0" max="100" step="1" required value={score} disabled={disabled} onChange={e => setScore(e.target.value)} /></label>
        <label>Override reason<textarea required maxLength={1000} value={reason} disabled={disabled} onChange={e => setReason(e.target.value)} /></label>
        <button disabled={disabled}>Save HUNT score override</button>
      </form>}
      <h6>HUNT score history</h6>
      {snapshot.events.length ? <ol>{snapshot.events.map(event => <li key={event.id}>Assessment {event.assessment_id}, {event.competency_name}: {event.previous_value ?? "Not available"} → {event.updated_value}. Reason: {event.reason}. Recruiter: {event.actor_id}. {new Date(event.created_at).toLocaleString()}</li>)}</ol> : <p>No score overrides on this page.</p>}
      <button type="button" disabled={disabled || snapshot.offset === 0} onClick={() => load(Math.max(0, snapshot.offset - 50), snapshot.selectedId)}>Previous score history</button>{" "}
      <button type="button" disabled={disabled || !snapshot.has_more} onClick={() => load(snapshot.offset + 50, snapshot.selectedId)}>More score history</button>
    </div>}
  </section>;
}
