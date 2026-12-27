"use client";

import { useEffect, useRef, useState } from "react";
import { getJobApplications, listHunt } from "./api";
import { comparisonCriteriaDiffer, loadComparison, observedComparisonScope } from "./comparisonData";
import { getScorePreview } from "./scorePreview";
import { assessmentProvenance } from "./assessmentProvenance";
import { capturedScreeningQuestion } from "./screeningCitation";
import { PsychometricCandidateResults } from "./PsychometricResults";
import { InterviewCandidateResults } from "./InterviewResults";
import { ComparisonRadar } from "./ComparisonRadar";
import { ComparisonOverlay } from "./ComparisonOverlay";
import { comparisonTotals } from "./comparisonTotals";

const MAX_SELECTED = 4;
const REQUEST_TIMEOUT_MS = 15000;
const score = value => value === null ? "Not available" : `${value} / 100`;
const candidateKey = candidate => `${candidate.kind}:${candidate.id}`;

function ScoreMeter({ value, label }) {
  // Missing scores have no bar; a genuine zero remains a visible value.
  if (!Number.isInteger(value) || value < 0 || value > 100) return null;
  return <meter className="comparison-score-meter" min={0} max={100} value={value}
    aria-label={label} aria-valuetext={`${value} out of 100`}>{value} / 100</meter>;
}

function TableScrollControls({ regionRef, regionId, label }) {
  function scroll(direction) {
    const region = regionRef.current;
    if (region) region.scrollBy({ left: direction * Math.max(160, Math.floor(region.clientWidth * 0.7)), behavior: "auto" });
  }
  return <div className="comparison-scroll-controls" role="group" aria-label={`${label} column controls`}>
    <button type="button" aria-label={`Scroll ${label} left`} aria-controls={regionId} onClick={() => scroll(-1)}>← Scroll left</button>
    <button type="button" aria-label={`Scroll ${label} right`} aria-controls={regionId} onClick={() => scroll(1)}>Scroll right →</button>
  </div>;
}

