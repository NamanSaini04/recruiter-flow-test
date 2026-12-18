export const invitedStaging = process.env.NEXT_PUBLIC_INVITE_ONLY === "true";
const base = invitedStaging
  ? ""
  : process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export async function request(path, { token, body, method } = {}) {
  let response;
  try {
    response = await fetch(base + path, {
      method: method ?? (body === undefined ? "GET" : "POST"),
      cache: "no-store",
      headers: {
        ...(body !== undefined && { "Content-Type": "application/json" }),
        ...(token && { Authorization: "Bearer " + token }),
      },
      ...(body !== undefined && { body: JSON.stringify(body) }),
    });
  } catch {
    throw new Error(
      "Could not reach the workspace. Check your connection and try again.",
    );
  }
  const result = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(
      typeof result?.detail === "string"
        ? result.detail
        : "The request could not be completed. Please try again.",
    );
    error.status = response.status;
    throw error;
  }
  if (result === null || typeof result !== "object") {
    throw new Error(
      "The workspace returned an unexpected response. Please try again.",
    );
  }
  return result;
}
