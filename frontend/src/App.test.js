import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { after, before, test } from "node:test";

import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const RUNTIME_ID = "\0virtual:test-react-runtime";
const REACT_ID = "\0virtual:test-react";

/** Public Vite SSR plugin: swaps App.jsx's react hook import for a thin wrapper
 * whose hook functions read a per-test override from a plain runtime object.
 * No React private internals or extra dependencies are used.
 */
const testReactPlugin = {
  name: "test-react-state-injection",
  enforce: "pre",
  resolveId(source) {
    if (source === "virtual:test-react-runtime") return RUNTIME_ID;
    if (source === "virtual:test-react") return REACT_ID;
    return null;
  },
  load(id) {
    if (id === RUNTIME_ID) {
      return "export const runtime = { React: null, override: null };";
    }
    if (id === REACT_ID) {
      return [
        'import { runtime } from "virtual:test-react-runtime";',
        "export function useState(initial) {",
        "  return runtime.override ? runtime.override.useState(initial) : runtime.React.useState(initial);",
        "}",
        "export function useEffect(effect, deps) {",
        "  return runtime.override ? runtime.override.useEffect(effect, deps) : runtime.React.useEffect(effect, deps);",
        "}",
        "export function useRef(initial) {",
        "  return runtime.override ? runtime.override.useRef(initial) : runtime.React.useRef(initial);",
        "}",
      ].join("\n");
    }
    return null;
  },
  transform(code, id) {
    if (id.endsWith("/src/App.jsx")) {
      return code.replace(
        /(import\s*\{[^}]*\buseState\b[^}]*\}\s*from\s*)(["'])react\2/,
        '$1$2virtual:test-react$2'
      );
    }
    return null;
  },
};

let server;
let App;
let runtime;

before(async () => {
  server = await createServer({
    plugins: [testReactPlugin],
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
  });
  ({ runtime } = await server.ssrLoadModule("virtual:test-react-runtime"));
  runtime.React = React;
  ({ default: App } = await server.ssrLoadModule("/src/App.jsx"));
});

after(async () => {
  if (server) {
    await server.close();
  }
});

const REPORT_EVIDENCE = {
  partial: false,
  unavailable_sections: [],
  repository: { owner: "psf", repo: "requests", url: "https://github.com/psf/requests" },
  assessment: {
    collected_at: "2026-12-25T00:00:00+00:00",
    summary: { statement: "Observable evidence snapshot.", indicator_ids: [] },
    facts: [],
    indicators: [],
    assumptions: [],
    limitations: [],
  },
};

const HISTORY_ITEMS = [
  {
    snapshot_id: 7,
    created_at: "2024-01-02T00:00:00+00:00",
    repo_owner: "psf",
    repo_name: "requests",
    target_owner: "psf",
    target_repo: "requests",
    repo_url: "https://github.com/psf/requests",
  },
];

const AUTH_STATE = { status: "ok", user: { id: 7, username: "test_user", is_admin: false }, csrf_token: "test-csrf-token" };

/** Render App once with injected hook state. This verifies conditional rendering
 * only; it is NOT real browser interaction or event-driven state testing.
 */
function renderWithState(url, investigation, options = {}) {
  const history = options.history || { status: "ok", items: HISTORY_ITEMS, error: null };
  const openedSnapshot = options.openedSnapshot || { status: "idle", data: null, error: null, snapshotId: null };
  const compareSelection = options.compareSelection || { leftId: "", rightId: "" };
  const comparison = options.comparison || { status: "idle", data: null, error: null };
  const view = options.view || "landing";
  const auth = options.auth || AUTH_STATE;
  const states = [
    { status: "ok", data: { service: "digital-archaeologist-api" }, error: null },
    url,
    { status: "idle", data: null, error: null },
    investigation,
    history,
    openedSnapshot,
    compareSelection,
    comparison,
    view,
    auth,
  ];
  let index = 0;
  runtime.override = {
    useState: () => [states[index++], () => {}],
    useEffect: () => {},
  useRef: (initialValue) => ({ current: initialValue }),
  };
  try {
    return renderToStaticMarkup(App());
  } finally {
    runtime.override = null;
  }
}

function okInvestigation() {
  return { status: "ok", data: REPORT_EVIDENCE, error: null };
}

const API_BASE_URL = (process.env.VITE_API_BASE_URL || "http://127.0.0.1:5000").replace(/\/$/, "");

function renderInteractive(initialStates, options = {}) {
  const states = initialStates.map((value) => value);
  const refs = Array.isArray(options.refs) ? options.refs.map((v) => ({ current: v })) : [];
  let stateIndex = 0;
  let refIndex = 0;
  let tree;
  let effects = null;

  function setAt(i, value) {
    const next = typeof value === "function" ? value(states[i]) : value;
    if (Object.is(next, states[i])) return;
    states[i] = next;
    render();
  }

  function render() {
    stateIndex = 0;
    refIndex = 0;
    const collected = [];
    runtime.override = {
      useState: () => {
        const i = stateIndex++;
        return [states[i], (value) => setAt(i, value)];
      },
      useRef: (initialValue) => {
        const i = refIndex++;
        if (!refs[i]) refs[i] = { current: initialValue };
        return refs[i];
      },
      useEffect: (effect) => { collected.push(effect); },
    };
    try {
      tree = App();
    } finally {
      runtime.override = null;
    }
    if (effects === null) effects = collected;
  }

  render();
  return {
    getTree: () => tree,
    getStates: () => states,
    getRefs: () => refs,
    runInitialEffects: () => effects.forEach((effect) => effect()),
  };
}

