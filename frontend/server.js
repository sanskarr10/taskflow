const express = require("express");
const path = require("path");
const { createProxyMiddleware } = require("http-proxy-middleware");

const PORT = process.env.PORT || 3000;
const API_URL = process.env.API_URL || "http://localhost:8000";

const app = express();

// Proxy /api/* to the FastAPI backend so the browser only talks to one origin.
app.use(
  "/api",
  createProxyMiddleware({
    target: API_URL,
    changeOrigin: true,
    pathRewrite: (p) => "/api" + p,
  })
);

app.get("/healthz", (_req, res) => res.json({ status: "ok" }));
app.use(express.static(path.join(__dirname, "public")));

if (require.main === module) {
  app.listen(PORT, () => console.log(`Frontend on :${PORT}, proxying /api -> ${API_URL}`));
}

module.exports = app;
