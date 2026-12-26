"use client";

import { useState, useRef } from "react";
import { ApplicationLinkControls } from "./ApplicationLinkControls";
import { CandidateApplicantList } from "./CandidateApplicantList";
import { HuntWorkspace } from "./HuntWorkspace";
import { CandidateComparison } from "./CandidateComparison";
import { ShortlistPanel } from "./ShortlistPanel";
import { ManagerOffboarding } from "./ManagerOffboarding";
import { JourneySection, RecruitmentJourneyNav } from "./RecruitmentJourneyNav";
import { BulkAssessmentPanel } from "./BulkAssessmentPanel";
import { PsychometricPanel } from "./PsychometricPanel";
import { InterviewPanel } from "./InterviewPanel";
import {
  request,
  prepareScreeningQuestionnaire,
  generateScreeningQuestionnaire,
  saveScreeningQuestionnaire,
  approveScreeningQuestionnaire,
  activateRequisition,
} from "./api";

function validRevision(value) {
  return (
    Number.isInteger(value) &&
    value >= 0 &&
    value <= 2147483647
  );
}

function revisionSnapshot(job) {
  return JSON.stringify([
    job.id,
    job.client_id,
    job.status,
    job.competency_revision,
    job.screening_revision,
    job.competency_approved_at,
    job.competency_approved_by,
  ]);
}

