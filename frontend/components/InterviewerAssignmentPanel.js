"use client";

import { useEffect, useRef, useState } from "react";
import { interviewerUiAllowed } from "./interviewerApi.js";
import { clearInterviewerRecovery, createOwnerInterviewAssignment, interviewerOwnerUuid, interviewerRecoveryKey,
  listOwnerInterviewAssignments, listOwnerInterviewEvents, listOwnerInterviewScores,
  ownerInterviewAssignable, ownerInterviewScope, readInterviewerRecovery, rememberInterviewerRecovery,
  revokeOwnerInterviewAssignment } from "./interviewerOwnerApi.js";

const same = (a, b) => interviewerOwnerUuid(a) && interviewerOwnerUuid(b) && a.toLowerCase() === b.toLowerCase();

// The owner can recover assignment metadata even if the interview content
// gate closes. An optional selected interview enables issuance and scorecards.
export function InterviewerAssignmentPanel({ job, record, token, disabled, accessEpoch, onAuthError, onAccessDenied }) {
  const [enabled, setEnabled] = useState(false), [manualId, setManualId] = useState(""), [manualKind, setManualKind] = useState("apply");
  const [scopeShown, setScopeShown] = useState(""), [shownEpoch, setShownEpoch] = useState(accessEpoch);
  const [grantId, setGrantId] = useState(""), [assignments, setAssignments] = useState(null), [events, setEvents] = useState(null), [scores, setScores] = useState(null);
  const [pending, setPending] = useState(null), [recovery, setRecovery] = useState(null), [recoveryReady, setRecoveryReady] = useState(false), [recoveryFound, setRecoveryFound] = useState(false);
  const [busy, setBusy] = useState(""), [error, setError] = useState(""), [notice, setNotice] = useState("");
  const seq = useRef(0), lock = useRef(false), controller = useRef(null), pendingRef = useRef(null), recoveryKeyRef = useRef(null);
  const latestDisabled = useRef(disabled), latestEpoch = useRef(accessEpoch), latestScope = useRef("");
  latestDisabled.current = disabled; latestEpoch.current = accessEpoch;

  const selected = record && interviewerOwnerUuid(record.id) && ["apply", "hunt"].includes(record.candidate_kind) ? record : null;
  const assignable = ownerInterviewAssignable(selected);
  let scope = null;
  try { scope = ownerInterviewScope({ owner_id: job?.owner_id, client_id: job?.client_id, job_id: job?.id,
    interview_id: selected?.id || manualId, candidate_kind: selected?.candidate_kind || manualKind }); } catch { /* manual recovery may be incomplete */ }
  const scopeKey = scope ? [scope.owner_id, scope.client_id, scope.job_id, scope.interview_id, scope.candidate_kind].join(":") : "";
  // A status/revision change is a new view epoch even for the same ID. In
  // particular, a late create response must not revive a canceled view.
  const identity = scopeKey + ":" + (token || "") + ":" + (selected ? `${selected.status}:${selected.revision}` : "manual");
  latestScope.current = identity;
  const visible = Boolean(enabled && !disabled && scope && token && scopeShown === identity && shownEpoch === accessEpoch);

  function clearData() { setAssignments(null); setEvents(null); setScores(null); }
  function clearRecovery(id) {
    if (!recoveryKeyRef.current || !id) return false;
    try { clearInterviewerRecovery(window.sessionStorage, recoveryKeyRef.current, id); setRecovery(null); setRecoveryFound(false); return true; }
    catch { return false; }
  }
  useEffect(() => { setEnabled(interviewerUiAllowed(window.location)); return () => { seq.current++; controller.current?.abort(); }; }, []);
  useEffect(() => {
    seq.current++; controller.current?.abort(); controller.current = null; lock.current = false;
    pendingRef.current = null; recoveryKeyRef.current = null; setPending(null); setRecovery(null); setRecoveryReady(false); setRecoveryFound(false);
    clearData(); setGrantId(""); setBusy(""); setError(""); setNotice(""); setScopeShown(identity); setShownEpoch(accessEpoch);
    if (!enabled || disabled || !scope || !token) return;
    let active = true;
    interviewerRecoveryKey(scope).then(key => {
      if (!active || latestScope.current !== identity || latestEpoch.current !== accessEpoch || latestDisabled.current) return;
      const value = readInterviewerRecovery(window.sessionStorage, key);
      recoveryKeyRef.current = key; setRecovery(value); setRecoveryReady(true);
    }).catch(() => { if (active && latestScope.current === identity) { setRecoveryReady(false); setError("Safe assignment recovery is unavailable. Metadata can still be loaded."); } });
    return () => { active = false; };
  }, [identity, accessEpoch, enabled, disabled]);

  async function run(label, action) {
    if (!visible || lock.current) return;
    lock.current = true; setBusy(label); setError(""); setNotice("");
    const attempt = pendingRef.current, n = ++seq.current, abort = new AbortController(); controller.current = abort;
    const current = () => n === seq.current && latestScope.current === identity && latestEpoch.current === accessEpoch && !latestDisabled.current;
    try { await action(current, abort.signal); }
    catch (err) {
      if (!current()) { if (attempt) attempt.uncertain = true; return; }
      if (err.status === 401) onAuthError?.(err);
      if ([401, 403].includes(err.status)) onAccessDenied?.();
      const mutation = pendingRef.current;
      if (mutation && [404, 409, 422].includes(err.status) && !mutation.uncertain) {
        if (mutation.type !== "assign" || clearRecovery(mutation.body.id)) { pendingRef.current = null; setPending(null); }
        clearData(); setError("The change was not saved. Reload assignment metadata and check the interview or role grant.");
      } else if (mutation) {
        mutation.uncertain = true; setPending({ ...mutation }); clearData();
        setError("The change could not be confirmed. Retry the same request or load assignment metadata before another change.");
      } else {
        if ([401, 403, 404, 503].includes(err.status)) clearData();
        setError(err.status === 503 ? "Interviewer access is disabled or unavailable." : "Assignment information could not be loaded.");
      }
    } finally {
      if (!current() && attempt) attempt.uncertain = true;
      if (current()) { lock.current = false; setBusy(""); }
      if (controller.current === abort) controller.current = null;
    }
  }

  async function loadAssignments(offset = 0) {
    await run("assignments", async (current, signal) => {
      const data = await listOwnerInterviewAssignments(token, scope, offset, signal);
      if (!current()) return;
      setAssignments({ ...data, offset });
      const revocation = pendingRef.current?.type === "revoke" ? pendingRef.current : null;
      if (revocation && data.items.some(item => same(item.id, revocation.assignment.id) && item.state === "revoked")) {
        pendingRef.current = null; setPending(null); setNotice("The revocation was confirmed in assignment metadata.");
      }
      const marker = recovery || (pendingRef.current?.type === "assign" ? pendingRef.current.body.id : null);
      const found = marker && data.items.find(item => same(item.id, marker));
      if (found) {
        const attempt = pendingRef.current?.type === "assign" ? pendingRef.current : null;
        if (attempt && !same(found.grant_id, attempt.body.grant_id)) { clearData(); setRecoveryFound(false); setError("The matching assignment has an unexpected role grant. Recovery remains open."); return; }
        if (!attempt) { setRecoveryFound(true); setNotice("An assignment with the saved ID was found. Its original role grant cannot be verified after reload; review its metadata before continuing."); }
        else if (clearRecovery(marker)) { pendingRef.current = null; setPending(null); setNotice("The unconfirmed assignment was found. Review or revoke it below."); }
        else setError("The assignment was found, but recovery storage could not be cleared.");
      } else if (marker) setNotice("The assignment was not found on this page. An earlier request may still complete; check again before issuing another.");
    });
  }
  async function loadEvents(offset = 0) {
    setEvents(null);
    await run("events", async (current, signal) => { const data = await listOwnerInterviewEvents(token, scope, offset, signal); if (current()) setEvents({ ...data, offset }); });
  }
  async function loadScores(offset = 0) {
    if (!selected?.framework) return;
    setScores(null);
    await run("scores", async (current, signal) => { const data = await listOwnerInterviewScores(token, scope, selected.framework, offset, signal); if (current()) setScores({ ...data, offset }); });
  }
  async function execute() {
    const attempt = pendingRef.current;
    if (!attempt) return;
    await run(attempt.type, async (current, signal) => {
      const saved = attempt.type === "assign"
        ? await createOwnerInterviewAssignment(token, scope, attempt.body, signal)
        : await revokeOwnerInterviewAssignment(token, scope, attempt.assignment, attempt.requestId, signal);
      if (!current()) { attempt.uncertain = true; return; }
      if (attempt.type === "assign" && !clearRecovery(attempt.body.id)) { attempt.uncertain = true; setPending({ ...attempt }); throw new Error("Recovery storage unavailable."); }
      pendingRef.current = null; setPending(null); clearData(); setGrantId("");
      setNotice(saved.state === "revoked" ? "Assignment revoked." : saved.state === "scope_unavailable" ? "Assignment exists, but its scope is unavailable." : "Assignment saved. No invitation was sent.");
    });
  }
  async function assign(event) {
    event.preventDefault();
    if (!visible || !assignable || pendingRef.current || recovery || !recoveryReady || !recoveryKeyRef.current || !interviewerOwnerUuid(grantId)) return;
    if (!globalThis.crypto?.randomUUID) { setError("Safe assignment identifiers are unavailable."); return; }
    const body = { id: crypto.randomUUID(), request_id: crypto.randomUUID(), grant_id: grantId, candidate_kind: scope.candidate_kind };
    try { rememberInterviewerRecovery(window.sessionStorage, recoveryKeyRef.current, body.id); }
    catch { setRecoveryReady(false); setError("Safe assignment recovery is unavailable; the request was not sent."); return; }
    const attempt = { type: "assign", body, uncertain: false }; pendingRef.current = attempt; setPending(attempt); setRecovery(body.id);
    await execute();
  }
  async function revoke(assignment) {
    if (!visible || pendingRef.current || recovery || !globalThis.crypto?.randomUUID) return;
    const attempt = { type: "revoke", assignment, requestId: crypto.randomUUID(), uncertain: false };
    pendingRef.current = attempt; setPending(attempt); await execute();
  }
  function forgetRecovery() {
    const marker = recovery || (pendingRef.current?.type === "assign" ? pendingRef.current.body.id : null);
    if (clearRecovery(marker)) { pendingRef.current = null; setPending(null); setNotice("Recovery marker removed. Check metadata again: an earlier request could still complete."); }
    else setError("Recovery storage could not be cleared.");
  }

  if (!enabled) return null;
  return <section aria-label="Interviewer assignments" style={{ marginTop: 16 }}>
    <h3>Interviewer assignments</h3>
    <p>Fictional isolated development only. Existing role grants are required; no invitation or external sharing is sent. Interviewer IDs are historical references and do not prove a current account identity. Interviewer ratings are separate human evidence and do not change AI scores or released snapshots.</p>
    {!selected && <><p>To recover assignment metadata when interview content is unavailable, enter the interview ID and source.</p>
      <label>Interview ID <input value={manualId} maxLength={36} autoComplete="off" disabled={disabled || Boolean(busy)} onChange={event => setManualId(event.target.value.trim())} /></label>{" "}
      <label>Source <select value={manualKind} disabled={disabled || Boolean(busy)} onChange={event => setManualKind(event.target.value)}><option value="apply">APPLY</option><option value="hunt">HUNT</option></select></label></>}
    {selected && !disabled && <><p>Selected interview: {selected.id} ({selected.candidate_kind.toUpperCase()}).</p><p>Older interviews may not be assignable. If this assignment is unavailable, schedule a fresh interview and try again.</p></>}
    {!scope && <p>Enter a valid interview ID to load assignment metadata.</p>}
    {visible && <>
      {recovery && <div role="status"><p>Assignment {recovery} is unconfirmed. Load metadata to find it; if absent, it may still complete later. After a reload the stored ID cannot confirm which role grant was requested.</p><button type="button" disabled={Boolean(busy)} onClick={forgetRecovery}>{recoveryFound ? "Continue after reviewing metadata" : "Forget unconfirmed assignment"}</button></div>}
      {selected?.status === "cancelled" && <p>This interview is canceled. New assignments are unavailable; metadata, revocation and historical scorecards remain available.</p>}
      {selected && <form onSubmit={assign}><label>Existing fictional interviewer role-grant ID <input value={grantId} maxLength={36} autoComplete="off" spellCheck={false} disabled={!assignable || Boolean(busy) || Boolean(pending) || Boolean(recovery)} onChange={event => setGrantId(event.target.value.trim())} /></label>{" "}<button type="submit" disabled={!assignable || Boolean(busy) || Boolean(pending) || Boolean(recovery) || !recoveryReady || !interviewerOwnerUuid(grantId)}>Assign interviewer</button></form>}
      {pending && <button type="button" disabled={Boolean(busy) || (pending.type === "assign" && !assignable)} onClick={execute}>Retry same {pending.type === "assign" ? "assignment" : "revocation"}</button>}{" "}
      <button type="button" disabled={Boolean(busy)} onClick={() => loadAssignments(0)}>Load assignment metadata</button>{" "}
      <button type="button" disabled={Boolean(busy)} onClick={() => loadEvents(0)}>Load assignment history</button>{" "}
      {selected?.framework && <button type="button" disabled={Boolean(busy)} onClick={() => loadScores(0)}>Load interviewer scorecards</button>}
      {assignments && <div><h4>Assignments</h4>{assignments.items.length === 0 ? <p>No assignments on this page.</p> : <ul>{assignments.items.map(item => <li key={item.id}>Assignment {item.id}; role grant {item.grant_id}; interviewer {item.interviewer_id}; {item.state}. {item.state !== "revoked" && <button type="button" disabled={Boolean(busy) || Boolean(pending) || Boolean(recovery)} onClick={() => revoke(item)}>Revoke access</button>}</li>)}</ul>}
        <button type="button" disabled={Boolean(busy) || assignments.offset === 0} onClick={() => loadAssignments(Math.max(0, assignments.offset - 25))}>Previous assignments</button>{" "}<button type="button" disabled={Boolean(busy) || !assignments.has_more} onClick={() => loadAssignments(assignments.offset + 25)}>Next assignments</button></div>}
      {events && <div><h4>Assignment history</h4><p>Actor IDs are historical references; an account may no longer be available.</p>{events.events.length === 0 ? <p>No events on this page.</p> : <ul>{events.events.map(item => <li key={item.id}>{item.action}; assignment {item.assignment_id}; actor {item.actor_id || "system"}; revision {item.revision}.</li>)}</ul>}
        <button type="button" disabled={Boolean(busy) || events.offset === 0} onClick={() => loadEvents(Math.max(0, events.offset - 25))}>Previous events</button>{" "}<button type="button" disabled={Boolean(busy) || !events.has_more} onClick={() => loadEvents(events.offset + 25)}>Next events</button></div>}
      {scores && <div><h4>Human interview scorecards</h4>{scores.items.length === 0 ? <p>No scorecards on this page.</p> : <ul>{scores.items.map(item => <li key={`${item.assignment_id}:${item.revision}`}>Interviewer {item.interviewer_id}; version {item.revision}<ul>{item.evaluations.map(value => <li key={value.competency_name}>{value.competency_name}: {value.rating} / 5. Evidence: {value.evidence}{value.note ? `; Note: ${value.note}` : ""}</li>)}</ul></li>)}</ul>}
        <button type="button" disabled={Boolean(busy) || scores.offset === 0} onClick={() => loadScores(Math.max(0, scores.offset - 25))}>Previous scorecards</button>{" "}<button type="button" disabled={Boolean(busy) || !scores.has_more} onClick={() => loadScores(scores.offset + 25)}>Next scorecards</button><p>Competencies without a human rating remain unavailable. These ratings do not alter AI scores.</p></div>}
    </>}
    {busy && <p role="status">Loading…</p>}{notice && <p role="status">{notice}</p>}{error && <p role="alert">{error}</p>}
  </section>;
}
