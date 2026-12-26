const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const JOURNEY_SECTIONS = [
  ["requisition", "Requisition"], ["framework", "Competencies"], ["screening", "Screening questions"],
  ["apply", "APPLY candidates"], ["hunt", "HUNT candidates"], ["assessment", "Assessment review"],
  ["interviews", "Interviews"], ["comparison", "Comparison"], ["shortlist", "Shortlist"],
];
const allowed = value => JOURNEY_SECTIONS.some(([key]) => key === value);

// Only a fixed section name is stored, under a hashed owner/client/job scope.
// This is a navigation hint, not candidate data, authorization or draft state.
export async function recruitmentJourneyStore({ownerId, clientId, jobId}, options = {}) {
  if (![ownerId,clientId,jobId].every(id => typeof id === "string" && UUID.test(id))) throw new Error("Navigation recovery unavailable.");
  const storage = options.storage ?? globalThis.sessionStorage, crypto = options.crypto ?? globalThis.crypto;
  if (!storage || !crypto?.subtle) throw new Error("Navigation recovery unavailable.");
  const input = ["recruitment-journey-v1",ownerId.toLowerCase(),clientId.toLowerCase(),jobId.toLowerCase()].join(":");
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(input));
  const key = "recruitment-journey:v1:" + Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2,"0")).join("");
  return {
    read() { const value=storage.getItem(key); return allowed(value) ? value : null; },
    write(value) { if (!allowed(value)) throw new Error("Invalid navigation section."); storage.setItem(key,value); },
  };
}
