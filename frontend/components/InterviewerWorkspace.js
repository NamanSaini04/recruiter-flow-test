"use client";

import { useEffect, useRef, useState } from "react";
import { request } from "./api.js";
import { getInterviewerAssignment, interviewerUiAllowed, listInterviewerAssignments, listInterviewerScorecards, submitInterviewerScorecard } from "./interviewerApi.js";

function emptyFields(interview, scorecard) {
  return Object.fromEntries(interview.framework.competencies.map(c => {
    const saved = scorecard?.evaluations.find(item => item.competency_name === c.name);
    return [c.name, { rating: saved ? String(saved.rating) : "", evidence: saved?.evidence || "", note: saved?.note || "" }];
  }));
}

export function InterviewerWorkspace() {
  const token = useRef(null), pending = useRef(null), seq = useRef(0), lock = useRef(false), controller = useRef(null);
  const [enabled, setEnabled] = useState(false), [signedIn, setSignedIn] = useState(false);
  const [email, setEmail] = useState(""), [password, setPassword] = useState(""), [kind, setKind] = useState("apply");
  const [page, setPage] = useState(null), [current, setCurrent] = useState(null), [history, setHistory] = useState(null), [fields, setFields] = useState({});
  const [busy, setBusy] = useState(""), [error, setError] = useState(""), [notice, setNotice] = useState(""), [uncertain, setUncertain] = useState(false);
  function clearEvidence() { setPage(null); setCurrent(null); setHistory(null); setFields({}); pending.current = null; setUncertain(false); }
  function clearSession() { token.current = null; setSignedIn(false); setPassword(""); clearEvidence(); }
  useEffect(() => { setEnabled(interviewerUiAllowed(window.location)); return () => { seq.current++; controller.current?.abort(); token.current = null; pending.current = null; }; }, []);

  async function run(label, action) {
    if (!enabled || lock.current) return;
    lock.current = true; setBusy(label); setError(""); setNotice("");
    const n = ++seq.current, abort = new AbortController(); controller.current = abort;
    const currentRequest = () => n === seq.current;
    let timer;
    try {
      const deadline = new Promise((_, reject) => { timer = setTimeout(() => { abort.abort(); const e = new Error("Timed out"); e.code = "INTERVIEWER_TIMEOUT"; reject(e); }, 15000); });
      await Promise.race([action(currentRequest, abort.signal), deadline]);
    } catch (err) {
      if (!currentRequest()) return;
      if (err.code === "INTERVIEWER_TIMEOUT") { seq.current++; lock.current = false; setBusy(""); }
      if ([401, 403, 404, 503].includes(err.status)) {
        const hadPending = Boolean(pending.current); clearSession();
        setError(hadPending ? "Access is unavailable and the save could not be confirmed. Sign in and inspect the assignment before submitting again." : "Interviewer access is disabled or unavailable.");
      } else if (label === "save" && pending.current) {
        if ([409, 422].includes(err.status) && !pending.current.uncertain) {
          pending.current = null; setUncertain(false); setCurrent(null); setHistory(null); setFields({});
          setError("The scorecard was not saved. Reload the assignment before editing again.");
        } else { pending.current.uncertain = true; setUncertain(true); setError("The save could not be confirmed. Retry the same request, or inspect the assignment after signing in again."); }
      } else {
        if (label === "open" || label === "list" || label === "history") { setCurrent(null); setHistory(null); setFields({}); }
        setError(label === "login" ? "Sign in could not be confirmed." : "The interviewer request could not be completed. Please retry.");
      }
    } finally { clearTimeout(timer); if (currentRequest()) { lock.current = false; setBusy(""); } if (controller.current === abort) controller.current = null; }
  }

  async function signIn(event) {
    event.preventDefault(); if (!enabled || !email.trim() || !password) return;
    const credential = password; setPassword("");
    await run("login", async (currentRequest, signal) => {
      const result = await request("/session", { signal, body: { email: email.trim(), password: credential } });
      if (!result || typeof result.access_token !== "string" || !result.access_token || result.access_token.length > 12000) throw new Error("Invalid session.");
      if (currentRequest()) { token.current = result.access_token; clearEvidence(); setSignedIn(true); setNotice("Signed in to the fictional local interviewer workspace."); }
    });
  }

  async function signOut() {
    const old = token.current, hadPending = Boolean(pending.current), n = ++seq.current; controller.current?.abort(); controller.current = null; lock.current = false; setBusy(""); clearSession(); setError(""); setNotice(hadPending ? "Signed out locally. The scorecard save and server sign-out were not confirmed; inspect the assignment before submitting again." : "Signed out locally. Server sign-out could not be confirmed.");
    if (!old) return;
    const abort = new AbortController(), timer = setTimeout(() => abort.abort(), 15000);
    try { await request("/logout", { token: old, body: {}, signal: abort.signal }); if (n === seq.current) setNotice(hadPending ? "Signed out. The scorecard save was not confirmed; inspect the assignment before submitting again." : "Signed out."); }
    catch { /* Keep the explicit unconfirmed message. */ } finally { clearTimeout(timer); }
  }

  async function load(nextKind = kind, offset = 0) {
    if (!token.current || pending.current) return;
    setCurrent(null); setHistory(null); setFields({});
    await run("list", async (currentRequest, signal) => { const result = await listInterviewerAssignments(token.current, nextKind, offset, signal); if (currentRequest()) { setKind(nextKind); setPage({ ...result, offset }); } });
  }
  async function open(assignment) {
    if (!token.current || pending.current) return;
    setCurrent(null); setHistory(null); setFields({});
    await run("open", async (currentRequest, signal) => {
      const result = await getInterviewerAssignment(token.current, assignment.id, assignment.candidate_kind, signal);
      if (!["client_id", "job_id", "interview_id", "grant_id", "interviewer_id", "created_by"].every(key => result.assignment[key].toLowerCase() === assignment[key].toLowerCase())) throw new Error("Assignment scope changed.");
      if (currentRequest()) { setCurrent(result); setFields(emptyFields(result.interview, result.scorecard)); }
    });
  }
  async function loadHistory(offset = 0) {
    if (!current || !token.current || pending.current) return;
    setHistory(null);
    await run("history", async (currentRequest, signal) => { const result = await listInterviewerScorecards(token.current, current, offset, signal); if (currentRequest()) setHistory({ ...result, offset }); });
  }
  async function save(event) {
    event.preventDefault(); if (!current || !token.current || current.interview.status === "cancelled") return;
    if (!pending.current) {
      if (!globalThis.crypto?.randomUUID) { setError("This browser cannot safely submit a scorecard."); return; }
      const evaluations = [];
      for (const competency of current.interview.framework.competencies) {
        const item = fields[competency.name], rating = item.rating.trim();
        if (!rating) {
          if (item.evidence.trim() || item.note.trim()) { setError(`Choose a rating for ${competency.name}, or clear its evidence and note.`); return; }
          continue;
        }
        const value = Number(rating);
        if (!Number.isInteger(value) || value < 1 || value > 5 || !item.evidence.trim()) { setError(`Enter a whole-number rating from 1 to 5 and evidence for ${competency.name}.`); return; }
        evaluations.push({ competency_name: competency.name, rating: value, evidence: item.evidence.trim(), note: item.note.trim() });
      }
      if (!evaluations.length) { setError("Enter at least one rating with supporting evidence."); return; }
      pending.current = { body: { request_id: globalThis.crypto.randomUUID(), expected_revision: current.scorecard?.revision || 0, candidate_kind: current.assignment.candidate_kind, evaluations }, uncertain: false };
    }
    const attempt = pending.current;
    await run("save", async (currentRequest, signal) => {
      const saved = await submitInterviewerScorecard(token.current, current, attempt.body, signal);
      if (currentRequest()) { pending.current = null; setUncertain(false); setHistory(null); setCurrent({ ...current, scorecard: saved }); setFields(emptyFields(current.interview, saved)); setNotice("Human scorecard saved as a separate version. The interview record and AI scores are unchanged."); }
    });
  }

  if (!enabled) return <main style={{ maxWidth: 900, margin: "48px auto", padding: "0 24px" }}><h1>Interviewer workspace</h1><p role="status">Fictional local interviewer access is disabled or unavailable.</p></main>;
  return <main style={{ maxWidth: 1100, margin: "48px auto", padding: "0 24px" }}><meta name="referrer" content="no-referrer" /><h1>Fictional local interviewer workspace</h1>
    <p>Isolated development only. A recruiter must assign each interview. Human observations are advisory; people make hiring decisions.</p>
    {!signedIn ? <form onSubmit={signIn}><label>Fictional local email <input type="email" value={email} autoComplete="username" maxLength={320} disabled={Boolean(busy)} onChange={e => setEmail(e.target.value)} required /></label>{" "}<label>Password <input type="password" value={password} autoComplete="current-password" disabled={Boolean(busy)} onChange={e => setPassword(e.target.value)} required /></label>{" "}<button type="submit" disabled={Boolean(busy)}>{busy === "login" ? "Signing in…" : "Sign in"}</button></form> : <>
      <button type="button" onClick={signOut}>Sign out</button>{" "}
      <button type="button" disabled={Boolean(busy) || uncertain} onClick={() => load("apply")}>Load assigned APPLY interviews</button>{" "}
      <button type="button" disabled={Boolean(busy) || uncertain} onClick={() => load("hunt")}>Load assigned HUNT interviews</button>
      {page && <section aria-label="Assigned interviews"><h2>Assigned {kind.toUpperCase()} interviews</h2>{page.items.length === 0 ? <p>No assigned interviews on this page.</p> : <ul>{page.items.map(item => <li key={item.id}>Interview {item.interview_id}. <button type="button" disabled={Boolean(busy) || uncertain} onClick={() => open(item)}>Open assigned interview</button></li>)}</ul>}
        <button type="button" disabled={Boolean(busy) || uncertain || page.offset === 0} onClick={() => load(kind, Math.max(0, page.offset - 25))}>Previous assignments</button>{" "}<button type="button" disabled={Boolean(busy) || uncertain || !page.has_more} onClick={() => load(kind, page.offset + 25)}>More assignments</button></section>}
      {current && <section aria-label="Assigned interview"><h2>Assigned interview</h2><p>{current.interview.candidate_kind.toUpperCase()} record {current.interview.candidate_id}; {current.interview.status}; {new Date(current.interview.scheduled_at).toLocaleString()}; {current.interview.duration_minutes} minutes.</p>
        <p>The approved guide is captured with the interview. Only enter job-relevant observations; do not infer personality or protected characteristics from facial expressions or voice.</p>
        {current.interview.questions.map(q => <p key={q.id}><strong>{q.competency_name}:</strong> {q.question}</p>)}
        <form onSubmit={save}><h3>Human competency scorecard</h3><p>Rate only competencies with supporting evidence, from 1 to 5. Unscored competencies remain unavailable. These ratings are separate from AI scores and hiring decisions.</p>
          {current.interview.framework.competencies.map(c => { const item = fields[c.name]; return <fieldset key={c.name}><legend>{c.name} ({c.weight}% captured weight)</legend><p>{c.description}</p>
            <label>Rating for {c.name} <select value={item.rating} disabled={Boolean(busy) || uncertain || current.interview.status === "cancelled"} onChange={e => setFields(old => ({ ...old, [c.name]: { ...item, rating: e.target.value } }))}><option value="">Not scored</option>{[1, 2, 3, 4, 5].map(n => <option key={n} value={n}>{n}</option>)}</select></label>{" "}
            <label>Evidence for {c.name} <textarea maxLength={2000} value={item.evidence} disabled={Boolean(busy) || uncertain || current.interview.status === "cancelled"} onChange={e => setFields(old => ({ ...old, [c.name]: { ...item, evidence: e.target.value } }))} /></label>{" "}
            <label>Note for {c.name} <textarea maxLength={2000} value={item.note} disabled={Boolean(busy) || uncertain || current.interview.status === "cancelled"} onChange={e => setFields(old => ({ ...old, [c.name]: { ...item, note: e.target.value } }))} /></label></fieldset>; })}
          {current.interview.status === "cancelled" ? <p>Cancelled interviews cannot be scored.</p> : <button type="submit" disabled={Boolean(busy)}>{busy === "save" ? "Saving…" : uncertain ? "Retry same scorecard" : "Save scorecard"}</button>}
        </form>
        {current.scorecard && <p>Latest scorecard version: {current.scorecard.revision}.</p>}
        <button type="button" disabled={Boolean(busy) || uncertain} onClick={() => loadHistory()}>Load scorecard history</button>
        {history && <section aria-label="Scorecard history"><h3>Scorecard history</h3>{history.items.length === 0 ? <p>No scorecards recorded.</p> : <ul>{history.items.map(card => <li key={card.request_id}>Version {card.revision} at {new Date(card.created_at).toLocaleString()}<ul>{card.evaluations.map(item => <li key={item.competency_name}>{item.competency_name}: {item.rating}/5. Evidence: {item.evidence}{item.note ? `; note: ${item.note}` : ""}</li>)}</ul></li>)}</ul>}
          <button type="button" disabled={Boolean(busy) || history.offset === 0} onClick={() => loadHistory(Math.max(0, history.offset - 25))}>Previous scorecards</button>{" "}<button type="button" disabled={Boolean(busy) || !history.has_more} onClick={() => loadHistory(history.offset + 25)}>More scorecards</button></section>}
        {uncertain && <p role="alert">This scorecard save is unconfirmed. Retrying sends the same request. Reloading loses the in-memory retry; inspect the assignment before submitting again.</p>}
      </section>}
    </>}
    {busy && <p role="status">{busy === "login" ? "Signing in…" : "Loading…"}</p>}{error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
  </main>;
}
