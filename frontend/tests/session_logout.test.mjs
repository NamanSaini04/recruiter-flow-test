// Offline logout regression tests. All transport and browser storage are fake.
import assert from "node:assert/strict";
import { afterEach, test, mock } from "node:test";

const saved = {
  NEXT_PUBLIC_INVITE_ONLY: process.env.NEXT_PUBLIC_INVITE_ONLY,
  NEXT_PUBLIC_API_URL: process.env.NEXT_PUBLIC_API_URL,
};
let moduleId = 0;
const TOKEN = "synthetic-session-token";
const WARNING = "/login?logout=unconfirmed";

async function api(staging = false) {
  process.env.NEXT_PUBLIC_INVITE_ONLY = String(staging);
  process.env.NEXT_PUBLIC_API_URL = "https://backend.example.test";
  return import(`../components/api.js?logout-test=${++moduleId}`);
}

afterEach(() => {
  mock.restoreAll();
  for (const [key, value] of Object.entries(saved)) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
});

function storage({ token = TOKEN, blocked = false } = {}) {
  const data = new Map([
    ["session", token],
    ["recruiter-invite-setup", "synthetic-setup"],
    ["unrelated", "keep"],
  ]);
  const attempted = [];
  return {
    getItem: (key) => data.get(key) ?? null,
    removeItem(key) {
      attempted.push(key);
      if (blocked && key === "session") throw new Error("simulated storage issue");
      data.delete(key);
    },
    attempted,
  };
}

function assertCleared(store) {
  assert.equal(store.getItem("session"), null);
  assert.equal(store.getItem("recruiter-invite-setup"), null);
  assert.equal(store.getItem("unrelated"), "keep");
}

function json(data = { signed_out: true }, status = 200) {
  return new Response(JSON.stringify(data), {
    status, headers: { "Content-Type": "application/json" },
  });
}

test("regular logout clears browser storage and sends authenticated POST", async () => {
  const { signOutRecruiter } = await api();
  const store = storage();
  const fetch = mock.method(globalThis, "fetch", async (url, options) => {
    assertCleared(store);
    assert.equal(url, "https://backend.example.test/logout");
    assert.equal(options.method, "POST");
    assert.equal(options.headers.Authorization, "Bearer " + TOKEN);
    assert.equal(options.cache, "no-store");
    assert.deepEqual(JSON.parse(options.body), {});
    assert.ok(options.signal instanceof AbortSignal);
    return json();
  });
  assert.equal(await signOutRecruiter({ token: TOKEN, storage: store }), "/login");
  assert.equal(fetch.mock.callCount(), 1);
  assertCleared(store);
});

test("staging revokes the JWT before clearing its cookie", async () => {
  const { signOutRecruiter } = await api(true);
  const store = storage();
  const calls = [];
  mock.method(globalThis, "fetch", async (url, options) => {
    calls.push(url);
    assertCleared(store);
    if (url === "/logout") {
      assert.equal(options.headers.Authorization, "Bearer " + TOKEN);
    } else {
      assert.equal(options.headers.Authorization, undefined);
    }
    return json();
  });
  assert.equal(await signOutRecruiter({ token: TOKEN, storage: store }), "/login");
  assert.deepEqual(calls, ["/logout", "/invitation/logout"]);
});

for (const status of [401, 429, 502, 503]) {
  test(`HTTP ${status} clears browser credentials but does not confirm logout`, async () => {
    const { signOutRecruiter } = await api();
    const store = storage();
    mock.method(globalThis, "fetch", async () => json({ detail: "private error" }, status));
    assert.equal(await signOutRecruiter({ token: TOKEN, storage: store }), WARNING);
    assertCleared(store);
  });
}

test("network failure still clears browser credentials", async () => {
  const { signOutRecruiter } = await api();
  const store = storage();
  mock.method(globalThis, "fetch", async () => { throw new Error("offline"); });
  assert.equal(await signOutRecruiter({ token: TOKEN, storage: store }), WARNING);
  assertCleared(store);
});

test("staging cookie deletion is attempted after an identity-service failure", async () => {
  const { signOutRecruiter } = await api(true);
  const store = storage();
  const calls = [];
  mock.method(globalThis, "fetch", async (url) => {
    calls.push(url);
    return url === "/logout" ? json({ detail: "unavailable" }, 503) : json();
  });
  assert.equal(await signOutRecruiter({ token: TOKEN, storage: store }), WARNING);
  assert.deepEqual(calls, ["/logout", "/invitation/logout"]);
  assertCleared(store);
});

test("staging cookie deletion failure is not reported as successful logout", async () => {
  const { signOutRecruiter } = await api(true);
  const store = storage();
  mock.method(globalThis, "fetch", async (url) =>
    url === "/logout" ? json() : json({ detail: "denied" }, 403));
  assert.equal(await signOutRecruiter({ token: TOKEN, storage: store }), WARNING);
  assertCleared(store);
});

test("a 200 without explicit signed_out true is unconfirmed", async () => {
  const { signOutRecruiter } = await api();
  const store = storage();
  mock.method(globalThis, "fetch", async () => json({ signed_out: false }));
  assert.equal(await signOutRecruiter({ token: TOKEN, storage: store }), WARNING);
  assertCleared(store);
});

test("fallback to a stored token if React token state is not ready", async () => {
  const { signOutRecruiter } = await api();
  const store = storage();
  const fetch = mock.method(globalThis, "fetch", async () => json());
  assert.equal(await signOutRecruiter({ token: "", storage: store }), "/login");
  assert.equal(fetch.mock.calls[0].arguments[1].headers.Authorization, "Bearer " + TOKEN);
  assertCleared(store);
});

test("missing token does not call protected logout but still clears staging cookie", async () => {
  const { signOutRecruiter } = await api(true);
  const store = storage({ token: "" });
  const fetch = mock.method(globalThis, "fetch", async () => json());
  assert.equal(await signOutRecruiter({ token: "", storage: store }), WARNING);
  assert.equal(fetch.mock.callCount(), 1);
  assert.equal(fetch.mock.calls[0].arguments[0], "/invitation/logout");
  assertCleared(store);
});

test("storage failure attempts both removals and still revokes server session", async () => {
  const { signOutRecruiter } = await api();
  const store = storage({ blocked: true });
  const fetch = mock.method(globalThis, "fetch", async () => json());
  assert.equal(await signOutRecruiter({ token: TOKEN, storage: store }), WARNING);
  assert.equal(fetch.mock.callCount(), 1);
  assert.deepEqual(store.attempted, ["session", "recruiter-invite-setup"]);
  assert.equal(store.getItem("recruiter-invite-setup"), null);
});

test("a stalled logout request is aborted and remains unconfirmed", async () => {
  const { signOutRecruiter } = await api();
  const store = storage();
  mock.method(globalThis, "fetch", async (url, { signal }) => {
    return new Promise((resolve, reject) => {
      signal.addEventListener("abort", () => reject(new Error("aborted")), { once: true });
    });
  });
  assert.equal(await signOutRecruiter({ token: TOKEN, storage: store, timeoutMs: 5 }), WARNING);
  assertCleared(store);
});