function walkElements(node, visit) {
  if (node == null || typeof node === "boolean") return;
  if (Array.isArray(node)) {
    for (const item of node) walkElements(item, visit);
    return;
  }
  if (typeof node === "string" || typeof node === "number") return;
  if (typeof node === "object" && node.props) {
    visit(node);
    walkElements(node.props.children, visit);
  }
}

function findElements(node, predicate) {
  const found = [];
  walkElements(node, (el) => {
    if (predicate(el)) found.push(el);
  });
  return found;
}

function findElement(node, predicate) {
  return findElements(node, predicate)[0] || null;
}

function baseCompareStates(overrides = {}) {
  const base = [
    { status: "ok", data: { service: "digital-archaeologist-api" }, error: null }, // health
    "", // url
    { status: "idle", data: null, error: null }, // validation
    { status: "idle", data: null, error: null }, // investigation
    {
      status: "ok",
      items: [
        { snapshot_id: 1, created_at: "2024-01-01T00:00:00+00:00", repo_owner: "psf", repo_name: "requests", target_owner: "psf", target_repo: "requests" },
        { snapshot_id: 2, created_at: "2024-01-02T00:00:00+00:00", repo_owner: "psf", repo_name: "requests", target_owner: "psf", target_repo: "requests" },
        { snapshot_id: 3, created_at: "2024-01-03T00:00:00+00:00", repo_owner: "other", repo_name: "repo", target_owner: "other", target_repo: "repo" },
      ],
      error: null,
    }, // history
    { status: "idle", data: null, error: null, snapshotId: null }, // openedSnapshot
    { leftId: "", rightId: "" }, // compareSelection
    { status: "idle", data: null, error: null }, // comparison
    "workspace", // view
    AUTH_STATE, // auth
  ];
  return base.map((value, index) => (Object.prototype.hasOwnProperty.call(overrides, index) ? overrides[index] : value));
}

test("initial page preserves health and URL validation and adds the investigation action", () => {
  const html = renderToStaticMarkup(React.createElement(App));
  assert.match(html, /Open a case/);
  assert.match(html, /Start a repository investigation/);
  assert.match(html, /Check link/);
  assert.match(html, /New case/);
  assert.match(html, /Open investigation/);
  assert.match(html, /Open case archive/);
  assert.match(html, /Case archive/);
  assert.match(html, /Saved reports and comparisons|saved report/i);
  assert.doesNotMatch(html, /No investigation yet/);
  assert.doesNotMatch(html, /Back to investigation/);
  assert.doesNotMatch(html, /Repository report/);
  assert.match(html, /Digital Archaeologist/);
  // Removed development/system-status UI
  assert.doesNotMatch(html, /Local connection/);
  assert.doesNotMatch(html, /System status/i);
  assert.doesNotMatch(html, /API status/i);
  assert.doesNotMatch(html, /API base/i);
  assert.doesNotMatch(html, /127\.0\.0\.1|localhost/i);
  assert.doesNotMatch(html, /digital-archaeologist-api/);
  assert.doesNotMatch(html, /Milestone\s*6C|Milestone\s*6D|Phase\s*1/i);
  assert.doesNotMatch(html, /in this phase/);
  assert.doesNotMatch(html, /Investigating\.\.\./);
});

test("URL input onChange updates url through setUrl without touching investigation state", () => {
  const source = readFileSync(new URL("./App.jsx", import.meta.url), "utf8");
  assert.match(source, /onChange=\{\(e\) => setUrl\(e\.target\.value\)\}/);
  const handleInvestigate = source.match(/async function handleInvestigate\([\s\S]*?\n  \}/)?.[0];
  assert.ok(handleInvestigate, "expected handleInvestigate to exist");
  const outsideInvestigate = source
    .replace(handleInvestigate, "")
    .replace(/const \[investigation, setInvestigation\] = useState\([^;]*\);/, "");
  assert.doesNotMatch(outsideInvestigate, /setInvestigation/);
});

test("keeps the previous report visible and shows a neutral notice when the input differs", () => {
  const html = renderWithState("https://github.com/psf/other", okInvestigation(), { view: "workspace" });
  assert.match(html, /Different link:/);
  assert.match(html, /\(psf\/requests\)/);
  assert.match(html, /Repository checked/);
  assert.match(html, /<code class="assessment-target-name">psf\/requests<\/code>/);
  assert.match(html, /Observable evidence snapshot\./);
  assert.match(html, /Back to investigation/);
});

test("does not show a mismatch notice for equivalent URL spellings or an empty input", () => {
  for (const typed of ["https://www.github.com/PSF/Requests.git/", ""]) {
    const html = renderWithState(typed, okInvestigation(), { view: "workspace" });
    assert.doesNotMatch(html, /Different link:/);
    assert.match(html, /<code class="assessment-target-name">psf\/requests<\/code>/);
    assert.match(html, /Observable evidence snapshot\./);
  }
});

