import test from "node:test";
import assert from "node:assert/strict";
import { workspaceOnboarding } from "../components/workspaceOnboarding.js";

const client = { id: "fictional-client" };
const draft = { client_id: client.id, status: "Draft" };
const active = { client_id: client.id, status: "Active" };
const state = (clients, selectedClientId, jobs, failed = false) => workspaceOnboarding({ clients, selectedClientId, jobs, failed });

test("setup tracks persisted client and selected-client job records", () => {
  assert.deepEqual(state(null, "", null), { state: "loading" });
  assert.deepEqual(state([], "", null), { state: "ready", client: "needed", job: "blocked", active: "blocked" });
  assert.deepEqual(state([client], client.id, []), { state: "ready", client: "done", job: "needed", active: "blocked" });
  assert.deepEqual(state([client], client.id, [draft]), { state: "ready", client: "done", job: "done", active: "needed" });
  assert.deepEqual(state([client], client.id, [draft, active]), { state: "ready", client: "done", job: "done", active: "done" });
  // Reloading with the same authoritative records reproduces the same state.
  assert.deepEqual(state([client], client.id, [active]), state([{ ...client }], client.id, [{ ...active }]));
});

test("loading, denial, malformed records and cross-client jobs never appear complete", () => {
  assert.deepEqual(state([client], client.id, null), { state: "ready", client: "done", job: "loading", active: "loading" });
  assert.deepEqual(state([client], "other", [active]), { state: "ready", client: "done", job: "select", active: "select" });
  assert.deepEqual(state([client], client.id, [{ ...active, client_id: "other" }]), { state: "unavailable" });
  assert.deepEqual(state([client], client.id, [{ client_id: client.id }]), { state: "unavailable" });
  assert.deepEqual(state([{ name: "missing ID" }], client.id, [active]), { state: "unavailable" });
  assert.deepEqual(state([client], client.id, [active], true), { state: "unavailable" });
});
