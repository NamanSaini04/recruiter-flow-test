import assert from "node:assert/strict";
import { webcrypto } from "node:crypto";
import { test } from "node:test";
import { assessmentAttemptStore } from "../components/assessmentAttempts.js?recovery-test";
const OWNER = "10000000-0000-4000-8000-000000000001", CLIENT = "10000000-0000-4000-8000-000000000002", JOB = "10000000-0000-4000-8000-000000000003", CANDIDATE = "10000000-0000-4000-8000-000000000004", OTHER = "10000000-0000-4000-8000-000000000005";
const scope = { ownerId: OWNER, clientId: CLIENT, jobId: JOB, candidateId: CANDIDATE, kind: "hunt" };
function memoryStorage() { const values = new Map(); return { values, getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, String(value)), removeItem: key => values.delete(key) }; }
test("request ID survives reconstruction, is opaque, and is isolated by owner, candidate and workflow", async () => {
  const storage = memoryStorage(), options = { storage, crypto: webcrypto };
  const first = await assessmentAttemptStore(scope, options), id = first.reserve();
  const restored = await assessmentAttemptStore(scope, options);
  assert.equal(restored.read(), id); assert.equal(restored.reserve(), id);
  for (const change of [{ ownerId: OTHER }, { candidateId: OTHER }, { kind: "apply" }]) {
    assert.equal((await assessmentAttemptStore({ ...scope, ...change }, options)).read(), null);
  }
  assert.equal(storage.values.size, 1);
  const persisted = JSON.stringify([...storage.values]);
  for (const sensitive of [OWNER, CLIENT, JOB, CANDIDATE, "fictional evidence", "fictional-token"]) assert.equal(persisted.includes(sensitive), false);
  restored.clear(id); assert.equal(first.read(), null);
});
test("storage failure, tampering or invalid scope fail closed", async () => {
  const storage = memoryStorage(), options = { storage, crypto: webcrypto };
  await assert.rejects(assessmentAttemptStore({ ...scope, ownerId: "bad" }, options));
  await assert.rejects(assessmentAttemptStore(scope, { ...options, storage: { ...storage, setItem() { throw new Error("blocked"); } } }));
  const store = await assessmentAttemptStore(scope, options), id = store.reserve();
  assert.throws(() => store.clear(OTHER)); assert.equal(store.read(), id);
  storage.values.set([...storage.values.keys()][0], "tampered");
  assert.throws(() => store.read()); assert.throws(() => store.reserve());
});
test("write or removal failure after initialization never permits a fresh untracked request", async () => {
  const storage = memoryStorage(), store = await assessmentAttemptStore(scope, { storage, crypto: webcrypto });
  const save = storage.setItem;
  storage.setItem = () => { throw new Error("storage full"); };
  assert.throws(() => store.reserve());
  storage.setItem = save;
  const id = store.reserve();
  storage.removeItem = () => { throw new Error("storage blocked"); };
  assert.throws(() => store.clear(id));
  assert.equal(store.read(), id); assert.equal(store.reserve(), id);
});
