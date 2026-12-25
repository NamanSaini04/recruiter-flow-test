"use client";

import { useEffect, useState, useRef } from "react";

import {
  getPublicRequisition,
  submitCandidateApplication,
} from "../../components/api";
import styles from "./apply.module.css";

const MAX_CV_BYTES = 5 * 1024 * 1024;

export default function ApplyPage() {
  const [token, setToken] = useState(null);
  const [job, setJob] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [submitError, setSubmitError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [hasChanges, setHasChanges] = useState(false);
  const [answerProgress, setAnswerProgress] = useState({});

  const inFlight = useRef(false);
  const confirmationHeading = useRef(null);
  const submissionError = useRef(null);

  useEffect(() => {
    if (submitted) confirmationHeading.current?.focus();
  }, [submitted]);

  useEffect(() => {
    if (submitError) submissionError.current?.focus();
  }, [submitError]);

  useEffect(() => {
    if (!hasChanges || submitted) return;
    const warnBeforeLeaving = (event) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warnBeforeLeaving);
    return () => window.removeEventListener("beforeunload", warnBeforeLeaving);
  }, [hasChanges, submitted]);

  useEffect(() => {
    let active = true;

    const applicationToken = new URLSearchParams(
      window.location.search
    ).get("token");

    setToken(applicationToken);

    getPublicRequisition(applicationToken)
      .then((result) => {
        if (active) setJob(result);
      })
      .catch(() => {
        if (active) {
          setError("This application link is unavailable.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  async function handleSubmit(event) {
    event.preventDefault();

    if (inFlight.current || !job || !token) return;

    setSubmitError("");

    const form = event.currentTarget;
    const values = new FormData(form);

    const name = String(
      values.get("candidate_name") || ""
    ).trim();

    const email = String(
      values.get("candidate_email") || ""
    ).trim();

    const cv = values.get("cv");

    const answers = job.questions.map((item) => ({
      question_id: item.question_id,
      answer: String(
        values.get(`answer_${item.question_id}`) || ""
      ).trim(),
    }));

    if (!name || !email) {
      setSubmitError("Enter your name and email address.");
      return;
    }

    if (
      !(cv instanceof File) ||
      cv.size === 0 ||
      cv.type !== "application/pdf" ||
      !cv.name.toLowerCase().endsWith(".pdf")
    ) {
      setSubmitError("Upload a valid PDF CV.");
      return;
    }

    if (cv.size > MAX_CV_BYTES) {
      setSubmitError("Your CV must not exceed 5 MB.");
      return;
    }

    if (answers.some((item) => !item.answer)) {
      setSubmitError("Answer every screening question.");
      return;
    }

    if (values.get("privacy_acknowledged") !== "true") {
      setSubmitError("Please acknowledge the data notice.");
      return;
    }

    const payload = new FormData();

    payload.append("candidate_name", name);
    payload.append("candidate_email", email);
    payload.append("cv", cv);
    payload.append("answers", JSON.stringify(answers));
    payload.append("privacy_acknowledged", "true");

    inFlight.current = true;
    setSubmitting(true);

    try {
      await submitCandidateApplication(token, payload);

      form.reset();
      setHasChanges(false);
      setSubmitted(true);
    } catch (err) {
      if (err.status === 404) {
        setSubmitError(
          "This application link is no longer available."
        );
      } else {
        setSubmitError(
          "Application receipt could not be confirmed. " +
          "Please check your details and try again."
        );
      }
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  return (
    <main className={styles.page}>
      <div className={styles.content}>
      {loading && <p role="status">Loading application...</p>}

      {error && (
        <section>
          <h1>Application unavailable</h1>
          <p role="alert">{error}</p>
        </section>
      )}

      {submitted && (
        <section role="status">
          <h1 ref={confirmationHeading} tabIndex={-1}>Application received</h1>
          <p>Thank you for your application.</p>
          <p>
            If you previously applied using the same email
            address, your existing application remains unchanged.
          </p>
        </section>
      )}

      {job && !submitted && (
        <>
          <h1>{job.title}</h1>
          <p>{job.location}</p>

          {job.department && (
            <p>Department: {job.department}</p>
          )}

          {job.employment_type && (
            <p>{job.employment_type}</p>
          )}

          {job.job_description && (
            <>
              <h2>Job description</h2>
              <p style={{ whiteSpace: "pre-wrap" }}>
                {job.job_description}
              </p>
            </>
          )}

          <hr />

          <form onSubmit={handleSubmit} onChange={() => setHasChanges(true)}>
            <h2>Before you begin</h2>
            <p>All fields are required. You will need a PDF CV and an answer to each screening question.</p>
            <p>This form does not save drafts. Submit your application before leaving this page.</p>
            <fieldset
              disabled={submitting}
              style={{ border: 0, padding: 0 }}
            >
              <h2>Candidate details</h2>

              <label htmlFor="candidate_name">
                Full name
              </label>

              <input
                id="candidate_name"
                name="candidate_name"
                type="text"
                maxLength={160}
                autoComplete="name"
                required
              />

              <label htmlFor="candidate_email">
                Email address
              </label>

              <input
                id="candidate_email"
                name="candidate_email"
                type="email"
                maxLength={320}
                autoComplete="email"
                required
              />

              <h2>Upload your CV</h2>

              <label htmlFor="cv">CV (PDF only)</label>

              <input
                id="cv"
                name="cv"
                type="file"
                accept=".pdf,application/pdf"
                aria-describedby="cv-size-help"
                required
              />

              <p id="cv-size-help">Maximum file size: 5 MB.</p>

              <h2>Screening questionnaire</h2>
              <p role="status">
                {Object.values(answerProgress).filter((answer) => answer.filled).length} of {job.questions.length} {job.questions.length === 1 ? "question" : "questions"} answered.
              </p>

              {job.questions.map((item, index) => (
                <div
                  key={item.question_id}
                  style={{ marginBottom: 24 }}
                >
                  <label
                    htmlFor={`answer_${item.question_id}`}
                  >
                    {index + 1}. {item.question}
                  </label>

                  <textarea
                    id={`answer_${item.question_id}`}
                    name={`answer_${item.question_id}`}
                    rows={5}
                    maxLength={3000}
                    aria-describedby={`answer_help_${item.question_id}`}
                    onChange={(event) => {
                      const value = event.target.value;
                      setAnswerProgress((current) => ({
                        ...current,
                        [item.question_id]: { length: value.length, filled: Boolean(value.trim()) },
                      }));
                    }}
                    required
                  />
                  <p id={`answer_help_${item.question_id}`}>
                    {answerProgress[item.question_id]?.length || 0} / 3000 characters
                  </p>
                </div>
              ))}

                           <h2>Application data notice</h2>

              <label
                style={{
                  display: "flex",
                  alignItems: "flex-start",
                  gap: "12px",
                  marginBottom: "24px",
                }}
              >
                <input
                  type="checkbox"
                  name="privacy_acknowledged"
                  value="true"
                  required
                  style={{
                    width: "18px",
                    height: "18px",
                    flexShrink: 0,
                    margin: "4px 0 0 0",
                    padding: 0,
                    cursor: "pointer",
                  }}
                />

                <span>
                  I acknowledge that my name, email address,
                  CV and screening answers will be shared
                  with the recruiter for application review.
                  I will not include sensitive personal
                  information unrelated to the role.
                </span>
              </label>

              {submitError && (
                <p ref={submissionError} role="alert" tabIndex={-1}>{submitError}</p>
              )}

              <button type="submit" disabled={submitting}>
                {submitting
                  ? "Submitting application..."
                  : "Submit application"}
              </button>
            </fieldset>
          </form>
        </>
      )}
      </div>
    </main>
  );
}