export function ScreeningQuestionnaireEditor({
  job,
  token,
  approved,
  disabled,
  onBusyChange,
  onSaved,
  onAuthError,
}) {
  const [draft, setDraft] = useState(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const [shortlistSelection, setShortlistSelection] = useState({ scope: "", items: [], message: "" });
  const [shortlistAccessEpoch, setShortlistAccessEpoch] = useState({ version: 0, reason: "" });

  const shortlistScope = `${job.client_id}:${job.id}:${token}`;
  const visibleShortlistSelection = shortlistSelection.scope === shortlistScope ? shortlistSelection.items : [];
  function selectForShortlist(candidates) {
    setShortlistSelection(previous => {
      const items = previous.scope === shortlistScope ? [...previous.items] : [];
      let full = false;
      for (const candidate of candidates) {
        if (items.some(item => item.kind === candidate.kind && item.id === candidate.id)) continue;
        if (items.length < 25) items.push(candidate); else full = true;
      }
      return { scope: shortlistScope, items, message: full ? "The shortlist selection limit is 25 candidates; some were not selected." : "" };
    });
  }
  function clearShortlistAccess(reason = "denied") {
    setShortlistSelection({ scope: shortlistScope, items: [], message: "" });
    setShortlistAccessEpoch(value => ({ version: value.version + 1, reason }));
  }

  const inFlight = useRef(false);

  const competencies =
    job.competency_framework?.competencies ?? [];

  const names = competencies.map(
    (item) => item.name
  );

  const savedQuestions =
    job.screening_questionnaire?.questions ?? [];

  const questions =
    draft?.questions ?? savedQuestions;

  const currentSnapshot = revisionSnapshot(job);

  const staleDraft =
    draft !== null &&
    draft.base !== currentSnapshot;

  const storedStale =
    job.screening_questionnaire != null &&
    (
      !approved ||
      job.screening_competency_revision !==
        job.competency_revision
    );

  const needsReview =
    storedStale && draft === null;

  const usable =
    approved &&
    job.status === "Draft" &&
    validRevision(job.competency_revision) &&
    validRevision(job.screening_revision) &&
    names.length > 0 &&
    Boolean(token);

  const locked =
    disabled ||
    !usable ||
    conflict ||
    staleDraft;

  function changeQuestions(rows) {
    setDraft({
      base: draft?.base ?? currentSnapshot,
      questions: rows,
    });

    setNotice("");
    setError("");
  }

  function updateQuestion(index, field, value) {
    changeQuestions(
      questions.map((item, i) =>
        i === index
          ? { ...item, [field]: value }
          : item
      )
    );
  }

  function addQuestion() {
    if (questions.length >= 20) return;

    changeQuestions([
      ...questions,
      {
        competency_name: "",
        question: "",
        evaluation_guidance: "",
      },
    ]);
  }

  function removeQuestion(index) {
    changeQuestions(
      questions.filter((_, i) => i !== index)
    );
  }

  function reviewExisting() {
    if (locked) return;

    changeQuestions(
      savedQuestions.map((item) => ({
        ...item,
      }))
    );

    setNotice(
      "Review every question against the current competencies before saving."
    );
  }

  function validateQuestions() {
    const prepared = prepareScreeningQuestionnaire({
      questions,
    });

    const questionNames = new Set(
      prepared.questions.map(
        (item) => item.competency_name
      )
    );

    for (const name of questionNames) {
      if (!names.includes(name)) {
        throw new Error(
          "A question references an unavailable competency."
        );
      }
    }

    for (const name of names) {
      if (!questionNames.has(name)) {
        throw new Error(
          "Add at least one question for " +
            name +
            "."
        );
      }
    }

    return prepared;
  }

  let validationError = "";

  if (questions.length > 0) {
    try {
      validateQuestions();
    } catch (err) {
      validationError = err.message;
    }
  }

  async function run(action) {
    if (disabled || inFlight.current) return;

    inFlight.current = true;
    onBusyChange(true);

    setError("");
    setNotice("");

    try {
      await action();
    } catch (err) {
      if (err.status === 401) {
        onAuthError(err);
        return;
      }

      if (err.status === 409) {
        setConflict(true);
      }

      setError(
        err.message ||
          "The screening request failed."
      );
    } finally {
      inFlight.current = false;
      onBusyChange(false);
    }
  }

  async function generate() {
    if (locked) return;

    if (
      questions.length > 0 &&
      !window.confirm(
        "Replace the questions in this editor with newly generated questions? Saved questions will remain unchanged until you save."
      )
    ) {
      return;
    }

    const base = currentSnapshot;

    await run(async () => {
      const result =
        await generateScreeningQuestionnaire(
          job.client_id,
          job.id,
          job.competency_revision,
          token
        );

      setDraft({
        base,
        questions:
          result.questionnaire.questions,
      });

      setNotice(
        "Questions generated. Review and edit them before saving."
      );
    });
  }

  async function save() {
    if (
      locked ||
      needsReview ||
      draft === null
    ) {
      return;
    }

    let prepared;

    try {
      prepared = validateQuestions();
    } catch (err) {
      setError(err.message);
      return;
    }

    await run(async () => {
      const item =
        await saveScreeningQuestionnaire(
          job.client_id,
          job.id,
          job.competency_revision,
          job.screening_revision,
          prepared,
          token
        );

      onSaved(item);

      setDraft(null);
      setConflict(false);

      setNotice(
        "Screening questionnaire saved successfully."
      );
    });
  }

  const screeningApproved =
    approved &&
    job.screening_questionnaire != null &&
    validRevision(job.screening_revision) &&
    job.screening_revision > 0 &&
    job.screening_competency_revision ===
      job.competency_revision &&
    typeof job.owner_id === "string" &&
    job.owner_id.length > 0 &&
    job.screening_approved_by === job.owner_id &&
    typeof job.screening_approved_at === "string" &&
    Number.isFinite(
      Date.parse(job.screening_approved_at)
    );

  const canTransition =
    !locked &&
    !needsReview &&
    draft === null &&
    savedQuestions.length > 0 &&
    !validationError;

  async function transition(activate) {
    if (
      !canTransition ||
      (activate && !screeningApproved) ||
      (!activate && screeningApproved)
    ) {
      return;
    }

    const confirmed = window.confirm(
      activate
        ? "Activate this requisition? The approved framework and screening questionnaire will become read-only."
        : "Approve the saved screening questionnaire?"
    );

    if (!confirmed) return;

    await run(async () => {
      const action = activate
        ? activateRequisition
        : approveScreeningQuestionnaire;

      const item = await action(
        job.client_id,
        job.id,
        job.competency_revision,
        job.screening_revision,
        token
      );

      onSaved(item);

      setDraft(null);
      setConflict(false);

      setNotice(
        activate
          ? "Requisition activated successfully."
          : "Screening questionnaire approved successfully."
      );
    });
  }


  async function reload() {
    if (
      draft !== null &&
      !window.confirm(
        "Discard unsaved screening changes and reload the saved questionnaire?"
      )
    ) {
      return;
    }

    await run(async () => {
      const latest = await request(
        "/clients/" +
          encodeURIComponent(job.client_id) +
          "/jobs",
        { token }
      );

      if (!Array.isArray(latest)) {
        throw new Error(
          "Invalid requisition response."
        );
      }

      const item = latest.find(
        (record) =>
          record.id === job.id &&
          record.client_id === job.client_id
      );

      if (!item) {
        throw new Error(
          "Requisition unavailable. Refresh the workspace."
        );
      }

      onSaved(item);

      setDraft(null);
      setConflict(false);

      setNotice(
        "Saved questionnaire reloaded."
      );
    });
  }

  if (job.status === "Active") {
    return (
      <section className="competency-editor">
        <RecruitmentJourneyNav job={job} token={token} disabled={disabled} />
        <h3 tabIndex={-1} data-journey-target="screening">Screening questionnaire</h3>

        <p>
          <strong>Requisition activated</strong>
        </p>

        <p className="muted">
          The approved screening questionnaire is read-only.
        </p>

        {screeningApproved && (
          <p>
            Approved —{" "}
            {new Date(
              job.screening_approved_at
            ).toLocaleString()}
          </p>
        )}

        {savedQuestions.map((item, index) => (
          <fieldset
            className="competency-row"
            key={index}
          >
            <legend>Question {index + 1}</legend>

            <p>
              <strong>{item.competency_name}</strong>
            </p>

            <p>{item.question}</p>

            <p>
              <strong>
                Evaluation guidance (recruiter only)
              </strong>
            </p>

            <p>{item.evaluation_guidance}</p>
          </fieldset>
        ))}
        <ApplicationLinkControls
  job={job}
  token={token}
  disabled={disabled}
  onAuthError={onAuthError}
/>
        <JourneySection target="apply" disabled={disabled}><CandidateApplicantList
  key={`apply:${job.id}`}
  job={job}
  token={token}
  disabled={disabled}
  onAuthError={onAuthError}
  onSelectForShortlist={selectForShortlist}
  onShortlistAccessDenied={clearShortlistAccess}
  accessEpoch={shortlistAccessEpoch}
/></JourneySection>
        <JourneySection target="hunt" disabled={disabled}><HuntWorkspace key={`hunt:${job.id}`} job={job} token={token} disabled={disabled} onAuthError={onAuthError} onSelectForShortlist={selectForShortlist} onShortlistAccessDenied={clearShortlistAccess} accessEpoch={shortlistAccessEpoch} /></JourneySection>
        <JourneySection target="assessment" disabled={disabled}><section aria-label="Assessment review guidance"><h4>Assessment review</h4><p>Load an applicant or saved HUNT profile above, then load its saved assessment and review the evidence, missing information and human adjustments. Candidate AI generation is currently unavailable. No assessment is created by navigating here.</p></section></JourneySection>
        <JourneySection target="comparison" disabled={disabled}><CandidateComparison key={`comparison:${job.id}`} job={job} token={token} disabled={disabled} onAuthError={onAuthError} onSelectForShortlist={selectForShortlist} shortlistSelected={visibleShortlistSelection} onShortlistAccessDenied={clearShortlistAccess} accessEpoch={shortlistAccessEpoch} /></JourneySection>
        <JourneySection target="interviews" disabled={disabled}><InterviewPanel key={`interview:${job.id}`} job={job} token={token} disabled={disabled} onAuthError={onAuthError} onAccessDenied={clearShortlistAccess} accessEpoch={shortlistAccessEpoch} /></JourneySection>
        <PsychometricPanel key={`psychometric:${job.id}`} job={job} token={token} disabled={disabled} onAuthError={onAuthError} onAccessDenied={clearShortlistAccess} accessEpoch={shortlistAccessEpoch} />
        <BulkAssessmentPanel key={`bulk:${job.id}`} job={job} token={token} disabled={disabled} onAuthError={onAuthError} onAccessDenied={clearShortlistAccess} accessEpoch={shortlistAccessEpoch} />
        <JourneySection target="shortlist" disabled={disabled}><ShortlistPanel key={`shortlist:${job.id}`} job={job} token={token} disabled={disabled} onAuthError={onAuthError} selected={visibleShortlistSelection} selectionMessage={shortlistSelection.scope === shortlistScope ? shortlistSelection.message : ""} accessEpoch={shortlistAccessEpoch} onAccessDenied={clearShortlistAccess} onRemoveSelected={(kind, id) => setShortlistSelection(previous => previous.scope === shortlistScope ? { ...previous, items: previous.items.filter(item => item.kind !== kind || item.id !== id), message: "" } : previous)} onClearSelected={() => setShortlistSelection({ scope: shortlistScope, items: [], message: "" })} /></JourneySection>
        <ManagerOffboarding key={`manager-offboarding:${job.id}`} job={job} token={token} disabled={disabled} onAuthError={onAuthError} />
      </section>
    );
  }


  return (
    <section className="competency-editor">
      <h3>Screening questionnaire</h3>

      {!approved && (
        <p>
          Approve the competency framework
          before preparing screening questions.
        </p>
      )}

      {job.screening_questionnaire === null ||
      job.screening_questionnaire === undefined ? (
        <p>No saved questionnaire yet.</p>
      ) : (
        <p>
          <strong>
            {storedStale
              ? "Review required"
              : "Questionnaire saved"}
          </strong>
        </p>
      )}

      {storedStale && (
        <p role="status">
          The saved questionnaire must be
          reviewed against the current
          competency framework.
        </p>
      )}

      {(conflict || staleDraft) && (
        <p role="alert">
          The requisition has changed.
          Reload the saved questionnaire
          before continuing.
        </p>
      )}

      {draft !== null && (
        <p>
          <strong>Unsaved changes</strong>
        </p>
      )}

      <button
        type="button"
        className="btn"
        disabled={locked}
        onClick={generate}
      >
        Generate AI screening questions
      </button>

      {needsReview && (
        <button
          type="button"
          className="link-button"
          disabled={locked}
          onClick={reviewExisting}
        >
          Review existing questionnaire
        </button>
      )}

      {questions.map((item, index) => (
        <fieldset
          key={index}
          className="competency-row"
          disabled={locked || needsReview}
        >
          <legend>
            Question {index + 1}
          </legend>

          <label>
            Competency

            <select
              value={item.competency_name}
              onChange={(event) =>
                updateQuestion(
                  index,
                  "competency_name",
                  event.target.value
                )
              }
            >
              <option value="">
                Select competency
              </option>

              {item.competency_name &&
                !names.includes(
                  item.competency_name
                ) && (
                  <option
                    value={item.competency_name}
                    disabled
                  >
                    {item.competency_name}
                    {" (previous competency)"}
                  </option>
                )}

              {names.map((name) => (
                <option
                  key={name}
                  value={name}
                >
                  {name}
                </option>
              ))}
            </select>
          </label>

          <label>
            Screening question

            <textarea
              rows={3}
              maxLength={500}
              value={item.question}
              onChange={(event) =>
                updateQuestion(
                  index,
                  "question",
                  event.target.value
                )
              }
            />
          </label>

          <label>
            Evaluation guidance
            (recruiter only)

            <textarea
              rows={4}
              maxLength={1000}
              value={
                item.evaluation_guidance
              }
              onChange={(event) =>
                updateQuestion(
                  index,
                  "evaluation_guidance",
                  event.target.value
                )
              }
            />
          </label>

          <button
            type="button"
            className="link-button"
            onClick={() =>
              removeQuestion(index)
            }
          >
            Remove question
          </button>
        </fieldset>
      ))}

      <button
        type="button"
        className="link-button"
        disabled={
          locked ||
          needsReview ||
          questions.length >= 20
        }
        onClick={addQuestion}
      >
        + Add screening question
      </button>

      <p>
        Questions: {questions.length}/20
      </p>

      {validationError && (
        <p role="alert">
          {validationError}
        </p>
      )}

      <button
        type="button"
        className="btn"
        disabled={
          locked ||
          needsReview ||
          draft === null ||
          questions.length === 0 ||
          Boolean(validationError)
        }
        onClick={save}
      >
        Save screening questionnaire
      </button>

      <button
        type="button"
        className="link-button"
        disabled={disabled || !token}
        onClick={reload}
      >
        Reload saved questionnaire
      </button>

      {job.screening_questionnaire && (
        <div className="competency-approval">
          <h4>Screening approval</h4>

          {screeningApproved ? (
            <p>
              <strong>Approved</strong>
              {" — "}
              {new Date(
                job.screening_approved_at
              ).toLocaleString()}
            </p>
          ) : (
            <p>
              <strong>Approval required</strong>
            </p>
          )}

          {draft !== null && (
            <p className="muted">
              Save or discard your changes before proceeding.
            </p>
          )}

          {!screeningApproved && (
            <button
              type="button"
              className="btn"
              disabled={!canTransition}
              onClick={() => transition(false)}
            >
              Approve screening questionnaire
            </button>
          )}

          <button
            type="button"
            className="btn"
            disabled={
              !canTransition || !screeningApproved
            }
            onClick={() => transition(true)}
          >
            Activate requisition
          </button>
        </div>
      )}


      {notice && (
        <p role="status">{notice}</p>
      )}

      {error && (
        <p role="alert">{error}</p>
      )}
    </section>
  );
}
