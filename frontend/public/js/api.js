import { safeGet, safeSet } from "./util.js";

export const session = {
  token: safeGet("token"),
  /** Called when the server says the saved session is no longer valid. */
  onExpired: () => {},
};

export function setToken(token) {
  session.token = token;
  safeSet("token", token);
}

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

/**
 * Calls the backend through the same-origin /api proxy.
 *   api("/tasks")                           GET
 *   api("/tasks", {method: "POST", json})   JSON body
 *   api("/auth/login", {method: "POST", form})  form-encoded body
 */
export async function api(path, { method = "GET", json, form, raw = false } = {}) {
  const headers = {};
  if (session.token) headers.Authorization = `Bearer ${session.token}`;
  let body;
  if (json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  } else if (form) {
    body = new URLSearchParams(form);
  }

  let res;
  try {
    res = await fetch(`/api${path}`, { method, headers, body });
  } catch {
    throw new ApiError("Can't reach the server. Check your connection and try again.", 0);
  }

  if (res.status === 401 && session.token) {
    session.onExpired();
    throw new ApiError("Your session expired. Log in again.", 401);
  }
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    const detail = Array.isArray(data.detail)
      ? data.detail.map((d) => (d.msg || "").replace(/^Value error, /, "")).join(". ")
      : data.detail;
    throw new ApiError(detail || `Something went wrong (error ${res.status}).`, res.status);
  }
  if (raw) return res;
  return res.status === 204 ? null : res.json();
}
