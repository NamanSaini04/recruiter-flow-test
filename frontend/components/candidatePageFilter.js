// Filters only already-authorized records from the currently loaded page.
export function matchesCandidatePage(candidate, kind, query, stage) {
  if (!candidate || typeof candidate !== "object" || typeof candidate.status !== "string" ||
      typeof query !== "string" || typeof stage !== "string") return false;
  if (stage && candidate.status !== stage) return false;
  const fields = kind === "apply" ? [candidate.candidate_name, candidate.candidate_email]
    : kind === "hunt" ? [candidate.source_title] : [];
  if (!fields.length || fields.some(value => typeof value !== "string")) return false;
  const term = query.trim().toLowerCase();
  return !term || fields.some(value => value.toLowerCase().includes(term));
}
