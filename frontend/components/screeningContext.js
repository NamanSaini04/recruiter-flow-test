import { prepareScreeningQuestionnaire, request } from "./api.js";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

// Never substitute the current requisition questionnaire for a missing or
// mismatched historical snapshot. IDs in the stored answers are positional.
export async function getCapturedScreeningQuestions(clientId, jobId, applicationId, token, screeningRevision, answerCount, signal) {
  if (![clientId, jobId, applicationId].every(id => typeof id === "string" && UUID.test(id)) ||
      typeof token !== "string" || !token || !Number.isSafeInteger(screeningRevision) || screeningRevision < 1 || screeningRevision > 2147483647 ||
      !Number.isSafeInteger(answerCount) || answerCount < 1 || answerCount > 20) {
    throw new Error("Captured screening context unavailable.");
  }
  const path = `/clients/${encodeURIComponent(clientId)}/jobs/${encodeURIComponent(jobId)}/applications/${encodeURIComponent(applicationId)}/assessment-context`;
  const context = await request(path, { token, signal });
  if (context?.application_id !== applicationId || context?.job_id !== jobId || context?.screening_revision !== screeningRevision) {
    throw new Error("Captured screening context unavailable.");
  }
  const questionnaire = prepareScreeningQuestionnaire(context.screening_questionnaire);
  if (questionnaire.questions.length !== answerCount) throw new Error("Captured screening context unavailable.");
  return questionnaire.questions.map(question => question.question);
}
