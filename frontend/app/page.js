import { Brand, ExampleBrief } from "../components/Brand";

export default function Home() {
  const managerAvailable = process.env.NEXT_PUBLIC_INVITE_ONLY !== "true" && process.env.NEXT_PUBLIC_MANAGER_DEV_ENABLED === "true";
  const interviewerAvailable = process.env.NEXT_PUBLIC_INVITE_ONLY !== "true" && process.env.NEXT_PUBLIC_MODULE9_INTERVIEWER_DEV_ENABLED === "true";
  return (
    <>
      <Brand>
        <a className="nav-login" href="/login">
          Log in <span aria-hidden="true">↗</span>
        </a>
      </Brand>
      <main className="frame">
        <section className="hero">
          <div className="hero-copy">
            <span className="overline accent">Recruiter workspace</span>
            <h1>
              Give every role
              <br />a <em>starting point.</em>
            </h1>
            <p>
              Keep client briefs in one place. Capture a role while the details
              are fresh, then pick up your draft when you return.
            </p>
            <div className="actions">
              <a className="btn" href="/signup">
                Sign up <span aria-hidden="true">→</span>
              </a>
              <a className="text-link" href="/login">
                Log in
              </a>
            </div>
            <small>Staging access is by invitation.</small>
          </div>
          <ExampleBrief />
        </section>
        <section className="journey" aria-label="How the workspace works">
          <div>
            <span className="step-no">01</span>
            <div>
              <h2>Add a client</h2>
              <p>Give each hiring client a place for its roles.</p>
            </div>
          </div>
          <div>
            <span className="step-no">02</span>
            <div>
              <h2>Save a draft</h2>
              <p>Record the role title and location.</p>
            </div>
          </div>
          <div>
            <span className="step-no">03</span>
            <div>
              <h2>Come back to it</h2>
              <p>Log in again to find your saved brief.</p>
            </div>
          </div>
        </section>
        <section className="role-paths" aria-labelledby="role-paths-title">
          <h2 id="role-paths-title">Choose your path</h2>
          <p>Each workspace has its own access. What you can see depends on your role and permissions.</p>
          <div className="role-paths-grid">
            <article><h3>Recruiters</h3><p>Manage clients and requisitions.</p><a href="/login">Recruiter log in</a></article>
            <article><h3>Candidates</h3><p>Open the job or assessment link provided by your recruiter.</p></article>
            <article><h3>Interviewers</h3><p>Use the workspace for your assigned interviews.</p>{interviewerAvailable ? <a href="/interviewer">Interviewer workspace</a> : <p>Currently unavailable.</p>}</article>
            <article><h3>Hiring managers</h3><p>Review only the shortlist versions shared with you.</p>{managerAvailable ? <a href="/manager">Hiring manager workspace</a> : <p>Currently unavailable.</p>}</article>
          </div>
        </section>
      </main>
    </>
  );
}
