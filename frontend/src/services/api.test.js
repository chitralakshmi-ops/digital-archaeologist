import assert from "node:assert/strict";
import test from "node:test";

import {
  API_BASE_URL,
  ApiError,
  compareInvestigationSnapshots,
  createInvestigation,
  getCsrfToken,
  getHealth,
  getInvestigationSnapshot,
  getMe,
  listInvestigations,
  login,
  logout,
  register,
  setCsrfToken,
  validateRepoUrl,
} from "./api.js";

const REPO_URL = "https://github.com/psf/requests";

function jsonResponse(body, { status = 200, ok = true } = {}) {
  return {
    ok,
    status,
    headers: {
      get: (name) =>
        name.toLowerCase() === "content-type" ? "application/json" : null,
    },
    json: async () => body,
  };
}

test("createInvestigation posts the URL to /api/investigations and returns the body", async (t) => {
  const payload = {
    repository: { owner: "psf", repo: "requests" },
    assessment: { summary: { indicator_ids: ["archived_status"] } },
  };
  const fakeFetch = t.mock.method(globalThis, "fetch", async () => jsonResponse(payload));

  const result = await createInvestigation(REPO_URL);

  assert.deepEqual(result, payload);
  assert.equal(fakeFetch.mock.callCount(), 1);
  const [calledUrl, options] = fakeFetch.mock.calls[0].arguments;
  assert.equal(calledUrl, `${API_BASE_URL}/api/investigations`);
  assert.equal(options.method, "POST");
  assert.equal(options.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(options.body), { url: REPO_URL });
});

test("createInvestigation surfaces sanitized API errors as ApiError", async (t) => {
  const message = "GitHub API rate limit reached. Try again later.";
  t.mock.method(globalThis, "fetch", async () =>
    jsonResponse({ error: { code: "github_rate_limit", message } }, { status: 429, ok: false })
  );

  await assert.rejects(
    () => createInvestigation(REPO_URL),
    (error) => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.status, 429);
      assert.equal(error.code, "github_rate_limit");
      assert.equal(error.message, message);
      return true;
    }
  );
});

test("createInvestigation surfaces network failures as ApiError", async (t) => {
  t.mock.method(globalThis, "fetch", async () => {
    throw new Error("network down");
  });

  await assert.rejects(
    () => createInvestigation(REPO_URL),
    (error) => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.code, "network_error");
      return true;
    }
  );
});

test("existing health and URL validation calls are unchanged", async (t) => {
  const fakeFetch = t.mock.method(globalThis, "fetch", async () => jsonResponse({ status: "ok" }));

  await getHealth();
  await validateRepoUrl(REPO_URL);

  assert.deepEqual(
    fakeFetch.mock.calls.map((call) => call.arguments[0]),
    [`${API_BASE_URL}/api/health`, `${API_BASE_URL}/api/investigations/validate`]
  );
  assert.equal(fakeFetch.mock.calls[1].arguments[1].method, "POST");
});

test("listInvestigations requests history list with optional filters", async (t) => {
  const payload = { items: [{ snapshot_id: 1 }], count: 1 };
  const fakeFetch = t.mock.method(globalThis, "fetch", async () => jsonResponse(payload));

  const result = await listInvestigations({ owner: "psf", repo: "requests", limit: 20 });

  assert.deepEqual(result, payload);
  const [calledUrl, options] = fakeFetch.mock.calls[0].arguments;
  assert.equal(calledUrl, `${API_BASE_URL}/api/investigations?owner=psf&repo=requests&limit=20`);
  assert.equal(options.method, undefined);
});

test("getInvestigationSnapshot requests a saved snapshot by id", async (t) => {
  const payload = { snapshot_id: 7, report: { repository: { owner: "psf", repo: "requests" } } };
  const fakeFetch = t.mock.method(globalThis, "fetch", async () => jsonResponse(payload));

  const result = await getInvestigationSnapshot(7);

  assert.deepEqual(result, payload);
  const [calledUrl] = fakeFetch.mock.calls[0].arguments;
  assert.equal(calledUrl, `${API_BASE_URL}/api/investigations/7`);
});

test("compareInvestigationSnapshots requests compare endpoint with left/right ids", async (t) => {
  const payload = { repository: { identity: "psf/requests" }, comparisons: [] };
  const fakeFetch = t.mock.method(globalThis, "fetch", async () => jsonResponse(payload));

  const result = await compareInvestigationSnapshots(3, 9);

  assert.deepEqual(result, payload);
  const [calledUrl, options] = fakeFetch.mock.calls[0].arguments;
  assert.equal(calledUrl, `${API_BASE_URL}/api/investigations/compare?left=3&right=9`);
  assert.equal(options.method, undefined);
});

test("all requests send the session cookie and authentication calls manage the CSRF token", async (t) => {
  setCsrfToken("");
  const fakeFetch = t.mock.method(globalThis, "fetch", async (url, options) => {
    if (String(url).endsWith("/api/auth/me")) {
      return jsonResponse({ authenticated: false, user: null, csrf_token: "" });
    }
    if (String(url).endsWith("/api/auth/register")) {
      return jsonResponse({ user: { id: 5, username: "alice", is_admin: false }, csrf_token: "token-1" }, { status: 201 });
    }
    if (String(url).endsWith("/api/auth/logout")) {
      return jsonResponse({ ok: true });
    }
    return jsonResponse({ items: [] });
  });

  await getMe();
  await register("alice", "correct-horse-battery");
  assert.equal(getCsrfToken(), "token-1");

  await listInvestigations();
  await logout();
  assert.equal(getCsrfToken(), "");

  for (const call of fakeFetch.mock.calls) {
    assert.equal(call.arguments[1].credentials, "include");
  }

  const registerCall = fakeFetch.mock.calls[1];
  assert.equal(registerCall.arguments[1].method, "POST");
  assert.deepEqual(JSON.parse(registerCall.arguments[1].body), { username: "alice", password: "correct-horse-battery" });

  const listCall = fakeFetch.mock.calls[2];
  assert.equal(listCall.arguments[1].headers["X-CSRF-Token"], undefined, "GET requests do not need the CSRF header");

  const logoutCall = fakeFetch.mock.calls[3];
  assert.equal(logoutCall.arguments[1].headers["X-CSRF-Token"], "token-1");
});

test("login sends credentials and a 401 clears the CSRF token", async (t) => {
  setCsrfToken("token-1");
  const fakeFetch = t.mock.method(globalThis, "fetch", async () =>
    jsonResponse({ error: { code: "invalid_credentials", message: "Invalid username or password." } }, { status: 401, ok: false })
  );

  await assert.rejects(
    () => login("alice", "wrong-password-here"),
    (error) => error instanceof ApiError && error.status === 401 && error.code === "invalid_credentials"
  );
  assert.equal(getCsrfToken(), "");
  assert.deepEqual(JSON.parse(fakeFetch.mock.calls[0].arguments[1].body), { username: "alice", password: "wrong-password-here" });
  setCsrfToken("");
});