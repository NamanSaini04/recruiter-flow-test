// Browser UX only: these identifiers are read from an unverified JWT.
// FastAPI still verifies the token and enforces access on every protected request.
// Never put a bearer token, password, or invitation proof into localStorage.
const PREFIX = "recruiter-session-ended:v1:";
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const NIL = "00000000-0000-0000-0000-000000000000";
const MAX_AGE = 24 * 60 * 60 * 1000;
const MIN_AGE = 5 * 60 * 1000;

function scope(token) {
  try {
    if (typeof token !== "string" || token.length > 32768) return null;
    const parts = token.split(".");
    if (parts.length !== 3 || !parts.every(Boolean)) return null;
    const payload = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const padded = payload.padEnd(Math.ceil(payload.length / 4) * 4, "=");
    const claims = JSON.parse(atob(padded));
    if (!claims || typeof claims !== "object") return null;
    const cloud = typeof claims.session_id === "string" && UUID.test(claims.session_id);
    const id = cloud ? claims.session_id : claims.aud === "local-demo" ? claims.jti : null;
    if (typeof id !== "string" || !UUID.test(id) || id.toLowerCase() === NIL) return null;
    if (!Number.isSafeInteger(claims.exp) || claims.exp <= 0) return null;
    const expiry = claims.exp * 1000;
    if (!Number.isSafeInteger(expiry)) return null;
    return { key: PREFIX + (cloud ? "cloud:" : "demo:") + id.toLowerCase(), expiry };
  } catch {
    return null;
  }
}

export function browserLogoutStorage() {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function validMarker(value, now) {
  try {
    const marker = JSON.parse(value);
    return marker &&
      Number.isSafeInteger(marker.expiresAt) &&
      marker.expiresAt > now &&
      marker.expiresAt <= now + MAX_AGE &&
      typeof marker.confirmed === "boolean"
      ? marker : null;
  } catch {
    return null;
  }
}

export function recordSessionEnd(token, storage, confirmed, now = Date.now()) {
  const target = scope(token);
  if (!target || !storage) return false;
  try {
    // Prune only markers belonging to this feature; never clear other storage.
    const stale = [];
    for (let i = 0; i < storage.length; i++) {
      const key = storage.key(i);
      if (key?.startsWith(PREFIX) && !validMarker(storage.getItem(key), now)) {
        stale.push(key);
      }
    }
    for (const key of stale) storage.removeItem(key);
    // Keep a non-credential marker for missed storage events, e.g. frozen tabs.
    // Keep recently expired session markers briefly, with a one-day maximum.
    const previous = validMarker(storage.getItem(target.key), now);
    const expiresAt = Math.min(now + MAX_AGE, Math.max(now + MIN_AGE, target.expiry));
    storage.setItem(target.key, JSON.stringify({
      expiresAt,
      confirmed: confirmed === true || previous?.confirmed === true,
    }));
    return true;
  } catch {
    // Browser storage is optional; it is not a server authorization control.
    return false;
  }
}

export function sessionEndDestination(token, storage, now = Date.now()) {
  const target = scope(token);
  if (!target || !storage) return null;
  try {
    const marker = validMarker(storage.getItem(target.key), now);
    if (!marker) return null;
    return marker.confirmed ? "/login?expired=1" : "/login?logout=unconfirmed";
  } catch {
    return null;
  }
}

export function isSessionEndStorageEvent(event) {
  return typeof event?.key === "string" && event.key.startsWith(PREFIX);
}
