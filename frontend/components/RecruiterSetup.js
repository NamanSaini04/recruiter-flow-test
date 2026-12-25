"use client";
import { useState } from "react";

export function RecruiterSetup({ setup, saving, pending, message, onSave, onRetry }) {
  const [displayName, setDisplayName] = useState(setup?.display_name || "");
  const [workspaceName, setWorkspaceName] = useState(setup?.workspace_name || "");
  function submit(event) {
    event.preventDefault();
    onSave(displayName.trim(), workspaceName.trim() || null);
  }
  return <section className="panel workspace-setup" aria-labelledby="recruiter-setup-title">
    <h2 id="recruiter-setup-title">Recruiter workspace setup</h2>
    <p className="muted">Save your name first, then name your workspace when ready. Your clients remain separate from this workspace.</p>
    <form onSubmit={submit}>
      <label>Recruiter name<input name="display_name" value={displayName} maxLength={120} required disabled={saving || Boolean(pending)} onChange={event => setDisplayName(event.target.value)} /></label>
      <label>Workspace name (optional)<input name="workspace_name" value={workspaceName} maxLength={160} disabled={saving || Boolean(pending)} onChange={event => setWorkspaceName(event.target.value)} /></label>
      <button className="btn" disabled={saving || Boolean(pending)}>{setup ? "Save setup changes" : "Save recruiter setup"}</button>
    </form>
    {saving && <p role="status">Saving workspace setup…</p>}
    {message && <p role="status">{message}</p>}
    {pending && <button type="button" disabled={saving} onClick={onRetry}>Retry same setup</button>}
  </section>;
}
