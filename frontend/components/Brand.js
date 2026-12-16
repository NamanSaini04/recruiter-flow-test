export function Brand({ children }) {
  return (
    <header className="mast">
      <div className="mast-inner">
        <a className="brand" href="/" aria-label="AI by AI home">
          <span className="brand-mark" aria-hidden="true">
            <i />
            <i />
            <i />
          </span>
          AI by AI
        </a>
        <span className="brand-product">Talent Platform</span>
        <nav aria-label="Account">{children}</nav>
      </div>
    </header>
  );
}

export function ExampleBrief() {
  return (
    <figure
      className="brief-stage"
      aria-label="Example job brief for Juniper Lantern Studio"
    >
      <div className="stage-label">
        <span className="tiny-line" /> Example brief
      </div>
      <div className="folder" aria-hidden="true">
        <i />
      </div>
      <div className="brief-paper">
        <div className="paper-top">
          <span className="overline">Job requisition</span>
          <span className="draft">
            <i /> Draft
          </span>
        </div>
        <h2>
          Events
          <br />
          Coordinator
        </h2>
        <dl>
          <div>
            <dt>Client</dt>
            <dd>Juniper Lantern Studio</dd>
          </div>
          <div>
            <dt>Location</dt>
            <dd>Dubai</dd>
          </div>
        </dl>
      </div>
    </figure>
  );
}
