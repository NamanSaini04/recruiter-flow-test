"use client";
import { useEffect, useRef, useState } from "react";
import { Brand } from "../../../components/Brand";
import { request, clearRecruiterSession } from "../../../components/api";
import { authLinkProof } from "../../../components/authLinkProof";

export default function AuthCallback() {
  const initialized = useRef(false);
  const inviteToken = useRef(null);
  const [state, setState] = useState("checking");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    if (initialized.current) return;
    initialized.current = true;
    const proof = authLinkProof(window.location.hash);
    window.history.replaceState(null, "", window.location.pathname);
    if (!proof) { setState("invalid"); return; }
    void (async () => {
      try {
        const result = await request("/auth/verify-link", { body: proof, referrerPolicy: "no-referrer" });
        if (proof.type === "email_change") {
          if (result.status !== "confirmed") throw new Error();
          setState("confirmed");
        } else {
          if (typeof result.access_token !== "string" || !result.access_token) throw new Error();
          if (proof.type === "invite") {
            inviteToken.current = result.access_token;
            setState("password");
          } else {
            if (!clearRecruiterSession(window.sessionStorage)) throw new Error();
            window.sessionStorage.setItem("session", result.access_token);
            window.location.replace("/workspace");
          }
        }
      } catch {
        inviteToken.current = null;
        setState("invalid");
      }
    })();
  }, []);

  async function setPassword(event) {
    event.preventDefault();
    if (busy || !inviteToken.current) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    if (fields.get("password") !== fields.get("confirm")) { setMessage("Passwords do not match."); return; }
    setBusy(true); setMessage("");
    try {
      const result = await request("/auth/invite-password", {
        token: inviteToken.current, body: { password: fields.get("password") }, referrerPolicy: "no-referrer",
      });
      if (result.status !== "updated" || !clearRecruiterSession(window.sessionStorage)) throw new Error();
      window.sessionStorage.setItem("session", inviteToken.current);
      inviteToken.current = null;
      form.reset();
      window.location.replace("/workspace");
    } catch {
      inviteToken.current = null;
      form.reset();
      setState("invalid");
    } finally { setBusy(false); }
  }

  return <><Brand /><main className="frame account-layout"><section className="panel auth-panel">
    <h1>Confirm your account</h1>
    {state === "checking" && <p role="status">Checking your link…</p>}
    {state === "invalid" && <p role="alert">This link is invalid, expired, already used, or could not be confirmed. Request a new link or contact your administrator.</p>}
    {state === "confirmed" && <p role="status">Email change confirmed. Sign in again to continue.</p>}
    {state === "password" && <form method="post" action="/auth/invite-password" onSubmit={setPassword}>
      <p>Choose a password for your invited account.</p>
      <label>New password<input name="password" type="password" minLength={15} maxLength={128} autoComplete="new-password" required /></label>
      <label>Confirm password<input name="confirm" type="password" minLength={15} maxLength={128} autoComplete="new-password" required /></label>
      {message && <p role="alert">{message}</p>}
      <button className="btn" disabled={busy}>{busy ? "Please wait…" : "Set password"}</button>
    </form>}
    <p><a href="/login">Back to login</a></p>
  </section></main></>;
}
