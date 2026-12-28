import assert from "node:assert/strict";
import test from "node:test";

import {
  API_BASE_URL,
  ApiError,
  compareInvestigationSnapshots,
  createInvestigation,
  getHealth,
  getInvestigationSnapshot,
  listInvestigations,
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