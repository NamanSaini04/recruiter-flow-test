"use client";

import { useState, useEffect, useRef } from "react";

import {
  getApplicationLink,
  issueApplicationLink,
  revokeApplicationLink,
} from "./api";

export function ApplicationLinkControls({
  job,
  token,
  disabled,
  onAuthError,
}) {
  const [link, setLink] = useState(null);
  const [loading, setLoading] = useState(true);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const inFlight = useRef(false);
  const authError = useRef(onAuthError);

  useEffect(() => {
    authError.current = onAuthError;
  }, [onAuthError]);

  useEffect(() => {
    let active = true;

    if (!token) {
      setLink(null);
      setLoading(false);
      return;
    }

    setLink(null);
    setLoading(true);
    setError("");

    getApplicationLink(job.client_id, job.id, token)
      .then((item) => {
        if (active) setLink(item);
      })
      .catch((err) => {
        if (!active) return;

        if (err.status === 401) {
          authError.current(err);
        } else {
          setError(err.message);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [job.client_id, job.id, token]);

  const locked =
    disabled || loading || pending || !token;

  const publicUrl =
    link?.token && typeof window !== "undefined"
      ? window.location.origin +
        "/apply?token=" +
        encodeURIComponent(link.token)
      : "";

  async function changeLink(revoke) {
    if (locked || inFlight.current) return;

    const confirmed = window.confirm(
      revoke
        ? "Revoke this application link?"
        : "Create a public application link? Review the job description and screening questions for confidential information first."
    );

    if (!confirmed) return;

    inFlight.current = true;
    setPending(true);
    setError("");
    setNotice("");

    try {
      if (revoke) {
        await revokeApplicationLink(
          job.client_id,
          job.id,
          token
        );

        setLink(null);
        setNotice("Application link revoked.");
      } else {
        const item = await issueApplicationLink(
          job.client_id,
          job.id,
          token
        );

        setLink(item);
        setNotice("Application link created.");
      }
    } catch (err) {
      if (err.status === 401) {
        authError.current(err);
        return;
      }

      setError(err.message);
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  async function copyLink() {
    try {
      await navigator.clipboard.writeText(publicUrl);
      setError("");
      setNotice("Application link copied.");
    } catch {
      setError("Copy the link manually from the field.");
    }
  }

  return (
    <section className="competency-editor">
      <h3>Public application link</h3>

      {loading && <p>Loading application link...</p>}

      {publicUrl ? (
        <>
          <label>
            Candidate link
            <input
              type="text"
              readOnly
              value={publicUrl}
            />
          </label>

          <button
            type="button"
            className="btn"
            disabled={locked}
            onClick={copyLink}
          >
            Copy application link
          </button>

          <p>
            <a
              href={publicUrl}
              target="_blank"
              rel="noopener noreferrer"
            >
              Open candidate page
            </a>
          </p>

          <button
            type="button"
            className="link-button"
            disabled={locked}
            onClick={() => changeLink(true)}
          >
            Revoke application link
          </button>
        </>
      ) : (
        <button
          type="button"
          className="btn"
          disabled={locked}
          onClick={() => changeLink(false)}
        >
          Create application link
        </button>
      )}

      {notice && <p>{notice}</p>}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}