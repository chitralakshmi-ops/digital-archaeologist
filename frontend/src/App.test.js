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

/** Render App once with injected hook state. This verifies conditional rendering
 * only; it is NOT real browser interaction or event-driven state testing.
 */
function renderWithState(url, investigation) {
  const states = [
    { status: "ok", data: { service: "digital-archaeologist-api" }, error: null },
    url,
    { status: "idle", data: null, error: null },
    investigation,
  ];
  let index = 0;
  runtime.override = {
    useState: () => [states[index++], () => {}],
    useEffect: () => {},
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

test("initial page preserves health and URL validation and adds the investigation action", () => {
  const html = renderToStaticMarkup(React.createElement(App));
  assert.match(html, /Local connection/);
  assert.match(html, /Check URL/);
  assert.match(html, /Awaiting target/);
  assert.match(html, /Investigate repository/);
  assert.match(html, /No investigation yet/);
  assert.match(html, /Milestone 4B/);
  assert.match(html, /use Investigate repository below to collect evidence/);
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
  const html = renderWithState("https://github.com/psf/other", okInvestigation());
  assert.match(html, /Different URL:/);
  assert.match(html, /\(psf\/requests\)/);
  assert.match(html, /Investigated repository/);
  assert.match(html, /<code class="assessment-target-name">psf\/requests<\/code>/);
  assert.match(html, /Observable evidence snapshot\./);
});

test("does not show a mismatch notice for equivalent URL spellings or an empty input", () => {
  for (const typed of ["https://www.github.com/PSF/Requests.git/", ""]) {
    const html = renderWithState(typed, okInvestigation());
    assert.doesNotMatch(html, /Different URL:/);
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
    const html = renderWithState(typed, okInvestigation());
    assert.match(html, /Different URL:/);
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
  });
  assert.match(html, /Direct fork lineage/);
  assert.match(html, /alice\/requests/);
  assert.doesNotMatch(html, /successor|revival candidate|better maintained/i);
});