// Each column is a separate assessed record. Linked HUNT/APPLY records are
// not merged: their recruiter-asserted identity link is not independently verified.
export function CandidateComparison({ job, token, disabled, onAuthError, onSelectForShortlist, shortlistSelected = [], onShortlistAccessDenied, accessEpoch }) {
  const [pages, setPages] = useState({ apply: null, hunt: null });
  const [selected, setSelected] = useState([]);
  const [result, setResult] = useState(null);
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [denied, setDenied] = useState(false);
  const totalsRegion = useRef(null), detailsRegion = useRef(null);
  const sequence = useRef(0), locked = useRef(false), controller = useRef(null), mounted = useRef(false);
  const disabledRef = useRef(disabled); disabledRef.current = disabled;
  const scope = `${job.client_id}:${job.id}:${token}`;
  const [stateScope, setStateScope] = useState(scope);
  const [visibleEpoch, setVisibleEpoch] = useState(accessEpoch);
  const latestEpoch = useRef(accessEpoch); latestEpoch.current = accessEpoch;
  // A scope can later return to the same string or access-epoch object. Give
  // each observed scope a fresh identity so a response from A cannot affect
  // a later A after the component has rendered B in between.
  const observedScope = useRef(null);
  observedScope.current = observedComparisonScope(observedScope.current, scope, accessEpoch);
  const scopeIdentity = observedScope.current;

  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => {
    sequence.current++; locked.current = false;
    setPages({ apply: null, hunt: null }); setSelected([]); setResult(null); setPreview(null);
    setBusy(""); setError(""); setDenied(false); setStateScope(scope);
    return () => { sequence.current++; controller.current?.abort(); controller.current = null; };
  }, [scope]);
  useEffect(() => {
    if (visibleEpoch === accessEpoch) return;
    sequence.current++; locked.current = false; controller.current?.abort(); controller.current = null;
    setPages({ apply: null, hunt: null }); setSelected([]); setResult(null); setPreview(null); setBusy("");
    setDenied(accessEpoch?.reason !== "unavailable");
    setError(accessEpoch?.reason === "unavailable" ? "Candidate service is unavailable. Reload when available." : "Candidate access is unavailable. Reload the workspace.");
    setVisibleEpoch(accessEpoch);
  }, [accessEpoch, visibleEpoch]);
  useEffect(() => {
    if (!disabled) return;
    sequence.current++; locked.current = false; controller.current?.abort(); controller.current = null;
    setPages({ apply: null, hunt: null }); setSelected([]); setResult(null); setPreview(null); setBusy("");
  }, [disabled]);

  async function execute(label, action) {
    if (locked.current || disabled || !token || denied || latestEpoch.current !== accessEpoch) return;
    locked.current = true; setBusy(label); setError("");
    const activeController = new AbortController(); controller.current = activeController;
    const version = ++sequence.current;
    const sameScope = () => mounted.current && observedScope.current === scopeIdentity;
    const current = () => sequence.current === version && sameScope() && !disabledRef.current;
    let timer, onAbort;
    try {
      const timeout = new Promise((_, reject) => { timer = setTimeout(() => {
        const err = new Error("Candidate request timed out."); err.code = "COMPARISON_TIMEOUT"; reject(err);
      }, REQUEST_TIMEOUT_MS); });
      const aborted = new Promise((_, reject) => {
        onAbort = () => reject(new Error("Candidate request cancelled."));
        activeController.signal.addEventListener("abort", onAbort, { once: true });
      });
      await Promise.race([action(current, activeController.signal), timeout, aborted]);
    }
    catch (err) {
      // A denial already observed while the workspace is disabled must still
      // clear sibling views. Never let an old scope or unmounted instance do so.
      // Aborted requests may never report a later server-side denial; that is
      // why disabling also clears all local candidates and requires a reload.
      if ([401, 403, 404, 503].includes(err.status) && sameScope()) {
        activeController.abort();
        sequence.current++; locked.current = false;
        setPages({ apply: null, hunt: null }); setSelected([]); setResult(null); setPreview(null); setBusy("");
        setDenied(err.status !== 503);
        setError(err.status === 503 ? "The assessment service is unavailable or disabled. Try again when it is available." : "Candidate access is unavailable. Reload the workspace or sign in again.");
        onShortlistAccessDenied?.(err.status === 503 ? "unavailable" : undefined);
        if (err.status === 401) onAuthError?.(err);
        return;
      }
      if (!current()) return;
      if (err.code === "COMPARISON_TIMEOUT") {
        activeController.abort();
        sequence.current++; locked.current = false;
        setPages({ apply: null, hunt: null }); setSelected([]); setResult(null); setPreview(null); setBusy("");
        setError("The candidate request timed out. Reload candidates and try again.");
        return;
      }
      if (label === "preview") setPreview(null); else setResult(null);
      setError(err.status === 409 ? "An assessment changed. Reload the comparison before reviewing scores." : "The comparison could not be loaded. Try again.");
    } finally { clearTimeout(timer); activeController.signal.removeEventListener("abort", onAbort); if (controller.current === activeController) controller.current = null; if (current()) { locked.current = false; setBusy(""); } }
  }

  async function loadPage(kind, offset = 0) {
    await execute(`load-${kind}`, async current => {
      // A refreshed candidate page may contain a changed display label. Hide
      // the old point-in-time comparison before reconciling visible choices.
      setResult(null); setPreview(null);
      const page = kind === "apply"
        ? await getJobApplications(job.client_id, job.id, token, offset)
        : await listHunt(job.client_id, job.id, token, offset);
      if (!current()) return;
      const items = kind === "apply"
        ? page.applications.map(item => ({ kind, id: item.id, label: item.candidate_name }))
        : page.candidates.map(item => ({ kind, id: item.id, label: item.source_title }));
      setPages(old => ({ ...old, [kind]: { items, offset, has_more: page.has_more } }));
      setSelected(old => old.map(choice => items.find(item => candidateKey(item) === candidateKey(choice)) ?? choice));
    });
  }

  function toggle(candidate) {
    if (busy || disabled || denied) return;
    setResult(null); setPreview(null); setError("");
    setSelected(old => old.some(item => candidateKey(item) === candidateKey(candidate))
      ? old.filter(item => candidateKey(item) !== candidateKey(candidate))
      : old.length < MAX_SELECTED ? [...old, candidate] : old);
  }

  async function compare() {
    if (selected.length < 2 || selected.length > MAX_SELECTED) return;
    await execute("compare", async (current, signal) => {
      setResult(null); setPreview(null);
      const data = await loadComparison(job.client_id, job.id, token, selected.map(({ kind, id }) => ({ kind, id })), { signal });
      if (current()) setResult(data);
    });
  }

  async function loadPreview() {
    if (!result || selected.length < 2) return;
    await execute("preview", async (current, signal) => {
      setPreview(null);
      const value = await getScorePreview(job.client_id, job.id, token, selected.map(({ kind, id }) => ({ kind, id })), signal);
      if (current()) setPreview(value);
    });
  }

  const competencies = result ? [...new Set(result.flatMap(item => item.framework?.competencies.map(c => c.name) || []))] : [];
  // Effects clear the previous scope after render; never display it in between.
  if (stateScope !== scope || visibleEpoch !== accessEpoch) return <section aria-label="Candidate comparison"><h3>Compare candidates</h3><p role="status">Loading comparison…</p></section>;
  if (disabled) return <section aria-label="Candidate comparison"><h3>Compare candidates</h3><p role="status">Candidate comparison is temporarily unavailable.</p></section>;
  return <section aria-label="Candidate comparison" style={{ marginTop: 32 }}>
    <h3>Compare candidates</h3>
    <p>Select two to four saved HUNT profiles or applications. This comparison is a point-in-time view; reload it after a review or assessment changes. Recruiters make all decisions.</p>
    <p>HUNT profile titles are unverified discovery metadata, not competency evidence. Linked HUNT and APPLY records remain separate; a recruiter-asserted identity link is not independent verification.</p>
    <p>Captured frameworks, weights and definitions may differ. A matching competency name does not establish identical assessment criteria.</p>
    <p>Interview and psychometric records are loaded separately for each candidate. Their versions may have changed since the assessment comparison was loaded. No combined stage score or ranking is calculated; the recruiter decides.</p>
    <p>Queue individual candidates from a completed comparison, then add them to the shortlist draft. Queuing does not save or release a shortlist.</p>
    {(["apply", "hunt"]).map(kind => {
      const page = pages[kind], heading = kind === "apply" ? "APPLY applications" : "saved HUNT profiles";
      return <section key={kind} aria-label={`Choose ${heading}`}>
        <button type="button" disabled={Boolean(busy) || disabled || denied || !token} onClick={() => loadPage(kind)}>
          {busy === `load-${kind}` ? "Loading candidates…" : `Load ${heading}`}
        </button>
        {page && <>
          {page.items.length === 0 ? <p>No {heading} on this page.</p> : <ul>{page.items.map(item => {
            const checked = selected.some(candidate => candidateKey(candidate) === candidateKey(item));
            return <li key={item.id}><label><input type="checkbox" checked={checked} disabled={Boolean(busy) || disabled || denied || (!checked && selected.length >= MAX_SELECTED)} onChange={() => toggle(item)} /> {item.label}{kind === "hunt" ? " (unverified profile title)" : ""}</label></li>;
          })}</ul>}
          <button type="button" disabled={Boolean(busy) || disabled || denied || page.offset === 0} onClick={() => loadPage(kind, Math.max(0, page.offset - 25))}>Previous {heading}</button>{" "}
          <button type="button" disabled={Boolean(busy) || disabled || denied || !page.has_more} onClick={() => loadPage(kind, page.offset + 25)}>More {heading}</button>
        </>}
      </section>;
    })}
    <p>{selected.length} of {MAX_SELECTED} candidates selected.</p>
    {selected.length > 0 && <ul aria-label="Selected candidates">{selected.map(item => <li key={candidateKey(item)}>{item.kind === "apply" ? "APPLY" : "HUNT"}: {item.label}{" "}<button type="button" disabled={Boolean(busy) || disabled || denied} onClick={() => toggle(item)}>Remove {item.label}</button></li>)}</ul>}
    <button type="button" disabled={Boolean(busy) || disabled || denied || selected.length === 0} onClick={() => onSelectForShortlist?.(selected)}>Select these for shortlist draft</button>{" "}
    <button type="button" disabled={Boolean(busy) || disabled || denied || !token || selected.length < 2} onClick={compare}>Compare selected candidates</button>
    {busy && <p role="status">{busy === "compare" ? "Loading comparison…" : "Loading candidates…"}</p>}
    {error && <p role="alert">{error}</p>}
    {result && process.env.NEXT_PUBLIC_SCORE_PREVIEW_DEV_ENABLED === "true" && <section aria-label="Score availability preview">
      <button type="button" disabled={Boolean(busy) || disabled || denied} onClick={loadPreview}>Preview overall score availability</button>
      {preview && <>
        <p>Isolated development preview; recruiters make all decisions. Candidate labels and comparison details were loaded separately and may have changed. This preview confirms only that the selected IDs existed when checked; it does not establish candidate identity across deletion and recreation. Reload after settings or candidate access changes.</p>
        {preview.configured ? <><p>Job stage settings version {preview.settings.revision}.</p><ul>{Object.entries(preview.settings.weights).map(([stage, weight]) => <li key={stage}>{stage}: {weight}%</li>)}</ul></> : <p>No stage settings configured for this job. Defaults are not substituted.</p>}
        <p>Stage score eligibility is unavailable for these candidates; completion has not been determined. No overall score or ranking is available.</p>
        <ul>{preview.candidates.map((item, index) => <li key={candidateKey(item)}>{selected[index].label}: CV, questionnaire, psychometric and interview stage scores unavailable.</li>)}</ul>
      </>}
    </section>}
    {result && <section aria-label="Competency totals comparison">
      <h4>Competency totals</h4>
      <p>The unweighted mean gives each captured competency equal weight and is shown only when every score is available. The weighted totals use the saved assessment and recruiter review values. Effective scores use the original score unless manually overridden. Values are out of 100; the mean is rounded to two decimals for display. These are not the four-stage overall score.</p>
      <p>Captured frameworks, evidence and models may differ. Totals do not rank candidates or make decisions.</p>
      <p>Tables can scroll horizontally. Focus a table region and use the arrow keys to reach additional columns.</p>
      <TableScrollControls regionRef={totalsRegion} regionId={`comparison-totals-${job.id}`} label="competency totals" />
      <div ref={totalsRegion} id={`comparison-totals-${job.id}`} className="comparison-table-region" role="region" aria-label="Scrollable competency totals" tabIndex={0}>
        <table className="comparison-table comparison-totals"><caption>Unweighted and weighted competency totals</caption><thead><tr><th scope="col">Candidate</th><th scope="col">Unweighted original</th><th scope="col">Unweighted effective</th><th scope="col">Weighted original</th><th scope="col">Weighted effective</th></tr></thead><tbody>
          {result.map((item, index) => { const totals = comparisonTotals(item); return <tr key={candidateKey(item)}><th scope="row">{selected[index].label} ({item.kind.toUpperCase()}{item.kind === "hunt" ? ", unverified profile title" : ""})</th><td>{score(totals?.original ?? null)}</td><td>{score(totals?.effective ?? null)}</td><td>{score(totals?.weightedOriginal ?? null)}</td><td>{score(totals?.weightedEffective ?? null)}</td></tr>; })}
        </tbody></table>
      </div>
    </section>}
    {result && <section aria-label="Competency visualizations" className="comparison-visualizations">
      <h4>Competency visualizations</h4>
      <p>Each chart uses that candidate’s captured framework. Frameworks and evidence can differ; these charts do not rank candidates. Recruiters make all decisions.</p>
      <ComparisonOverlay items={result} selected={selected} />
      <div className="comparison-radar-grid">{result.map((item, index) => <ComparisonRadar key={candidateKey(item)} item={item} label={selected[index].label} />)}</div>
    </section>}
    {result && shortlistSelected.length >= 25 && <p role="status">The shortlist queue is full. Remove a queued candidate before adding another.</p>}
    {result && <><TableScrollControls regionRef={detailsRegion} regionId={`comparison-details-${job.id}`} label="candidate comparison" />
    <div ref={detailsRegion} id={`comparison-details-${job.id}`} className="comparison-table-region" role="region" aria-label="Scrollable candidate assessment comparison" tabIndex={0}>
      <table className="comparison-table comparison-details" style={{"--candidate-count": result.length}}><caption>Candidate assessment comparison</caption><thead><tr><th scope="col">Assessment</th>{result.map((item, index) => { const choice = selected[index], queued = shortlistSelected.some(value => candidateKey(value) === candidateKey(choice)); return <th scope="col" key={candidateKey(item)}>{choice.label}<br />{item.kind === "apply" ? "APPLY application" : "HUNT profile (title unverified)"}<br /><button type="button" disabled={Boolean(busy) || disabled || denied || !onSelectForShortlist || queued || shortlistSelected.length >= 25} aria-label={`Queue ${choice.label} (${item.kind.toUpperCase()} ${item.id}) for shortlist`} onClick={() => onSelectForShortlist?.([choice])}>{queued ? "Queued for shortlist" : "Queue for shortlist"}</button></th>; })}</tr></thead>
        <tbody><tr><th scope="row">Version and overall scores</th>{result.map(item => <td key={candidateKey(item)}>{item.assessment ? <>
          <p>Assessment {item.assessment.assessment_id}{item.assessment.version ? `, version ${item.assessment.version}` : ""}; captured framework revision {item.assessment.competency_revision}.</p>
          {item.kind === "apply" && <p>Captured screening questionnaire revision: {item.assessment.screening_revision}.</p>}
          <p><strong>{assessmentProvenance(item.assessment.model_id)}</strong></p>
          <p>Original weighted competency total: {score(item.assessment.overall_score)}; coverage: {item.assessment.coverage}%.</p>
          <p>Effective weighted competency total: {score(item.adjusted_overall_score)}; coverage: {item.adjusted_coverage}%.</p>
        </> : <p>No saved assessment. Scores and evidence are unavailable.</p>}</td>)}</tr>
        <tr><th scope="row">Psychometric assessments (separate and indicative)</th>{result.map(item => <td key={candidateKey(item)}><PsychometricCandidateResults clientId={job.client_id} jobId={job.id} candidateId={item.id} kind={item.kind} token={token} disabled={Boolean(busy)||disabled||denied} onAuthError={onAuthError} onAccessDenied={onShortlistAccessDenied} /></td>)}</tr>
        <tr><th scope="row">Human interview evaluations (separate)</th>{result.map(item => <td key={candidateKey(item)}><InterviewCandidateResults clientId={job.client_id} jobId={job.id} candidateId={item.id} kind={item.kind} token={token} disabled={Boolean(busy)||disabled||denied} onAuthError={onAuthError} onAccessDenied={onShortlistAccessDenied} /></td>)}</tr>
        {competencies.map(name => <tr key={name}><th scope="row">{name}{comparisonCriteriaDiffer(result, name) && <p>Captured definitions or weights differ across candidates; review separately.</p>}</th>{result.map((item, index) => {
          const competency = item.assessment?.assessment_result.competencies.find(c => c.competency_name === name);
          const capturedCompetency = item.framework?.competencies.find(c => c.name === name);
          const override = item.overrides.find(o => o.competency_name === name);
          return <td key={candidateKey(item)}>{competency ? <>
            <p>Captured weight: {capturedCompetency.weight}%.</p>
            <p>Captured definition: {capturedCompetency.description}</p>
            <p>Original AI score: {score(competency.score)}.</p>
            <ScoreMeter value={competency.score} label={`Original AI score for ${name}: ${selected[index].label}`} />
            <p>Recruiter-adjusted score: {score(override ? override.score : competency.score)}{override ? " (manual override)" : " (no manual override)"}.</p>
            <ScoreMeter value={override ? override.score : competency.score} label={`Recruiter-adjusted score for ${name}: ${selected[index].label}`} />
            {override && (override.event ? <p>Override reason: {override.event.reason}. Recorded by recruiter {override.event.actor_id}; {new Date(override.event.created_at).toLocaleString()} (audit event {override.event_id}).</p> : <p>Override audit event {override.event_id} was not returned in the loaded audit page; open the candidate's audit history for its reason and author.</p>)}
            <p>Rationale: {competency.rationale}</p>
            <strong>Supporting evidence</strong>{competency.evidence.length ? <ul>{competency.evidence.map((e, index) => <li key={index}>{e.source === "cv" ? "Submitted CV" : e.source === "screening" ? `Screening answer ${e.question_id}` : "Recruiter-submitted evidence (unverified)"}: “{e.quote}”{e.source === "screening" && <p>Captured question: {capturedScreeningQuestion(item.screeningQuestions, e, name) ?? "Unavailable for this citation."}</p>}</li>)}</ul> : <p>No supporting evidence.</p>}
            <strong>Missing information</strong>{competency.missing_evidence.length ? <ul>{competency.missing_evidence.map((text, index) => <li key={index}>{text}</li>)}</ul> : <p>None reported.</p>}
          </> : <p>{item.assessment ? "Not in this captured framework." : "No saved assessment."}</p>}</td>;
        })}</tr>)}
        </tbody></table>
    </div></>}
  </section>;
}
