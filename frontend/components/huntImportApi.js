import { request } from "./api.js";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const PROFILE = /^https:\/\/www\.linkedin\.com\/in\/[a-z0-9][a-z0-9_-]{0,99}\/$/;
const id = value => typeof value === "string" && UUID.test(value);
const exact = (value, keys) => value && typeof value === "object" && !Array.isArray(value) &&
  Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
const validItem = item => exact(item, ["source_url", "source_title"]) && typeof item.source_url === "string" && PROFILE.test(item.source_url) &&
  typeof item.source_title === "string" && item.source_title === item.source_title.trim() &&
  item.source_title.length > 0 && Array.from(item.source_title).length <= 200 && !/[\p{Cc}\p{Cf}@]/u.test(item.source_title) &&
  !/^[=+\-@]/.test(item.source_title);

// Extra UI guard; server and database gates independently enforce isolation.
export function huntImportUiAllowed(location, enabled = process.env.NEXT_PUBLIC_HUNT_IMPORT_DEV_ENABLED === "true", api = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000", staged = process.env.NEXT_PUBLIC_INVITE_ONLY === "true") {
  if (!enabled || staged) return false;
  try {
    const front = new URL(location.href), backend = new URL(api);
    const local = url => url.protocol === "http:" && ["localhost", "127.0.0.1"].includes(url.hostname) && Boolean(url.port) && !url.username && !url.password;
    return local(front) && local(backend) && !backend.search && !backend.hash && ["", "/"].includes(backend.pathname);
  } catch { return false; }
}

function path(client, job, token) {
  if (!id(client) || !id(job) || typeof token !== "string" || !token) throw new Error("Invalid import scope.");
  return `/clients/${encodeURIComponent(client)}/jobs/${encodeURIComponent(job)}/hunt/import`;
}
function validItems(items) {
  return Array.isArray(items) && items.length >= 1 && items.length <= 50 && items.every(validItem) &&
    new Set(items.map(item => item.source_url)).size === items.length;
}
// Leave space for PostgreSQL JSON formatting below the server's bounded limit.
export function huntImportCanCommit(items) {
  if (!validItems(items)) return false;
  try { return new TextEncoder().encode(JSON.stringify({request_id:"00000000-0000-4000-8000-000000000000", items})).length <= 60000; }
  catch { return false; }
}

export async function previewHuntImport(client, job, token, file, kind) {
  if (!(file instanceof Blob) || file.size < 1 || file.size > 256 * 1024 || !["csv", "xlsx"].includes(kind)) throw new Error("Choose a CSV or XLSX file up to 256 KiB.");
  const data = await request(path(client, job, token) + "/preview?kind=" + kind, {token, rawFile: file});
  if (!exact(data, ["items"]) || !validItems(data.items)) throw new Error("Invalid import preview.");
  return data.items;
}

export async function commitHuntImport(client, job, token, requestId, items) {
  if (!id(requestId) || !huntImportCanCommit(items)) throw new Error("Invalid or oversized import request.");
  const data = await request(path(client, job, token) + "/commit", {token, body:{request_id:requestId, items}});
  if (!exact(data, ["request_id", "created", "duplicates"]) || !id(data.request_id) || data.request_id.toLowerCase() !== requestId.toLowerCase() ||
      !Number.isInteger(data.created) || !Number.isInteger(data.duplicates) || data.created < 0 || data.duplicates < 0 || data.created + data.duplicates !== items.length) {
    throw new Error("Import receipt could not be confirmed.");
  }
  return data;
}

export async function getHuntImportHistory(client, job, token) {
  const data = await request(path(client, job, token) + "/history", {token});
  if (!exact(data, ["events"]) || !Array.isArray(data.events) || data.events.length > 25 || !data.events.every(event =>
    exact(event, ["request_id", "actor_id", "created_count", "duplicate_count", "created_at"]) &&
    id(event.request_id) && id(event.actor_id) && Number.isInteger(event.created_count) && Number.isInteger(event.duplicate_count) &&
    event.created_count >= 0 && event.duplicate_count >= 0 && event.created_count + event.duplicate_count >= 1 &&
    event.created_count + event.duplicate_count <= 50 && typeof event.created_at === "string" &&
    /(?:Z|[+-]\d\d:\d\d)$/i.test(event.created_at) && Number.isFinite(Date.parse(event.created_at)))) {
    throw new Error("Invalid import history.");
  }
  return data.events;
}

export async function getHuntImportBatchItems(client, job, token, requestId) {
  if (!id(requestId)) throw new Error("Invalid import request.");
  const data = await request(path(client, job, token) + "/history/" + encodeURIComponent(requestId) + "/items", {token});
  if (!exact(data, ["available", "items"]) || typeof data.available !== "boolean" || !Array.isArray(data.items) || data.items.length > 50 ||
      Boolean(data.items.length) !== data.available || !data.items.every(item => exact(item, ["candidate_id", "created"]) && id(item.candidate_id) && typeof item.created === "boolean") ||
      new Set(data.items.map(item => item.candidate_id.toLowerCase())).size !== data.items.length) throw new Error("Invalid import audit.");
  return data;
}
