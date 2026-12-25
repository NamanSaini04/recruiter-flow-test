"use client";

import { workspaceOnboarding } from "./workspaceOnboarding";

function Step({ label, status, children }) {
  const description = {
    done: "Complete",
    needed: "Next step",
    blocked: "Not started",
    select: "Select a client",
    loading: "Checking",
  }[status];
  return <li><div><strong>{label}</strong><span className="setup-state">{description}</span></div>{children}</li>;
}

export function WorkspaceGettingStarted({ clients, selectedClientId, jobs, failed, onReviewDraft }) {
  const progress = workspaceOnboarding({ clients, selectedClientId, jobs, failed });
  const draft = Array.isArray(jobs) ? jobs.find(job => job?.status === "Draft" && typeof job.id === "string" && job.id) : null;
  return <section className="panel workspace-setup" aria-labelledby="workspace-setup-title">
    <h2 id="workspace-setup-title">Get started</h2>
    <p className="muted">Progress is based on your saved workspace. Job steps apply to the selected client.</p>
    {progress.state === "loading" ? <p role="status">Loading setup progress...</p> :
      progress.state === "unavailable" ? <p role="status">Setup progress is unavailable. Reload the workspace to try again.</p> :
      <ol className="setup-steps">
        <Step label="Add a client" status={progress.client}>
          {progress.client === "needed" && <p><a href="#new-client-form">Add your first client</a> to begin.</p>}
        </Step>
        <Step label="Save a job" status={progress.job}>
          {progress.job === "needed" && <p><a href="#job-form">Save a draft job</a> for this client.</p>}
          {progress.job === "select" && <p>Choose a client to view its progress.</p>}
        </Step>
        <Step label="Activate a job" status={progress.active}>
          {progress.active === "needed" && <><p>Open a saved job's details, review its competency framework and screening questions, and activate it when ready.</p>
            {draft && onReviewDraft && <button type="button" className="link-button" onClick={() => onReviewDraft(draft.id)}>Review a draft job</button>}</>}
        </Step>
      </ol>}
  </section>;
}
