"use client";
import { useEffect, useRef, useState } from "react";
import { commitHuntImport, getHuntImportHistory, getHuntImportBatchItems, huntImportCanCommit, huntImportUiAllowed, previewHuntImport } from "./huntImportApi";

// This prototype is deliberately gated to an explicitly configured local UI.
// Files and preview rows stay in memory; authorization remains server-side.
export function HuntImport({job, token, disabled, onAuthError, onAccessDenied, onImported}) {
  const [enabled, setEnabled] = useState(false), [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null), [selected, setSelected] = useState([]);
  const [pending, setPending] = useState(null), [history, setHistory] = useState(null);
  const [details, setDetails] = useState(null);
  const [busy, setBusy] = useState(false), [error, setError] = useState(""), [notice, setNotice] = useState("");
  const [inputKey, setInputKey] = useState(0);
  const sequence = useRef(0), lock = useRef(false), pendingRef = useRef(null);
  const scope = `${job.client_id}:${job.id}:${token}`;
  const scopeRef = useRef(scope); scopeRef.current = scope;
  const disabledRef = useRef(disabled); disabledRef.current = disabled;
  const visiblePreview = !disabled && preview?.scope === scope ? preview.items : null;

  useEffect(() => { setEnabled(huntImportUiAllowed(window.location)); }, []);
  useEffect(() => {
    sequence.current++; lock.current = false; pendingRef.current = null;
    setFile(null); setPreview(null); setSelected([]); setPending(null); setHistory(null); setDetails(null);
    setBusy(false); setError(""); setNotice(""); setInputKey(n => n + 1);
    return () => { sequence.current++; };
  }, [scope, disabled]);

  async function run(action, fallback = "Could not preview the file. Check its format, headers and rows, then try again.") {
    if (!enabled || disabled || !token || lock.current) return;
    lock.current = true; setBusy(true); setError(""); setNotice("");
    const version = ++sequence.current;
    const current = () => sequence.current === version && scopeRef.current === scope && !disabledRef.current;
    try { await action(current); }
    catch (err) {
      if (!current()) return;
      if ([401, 403, 404].includes(err.status)) {
        setFile(null); setPreview(null); setSelected([]); setPending(null); pendingRef.current = null; setHistory(null); setDetails(null);
        if (err.status === 401) onAuthError?.(err);
        onAccessDenied?.();
        setError("Import access is unavailable. Reload the workspace.");
      } else if (pendingRef.current) {
        setError("Import outcome could not be confirmed. Retry the same request before changing this selection.");
      } else if (err.status === 503) {
        setFile(null); setPreview(null); setSelected([]); setPending(null); pendingRef.current = null; setHistory(null); setDetails(null);
        onAccessDenied?.("unavailable");
        setError("Candidate import is unavailable in this environment.");
      } else {
        setError(fallback);
      }
    } finally { if (current()) { lock.current = false; setBusy(false); } }
  }
  async function previewFile(event) {
    event.preventDefault();
    if (!file || pendingRef.current) return;
    await run(async current => {
      const extension = file.name.toLowerCase().split(".").pop();
      const items = await previewHuntImport(job.client_id, job.id, token, file, extension);
      if (current()) { setPreview({scope, items}); setSelected(items.map(() => true)); setNotice("Review the unverified profiles before importing."); }
    });
  }
  async function saveSelection() {
    const items = pendingRef.current?.items || visiblePreview?.filter((_, index) => selected[index]);
    if (!items?.length) return;
    if (!pendingRef.current && !huntImportCanCommit(items)) {
      setError("The selected rows are too large to import together. Select fewer rows and try again.");
      return;
    }
    await run(async current => {
      const operation = pendingRef.current || {id: crypto.randomUUID(), items};
      pendingRef.current = operation; setPending(operation);
      const result = await commitHuntImport(job.client_id, job.id, token, operation.id, operation.items);
      if (!current()) return;
      pendingRef.current = null; setPending(null); setPreview(null); setSelected([]); setFile(null); setInputKey(n => n + 1); setHistory(null);
      setNotice(`Import completed: ${result.created} saved, ${result.duplicates} already present in this job.`);
      onImported?.();
    });
  }
  async function loadHistory() {
    await run(async current => {
      const events = await getHuntImportHistory(job.client_id, job.id, token);
      if (current()) { setHistory({scope, events}); setDetails(null); }
    }, "Import history could not be loaded. Please retry.");
  }
  async function loadDetails(event) {
    setDetails(null);
    await run(async current => {
      const result = await getHuntImportBatchItems(job.client_id, job.id, token, event.request_id);
      if (result.available && (result.items.length !== event.created_count + event.duplicate_count || result.items.filter(item => item.created).length !== event.created_count)) throw new Error("Import audit totals differ.");
      if (current()) setDetails({scope, requestId:event.request_id, ...result});
    }, "Candidate outcomes could not be loaded. Please retry.");
  }
  if (!enabled) return null;
  if (disabled) return <section aria-label="Import HUNT candidates"><h4>Import HUNT candidates</h4><p>Import access is unavailable.</p></section>;
  return <section aria-label="Import HUNT candidates" style={{marginTop: 20}}>
    <h4>Import HUNT candidates (isolated development)</h4>
    <p>Use a CSV or XLSX file up to 256 KiB with headers <code>source_url,source_title</code> and up to 50 rows. Profile URLs and titles are unverified; they are not assessment evidence. Duplicate profile URLs in a file must be removed before preview.</p>
    <form onSubmit={previewFile}>
      <label>Candidate file <input key={inputKey} type="file" accept=".csv,.xlsx" disabled={disabled || busy || Boolean(pending)} onChange={event => {setFile(event.target.files?.[0] || null); setPreview(null); setSelected([]); setNotice(""); setError("");}} /></label>{" "}
      <button disabled={disabled || busy || !file || Boolean(pending)}>Preview candidates</button>
    </form>
    {busy && <p role="status">Processing candidate import…</p>}
    {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
    {visiblePreview && <section><h5>Review profiles</h5><p>Select the profiles to save. Existing URLs in this job will not be inserted again.</p>
      <ol>{visiblePreview.map((item, index) => <li key={item.source_url}>
        <label><input type="checkbox" checked={Boolean(selected[index])} disabled={disabled || busy || Boolean(pending)} onChange={event => setSelected(current => current.map((value, i) => i === index ? event.target.checked : value))} /> {item.source_title}</label>{" "}
        <a href={item.source_url} target="_blank" rel="noopener noreferrer">View unverified profile</a>
      </li>)}</ol>
      <button type="button" disabled={disabled || busy || (!pending && !selected.some(Boolean))} onClick={saveSelection}>{pending ? "Retry same import" : "Import selected profiles"}</button>
    </section>}
    <button type="button" disabled={disabled || busy} onClick={loadHistory}>Load import audit history</button>
    {!disabled && history?.scope === scope && <section><h5>Import audit history</h5>{history.events.length === 0 ? <p>No imports recorded.</p> : <ul>{history.events.map(event => <li key={event.request_id}>Request {event.request_id}: {event.created_count} saved, {event.duplicate_count} already present; recruiter {event.actor_id}; {new Date(event.created_at).toLocaleString()} <button type="button" disabled={busy} onClick={() => loadDetails(event)}>View candidate outcomes</button></li>)}</ul>}
      {details?.scope === scope && <section aria-label="Import candidate outcomes"><h6>Candidate outcomes for {details.requestId}</h6>{!details.available ? <p>Candidate outcomes were not recorded for this older import.</p> : <ul>{details.items.map(item => <li key={item.candidate_id}>Candidate {item.candidate_id}: {item.created ? "saved" : "already present"}</li>)}</ul>}</section>}
    </section>}
  </section>;
}
