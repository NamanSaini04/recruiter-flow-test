// Persist only an opaque release request ID and expected revision; never store
// tokens, candidate details, notes, assessments or snapshots in browser storage.
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const unavailable = () => new Error("Shortlist release recovery is unavailable.");
const valid = value => value && typeof value === "object" && Object.keys(value).sort().join(",") === "id,revision" && typeof value.id === "string" && UUID.test(value.id) && Number.isSafeInteger(value.revision) && value.revision >= 0 && value.revision <= 2147483647;
export async function shortlistAttemptStore({ ownerId, clientId, jobId }, options = {}) {
  if (![ownerId, clientId, jobId].every(x => typeof x === "string" && UUID.test(x))) throw unavailable();
  try {
    const storage = options.storage ?? globalThis.sessionStorage, crypto = options.crypto ?? globalThis.crypto;
    if (!storage || !crypto?.subtle || !crypto?.randomUUID) throw unavailable();
    const input = ["shortlist-release-v1", ownerId.toLowerCase(), clientId.toLowerCase(), jobId.toLowerCase()].join(":");
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(input));
    const key = "shortlist-release:v1:" + Array.from(new Uint8Array(digest), x => x.toString(16).padStart(2, "0")).join("");
    const probe = key + ":probe";
    storage.setItem(probe, "1");
    if (storage.getItem(probe) !== "1") throw unavailable();
    storage.removeItem(probe);
    if (storage.getItem(probe) !== null) throw unavailable();
    function read() {
      try {
        const raw = storage.getItem(key);
        if (raw === null) return null;
        const value = JSON.parse(raw);
        if (!valid(value)) throw unavailable();
        return value;
      } catch { throw unavailable(); }
    }
    function reserve(expectedRevision) {
      try {
        const existing = read();
        if (existing) return existing;
        const value = { id: crypto.randomUUID(), revision: expectedRevision };
        if (!valid(value)) throw unavailable();
        storage.setItem(key, JSON.stringify(value));
        const written = read();
        if (!written || written.id !== value.id || written.revision !== value.revision) throw unavailable();
        return value;
      } catch { throw unavailable(); }
    }
    function clear(expected) {
      try {
        const current = read();
        if (!valid(expected) || !current || current.id !== expected.id || current.revision !== expected.revision) throw unavailable();
        storage.removeItem(key);
        if (read() !== null) throw unavailable();
      } catch { throw unavailable(); }
    }
    return { read, reserve, clear };
  } catch { throw unavailable(); }
}
