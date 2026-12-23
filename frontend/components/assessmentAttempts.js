// Store only opaque request IDs under a hashed, owner-bound scope. Never persist
// bearer tokens, candidate evidence, names, or other application content.
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const unavailable = () => new Error("Assessment request recovery is unavailable.");

export async function assessmentAttemptStore({ ownerId, clientId, jobId, candidateId, kind }, options = {}) {
  if (![ownerId, clientId, jobId, candidateId].every(x => typeof x === "string" && UUID.test(x)) || !["apply", "hunt"].includes(kind)) throw unavailable();
  try {
    const storage = options.storage ?? globalThis.sessionStorage;
    const crypto = options.crypto ?? globalThis.crypto;
    if (!storage || !crypto?.subtle || !crypto?.randomUUID) throw unavailable();
    const input = ["assessment-attempt-v1", ownerId.toLowerCase(), clientId.toLowerCase(), jobId.toLowerCase(), kind, candidateId.toLowerCase()].join(":");
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(input));
    const key = "assessment-attempt:v1:" + Array.from(new Uint8Array(digest), x => x.toString(16).padStart(2, "0")).join("");
    // Test writeability before enabling any operation that may dispatch paid work.
    const probe = key + ":probe";
    storage.setItem(probe, "1");
    if (storage.getItem(probe) !== "1") throw unavailable();
    storage.removeItem(probe);
    if (storage.getItem(probe) !== null) throw unavailable();
    function read() {
      try {
        const value = storage.getItem(key);
        if (value !== null && !UUID.test(value)) throw unavailable();
        return value;
      } catch { throw unavailable(); }
    }
    function reserve() {
      try {
        const existing = read();
        if (existing) return existing;
        const value = crypto.randomUUID();
        if (!UUID.test(value)) throw unavailable();
        storage.setItem(key, value);
        if (read() !== value) throw unavailable();
        return value;
      } catch { throw unavailable(); }
    }
    function clear(expected) {
      try {
        if (!UUID.test(expected) || read() !== expected) throw unavailable();
        storage.removeItem(key);
        if (read() !== null) throw unavailable();
      } catch { throw unavailable(); }
    }
    return { read, reserve, clear };
  } catch { throw unavailable(); }
}
