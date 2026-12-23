import { test } from "node:test";
import assert from "node:assert/strict";
import { recoveryProof } from "../components/recoveryProof.js";

const proof = "synthetic-recovery-proof-" + "x".repeat(40);
test("accepts one recovery proof only", () => {
  assert.equal(recoveryProof(`#token_hash=${proof}&type=recovery`), proof);
  for (const fragment of ["", `#token_hash=${proof}&type=invite`, `#token_hash=${proof}&type=recovery&type=invite`, `#token_hash=${proof}&token_hash=${proof}&type=recovery`, "#type=recovery&token_hash=short", "#type=recovery&access_token=secret"]) {
    assert.equal(recoveryProof(fragment), null);
  }
});
