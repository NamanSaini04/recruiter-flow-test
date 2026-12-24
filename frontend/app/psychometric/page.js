"use client";

import { useEffect, useRef, useState } from "react";
import { submitPsychometricCandidate, viewPsychometricCandidate } from "../../components/psychometricApi";

const RATINGS = ["Strongly disagree", "Disagree", "Neither agree nor disagree", "Agree", "Strongly agree"];

export default function PsychometricPage() {
  const secret = useRef(null), sequence = useRef(0), locked = useRef(false), frozen = useRef(null);
  const [data, setData] = useState(null), [values, setValues] = useState({});
  const [status, setStatus] = useState("loading"), [error, setError] = useState(""), [uncertain, setUncertain] = useState(false);

  async function load() {
    if (!secret.current || locked.current) return;
    const version = ++sequence.current;
    locked.current = true; setStatus("loading"); setError("");
    try {
      const value = await viewPsychometricCandidate(secret.current);
      if (version !== sequence.current) return;
      if (value.status === "completed") { secret.current = null; setData(null); setStatus("completed"); }
      else { setData(value); setStatus("ready"); }
    } catch (err) {
      if (version !== sequence.current) return;
      setData(null);
      if ([401,403,404].includes(err.status)) { secret.current = null; setStatus("unavailable"); }
      else { setStatus("load-error"); setError("The assessment could not be loaded. Please try again."); }
    } finally { if (version === sequence.current) locked.current = false; }
  }
  useEffect(() => {
    // Fragments are never sent to the server. Remove the capability before
    // requests or rendering and keep it in memory only, not browser storage.
    if (!secret.current && window.location.hash) {
      const fragment = new URLSearchParams(window.location.hash.slice(1));
      const found = fragment.getAll("token");
      secret.current = found.length === 1 ? found[0] : null;
      window.history.replaceState(null, "", window.location.pathname);
    }
    if (!secret.current) setStatus("unavailable");
    else void load();
    return () => { sequence.current++; locked.current = false; };
  }, []);

  async function submit(event) {
    event.preventDefault();
    if (locked.current || !secret.current || !data) return;
    setError("");
    if (!frozen.current) {
      if (!globalThis.crypto?.randomUUID) { setError("This browser cannot safely submit. Please use a current browser and reopen the original link."); return; }
      const responses = [];
      for (const item of data.items) {
        const value = values[item.id];
        if (item.part === "A" && !item.options.some(option => option.id === value)) { setError("Please answer every question before submitting."); return; }
        if (item.part === "B" && (!Number.isInteger(value) || value < 1 || value > 5)) { setError("Please answer every question before submitting."); return; }
        if (item.part === "C" && (typeof value !== "string" || !value.trim() || value.length > 2000)) { setError("Please answer every question before submitting. Free-text answers must not exceed 2,000 characters."); return; }
        responses.push({item_id:item.id, value:typeof value === "string" ? value.trim() : value});
      }
      frozen.current = { requestId:globalThis.crypto.randomUUID(), expectedVersion:data.response_version, responses };
    }
    const attempt = frozen.current, current = ++sequence.current;
    locked.current = true; setStatus("submitting");
    try {
      await submitPsychometricCandidate(secret.current, data.assignment_id, attempt.requestId, attempt.expectedVersion, attempt.responses);
      if (current !== sequence.current) return;
      frozen.current = null; secret.current = null; setData(null); setValues({}); setUncertain(false); setStatus("completed");
    } catch (err) {
      if (current !== sequence.current) return;
      if ([401,403,404].includes(err.status)) { secret.current = null; frozen.current = null; setData(null); setValues({}); setStatus("unavailable"); return; }
      if (err.status === 422) { frozen.current = null; setUncertain(false); setStatus("ready"); setError("Please review your answers and try again."); return; }
      setUncertain(true); setStatus("ready"); setError("Your submission could not be confirmed. Retry the same answers below, or reopen the original link to check whether it was received.");
    } finally { if (current === sequence.current) locked.current = false; }
  }

  return <main style={{maxWidth:760, margin:"48px auto", padding:"0 24px"}}>
    <meta name="referrer" content="no-referrer" />
    <h1>Psychometric assessment</h1>
    {status === "loading" && <p role="status">Loading assessment…</p>}
    {status === "unavailable" && <p role="alert">This assessment link is unavailable. Please ask the recruiter for a new link.</p>}
    {status === "load-error" && <><p role="alert">{error}</p><button type="button" onClick={load}>Retry loading assessment</button></>}
    {status === "completed" && <section><h2>Assessment received</h2><p>Thank you for completing the assessment.</p></section>}
    {data && ["ready","submitting"].includes(status) && <>
      <p><strong>{data.source_kind === "fictional_demo" ? "Fictional demonstration only; not validated; not for hiring." : "Advisory and indicative, not validated; people make decisions."}</strong></p>
      <p>Choose the response closest to what you would really do. Answer honestly; there are no trick questions.</p>
      <p>For ratings, 1 means strongly disagree and 5 means strongly agree. Your answers are shared with the recruiter for assessment review.</p>
      <form onSubmit={submit}>
        <fieldset disabled={status === "submitting" || uncertain} style={{border:0,padding:0}}>
          {data.items.map((item,index) => <fieldset key={item.id} style={{marginBottom:24}}>
            <legend>{index + 1}. {item.stem}</legend>
            {item.part === "A" && item.options.map(option => <label key={option.id} style={{display:"block"}}><input type="radio" name={item.id} value={option.id} checked={values[item.id] === option.id} onChange={() => setValues(old => ({...old,[item.id]:option.id}))} /> {option.text}</label>)}
            {item.part === "B" && RATINGS.map((text,i) => <label key={text} style={{display:"block"}}><input type="radio" name={item.id} value={i+1} checked={values[item.id] === i+1} onChange={() => setValues(old => ({...old,[item.id]:i+1}))} /> {i+1} — {text}</label>)}
            {item.part === "C" && <textarea aria-label={`Answer to question ${index + 1}`} rows={5} maxLength={2000} value={values[item.id] || ""} onChange={e => setValues(old => ({...old,[item.id]:e.target.value}))} />}
          </fieldset>)}
        </fieldset>
        {error && <p role="alert">{error}</p>}
        <button type="submit" disabled={status === "submitting"}>{status === "submitting" ? "Submitting…" : uncertain ? "Retry same submission" : "Submit assessment"}</button>
      </form>
    </>}
  </main>;
}
