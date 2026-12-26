"use client";

import { useEffect, useState, useRef } from "react";
import { AssessmentScorecard } from "./AssessmentScorecard";
import { PsychometricCandidateResults } from "./PsychometricResults";
import { InterviewCandidateResults } from "./InterviewResults";
import { CandidateReview } from "./CandidateReview";
import { CapturedScreeningAnswers } from "./CapturedScreeningAnswers";
import { displaySalary } from "./candidateTerms";
import { matchesCandidatePage } from "./candidatePageFilter";

import {
  getJobApplications,
  downloadApplicationCV,
} from "./api";

export function CandidateApplicantList({
  job,
  token,
  disabled: externallyDisabled,
  onAuthError,
  onSelectForShortlist,
  onShortlistAccessDenied,
  accessEpoch,
}) {
  const [loaded, setLoaded] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [assessmentRuns, setAssessmentRuns] = useState({});
  const [pageFilter, setPageFilter] = useState(null);
  const [accessBlocked, setAccessBlocked] = useState(false), [visibleEpoch, setVisibleEpoch] = useState(accessEpoch);
  const latestEpoch = useRef(accessEpoch); latestEpoch.current = accessEpoch;
  // Workspace-wide busy/edit state is not an authorization denial. Mask the
  // mounted subtree and fence reads started before or during its transition.
  const externalDisabledRef = useRef(Boolean(externallyDisabled)), externalEpoch = useRef(0);
  if (externallyDisabled && !externalDisabledRef.current) externalEpoch.current++;
  externalDisabledRef.current = Boolean(externallyDisabled);
  const disabled = externallyDisabled || accessBlocked;

  const locked = useRef(false);
  const generation = useRef(0);
  const scope = `${job.client_id}:${job.id}:${token}`;
  const visibleFilter = pageFilter?.scope === scope ? pageFilter : {query: "", stage: ""};
  const scopeRef = useRef(scope); scopeRef.current = scope;
  const generationActive = Object.values(assessmentRuns).some(run => run.busy);

  const page =
    loaded?.token === token &&
    loaded?.jobId === job.id &&
    loaded?.clientId === job.client_id
      ? loaded
      : null;
  const visibleCount = page?.applications.filter(item => matchesCandidatePage(item, "apply", visibleFilter.query, visibleFilter.stage)).length ?? 0;

  useEffect(() => {
    setLoaded(null);
    setBusy(false);
    setError("");
    setAssessmentRuns({});
    setPageFilter(null);
    setAccessBlocked(false);
    locked.current = false;

    return () => {
      generation.current += 1;
      locked.current = false;
    };
  }, [job.id, job.client_id, token]);

  useEffect(() => {
    if (visibleEpoch === accessEpoch) return;
    generation.current++; locked.current = false;
    setLoaded(null); setBusy(false); setAssessmentRuns({}); setPageFilter(null);
    setAccessBlocked(accessEpoch?.reason !== "unavailable");
    setError(accessEpoch?.reason === "unavailable" ? "Candidate service is unavailable. Reload when available." : "Candidate access is unavailable. Reload the workspace.");
    setVisibleEpoch(accessEpoch);
  }, [accessEpoch, visibleEpoch]);

  async function run(action, operation = "") {
    if (locked.current || generationActive || disabled || !token || latestEpoch.current !== accessEpoch) return;

    locked.current = true;
    setBusy(true);
    setError("");

    const version = ++generation.current;
    const disabledVersion = externalEpoch.current;
    const sameScope = () => generation.current === version && scopeRef.current === scope && latestEpoch.current === accessEpoch;
    const canApply = () => sameScope() && !externalDisabledRef.current && externalEpoch.current === disabledVersion;

    try {
      await action(canApply);
    } catch (err) {
      if (!sameScope()) return;

      if ([401, 403, 404].includes(err.status)) {
        setLoaded(null);
        setPageFilter(null);
        onShortlistAccessDenied?.();
        if (err.status === 401) onAuthError?.(err);
      } else if (err.status === 503) {
        setLoaded(null);
        setPageFilter(null);
        onShortlistAccessDenied?.("unavailable");
      } else {
        if (!canApply()) return;
      }

      setError(operation === "cv" && err.status === 409
        ? "The application, CV or requisition changed. Refresh applicants and check the job before retrying."
        : "Could not complete the applicant request.");
    } finally {
      if (sameScope()) {
        locked.current = false;
        setBusy(false);
      }
    }
  }

  function clearAccess() {
    if (scopeRef.current !== scope || latestEpoch.current !== accessEpoch) return;
    generation.current++; locked.current = false; setBusy(false);
    setLoaded(null); setPageFilter(null); setError("Applicant access is unavailable. Reload the workspace.");
    onShortlistAccessDenied?.();
  }
  function reportCurrentAuthError(error) {
    if (scopeRef.current === scope && latestEpoch.current === accessEpoch) onAuthError?.(error);
  }

  async function load(offset = 0) {
    await run(async (isCurrent) => {
      const result = await getJobApplications(
        job.client_id,
        job.id,
        token,
        offset
      );

      if (!isCurrent()) return;

      setLoaded({
        ...result,
        offset,
        token,
        jobId: job.id,
        clientId: job.client_id,
      });
    });
  }

  async function downloadCV(applicationId) {
    await run(async (isCurrent) => {
      const blob = await downloadApplicationCV(
        job.client_id,
        job.id,
        applicationId,
        token
      );

      if (!isCurrent()) return;

      const url = URL.createObjectURL(blob);

      const anchor = document.createElement("a");

      anchor.href = url;
      anchor.download = blob.type === "application/pdf" ? "candidate-cv.pdf" : "candidate-cv.docx";

      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();

      window.setTimeout(() => {
        URL.revokeObjectURL(url);
      }, 1000);
    }, "cv");
  }

  if (visibleEpoch !== accessEpoch) return <section aria-label="Candidate applications"><h3>Candidate applications</h3><p role="status">Refreshing candidate access…</p></section>;
  return (
    <section id={`applications-${job.id}`} aria-label="Candidate applications" style={{ marginTop: 32 }}>
      <h3>Candidate applications</h3>
      {externallyDisabled && <p role="status">Applicant details are temporarily unavailable while the workspace is busy.</p>}
      <div hidden={Boolean(externallyDisabled)} aria-hidden={externallyDisabled ? "true" : undefined}>

      <button
        type="button"
        disabled={busy || disabled || generationActive}
        onClick={() => load(0)}
      >
        {busy
          ? "Please wait..."
          : page
            ? "Refresh applicants"
            : "Load applicants"}
      </button>

      {error && <p role="alert">{error}</p>}

      {page && page.applications.length === 0 && (
        <p>No applications on this page.</p>
      )}

      {page && page.applications.length > 0 && <div aria-label="Applicant page filters">
        <p>Filters apply only to the current page. Use Previous and Next to view other pages.</p>
        <div className="field-row">
        <label>Find applicants on this page <input type="search" autoComplete="off" maxLength={120} value={visibleFilter.query} disabled={busy || disabled || generationActive} onChange={event => setPageFilter({scope, ...visibleFilter, query:event.target.value})} /></label>{" "}
        <label>Applicant stage <select value={visibleFilter.stage} disabled={busy || disabled || generationActive} onChange={event => setPageFilter({scope, ...visibleFilter, stage:event.target.value})}>
          <option value="">All stages</option>{["Applied", "Screening", "Under Review", "Interview", "Shortlist", "Offer", "Hired", "Rejected"].map(stage => <option key={stage}>{stage}</option>)}
        </select></label>
        </div>
        <button type="button" disabled={busy || disabled || generationActive || (!visibleFilter.query && !visibleFilter.stage)} onClick={() => setPageFilter(null)}>Clear applicant filters</button>
        <p role="status">Showing {visibleCount} of {page.applications.length} applicants on this page.{visibleCount === 0 && " No matching applicants on this page."}</p>
      </div>}

      {page?.applications.map((application) => (
        <fieldset
          key={application.id}
          hidden={!matchesCandidatePage(application, "apply", visibleFilter.query, visibleFilter.stage)}
          style={{ marginTop: 20, padding: 16 }}
        >
          <legend>{application.candidate_name}</legend>
          <p>Application record ID: {application.id}</p>

          <p>{application.candidate_email}</p>

          <p>Mobile number: {application.mobile_number ?? "Not provided"}</p>
          <p>Current location: {application.current_location ?? "Not provided"}</p>
          <p>LinkedIn profile: {application.linkedin_url ? <a href={application.linkedin_url} target="_blank" rel="noopener noreferrer">View profile</a> : "Not provided"}</p>
          <p>Work status: {application.work_status ?? "Not provided"}</p>

          <p>Current salary: {displaySalary(application.current_salary, application.salary_currency, application.salary_period)}</p>
          <p>Expected salary: {displaySalary(application.expected_salary, application.salary_currency, application.salary_period)}</p>
          <p>Notice period: {application.notice_period_days == null ? "Not provided" : `${application.notice_period_days} days`}</p>

          <p>Status: {application.status}</p>
          <button type="button" disabled={busy || disabled || generationActive} onClick={() => onSelectForShortlist?.([{ kind: "apply", id: application.id, label: application.candidate_name }])}>Select for shortlist draft</button>

          <p>
            Submitted:{" "}
            {new Date(
              application.submitted_at
            ).toLocaleString()}
          </p>

          <button
            type="button"
            disabled={busy || disabled || generationActive}
            onClick={() => downloadCV(application.id)}
          >
            Download CV
          </button>

          <CapturedScreeningAnswers clientId={job.client_id} jobId={job.id} application={application} token={token}
            disabled={busy || disabled} onAuthError={reportCurrentAuthError} onAccessDenied={clearAccess} />
          <AssessmentScorecard
            ownerId={job.owner_id}
            clientId={job.client_id}
            jobId={job.id}
            applicationId={application.id}
            token={token}
            disabled={busy || disabled}
            onAuthError={reportCurrentAuthError}
            onAccessDenied={clearAccess}
            onGenerationStateChange={(isBusy, runId) => { if (scopeRef.current !== scope || latestEpoch.current !== accessEpoch) return; setAssessmentRuns(previous => {
              const current = previous[application.id];
              if (!isBusy && current?.runId !== runId) return previous;
              return { ...previous, [application.id]: { busy: isBusy, runId: isBusy ? runId : null, version: (current?.version || 0) + (isBusy ? 1 : 0) } };
            }); }}
          />
          <PsychometricCandidateResults clientId={job.client_id} jobId={job.id} candidateId={application.id} kind="apply" token={token} disabled={busy || disabled} onAuthError={reportCurrentAuthError} onAccessDenied={clearAccess} />
          <InterviewCandidateResults clientId={job.client_id} jobId={job.id} candidateId={application.id} kind="apply" token={token} disabled={busy || disabled} onAuthError={reportCurrentAuthError} onAccessDenied={clearAccess} />
          <CandidateReview key={`${application.id}:${assessmentRuns[application.id]?.version || 0}`} job={job} application={application} token={token} disabled={busy || disabled || Boolean(assessmentRuns[application.id]?.busy)}
            onAuthError={reportCurrentAuthError} onAccessDenied={clearAccess}
            onStageChanged={(id, stage) => { if (scopeRef.current !== scope || latestEpoch.current !== accessEpoch) return; setLoaded(previous => previous && ({
              ...previous, applications: previous.applications.map(item => item.id === id ? { ...item, status: stage } : item),
            })); }} />
        </fieldset>
      ))}

      {page && (
        <div
          style={{
            display: "flex",
            gap: 12,
            marginTop: 16,
          }}
        >
          <button
            type="button"
            disabled={busy || disabled || generationActive || page.offset === 0}
            onClick={() => load(page.offset - 25)}
          >
            Previous
          </button>

          <button
            type="button"
            disabled={busy || disabled || generationActive || !page.has_more}
            onClick={() => load(page.offset + 25)}
          >
            Next
          </button>
        </div>
      )}
      </div>
    </section>
  );
}
