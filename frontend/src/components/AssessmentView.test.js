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

test("renders a plain-English quick summary from existing evidence and keeps technical details separate", () => {
  const html = render(EVIDENCE);
  // Plain-English, evidence-based observations (derived from existing collected data)
  assert.match(html, /Quick summary/);
  assert.match(html, /What we can see from this report/);
  assert.match(html, /This report is based on public GitHub information collected for psf\/requests\./);
  assert.match(html, /does not show this repository as archived/i);
  assert.match(html, /Some information could not be collected, so this report may be incomplete/);
  // Uncertainty communicated clearly; no status/intent/abandonment claims
  assert.match(html, /Uncertainty:/);
  assert.match(html, /cannot tell you why work happened or stopped/i);
  assert.match(html, /cannot confirm a project/);
  assert.doesNotMatch(html, /\babandon(ed|ment)?\b|\binactive\b|\bdead\b|\bmaintainer intent\b|\bproject status\b/i);

  // Raw metadata field list should not be the main quick-summary findings presentation
  const quick = html.split('aria-label="Quick summary"')[1]?.split('</section>')[0] || '';
  assert.match(quick, /What we can see from this report/);
  assert.doesNotMatch(quick, /repository\.archived|repository\.created_at|repository\.pushed_at|stargazers_count|watchers_count|forks_count|open_issues_count/);
  assert.doesNotMatch(quick, /Most useful findings/);
  // Technical evidence refs/source links remain available in the detailed sections
  assert.match(html, /Technical evidence/);
  assert.match(html, /repository\.archived/);

  // Technical report details remain accessible but de-emphasized
  assert.match(html, /Technical report details/);
  assert.match(html, /This qualitative assessment reports only observable evidence\./);
  assert.match(html, /<code>archived_status<\/code>/);
  assert.match(html, /<code>issue_open_count<\/code>/);

  // Category sections still rendered
  assert.match(html, /etag etag-fact/);
  assert.match(html, /etag etag-indicator/);
  assert.match(html, /etag etag-assumption/);
  assert.match(html, /etag etag-limitation/);
  assert.match(html, /GitHub reports `archived` as `false`\./);
  assert.match(html, /Public GitHub data cannot establish why work did or did not continue\./);
  assert.match(html, /Intent and causes are not observable from public repository data\./);
  assert.match(html, /Information collected on/);
  assert.match(html, /December 25, 2026/);
});

test("renders field paths and clickable api.github.com links for evidence references", () => {
  const html = render(EVIDENCE);
  assert.match(html, /<code class="assessment-ref-field">repository\.archived<\/code>/);
  assert.match(
    html,
    /<a href="https:\/\/api\.github\.com\/repos\/psf\/requests" target="_blank" rel="noreferrer">https:\/\/api\.github\.com\/repos\/psf\/requests<\/a>/
  );
});

