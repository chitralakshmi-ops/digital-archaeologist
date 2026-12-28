const DEFAULT_DEV_API_BASE_URL = "http://127.0.0.1:5000";

function normalizeApiBaseUrl(value) {
  if (typeof value !== "string") return "";
  return value.trim().replace(/\/+$/, "");
}

function readBuildEnv() {
  // Direct property access lets Vite statically inline VITE_* at build time.
  try {
    return {
      apiBaseUrl: import.meta.env.VITE_API_BASE_URL,
      dev: import.meta.env.DEV,
      prod: import.meta.env.PROD,
    };
  } catch {
    // Plain Node ESM (unit tests) has no import.meta.env.
    return { apiBaseUrl: undefined, dev: false, prod: false };
  }
}

function resolveApiBaseUrl() {
  const env = readBuildEnv();
  const configured = normalizeApiBaseUrl(env.apiBaseUrl);
  const isProd = env.prod === true;
  const devFallback = env.dev === true ? DEFAULT_DEV_API_BASE_URL : "";

  if (!configured) {
    // Production default: same origin. The web server proxies /api to Flask,
    // so no backend hostname is baked into the built frontend bundle.
    return devFallback;
  }

  try {
    const parsed = new URL(configured);
    if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
      throw new Error("Unsupported API URL scheme.");
    }
    // Browsers block plain HTTP API calls from an HTTPS production site.
    if (isProd && parsed.protocol === "http:" && parsed.hostname !== "localhost" && parsed.hostname !== "127.0.0.1") {
      throw new Error("Plain HTTP API URL is unsafe in production.");
    }
  } catch {
    if (isProd) {
      if (typeof console !== "undefined" && console.warn) {
        console.warn("Ignoring invalid VITE_API_BASE_URL; using same-origin /api proxy.");
      }
      return "";
    }
    return devFallback;
  }

  return configured;
}

const API_BASE_URL = resolveApiBaseUrl();

class ApiError extends Error {
  constructor(message, { status = null, code = null, details = null } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
      ...options,
    });
  } catch (err) {
    throw new ApiError(
      "Could not reach the backend API. Confirm the Flask server is running and CORS is configured.",
      { code: "network_error", details: String(err) }
    );
  }

  const contentType = response.headers.get("content-type") || "";
  const body = contentType.includes("application/json") ? await response.json() : await response.text();

  if (!response.ok) {
    const message = body?.error?.message || `Request failed with status ${response.status}.`;
    const code = body?.error?.code || "http_error";
    throw new ApiError(message, { status: response.status, code, details: body });
  }

  return body;
}

export async function getHealth() {
  return request("/api/health");
}

export async function validateRepoUrl(url) {
  return request("/api/investigations/validate", {
    method: "POST",
    body: JSON.stringify({ url }),
  });
}

export async function createInvestigation(url) {
  return request("/api/investigations", {
    method: "POST",
    body: JSON.stringify({ url }),
  });
}

export async function listInvestigations({ owner, repo, url, limit } = {}) {
  const params = new URLSearchParams();
  if (owner) params.set("owner", owner);
  if (repo) params.set("repo", repo);
  if (url) params.set("url", url);
  if (limit !== undefined && limit !== null && limit !== "") params.set("limit", String(limit));
  const query = params.toString();
  return request(`/api/investigations${query ? `?${query}` : ""}`);
}

export async function getInvestigationSnapshot(snapshotId) {
  const id = encodeURIComponent(String(snapshotId));
  return request(`/api/investigations/${id}`);
}

export async function compareInvestigationSnapshots(leftId, rightId) {
  const params = new URLSearchParams({
    left: String(leftId),
    right: String(rightId),
  });
  return request(`/api/investigations/compare?${params.toString()}`);
}

export { API_BASE_URL, ApiError };