import assert from "node:assert/strict";
import { after, before, test } from "node:test";

import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let AssessmentView;

const SOURCE_URL = "https://api.github.com/repos/psf/requests";

before(async () => {
  server = await createServer({
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
  });
  ({ default: AssessmentView } = await server.ssrLoadModule("/src/components/AssessmentView.jsx"));
});

after(async () => {
  if (server) {
    await server.close();
  }
});

function render(evidence) {
  return renderToStaticMarkup(React.createElement(AssessmentView, { evidence }));
}

const EVIDENCE = {
  partial: true,
  unavailable_sections: ["readme"],
  repository: {
    owner: "psf",
    repo: "requests",
    url: "https://github.com/psf/requests",
    archived: false,
  },
  assessment: {
    collected_at: "2026-12-25T00:00:00+00:00",
    summary: {
      statement: "This qualitative assessment reports only observable evidence.",
      indicator_ids: ["archived_status", "issue_open_count"],
    },
    facts: [
      {
        id: "repository_state",
        statement: "GitHub repository metadata reports state fields: `archived`.",
        evidence_refs: [{ field_path: "repository.archived", source_api_url: SOURCE_URL }],
      },
    ],
    indicators: [
      {
        id: "archived_status",
        statement: "GitHub reports `archived` as `false`.",
        evidence_refs: [{ field_path: "repository.archived", source_api_url: SOURCE_URL }],
        limitations: ["Metadata reflects the collected snapshot only."],
        alternative_interpretations: ["An archived flag does not describe why work stopped."],
      },
    ],
    assumptions: [
      {
        id: "A1_maintainer_intent_unknown",
        statement: "Public GitHub data cannot establish why work did or did not continue.",
        uncertainty: "Intent and causes are not observable from public repository data.",
      },
    ],
    limitations: [
      {
        id: "partial_investigation",
        statement: "This investigation is marked partial; some sections could not be fully collected: readme",
        evidence_refs: [{ field_path: "partial", source_api_url: SOURCE_URL }],
      },
    ],
  },
};

test("renders summary, all categories with their tags, and emitted indicator IDs", () => {
  const html = render(EVIDENCE);
  assert.match(html, /This qualitative assessment reports only observable evidence\./);
  assert.match(html, /<code>archived_status<\/code>/);
  assert.match(html, /<code>issue_open_count<\/code>/);
  assert.match(html, /etag etag-fact/);
  assert.match(html, /etag etag-indicator/);
  assert.match(html, /etag etag-assumption/);
  assert.match(html, /etag etag-limitation/);
  assert.match(html, /GitHub reports `archived` as `false`\./);
  assert.match(html, /Public GitHub data cannot establish why work did or did not continue\./);
  assert.match(html, /Intent and causes are not observable from public repository data\./);
  assert.match(html, /Collected at: <code>2026-12-25T00:00:00\+00:00<\/code>/);
});

test("renders field paths and clickable api.github.com links for evidence references", () => {
  const html = render(EVIDENCE);
  assert.match(html, /<code>repository\.archived<\/code>/);
  assert.match(
    html,
    /<a href="https:\/\/api\.github\.com\/repos\/psf\/requests" target="_blank" rel="noreferrer">https:\/\/api\.github\.com\/repos\/psf\/requests<\/a>/
  );
});

test("shows indicator limitations and alternative interpretations alongside the indicator", () => {
  const html = render(EVIDENCE);
  assert.match(html, /Limitations<\/span>/);
  assert.match(html, /Metadata reflects the collected snapshot only\./);
  assert.match(html, /Alternative interpretations<\/span>/);
  assert.match(html, /An archived flag does not describe why work stopped\./);
});

test("shows partial-collection statement and unavailable section names without inventing text", () => {
  const html = render(EVIDENCE);
  assert.match(html, /Partial collection:/);
  assert.match(
    html,
    /This investigation is marked partial; some sections could not be fully collected: readme/
  );
  assert.match(html, /Unavailable sections:/);
  assert.match(html, /<code>readme<\/code>/);
});

test("keeps raw evidence collapsed by default and excludes the assessment key from it", () => {
  const html = render(EVIDENCE);
  assert.match(html, /<details class="assessment-raw"><summary>Raw collected evidence \(collapsed by default\)<\/summary><pre>/);
  assert.doesNotMatch(html, /<details class="assessment-raw" open/);
  const rawBlock = html.split("<details class=\"assessment-raw\">")[1];
  assert.match(rawBlock, /&quot;owner&quot;: &quot;psf&quot;/);
  assert.doesNotMatch(rawBlock, /&quot;summary&quot;:/);
});

test("does not turn unsafe source URLs into links", () => {
  const html = render({
    assessment: {
      facts: [
        {
          id: "unsafe_ref",
          statement: "Statement with a malformed source link.",
          evidence_refs: [
            { field_path: "repository.archived", source_api_url: "javascript:alert(1)" },
          ],
        },
      ],
    },
  });
  assert.match(html, /<code>repository\.archived<\/code>/);
  assert.doesNotMatch(html, /<a href="javascript:/);
  assert.match(html, /javascript:alert\(1\)/);
});

test("handles missing assessment gracefully without adding claims", () => {
  const html = render({});
  assert.match(html, /0 emitted/);
  assert.doesNotMatch(html, /Partial collection:/);
  assert.match(html, /<details class="assessment-raw">/);
});

test("renders response-derived repository identity, safe canonical link, and collection timestamp", () => {
  const html = render(EVIDENCE);
  assert.match(html, /Investigated repository/);
  assert.match(html, /<code class="assessment-target-name">psf\/requests<\/code>/);
  assert.match(
    html,
    /<a href="https:\/\/github\.com\/psf\/requests" target="_blank" rel="noreferrer">https:\/\/github\.com\/psf\/requests<\/a>/
  );
  assert.match(html, /Collected at: <code>2026-12-25T00:00:00\+00:00<\/code>/);
});

test("renders unsafe or unusual target URLs as plain text, never clickable links", () => {
  for (const unsafeUrl of ["HTTPS://github.com/psf/requests//", "javascript:alert(1)"]) {
    const html = render({
      repository: { owner: "psf", repo: "requests", url: unsafeUrl },
      assessment: {},
    });
    assert.match(html, /<code class="assessment-target-name">psf\/requests<\/code>/);
    assert.doesNotMatch(html, /<a href="HTTPS:|<a href="javascript:/);
    assert.match(html, /class="mono">/);
  }
});

test("renders no invented target identity when repository data is missing", () => {
  const html = render({ assessment: {} });
  assert.doesNotMatch(html, /Investigated repository/);
  assert.doesNotMatch(html, /assessment-target/);
});

test("renders a compact reading guide for tags, field paths, API links, and collection bounds", () => {
  const html = render(EVIDENCE);
  assert.match(html, /How to read this report/);
  assert.match(html, /etag etag-fact/);
  assert.match(html, /etag etag-indicator/);
  assert.match(html, /etag etag-assumption/);
  assert.match(html, /etag etag-limitation/);
  assert.match(html, /<code>\[\]<\/code> = items in a list/);
  assert.match(html, /<code>api\.github\.com<\/code> response/);
  assert.match(html, /2 pages × 30 items per section/);
});

test("does not display the partial_investigation statement twice", () => {
  const html = render(EVIDENCE);
  const statement = "This investigation is marked partial; some sections could not be fully collected: readme";
  assert.equal(html.split(statement).length - 1, 1);
  assert.match(html, /Partial collection:/);
  assert.match(html, /Limitations<\/h3>/);
});
