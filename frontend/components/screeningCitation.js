// Question IDs are positions in the application's captured questionnaire.
// Never associate a citation with a question from another competency.
export function capturedScreeningQuestion(questions, evidence, competency) {
  if (evidence?.source !== "screening" || !Number.isSafeInteger(evidence.question_id) || evidence.question_id < 1 || !Array.isArray(questions)) return null;
  const question = questions[evidence.question_id - 1];
  return question?.competency_name === competency && typeof question.question === "string" && question.question.trim() ? question.question : null;
}
