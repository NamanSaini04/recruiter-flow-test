// No actual JWTs, network, or real browser storage.
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  browserLogoutStorage, isSessionEndStorageEvent,
  recordSessionEnd, sessionEndDestination,
} from "../components/sessionSync.js";

const A = "0a9c9000-0000-4000-8000-000000000001";
const B = "0a9c9000-0000-4000-8000-000000000002";
const OWNER = "0a9c9000-0000-4000-8000-000000000003";
const NOW = 1800000000000;
const HOUR = 3600000;
const EXP = (NOW + HOUR) / 1000;
const PREFIX = "recruiter-session-ended:v1:";
const ENDED = "/login?expired=1";
const WARNING = "/login?logout=unconfirmed";

function token(claims) {
  const json = Buffer.from(JSON.stringify(claims)).toString("base64url");
  return "synthetic." + json + ".signature";
}

function cloud(sessionId = A, extra = {}) {
  return token({ sub: OWNER, session_id: sessionId, exp: EXP, ...extra });
}

function demo(id) {
  return token({ sub: OWNER, aud: "local-demo", jti: id, exp: EXP });
}

function storage() {
  const map = new Map();
  return {
    get length() { return map.size; },
    key(i) { return [...map.keys()][i] ?? null; },
    setItem(key, value) { map.set(key, String(value)); },
    getItem(key) { return map.get(key) ?? null; },
    removeItem(key) { map.delete(key); },
    entries() { return [...map.entries()]; },
  };
}

test("no marker leaves the workspace session unchanged", () => {
  assert.equal(sessionEndDestination(cloud(), storage(), NOW), null);
});

test("the same Supabase session in a duplicate tab is notified", () => {
  const store = storage();
  assert.equal(recordSessionEnd(cloud(), store, true, NOW), true);
  assert.equal(sessionEndDestination(cloud(), store, NOW), ENDED);
});

test("a separately authenticated session for the same owner is unaffected", () => {
  const store = storage();
  recordSessionEnd(cloud(A), store, true, NOW);
  assert.equal(sessionEndDestination(cloud(B), store, NOW), null);
});

test("another access token from the same session receives the notification", () => {
  const store = storage();
  recordSessionEnd(cloud(A), store, true, NOW);
  assert.equal(sessionEndDestination(cloud(A, { exp: EXP + 30 }), store, NOW), ENDED);
});

test("unconfirmed server logout redirects the duplicate with a warning", () => {
  const store = storage();
  recordSessionEnd(cloud(), store, false, NOW);
  assert.equal(sessionEndDestination(cloud(), store, NOW), WARNING);
});

test("later unconfirmed marker cannot erase previously confirmed logout", () => {
  const store = storage();
  recordSessionEnd(cloud(), store, true, NOW);
  recordSessionEnd(cloud(), store, false, NOW + 1000);
  assert.equal(sessionEndDestination(cloud(), store, NOW + 1000), ENDED);
});

test("demo uses its unique token jti and does not affect another demo session", () => {
  const store = storage();
  recordSessionEnd(demo(A), store, true, NOW);
  assert.equal(sessionEndDestination(demo(A), store, NOW), ENDED);
  assert.equal(sessionEndDestination(demo(B), store, NOW), null);
  assert.equal(sessionEndDestination(cloud(A), store, NOW), null);
});

test("stored marker contains neither raw bearer token nor subject", () => {
  const store = storage();
  const raw = cloud();
  recordSessionEnd(raw, store, true, NOW);
  const content = JSON.stringify(store.entries());
  assert.ok(!content.includes(raw));
  assert.ok(!content.includes(OWNER));
  assert.deepEqual(JSON.parse(store.entries()[0][1]), { expiresAt: NOW + HOUR, confirmed: true });
});

test("marker persists for late or previously frozen duplicate tabs", () => {
  const store = storage();
  recordSessionEnd(cloud(), store, true, NOW);
  assert.equal(sessionEndDestination(cloud(), store, NOW + 10000), ENDED);
});

test("expired marker is ignored", () => {
  const store = storage();
  recordSessionEnd(cloud(), store, true, NOW);
  assert.equal(sessionEndDestination(cloud(), store, NOW + HOUR), null);
});

test("old markers are pruned without disturbing unrelated keys", () => {
  const store = storage();
  store.setItem("other-app-data", "keep");
  recordSessionEnd(cloud(A), store, true, NOW);
  recordSessionEnd(cloud(B, { exp: EXP + 7200 }), store, true, NOW + HOUR);
  assert.equal(store.getItem(PREFIX + "cloud:" + A), null);
  assert.equal(store.getItem("other-app-data"), "keep");
  assert.equal(sessionEndDestination(cloud(B), store, NOW + HOUR), ENDED);
});

test("very long token expiry does not create an indefinite marker", () => {
  const store = storage();
  const long = cloud(A, { exp: EXP + 7 * 86400 });
  recordSessionEnd(long, store, true, NOW);
  assert.equal(sessionEndDestination(long, store, NOW + 86400000), null);
});

test("malformed tokens or unsupported session identifiers do not broadcast", () => {
  const store = storage();
  for (const invalid of [
    "", "not-a-jwt", cloud("not-a-uuid"), cloud("00000000-0000-0000-0000-000000000000"),
    token({ sub: OWNER, exp: EXP }), cloud(A, { exp: "wrong" }),
  ]) {
    assert.equal(recordSessionEnd(invalid, store, true, NOW), false);
    assert.equal(sessionEndDestination(invalid, store, NOW), null);
  }
  assert.equal(store.length, 0);
});

test("damaged marker is ignored", () => {
  const store = storage();
  const key = PREFIX + "cloud:" + A;
  for (const value of [
    "not-json",
    JSON.stringify({ confirmed: "true", expiresAt: NOW + HOUR }),
    JSON.stringify({ confirmed: true, expiresAt: NOW + 2 * 86400000 }),
  ]) {
    store.setItem(key, value);
    assert.equal(sessionEndDestination(cloud(), store, NOW), null);
  }
});

test("storage being unavailable or blocked does not throw", () => {
  const blocked = {
    get length() { throw new Error("disabled"); },
    getItem() { throw new Error("disabled"); },
  };
  assert.equal(browserLogoutStorage(), null);
  assert.equal(recordSessionEnd(cloud(), null, true, NOW), false);
  assert.equal(sessionEndDestination(cloud(), blocked, NOW), null);
  assert.equal(recordSessionEnd(cloud(), blocked, true, NOW), false);
});

test("only the logout marker namespace triggers a session check", () => {
  assert.equal(isSessionEndStorageEvent({ key: PREFIX + "cloud:" + A }), true);
  assert.equal(isSessionEndStorageEvent({ key: "unrelated" }), false);
  assert.equal(isSessionEndStorageEvent({ key: null }), false);
});
