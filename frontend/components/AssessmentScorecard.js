"use client";

import { useEffect, useRef, useState } from "react";
import { getApplicationAssessment } from "./api";

export function AssessmentScorecard({ clientId, jobId, applicationId, token, disabled, onAuthError }) {
  const [state, setState] = useState({ status: "idle" });
  const sequence = useRef(0);
  const locked = useRef(false);
  const scope = `${clientId}:${jobId}:${applicationId}:${token}`;
  const currentScope = useRef(scope);
  currentScope.current = scope;
  const visible = state.scope === scope ? state : { status: "idle" };

  useEffect(() => {
    sequence.current += 1;
    locked.current = false;
    setState({ status: "idle" });
    return () => { sequence.current += 1; };
  }, [clientId, jobId, applicationId, token]);

  async function load() {
    if (locked.current || disabled || !token) return;
    locked.current = true;
    const current = ++sequence.current;
    setState({ status: "loading", scope });
    try {
      const data = await getApplicationAssessment(clientId, jobId, applicationId, token);
      if (sequence.current !== current || currentScope.current !== scope) return;
      setState(data ? { status: "ready", data, scope } : { status: "empty", scope });
    } catch (error) {
      if (sequence.current !== current || currentScope.current !== scope) return;
      if (error.status === 401) onAuthError?.(error);
      setState({ status: "error", scope, message: [401, 403, 404].includes(error.status)
        ? "Assessment access is unavailable. Refresh or sign in again."
        : "Could not load the assessment. Please try again." });
    } finally {
      if (sequence.current === current && currentScope.current === scope) locked.current = false;
    }
  }

  const { assessment, framework } = visible.data || {};
  return (
    <section aria-label="Candidate assessment" style={{ marginTop: 16 }}>
      <button type="button" onClick={load} disabled={disabled || !token || visible.status === "loading"}>
        {visible.status === "loading" ? "Loading assessment..." : visible.status === "ready" ? "Refresh assessment" : "Load assessment"}
      </button>
      {visible.status === "loading" && <p role="status">Loading assessment...</p>}
      {visible.status === "empty" && <p>No saved assessment is available for this application.</p>}
      {visible.status === "error" && <p role="alert">{visible.message}</p>}
      {visible.status === "ready" && <div>
        <h4>Assessment scorecard</h4>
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
              {e.source === "cv" ? "CV" : `Screening question ${e.question_id}`}: “{e.quote}”
            </li>)}</ul> : <p>No supporting evidence provided.</p>}
            <strong>Missing information</strong>
            {item.missing_evidence.length ? <ul>{item.missing_evidence.map((e, i) => <li key={i}>{e}</li>)}</ul> : <p>None reported.</p>}
          </section>;
        })}
      </div>}
    </section>
  );
}
