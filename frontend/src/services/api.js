const API_BASE_URL = ((import.meta.env?.VITE_API_BASE_URL) || "http://127.0.0.1:5000").replace(/\/$/, "");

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

export { API_BASE_URL, ApiError };
