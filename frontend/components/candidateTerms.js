// Salary values remain decimal strings so cents are not rounded by JavaScript.
const SALARY = /^\d{1,10}(?:\.\d{1,2})?$/;
const CURRENCY = /^[A-Z]{3}$/;
const FIELDS = ["current_salary", "expected_salary", "salary_currency", "salary_period", "notice_period_days"];

export function validSalaryText(value) {
  return typeof value === "string" && SALARY.test(value);
}

export function validCandidateTerms(candidate) {
  const present = FIELDS.filter(field => Object.hasOwn(candidate, field)).length;
  // Older API responses may not contain the new fields at all.
  if (present === 0) return true;
  if (present !== FIELDS.length) return false;
  const { current_salary: current, expected_salary: expected, salary_currency: currency, salary_period: period, notice_period_days: notice } = candidate;
  if (!(current === null || validSalaryText(current)) || !(expected === null || validSalaryText(expected))) return false;
  if (current !== null || expected !== null) {
    if (typeof currency !== "string" || !CURRENCY.test(currency) || !["monthly", "annual"].includes(period)) return false;
  } else if (currency !== null || period !== null) return false;
  return notice === null || (Number.isInteger(notice) && notice >= 0 && notice <= 3650);
}

export function displaySalary(amount, currency, period) {
  return amount == null ? "Not provided" : `${currency} ${amount} (${period})`;
}
