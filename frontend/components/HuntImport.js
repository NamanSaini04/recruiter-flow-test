"use client";
import { useEffect, useRef, useState } from "react";
import { commitHuntImport, getHuntImportHistory, getHuntImportBatchItems, huntImportCanCommit, huntImportUiAllowed, previewHuntImport, startHuntRecovery, listHuntRecovery, processHuntRecovery } from "./huntImportApi";

// This prototype is deliberately gated to an explicitly configured local UI.
// Files and preview rows stay in memory; authorization remains server-side.
export function HuntImport({job, token, disabled, onAuthError, onAccessDenied, onImported}) {
  const [enabled, setEnabled] = useState(false), [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null), [selected, setSelected] = useState([]);
  const [pending, setPending] = useState(null), [history, setHistory] = useState(null);
  const [details, setDetails] = useState(null);
  const [recovery, setRecovery] = useState(null);
  const [busy, setBusy] = useState(false), [error, setError] = useState(""), [notice, setNotice] = useState("");
  const [inputKey, setInputKey] = useState(0);
  const sequence = useRef(0), lock = useRef(false), pendingRef = useRef(null);
  const scope = `${job.client_id}:${job.id}:${token}`;
  const scopeRef = useRef(scope); scopeRef.current = scope;
  const disabledRef = useRef(disabled); disabledRef.current = disabled;
  const viewEpoch = useRef({scope, disabled:Boolean(disabled), value:0});
  if (viewEpoch.current.scope !== scope || (disabled && !viewEpoch.current.disabled)) viewEpoch.current = {scope, disabled:Boolean(disabled), value:viewEpoch.current.value+1};
  viewEpoch.current.disabled = Boolean(disabled);
  const epoch = viewEpoch.current.value;
  const visiblePreview = !disabled && preview?.scope === scope && preview.epoch === epoch ? preview.items : null;

  useEffect(() => { setEnabled(huntImportUiAllowed(window.location)); }, []);
  useEffect(() => {
    sequence.current++; lock.current = false; pendingRef.current = null;
    setFile(null); setPreview(null); setSelected([]); setPending(null); setHistory(null); setDetails(null); setRecovery(null);
    setBusy(false); setError(""); setNotice(""); setInputKey(n => n + 1);
    return () => { sequence.current++; };
  }, [scope, disabled]);

  async function run(action, fallback = "Could not preview the file. Check its format, headers and rows, then try again.") {
    if (!enabled || disabled || !token || lock.current) return;
    lock.current = true; setBusy(true); setError(""); setNotice("");
    const version = ++sequence.current;
    const current = () => sequence.current === version && scopeRef.current === scope && viewEpoch.current.value === epoch && !disabledRef.current;
    try { await action(current); }
    catch (err) {
      if (!current()) return;
      if ([401, 403, 404].includes(err.status)) {
        setFile(null); setPreview(null); setSelected([]); setPending(null); pendingRef.current = null; setHistory(null); setDetails(null); setRecovery(null);
        if (err.status === 401) onAuthError?.(err);
        onAccessDenied?.();
        setError("Import access is unavailable. Reload the workspace.");
      } else if (pendingRef.current) {
        setError("Import outcome could not be confirmed. Retry the same request before changing this selection.");
      } else if (err.status === 503) {
        setFile(null); setPreview(null); setSelected([]); setPending(null); pendingRef.current = null; setHistory(null); setDetails(null); setRecovery(null);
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
      if (current()) { setPreview({scope, epoch, items}); setSelected(items.map(() => true)); setNotice("Review the unverified profiles before importing."); }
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
      if (current()) { setHistory({scope, epoch, events}); setDetails(null); }
    }, "Import history could not be loaded. Please retry.");
  }
  async function loadDetails(event) {
    setDetails(null);
    await run(async current => {
      const result = await getHuntImportBatchItems(job.client_id, job.id, token, event.request_id);
      if (result.available && (result.items.length !== event.created_count + event.duplicate_count || result.items.filter(item => item.created).length !== event.created_count)) throw new Error("Import audit totals differ.");
      if (current()) setDetails({scope, epoch, requestId:event.request_id, ...result});
    }, "Candidate outcomes could not be loaded. Please retry.");
  }
  async function refreshRecovery(offset = 0) {
    await run(async current => {
      const page = await listHuntRecovery(job.client_id,job.id,token,offset);
      if (current()) {
        setRecovery({scope,epoch,...page});
        // A previous processing response may have been lost after commit.
        // Refresh the separately authorized candidate list only after a
        // persisted receipt confirms a saved or duplicate profile.
        if (page.batches.some(batch => batch.items.some(item => ["successful", "duplicate"].includes(item.status)))) onImported?.();
      }
    }, "Recoverable imports could not be loaded. Please retry.");
  }
  async function startRecovery() {
    const items = visiblePreview?.filter((_,index)=>selected[index]);
    if (!items?.length || !huntImportCanCommit(items)) { setError("Select a valid set of profiles to import."); return; }
    await run(async current => {
      let batch;
      try { batch = await startHuntRecovery(job.client_id,job.id,token,crypto.randomUUID(),items); }
      catch (err) { if (current()) { setPreview(null); setSelected([]); setFile(null); setInputKey(n=>n+1); } throw err; }
      if (current()) { setRecovery({scope,epoch,batches:[batch],offset:0,has_more:false}); setPreview(null); setSelected([]); setFile(null); setInputKey(n=>n+1); setNotice("Import saved. Continue pending profiles below. Load imports to see other batches."); }
    }, "Import could not be confirmed. Load recoverable imports before starting again.");
  }
  async function processRecovery(batch, onlyFailed = false) {
    await run(async current => {
      let latest = batch;
      const selectedOrdinals = batch.items.filter(item=>item.attempt < 100 && (onlyFailed ? item.status === "failed" : item.status === "pending")).map(item=>item.ordinal);
      for (const ordinal of selectedOrdinals) {
        if (!current()) return;
        const item = latest.items[ordinal-1];
        try { latest = await processHuntRecovery(job.client_id,job.id,token,batch.request_id,item,crypto.randomUUID()); }
        catch (err) { if (current()) setRecovery(null); throw err; }
        if (latest.items.length !== batch.items.length || latest.items.some((value,index)=>value.source_url !== batch.items[index].source_url || value.source_title !== batch.items[index].source_title)) { if (current()) setRecovery(null); throw new Error("Import items differ."); }
        if (!current()) return;
        setRecovery(previous=>previous?.scope === scope && previous.epoch === epoch ? {...previous,batches:previous.batches.map(value=>value.request_id === latest.request_id ? latest : value)} : previous);
      }
      if (current()) { setNotice("Processing finished. Review the per-profile outcomes below."); onImported?.(); }
    }, "Processing could not be confirmed. Reload recoverable imports to see the current state.");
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
    {visiblePreview && <section><h5>Review profiles</h5><p>Select the profiles to save. Existing URLs in this job will not be inserted again. File order is not a verified ranking or assessment.</p>
      {[10,25,50].map(count => <button key={count} type="button" disabled={disabled || busy || Boolean(pending) || visiblePreview.length < count} onClick={() => setSelected(visiblePreview.map((_, index) => index < count))}>Select first {count} rows</button>)}{" "}
      <button type="button" disabled={disabled || busy || Boolean(pending)} onClick={() => setSelected(visiblePreview.map(() => true))}>Select all rows</button>{" "}
      <button type="button" disabled={disabled || busy || Boolean(pending) || !selected.some(Boolean)} onClick={() => setSelected(visiblePreview.map(() => false))}>Clear row selection</button>
      <p>{selected.filter(Boolean).length} of {visiblePreview.length} rows selected.</p>
      <ol>{visiblePreview.map((item, index) => <li key={item.source_url}>
        <label><input type="checkbox" checked={Boolean(selected[index])} disabled={disabled || busy || Boolean(pending)} onChange={event => setSelected(current => current.map((value, i) => i === index ? event.target.checked : value))} /> {item.source_title}</label>{" "}
        <a href={item.source_url} target="_blank" rel="noopener noreferrer">View unverified profile</a>
      </li>)}</ol>
      <button type="button" disabled={disabled || busy || (!pending && !selected.some(Boolean))} onClick={saveSelection}>{pending ? "Retry same import" : "Import selected profiles"}</button>
      <button type="button" disabled={disabled || busy || Boolean(pending) || !selected.some(Boolean)} onClick={startRecovery}>Start recoverable import</button>
    </section>}
    <button type="button" disabled={disabled || busy || Boolean(pending)} onClick={()=>refreshRecovery()}>Load recoverable imports</button>
    {!disabled && recovery?.scope === scope && recovery.epoch === epoch && <section aria-label="Recoverable imports"><h5>Recoverable imports</h5>{recovery.batches.length === 0 && <p>No recoverable imports recorded.</p>}{recovery.batches.map(batch=><section key={batch.request_id}><h6>Import {batch.request_id}</h6><p>{batch.items.filter(item=>["successful","duplicate"].includes(item.status)).length} of {batch.items.length} completed; {batch.items.filter(item=>item.status === "failed").length} failed.</p><ul>{batch.items.map(item=><li key={item.ordinal}>{item.source_title}: {item.status}{item.error_code && " — profile could not be saved; review the supplied profile."}{item.attempt >= 100 && " Retry limit reached."}</li>)}</ul><button type="button" disabled={busy || !batch.items.some(item=>item.status === "pending")} onClick={()=>processRecovery(batch)}>Continue pending profiles</button>{" "}<button type="button" disabled={busy || !batch.items.some(item=>item.status === "failed" && item.attempt < 100)} onClick={()=>processRecovery(batch,true)}>Retry failed profiles</button></section>)}<button type="button" disabled={busy || recovery.offset === 0} onClick={()=>refreshRecovery(Math.max(0,recovery.offset-25))}>Previous recoverable imports</button>{" "}<button type="button" disabled={busy || !recovery.has_more} onClick={()=>refreshRecovery(recovery.offset+25)}>More recoverable imports</button></section>}
    <button type="button" disabled={disabled || busy} onClick={loadHistory}>Load import audit history</button>
    {!disabled && history?.scope === scope && history.epoch === epoch && <section><h5>Import audit history</h5>{history.events.length === 0 ? <p>No imports recorded.</p> : <ul>{history.events.map(event => <li key={event.request_id}>Request {event.request_id}: {event.created_count} saved, {event.duplicate_count} already present; recruiter {event.actor_id}; {new Date(event.created_at).toLocaleString()} <button type="button" disabled={busy} onClick={() => loadDetails(event)}>View candidate outcomes</button></li>)}</ul>}
      {details?.scope === scope && details.epoch === epoch && <section aria-label="Import candidate outcomes"><h6>Candidate outcomes for {details.requestId}</h6>{!details.available ? <p>Candidate outcomes were not recorded for this older import.</p> : <ul>{details.items.map(item => <li key={item.candidate_id}>Candidate {item.candidate_id}: {item.created ? "saved" : "already present"}</li>)}</ul>}</section>}
    </section>}
  </section>;
}
