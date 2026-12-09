const express = require("express");
const helmet = require("helmet");
const path = require("path");
const { createProxyMiddleware } = require("http-proxy-middleware");

const PORT = process.env.PORT || 3000;
const API_URL = process.env.API_URL || "http://localhost:8000";

const app = express();
app.disable("x-powered-by");

// Strict Content Security Policy: only our own scripts and styles (plus Google Fonts) can run, no inline code.
app.use(
  helmet({
    contentSecurityPolicy: {
      useDefaults: false,
      directives: {
        "default-src": ["'self'"],
        "script-src": ["'self'"],
        "style-src": ["'self'", "https://fonts.googleapis.com"],
        "font-src": ["https://fonts.gstatic.com"],
        "img-src": ["'self'", "data:"],
        "connect-src": ["'self'"],
        "object-src": ["'none'"],
        "base-uri": ["'self'"],
        "form-action": ["'self'"],
        "frame-ancestors": ["'none'"],
      },
    },
    crossOriginEmbedderPolicy: false,
  })
);

// Proxy /api/* to the FastAPI backend so the browser only talks to one origin.
// Only /api is forwarded: the backend's /metrics and /docs stay unreachable from outside.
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
