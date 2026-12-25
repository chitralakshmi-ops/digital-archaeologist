import assert from "node:assert/strict";
import test from "node:test";

import {
  isSafeSourceUrl,
  partialNotice,
  rawEvidence,
  safeList,
  safeRefs,
  safeText,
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
