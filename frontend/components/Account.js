"use client";
import { useEffect, useState } from "react";
import { Brand } from "./Brand";
import { invitedStaging, request, clearRecruiterSession } from "./api";

const setupKey = "recruiter-invite-setup";

function readInvite(value) {
  try {
    const link = new URL(value);
    if (
      link.origin !== window.location.origin ||
      !["/invitation", "/signup"].includes(link.pathname)
    )
      return "";
    const fragment = new URLSearchParams(link.hash.slice(1));
    if ([...fragment.keys()].length !== 1 || fragment.getAll("invite").length !== 1)
      return "";
    const proof = fragment.get("invite") || "";
    return /^[a-zA-Z0-9_-]{24,256}$/.test(proof) ? proof : "";
  } catch {
    return "";
  }
}

export default function Account({ signup = false }) {
  const [ready, setReady] = useState(false);
  const [legacy, setLegacy] = useState(false);
  const [proof, setProof] = useState("");
  const [setup, setSetup] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [sent, setSent] = useState(false);
  const [requestingAccess, setRequestingAccess] = useState(false);
  const [requestSent, setRequestSent] = useState(false);
  const inviteSignup = signup && invitedStaging && !legacy;
  useEffect(() => {
    const url = new URL(window.location.href);
    function receiveInvitation() {
      const current = new URL(window.location.href);
      if (!current.hash) return;
      const incoming = readInvite(current.href);
      history.replaceState(null, "", current.pathname + current.search);
      sessionStorage.removeItem(setupKey);
      setSetup(null);
      setRequestingAccess(false);
      setRequestSent(false);
      setProof(incoming);
      setMessage(incoming ? "" : "This invitation link is invalid or incomplete. Ask your staging coordinator for a new link.");
    }
    if (signup) window.addEventListener("hashchange", receiveInvitation);
    setLegacy(url.searchParams.get("access") === "passcode");
    if (signup && url.hash) {
      receiveInvitation();
    } else if (signup) {
      try {
        setSetup(JSON.parse(sessionStorage.getItem(setupKey)));
      } catch {
        sessionStorage.removeItem(setupKey);
      }
    } else if (url.searchParams.get("logout") === "unconfirmed") {
      const cleared = clearRecruiterSession(sessionStorage);
      setMessage(
        cleared
          ? "Signed out in this tab, but server or staging logout could not be confirmed. Other copies of this session may still have access."
          : "Logout could not be fully confirmed, including clearing browser credentials. Close tabs using this session and contact your administrator."
      );
    } else if (url.searchParams.has("expired")) {
      sessionStorage.removeItem("session");
      setMessage("Your session ended. Log in again to continue.");
    } else if (sessionStorage.getItem("session")) {
      window.location.replace("/workspace");
      return;
    }
    setReady(true);
    return () => { if (signup) window.removeEventListener("hashchange", receiveInvitation); };
  }, [signup]);

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    const fields = new FormData(event.currentTarget);
    const password = fields.get("password");
    const email = String(fields.get("email") || "").trim();
    setBusy(true);
    setMessage("");
    try {
      if (inviteSignup) {
        let account = setup;
        if (!account) {
          const tokenHash =
            proof || readInvite(String(fields.get("invitation") || "").trim());
          if (!tokenHash)
            throw new Error(
              "Paste the full staging invitation link you received.",
            );
          account = await request("/invitation/accept", {
            body: { token_hash: tokenHash },
          });
          sessionStorage.setItem(setupKey, JSON.stringify(account));
          setSetup(account);
          setProof("");
        }
        await request("/invitation/password", {
          token: account.setup_token,
          body: { password },
        });
        sessionStorage.removeItem(setupKey);
        setSetup(null);
        // Password setup has succeeded even if the following login is interrupted.
        try {
          const result = await request("/invitation/login", {
            body: { email: account.email, password },
          });
          sessionStorage.setItem("session", result.access_token);
          window.location.replace("/workspace");
        } catch {
          window.location.replace("/login?created=1");
        }
      } else if (signup) {
        await request("/signup", { body: { email, password } });
        setSent(true);
      } else {
        const result = await request(
          invitedStaging && !legacy ? "/invitation/login" : "/session",
          { body: { email, password } },
        );
        sessionStorage.setItem("session", result.access_token);
        window.location.replace("/workspace");
      }
    } catch (error) {
      if (inviteSignup && [401, 410].includes(error.status)) {
        sessionStorage.removeItem(setupKey);
        setSetup(null);
        setProof("");
      }
      setMessage(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function submitAccessRequest(event) {
    event.preventDefault();
    if (busy) return;
    const fields = new FormData(event.currentTarget);
    setBusy(true);
    setMessage("");
    try {
      await request("/recruiter-access-requests", { body: {
        full_name: String(fields.get("full_name") || "").trim(),
        work_email: String(fields.get("work_email") || "").trim(),
        company_name: String(fields.get("company_name") || "").trim(),
        organisation_type: String(fields.get("organisation_type") || "").trim(),
      }});
      setRequestSent(true);
    } catch (error) {
      setMessage(error.message);
    } finally {
      setBusy(false);
    }
  }

  const altUrl =
    (signup ? "/login" : "/signup") + (legacy ? "?access=passcode" : "");
  return (
    <>
      <Brand>
        <a className="nav-login" href={altUrl}>
          {signup ? "Log in" : "Sign up"} <span aria-hidden="true">↗</span>
        </a>
      </Brand>
      <main className="frame account-layout">
        <div className="account-intro">
          <a className="back" href="/">
            ← Back to home
          </a>
          <span className="overline accent">Recruiter access</span>
          <h1>
            {signup ? (
              <>
                Set up your
                <br />
                <em>workspace.</em>
              </>
            ) : (
              <>
                Welcome
                <br />
                <em>back.</em>
              </>
            )}
          </h1>
          <p>
            {signup
              ? "Create a recruiter account to organise clients and save your first job brief."
              : "Open your client list and pick up the draft you last worked on."}
          </p>
          {signup && <section className="auth-next-steps" aria-label="Recruiter account steps">
            <h2>What happens next</h2>
            <ol>
              <li>{inviteSignup ? "Use your recruiter invitation and choose a password." : "Request a recruiter account with your email."}</li>
              <li>{inviteSignup ? "Sign in with your invited account." : "Follow the confirmation instructions if a message arrives, then log in."}</li>
              <li>Add a client and save a first draft in your workspace.</li>
            </ol>
            <p>Candidates should use the job link provided by their recruiter. Hiring managers and interviewers use their assigned access.</p>
          </section>}
        </div>
        <section className="panel auth-panel">
          <h2>{signup ? "Sign up" : "Log in"}</h2>
          <p className="muted">
            {signup
              ? inviteSignup
                ? proof || setup
                  ? "Your invitation is ready. Choose a password for your account."
                  : "Open your personal invitation link or request recruiter access below."
                : "Use an email address where you can confirm your account."
              : "Enter your recruiter email and password."}
          </p>
          {ready &&
            !signup &&
            new URLSearchParams(window.location.search).has("created") && (
              <p role="status">Password saved. Log in to continue.</p>
            )}
          {requestingAccess && inviteSignup && !proof && !setup ? (
            requestSent ? <p className="notice" role="status">Your request was received for review. It does not grant access or send an invitation automatically.</p> :
            <form onSubmit={submitAccessRequest}>
              <p>Your details will be reviewed by the provisioning operator to assess your request. Submitting does not create an account.</p>
              <label>Full name<input name="full_name" autoComplete="name" maxLength={160} required /></label>
              <label>Work email<input name="work_email" type="email" autoComplete="email" maxLength={320} required /></label>
              <label>Company name<input name="company_name" autoComplete="organization" maxLength={160} required /></label>
              <label>Organisation type<input name="organisation_type" maxLength={160} required /></label>
              {message && <p className="notice" role="alert">{message}</p>}
              <button className="btn" disabled={busy}>{busy ? "Sending…" : "Submit request"}</button>
            </form>
          ) : sent ? (
            <p className="notice" role="status">
              If this address can be registered, check your email for confirmation instructions, then log in. Delivery is managed by the account service.
            </p>
          ) : (
            <form onSubmit={submit}>
              {inviteSignup ? (
                !proof &&
                !setup && (
                  <label>
                    Invitation link
                    <input
                      name="invitation"
                      type="url"
                      required
                      autoComplete="off"
                      placeholder="Paste your personal invite link"
                    />
                  </label>
                )
              ) : (
                <label>
                  Email
                  <input
                    type="email"
                    name="email"
                    autoComplete="email"
                    required
                    maxLength={320}
                  />
                </label>
              )}
              <label>
                {signup ? "Create password" : "Password"}
                <input
                  type="password"
                  name="password"
                  autoComplete={signup ? "new-password" : "current-password"}
                  minLength={signup ? 15 : 1}
                  maxLength={inviteSignup ? 128 : 1024}
                  required
                  aria-describedby={signup ? "password-help" : undefined}
                />
              </label>
              {signup && (
                <small id="password-help">Use at least 15 characters.</small>
              )}
              {message && (
                <p className="notice" role="alert">
                  {message}
                </p>
              )}
              <button className="btn" disabled={!ready || busy}>
                {busy ? "Please wait…" : signup ? "Create account" : "Log in"}{" "}
                <span aria-hidden="true">→</span>
              </button>
            </form>
          )}
          {inviteSignup && !proof && !setup && <button type="button" className="passcode-link" onClick={() => { setRequestingAccess(!requestingAccess); setRequestSent(false); setMessage(""); }}>
            {requestingAccess ? "I have an invitation" : "Request recruiter access"}
          </button>}
          <div className="auth-footer">
            {signup ? "Already have an account?" : "New to the workspace?"}{" "}
            <a href={altUrl}>{signup ? "Log in" : "Sign up"}</a>
          </div>
          {!signup && <p><a href="/forgot-password">Forgot password?</a></p>}
          {invitedStaging && !legacy && (
            <a
              className="passcode-link"
              href={
                "/tester-access?destination=" + (signup ? "signup" : "login")
              }
            >
              Have a staging passcode?
            </a>
          )}
        </section>
      </main>
    </>
  );
}
