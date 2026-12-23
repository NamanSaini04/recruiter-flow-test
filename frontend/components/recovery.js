import { request } from "./api.js";

export function requestRecovery(email) {
  return request("/password-recovery/request", { body: { email } });
}

export function resetRecoveryPassword(tokenHash, password) {
  return request("/password-recovery/reset", { body: { token_hash: tokenHash, password } });
}
