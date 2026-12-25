// Applicant-provided contact details are optional and are never assessment evidence.
const FIELDS = ["mobile_number", "current_location", "linkedin_url", "work_status"];
const PROFILE = /^https:\/\/(?:www\.)?linkedin\.com\/in\/([a-z0-9][a-z0-9_-]{0,99})\/?(?:[?#].*)?$/i;
const CANONICAL_PROFILE = /^https:\/\/www\.linkedin\.com\/in\/[a-z0-9][a-z0-9_-]{0,99}\/$/;
const CONTROL = /[\p{Cc}\p{Cf}]/u;

export function validMobile(value) {
  return typeof value === "string" && value === value.trim() && /^[0-9+(). -]{5,32}$/.test(value) &&
    (value.match(/[0-9]/g) || []).length >= 5;
}

export function validContactText(value) {
  return typeof value === "string" && value === value.trim() && value.length > 0 &&
    Array.from(value).length <= 160 && !CONTROL.test(value);
}

export function normalizeLinkedIn(value) {
  if (typeof value !== "string" || value !== value.trim() || Array.from(value).length > 2048 || CONTROL.test(value)) return null;
  const match = PROFILE.exec(value);
  return match ? `https://www.linkedin.com/in/${match[1].toLowerCase()}/` : null;
}

export function validCandidateContact(candidate) {
  if (!candidate || typeof candidate !== "object" || Array.isArray(candidate)) return false;
  const present = FIELDS.filter(field => Object.hasOwn(candidate, field)).length;
  if (present === 0) return true; // Older API responses omit these fields.
  if (present !== FIELDS.length) return false;
  return (candidate.mobile_number === null || validMobile(candidate.mobile_number)) &&
    (candidate.current_location === null || validContactText(candidate.current_location)) &&
    (candidate.linkedin_url === null || (typeof candidate.linkedin_url === "string" && CANONICAL_PROFILE.test(candidate.linkedin_url))) &&
    (candidate.work_status === null || validContactText(candidate.work_status));
}
