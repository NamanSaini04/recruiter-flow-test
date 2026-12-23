"use client";

import { useEffect, useState, useRef } from "react";
import { AssessmentScorecard } from "./AssessmentScorecard";
import { CandidateReview } from "./CandidateReview";

import {
  getJobApplications,
  downloadApplicationCV,
} from "./api";

export function CandidateApplicantList({
  job,
  token,
  disabled,
  onAuthError,
}) {
  const [loaded, setLoaded] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const locked = useRef(false);
  const generation = useRef(0);

  const page =
    loaded?.token === token &&
    loaded?.jobId === job.id &&
    loaded?.clientId === job.client_id
      ? loaded
      : null;

  useEffect(() => {
    setLoaded(null);
    setBusy(false);
    setError("");
    locked.current = false;

    return () => {
      generation.current += 1;
      locked.current = false;
    };
  }, [job.id, job.client_id, token]);

  async function run(action) {
    if (locked.current || disabled || !token) return;

    locked.current = true;
    setBusy(true);
    setError("");

    const version = ++generation.current;

    try {
      await action(() => generation.current === version);
    } catch (err) {
      if (generation.current !== version) return;

      if ([401, 403, 404].includes(err.status)) {
        setLoaded(null);
      }

      if (err.status === 401) {
        onAuthError?.(err);
      }

      setError("Could not complete the applicant request.");
    } finally {
      if (generation.current === version) {
        locked.current = false;
        setBusy(false);
      }
    }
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
      anchor.download = "candidate-cv.pdf";

      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();

      window.setTimeout(() => {
        URL.revokeObjectURL(url);
      }, 1000);
    });
  }

  return (
    <section style={{ marginTop: 32 }}>
      <h3>Candidate applications</h3>

      <button
        type="button"
        disabled={busy || disabled}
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

      {page?.applications.map((application) => (
        <fieldset
          key={application.id}
          style={{ marginTop: 20, padding: 16 }}
        >
          <legend>{application.candidate_name}</legend>

          <p>{application.candidate_email}</p>

          <p>Status: {application.status}</p>

          <p>
            Submitted:{" "}
            {new Date(
              application.submitted_at
            ).toLocaleString()}
          </p>

          <button
            type="button"
            disabled={busy || disabled}
            onClick={() => downloadCV(application.id)}
          >
            Download CV
          </button>

          <details style={{ marginTop: 16 }}>
            <summary>View screening answers</summary>

            {application.answers.map((item) => (
              <div
                key={item.question_id}
                style={{ marginTop: 16 }}
              >
                <strong>
                  {job.screening_questionnaire
                    ?.questions?.[item.question_id - 1]
                    ?.question ||
                    `Question ${item.question_id}`}
                </strong>

                <p style={{ whiteSpace: "pre-wrap" }}>
                  {item.answer}
                </p>
              </div>
            ))}
          </details>
          <AssessmentScorecard
            clientId={job.client_id}
            jobId={job.id}
            applicationId={application.id}
            token={token}
            disabled={busy || disabled}
            onAuthError={onAuthError}
          />
          <CandidateReview job={job} application={application} token={token} disabled={busy || disabled}
            onAuthError={onAuthError} onAccessDenied={() => { setLoaded(null); setError("Applicant access is unavailable. Reload the workspace."); }}
            onStageChanged={(id, stage) => setLoaded(previous => previous && ({
              ...previous, applications: previous.applications.map(item => item.id === id ? { ...item, status: stage } : item),
            }))} />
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
            disabled={busy || disabled || page.offset === 0}
            onClick={() => load(page.offset - 25)}
          >
            Previous
          </button>

          <button
            type="button"
            disabled={busy || disabled || !page.has_more}
            onClick={() => load(page.offset + 25)}
          >
            Next
          </button>
        </div>
      )}
    </section>
  );
}