test("shows a neutral mismatch notice for invalid or unsafe typed URLs without erasing the report", () => {
  for (const typed of [
    "not-a-url",
    "https://user@github.com/psf/requests",
    "https://github.com.evil.example/psf/requests",
  ]) {
    const html = renderWithState(typed, okInvestigation(), { view: "workspace" });
    assert.match(html, /Different link:/);
    assert.match(html, /<code class="assessment-target-name">psf\/requests<\/code>/);
    assert.doesNotMatch(html, /Invalid URL|invalid repo url/i);
  }
});

test("renders fork lineage section in investigation report when fork evidence is present", () => {
  const html = renderWithState("https://github.com/psf/requests", {
    status: "ok",
    error: null,
    data: {
      ...REPORT_EVIDENCE,
      forks: {
        status: "ok",
        source_api_url: "https://api.github.com/repos/psf/requests/forks?per_page=30&sort=newest",
        pages_fetched: 1,
        truncated: false,
        items: [
          {
            owner: "alice",
            repo: "requests",
            full_name: "alice/requests",
            url: "https://github.com/alice/requests",
            source_api_url: "https://api.github.com/repos/alice/requests",
            created_at: "2024-01-01T00:00:00Z",
            pushed_at: "2024-02-01T00:00:00Z",
            archived: false,
          },
        ],
      },
    },
    }, { view: "workspace" });
  assert.match(html, /Direct fork lineage/);
  assert.match(html, /alice\/requests/);
  assert.doesNotMatch(html, /successor|revival candidate|better maintained/i);
});

