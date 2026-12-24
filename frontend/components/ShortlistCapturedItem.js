"use client";

import { assessmentProvenance } from "./assessmentProvenance";
import { InterviewRecordView } from "./InterviewResults";
import { PsychometricResult } from "./PsychometricResults";

const score = value => value === null ? "Not available" : `${value} / 100`;

// The review preview and released version both use these server-provided
// values; this component never fetches changing candidate records.
export function ShortlistCapturedItem({ item }) {
  const assessment = item.assessment;
  return <section><h5>{item.kind.toUpperCase()}: {item.label}{item.kind === "hunt" ? " (unverified profile title)" : ""}</h5><p>Recruiter note: {item.note || "None"}</p>
    {!assessment ? <p>No captured assessment. Scores and evidence are unavailable.</p> : <>
      <p>Captured framework revision {assessment.competency_revision}; assessment {assessment.assessment_id}.</p>
      <p><strong>{assessmentProvenance(assessment.model_id)}</strong></p>
      <p>Original AI overall: {score(assessment.overall_score)}; coverage: {assessment.coverage}%.</p><p>Recruiter-adjusted overall: {score(assessment.adjusted_overall_score)}; coverage: {assessment.adjusted_coverage}%.</p>
      {assessment.assessment_result.competencies.map(c => { const f = assessment.framework.competencies.find(x => x.name === c.competency_name), override = assessment.overrides.find(x => x.competency_name === c.competency_name); return <section key={c.competency_name}><h6>{c.competency_name} ({f.weight}% captured weight)</h6><p>{f.description}</p><p>Original AI score: {score(c.score)}. Recruiter-adjusted score: {score(override ? override.score : c.score)}{override ? " (manual override)" : " (no manual override)"}.</p>{override && (Object.hasOwn(override,"reason") ? <p>Override reason: {override.reason}; recorded by recruiter {override.actor_id} at {new Date(override.created_at).toLocaleString()} (audit event {override.event_id}).</p> : <p>Override reason and attribution were not captured in this release (audit event {override.event_id}).</p>)}<p>Rationale: {c.rationale}</p><strong>Supporting evidence</strong>{c.evidence.length ? <ul>{c.evidence.map((e, index) => <li key={index}>{e.source === "cv" ? "Submitted CV" : e.source === "screening" ? `Screening answer ${e.question_id}` : "Recruiter-submitted evidence (unverified)"}: “{e.quote}”</li>)}</ul> : <p>No supporting evidence.</p>}<strong>Missing information</strong>{c.missing_evidence.length ? <ul>{c.missing_evidence.map((value, index) => <li key={index}>{value}</li>)}</ul> : <p>None reported.</p>}</section>; })}</>}
    <h5>Human interview records</h5>
    {!Object.hasOwn(item, "interviews") ? <p>Interview records were not captured.</p> : item.interviews.length === 0 ? <p>No interview records captured.</p> : item.interviews.map(record => <InterviewRecordView key={record.id} record={record} />)}
    <h5>Psychometric results</h5>
    {Array.isArray(item.psychometric) && item.psychometric.length > 0 && <p>Only current completed assessments are captured; earlier response versions are not included.</p>}
    {!Object.hasOwn(item, "psychometric") ? <p>Psychometric results were not captured.</p> : item.psychometric.length === 0 ? <p>No current completed psychometric results captured; earlier response versions are not included.</p> : item.psychometric.map(a => <section key={a.assignment_id}>
      <p>Assignment {a.assignment_id}; {a.template_kind}; template {a.template_id}, version {a.template_version}; response version {a.response_version}; submitted {new Date(a.submitted_at).toLocaleString()}.</p>
      <PsychometricResult result={a.result} />
    </section>)}
  </section>;
}
