const test = require("node:test");
const assert = require("node:assert");
const http = require("node:http");
const app = require("./server");

test("healthz returns ok", async () => {
  const server = app.listen(0);
  const { port } = server.address();
  const body = await new Promise((resolve, reject) => {
    http.get(`http://127.0.0.1:${port}/healthz`, (res) => {
      let data = "";
      res.on("data", (c) => (data += c));
      res.on("end", () => resolve(JSON.parse(data)));
    }).on("error", reject);
  });
  server.close();
  assert.deepStrictEqual(body, { status: "ok" });
});