test("renders saved history list and opens a saved snapshot report without implying a new investigation", () => {
  const html = renderWithState("", { status: "idle", data: null, error: null }, {
    view: "workspace",
    history: { status: "ok", items: HISTORY_ITEMS, error: null },
    openedSnapshot: {
      status: "ok",
      snapshotId: 7,
      error: null,
      data: {
        snapshot_id: 7,
        saved_at: "2024-01-02T00:00:00+00:00",
        report: {
          ...REPORT_EVIDENCE,
          assessment: {
            ...REPORT_EVIDENCE.assessment,
            summary: { statement: "Saved snapshot report.", indicator_ids: [] },
          },
        },
      },
    },
  });

  assert.match(html, /Saved reports/);
  assert.match(html, /psf\/requests/);
  assert.match(html, /Saved copy/);
  assert.match(html, /#7/);
  assert.match(html, /Opened|Open report/);
  assert.match(html, /Saved report/);
  assert.match(html, /saved copy, not a new check/);
  assert.match(html, /Saved snapshot report\./);
  assert.doesNotMatch(html, /Collecting evidence/);
});

test("shows saved snapshot save warning and history empty/error states", () => {
  const warningHtml = renderWithState("", {
    status: "ok",
    error: null,
    data: {
      ...REPORT_EVIDENCE,
      saved: false,
      snapshot_id: null,
      save_warning: "Investigation completed, but this report was not saved to history. Saved history is temporarily unavailable.",
    },
  }, { view: "workspace" });
  assert.match(warningHtml, /Not saved:/);
  assert.match(warningHtml, /not saved to history\. Saved history is temporarily unavailable\./);

  const emptyHtml = renderWithState("", { status: "idle", data: null, error: null }, {
    view: "workspace",
    history: { status: "ok", items: [], error: null },
  });
  assert.match(emptyHtml, /No saved reports yet/);

  const errorHtml = renderWithState("", { status: "idle", data: null, error: null }, {
    view: "workspace",
    history: {
      status: "error",
      items: [],
      error: "Saved investigation history is temporarily unavailable. Your current report is still viewable.",
      internalError: "Saved investigation history could not be loaded.",
    },
  });
  assert.match(errorHtml, /Could not load saved reports/);
  assert.ok(errorHtml.includes('Saved investigation history is temporarily unavailable. Your current report is still viewable.'));
  assert.match(errorHtml, /Refresh history/);
  assert.doesNotMatch(errorHtml, /Saved investigation history could not be loaded\./);
  assert.doesNotMatch(errorHtml, /history_unavailable|PyMySQL|Traceback|ECONNREFUSED/i);

  const missingHtml = renderWithState("", { status: "idle", data: null, error: null }, {
    view: "workspace",
    openedSnapshot: {
      status: "error",
      snapshotId: 99,
      data: null,
      error: "Saved investigation snapshot was not found.",
    },
  });
  assert.match(missingHtml, /Could not open saved report/);
  assert.match(missingHtml, /snapshot was not found/);
});


test("keeps current investigation report visible when saved history is unavailable", () => {
  const html = renderWithState("https://github.com/psf/requests", okInvestigation(), {
    view: "workspace",
    history: {
      status: "error",
      items: [],
      error: "Saved investigation history is temporarily unavailable. Your current report is still viewable.",
      internalError: "Saved investigation history could not be loaded.",
    },
  });
  assert.ok(html.includes('Saved investigation history is temporarily unavailable. Your current report is still viewable.'));
  assert.match(html, /Refresh history/);
  assert.match(html, /Latest check/);
  assert.match(html, /Observable evidence snapshot\./);
  assert.doesNotMatch(html, /Saved investigation history could not be loaded\./);
});


function investigationStates(url = "", investigation = { status: "idle", data: null, error: null }) {
  return [
    { status: "ok", data: { service: "digital-archaeologist-api" }, error: null }, // health
    url,
    { status: "idle", data: null, error: null }, // validation
    investigation,
    { status: "ok", items: HISTORY_ITEMS, error: null }, // history
    { status: "idle", data: null, error: null, snapshotId: null }, // openedSnapshot
    { leftId: "", rightId: "" }, // compareSelection
    { status: "idle", data: null, error: null }, // comparison
    "landing", // view
    AUTH_STATE, // auth
  ];
}

function findOpenInvestigationButton(tree) {
  return findElement(
    tree,
    (el) =>
      el.type === "button" &&
      /Open investigation|Opening case/.test(String(el.props?.children || ""))
  );
}

function mockJsonResponse(body, { ok = true, status = 200 } = {}) {
  return {
    ok,
    status,
    headers: { get: (name) => (String(name).toLowerCase() === "content-type" ? "application/json" : null) },
    json: async () => body,
  };
}

function investigationPostCalls(fetchMock) {
  return fetchMock.mock.calls.filter(({ arguments: [url, options] }) =>
    String(url).endsWith("/api/investigations") &&
    String(options?.method || "GET").toUpperCase() === "POST"
  );
}

function findUrlInput(tree) {
  return findElement(tree, (el) => el.type === "input" && el.props?.id === "repo-url");
}

function findBackToInvestigationButton(tree) {
  return findElement(
    tree,
    (el) => el.type === "button" && String(el.props?.children || "").includes("Back to investigation")
  );
}

function returnToLanding(view) {
  const back = findBackToInvestigationButton(view.getTree());
  assert.ok(back, "expected back-to-investigation button");
  back.props.onClick();
}

test("blocks duplicate in-progress investigation for equivalent repository URLs", async (t) => {
  let resolveFirst;
  const firstPromise = new Promise((resolve) => { resolveFirst = resolve; });
  const fetchMock = t.mock.method(globalThis, "fetch", async (url) => {
    if (String(url).includes("/api/investigations/validate")) {
      return mockJsonResponse({}, { ok: false, status: 400 });
    }
    if (String(url).includes("limit=20")) {
      return mockJsonResponse({ items: [] });
    }
    await firstPromise;
    return mockJsonResponse({ ...REPORT_EVIDENCE, saved: true, snapshot_id: 1 });
  });

  const view = renderInteractive(investigationStates("https://github.com/psf/requests"));
  const button = findOpenInvestigationButton(view.getTree());
  assert.ok(button, "expected open investigation button");
  assert.equal(button.props.disabled, false);

  const first = button.props.onClick({ preventDefault() {} });
  assert.equal(view.getStates()[3].status, "loading");
  assert.equal(view.getStates()[8], "workspace");
  assert.equal(investigationPostCalls(fetchMock).length, 1);
  assert.deepEqual([...view.getRefs()[0].current.keys], ["psf/requests"]);

  // Equivalent URL spelling must be treated as the same repository while loading.
  const duplicateView = renderInteractive(
    investigationStates("https://github.com/PSF/Requests.git", { status: "loading", data: null, error: null }),
    { refs: [{ keys: new Set(["psf/requests"]), latestRequestId: 1 }] }
  );
  const duplicateButton = findOpenInvestigationButton(duplicateView.getTree());
  assert.equal(duplicateButton.props.disabled, true, "same in-progress repo should be disabled");
  duplicateButton.props.onClick({ preventDefault() {} });
  await Promise.resolve();
  assert.equal(investigationPostCalls(fetchMock).length, 1, "duplicate in-progress request should not be sent");

  resolveFirst();
  await first;
  assert.equal(view.getStates()[3].status, "ok");
  assert.equal(view.getRefs()[0].current.keys.size, 0);
  returnToLanding(view);
  assert.equal(findOpenInvestigationButton(view.getTree()).props.disabled, false);
});

test("same repository can be investigated again after previous request finishes", async (t) => {
  const savedIds = [];
  const fetchMock = t.mock.method(globalThis, "fetch", async (url) => {
    if (String(url).includes("/api/investigations/validate")) {
      return mockJsonResponse({}, { ok: false, status: 400 });
    }
    if (String(url).includes("limit=20")) {
      return mockJsonResponse({ items: [] });
    }
    const snapshotId = savedIds.length === 0 ? 1 : 2;
    savedIds.push(snapshotId);
    return mockJsonResponse({ ...REPORT_EVIDENCE, saved: true, snapshot_id: snapshotId });
  });

  const view = renderInteractive(investigationStates("https://github.com/psf/requests"));
  const firstButton = findOpenInvestigationButton(view.getTree());
  await firstButton.props.onClick({ preventDefault() {} });
  assert.equal(view.getStates()[3].status, "ok");
  assert.equal(view.getRefs()[0].current.keys.size, 0);
  assert.equal(investigationPostCalls(fetchMock).length, 1);

  // Equivalent URL spelling after completion should create a new snapshot.
  returnToLanding(view);
  findUrlInput(view.getTree()).props.onChange({ target: { value: "https://github.com/PSF/Requests.git" } });
  const secondButton = findOpenInvestigationButton(view.getTree());
  await secondButton.props.onClick({ preventDefault() {} });
  assert.equal(view.getStates()[3].status, "ok");
  assert.equal(view.getStates()[3].data.snapshot_id, 2);
  assert.deepEqual(savedIds, [1, 2], "new snapshot should be allowed after completion");
  assert.equal(investigationPostCalls(fetchMock).length, 2);
  assert.equal(view.getRefs()[0].current.keys.size, 0);
});

test("different repositories can be investigated independently", async (t) => {
  const pending = new Map();
  const fetchMock = t.mock.method(globalThis, "fetch", async (url, options) => {
    if (String(url).endsWith("/api/investigations") && String(options?.method || "GET").toUpperCase() === "POST") {
      const targetUrl = JSON.parse(options.body).url;
      await new Promise((resolve) => pending.set(targetUrl, resolve));
      const snapshotId = targetUrl.toLowerCase().includes("requests") ? 1 : 2;
      return mockJsonResponse({ ...REPORT_EVIDENCE, saved: true, snapshot_id: snapshotId });
    }
    if (String(url).includes("limit=20")) {
      return mockJsonResponse({ items: [] });
    }
    return mockJsonResponse({}, { ok: false, status: 400 });
  });

  const view = renderInteractive(investigationStates("https://github.com/psf/requests"));
  const firstButton = findOpenInvestigationButton(view.getTree());
  const first = firstButton.props.onClick({ preventDefault() {} });
  assert.deepEqual([...view.getRefs()[0].current.keys], ["psf/requests"]);

  // Switch URL to a different repository while the first is still loading.
  returnToLanding(view);
  findUrlInput(view.getTree()).props.onChange({ target: { value: "https://github.com/pallets/flask" } });
  const secondButton = findOpenInvestigationButton(view.getTree());
  assert.equal(secondButton.props.disabled, false, "different repo should not be disabled");
  assert.equal(String(secondButton.props.children), "Open investigation");

  const second = secondButton.props.onClick({ preventDefault() {} });
  assert.equal(investigationPostCalls(fetchMock).length, 2);
  assert.deepEqual([...view.getRefs()[0].current.keys].sort(), ["pallets/flask", "psf/requests"]);

  // The newer request's result must not be overwritten by the older one finishing later.
  assert.ok(pending.has("https://github.com/pallets/flask"));
  pending.get("https://github.com/pallets/flask")();
  await second;
  assert.equal(view.getStates()[3].data.snapshot_id, 2);
  assert.equal(view.getRefs()[0].current.keys.size, 1);

  pending.get("https://github.com/psf/requests")();
  await first;
  assert.equal(view.getStates()[3].data.snapshot_id, 2);
  assert.equal(view.getRefs()[0].current.keys.size, 0);
});

test("new investigation opens workspace at the top without affecting saved report opening", async (t) => {
  const scrollCalls = [];
  const previousWindow = globalThis.window;
  globalThis.window = { scrollTo: (...args) => scrollCalls.push(args) };
  t.after(() => { globalThis.window = previousWindow; });

  const fetchMock = t.mock.method(globalThis, "fetch", async (url, options) => {
    if (String(url).includes("/api/investigations/validate")) {
      return mockJsonResponse({}, { ok: false, status: 400 });
    }
    if (String(url).endsWith("/api/investigations/7")) {
      return mockJsonResponse({ snapshot_id: 7, report: REPORT_EVIDENCE });
    }
    if (String(url).includes("limit=20")) {
      return mockJsonResponse({ items: HISTORY_ITEMS });
    }
    return mockJsonResponse({ ...REPORT_EVIDENCE, saved: true, snapshot_id: 9 });
  });

  const view = renderInteractive(investigationStates("https://github.com/psf/requests"));
  await findOpenInvestigationButton(view.getTree()).props.onClick({ preventDefault() {} });
  assert.equal(view.getStates()[8], "workspace");
  assert.equal(view.getStates()[3].status, "ok");
  assert.deepEqual(scrollCalls, [[0, 0]], "new investigation should scroll to the top of the workspace");

  // Opening an existing saved report should not reset scroll away from the saved section.
  const savedStates = investigationStates("", okInvestigation());
  savedStates[8] = "workspace";
  const savedView = renderInteractive(savedStates);
  const openReport = findElement(
    savedView.getTree(),
    (el) => el.type === "button" && String(el.props?.children || "") === "Open report"
  );
  assert.ok(openReport, "expected Open report button");
  await openReport.props.onClick();
  assert.equal(savedView.getStates()[5].snapshotId, 7);
  assert.equal(savedView.getStates()[5].status, "ok");
  assert.deepEqual(scrollCalls, [[0, 0]], "opening a saved report should not scroll to top");
  assert.equal(investigationPostCalls(fetchMock).length, 1);
});

test("failed investigation surfaces error and allows the same repository to be retried", async (t) => {
  let fail = true;
  const fetchMock = t.mock.method(globalThis, "fetch", async (url) => {
    if (String(url).includes("/api/investigations/validate")) {
      return mockJsonResponse({}, { ok: false, status: 400 });
    }
    if (String(url).includes("limit=20")) {
      return mockJsonResponse({ items: [] });
    }
    if (fail) {
      return mockJsonResponse({ error: { message: "Investigation could not be completed." } }, { ok: false, status: 500 });
    }
    return mockJsonResponse({ ...REPORT_EVIDENCE, saved: true, snapshot_id: 3 });
  });

  const view = renderInteractive(investigationStates("https://github.com/psf/requests"));
  await findOpenInvestigationButton(view.getTree()).props.onClick({ preventDefault() {} });
  assert.equal(view.getStates()[3].status, "error");
  assert.equal(view.getStates()[3].error, "Investigation could not be completed.");
  assert.equal(view.getRefs()[0].current.keys.size, 0);
  returnToLanding(view);
  assert.equal(findOpenInvestigationButton(view.getTree()).props.disabled, false);

  fail = false;
  await findOpenInvestigationButton(view.getTree()).props.onClick({ preventDefault() {} });
  assert.equal(view.getStates()[3].status, "ok");
  assert.equal(view.getStates()[3].data.snapshot_id, 3);
  assert.equal(investigationPostCalls(fetchMock).length, 2);
});

test("renders snapshot comparison result with changed/unchanged/not_recorded statuses", () => {
  const historyItems = [
    { snapshot_id: 1, created_at: "2024-01-01T00:00:00+00:00", repo_owner: "psf", repo_name: "requests", target_owner: "psf", target_repo: "requests" },
    { snapshot_id: 2, created_at: "2024-01-02T00:00:00+00:00", repo_owner: "psf", repo_name: "requests", target_owner: "psf", target_repo: "requests" },
  ];
  const comparison = {
    status: "ok",
    error: null,
    data: {
      repository: { identity: "psf/requests" },
      left_snapshot: { snapshot_id: 1 },
      right_snapshot: { snapshot_id: 2 },
      summary: { changed: 1, unchanged: 1, not_recorded: 1, total_fields: 3 },
      comparisons: [
        {
          field_id: "repository.pushed_at",
          label: "Repository pushed_at timestamp",
          status: "changed",
          left: { state: "recorded", value: "2024-01-01T00:00:00Z", evidence_refs: [{ field_path: "repository.pushed_at", source_api_url: "https://api.github.com/repos/psf/requests" }] },
          right: { state: "recorded", value: "2024-02-01T00:00:00Z", evidence_refs: [{ field_path: "repository.pushed_at", source_api_url: "https://api.github.com/repos/psf/requests" }] },
        },
        {
          field_id: "repository.archived",
          label: "Repository archived flag",
          status: "unchanged",
          left: { state: "recorded", value: false },
          right: { state: "recorded", value: false },
        },
        {
          field_id: "readme.present",
          label: "README present",
          status: "not_recorded",
          left: { state: "recorded", value: { present: true } },
          right: { state: "not_recorded", reason: "missing_section" },
        },
      ],
    },
  };

  const html = renderWithState("", { status: "idle", data: null, error: null }, {
    view: "workspace",
    history: { status: "ok", items: historyItems, error: null },
    compareSelection: { leftId: "1", rightId: "2" },
    comparison,
  });

  assert.match(html, /Compare saved reports/);
  assert.match(html, /Report comparison/);
  assert.match(html, /Changed/);
  assert.match(html, /No change/);
  assert.match(html, /Not available/);
  assert.match(html, /Repository pushed_at timestamp/);
  assert.match(html, /repository\.pushed_at/);
  assert.match(html, /missing_section/);
  assert.doesNotMatch(html, /Collecting evidence/);
});

test("shows comparison error state without affecting investigation report", () => {
  const html = renderWithState("https://github.com/psf/requests", okInvestigation(), {
    view: "workspace",
    history: { status: "ok", items: HISTORY_ITEMS, error: null },
    comparison: { status: "error", data: null, error: "Snapshots must belong to the same repository." },
  });
  assert.match(html, /Could not compare reports/);
  assert.match(html, /must belong to the same repository/);
  assert.match(html, /Latest check/);
  assert.match(html, /Observable evidence snapshot\./);
});

test("changing left snapshot clears incompatible right selection and stale comparison result", () => {
  const view = renderInteractive(baseCompareStates({
    6: { leftId: "1", rightId: "3" }, // incompatible (different repo)
    7: { status: "error", data: null, error: "Snapshots must belong to the same repository." },
  }));

  const leftSelect = findElement(view.getTree(), (el) => el.type === "select" && el.props?.value === "1");
  assert.ok(leftSelect, "expected left compare select");
  leftSelect.props.onChange({ target: { value: "2" } });

  assert.deepEqual(view.getStates()[6], { leftId: "2", rightId: "" });
  assert.deepEqual(view.getStates()[7], { status: "idle", data: null, error: null });
});

test("changing right selection clears stale comparison result", () => {
  const view = renderInteractive(baseCompareStates({
    6: { leftId: "1", rightId: "2" },
    7: { status: "ok", data: { repository: { identity: "psf/requests" }, comparisons: [], summary: { changed: 0, unchanged: 0, not_recorded: 0 } }, error: null },
  }));

  const selects = findElements(view.getTree(), (el) => el.type === "select");
  assert.equal(selects.length, 2);
  const rightSelect = selects[1];
  rightSelect.props.onChange({ target: { value: "1" } });

  assert.deepEqual(view.getStates()[6], { leftId: "1", rightId: "1" });
  assert.deepEqual(view.getStates()[7], { status: "idle", data: null, error: null });
});

test("invalid comparison selections are rejected without calling API", async (t) => {
  const fetchMock = t.mock.method(globalThis, "fetch", async () => {
    throw new Error("fetch should not be called");
  });

  // Missing selection
  const missing = renderInteractive(baseCompareStates({ 6: { leftId: "1", rightId: "" } }));
  const formMissing = findElement(missing.getTree(), (el) => el.type === "form" && findElement(el, (child) => child.type === "button" && String(child.props?.children).includes("Compare reports")));
  assert.ok(formMissing, "expected compare form");
  await formMissing.props.onSubmit({ preventDefault() {} });
  assert.equal(missing.getStates()[7].status, "error");
  assert.equal(missing.getStates()[7].error, "Choose two saved snapshots to compare.");
  assert.equal(fetchMock.mock.calls.length, 0);

  // Same snapshot
  const same = renderInteractive(baseCompareStates({ 6: { leftId: "1", rightId: "1" } }));
  const formSame = findElement(same.getTree(), (el) => el.type === "form" && findElement(el, (child) => child.type === "button" && String(child.props?.children).includes("Compare reports")));
  await formSame.props.onSubmit({ preventDefault() {} });
  assert.equal(same.getStates()[7].status, "error");
  assert.equal(same.getStates()[7].error, "Choose two different snapshots to compare.");
  assert.equal(fetchMock.mock.calls.length, 0);

  // Cross-repo (defensive; UI also constrains options)
  const cross = renderInteractive(baseCompareStates({ 6: { leftId: "1", rightId: "3" } }));
  const formCross = findElement(cross.getTree(), (el) => el.type === "form" && findElement(el, (child) => child.type === "button" && String(child.props?.children).includes("Compare reports")));
  await formCross.props.onSubmit({ preventDefault() {} });
  assert.equal(cross.getStates()[7].status, "error");
  assert.equal(cross.getStates()[7].error, "Snapshots must belong to the same repository.");
  assert.equal(fetchMock.mock.calls.length, 0);
});

test("valid comparison submission calls API and transitions loading to success", async (t) => {
  const payload = {
    repository: { identity: "psf/requests" },
    left_snapshot: { snapshot_id: 1 },
    right_snapshot: { snapshot_id: 2 },
    summary: { changed: 1, unchanged: 0, not_recorded: 0, total_fields: 1 },
    comparisons: [
      { field_id: "repository.pushed_at", label: "Repository pushed_at timestamp", status: "changed", left: { state: "recorded", value: "a" }, right: { state: "recorded", value: "b" } },
    ],
  };

  let resolveResponseText;
  const responseTextPromise = new Promise((resolve) => { resolveResponseText = resolve; });
  const fetchMock = t.mock.method(globalThis, "fetch", async () => ({
    ok: true,
    status: 200,
    headers: { get: (name) => (String(name).toLowerCase() === "content-type" ? "application/json" : null) },
    json: async () => JSON.parse(await responseTextPromise),
  }));

  const view = renderInteractive(baseCompareStates({ 6: { leftId: "1", rightId: "2" } }));
  const form = findElement(view.getTree(), (el) => el.type === "form" && findElement(el, (child) => child.type === "button" && String(child.props?.children).includes("Compare reports")));
  assert.ok(form, "expected compare form");

  const submitPromise = form.props.onSubmit({ preventDefault() {} });

  // Loading state is visible immediately after submit starts.
  assert.deepEqual(view.getStates()[7], { status: "loading", data: null, error: null });
  const loadingHtml = renderToStaticMarkup(view.getTree());
  assert.match(loadingHtml, /Comparing saved reports/);
  assert.match(loadingHtml, /This comparison uses only the saved reports\.|Comparing the two saved reports/);

  resolveResponseText(JSON.stringify(payload));
  await submitPromise;

  assert.equal(fetchMock.mock.calls.length, 1);
  const [calledUrl] = fetchMock.mock.calls[0].arguments;
  assert.equal(calledUrl, `${API_BASE_URL}/api/investigations/compare?left=1&right=2`);

  const finalState = view.getStates()[7];
  assert.equal(finalState.status, "ok");
  assert.equal(finalState.error, null);
  assert.equal(finalState.data?.repository?.identity, "psf/requests");

  const successHtml = renderToStaticMarkup(view.getTree());
  assert.match(successHtml, /Report comparison/);
  assert.match(successHtml, /Repository pushed_at timestamp/);
  assert.match(successHtml, /Changed/);
});

test("comparison submission surfaces API error state", async (t) => {
  const fetchMock = t.mock.method(globalThis, "fetch", async () => ({
    ok: false,
    status: 400,
    headers: { get: (name) => (String(name).toLowerCase() === "content-type" ? "application/json" : null) },
    json: async () => ({ error: { message: "Snapshots must belong to the same repository." } }),
  }));

  const view = renderInteractive(baseCompareStates({ 6: { leftId: "1", rightId: "2" } }));
  const form = findElement(view.getTree(), (el) => el.type === "form" && findElement(el, (child) => child.type === "button" && String(child.props?.children).includes("Compare reports")));
  await form.props.onSubmit({ preventDefault() {} });

  assert.equal(fetchMock.mock.calls.length, 1);
  const [calledUrl] = fetchMock.mock.calls[0].arguments;
  assert.equal(calledUrl, `${API_BASE_URL}/api/investigations/compare?left=1&right=2`);

  const finalState = view.getStates()[7];
  assert.equal(finalState.status, "error");
  assert.equal(finalState.data, null);
  assert.match(String(finalState.error), /Snapshots must belong to the same repository\.|Could not compare saved snapshots\./);

  const html = renderToStaticMarkup(view.getTree());
  assert.match(html, /Could not compare reports/);
  assert.match(html, /Snapshots must belong to the same repository\.|Could not compare saved snapshots\./);
});

test("shows clear error when saved snapshot response has missing or malformed report", () => {
  const missingReportHtml = renderWithState("", { status: "idle", data: null, error: null }, {
    view: "workspace",
    openedSnapshot: {
      status: "ok",
      snapshotId: 7,
      error: null,
      data: { snapshot_id: 7, saved_at: "2024-01-02T00:00:00+00:00", report: null },
    },
  });
  assert.match(missingReportHtml, /Saved report unavailable/);
  assert.match(missingReportHtml, /This saved report could not be shown because its saved data is missing or invalid\./);
  assert.doesNotMatch(missingReportHtml, /Saved snapshot report\./);

  const malformedReportHtml = renderWithState("", { status: "idle", data: null, error: null }, {
    view: "workspace",
    openedSnapshot: {
      status: "ok",
      snapshotId: 8,
      error: null,
      data: { snapshot_id: 8, report: [] },
    },
  });
  assert.match(malformedReportHtml, /Saved report unavailable/);
  assert.match(malformedReportHtml, /This saved report could not be shown because its saved data is missing or invalid\./);
});

test("anonymous visitors see the sign-in form and no private saved reports", () => {
  const anonymousAuth = { status: "ok", user: null, csrf_token: "" };
  const landingHtml = renderWithState("", { status: "idle", data: null, error: null }, { auth: anonymousAuth });
  assert.match(landingHtml, /Sign in to save and view your own investigations/);
  assert.match(landingHtml, /Sign in to your account/);
  assert.match(landingHtml, /Sign in to see your saved reports/);
  assert.doesNotMatch(landingHtml, /archive-preview-item|Saved 2\/1\/2024/);

  const workspaceHtml = renderWithState("", { status: "idle", data: null, error: null }, {
    view: "workspace",
    auth: anonymousAuth,
    history: { status: "ok", items: HISTORY_ITEMS, error: null },
  });
  assert.match(workspaceHtml, /Sign in to save investigations/);
  assert.doesNotMatch(workspaceHtml, /Refresh history/);
  assert.doesNotMatch(workspaceHtml, /Compare saved reports/);
  assert.doesNotMatch(workspaceHtml, /Open report/);
});

test("signed-in users see their username and can sign out", async (t) => {
  const fetchMock = t.mock.method(globalThis, "fetch", async (url, options) => {
    if (String(url).endsWith("/api/auth/logout")) {
      assert.equal(options.method, "POST");
      assert.equal(options.headers["X-CSRF-Token"], "test-csrf-token");
      return mockJsonResponse({ ok: true });
    }
    return mockJsonResponse({ items: [] });
  });

  const states = [...investigationStates("https://github.com/psf/requests")];
  states[8] = "workspace";
  const view = renderInteractive(states);
  assert.match(renderToStaticMarkup(view.getTree()), /Signed in as <code>test_user<\/code>/);
  assert.match(renderToStaticMarkup(view.getTree()), /Refresh history/);

  const signOut = findElement(view.getTree(), (el) => el.type === "button" && String(el.props?.children || "") === "Sign out");
  assert.ok(signOut, "expected Sign out button");
  await signOut.props.onClick();

  assert.equal(view.getStates()[9].user, null);
  assert.deepEqual(view.getStates()[4], { status: "idle", items: [], error: null });
  assert.equal(fetchMock.mock.callCount(), 1);
  assert.match(renderToStaticMarkup(view.getTree()), /Sign in to save and view your own investigations/);
});

test("session is loaded from /api/auth/me on mount and history is only requested when signed in", async (t) => {
  const anonymousFetch = t.mock.method(globalThis, "fetch", async (url) => {
    if (String(url).endsWith("/api/health")) return mockJsonResponse({ status: "ok" });
    if (String(url).endsWith("/api/auth/me")) return mockJsonResponse({ authenticated: false, user: null, csrf_token: "" });
    throw new Error(`unexpected request: ${url}`);
  });

  const anonymous = renderInteractive(investigationStates(""));
  anonymous.runInitialEffects();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(anonymous.getStates()[9].user, null);
  assert.equal(anonymous.getStates()[4].status, "idle");
  assert.deepEqual(anonymousFetch.mock.calls.map((c) => String(c.arguments[0]).split("/api/")[1]), ["health", "auth/me"]);
});
