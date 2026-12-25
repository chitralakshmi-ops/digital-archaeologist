import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  investigationTarget,
  isSafeRepoUrl,
  isSafeSourceUrl,
  isSameInvestigationTarget,
  normalizeGithubRepoIdentity,
  partialNotice,
  rawEvidence,
  safeList,
  safeRefs,
  safeText,
  visibleLimitations,
} from "./assessmentData.js";

test("safeList and safeText tolerate missing or wrong-shaped values", () => {
  assert.deepEqual(safeList(undefined), []);
  assert.deepEqual(safeList("not-a-list"), []);
  assert.deepEqual(safeList([1, 2]), [1, 2]);
  assert.equal(safeText(42), "");
  assert.equal(safeText(null), "");
  assert.equal(safeText("field.name"), "field.name");
});

test("isSafeSourceUrl allows api.github.com HTTPS links only", () => {
  assert.equal(isSafeSourceUrl("https://api.github.com/repos/psf/requests"), true);
  assert.equal(isSafeSourceUrl("https://api.github.com/rate_limit"), true);
  assert.equal(isSafeSourceUrl("https://api.github.com.evil.example/repos/a/b"), false);
  assert.equal(isSafeSourceUrl("http://api.github.com/repos/psf/requests"), false);
  assert.equal(isSafeSourceUrl("javascript:alert(1)"), false);
  assert.equal(isSafeSourceUrl(undefined), false);
});

test("safeRefs keeps field paths and source URLs verbatim, ignoring malformed entries", () => {
  const refs = [
    { field_path: "repository.archived", source_api_url: "https://api.github.com/repos/a/b" },
    { field_path: "", source_api_url: "https://api.github.com/repos/a/b" },
    null,
    { field_path: "activity.commits.status" },
  ];
  assert.deepEqual(safeRefs(refs), [
    { field_path: "repository.archived", source_api_url: "https://api.github.com/repos/a/b" },
    { field_path: "activity.commits.status", source_api_url: "" },
  ]);
  assert.deepEqual(safeRefs(undefined), []);
});

test("partialNotice reads the backend partial flag, unavailable sections, and verbatim statement", () => {
  const statement =
    "This investigation is marked partial; some sections could not be fully collected: readme";
  const evidence = {
    partial: true,
    unavailable_sections: ["readme", "languages"],
    assessment: {
      limitations: [
        { id: "partial_investigation", statement },
        { id: "other", statement: "Other limitation" },
      ],
    },
  };
  assert.deepEqual(partialNotice(evidence), {
    partial: true,
    sections: ["readme", "languages"],
    statement,
  });
  assert.deepEqual(partialNotice({ partial: false, unavailable_sections: [] }), {
    partial: false,
    sections: [],
    statement: "",
  });
});

test("rawEvidence preserves raw fields while omitting only the assessment key", () => {
  const evidence = {
    repository: { owner: "psf", repo: "requests" },
    activity: { commits: { status: "ok" } },
    partial: false,
    assessment: { summary: { statement: "Neutral summary" } },
  };
  const raw = rawEvidence(evidence);
  assert.deepEqual(raw, {
    repository: { owner: "psf", repo: "requests" },
    activity: { commits: { status: "ok" } },
    partial: false,
  });
  assert.ok(!("assessment" in raw));
  assert.deepEqual(rawEvidence(undefined), {});
});

// Backend-accepted spellings, including case, path variations, unusual valid names,
// and backend leniency that identity comparison must mirror.
const BACKEND_ACCEPTED = [
  ["https://github.com/psf/requests", "psf/requests"],
  ["https://www.github.com/psf/requests", "psf/requests"],
  ["https://github.com/psf/requests/", "psf/requests"],
  ["https://github.com/PSF/Requests.git", "psf/requests"],
  ["https://www.github.com/PSF/Requests.git/", "psf/requests"],
  ["HTTPS://github.com/psf/requests", "psf/requests"],
  ["https://github.com/psf/requests//", "psf/requests"],
  ["https://github.com//psf/requests", "psf/requests"],
  ["https://github.com/psf//requests", "psf/requests"],
  ["https://github.com/psf/requests?", "psf/requests"],
  ["https://github.com/psf/requests#", "psf/requests"],
  ["https://github.com/psf/.", "psf/."],
  ["https://github.com/psf/..", "psf/.."],
  ["https://github.com/./requests", "./requests"],
  ["https://github.com/a/b", "a/b"],
  ["https://github.com/0-org/my.repo_name-1", "0-org/my.repo_name-1"],
  ["https://github.com/org.name/repo..name", "org.name/repo..name"],
  ["https://github.com/under_score/UPPER.CASE", "under_score/upper.case"],
  ["  https://github.com/psf/requests  ", "psf/requests"],
  ["https://github.com/psf/re\tquests", "psf/requests"],
];