test("plain-English observations describe collected activity, languages, and forks without raw metadata field names", () => {
  const html = render({
    repository: { owner: "psf", repo: "requests", archived: true, created_at: "2011-01-01T00:00:00Z", pushed_at: "2023-01-01T00:00:00Z", stargazers_count: 1000, watchers_count: 100 },
    readme: { present: true },
    languages: { available: true, bytes_by_language: { Python: 100, Shell: 20 } },
    activity: { commits: { items: [{}, {}, {}] } },
    forks: { status: "ok", truncated: true, items: [{}, {}] },
    assessment: {},
  });
  const quick = html.split('aria-label="Quick summary"')[1]?.split('</section>')[0] || "";
  assert.match(quick, /A README file was found/);
  assert.match(quick, /Python, Shell/);
  assert.match(quick, /3 commit records/);
  assert.match(quick, /2 public fork records \(more may exist beyond the collected pages\)/);
  assert.match(quick, /GitHub&#x27;s public record shows this repository is marked as archived/);
  assert.doesNotMatch(quick, /created_at|pushed_at|stargazers_count|watchers_count|\bstars\b|\bwatchers\b/i);
  assert.doesNotMatch(quick, /2011|2023|1000|100\b/);
  // technical metadata remains accessible under technical details
  assert.match(html, /Technical details \(for advanced users\)/);
  assert.match(html, /&quot;stargazers_count&quot;: 1000/);
});

test("shows indicator limitations and alternative interpretations alongside the indicator", () => {
  const html = render(EVIDENCE);
  assert.match(html, /Limitations<\/span>/);
  assert.match(html, /Metadata reflects the collected snapshot only\./);
  assert.match(html, /Other possible explanations<\/span>/);
  assert.match(html, /An archived flag does not describe why work stopped\./);
});

test("shows partial-collection statement and unavailable section names without inventing text", () => {
  const html = render(EVIDENCE);
  assert.match(html, /Some information is missing:/);
  assert.match(
    html,
    /This investigation is marked partial; some sections could not be fully collected: readme/
  );
  assert.match(html, /Sections not available:/);
  assert.match(html, /<code>readme<\/code>/);
  // plain summary also communicates incompleteness clearly
  assert.match(html, /Some information could not be collected, so this report may be incomplete/);
});

test("keeps raw evidence collapsed by default and excludes the assessment key from it", () => {
  const html = render(EVIDENCE);
  assert.match(html, /<details class="assessment-raw"><summary>Technical details \(for advanced users\)<\/summary><pre>/);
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
  assert.match(html, /<code class="assessment-ref-field">repository\.archived<\/code>/);
  assert.doesNotMatch(html, /<a href="javascript:/);
  assert.match(html, /javascript:alert\(1\)/);
});

test("handles missing assessment gracefully without adding claims", () => {
  const html = render({});
  assert.match(html, /0 items/);
  assert.doesNotMatch(html, /Some information is missing:/);
  assert.match(html, /<details class="assessment-raw">/);
  assert.match(html, /Quick summary/);
  // no invented findings/dates/status/intent claims
  assert.doesNotMatch(html, /\babandon(ed|ment)?\b|\binactive\b|\bdead\b|project status|maintainer intent/i);
  assert.doesNotMatch(html, /created on|last push|last code update|pushed on/i);
});

test("renders response-derived repository identity, safe canonical link, and collection timestamp", () => {
  const html = render(EVIDENCE);
  assert.match(html, /Repository checked/);
  assert.match(html, /<code class="assessment-target-name">psf\/requests<\/code>/);
  assert.match(
    html,
    /<a href="https:\/\/github\.com\/psf\/requests" target="_blank" rel="noreferrer">https:\/\/github\.com\/psf\/requests<\/a>/
  );
  assert.match(html, /Information collected on/);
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
  assert.doesNotMatch(html, /Repository checked/);
  assert.doesNotMatch(html, /assessment-target/);
});

test("renders a compact reading guide for tags, field paths, API links, and collection bounds", () => {
  const html = render(EVIDENCE);
  assert.match(html, /How to read this report/);
  assert.match(html, /etag etag-fact/);
  assert.match(html, /etag etag-indicator/);
  assert.match(html, /etag etag-assumption/);
  assert.match(html, /etag etag-limitation/);
  assert.match(html, /Some activity lists are limited to the first 2 pages \(up to 30 items each\)/);
  assert.match(html, /Technical evidence/);
  assert.match(html, /source link|GitHub source/);
  assert.doesNotMatch(html, /\bscore\b|\branking\b|\bverdict\b|\brevival\b|\bsuccessor\b/i);
});

test("does not display the partial_investigation statement twice", () => {
  const html = render(EVIDENCE);
  const statement = "This investigation is marked partial; some sections could not be fully collected: readme";
  assert.equal(html.split(statement).length - 1, 1);
  assert.match(html, /Some information is missing:/);
  assert.match(html, /Limitations<\/h3>/);
});
