"use client";

import { useEffect, useState } from "react";
import { getPublicRequisition } from "../../components/api";

export default function ApplyPage() {
  const [job, setJob] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;

    const token = new URLSearchParams(
      window.location.search
    ).get("token");

    getPublicRequisition(token)
      .then((result) => {
        if (active) setJob(result);
      })
      .catch(() => {
        if (active) {
          setError(
            "This application link is unavailable."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  return (
    <main
      style={{
        maxWidth: 760,
        margin: "48px auto",
        padding: "0 24px",
      }}
    >
      {loading && <p>Loading requisition...</p>}

      {error && (
        <section>
          <h1>Application unavailable</h1>
          <p role="alert">{error}</p>
        </section>
      )}

      {job && (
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

          <h2>Screening questions</h2>

          <ol>
            {job.questions.map((item) => (
              <li key={item.question_id}>
                <p>{item.question}</p>
              </li>
            ))}
          </ol>

          <p>
            Online application submission is not yet available.
          </p>
        </>
      )}
    </main>
  );
}