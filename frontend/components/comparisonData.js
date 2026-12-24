import { getApplicationAssessment, getCandidateReview, getHuntAssessment } from "./api.js";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const COMPARISON_TIMEOUT_MS = 15000;

// Identity changes on every observed scope or access-epoch transition,
// including a later return to the same scope/epoch pair.
export function observedComparisonScope(previous, scope, epoch) {
  return previous && previous.scope === scope && previous.epoch === epoch ? previous : { scope, epoch };
}

function cancelled() {
  const error = new Error("Comparison canceled.");
  error.name = "AbortError";
  return error;
}

// Fetch helpers do not currently support AbortSignal. Detach the timer and
// ignore all late completions after timeout or cancellation; requireAll keeps
// rejection handlers attached to the underlying requests.
function withDeadline(promise, signal) {
  return new Promise((resolve, reject) => {
    let done = false;
    let timer;
    function finish(callback, value) {
      if (done) return;
      done = true;
      clearTimeout(timer);
      signal?.removeEventListener("abort", onAbort);
      callback(value);
    }
    function onAbort() { finish(reject, cancelled()); }
    timer = setTimeout(() => {
      const error = new Error("Comparison timed out. Reload and select candidates again.");
      error.code = "COMPARISON_TIMEOUT";
      finish(reject, error);
    }, COMPARISON_TIMEOUT_MS);
    signal?.addEventListener("abort", onAbort, { once: true });
    if (signal?.aborted) onAbort();
    promise.then(value => finish(resolve, value), error => finish(reject, error));
  });
}

// Surface access denials immediately even if another request hangs. Wait for
// the remaining reads before reporting other failures, so a later denial is
// not hidden. Every promise has a handler; never return partial data.
async function requireAll(promises) {
  return new Promise((resolve, reject) => {
    const values = new Array(promises.length);
    let remaining = promises.length;
    let failure;
    for (const [index, promise] of promises.entries()) {
      Promise.resolve(promise).then(value => { values[index] = value; }, error => {
        if ([401, 403, 404].includes(error?.status)) reject(error);
        else if (!failure) failure = error;
      }).then(() => {
        remaining--;
        if (remaining === 0) failure ? reject(failure) : resolve(values);
      });
    }
  });
}

function conflict() {
  const error = new Error("Assessment changed. Reload the comparison.");
  error.status = 409;
  return error;
}

function validateOverrides(overrides, assessment, framework) {
  if (!assessment) {
    if (overrides.length) throw new Error("Invalid comparison overrides.");
    return;
  }
  const names = new Set(framework.competencies.map(item => item.name));
  if (overrides.some(item => !names.has(item.competency_name))) {
    throw new Error("Invalid comparison overrides.");
  }
}

// The review endpoints return a bounded first page of events. Attach a reason
// only when its ID and captured assessment/competency/score all match. Older
// events may be outside that page; their absence is not an absence of an audit.
function withOverrideProvenance(overrides, events, assessment, kind) {
  return overrides.map(override => {
    const matches = events.filter(event => event.id === override.event_id);
    if (matches.length > 1) throw conflict();
    const event = matches[0] ?? null;
    if (event && ((kind === "apply" && event.action !== "score_override") ||
        event.assessment_id.toLowerCase() !== assessment.assessment_id.toLowerCase() ||
        event.competency_name !== override.competency_name || event.updated_value !== override.score)) throw conflict();
    return { ...override, event };
  });
}

async function loadCandidate(clientId, jobId, token, selection) {
  const { kind, id } = selection;
  if (kind === "hunt") {
    // This API enforces the existing isolated-development HUNT assessment gate.
    const result = await getHuntAssessment(clientId, jobId, id, token);
    const assessment = result.assessment;
    const framework = result.framework ?? null;
    validateOverrides(result.overrides, assessment, framework);
    return { kind, id, assessment, framework, overrides: withOverrideProvenance(result.overrides, result.events, assessment, kind),
      adjusted_overall_score: result.adjusted_overall_score,
      adjusted_coverage: result.adjusted_coverage };
  }
  const [data, review] = await requireAll([
    getApplicationAssessment(clientId, jobId, id, token),
    getCandidateReview(clientId, jobId, id, token),
  ]);
  const assessment = data?.assessment ?? null;
  const framework = data?.framework ?? null;
  if (assessment && (typeof assessment.assessment_id !== "string" || !UUID.test(assessment.assessment_id))) {
    throw new Error("Invalid comparison assessment.");
  }
  if ((assessment?.assessment_id ?? null) !== review.assessment_id) throw conflict();
  validateOverrides(review.overrides, assessment, framework);
  return { kind, id, assessment, framework, overrides: withOverrideProvenance(review.overrides, review.events, assessment, kind),
    adjusted_overall_score: review.adjusted_overall_score,
    adjusted_coverage: review.adjusted_coverage };
}

// Inputs are only source type and record ID: discovery metadata is not evidence.
// Existing endpoints perform authorization, validation and no-store fetching.
export async function loadComparison(clientId, jobId, token, selections, options = {}) {
  if (typeof clientId !== "string" || !UUID.test(clientId) || typeof jobId !== "string" || !UUID.test(jobId) ||
      typeof token !== "string" || !token || !Array.isArray(selections) || selections.length < 2 || selections.length > 4) {
    throw new Error("Select two to four candidates for this requisition.");
  }
  const keys = new Set();
  for (const selection of selections) {
    if (!selection || typeof selection !== "object" || !["apply", "hunt"].includes(selection.kind) ||
        typeof selection.id !== "string" || !UUID.test(selection.id) ||
        Object.keys(selection).some(key => !["kind", "id"].includes(key))) {
      throw new Error("Invalid comparison selection.");
    }
    const key = selection.kind + ":" + selection.id.toLowerCase();
    if (keys.has(key)) throw new Error("Duplicate comparison selection.");
    keys.add(key);
  }
  const signal = options.signal;
  if (signal?.aborted) throw cancelled();
  return withDeadline(requireAll(selections.map(selection => loadCandidate(clientId, jobId, token, selection))), signal);
}
