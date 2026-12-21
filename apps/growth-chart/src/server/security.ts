import type { ErrorRequestHandler, Express, RequestHandler } from "express";

// Fits the built page: one module script and one stylesheet from this origin, JSON from this origin, nothing else.
export const CSP = [
  "default-src 'self'", "script-src 'self'", "style-src 'self'", "img-src 'self' data:", "connect-src 'self'",
  "object-src 'none'", "base-uri 'none'", "form-action 'self'", "frame-ancestors 'none'",
].join("; ");

export const securityHeaders: RequestHandler = (req, res, next) => {
  res.setHeader("Content-Security-Policy", CSP);
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.setHeader("Referrer-Policy", "no-referrer");
  res.setHeader("X-Frame-Options", "DENY");
  res.setHeader("Permissions-Policy", "camera=(), microphone=(), geolocation=()");
  res.setHeader("X-Robots-Tag", "noindex, nofollow");
  // Cloud Run terminates TLS and says so in this header.
  if (req.headers["x-forwarded-proto"] === "https") res.setHeader("Strict-Transport-Security", "max-age=31536000");
  if (req.path.startsWith("/api/") || req.path.startsWith("/mock/")) res.setHeader("Cache-Control", "no-store");
  next();
};

export function publicBasics(app: Express) {
  app.disable("x-powered-by");
  app.use(securityHeaders);
  app.get("/favicon.ico", (_req, res) => void res.status(204).end()); // no icon: answer quietly instead of a console 404
  app.get("/robots.txt", (_req, res) => void res.type("text/plain").send("User-agent: *\nDisallow: /\n"));
  app.get("/api/health", (_req, res) => void res.json({ ok: true }));
}

// Visitors get a short, fixed message: never a stack trace, file path or setting.
export function errorResponses(app: Express) {
  app.use((_req, res) => void res.status(404).type("text/plain").send("Not found"));
  const handler: ErrorRequestHandler = (err, _req, res, next) => {
    if (res.headersSent) return next(err);
    const status = Number(err?.status ?? err?.statusCode);
    const known = status >= 400 && status < 500 ? status : 500;
    if (known === 500) console.error("unhandled error:", err);
    res.status(known).json({ error: known === 413 ? "payload_too_large" : known === 500 ? "server_error" : "bad_request" });
  };
  app.use(handler);
}
