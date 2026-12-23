"use client";
import { useEffect, useState } from "react";
import { Brand } from "../../components/Brand";
import { requestRecovery } from "../../components/recovery";

export default function ForgotPassword() {
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { setReady(true); }, []);
  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    const email = String(new FormData(event.currentTarget).get("email") || "").trim();
    setBusy(true); setError("");
    try { await requestRecovery(email); setSent(true); }
    catch { setError("The request could not be completed. Please try again later."); }
    finally { setBusy(false); }
  }
  return <><Brand /><main className="frame account-layout"><section className="panel auth-panel">
    <h1>Forgot password</h1>
    {sent ? <p role="status">If an account exists for that email, a recovery link may be sent. Check your inbox.</p> :
      <form method="post" action="/password-recovery/request" onSubmit={submit}>
        <label>Email<input name="email" type="email" autoComplete="email" maxLength={320} required /></label>
        {error && <p role="alert">{error}</p>}
        <button className="btn" disabled={!ready || busy}>{busy ? "Please wait…" : "Send recovery link"}</button>
      </form>}
    <p><a href="/login">Back to login</a></p>
  </section></main></>;
}
