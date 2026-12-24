"use client";

import { useEffect, useRef, useState } from "react";
import { getCapturedScreeningQuestions } from "./screeningContext";

export function CapturedScreeningAnswers({ clientId, jobId, application, token, disabled, onAuthError, onAccessDenied }) {
  const scope = `${clientId}:${jobId}:${application.id}:${application.screening_revision}:${application.answers.length}:${token}`;
  // Identity, not just text equality, prevents an old A response from being
  // accepted after the mounted component has transitioned A → B → A.
  const scopeRef = useRef({ value: scope });
  if (scopeRef.current.value !== scope) scopeRef.current = { value: scope };
  const scopeIdentity = scopeRef.current;
  const [view, setView] = useState({ scope: scopeIdentity, state: "idle", questions: null });
  const visible = view.scope === scopeIdentity ? view : { state: "idle", questions: null };
  const seq = useRef(0), abort = useRef(null), blocked = useRef(disabled), mounted = useRef(true); blocked.current = disabled;

  useEffect(() => { mounted.current = true; return () => { mounted.current = false; seq.current++; abort.current?.abort(); }; }, [scopeIdentity]);
  useEffect(() => {
    if (disabled) { seq.current++; abort.current?.abort(); setView({ scope: scopeIdentity, state: "idle", questions: null }); }
  }, [disabled, scopeIdentity]);

  async function load() {
    if (blocked.current) return;
    abort.current?.abort();
    const version = ++seq.current, controller = new AbortController(); abort.current = controller;
    const isCurrent = () => seq.current === version && scopeRef.current === scopeIdentity && !blocked.current;
    setView({ scope: scopeIdentity, state: "loading", questions: null });
    const timer = setTimeout(() => controller.abort(), 15000);
    try {
      const questions = await getCapturedScreeningQuestions(clientId, jobId, application.id, token,
        application.screening_revision, application.answers.length, controller.signal);
      if (isCurrent()) setView({ scope: scopeIdentity, state: "ready", questions });
    } catch (err) {
      if ([401, 403, 404].includes(err.status)) {
        // A denial for the same mounted scope remains significant even if
        // a busy/close transition cancelled the read before it arrived.
        if (!mounted.current || scopeRef.current !== scopeIdentity) return;
        if (isCurrent()) setView({ scope: scopeIdentity, state: "denied", questions: null });
        onAccessDenied?.();
        if (err.status === 401) onAuthError?.(err);
      } else if (isCurrent()) setView({ scope: scopeIdentity, state: "unavailable", questions: null });
    } finally {
      clearTimeout(timer);
      if (abort.current === controller) abort.current = null;
    }
  }

  function toggle(event) {
    if (event.currentTarget.open) void load();
    else { seq.current++; abort.current?.abort(); setView({ scope: scopeIdentity, state: "idle", questions: null }); }
  }

  return <details style={{ marginTop: 16 }} onToggle={toggle}>
    <summary>View screening answers</summary>
    {disabled ? <p role="status">Screening answers are temporarily unavailable.</p> : visible.state === "denied" ?
      <p role="alert">Applicant access is unavailable.</p> : <>
      {visible.state === "loading" && <p role="status">Loading captured screening questions…</p>}
      {visible.state === "idle" && <button type="button" onClick={load}>Load captured questions</button>}
      {visible.state === "unavailable" && <><p role="alert">Captured screening questions are unavailable. Answers are shown by question number only.</p>
        <button type="button" onClick={load}>Retry captured questions</button></>}
      {(visible.state === "ready" || visible.state === "unavailable") && application.answers.map((item, index) => <div key={item.question_id} style={{ marginTop: 16 }}>
        <strong>{visible.questions?.[index] ?? `Question ${item.question_id}`}</strong>
        <p style={{ whiteSpace: "pre-wrap" }}>{item.answer}</p>
      </div>)}
    </>}
  </details>;
}
