// Scheduling fields use the browser's time zone. Preserve an unchanged
// server instant exactly, including seconds and its original offset.
export function localInterviewInput(value) {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "";
  const pad = n => String(n).padStart(2, "0");
  return `${String(date.getFullYear()).padStart(4, "0")}-${pad(date.getMonth()+1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}
export function utcInterviewInstant(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value)) throw new Error("Enter a valid local time.");
  const date = new Date(value);
  if (!Number.isFinite(date.getTime()) || localInterviewInput(date) !== value) throw new Error("Enter a valid local time, including daylight-saving changes.");
  // A fall-back clock transition can represent the same wall time twice.
  // Reject the ambiguity rather than silently selecting one of the instants.
  const baseOffset = date.getTimezoneOffset();
  const offsets = new Set();
  for (let hour = -48; hour <= 48; hour++) offsets.add(new Date(date.getTime() + hour * 3600000).getTimezoneOffset());
  for (const offset of offsets) {
    const other = new Date(date.getTime() + (offset - baseOffset) * 60000);
    if (other.getTime() !== date.getTime() && localInterviewInput(other) === value) throw new Error("This local time occurs twice during a clock change. Choose an unambiguous time.");
  }
  return date.toISOString();
}
export function interviewEditInstant(value, original) {
  return value === localInterviewInput(original) ? original : utcInterviewInstant(value);
}
