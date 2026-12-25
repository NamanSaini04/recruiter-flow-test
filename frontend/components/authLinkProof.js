export function authLinkProof(fragment) {
  const params = new URLSearchParams(fragment.startsWith("#") ? fragment.slice(1) : fragment);
  if (params.getAll("type").length !== 1 || params.getAll("token_hash").length !== 1 ||
      [...params.keys()].some(key => !["type", "token_hash"].includes(key))) return null;
  const type = params.get("type"), tokenHash = params.get("token_hash");
  return ["signup", "invite", "magiclink", "email_change"].includes(type) &&
    /^[A-Za-z0-9_-]{32,256}$/.test(tokenHash || "") ? { type, token_hash: tokenHash } : null;
}
