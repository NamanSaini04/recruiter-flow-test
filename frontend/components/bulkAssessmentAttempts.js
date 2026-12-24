// Preserve only the opaque batch ID. No selection, evidence or token is stored.
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const unavailable = () => new Error("Bulk request recovery is unavailable.");
export async function bulkAssessmentAttemptStore({ ownerId, clientId, jobId }, options = {}) {
  if (![ownerId, clientId, jobId].every(value => typeof value === "string" && UUID.test(value))) throw unavailable();
  try {
    const storage = options.storage ?? globalThis.sessionStorage, crypto = options.crypto ?? globalThis.crypto;
    if (!storage || !crypto?.subtle || !crypto?.randomUUID) throw unavailable();
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(["bulk-assessment-v1", ownerId, clientId, jobId].map(x => x.toLowerCase()).join(":")));
    const key = "bulk-assessment:v1:" + Array.from(new Uint8Array(digest), x => x.toString(16).padStart(2, "0")).join("");
    const probe = key + ":probe";
    storage.setItem(probe, "1"); if (storage.getItem(probe) !== "1") throw unavailable(); storage.removeItem(probe);
    function read() { const id = storage.getItem(key); if (id !== null && !UUID.test(id)) throw unavailable(); return id; }
    function reserve() { const existing = read(); if (existing) return existing; const id = crypto.randomUUID(); if (!UUID.test(id)) throw unavailable(); storage.setItem(key, id); if (read() !== id) throw unavailable(); return id; }
    function clear(expected) { if (!UUID.test(expected) || read() !== expected) throw unavailable(); storage.removeItem(key); if (read() !== null) throw unavailable(); }
    return {read, reserve, clear};
  } catch { throw unavailable(); }
}
