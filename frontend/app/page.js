import { Brand, ExampleBrief } from "../components/Brand";

export default function Home() {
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
      </main>
    </>
  );
}
