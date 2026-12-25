import { test } from "node:test";
import assert from "node:assert/strict";
import { authLinkProof } from "../components/authLinkProof.js";

const proof = "synthetic-proof-" + "x".repeat(48);
test("Auth callback accepts only one supported fragment proof", () => {
  for (const type of ["signup", "invite", "magiclink", "email_change"])
    assert.deepEqual(authLinkProof(`#type=${type}&token_hash=${proof}`), { type, token_hash: proof });
  for (const fragment of ["", `#type=recovery&token_hash=${proof}`,
    `#type=invite&type=signup&token_hash=${proof}`,
    `#type=invite&token_hash=${proof}&access_token=secret`,
    `#type=invite&token_hash=${proof}&token_hash=${proof}`,
    "#type=invite&token_hash=short"])
    assert.equal(authLinkProof(fragment), null);
});