// Backend-rejected inputs: no identity may be produced or matched.
const BACKEND_REJECTED = [
  "",
  "not-a-url",
  "http://github.com/psf/requests",
  "javascript:alert(1)",
  "//github.com/psf/requests",
  "https://github.com.evil.example/psf/requests",
  "https://evil.github.com/psf/requests",
  "https://api.github.com/psf/requests",
  "https://github.com:443/psf/requests",
  "https://user:pass@github.com/psf/requests",
  "https://user@github.com/psf/requests",
  "https://github.com/psf/requests/issues",
  "https://github.com/psf/requests/tree/main",
  "https://github.com/psf/requests?tab=readme",
  "https://github.com/psf/requests#readme",
  "https://github.com/psf/requests?#x",
  "https://github.com/psf",
  "https://github.com/orgs/python",
  "https://github.com/users/psf",
  "https://github.com/settings/profile",
  "https://github.com/login",
  "https://github.com/psf/../requests",
  "https://github.com/psf/bad name",
  "https://github.com/psf/repo@evil",
  "https://github.com/psf/.git",
  "https://github.com/psf/re quests",
  null,
  123,
];

// Strict hyperlink allowlist: canonical HTTPS GitHub repo URLs only.
const SAFE_LINKS = [
  "https://github.com/psf/requests",
  "https://www.github.com/psf/requests",
  "https://github.com/PSF/Requests.git/",
  "https://github.com/0-org/my.repo_name-1",
  "https://github.com/under_score/UPPER.CASE",
];

const UNSAFE_LINKS = [
  "HTTPS://github.com/psf/requests",
  "https://github.com/psf/requests//",
  "https://github.com//psf/requests",
  "https://github.com/psf//requests",
  "https://github.com/psf/.",
  "https://github.com/psf/..",
  "https://github.com/./requests",
  "https://github.com/psf/requests?",
  "https://github.com/psf/requests#",
  " https://github.com/psf/requests ",
  "http://github.com/psf/requests",
  "javascript:alert(1)",
  "//github.com/psf/requests",
  "https://github.com.evil.example/psf/requests",
  "https://evil.github.com/psf/requests",
  "https://github.com:443/psf/requests",
  "https://user:pass@github.com/psf/requests",
  "https://github.com/psf/requests/issues",
  "https://github.com/psf/bad name",
  "https://github.com/psf/.git",
  "https://github.com/psf/re\tquests",
  "https://github.com/orgs/python",
  "",
  null,
  123,
];

test("normalizeGithubRepoIdentity matches expected canonical identities", () => {
  for (const [url, expected] of BACKEND_ACCEPTED) {
    assert.equal(normalizeGithubRepoIdentity(url), expected, String(url));
  }
  for (const url of BACKEND_REJECTED) {
    assert.equal(normalizeGithubRepoIdentity(url), null, String(url));
  }
});

test("isSameInvestigationTarget compares normalized identities without using the input field", () => {
  const evidence = {
    repository: {
      owner: "psf",
      repo: "requests",
      url: "https://github.com/psf/requests",
    },
  };
  assert.equal(
    isSameInvestigationTarget("https://www.github.com/PSF/Requests.git/", evidence),
    true
  );
  assert.equal(isSameInvestigationTarget("HTTPS://github.com/psf/requests//", evidence), true);
  assert.equal(isSameInvestigationTarget("https://github.com/psf/other", evidence), false);
  assert.equal(isSameInvestigationTarget("https://evil.example/psf/requests", evidence), false);
  assert.equal(isSameInvestigationTarget("https://user@github.com/psf/requests", evidence), false);
  assert.equal(isSameInvestigationTarget("https://github.com/psf/requests/issues", evidence), false);
  assert.equal(isSameInvestigationTarget("", evidence), false);
  assert.equal(isSameInvestigationTarget("https://github.com/psf/requests", {}), false);
  assert.equal(isSameInvestigationTarget("https://github.com/psf/requests", null), false);
});

