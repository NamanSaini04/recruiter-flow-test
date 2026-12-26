"use client";
import { useEffect, useRef, useState } from "react";
import { CANDIDATE_TRANSITIONS, getCandidateReview, changeCandidateStage, overrideCandidateScore, getApplicationAssessment } from "./api";
import { withOverrideProvenance } from "./overrideProvenance";

export function CandidateReview({ job, application, token, disabled, onAuthError, onAccessDenied, onStageChanged }) {
  const [state, setState] = useState({ status: "idle" });
  const [stage, setStage] = useState("");
  const [reason, setReason] = useState("");
  const [skill, setSkill] = useState("");
  const [score, setScore] = useState("");
  const [scoreReason, setScoreReason] = useState("");
  const [busy, setBusy] = useState(false);
  const sequence = useRef(0);
  const locked = useRef(false);
  const scope = `${job.client_id}:${job.id}:${application.id}:${token}`;
  const currentScope = useRef(scope);
  currentScope.current = scope;
  const current = state.scope === scope ? state : { status: "idle" };

  useEffect(() => {
    sequence.current += 1; locked.current = false; setBusy(false);
    setState({ status: "idle" }); setStage(""); setReason(""); setSkill(""); setScore(""); setScoreReason("");
    return () => { sequence.current += 1; };
  }, [scope]);

  async function execute(action) {
    if (locked.current || disabled || !token) return;
    locked.current = true; setBusy(true);
    const generation = ++sequence.current;
    const isCurrent = () => sequence.current === generation && currentScope.current === scope;
    try { await action(isCurrent); }
    catch (error) {
      if (!isCurrent()) return;
      if (error.status === 401) {
        // Clear candidate data even if local session cleanup or redirect fails.
        try { onAuthError?.(error); } catch { /* access clearing still runs */ }
        onAccessDenied?.(); return;
      }
      if ([403, 404].includes(error.status)) { onAccessDenied?.(); return; }
      setState({ status: "error", scope, message: error.status === 409
        ? "The application or assessment changed. Reload the review before trying again."
        : "Review could not be confirmed. Reload before trying again." });
    } finally { if (isCurrent()) { locked.current = false; setBusy(false); } }
  }

  async function fetchReview(offset, isCurrent) {
    const review = await getCandidateReview(job.client_id, job.id, application.id, token, offset);
    let assessment = null;
    let assessmentError = false;
    if (review.assessment_id) {
      try {
        const data = await getApplicationAssessment(job.client_id, job.id, application.id, token);
        if (!data || data.assessment.assessment_id !== review.assessment_id) throw new Error("Assessment changed.");
        assessment = data.assessment;
      } catch (error) {
        if ([401, 403, 404].includes(error.status)) throw error;
        assessmentError = true;
      }
    }
    if (!isCurrent()) return;
    if (assessment && review.overrides.some(item => !assessment.assessment_result.competencies.some(c => c.competency_name === item.competency_name))) {
      const error = new Error("Assessment changed."); error.status = 409; throw error;
    }
    const overrides = withOverrideProvenance(review.overrides, review.events, {assessment_id:review.assessment_id}, "apply");
    onStageChanged?.(application.id, review.stage);
    setState({ status: "ready", scope, review:{...review,overrides}, assessment, assessmentError, offset });
  }

  async function load(offset = 0) {
    await execute(async isCurrent => { setState({ status: "loading", scope }); await fetchReview(offset, isCurrent); });
  }
  async function submitStage(event) {
    event.preventDefault();
    if (current.status !== "ready") return;
    await execute(async isCurrent => {
      await changeCandidateStage(job.client_id, job.id, application.id, token, current.review.stage, stage, reason);
      if (!isCurrent()) return;
      setStage(""); setReason(""); await fetchReview(0, isCurrent);
    });
  }
  async function submitScore(event) {
    event.preventDefault();
    if (current.status !== "ready" || !current.assessment || !/^\d+$/.test(score)) return;
    const item = current.assessment.assessment_result.competencies.find(x => x.competency_name === skill);
    if (!item) return;
    const prior = current.review.overrides.find(x => x.competency_name === skill);
    const expected = prior ? prior.score : item.score;
    await execute(async isCurrent => {
      await overrideCandidateScore(job.client_id, job.id, application.id, token, current.assessment.assessment_id, skill, expected, prior?.event_id ?? null, Number(score), scoreReason);
      if (!isCurrent()) return;
      setScore(""); setScoreReason(""); await fetchReview(0, isCurrent);
    });
  }
  const review = current.review;
  return <section aria-label="Recruiter review" style={{ marginTop: 16 }}>
    <h4>Recruiter review</h4>
    <p>Recruiters make decisions. Manual scores do not change the original AI assessment or its evidence.</p>
    <p>Shortlist is a selection stage; releasing a shortlist is a separate action in shortlist management.</p>
    <button type="button" disabled={busy || disabled || !token} onClick={() => load(0)}>{busy ? "Loading review..." : "Load or refresh review"}</button>
    {current.status === "error" && <p role="alert">{current.message}</p>}
    {current.status === "ready" && <>
      <p>Current stage: {review.stage}</p>
      {CANDIDATE_TRANSITIONS[review.stage].length > 0 ? <form onSubmit={submitStage}>
        <label>Next stage<select value={stage} onChange={e => setStage(e.target.value)} required disabled={busy || disabled}>
          <option value="">Select a stage</option>{CANDIDATE_TRANSITIONS[review.stage].map(x => <option key={x}>{x}</option>)}
        </select></label>
        <label>Stage change reason<textarea value={reason} onChange={e => setReason(e.target.value)} required maxLength={1000} disabled={busy || disabled} /></label>
        <button disabled={busy || disabled}>Save stage change</button>
      </form> : <p>This stage is final.</p>}
      {current.assessmentError && <p role="alert">Assessment unavailable or changed. Reload before overriding a score.</p>}
      {!current.review.assessment_id && <p>No saved assessment is available for a score override.</p>}
      {current.review.assessment_id && <div>
        <p>Recruiter-adjusted overall score: {review.adjusted_overall_score === null ? "Not available — evidence is incomplete" : `${review.adjusted_overall_score} / 100`}</p>
        <p>Adjusted score coverage: {review.adjusted_coverage}%</p>
        <p>Calculated from the captured competency weights and current manual overrides; the original AI score remains unchanged.</p>
      </div>}
      {review.overrides.length > 0 && <div role="region" aria-label="Current manual scores"><strong>Current manual scores</strong>
        <ul>{review.overrides.map(item => { const original = current.assessment?.assessment_result.competencies.find(c => c.competency_name === item.competency_name); return <li key={item.competency_name}>{item.competency_name}: {item.score} / 100. Original AI score: {original?.score == null ? "Not available" : `${original.score} / 100`}. {item.event ? <>Reason: {item.event.reason}. Recruiter: {item.event.actor_id}. {new Date(item.event.created_at).toLocaleString()} (audit event {item.event_id}).</> : <>Audit event {item.event_id} is not on this history page; load another page to review its reason and author.</>}</li>; })}</ul>
        <p>These do not replace the AI scorecard.</p></div>}
      {current.assessment && <form onSubmit={submitScore}>
        <label>Competency<select value={skill} onChange={e => setSkill(e.target.value)} required disabled={busy || disabled}>
          <option value="">Select a competency</option>{current.assessment.assessment_result.competencies.map(x => <option key={x.competency_name}>{x.competency_name}</option>)}
        </select></label>
        {skill && (() => {
          const original = current.assessment.assessment_result.competencies.find(x => x.competency_name === skill);
          const manual = review.overrides.find(x => x.competency_name === skill);
          return <p>Original AI score: {original?.score ?? "Not available"}. Current manual score: {manual ? manual.score : "None"}.</p>;
        })()}
        <label>Manual score (0–100)<input type="number" min="0" max="100" step="1" value={score} onChange={e => setScore(e.target.value)} required disabled={busy || disabled} /></label>
        <label>Override reason<textarea value={scoreReason} onChange={e => setScoreReason(e.target.value)} required maxLength={1000} disabled={busy || disabled} /></label>
        <button disabled={busy || disabled}>Save score override</button>
      </form>}
      <h5>Review history</h5>
      {review.events.length === 0 ? <p>No review decisions recorded.</p> : <ol>{review.events.map(event => <li key={event.id}>
        {event.action === "stage" ? "Stage" : `Score: ${event.competency_name} (assessment ${event.assessment_id})`}: {event.previous_value ?? "Not available"} → {event.updated_value}. Reason: {event.reason}. Recruiter: {event.actor_id}. {new Date(event.created_at).toLocaleString()}
      </li>)}</ol>}
      <button type="button" disabled={busy || current.offset === 0} onClick={() => load(Math.max(0, current.offset - 50))}>Previous history</button>{" "}
      <button type="button" disabled={busy || !review.has_more} onClick={() => load(current.offset + 50)}>More history</button>
    </>}
  </section>;
}
