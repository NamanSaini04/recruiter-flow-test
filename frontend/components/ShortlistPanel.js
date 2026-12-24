"use client";

import { useEffect, useRef, useState } from "react";
import { getShortlistDraft, saveShortlistDraft, releaseShortlist, reconcileShortlistRelease, listShortlistReleases, getShortlistRelease, getShortlistHistory, downloadShortlistRelease } from "./shortlistApi";
import { shortlistAttemptStore } from "./shortlistAttempts";
import { assessmentProvenance } from "./assessmentProvenance";
import { InterviewCandidateResults } from "./InterviewResults";

const key = item => `${item.kind}:${item.id}`;
const displayScore = value => value === null ? "Not available" : `${value} / 100`;
const auditCandidates = items => items.length ? items.map(item => `${item.kind.toUpperCase()} ${item.id}`).join(", ") : "None";
const REQUEST_TIMEOUT_MS = 15000;

export function ShortlistPanel({ job, token, disabled, onAuthError, selected, selectionMessage, onRemoveSelected, onClearSelected, onAccessDenied, accessEpoch }) {
  const [draft, setDraft] = useState(null), [dirty, setDirty] = useState(false), [conflict, setConflict] = useState(false);
  const [releases, setReleases] = useState(null), [snapshot, setSnapshot] = useState(null), [history, setHistory] = useState(null);
  const [busy, setBusy] = useState(""), [error, setError] = useState(""), [notice, setNotice] = useState(""), [denied, setDenied] = useState(false);
  const [confirmed, setConfirmed] = useState(false), [recovery, setRecovery] = useState({ status: "loading" }), [pending, setPending] = useState(null);
  const sequence = useRef(0), lock = useRef(false), store = useRef(null), controller = useRef(null);
  const [visibleEpoch, setVisibleEpoch] = useState(accessEpoch);
  const latestEpoch = useRef(accessEpoch); latestEpoch.current = accessEpoch;
  const scope = `${job.owner_id}:${job.client_id}:${job.id}:${token}`, scopeRef = useRef(scope); scopeRef.current = scope;
  const [stateScope, setStateScope] = useState(scope);

  function clearView() {
    setDraft(null); setDirty(false); setConflict(false); setReleases(null); setSnapshot(null); setHistory(null); setConfirmed(false);
  }
  useEffect(() => {
    let cancelled = false;
    sequence.current++; lock.current = false; store.current = null;
    clearView(); setBusy(""); setError(""); setNotice(""); setDenied(false); setPending(null); setRecovery({ status: "loading", scope }); setStateScope(scope);
    shortlistAttemptStore({ ownerId: job.owner_id, clientId: job.client_id, jobId: job.id }).then(value => {
      const existing = value.read();
      if (cancelled || scopeRef.current !== scope) return;
      store.current = value; setPending(existing); setRecovery({ status: "ready", scope });
    }).catch(() => { if (!cancelled && scopeRef.current === scope) setRecovery({ status: "error", scope }); });
    return () => { cancelled = true; sequence.current++; controller.current?.abort(); controller.current = null; };
  }, [scope]);
  useEffect(() => {
    if (visibleEpoch === accessEpoch) return;
    sequence.current++; lock.current = false; controller.current?.abort(); controller.current = null;
    clearView(); setBusy(""); setNotice("");
    if (accessEpoch.reason === "unavailable") { setDenied(false); setError("Shortlist service is unavailable or disabled. Unsaved edits were cleared; reload when it is available."); }
    else { setDenied(true); setError("Shortlist access is unavailable. Reload the workspace."); }
    setVisibleEpoch(accessEpoch);
  }, [accessEpoch, visibleEpoch]);

  async function run(label, action) {
    if (lock.current || disabled || !token || denied || latestEpoch.current !== accessEpoch) return;
    lock.current = true; setBusy(label); setError(""); setNotice("");
    const activeController = new AbortController(); controller.current = activeController;
    const version = ++sequence.current;
    const current = () => sequence.current === version && scopeRef.current === scope && latestEpoch.current === accessEpoch;
    let timer, onAbort;
    try {
      const timeout = new Promise((_, reject) => { timer = setTimeout(() => { const err = new Error("Shortlist request timed out."); err.code = "SHORTLIST_TIMEOUT"; reject(err); }, REQUEST_TIMEOUT_MS); });
      const aborted = new Promise((_, reject) => { onAbort = () => reject(new Error("Shortlist request cancelled.")); activeController.signal.addEventListener("abort", onAbort, { once: true }); });
      await Promise.race([action(current, activeController.signal), timeout, aborted]);
    }
    catch (err) {
      if (!current()) return;
      if (err.code === "SHORTLIST_TIMEOUT") {
        activeController.abort(); sequence.current++; lock.current = false; setBusy("");
        if (label === "release" || label === "reconcile") setError("The release outcome could not be confirmed. The request ID remains saved; retry or resolve it before editing the draft.");
        else if (label === "save") { setConflict(true); setError("The draft save could not be confirmed. Discard local edits and reload before saving again."); }
        else { clearView(); onAccessDenied?.("unavailable"); setError("The shortlist request timed out. Unsaved edits were cleared; reload and try again."); }
        return;
      }
      if ([401, 403, 404].includes(err.status)) {
        sequence.current++; lock.current = false; clearView(); setBusy(""); setDenied(true); setError("Shortlist access is unavailable. Reload the workspace.");
        onAccessDenied?.(); if (err.status === 401) onAuthError?.(err); return;
      }
      if (err.status === 503) {
        sequence.current++; lock.current = false; clearView(); setBusy(""); setDenied(false);
        setError("Shortlist service is unavailable or disabled. Unsaved edits were cleared; reload when it is available.");
        onAccessDenied?.("unavailable"); return;
      }
      if (label === "export-pdf" && err.status === 422) setError("The PDF cannot represent some text in this released snapshot. Try downloading the Excel version.");
      else if (label === "export-xlsx" && err.status === 422) setError("The Excel export cannot represent some text in this released snapshot.");
      else if (label.startsWith("export-") && err.status === 413) setError("This released snapshot is too large to export within the file limit.");
      else if (label.startsWith("export-") && err.status === 429) setError("Export capacity is busy. Try again later.");
      else if (err.status === 429 && label === "reconcile") setError("Release reconciliation capacity is unavailable. The request ID remains saved; contact an operator for help.");
      else if (err.status === 409 && label === "release") { setConflict(false); setError("Release was not confirmed. Retry uses the same request ID; the draft remains locked until the outcome is resolved."); }
      else if (err.status === 409) { setConflict(true); setError("The draft or assessment changed. Reload the draft and review it before saving or releasing."); }
      else setError(label === "release" ? "Release could not be confirmed. Retry uses the same request ID." : "The shortlist request could not be completed. Please try again.");
    } finally { clearTimeout(timer); activeController.signal.removeEventListener("abort", onAbort); if (controller.current === activeController) controller.current = null; if (current()) { lock.current = false; setBusy(""); } }
  }
  async function loadDraft() {
    await run("draft", async (current, signal) => {
      const data = await getShortlistDraft(job.client_id, job.id, token, signal);
      if (!current()) return;
      setDraft(data); setDirty(false); setConflict(false); setConfirmed(false);
    });
  }
  function addSelected() {
    if (!draft || pending || busy || disabled || denied) return;
    const additions = selected.filter(item => !draft.items.some(existing => key(existing) === key(item)));
    if (draft.items.length + additions.length > 25) { setError("A shortlist draft can contain at most 25 candidates. Remove a selection before adding."); return; }
    setDraft({ ...draft, items: [...draft.items, ...additions.map(item => ({ kind: item.kind, id: item.id, label: item.label, note: "" }))] });
    if (additions.length) setDirty(true);
    setError(""); onClearSelected?.();
  }
  async function save(refreshBindings = false) {
    if (!draft || (!dirty && !refreshBindings) || conflict || pending) return;
    await run("save", async (current, signal) => {
      const data = await saveShortlistDraft(job.client_id, job.id, token, draft, signal);
      if (current()) { setDraft(data); setDirty(false); setConflict(false); setConfirmed(false); setNotice("Shortlist draft saved. Releasing remains a separate action."); }
    });
  }
  async function release() {
    if (!draft || dirty || conflict || (!pending && (!confirmed || !draft.items.length)) || recovery.status !== "ready" || recovery.scope !== scope) return;
    let attempt;
    try {
      attempt = pending || store.current.reserve(draft.revision);
      const existing = store.current.read();
      if (!existing || existing.id !== attempt.id || existing.revision !== attempt.revision) throw new Error();
      setPending(attempt);
    } catch { setRecovery({ status: "error", scope }); return; }
    await run("release", async (current, signal) => {
      const data = await releaseShortlist(job.client_id, job.id, token, attempt.revision, attempt.id, signal);
      if (!current()) return;
      const refreshed = await getShortlistDraft(job.client_id, job.id, token, signal);
      if (!current()) return;
      try { store.current.clear(attempt); } catch { setRecovery({ status: "error", scope }); throw new Error("Release recovery unavailable."); }
      setPending(null); setDraft(refreshed); setDirty(false); setConflict(false); setConfirmed(false); setSnapshot(data.release); setReleases(null); setHistory(null);
      setNotice(`Shortlist version ${data.release.version} released. The snapshot will not change when candidate records change.`);
    });
  }
  async function reconcile() {
    if (!pending || recovery.status !== "ready" || recovery.scope !== scope) return;
    const attempt = pending;
    await run("reconcile", async (current, signal) => {
      const result = await reconcileShortlistRelease(job.client_id, job.id, token, attempt.revision, attempt.id, signal);
      if (!current()) return;
      // The server either returns the committed snapshot or fences the request
      // ID against every later release attempt before acknowledging cancellation.
      const refreshed = await getShortlistDraft(job.client_id, job.id, token, signal);
      if (!current()) return;
      try { store.current.clear(attempt); } catch { setRecovery({ status: "error", scope }); throw new Error("Release recovery unavailable."); }
      setPending(null); setDraft(refreshed); setDirty(false); setConflict(false); setConfirmed(false); setReleases(null); setHistory(null);
      setSnapshot(result.state === "completed" ? result.release : null);
      setNotice(result.state === "completed" ? `Previously requested shortlist version ${result.release.version} was released.` : "The prior release request was cancelled and cannot complete. Review the draft and save it explicitly before a new release if the assessment changed.");
    });
  }
  async function loadReleases(offset = 0) {
    await run("versions", async (current, signal) => { const data = await listShortlistReleases(job.client_id, job.id, token, offset, signal); if (current()) setReleases({ ...data, offset }); });
  }
  async function loadRelease(version) {
    await run("snapshot", async (current, signal) => { setSnapshot(null); const data = await getShortlistRelease(job.client_id, job.id, token, version, signal); if (current()) setSnapshot(data); });
  }
  async function loadHistory(offset = 0) {
    await run("history", async (current, signal) => { const data = await getShortlistHistory(job.client_id, job.id, token, offset, signal); if (current()) setHistory({ ...data, offset }); });
  }
  async function download(format) {
    if (!snapshot) return;
    const version = snapshot.version;
    await run("export-" + format, async (current, signal) => {
      const blob = await downloadShortlistRelease(job.client_id, job.id, token, version, format, signal);
      if (!current()) return;
      const url = URL.createObjectURL(blob), link = document.createElement("a");
      link.href = url; link.download = `shortlist-v${version}.${format}`; document.body.appendChild(link); link.click(); link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  }

  // Effects clear state after render. Never show the previous scope or data
  // invalidated by a sibling denial/unavailability during that render.
  if (stateScope !== scope || visibleEpoch !== accessEpoch) return <section aria-label="Shortlist management"><h3>Shortlist</h3><p role="status">Loading shortlist…</p></section>;
  const inactive = disabled || Boolean(busy) || denied || !token;
  return <section aria-label="Shortlist management" style={{ marginTop: 32 }}>
    <h3>Shortlist</h3>
    <p>Recruiters select candidates, edit notes and explicitly release each immutable version. AI recommendations are advisory; people make decisions.</p>
    <p>Queued from the workspace: {selected.length} / 25. HUNT titles are unverified.</p>
    {selectionMessage && <p role="alert">{selectionMessage}</p>}
    {selected.length > 0 && <ul aria-label="Candidates queued for shortlist">{selected.map(item => <li key={key(item)}>{item.kind.toUpperCase()}: {item.label}{item.kind === "hunt" ? " (unverified profile title)" : ""}{" "}<button type="button" disabled={inactive} onClick={() => onRemoveSelected?.(item.kind, item.id)}>Remove {item.label} from queue</button></li>)}</ul>}
    <button type="button" disabled={inactive || Boolean(dirty)} onClick={loadDraft}>{draft ? "Refresh shortlist draft" : "Load shortlist draft"}</button>{" "}
    {dirty && <button type="button" disabled={inactive || Boolean(pending)} onClick={loadDraft}>Discard unsaved edits and reload</button>}{" "}
    <button type="button" disabled={inactive || !draft || Boolean(pending) || conflict || !selected.length} onClick={addSelected}>Add queued candidates to draft</button>
    {recovery.scope === scope && recovery.status === "error" && <p role="alert">Release recovery is unavailable. Enable browser session storage and reload before releasing.</p>}
    {pending && <p>A release request is unconfirmed. Retry uses the same request ID and draft revision; the draft cannot be edited until the outcome is confirmed.</p>}
    {pending && <button type="button" disabled={inactive || recovery.status !== "ready"} onClick={reconcile}>Resolve unconfirmed release</button>}
    {busy && <p role="status">{busy === "release" ? "Releasing shortlist…" : busy.startsWith("export-") ? "Preparing export…" : "Loading or saving shortlist…"}</p>}
    {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
    {draft && <div><h4>Editable draft — revision {draft.revision}</h4>
      <p>Review the candidate assessments and overrides before saving. Saving binds their current versions; releasing checks those bindings have not changed. If they change, reload, review and explicitly save the draft again.</p>
      <label>Shortlist notes<textarea maxLength={2000} value={draft.note} disabled={inactive || Boolean(pending) || conflict} onChange={e => { setDraft({ ...draft, note: e.target.value }); setDirty(true); setConfirmed(false); }} /></label>
      {!draft.items.length && <p>No candidates in this draft.</p>}
      {draft.items.map((item, index) => <fieldset key={key(item)}><legend>{item.kind.toUpperCase()}: {item.label}{item.kind === "hunt" ? " (unverified profile title)" : ""}</legend>
        <label>Recruiter note<textarea maxLength={1000} value={item.note} disabled={inactive || Boolean(pending) || conflict} onChange={e => { setDraft({ ...draft, items: draft.items.map((x, i) => i === index ? { ...x, note: e.target.value } : x) }); setDirty(true); setConfirmed(false); }} /></label>{" "}
        <button type="button" disabled={inactive || Boolean(pending) || conflict} onClick={() => { setDraft({ ...draft, items: draft.items.filter((_, i) => i !== index) }); setDirty(true); setConfirmed(false); }}>Remove {item.label} from draft</button>
        <InterviewCandidateResults clientId={job.client_id} jobId={job.id} candidateId={item.id} kind={item.kind} token={token} disabled={inactive || Boolean(pending)} onAuthError={onAuthError} onAccessDenied={onAccessDenied} shortlistDraft />
      </fieldset>)}
      <button type="button" disabled={inactive || !dirty || conflict || Boolean(pending)} onClick={() => save()}>Save shortlist draft</button>{" "}
      <button type="button" disabled={inactive || dirty || conflict || Boolean(pending) || !draft.items.length} onClick={() => save(true)}>I reviewed the assessments; refresh draft bindings</button>{" "}
      <label><input type="checkbox" checked={confirmed} disabled={inactive || dirty || conflict || Boolean(pending) || !draft.items.length} onChange={e => setConfirmed(e.target.checked)} /> I reviewed this draft and choose to release an immutable shortlist version.</label>{" "}
      <button type="button" disabled={inactive || dirty || conflict || recovery.scope !== scope || recovery.status !== "ready" || (!pending && (!confirmed || !draft.items.length))} onClick={release}>{pending ? "Retry unconfirmed release" : "Release shortlist"}</button>
    </div>}
    <button type="button" disabled={inactive} onClick={() => loadReleases()}>Load released versions</button>{" "}<button type="button" disabled={inactive} onClick={() => loadHistory()}>Load shortlist audit history</button>
    {releases && <div><h4>Released versions</h4>{!releases.releases.length && <p>No released shortlist versions.</p>}<ul>{releases.releases.map(v => <li key={v.release_id}><button type="button" disabled={inactive} onClick={() => loadRelease(v.version)}>View version {v.version} — {new Date(v.released_at).toLocaleString()}</button></li>)}</ul>
      <button type="button" disabled={inactive || releases.offset === 0} onClick={() => loadReleases(Math.max(0, releases.offset - 25))}>Previous versions</button>{" "}<button type="button" disabled={inactive || !releases.has_more} onClick={() => loadReleases(releases.offset + 25)}>More versions</button></div>}
    {history && <div><h4>Shortlist audit history</h4>{!history.events.length && <p>No shortlist events.</p>}<ol>{history.events.map(event => <li key={event.id}>{event.action === "released" ? `Released version ${event.version}` : event.action === "release_cancelled" ? `Cancelled release request ${event.details.request_id}` : "Draft saved"}; revision {event.revision}; recruiter {event.actor_id}; {new Date(event.created_at).toLocaleString()}{event.action === "draft_saved" && <p>Added: {auditCandidates(event.details.added)}. Removed: {auditCandidates(event.details.removed)}. Candidate notes changed: {auditCandidates(event.details.item_notes_changed)}. Shortlist note changed: {event.details.shortlist_note_changed ? "Yes" : "No"}.</p>}</li>)}</ol>
      <button type="button" disabled={inactive || history.offset === 0} onClick={() => loadHistory(Math.max(0, history.offset - 50))}>Previous audit events</button>{" "}<button type="button" disabled={inactive || !history.has_more} onClick={() => loadHistory(history.offset + 50)}>More audit events</button></div>}
    {snapshot && <div aria-label="Released shortlist snapshot"><h4>Released shortlist version {snapshot.version}</h4>
      <p>Released {new Date(snapshot.released_at).toLocaleString()} by recruiter {snapshot.released_by}; draft revision {snapshot.draft_revision}.</p><p>Shortlist notes: {snapshot.note || "None"}</p>
      <button type="button" disabled={inactive} onClick={() => download("pdf")}>Download this version as PDF</button>{" "}<button type="button" disabled={inactive} onClick={() => download("xlsx")}>Download this version as Excel</button>
      {snapshot.items.map(item => <section key={key(item)}><h5>{item.kind.toUpperCase()}: {item.label}{item.kind === "hunt" ? " (unverified profile title)" : ""}</h5><p>Recruiter note: {item.note || "None"}</p>
        {!item.assessment ? <p>No captured assessment. Scores and evidence are unavailable.</p> : <><p>Captured framework revision {item.assessment.competency_revision}; assessment {item.assessment.assessment_id}.</p>
          <p><strong>{assessmentProvenance(item.assessment.model_id)}</strong></p>
          <p>Original AI overall: {displayScore(item.assessment.overall_score)}; coverage: {item.assessment.coverage}%.</p><p>Recruiter-adjusted overall: {displayScore(item.assessment.adjusted_overall_score)}; coverage: {item.assessment.adjusted_coverage}%.</p>
          {item.assessment.assessment_result.competencies.map(c => { const f = item.assessment.framework.competencies.find(x => x.name === c.competency_name), override = item.assessment.overrides.find(x => x.competency_name === c.competency_name); return <section key={c.competency_name}><h6>{c.competency_name} ({f.weight}% captured weight)</h6><p>{f.description}</p><p>Original AI score: {displayScore(c.score)}. Recruiter-adjusted score: {displayScore(override ? override.score : c.score)}{override ? " (manual override)" : " (no manual override)"}.</p><p>Rationale: {c.rationale}</p><strong>Supporting evidence</strong>{c.evidence.length ? <ul>{c.evidence.map((e, index) => <li key={index}>{e.source === "cv" ? "Submitted CV" : e.source === "screening" ? `Screening answer ${e.question_id}` : "Recruiter-submitted evidence (unverified)"}: “{e.quote}”</li>)}</ul> : <p>No supporting evidence.</p>}<strong>Missing information</strong>{c.missing_evidence.length ? <ul>{c.missing_evidence.map((value, index) => <li key={index}>{value}</li>)}</ul> : <p>None reported.</p>}</section>; })}</>}
      </section>)}
    </div>}
  </section>;
}