test("investigationTarget reads identity exclusively from the backend response", () => {
  const evidence = {
    repository: {
      owner: "psf",
      repo: "requests",
      url: "https://github.com/psf/requests",
    },
    assessment: { collected_at: "2024-05-01T00:00:00+00:00" },
  };
  assert.deepEqual(investigationTarget(evidence), {
    owner: "psf",
    repo: "requests",
    url: "https://github.com/psf/requests",
    collectedAt: "2024-05-01T00:00:00+00:00",
  });
  assert.deepEqual(investigationTarget(null), {
    owner: "",
    repo: "",
    url: "",
    collectedAt: "",
  });
  assert.deepEqual(investigationTarget({ repository: "bad", assessment: 42 }), {
    owner: "",
    repo: "",
    url: "",
    collectedAt: "",
  });
});

test("visibleLimitations drops the duplicated partial statement only when the notice is shown", () => {
  const limitations = [
    { id: "partial_investigation", statement: "Partial statement" },
    { id: "other", statement: "Other limitation" },
  ];
  assert.deepEqual(visibleLimitations(limitations, true), [
    { id: "other", statement: "Other limitation" },
  ]);
  assert.deepEqual(visibleLimitations(limitations, false), limitations);
  assert.deepEqual(visibleLimitations(undefined, true), []);
});

const BACKEND_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../backend");
const PYTHON_PARITY_SCRIPT = [
  "import json, sys",
  "sys.path.insert(0, sys.argv[1])",
  "from app.services.repo_url import parse_github_repo_url",
  "urls = json.loads(sys.argv[2])",
  "print(json.dumps([None if parse_github_repo_url(u)[0] is None else",
  "  (parse_github_repo_url(u)[0].owner.lower() + '/' + parse_github_repo_url(u)[0].repo.lower())",
  "  for u in urls]))",
].join("\n");

function backendIdentifiers(urls) {
  const stdout = execFileSync(
    "python",
    ["-c", PYTHON_PARITY_SCRIPT, BACKEND_DIR, JSON.stringify(urls)],
    { encoding: "utf8" }
  );
  return JSON.parse(stdout);
}

test("regression: backend-accepted URLs produce matching frontend identities", (t) => {
  let backend;
  try {
    backend = backendIdentifiers(BACKEND_ACCEPTED.map(([url]) => url));
  } catch (err) {
    if (err.code === "ENOENT") {
      t.skip("Python is unavailable; backend parity check skipped.");
      return;
    }
    throw err;
  }
  for (let i = 0; i < BACKEND_ACCEPTED.length; i += 1) {
    const [url, expected] = BACKEND_ACCEPTED[i];
    assert.equal(backend[i], expected, `backend: ${String(url)}`);
    assert.equal(normalizeGithubRepoIdentity(url), expected, `frontend: ${String(url)}`);
    const [owner, repo] = expected.split("/");
    assert.equal(
      isSameInvestigationTarget(url, {
        repository: { owner, repo, url: `https://github.com/${owner}/${repo}` },
      }),
      true,
      `identity match: ${String(url)}`
    );
  }
});

test("regression: backend-rejected URLs do not produce matching identities", (t) => {
  let backend;
  try {
    backend = backendIdentifiers(BACKEND_REJECTED);
  } catch (err) {
    if (err.code === "ENOENT") {
      t.skip("Python is unavailable; backend parity check skipped.");
      return;
    }
    throw err;
  }
  const evidence = {
    repository: { owner: "psf", repo: "requests", url: "https://github.com/psf/requests" },
  };
  for (let i = 0; i < BACKEND_REJECTED.length; i += 1) {
    const url = BACKEND_REJECTED[i];
    assert.equal(backend[i], null, `backend: ${String(url)}`);
    assert.equal(normalizeGithubRepoIdentity(url), null, `frontend: ${String(url)}`);
    assert.equal(isSameInvestigationTarget(url, evidence), false, `no match: ${String(url)}`);
  }
});

test("regression: unsafe URLs never become clickable links", () => {
  for (const url of SAFE_LINKS) {
    assert.equal(isSafeRepoUrl(url), true, String(url));
  }
  for (const url of UNSAFE_LINKS) {
    assert.equal(isSafeRepoUrl(url), false, String(url));
  }
});
