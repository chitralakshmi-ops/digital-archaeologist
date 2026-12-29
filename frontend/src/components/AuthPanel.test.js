import assert from "node:assert/strict";
import { after, before, test } from "node:test";

import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const RUNTIME_ID = "\0virtual:authpanel-test-runtime";
const REACT_ID = "\0virtual:authpanel-test-react";

const plugin = {
  name: "authpanel-test-state-injection",
  enforce: "pre",
  resolveId(source) {
    if (source === "virtual:authpanel-test-runtime") return RUNTIME_ID;
    if (source === "virtual:authpanel-test-react") return REACT_ID;
    return null;
  },
  load(id) {
    if (id === RUNTIME_ID) return "export const runtime = { override: null };";
    if (id === REACT_ID) {
      return [
        'import { runtime } from "virtual:authpanel-test-runtime";',
        "export function useState(initial) {",
        "  return runtime.override ? runtime.override.useState(initial) : [initial, () => {}];",
        "}",
      ].join("\n");
    }
    return null;
  },
  transform(code, id) {
    if (id.endsWith("/src/components/AuthPanel.jsx")) {
      return code.replace(/(import\s*\{[^}]*\buseState\b[^}]*\}\s*from\s*)(["'])react\2/, '$1$2virtual:authpanel-test-react$2');
    }
    return null;
  },
};

let server;
let AuthPanel;
let runtime;

function renderInteractive(onAuthenticated) {
  const initial = ["signin", "", "", null, false];
  let index = 0;
  let tree;

  function render() {
    index = 0;
    runtime.override = {
      useState: () => {
        const i = index++;
        return [initial[i], (value) => { initial[i] = typeof value === "function" ? value(initial[i]) : value; render(); }];
      },
    };
    try {
      tree = AuthPanel({ onAuthenticated });
    } finally {
      runtime.override = null;
    }
    return tree;
  }

  render();
  return { getTree: render, getStates: () => initial };
}

function walk(node, visit) {
  if (node == null || typeof node === "boolean") return;
  if (Array.isArray(node)) return node.forEach((item) => walk(item, visit));
  if (typeof node === "string" || typeof node === "number") return;
  if (typeof node === "object" && node.props) {
    visit(node);
    walk(node.props.children, visit);
  }
}

function find(node, predicate) {
  let match = null;
  walk(node, (el) => { if (!match && predicate(el)) match = el; });
  return match;
}

function jsonResponse(body, { status = 200, ok = true } = {}) {
  return {
    ok,
    status,
    headers: { get: (name) => (String(name).toLowerCase() === "content-type" ? "application/json" : null) },
    json: async () => body,
  };
}

before(async () => {
  server = await createServer({ plugins: [plugin], server: { middlewareMode: true }, appType: "custom", logLevel: "silent" });
  ({ runtime } = await server.ssrLoadModule("virtual:authpanel-test-runtime"));
  ({ default: AuthPanel } = await server.ssrLoadModule("/src/components/AuthPanel.jsx"));
});

after(async () => {
  if (server) await server.close();
});

test("renders sign-in form with username and password fields", () => {
  const html = renderToStaticMarkup(React.createElement(AuthPanel, { onAuthenticated: () => {} }));
  assert.match(html, /Sign in to your account/);
  assert.match(html, /Username/);
  assert.match(html, /type="password"/);
  assert.match(html, /New here\? Create an account/);
  assert.doesNotMatch(html, /correct-horse-battery|chitra_admin/);
});

test("sign-in submission calls /api/auth/login and passes session data up", async (t) => {
  const payload = { user: { id: 5, username: "alice", is_admin: false }, csrf_token: "csrf-1" };
  const fetchMock = t.mock.method(globalThis, "fetch", async () => jsonResponse(payload));
  let authenticated = null;
  const view = renderInteractive((data) => { authenticated = data; });

  find(view.getTree(), (el) => el.type === "input" && el.props?.name === "username").props.onChange({ target: { value: "alice" } });
  find(view.getTree(), (el) => el.type === "input" && el.props?.name === "password").props.onChange({ target: { value: "correct-horse-battery" } });
  const form = find(view.getTree(), (el) => el.type === "form");
  await form.props.onSubmit({ preventDefault() {} });

  assert.equal(fetchMock.mock.callCount(), 1);
  const [calledUrl, options] = fetchMock.mock.calls[0].arguments;
  assert.equal(calledUrl, `${(process.env.VITE_API_BASE_URL || "http://127.0.0.1:5000").replace(/\/$/, "")}/api/auth/login`);
  assert.equal(options.method, "POST");
  assert.equal(options.credentials, "include");
  assert.deepEqual(JSON.parse(options.body), { username: "alice", password: "correct-horse-battery" });
  assert.deepEqual(authenticated, payload);
  assert.equal(view.getStates()[2], "", "password should be cleared after authentication");
});

test("sign-up mode calls /api/auth/register and shows API errors", async (t) => {
  const fetchMock = t.mock.method(globalThis, "fetch", async () =>
    jsonResponse({ error: { code: "username_taken", message: "That username is already registered." } }, { status: 409, ok: false })
  );
  let authenticated = null;
  const view = renderInteractive((data) => { authenticated = data; });

  find(view.getTree(), (el) => el.type === "button" && /Create an account/.test(String(el.props?.children))).props.onClick();
  assert.match(renderToStaticMarkup(view.getTree()), /Create an account/);
  find(view.getTree(), (el) => el.type === "input" && el.props?.name === "username").props.onChange({ target: { value: "alice" } });
  find(view.getTree(), (el) => el.type === "input" && el.props?.name === "password").props.onChange({ target: { value: "correct-horse-battery" } });
  await find(view.getTree(), (el) => el.type === "form").props.onSubmit({ preventDefault() {} });

  assert.equal(fetchMock.mock.callCount(), 1);
  assert.ok(String(fetchMock.mock.calls[0].arguments[0]).endsWith("/api/auth/register"));
  assert.equal(authenticated, null);
  assert.match(renderToStaticMarkup(view.getTree()), /That username is already registered\./);
});
