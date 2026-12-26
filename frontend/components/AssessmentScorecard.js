"use client";

import { useEffect, useRef, useState } from "react";
import { generateApplicationAssessment, getApplicationAssessment, getApplicationAssessmentHistory } from "./api";
import { assessmentAttemptStore } from "./assessmentAttempts";
import { assessmentProvenance } from "./assessmentProvenance";
import { capturedScreeningQuestion } from "./screeningCitation";

export function AssessmentScorecard({ ownerId, clientId, jobId, applicationId, token, disabled, onAuthError, onAccessDenied, onGenerationStateChange }) {
  const [state, setState] = useState({ status: "idle" });
  const [versions, setVersions] = useState(null);
  const [checkedLatest, setCheckedLatest] = useState(false), [acceptNewAttempt, setAcceptNewAttempt] = useState(false);
  const [terminalAttempt, setTerminalAttempt] = useState(false);
  const sequence = useRef(0);
  const locked = useRef(false);
  const attempt = useRef(null);
  const recoveryStore = useRef(null);
  const [recovery, setRecovery] = useState({ status: "loading" });
  const activeGeneration = useRef(null), generationCallback = useRef(onGenerationStateChange);
  generationCallback.current = onGenerationStateChange;
  const scope = `${ownerId}:${clientId}:${jobId}:${applicationId}:${token}`;
  const currentScope = useRef(scope);
  currentScope.current = scope;
  const visible = state.scope === scope ? state : { status: "idle" };

  useEffect(() => {
    let cancelled = false;
    sequence.current += 1;
    locked.current = false;
    attempt.current = null;
    recoveryStore.current = null; setRecovery({ status: "loading", scope });
    setCheckedLatest(false); setAcceptNewAttempt(false); setTerminalAttempt(false);
    setState({ status: "idle" });
    setVersions(null);
    assessmentAttemptStore({ ownerId, clientId, jobId, candidateId: applicationId, kind: "apply" }).then(store => {
      const existing = store.read();
      if (cancelled || currentScope.current !== scope) return;
      recoveryStore.current = store; attempt.current = existing; setRecovery({ status: "ready", scope });
    }).catch(() => { if (!cancelled && currentScope.current === scope) setRecovery({ status: "error", scope }); });
    return () => {
      cancelled = true;
      sequence.current += 1;
      if (activeGeneration.current) {
        const run = activeGeneration.current; activeGeneration.current = null;
        generationCallback.current?.(false, run);
      }
    };
  }, [ownerId, clientId, jobId, applicationId, token]);

  async function load(assessmentId = null) {
    if (locked.current || disabled || !token) return;
    locked.current = true;
    const current = ++sequence.current;
    setState({ status: "loading", scope });
    try {
      const data = await getApplicationAssessment(clientId, jobId, applicationId, token, assessmentId);
      if (sequence.current !== current || currentScope.current !== scope) return;
      if (!assessmentId && attempt.current && data?.assessment.assessment_id === attempt.current) {
        try { recoveryStore.current.clear(attempt.current); } catch { setRecovery({ status: "error", scope }); throw new Error("Request recovery is unavailable."); }
        attempt.current = null; setCheckedLatest(false); setAcceptNewAttempt(false); setTerminalAttempt(false);
      } else if (!assessmentId && attempt.current) { setCheckedLatest(true); setAcceptNewAttempt(false); }
      setState(data ? { status: "ready", data, scope, historical: Boolean(assessmentId) } : { status: "empty", scope });
    } catch (error) {
      if (sequence.current !== current || currentScope.current !== scope) return;
      if (error.status === 401) onAuthError?.(error);
      if ([401, 403, 404].includes(error.status)) { setVersions(null); attempt.current = null; setCheckedLatest(false); setAcceptNewAttempt(false); }
      if ([401, 403, 404].includes(error.status) && onAccessDenied) { onAccessDenied(); return; }
      setState({ status: "error", scope, message: [401, 403, 404].includes(error.status)
        ? "Assessment access is unavailable. Refresh or sign in again."
        : "Could not load the assessment. Please try again." });
    } finally {
      if (sequence.current === current && currentScope.current === scope) locked.current = false;
    }
  }

  async function loadVersions(offset = 0) {
    if (locked.current || disabled || !token) return;
    locked.current = true;
    setCheckedLatest(false); setAcceptNewAttempt(false);
    const current = ++sequence.current;
    setState({ status: "history-loading", scope });
    try {
      const data = await getApplicationAssessmentHistory(clientId, jobId, applicationId, token, offset);
      if (sequence.current !== current || currentScope.current !== scope) return;
      setVersions({ ...data, offset, scope });
      setState({ status: "idle", scope });
    } catch (error) {
      if (sequence.current !== current || currentScope.current !== scope) return;
      if (error.status === 401) onAuthError?.(error);
      setVersions(null);
      if ([401, 403, 404].includes(error.status)) { attempt.current = null; setCheckedLatest(false); setAcceptNewAttempt(false); }
      if ([401, 403, 404].includes(error.status) && onAccessDenied) { onAccessDenied(); return; }
      setState({ status: "error", scope, message: [401, 403, 404].includes(error.status) ? "Assessment access is unavailable. Refresh or sign in again." : "Could not load assessment versions. Please try again." });
    } finally { if (sequence.current === current && currentScope.current === scope) locked.current = false; }
  }

  async function generate() {
    if (locked.current || disabled || !token || recovery.scope !== scope || recovery.status !== "ready") return;
    try {
      if (attempt.current) { if (recoveryStore.current.read() !== attempt.current) throw new Error(); }
      else attempt.current = recoveryStore.current.reserve();
    } catch { setRecovery({ status: "error", scope }); return; }
    locked.current = true;
    setCheckedLatest(false); setAcceptNewAttempt(false);
    setTerminalAttempt(false);
    const run = Symbol("assessment generation");
    activeGeneration.current = run;
    generationCallback.current?.(true, run);
    const current = ++sequence.current;
    setState({ status: "generating", scope });
    try {
      const created = await generateApplicationAssessment(clientId, jobId, applicationId, token, attempt.current);
      if (sequence.current !== current || currentScope.current !== scope) return;
      const data = await getApplicationAssessment(clientId, jobId, applicationId, token);
      if (sequence.current !== current || currentScope.current !== scope) return;
      if (!data || data.assessment.assessment_id !== created.assessment.assessment_id) throw new Error("Saved assessment unavailable or changed.");
      try { recoveryStore.current.clear(attempt.current); }
      catch { setRecovery({ status: "error", scope }); throw new Error("Request recovery is unavailable."); }
      attempt.current = null;
      setCheckedLatest(false); setAcceptNewAttempt(false); setTerminalAttempt(false);
      setVersions(null);
      setState({ status: "ready", data, scope });
    } catch (error) {
      if (sequence.current !== current || currentScope.current !== scope) return;
      if (error.status === 401) onAuthError?.(error);
      setTerminalAttempt(error.status === 409 && error.message === "Assessment request failed before dispatch. Reload before starting a new attempt.");
      if ([401, 403, 404].includes(error.status)) { setVersions(null); attempt.current = null; setCheckedLatest(false); setAcceptNewAttempt(false); }
      if ([401, 403, 404].includes(error.status) && onAccessDenied) { onAccessDenied(); return; }
      setState({ status: "error", scope, message: [401, 403, 404].includes(error.status)
        ? "Assessment access is unavailable. Refresh or sign in again."
        : "Assessment generation could not be confirmed. Load the assessment to check; retry uses the saved request ID." });
    } finally {
      if (sequence.current === current && currentScope.current === scope) locked.current = false;
      if (activeGeneration.current === run) { activeGeneration.current = null; generationCallback.current?.(false, run); }
    }
  }

  const { assessment, framework } = visible.data || {};
  return (
    <section aria-label="Candidate assessment" style={{ marginTop: 16 }}>
      <button type="button" onClick={() => load()} disabled={disabled || !token || ["loading", "generating", "history-loading"].includes(visible.status)}>
        {visible.status === "loading" ? "Loading assessment..." : visible.status === "ready" ? "Refresh assessment" : "Load assessment"}
      </button>
      {" "}<button type="button" onClick={generate} disabled={disabled || !token || recovery.scope !== scope || recovery.status !== "ready" || ["loading", "generating", "history-loading"].includes(visible.status)}>
        {visible.status === "generating" ? "Generating assessment..." : "Generate assessment"}
      </button>
      {" "}<button type="button" onClick={() => loadVersions()} disabled={disabled || !token || ["loading", "generating", "history-loading"].includes(visible.status)}>Load assessment versions</button>
      <p>Candidate assessment generation is currently unavailable pending privacy and authorization verification. Previously saved assessments remain available for recruiter review.</p>
      {recovery.scope === scope && recovery.status === "error" && <p role="alert">Assessment request recovery is unavailable. Enable browser session storage and reload before generating.</p>}
      {attempt.current && <div><p>A request ID is saved for this recruiter and application in this browser tab. Retry uses that same ID. A previous request might still complete; a request that remains pending requires operator reconciliation. Load the latest assessment before intentionally starting a new request.</p>
        {terminalAttempt && <p>The service confirmed this request failed before dispatch. Load the latest assessment before starting a new request.</p>}
        {terminalAttempt && checkedLatest && <><label><input type="checkbox" checked={acceptNewAttempt} disabled={disabled || ["loading", "generating", "history-loading"].includes(visible.status)} onChange={e => setAcceptNewAttempt(e.target.checked)} /> I checked the latest assessment before starting a new request.</label>{" "}
          <button type="button" disabled={disabled || recovery.status !== "ready" || ["loading", "generating", "history-loading"].includes(visible.status) || !acceptNewAttempt} onClick={() => { try { recoveryStore.current.clear(attempt.current); attempt.current = null; setCheckedLatest(false); setAcceptNewAttempt(false); setTerminalAttempt(false); } catch { setRecovery({ status: "error", scope }); } }}>Start a new assessment request</button></>}
      </div>}
      {versions?.scope === scope && <div><p>Saved application assessment versions</p><ul>{versions.assessments.map(v => <li key={v.assessment_id}><button type="button" disabled={disabled || ["loading", "generating", "history-loading"].includes(visible.status)} onClick={() => load(v.assessment_id)}>View {new Date(v.generated_at).toLocaleString()} ({v.assessment_id})</button></li>)}</ul>
        <button type="button" disabled={disabled || ["loading", "generating", "history-loading"].includes(visible.status) || versions.offset === 0} onClick={() => loadVersions(Math.max(0, versions.offset - 25))}>Previous assessment versions</button>{" "}
        <button type="button" disabled={disabled || ["loading", "generating", "history-loading"].includes(visible.status) || !versions.has_more} onClick={() => loadVersions(versions.offset + 25)}>More assessment versions</button></div>}
      {visible.status === "loading" && <p role="status">Loading assessment...</p>}
      {visible.status === "idle" && <p>Assessment status and missing evidence have not been loaded. Load the assessment to review them.</p>}
      {visible.status === "generating" && <p role="status">Generating assessment for this application...</p>}
      {visible.status === "history-loading" && <p role="status">Loading assessment versions...</p>}
      {visible.status === "empty" && <p>No saved assessment is available for this application.</p>}
      {visible.status === "error" && <p role="alert">{visible.message}</p>}
      {visible.status === "ready" && <div>
        <h4>Assessment scorecard</h4>
        <p><strong>{assessmentProvenance(assessment.model_id)}</strong></p>
        <p>Captured screening questionnaire revision: {assessment.screening_revision}.</p>
        {visible.historical && <p>Historical assessment view. Candidate review and overrides apply to the latest assessment.</p>}
        <p>AI recommendations require recruiter review. Humans make hiring decisions.</p>
        <p>Overall score: {assessment.overall_score === null ? "Not available — evidence is incomplete" : `${assessment.overall_score} / 100`}</p>
        <p>Evidence coverage: {assessment.coverage}%</p>
        {assessment.assessment_result.competencies.map(item => {
          const competency = framework.competencies.find(c => c.name === item.competency_name);
          return <section key={item.competency_name} style={{ marginTop: 16 }}>
            <h5>{item.competency_name} ({competency.weight}% weight)</h5>
            <p>Score: {item.score === null ? "Not available" : `${item.score} / 100`}</p>
            <p>Rationale: {item.rationale}</p>
            <strong>Supporting evidence</strong>
            {item.evidence.length ? <ul>{item.evidence.map((e, i) => <li key={i}>
              {e.source === "cv" ? "Submitted CV" : `Screening question ${e.question_id}`}: “{e.quote}”
              {e.source === "screening" && <p>Captured question: {capturedScreeningQuestion(visible.data.screeningQuestions, e, item.competency_name) ?? "Unavailable for this citation."}</p>}
            </li>)}</ul> : <p>No supporting evidence provided.</p>}
            <strong>Missing information</strong>
            {item.missing_evidence.length ? <ul>{item.missing_evidence.map((e, i) => <li key={i}>{e}</li>)}</ul> : <p>None reported.</p>}
          </section>;
        })}
      </div>}
    </section>
  );
}
