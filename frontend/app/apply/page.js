"use client";

import { useEffect, useState, useRef } from "react";

import {
  getPublicRequisition,
  submitCandidateApplication,
} from "../../components/api";
import styles from "./apply.module.css";
import { validSalaryText } from "../../components/candidateTerms";
import { normalizeLinkedIn, validContactText, validMobile } from "../../components/candidateContact";

const MAX_CV_BYTES = 10 * 1024 * 1024;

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
  const [salaryEntered, setSalaryEntered] = useState({ current: false, expected: false });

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

    const currentSalary = String(values.get("current_salary") || "").trim();
    const expectedSalary = String(values.get("expected_salary") || "").trim();
    const salaryCurrency = String(values.get("salary_currency") || "").trim();
    const salaryPeriod = String(values.get("salary_period") || "").trim();
    const noticePeriod = String(values.get("notice_period_days") || "").trim();
    const mobile = String(values.get("mobile_number") || "").trim();
    const currentLocation = String(values.get("current_location") || "").trim();
    const profile = String(values.get("linkedin_url") || "").trim();
    const workStatus = String(values.get("work_status") || "").trim();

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

    if (mobile && !validMobile(mobile)) {
      setSubmitError("Enter a valid mobile number with at least five digits.");
      return;
    }
    if ([currentLocation, workStatus].some(value => value && !validContactText(value))) {
      setSubmitError("Check your location and work status for unsupported characters.");
      return;
    }
    const normalizedProfile = profile ? normalizeLinkedIn(profile) : null;
    if (profile && !normalizedProfile) {
      setSubmitError("Enter a valid LinkedIn profile URL.");
      return;
    }

    if ([currentSalary, expectedSalary].some(value => value && !validSalaryText(value))) {
      setSubmitError("Enter each salary as an amount with up to two decimal places.");
      return;
    }
    const hasSalary = Boolean(currentSalary || expectedSalary);
    if (hasSalary && (!/^[A-Z]{3}$/.test(salaryCurrency) || !["monthly", "annual"].includes(salaryPeriod))) {
      setSubmitError("Provide a three-letter currency and salary period when entering a salary.");
      return;
    }
    if (!hasSalary && (salaryCurrency || salaryPeriod)) {
      setSubmitError("Remove the salary currency and period, or enter a salary amount.");
      return;
    }
    if (noticePeriod && (!/^\d{1,4}$/.test(noticePeriod) || Number(noticePeriod) > 3650)) {
      setSubmitError("Enter a notice period between 0 and 3650 days.");
      return;
    }

    if (
      !(cv instanceof File) ||
      cv.size === 0 ||
      !((cv.type === "application/pdf" && cv.name.toLowerCase().endsWith(".pdf")) ||
        (cv.type === "application/vnd.openxmlformats-officedocument.wordprocessingml.document" && cv.name.toLowerCase().endsWith(".docx")))
    ) {
      setSubmitError("Upload a valid PDF or DOCX CV.");
      return;
    }

    if (cv.size > MAX_CV_BYTES) {
      setSubmitError("Your CV must not exceed 10 MB.");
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
    if (mobile) payload.append("mobile_number", mobile);
    if (currentLocation) payload.append("current_location", currentLocation);
    if (normalizedProfile) payload.append("linkedin_url", normalizedProfile);
    if (workStatus) payload.append("work_status", workStatus);
    if (currentSalary) payload.append("current_salary", currentSalary);
    if (expectedSalary) payload.append("expected_salary", expectedSalary);
    if (hasSalary) { payload.append("salary_currency", salaryCurrency); payload.append("salary_period", salaryPeriod); }
    if (noticePeriod) payload.append("notice_period_days", noticePeriod);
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
            <p>Your name, email, PDF CV, screening answers and data notice acknowledgement are required.</p>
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

              <label htmlFor="mobile_number">Mobile number (optional)</label>
              <input id="mobile_number" name="mobile_number" type="tel" autoComplete="tel" maxLength={32} />

              <label htmlFor="current_location">Current location (optional)</label>
              <input id="current_location" name="current_location" type="text" autoComplete="address-level2" maxLength={160} />

              <label htmlFor="linkedin_url">LinkedIn profile URL (optional)</label>
              <input id="linkedin_url" name="linkedin_url" type="url" inputMode="url" autoComplete="url" maxLength={2048} />

              <label htmlFor="work_status">Work status, if relevant (optional)</label>
              <input id="work_status" name="work_status" type="text" maxLength={160} />

              <h2>Salary and availability</h2>
              <p>These details are optional. If you provide either salary, include a currency and period that apply to both amounts.</p>
              <label htmlFor="current_salary">Current salary (optional)</label>
              <input id="current_salary" name="current_salary" type="text" inputMode="decimal" maxLength={13}
                pattern="[0-9]{1,10}(\.[0-9]{1,2})?" onChange={event => { const filled = Boolean(event.target.value.trim()); setSalaryEntered(current => ({...current, current: filled})); }} />
              <label htmlFor="expected_salary">Expected salary (optional)</label>
              <input id="expected_salary" name="expected_salary" type="text" inputMode="decimal" maxLength={13}
                pattern="[0-9]{1,10}(\.[0-9]{1,2})?" onChange={event => { const filled = Boolean(event.target.value.trim()); setSalaryEntered(current => ({...current, expected: filled})); }} />
              <label htmlFor="salary_currency">Salary currency (three-letter code)</label>
              <input id="salary_currency" name="salary_currency" type="text" maxLength={3} pattern="[A-Z]{3}"
                autoCapitalize="characters" required={salaryEntered.current || salaryEntered.expected}
                onChange={event => { event.target.value = event.target.value.toUpperCase(); }} />
              <label htmlFor="salary_period">Salary period</label>
              <select id="salary_period" name="salary_period" defaultValue="" required={salaryEntered.current || salaryEntered.expected}>
                <option value="">Select period</option><option value="monthly">Monthly</option><option value="annual">Annual</option>
              </select>
              <label htmlFor="notice_period_days">Notice period in days (optional; 0 if immediately available)</label>
              <input id="notice_period_days" name="notice_period_days" type="number" min="0" max="3650" step="1" />

              <h2>Upload your CV</h2>

              <label htmlFor="cv">CV (PDF or DOCX)</label>

              <input
                id="cv"
                name="cv"
                type="file"
                accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                aria-describedby="cv-size-help"
                required
              />

              <p id="cv-size-help">Maximum file size: 10 MB. DOCX files with passwords, macros, embedded objects or external links are not supported.</p>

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
                  CV, screening answers, and any contact, work status, salary and notice details will be shared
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
