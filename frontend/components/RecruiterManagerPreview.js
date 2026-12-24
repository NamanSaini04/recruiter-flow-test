"use client";

import { useState } from "react";
import { ShortlistCapturedItem } from "./ShortlistCapturedItem";

// This is a recruiter-only presentation of the already loaded immutable
// snapshot. It has no identity, sharing, network or decision-making actions.
export function RecruiterManagerPreview({ snapshot, disabled }) {
  const [open, setOpen] = useState(false);
  return <section aria-label="Recruiter-only hiring manager preview" style={{ marginTop: 24 }}>
    <h4>Hiring manager workspace preview</h4>
    <p>Recruiter-only prototype. This preview does not grant manager access or send invitations. A separate fictional manager workspace requires explicit isolated-development enablement; external sharing is not configured. This preview may contain sensitive recruiter notes and assessment information. Sharing and redaction requirements remain to be defined.</p>
    {!snapshot ? <p>Select a released shortlist version to preview.</p> : <>
      <button type="button" disabled={disabled} onClick={() => setOpen(value => !value)}>{open ? "Close recruiter-only preview" : "Open recruiter-only preview"}</button>
      {open && <div aria-label="Previewed released version">
        <p>Released shortlist version {snapshot.version}; release {snapshot.release_id}; draft revision {snapshot.draft_revision}.</p>
        <p>Released {new Date(snapshot.released_at).toLocaleString()} by recruiter {snapshot.released_by}.</p>
        <p>Shortlist notes: {snapshot.note || "None"}</p>
        <p>Assessment results are advisory. Human recruiters make all decisions.</p>
        {snapshot.items.map(item => <ShortlistCapturedItem key={`${item.kind}:${item.id}`} item={item} />)}
      </div>}
    </>}
  </section>;
}
