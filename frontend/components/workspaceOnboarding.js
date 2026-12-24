// Derive progress from the currently authenticated workspace reads. No
// onboarding state, client names, or bearer tokens are stored in the browser.
export function workspaceOnboarding({ clients, selectedClientId, jobs, failed = false }) {
  if (failed) return { state: "unavailable" };
  if (clients === null) return { state: "loading" };
  if (!Array.isArray(clients) || clients.some(item => !item || typeof item.id !== "string" || !item.id)) {
    return { state: "unavailable" };
  }
  if (clients.length === 0) return { state: "ready", client: "needed", job: "blocked", active: "blocked" };
  if (!clients.some(item => item.id === selectedClientId)) {
    return { state: "ready", client: "done", job: "select", active: "select" };
  }
  if (jobs === null) return { state: "ready", client: "done", job: "loading", active: "loading" };
  if (!Array.isArray(jobs) || jobs.some(item => !item || item.client_id !== selectedClientId || typeof item.status !== "string")) {
    return { state: "unavailable" };
  }
  if (jobs.length === 0) return { state: "ready", client: "done", job: "needed", active: "blocked" };
  return { state: "ready", client: "done", job: "done", active: jobs.some(item => item.status === "Active") ? "done" : "needed" };
}
