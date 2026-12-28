import assert from "node:assert/strict";
import { after, before, test } from "node:test";

import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let LineageView;

before(async () => {
  server = await createServer({
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
  });
  ({ default: LineageView } = await server.ssrLoadModule("/src/components/LineageView.jsx"));
});

after(async () => {
  if (server) {
    await server.close();
  }
});

function render(evidence) {
  return renderToStaticMarkup(React.createElement(LineageView, { evidence }));
}

const FORKS_URL = "https://api.github.com/repos/psf/requests/forks?per_page=30&sort=newest";

test("renders collected fork count and fork records with safe links and dates", () => {
  const html = render({
    forks: {
      status: "ok",
      source_api_url: FORKS_URL,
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
  });

  assert.match(html, /Direct fork lineage/);
  assert.match(html, /1 found/);
  assert.match(html, /Public forks found/);
  assert.match(html, /alice\/requests/);
  assert.match(html, /<a class="lineage-repo-link" href="https:\/\/github\.com\/alice\/requests"/);
  assert.match(html, /Created on<\/dt><dd[^>]*title="2024-01-01T00:00:00Z"/);
  assert.match(html, /Last code update<\/dt><dd[^>]*title="2024-02-01T00:00:00Z"/);
  assert.match(html, /Archived<\/dt><dd>No/);
  assert.match(html, /forks.source_api_url/);
  assert.match(html, /href="https:\/\/api\.github\.com\/repos\/psf\/requests\/forks\?per_page=30&amp;sort=newest"/);
  assert.doesNotMatch(html, /successor|revival candidate|better maintained|recommended fork/i);
});

test("renders empty ok result as observed empty collection without claims", () => {
  const html = render({
    forks: { status: "ok", source_api_url: FORKS_URL, pages_fetched: 1, truncated: false, items: [] },
  });
  assert.match(html, /0 found/);
  assert.match(html, /No public forks were found in the information we collected./);
  assert.doesNotMatch(html, /Fork information not available/);
});

test("renders unavailable and truncated notices with safe source rendering", () => {
  const unavailable = render({
    forks: { status: "unavailable", reason: "github_unavailable", source_api_url: FORKS_URL, pages_fetched: 0, truncated: false, items: [] },
  });
  assert.match(unavailable, /Fork information not available:/);
  assert.match(unavailable, /GitHub could not be read for this section/);
  assert.doesNotMatch(unavailable, /github_unavailable/);
  assert.doesNotMatch(unavailable, /No public forks were found in the information we collected./);

  const truncated = render({
    forks: {
      status: "ok", source_api_url: FORKS_URL, pages_fetched: 2, truncated: true,
      items: [{ owner: "bob", repo: "requests", full_name: "bob/requests", url: "https://github.com/bob/requests", source_api_url: "https://api.github.com/repos/bob/requests", created_at: null, pushed_at: null, archived: null }],
    },
  });
  assert.match(truncated, /More forks may exist:/);
  assert.match(truncated, /We only checked the first 2 pages of forks/);
  assert.match(truncated, /More forks may exist:/);
});

test("handles malformed records and unsafe URLs without rendering clickable unsafe links", () => {
  const html = render({
    forks: {
      status: "ok",
      source_api_url: "javascript:alert(1)",
      pages_fetched: 1,
      truncated: false,
      items: [
        "not-an-object",
        {
          owner: null,
          repo: null,
          full_name: "",
          url: "javascript:alert(2)",
          source_api_url: "http://api.github.com/repos/evil/repo",
          created_at: "not-a-date",
          pushed_at: 123,
          archived: "maybe",
        },
      ],
    },
  });

  assert.match(html, /1 found/);
  assert.match(html, /Unnamed fork record/);
  assert.match(html, /Created on<\/dt><dd[^>]*>Not available/);
  assert.match(html, /Last code update<\/dt><dd[^>]*>Not available/);
  assert.match(html, /Archived<\/dt><dd>Not available/);
  assert.match(html, /Repository link \(not clickable\)/);
  assert.match(html, /javascript:alert\(2\)/);
  assert.match(html, /javascript:alert\(1\)/);
  assert.doesNotMatch(html, /href="javascript:/);
  assert.doesNotMatch(html, /href="http:\/\/api\.github\.com\//);
});

test("does not render item records as observed facts when status is unavailable or unrecognized", () => {
  const item = {
    owner: "alice",
    repo: "requests",
    full_name: "alice/requests",
    url: "https://github.com/alice/requests",
    created_at: "2024-01-01T00:00:00Z",
    pushed_at: "2024-02-01T00:00:00Z",
    archived: true,
  };
  for (const status of ["unavailable", "unknown"]) {
    const html = render({
      forks: { status, source_api_url: FORKS_URL, pages_fetched: 0, truncated: false, items: [item] },
    });
    assert.doesNotMatch(html, /lineage-repo-link|2024-01-01T00:00:00Z/);
    assert.doesNotMatch(html, /\d+ collected/);
  }
});

test("displays only valid ISO-8601 timestamps as created and last-pushed dates", () => {
  const html = render({
    forks: {
      status: "ok",
      source_api_url: FORKS_URL,
      pages_fetched: 1,
      truncated: false,
      items: [
        {
          full_name: "ok/repo",
          created_at: "2024-01-01T00:00:00Z",
          pushed_at: "2024-02-01T12:30:00+02:00",
          archived: true,
        },
        {
          full_name: "bad/repo",
          created_at: "not-a-date",
          pushed_at: "2024-02-31T00:00:00Z",
          archived: false,
        },
        {
          full_name: "worse/repo",
          created_at: "2024-13-01T00:00:00Z",
          pushed_at: "recommended successor",
          archived: false,
        },
        {
          full_name: "empty/repo",
          created_at: "",
          pushed_at: 12345,
          archived: false,
        },
        {
          full_name: "hour/repo",
          created_at: "2024-01-01T25:00:00Z",
          pushed_at: "2024-01-01",
          archived: false,
        },
      ],
    },
  });

  assert.match(html, /Created on<\/dt><dd[^>]*title=\"2024-01-01T00:00:00Z\"[^>]*>January 1, 2024/);
  assert.match(html, /Last code update<\/dt><dd[^>]*title=\"2024-02-01T12:30:00\+02:00\"/);
  assert.match(html, /Last code update<\/dt><dd[^>]*title=\"2024-01-01\"[^>]*>January 1, 2024<\/dd>/);
  assert.equal((html.match(/>Not available<\/dd>/g) || []).length, 7);
  // Invalid raw values may be preserved in title attributes as technical details,
  // but they must not appear as visible date text.
  assert.doesNotMatch(html, /<dd[^>]*>not-a-date<\/dd>|<dd[^>]*>2024-02-31T00:00:00Z<\/dd>|<dd[^>]*>2024-13-01T00:00:00Z<\/dd>|<dd[^>]*>recommended successor<\/dd>|<dd[^>]*>12345<\/dd>|<dd[^>]*>[^<]*25:00:00[^<]*<\/dd>/);
});

test("accepts valid hour-only and seconds-bearing ISO offsets", () => {
  const values = [
    "2024-01-01T00:00:00+05",
    "2024-01-01T00:00:00-05",
    "2024-01-01T00:00:00+05:30:15",
    "2024-01-01T00:00:00-05:30:15",
    "2024-01-01T00:00:00+053015",
    "2024-01-01T00:00:00+0530",
    "2024-01-01T00:00:00+05:30",
  ];
  for (const createdAt of values) {
    const html = render({
      forks: {
        status: "ok",
        source_api_url: FORKS_URL,
        pages_fetched: 1,
        truncated: false,
        items: [{ full_name: "o/r", created_at: createdAt, pushed_at: createdAt }],
      },
    });
    assert.match(html, new RegExp(`<dt>Created on</dt><dd[^>]* title="${createdAt.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}"`), createdAt);
    assert.match(html, new RegExp(`<dt>Last code update</dt><dd[^>]* title="${createdAt.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}"`), createdAt);
  }
});

test("rejects invalid ISO offset values without weakening bounds checks", () => {
  const values = [
    "2024-01-01T00:00:00+24:00",
    "2024-01-01T00:00:00+25",
    "2024-01-01T00:00:00-24:00",
    "2024-01-01T00:00:00+00:60",
    "2024-01-01T00:00:00+05:30:60",
    "2024-01-01T00:00:00+0560",
    "2024-01-01T00:00:00+056061",
    "2024-01-01T00:00:00+05:3015",
  ];
  for (const createdAt of values) {
    const html = render({
      forks: {
        status: "ok",
        source_api_url: FORKS_URL,
        pages_fetched: 1,
        truncated: false,
        items: [{ full_name: "o/r", created_at: createdAt, pushed_at: createdAt }],
      },
    });
    assert.ok(html.includes("<dt>Created on</dt><dd") && html.includes(">Not available</dd>"), createdAt);
    assert.ok(html.includes("<dt>Last code update</dt><dd") && html.includes(">Not available</dd>"), createdAt);
    assert.doesNotMatch(html, /<dd>2024-01-01/);
  }
});

test("maps recognized unavailable reasons to static labels and uses a neutral fallback for unknown codes", () => {
  const knownReasons = {
    not_found: "GitHub returned HTTP 404 for this resource",
    github_conflict: "GitHub returned a conflict response (HTTP 409)",
    unexpected_response: "GitHub returned an unexpected response shape",
    invalid_response: "GitHub returned malformed data",
    github_timeout: "GitHub did not respond in time",
    github_unavailable: "GitHub could not be read for this section",
    github_rate_limit: "GitHub rate limiting prevented reading this section",
  };

  for (const [reason, label] of Object.entries(knownReasons)) {
    const html = render({
      forks: {
        status: "unavailable",
        reason,
        source_api_url: FORKS_URL,
        pages_fetched: 0,
        truncated: false,
        items: [],
      },
    });
    assert.match(html, new RegExp(label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
    assert.doesNotMatch(html, new RegExp(reason.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
  }

  for (const reason of ["recommended successor", "__proto__", "constructor", "", "unknown_code"]) {
    const html = render({
      forks: {
        status: "unavailable",
        reason,
        source_api_url: FORKS_URL,
        pages_fetched: 0,
        truncated: false,
        items: [],
      },
    });
    if (reason) {
      assert.doesNotMatch(html, new RegExp(reason.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "i"));
    }
    assert.match(html, /Direct fork evidence was unavailable/);
  }
});

test("renders nothing when fork evidence is absent", () => {
  const html = render({});
  assert.equal(html, "");
});
