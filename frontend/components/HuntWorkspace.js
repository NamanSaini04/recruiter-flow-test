"use client";
import { useEffect, useRef, useState } from "react";
import { AssessmentScorecard } from "./AssessmentScorecard";
import { HuntAssessment } from "./HuntAssessment";
import { PsychometricCandidateResults } from "./PsychometricResults";
import { InterviewCandidateResults } from "./InterviewResults";
import { HuntImport } from "./HuntImport";
import { matchesCandidatePage } from "./candidatePageFilter";
import { HUNT_TRANSITIONS, searchHunt, listHunt, saveHunt, changeHuntStage, linkHuntApplication, getHuntHistory, getJobApplications } from "./api";

const EMPTY_FILTERS = { job_title: "", location: "", target_companies: "", keywords: "", relevant_experience: "", limit: 10 };

export function HuntWorkspace({ job, token, disabled: externallyDisabled, onAuthError, onSelectForShortlist, onShortlistAccessDenied, accessEpoch }) {
  const [filters, setFilters] = useState(EMPTY_FILTERS);
  const [results, setResults] = useState(null);
  const [selectedResults, setSelectedResults] = useState([]);
  const [batchProgress, setBatchProgress] = useState(null);
  const [saved, setSaved] = useState(null);
  const [savedFilter, setSavedFilter] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [accessBlocked, setAccessBlocked] = useState(false), [visibleEpoch, setVisibleEpoch] = useState(accessEpoch);
  const latestEpoch = useRef(accessEpoch); latestEpoch.current = accessEpoch;
  const disabled = externallyDisabled || accessBlocked;
  const disabledRef = useRef(disabled); disabledRef.current = disabled;
  const sequence = useRef(0), lock = useRef(false), batchActive = useRef(false);
  const scope = `${job.client_id}:${job.id}:${token}`;
  const observed = useRef({scope, disabled: Boolean(disabled), epoch: 0});
  if (observed.current.scope !== scope || (disabled && !observed.current.disabled)) {
    observed.current = {scope, disabled: Boolean(disabled), epoch: observed.current.epoch + 1};
  }
  observed.current.disabled = Boolean(disabled);
  const epoch = observed.current.epoch;
  const visibleFilter = savedFilter?.scope === scope ? savedFilter : {query:"", stage:""};
  const scopeRef = useRef(scope); scopeRef.current = scope;
  const visibleResults = results?.scope === scope ? results.data : null;
  const visibleSaved = saved?.scope === scope ? saved : null;
  const visibleCount = visibleSaved?.candidates.filter(item => matchesCandidatePage(item, "hunt", visibleFilter.query, visibleFilter.stage)).length ?? 0;
  useEffect(() => {
    sequence.current++; lock.current = false; batchActive.current = false; setBusy(""); setResults(null); setSelectedResults([]); setBatchProgress(null); setSaved(null); setSavedFilter(null); setError(""); setNotice(""); setFilters(EMPTY_FILTERS); setAccessBlocked(false);
    return () => { sequence.current++; };
  }, [scope]);
  useEffect(() => {
    if (visibleEpoch === accessEpoch) return;
    sequence.current++; lock.current = false; batchActive.current = false; setBusy(""); setResults(null); setSelectedResults([]); setBatchProgress(null); setSaved(null); setSavedFilter(null); setNotice("");
    setAccessBlocked(accessEpoch?.reason !== "unavailable");
    setError(accessEpoch?.reason === "unavailable" ? "Candidate service is unavailable. Reload when available." : "Candidate access is unavailable. Reload the workspace.");
    setVisibleEpoch(accessEpoch);
  }, [accessEpoch, visibleEpoch]);
  useEffect(() => {
    if (!disabled) return;
    if (batchActive.current && externallyDisabled && !accessBlocked) setError("Saving was interrupted. Reload saved HUNT candidates before deciding whether to retry.");
    batchActive.current = false;
    sequence.current++; lock.current = false; setBusy(""); setResults(null); setSelectedResults([]); setBatchProgress(null); setSaved(null); setSavedFilter(null);
  }, [disabled]);
  function clearAccess() {
    if (scopeRef.current !== scope || latestEpoch.current !== accessEpoch) return;
    sequence.current++; lock.current = false; batchActive.current = false; setBusy(""); setSaved(null); setSavedFilter(null); setResults(null); setSelectedResults([]); setBatchProgress(null);
    setError("Candidate access is unavailable. Reload the workspace.");
    onShortlistAccessDenied?.();
  }
  async function run(label, action) {
    if (lock.current || disabled || !token || latestEpoch.current !== accessEpoch) return;
    lock.current = true; setBusy(label); setError(""); setNotice("");
    const version = ++sequence.current;
    const current = () => sequence.current === version && scopeRef.current === scope && latestEpoch.current === accessEpoch && observed.current.epoch === epoch && !disabledRef.current;
    try { await action(current); }
    catch (err) {
      if (!current()) return;
      if (label === "save-selected") batchActive.current = false;
      if ([401, 403, 404].includes(err.status)) {
        clearAccess();
        if (err.status === 401) { try { onAuthError?.(err); } catch { /* Clear access even if session cleanup fails. */ } }
        return;
      }
      if (err.status === 503) { setSaved(null); setSavedFilter(null); setResults(null); onShortlistAccessDenied?.("unavailable"); }
      else if (label !== "search") setSaved(null);
      setError(label === "save-selected" ? "Some profiles may have been saved. Reload saved HUNT candidates before deciding whether to retry; existing profile URLs are not inserted twice." : err.status === 409 ? "This candidate changed. Reload before trying again." : err.status === 429 ? "Search limit reached. Please try again later." : "The HUNT request could not be completed. Please try again.");
    } finally { if (current()) { lock.current = false; setBusy(""); } }
  }
  async function load(offset = 0) {
    await run("load", async current => {
      const page = await listHunt(job.client_id, job.id, token, offset);
      if (current()) setSaved({ ...page, offset, scope });
    });
  }
  async function search(e) {
    e.preventDefault();
    await run("search", async current => {
      setResults(null); setSelectedResults([]); setBatchProgress(null);
      const page = await searchHunt(job.client_id, job.id, token, filters);
      if (current()) setResults({ data: page.results, scope });
    });
  }
  async function save(source) {
    await run("save", async current => {
      const result = await saveHunt(job.client_id, job.id, token, source);
      if (!current()) return;
      setSaved(null);
      const page = await listHunt(job.client_id, job.id, token, 0);
      if (current()) { setSaved({ ...page, offset: 0, scope }); setNotice(result.created ? "Candidate saved for recruiter review." : "This profile was already saved for this requisition."); }
    });
  }
  async function saveSelected() {
    const chosen = (visibleResults || []).filter(item => selectedResults.includes(item.source_url));
    if (!chosen.length || chosen.length > 100) return;
    await run("save-selected", async current => {
      batchActive.current = true;
      let created = 0, duplicates = 0;
      setBatchProgress({done: 0, total: chosen.length});
      for (const source of chosen) {
        if (!current()) return;
        const result = await saveHunt(job.client_id, job.id, token, source);
        if (!current()) return;
        if (result.created) created++; else duplicates++;
        setBatchProgress({done: created + duplicates, total: chosen.length});
      }
      setSaved(null);
      const page = await listHunt(job.client_id, job.id, token, 0);
      if (current()) {
        batchActive.current = false; setSaved({ ...page, offset: 0, scope }); setSelectedResults([]); setBatchProgress(null);
        setNotice(`Selected profiles processed: ${created} saved, ${duplicates} already present. Reload comparison choices to review them.`);
      }
    });
  }
  async function runCandidate(action, refresh = false) {
    await run("candidate", async current => {
      await action(current);
      if (refresh && current()) {
        const offset = visibleSaved.offset;
        // Do not keep a stale stage or identity visible while the refresh is pending.
        setSaved(null);
        const page = await listHunt(job.client_id, job.id, token, offset);
        if (current()) setSaved({ ...page, offset, scope });
      }
    });
  }
  if (visibleEpoch !== accessEpoch) return <section aria-label="HUNT candidates"><h3>HUNT: source candidates</h3><p role="status">Refreshing candidate access…</p></section>;
  if (disabled) return <section aria-label="HUNT candidates"><h3>HUNT: source candidates</h3><p role="alert">{error || "HUNT is temporarily unavailable. Reload saved candidates when access returns."}</p></section>;
  return <section id={`hunt-${job.id}`} aria-label="HUNT candidates" style={{ marginTop: 32 }}>
    <h3>HUNT: source candidates</h3>
    <p>Search public professional profiles using job-related terms. Search terms are sent to Serper; do not enter personal or confidential information. Filters are search terms, not verified employment or experience. Titles are unverified search results; source information is not automatically assessment evidence. Recruiters make decisions.</p>
    <HuntImport job={job} token={token} disabled={disabled} onAuthError={onAuthError} onAccessDenied={reason => {
      if (reason === "unavailable") { sequence.current++; lock.current = false; setBusy(""); setSaved(null); setSavedFilter(null); setResults(null); onShortlistAccessDenied?.("unavailable"); }
      else clearAccess();
    }} onImported={() => { void load(0); }} />
    <form onSubmit={search}>
      {[["job_title", "Job title"], ["location", "Location"], ["target_companies", "Target companies (comma-separated)"], ["keywords", "Keywords"], ["relevant_experience", "Relevant experience"]].map(([key, label]) =>
        <label key={key} style={{ display: "block", marginBottom: 8 }}>{label}<input value={filters[key]} maxLength={key === "target_companies" || key === "keywords" ? 160 : 120} disabled={Boolean(busy) || disabled} onChange={e => setFilters({ ...filters, [key]: e.target.value })} /></label>)}
      <label>Maximum results<select value={filters.limit} disabled={Boolean(busy) || disabled} onChange={e => setFilters({ ...filters, limit: Number(e.target.value) })}>{[10,25,50,100].map(n => <option key={n} value={n}>{n}</option>)}</select></label>{" "}
      <button disabled={Boolean(busy) || disabled || !token || !Object.keys(EMPTY_FILTERS).some(k => k !== "limit" && filters[k].trim())}>Search profiles</button>
    </form>
    {busy === "search" && <p role="status">Searching profiles… <progress aria-label="Search in progress" /></p>}
    {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
    {visibleResults && <section><h4>Search results</h4>{visibleResults.length === 0 && <p>No matching public profiles returned.</p>}
      {visibleResults.length > 0 && <><p>Choose profiles individually or select the first returned results. Provider order is not a verified ranking or assessment. Saving is a separate action.</p>
        <p>Profiles save one at a time; an interrupted group may be partially saved. This is not an import batch and does not create an import receipt.</p>
        {[10,25,50,100].map(count => <button key={count} type="button" disabled={Boolean(busy) || disabled || visibleResults.length < count} onClick={() => setSelectedResults(visibleResults.slice(0, count).map(item => item.source_url))}>Select first {count}</button>)}{" "}
        <button type="button" disabled={Boolean(busy) || disabled} onClick={() => setSelectedResults(visibleResults.map(item => item.source_url))}>Select all returned</button>{" "}
        <button type="button" disabled={Boolean(busy) || disabled || !selectedResults.length} onClick={() => setSelectedResults([])}>Clear selection</button>
        <p>{selectedResults.length} of {visibleResults.length} returned profiles selected.</p>
        <button type="button" disabled={Boolean(busy) || disabled || !selectedResults.length} onClick={saveSelected}>Save selected profiles</button>
        {batchProgress && <p role="status">{batchProgress.done} of {batchProgress.total} save responses confirmed.</p>}
      </>}
      <ul>{visibleResults.map(source => <li key={source.source_url}>
        <label><input type="checkbox" checked={selectedResults.includes(source.source_url)} disabled={Boolean(busy) || disabled} onChange={event => setSelectedResults(current => event.target.checked ? [...current, source.source_url] : current.filter(url => url !== source.source_url))} /> Select {source.source_title}</label>{" "}
        <a href={source.source_url} target="_blank" rel="noopener noreferrer">{source.source_title}</a> <small>Source: Serper search result; unverified.</small>{" "}
        <button type="button" disabled={Boolean(busy) || disabled} onClick={() => save(source)}>Select and save</button>
      </li>)}</ul></section>}
    <button type="button" disabled={Boolean(busy) || disabled} onClick={() => load(0)}>{busy === "load" ? "Loading…" : "Load saved HUNT candidates"}</button>
    {visibleSaved && <section><h4>Saved candidates</h4>{visibleSaved.candidates.length === 0 && <p>No saved candidates on this page.</p>}
      {visibleSaved.candidates.length > 0 && <div aria-label="HUNT page filters">
        <p>Filters apply only to the current page. Use Previous and Next to view other pages.</p>
        <div className="field-row">
        <label>Find saved profiles on this page <input type="search" autoComplete="off" maxLength={120} value={visibleFilter.query} disabled={Boolean(busy) || disabled} onChange={event => setSavedFilter({scope, ...visibleFilter, query:event.target.value})} /></label>{" "}
        <label>HUNT stage <select value={visibleFilter.stage} disabled={Boolean(busy) || disabled} onChange={event => setSavedFilter({scope, ...visibleFilter, stage:event.target.value})}><option value="">All stages</option>{Object.keys(HUNT_TRANSITIONS).map(stage => <option key={stage}>{stage}</option>)}</select></label>
        </div>
        <button type="button" disabled={Boolean(busy) || disabled || (!visibleFilter.query && !visibleFilter.stage)} onClick={() => setSavedFilter(null)}>Clear HUNT filters</button>
        <p role="status">Showing {visibleCount} of {visibleSaved.candidates.length} saved profiles on this page.{visibleCount === 0 && " No matching profiles on this page."}</p>
      </div>}
      {visibleSaved.candidates.map(candidate => <HuntCandidateCard key={candidate.id} candidate={candidate} job={job} token={token} filteredOut={!matchesCandidatePage(candidate, "hunt", visibleFilter.query, visibleFilter.stage)} disabled={disabled || Boolean(busy)} onAuthError={error => { if (scopeRef.current === scope && latestEpoch.current === accessEpoch) onAuthError?.(error); }} onAccessDenied={clearAccess} onRun={runCandidate} onSelectForShortlist={onSelectForShortlist} />)}
      <button type="button" disabled={Boolean(busy) || disabled || visibleSaved.offset === 0} onClick={() => load(Math.max(0, visibleSaved.offset - 25))}>Previous</button>{" "}
      <button type="button" disabled={Boolean(busy) || disabled || !visibleSaved.has_more} onClick={() => load(visibleSaved.offset + 25)}>Next</button>
    </section>}
  </section>;
}

function HuntCandidateCard({ candidate, job, token, disabled, filteredOut, onAuthError, onAccessDenied, onRun, onSelectForShortlist }) {
  const [stage, setStage] = useState(""), [reason, setReason] = useState("");
  const [history, setHistory] = useState(null), [applicants, setApplicants] = useState(null);
  const [application, setApplication] = useState(""), [linkReason, setLinkReason] = useState(""), [confirmed, setConfirmed] = useState(false);
  const generation = useRef(0);
  const scope = `${job.client_id}:${job.id}:${candidate.id}:${token}`;
  const scopeRef = useRef(scope); scopeRef.current = scope;
  useEffect(() => {
    generation.current++; setHistory(null); setApplicants(null); setApplication(""); setReason(""); setLinkReason(""); setConfirmed(false);
    return () => { generation.current++; };
  }, [scope]);
  async function run(action, refresh = false) {
    const version = generation.current;
    await onRun(parentCurrent => action(() => parentCurrent() && generation.current === version && scopeRef.current === scope), refresh);
  }
  async function stageChange(e) {
    e.preventDefault();
    await run(async current => { await changeHuntStage(job.client_id, job.id, candidate.id, token, candidate.status, stage, reason); if (current()) { setStage(""); setReason(""); setHistory(null); } }, true);
  }
  async function loadHistory(offset = 0) {
    await run(async current => { const page = await getHuntHistory(job.client_id, job.id, candidate.id, token, offset); if (current()) setHistory({ ...page, offset }); });
  }
  async function loadApplicants(offset = 0) {
    await run(async current => { const page = await getJobApplications(job.client_id, job.id, token, offset); if (current()) { setApplicants({ ...page, offset }); setApplication(""); setConfirmed(false); } });
  }
  async function link(e) {
    e.preventDefault(); if (!confirmed) return;
    await run(async current => { await linkHuntApplication(job.client_id, job.id, candidate.id, token, candidate.linked_application_id, candidate.link_revision, application || null, linkReason, Boolean(application) && confirmed); if (current()) { setLinkReason(""); setConfirmed(false); setHistory(null); } }, true);
  }
  return <fieldset hidden={filteredOut} style={{ marginTop: 16 }}><legend>Saved profile</legend>
    <p>HUNT record ID: {candidate.id}</p>
    <a href={candidate.source_url} target="_blank" rel="noopener noreferrer">{candidate.source_title}</a>
    <p>Source: recruiter-submitted profile URL and title; both are unverified. Stage: {candidate.status}.</p>
    <button type="button" disabled={disabled} onClick={() => onSelectForShortlist?.([{ kind: "hunt", id: candidate.id, label: candidate.source_title }])}>Select for shortlist draft</button>
    <p>Shortlist is a selection stage; releasing a shortlist is a separate action.</p>
    {HUNT_TRANSITIONS[candidate.status].length > 0 && <form onSubmit={stageChange}>
      <label>Next stage<select required value={stage} disabled={disabled} onChange={e => setStage(e.target.value)}><option value="">Select stage</option>{HUNT_TRANSITIONS[candidate.status].map(x => <option key={x}>{x}</option>)}</select></label>
      <label>Reason<textarea required maxLength={1000} value={reason} disabled={disabled} onChange={e => setReason(e.target.value)} /></label>
      <button disabled={disabled}>Save HUNT stage</button>
    </form>}
    <h5>Competency assessment</h5>
    <p>Approved competencies: {(job.competency_framework?.competencies || []).map(x => `${x.name} (${x.weight}%)`).join(", ") || "Unavailable"}.</p>
    <p>A public search result is not assessed evidence. Link an existing application only after confirming it is the same person; assessment generation restrictions remain unchanged.</p>
    {candidate.linked_application_id && <><p>Linked application: {candidate.linked_application_id}. This identity link was asserted by a recruiter and is not independently verified. The scorecard and evidence below belong to that application.</p><AssessmentScorecard ownerId={job.owner_id} clientId={job.client_id} jobId={job.id} applicationId={candidate.linked_application_id} token={token} disabled={disabled} onAuthError={onAuthError} onAccessDenied={onAccessDenied} /></>}
    {!candidate.linked_application_id && <p>No application is linked; an application scorecard is unavailable.</p>}
    <HuntAssessment job={job} candidate={candidate} token={token} disabled={disabled} onRun={onRun} />
    <PsychometricCandidateResults clientId={job.client_id} jobId={job.id} candidateId={candidate.id} kind="hunt" token={token} disabled={disabled} onAuthError={onAuthError} onAccessDenied={onAccessDenied} />
    <InterviewCandidateResults clientId={job.client_id} jobId={job.id} candidateId={candidate.id} kind="hunt" token={token} disabled={disabled} onAuthError={onAuthError} onAccessDenied={onAccessDenied} />
    <button type="button" disabled={disabled} onClick={() => loadApplicants(0)}>Choose an existing application</button>
    {applicants && <form onSubmit={link}>
      <label htmlFor={`hunt-application-${candidate.id}`}>Application</label><select id={`hunt-application-${candidate.id}`} value={application} disabled={disabled} onChange={e => { setApplication(e.target.value); setConfirmed(false); }}>
        <option value="">{candidate.linked_application_id ? "Remove current link" : "Select an applicant"}</option>
        {applicants.applications.map(a => <option key={a.id} value={a.id}>{a.candidate_name} ({a.candidate_email})</option>)}
      </select>
      <button type="button" disabled={disabled || applicants.offset === 0} onClick={() => loadApplicants(Math.max(0, applicants.offset - 25))}>Previous applicants</button>{" "}
      <button type="button" disabled={disabled || !applicants.has_more} onClick={() => loadApplicants(applicants.offset + 25)}>More applicants</button>
      <label>Link reason<textarea required maxLength={1000} value={linkReason} disabled={disabled} onChange={e => setLinkReason(e.target.value)} /></label>
      <label><input type="checkbox" checked={confirmed} disabled={disabled} onChange={e => setConfirmed(e.target.checked)} /> {application ? "I confirmed the selected application and this profile represent the same person." : "I confirm removal of the existing application link."}</label>
      <button disabled={disabled || !confirmed || (!application && !candidate.linked_application_id)}>Save application link</button>
    </form>}
    <button type="button" disabled={disabled} onClick={() => loadHistory(0)}>Load review history</button>
    {history && <><ol>{history.events.map(event => <li key={event.id}>{event.action}: {event.previous_value ?? "None"} → {event.updated_value ?? "None"}; reason: {event.reason}; recruiter: {event.actor_id}; {new Date(event.created_at).toLocaleString()}</li>)}</ol>
      <button type="button" disabled={disabled || history.offset === 0} onClick={() => loadHistory(Math.max(0, history.offset - 50))}>Previous history</button>{" "}
      <button type="button" disabled={disabled || !history.has_more} onClick={() => loadHistory(history.offset + 50)}>More history</button></>}
  </fieldset>;
}
