"use client";

import { useEffect, useRef, useState } from "react";
import { getJobApplications, listHunt } from "./api";
import { createBulkAssessment, getBulkAssessment, listBulkAssessments, cancelBulkAssessment, reconcileBulkAssessment } from "./bulkAssessmentApi";
import { bulkAssessmentAttemptStore } from "./bulkAssessmentAttempts";

const itemKey = item => `${item.kind}:${item.id}`;
const REQUEST_TIMEOUT_MS = 15000;

export function BulkAssessmentPanel({ job, token, disabled, onAuthError, onAccessDenied, accessEpoch }) {
  const scope = `${job.owner_id}:${job.client_id}:${job.id}:${token}`;
  const scopeRef = useRef(scope); scopeRef.current = scope;
  const currentEpoch = useRef(accessEpoch); currentEpoch.current = accessEpoch;
  const [stateScope, setStateScope] = useState(scope), [visibleEpoch, setVisibleEpoch] = useState(accessEpoch);
  const [pages, setPages] = useState({ apply: null, hunt: null }), [selected, setSelected] = useState([]);
  const [capacity, setCapacity] = useState(10), [confirmed, setConfirmed] = useState(false);
  const [history, setHistory] = useState(null), [batch, setBatch] = useState(null);
  const [busy, setBusy] = useState(""), [error, setError] = useState(""), [notice, setNotice] = useState(""), [denied, setDenied] = useState(false);
  const [recovery, setRecovery] = useState({ status: "loading", scope }), [pending, setPending] = useState(null);
  const store = useRef(null), frozen = useRef(null), sequence = useRef(0), lock = useRef(false), controller = useRef(null);

  function clearView(preserveFrozen = false) { setPages({ apply: null, hunt: null }); setSelected([]); setConfirmed(false); setHistory(null); setBatch(null); if (!preserveFrozen) frozen.current = null; }
  useEffect(() => {
    let cancelled = false;
    sequence.current++; lock.current = false; store.current = null; frozen.current = null;
    clearView(); setCapacity(10); setBusy(""); setError(""); setNotice(""); setDenied(false); setPending(null); setRecovery({ status: "loading", scope }); setStateScope(scope);
    bulkAssessmentAttemptStore({ ownerId: job.owner_id, clientId: job.client_id, jobId: job.id }).then(value => {
      const existing = value.read();
      if (!cancelled && scopeRef.current === scope) { store.current = value; setPending(existing); setRecovery({ status: "ready", scope }); }
    }).catch(() => { if (!cancelled && scopeRef.current === scope) setRecovery({ status: "error", scope }); });
    return () => { cancelled = true; sequence.current++; controller.current?.abort(); controller.current = null; };
  }, [scope]);
  useEffect(() => {
    if (visibleEpoch === accessEpoch) return;
    sequence.current++; lock.current = false; controller.current?.abort(); controller.current = null;
    clearView(accessEpoch?.reason === "unavailable"); setBusy(""); setNotice(""); setDenied(accessEpoch?.reason !== "unavailable");
    setError(accessEpoch?.reason === "unavailable" ? "Candidate service is unavailable. Reload when available." : accessEpoch?.reason === "bulk-fixture" ? "The requisition or at least one selected candidate is inaccessible or is not an administrator-registered fictional fixture. The request ID remains available for operator reconciliation." : "Candidate access is unavailable. Reload the workspace.");
    setVisibleEpoch(accessEpoch);
  }, [accessEpoch, visibleEpoch]);

  async function run(label, action) {
    if (lock.current || disabled || denied || !token || currentEpoch.current !== accessEpoch) return;
    lock.current = true; setBusy(label); setError(""); setNotice("");
    const active = new AbortController(); controller.current = active;
    const version = ++sequence.current;
    const current = () => sequence.current === version && scopeRef.current === scope && currentEpoch.current === accessEpoch;
    let timer, onAbort;
    try {
      const timeout = new Promise((_, reject) => { timer = setTimeout(() => { const e = new Error("Request timed out."); e.code = "BULK_TIMEOUT"; reject(e); }, REQUEST_TIMEOUT_MS); });
      const aborted = new Promise((_, reject) => { onAbort = () => reject(new Error("Request cancelled.")); active.signal.addEventListener("abort", onAbort, { once: true }); });
      await Promise.race([action(current, active.signal), timeout, aborted]);
    } catch (err) {
      if (!current()) return;
      if (err.code === "BULK_TIMEOUT") { active.abort(); sequence.current++; lock.current = false; setBusy(""); setError(label === "create" ? "Batch creation is unconfirmed. Retry the same request or check its status; do not start another batch." : "The request timed out. Refresh the batch before retrying."); return; }
      // A missing batch after an uncertain create is not proof that the original
      // request cannot still arrive; retain its ID and require reconciliation.
      if (label === "recover" && err.status === 404) { setPages({ apply: null, hunt: null }); setBatch(null); setError("This batch is not yet visible. Its creation is still unconfirmed; retry the same request in this tab or ask an operator to reconcile it."); return; }
      if (label === "create" && err.status === 404) {
        sequence.current++; lock.current = false; clearView(); setBusy(""); setDenied(true);
        setError("The requisition or at least one selected candidate is inaccessible or is not an administrator-registered fictional fixture. The request ID remains available for operator reconciliation.");
        onAccessDenied?.("bulk-fixture"); return;
      }
      if ([401, 403, 404].includes(err.status)) {
        sequence.current++; lock.current = false; clearView(); setBusy(""); setDenied(true); setError("Candidate access is unavailable. Reload the workspace.");
        onAccessDenied?.(); if (err.status === 401) onAuthError?.(err); return;
      }
      if (err.status === 503) {
        sequence.current++; lock.current = false; clearView(true); setBusy("");
        setError("Bulk assessment is disabled or unavailable. It can only run in explicitly configured isolated development.");
        onAccessDenied?.("unavailable"); return;
      }
      if (label === "create") setError("Batch creation could not be confirmed. Only administrator-registered fictional fixtures are eligible; retry the same request or check its status. Do not create a second batch until resolved.");
      else setError("The bulk assessment request could not be completed. Refresh and try again.");
    } finally { clearTimeout(timer); active.signal.removeEventListener("abort", onAbort); if (controller.current === active) controller.current = null; if (current()) { lock.current = false; setBusy(""); } }
  }
  async function loadPage(kind, offset = 0) {
    await run(`load-${kind}`, async current => {
      const page = kind === "apply" ? await getJobApplications(job.client_id, job.id, token, offset) : await listHunt(job.client_id, job.id, token, offset);
      if (!current()) return;
      const items = kind === "apply" ? page.applications.map(x => ({ kind, id: x.id, label: x.candidate_name })) : page.candidates.map(x => ({ kind, id: x.id, label: x.source_title }));
      setPages(old => ({ ...old, [kind]: { items, offset, has_more: page.has_more } }));
    });
  }
  function toggle(item) {
    if (busy || disabled || denied || pending) return;
    setConfirmed(false); setError("");
    setSelected(old => old.some(x => itemKey(x) === itemKey(item)) ? old.filter(x => itemKey(x) !== itemKey(item)) : old.length < capacity ? [...old, item] : old);
  }
  async function create() {
    if (recovery.scope !== scope || recovery.status !== "ready" || (!pending && (!confirmed || !selected.length)) || (pending && !frozen.current)) return;
    if (!pending) {
      // Check the default-off gate before reserving an ID or attempting a write.
      let ready = false;
      await run("preflight", async (current, signal) => { await listBulkAssessments(job.client_id, job.id, token, 0, signal); if (current()) ready = true; });
      if (!ready || scopeRef.current !== scope || currentEpoch.current !== accessEpoch) return;
    }
    let id;
    try {
      id = pending || store.current.reserve();
      if (store.current.read() !== id) throw new Error();
      if (!frozen.current) frozen.current = selected.map(({kind, id: candidate_id}) => ({kind, candidate_id}));
      setPending(id);
    } catch { setRecovery({ status: "error", scope }); return; }
    const items = frozen.current;
    await run("create", async (current, signal) => {
      const data = await createBulkAssessment(job.client_id, job.id, token, id, items, signal);
      if (!current()) return;
      store.current.clear(id); setPending(null); frozen.current = null; setSelected([]); setConfirmed(false); setBatch(data); setHistory(null);
      setNotice("Fictional mock batch created. Recruiters review individual results and make decisions.");
    });
  }
  async function loadBatch(id, recovering = false) {
    await run(recovering ? "recover" : "batch", async (current, signal) => {
      const data = await getBulkAssessment(job.client_id, job.id, token, id, signal);
      if (!current()) return;
      if (recovering) { store.current.clear(id); setPending(null); frozen.current = null; setSelected([]); setConfirmed(false); }
      setBatch(data);
    });
  }
  async function reconcile() {
    if (!pending || recovery.status !== "ready" || recovery.scope !== scope) return;
    const id = pending;
    await run("reconcile", async (current, signal) => {
      const data = await reconcileBulkAssessment(job.client_id, job.id, token, id, signal);
      if (!current()) return;
      store.current.clear(id); setPending(null); frozen.current = null; setSelected([]); setConfirmed(false); setHistory(null);
      setBatch(data.items.length ? data : null);
      setNotice(data.items.length ? "The earlier fictional batch was found." : "The earlier request was fenced and cannot create a batch. You may select candidates again.");
    });
  }
  async function cancel() {
    if (!batch) return;
    await run("cancel", async (current, signal) => {
      const data = await cancelBulkAssessment(job.client_id, job.id, token, batch.id, signal);
      if (current()) { setBatch(data); setNotice("Cancellation requested. Unstarted work is cancelled; processing work may still complete or require review."); }
    });
  }
  async function loadHistory(offset = 0) {
    await run("history", async (current, signal) => { const result = await listBulkAssessments(job.client_id, job.id, token, offset, signal); if (current()) setHistory({ ...result, offset }); });
  }
  if (stateScope !== scope || visibleEpoch !== accessEpoch) return <section aria-label="Bulk assessment"><h3>Fictional bulk assessment</h3><p role="status">Refreshing candidate access…</p></section>;
  const inactive = disabled || denied || Boolean(busy) || !token;
  return <section aria-label="Bulk assessment" style={{ marginTop: 32 }}>
    <h3>Fictional bulk assessment — isolated development only</h3>
    <p><strong>Mock responses only.</strong> Only administrator-registered fictional candidates, fictional evidence and fictional assessment responses are eligible. Arbitrary candidate records are not eligible. No search result or profile title is treated as assessment evidence. The feature is disabled by default.</p>
    <p>Recruiters choose each candidate and review the results. These simulated results are not real candidate evaluations and do not make hiring decisions.</p>
    <label>Maximum batch size <select value={capacity} disabled={inactive || Boolean(pending)} onChange={e => { const n = Number(e.target.value); setCapacity(n); setConfirmed(false); }}>{[10, 25, 50, 100].map(n => <option key={n} disabled={n < selected.length}>{n}</option>)}</select></label>
    <p>Selected {selected.length} / {capacity} fictional candidates.</p>
    {["apply", "hunt"].map(kind => <div key={kind}>
      <button type="button" disabled={inactive || Boolean(pending)} onClick={() => loadPage(kind)}>{pages[kind] ? `Refresh ${kind.toUpperCase()} candidates` : `Load ${kind.toUpperCase()} candidates`}</button>
      {pages[kind] && <div>{pages[kind].items.length === 0 && <p>No candidates on this page.</p>}
        {pages[kind].items.map(item => <label key={itemKey(item)} style={{ display: "block" }}><input type="checkbox" checked={selected.some(x => itemKey(x) === itemKey(item))} disabled={inactive || Boolean(pending) || (selected.length >= capacity && !selected.some(x => itemKey(x) === itemKey(item)))} onChange={() => toggle(item)} /> {item.label}{kind === "hunt" ? " (unverified profile title)" : ""}</label>)}
        <button type="button" disabled={inactive || Boolean(pending) || pages[kind].offset === 0} onClick={() => loadPage(kind, Math.max(0, pages[kind].offset - 25))}>Previous {kind.toUpperCase()} page</button>{" "}
        <button type="button" disabled={inactive || Boolean(pending) || !pages[kind].has_more} onClick={() => loadPage(kind, pages[kind].offset + 25)}>Next {kind.toUpperCase()} page</button></div>}
    </div>)}
    {selected.length > 0 && <button type="button" disabled={inactive || Boolean(pending)} onClick={() => { setSelected([]); setConfirmed(false); }}>Clear selected candidates</button>}
    {selected.length > 0 && <ul aria-label="Selected fictional candidates">{selected.map(item => <li key={itemKey(item)}>{item.kind.toUpperCase()}: {item.label} <button type="button" disabled={inactive || Boolean(pending)} onClick={() => toggle(item)}>Remove {item.label}</button></li>)}</ul>}
    <label><input type="checkbox" checked={confirmed} disabled={inactive || Boolean(pending) || !selected.length} onChange={e => setConfirmed(e.target.checked)} /> I selected fictional fixtures and want to run this mock batch.</label>{" "}
    <button type="button" disabled={inactive || recovery.scope !== scope || recovery.status !== "ready" || (!pending && (!confirmed || !selected.length)) || (Boolean(pending) && !frozen.current)} onClick={create}>{pending ? "Retry same batch request" : "Start fictional mock batch"}</button>
    {recovery.scope === scope && recovery.status === "error" && <p role="alert">Batch recovery is unavailable. Enable browser session storage and reload before starting a batch.</p>}
    {pending && <p>A batch request remains unconfirmed. Its opaque ID is retained in this tab; selections cannot change until it is resolved. Closing the tab can lose this recovery ID.</p>}
    {pending && <><button type="button" disabled={inactive || recovery.status !== "ready"} onClick={() => loadBatch(pending, true)}>Check unconfirmed batch</button>{" "}<button type="button" disabled={inactive || recovery.status !== "ready"} onClick={reconcile}>Resolve unconfirmed batch</button><p>Resolution returns the existing batch or permanently prevents this request ID from creating one.</p></>}
    {busy && <p role="status">{busy === "create" ? "Creating fictional batch…" : "Loading bulk assessment…"}</p>}
    {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
    <p>Batch processing happens in the background. Refresh to check progress. Cancelling prevents unstarted work; an in-flight request is not assumed cancelled.</p>
    <button type="button" disabled={inactive} onClick={() => loadHistory()}>Load fictional batch history</button>
    {history && <div><h4>Fictional batch history</h4>{history.jobs.length === 0 && <p>No batches on this page.</p>}<ul>{history.jobs.map(item => <li key={item.id}><button type="button" disabled={inactive} onClick={() => loadBatch(item.id)}>View batch {item.id}</button> — {item.state}; {new Date(item.created_at).toLocaleString()}</li>)}</ul>
      <button type="button" disabled={inactive || history.offset === 0} onClick={() => loadHistory(Math.max(0, history.offset - 25))}>Previous batches</button>{" "}<button type="button" disabled={inactive || !history.has_more} onClick={() => loadHistory(history.offset + 25)}>More batches</button></div>}
    {batch && <div><h4>Fictional mock batch {batch.id}</h4><p>State: {batch.state}. {batch.items.filter(item => ["completed", "failed", "cancelled"].includes(item.state)).length} of {batch.items.length} items finished.</p>
      <button type="button" disabled={inactive} onClick={() => loadBatch(batch.id)}>Refresh batch progress</button>{" "}<button type="button" disabled={inactive || !["pending", "processing"].includes(batch.state)} onClick={cancel}>Cancel unstarted work</button>
      <ul>{batch.items.map(item => <li key={item.id}>{item.kind.toUpperCase()} record {item.candidate_id}: {item.state}{item.assessment_id && <> — fictional mock assessment {item.assessment_id}. <a href={`#${item.kind === "apply" ? "applications" : "hunt"}-${job.id}`}>Open individual {item.kind.toUpperCase()} candidate section for results, evidence, versions and recruiter overrides</a>.</>}{item.state === "processing" && item.started && " — processing has started; interruption may need operator investigation. Cancellation does not stop or automatically retry this item."}{item.state === "failed" && " — no result was saved; review fixture eligibility and worker status."}</li>)}</ul>
    </div>}
  </section>;
}
