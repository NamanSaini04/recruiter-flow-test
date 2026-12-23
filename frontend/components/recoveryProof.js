export function recoveryProof(fragment) {
  const params = new URLSearchParams(fragment.startsWith("#") ? fragment.slice(1) : fragment);
  if (params.getAll("type").length !== 1 || params.get("type") !== "recovery" ||
      params.getAll("token_hash").length !== 1) return null;
  const proof = params.get("token_hash");
  return /^[a-zA-Z0-9_-]{32,256}$/.test(proof || "") ? proof : null;
}
