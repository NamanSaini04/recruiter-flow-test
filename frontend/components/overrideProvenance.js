// A bounded history page may omit an older event; never guess its reason.
export function withOverrideProvenance(overrides, events, assessment, kind) {
  return overrides.map(override => {
    const matches = events.filter(event => event.id === override.event_id);
    const event = matches[0] ?? null;
    if (matches.length > 1 || (event && ((kind === "apply" && event.action !== "score_override") ||
        typeof event.assessment_id !== "string" || typeof assessment?.assessment_id !== "string" ||
        event.assessment_id.toLowerCase() !== assessment.assessment_id.toLowerCase() ||
        event.competency_name !== override.competency_name || event.updated_value !== override.score))) {
      const error = new Error("Assessment changed. Reload the review.");
      error.status = 409;
      throw error;
    }
    return { ...override, event };
  });
}
