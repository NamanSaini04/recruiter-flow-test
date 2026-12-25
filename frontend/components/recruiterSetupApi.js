import { request } from "./api.js";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const id = value => typeof value === "string" && UUID.test(value);
const exact = (value, keys) => value && typeof value === "object" && !Array.isArray(value) &&
  Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
const name = (value, max) => typeof value === "string" && value === value.trim() && value.length > 0 &&
  Array.from(value).length <= max && !/[\p{Cc}\p{Cf}]/u.test(value);

export function validRecruiterSetupInput(displayName, workspaceName, selectedClient) {
  return name(displayName, 120) && (workspaceName === null || name(workspaceName, 160)) &&
    (selectedClient === null || id(selectedClient));
}

export function validateRecruiterSetup(value) {
  if (!exact(value, ["id", "owner_id", "display_name", "workspace_name", "selected_client_id", "selected_client_unavailable", "revision"]) ||
      !id(value.id) || !id(value.owner_id) || !name(value.display_name, 120) ||
      !(value.workspace_name === null || name(value.workspace_name, 160)) ||
      !(value.selected_client_id === null || id(value.selected_client_id)) ||
      typeof value.selected_client_unavailable !== "boolean" || (value.selected_client_unavailable && value.selected_client_id !== null) ||
      !Number.isSafeInteger(value.revision) || value.revision < 1 || value.revision > 2147483647) {
    throw new Error("Invalid workspace setup response.");
  }
  return value;
}

export function setupMatches(setup, desired, previous = null) {
  return !!setup && !setup.selected_client_unavailable && setup.display_name === desired.display_name && setup.workspace_name === desired.workspace_name &&
    setup.selected_client_id === desired.selected_client_id &&
    (!previous || (setup.id === previous.id && setup.owner_id === previous.owner_id));
}

export async function getRecruiterSetup(token, signal) {
  if (typeof token !== "string" || !token) throw new Error("Sign in to continue.");
  const data = await request("/recruiter/setup", {token, signal});
  if (!exact(data, ["setup"])) throw new Error("Invalid workspace setup response.");
  return data.setup === null ? null : validateRecruiterSetup(data.setup);
}

export async function saveRecruiterSetup(token, desired, previous, signal) {
  if (typeof token !== "string" || !token || !exact(desired, ["display_name", "workspace_name", "selected_client_id", "expected_revision"]) ||
      !validRecruiterSetupInput(desired.display_name, desired.workspace_name, desired.selected_client_id) ||
      !Number.isSafeInteger(desired.expected_revision) || desired.expected_revision < 0 || desired.expected_revision > 2147483646 ||
      (previous && (validateRecruiterSetup(previous).revision !== desired.expected_revision))) {
    throw new Error("Enter a valid name and workspace name.");
  }
  const data = await request("/recruiter/setup", {token, method:"PUT", body:desired, signal});
  if (!exact(data, ["setup"]) || !setupMatches(validateRecruiterSetup(data.setup), desired, previous)) {
    throw new Error("Workspace setup could not be confirmed.");
  }
  return data.setup;
}
