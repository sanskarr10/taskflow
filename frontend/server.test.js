const test = require("node:test");
const assert = require("node:assert");
const http = require("node:http");
const app = require("./server");

function get(port, path) {
  return new Promise((resolve, reject) => {
    http
      .get(`http://127.0.0.1:${port}${path}`, (res) => {
        let data = "";
        res.on("data", (c) => (data += c));
        res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, body: data }));
      })
      .on("error", reject);
  });
}

async function withServer(fn) {
  const server = app.listen(0);
  try {
    return await fn(server.address().port);
  } finally {
    server.close();
  }
}

test("healthz returns ok", () =>
  withServer(async (port) => {
    const res = await get(port, "/healthz");
    assert.deepStrictEqual(JSON.parse(res.body), { status: "ok" });
  }));

test("pages are served with a strict Content Security Policy", () =>
  withServer(async (port) => {
    const res = await get(port, "/");
    assert.strictEqual(res.status, 200);
    const csp = res.headers["content-security-policy"];
    assert.match(csp, /script-src 'self'(;|$)/); // no inline scripts, no third-party scripts
    assert.doesNotMatch(csp, /unsafe-inline/);
    assert.match(csp, /frame-ancestors 'none'/);
    assert.strictEqual(res.headers["x-powered-by"], undefined);
    assert.strictEqual(res.headers["x-content-type-options"], "nosniff");
  }));

test("the page has no inline scripts or styles that the policy would block", () =>
  withServer(async (port) => {
    const { body } = await get(port, "/");
    assert.doesNotMatch(body, /<script(?![^>]*\bsrc=)[^>]*>/i);
    assert.doesNotMatch(body, /\sstyle=/i);
  }));

test("the JavaScript modules are served", () =>
  withServer(async (port) => {
    for (const file of ["app.js", "api.js", "util.js", "state.js", "components.js", "insights.js"]) {
      const res = await get(port, `/js/${file}`);
      assert.strictEqual(res.status, 200, file);
      assert.match(res.headers["content-type"], /javascript/);
    }
  }));
