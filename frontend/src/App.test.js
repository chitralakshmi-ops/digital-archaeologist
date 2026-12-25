import assert from "node:assert/strict";
import { after, before, test } from "node:test";

import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let App;

before(async () => {
  server = await createServer({
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
  });
  ({ default: App } = await server.ssrLoadModule("/src/App.jsx"));
});

after(async () => {
  if (server) {
    await server.close();
  }
});

test("initial page preserves health and URL validation and adds the investigation action", () => {
  const html = renderToStaticMarkup(React.createElement(App));
  assert.match(html, /Local connection/);
  assert.match(html, /Check URL/);
  assert.match(html, /Awaiting target/);
  assert.match(html, /Investigate repository/);
  assert.match(html, /No investigation yet/);
  assert.match(html, /Milestone 4B/);
  assert.doesNotMatch(html, /Investigating\.\.\./);
});
