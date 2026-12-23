"use client";
import { useEffect, useRef, useState } from "react";
import { Brand } from "../../components/Brand";
import { clearRecruiterSession } from "../../components/api";
import { resetRecoveryPassword } from "../../components/recovery";
import { recoveryProof } from "../../components/recoveryProof";

export default function ResetPassword() {
  const proof = useRef(null);
  const initialized = useRef(false);
  const [state, setState] = useState("loading");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [cleared, setCleared] = useState(true);
  useEffect(() => {
    if (initialized.current) return;
    initialized.current = true;
    proof.current = recoveryProof(window.location.hash);
    history.replaceState(null, "", window.location.pathname);
    setState(proof.current ? "ready" : "invalid");
  }, []);
  async function submit(event) {
    event.preventDefault();
    if (busy || !proof.current) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    const password = fields.get("password");
    if (password !== fields.get("confirm")) { setMessage("Passwords do not match."); return; }
    setBusy(true); setMessage("");
    try {
      const result = await resetRecoveryPassword(proof.current, password);
      proof.current = null; form.reset();
      if (result?.status !== "updated" || typeof result.sessions_revoked !== "boolean") throw new Error();
      // Clear this tab, but do not broadcast an account-wide marker: a different
      // recruiter may be signed in here, and the recovery proof is account-scoped.
      try { setCleared(clearRecruiterSession(window.sessionStorage)); }
      catch { setCleared(false); }
      setState(result.sessions_revoked ? "updated" : "unconfirmed");
    } catch {
      proof.current = null; form.reset();
      setState("invalid");
    } finally { setBusy(false); }
  }
  return <><Brand /><main className="frame account-layout"><section className="panel auth-panel">
    <h1>Reset password</h1>
    {state === "loading" && <p role="status">Checking your link…</p>}
    {state === "invalid" && <p role="alert">This link is invalid, expired, already used, or the change could not be confirmed. Request a new link.</p>}
    {state === "ready" && <form method="post" action="/password-recovery/reset" onSubmit={submit}>
      <label>New password<input name="password" type="password" minLength={15} maxLength={128} autoComplete="new-password" required /></label>
      <small>Use at least 15 characters.</small>
      <label>Confirm password<input name="confirm" type="password" minLength={15} maxLength={128} autoComplete="new-password" required /></label>
      {message && <p role="alert">{message}</p>}
      <button className="btn" disabled={busy}>{busy ? "Please wait…" : "Save password"}</button>
    </form>}
    {state === "updated" && <p role="status">Password updated. Sign in again. Other tabs or devices may retain access until their tokens expire; sign out of them as well.</p>}
    {state === "unconfirmed" && <p role="alert">Password updated, but signing out other sessions could not be confirmed. Sign out of other devices and contact your administrator.</p>}
    {!cleared && <p role="alert">This tab's stored session could not be cleared. Close this tab and contact your administrator.</p>}
    <p><a href={state === "invalid" ? "/forgot-password" : "/login"}>{state === "invalid" ? "Request a new link" : "Back to login"}</a></p>
  </section></main></>;
}
