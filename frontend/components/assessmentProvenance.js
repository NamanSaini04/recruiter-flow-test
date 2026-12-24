// Old shortlist releases may have been captured before model provenance existed.
export function assessmentProvenance(modelId) {
  if (modelId === "fictional-mock-only") return "FICTIONAL MOCK ASSESSMENT — test data and simulated response; not an actual candidate evaluation.";
  if (modelId === undefined || modelId === null) return "Assessment model provenance was not captured.";
  return `Assessment model: ${modelId}.`;
}
export function validOptionalModelId(modelId) {
  return modelId === undefined || typeof modelId === "string" && modelId.trim().length > 0 && modelId.length <= 120;
}
