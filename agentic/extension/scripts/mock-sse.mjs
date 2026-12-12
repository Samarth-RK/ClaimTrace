// BUILD_PLAN WP5 — mock backend for manual checks of the live trace panel.
// Serves the DESIGN §14 contract from the hand-written fixtures:
//   POST /api/verify/stream  → trace frames (paced) + result   (text/event-stream)
//   POST /api/verify         → result JSON
//   GET  /health, /ready
// Usage: node scripts/mock-sse.mjs [--port 8000] [--delay 120] [--mode ok|error|fail-stream|rate-limit|all-failed]
import { createServer } from "node:http";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const fx = (name) => JSON.parse(readFileSync(resolve(here, "../tests/fixtures", name), "utf-8"));
const events = fx("trace_stream.json");
const results = { ok: fx("verification_result.json"), "all-verdicts": fx("all_verdicts_result.json"), "all-failed": fx("all_failed_result.json") };

const arg = (k, d) => {
  const i = process.argv.indexOf(`--${k}`);
  return i > -1 ? process.argv[i + 1] : d;
};
const port = Number(arg("port", "8000"));
const delay = Number(arg("delay", "120"));
const mode = arg("mode", "ok");

const cors = (req) => ({
  "Access-Control-Allow-Origin": req.headers.origin ?? "*",
  "Access-Control-Allow-Methods": "POST, GET, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, X-Request-ID",
  "Access-Control-Expose-Headers": "X-Request-ID, Retry-After",
  "X-Request-ID": "mock-7f1c",
});
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const resultFor = () => results[mode] ?? results.ok;

createServer(async (req, res) => {
  const h = cors(req);
  if (req.method === "OPTIONS") return res.writeHead(204, h).end();
  if (req.url === "/health") {
    res.writeHead(200, { ...h, "Content-Type": "application/json" });
    return res.end(JSON.stringify({ status: "ok", version: "2.0.0-mock", schema_version: "agentic-1" }));
  }
  if (req.url === "/ready") {
    res.writeHead(200, { ...h, "Content-Type": "application/json" });
    return res.end(JSON.stringify({ status: "ready", version: "2.0.0-mock", checks: { config: true, llm: true, search: true }, reason: null }));
  }
  if (req.method !== "POST") return res.writeHead(404, h).end();
  for await (const _ of req); // drain body
  if (mode === "rate-limit") {
    res.writeHead(429, { ...h, "Content-Type": "application/json", "Retry-After": "42" });
    return res.end(JSON.stringify({ error: "rate_limit_exceeded", detail: "Rate limit exceeded. Try again later.", request_id: "mock", retry_after_seconds: 42 }));
  }
  if (req.url === "/api/verify") {
    await sleep(3000);
    res.writeHead(200, { ...h, "Content-Type": "application/json" });
    return res.end(JSON.stringify(resultFor()));
  }
  if (req.url === "/api/verify/stream") {
    if (mode === "fail-stream") return req.socket.destroy(); // exercises the JSON fallback
    res.writeHead(200, { ...h, "Content-Type": "text/event-stream; charset=utf-8", "Cache-Control": "no-cache", "X-Accel-Buffering": "no", Connection: "keep-alive" });
    let closed = false;
    req.on("close", () => (closed = true));
    const limit = mode === "error" ? 12 : events.length;
    for (const [i, e] of events.slice(0, limit).entries()) {
      if (closed) return;
      res.write(`event: trace\nid: ${e.seq}\ndata: ${JSON.stringify(e)}\n\n`);
      if (i % 20 === 19) res.write(": ping\n\n");
      await sleep(delay);
    }
    if (mode === "error") {
      res.write(`event: error\ndata: ${JSON.stringify({ error: "llm_unavailable", detail: "The language model is temporarily unavailable.", request_id: "mock", retry_after_seconds: 30 })}\n\n`);
    } else {
      res.write(`event: result\ndata: ${JSON.stringify(resultFor())}\n\n`);
    }
    return res.end();
  }
  res.writeHead(404, h).end();
}).listen(port, () => console.log(`ClaimTrace mock SSE on http://localhost:${port} (mode=${mode}, delay=${delay}ms)`));
