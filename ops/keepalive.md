# ops/keepalive.md — Cold-start mitigation (§15.4)

Render Free Tier auto-suspends a service after 15 minutes idle; the first request
after suspension pays a ~25–30 s wake penalty. Mitigate with an external
keep-alive so real user requests land on an already-warm instance.

## UptimeRobot setup

1. Create a free [UptimeRobot](https://uptimerobot.com) account.
2. Add an **HTTP(s)** monitor:
   - **URL:** `https://<your-service>.onrender.com/health`
   - **Interval:** 5 minutes
   - **Expected status:** `200`
3. Confirm the monitor is green.

The `/health` endpoint is unauthenticated and side-effect-free — it never runs
the pipeline, touches the LLM/Serper quotas, or consumes rate-limit tokens — so
the ping is free in both cost and quota. (`/ready`, by contrast, reflects startup
validation and may flap; do **not** keep-alive against `/ready`.)

## Verification

```bash
curl -fsS https://<your-service>.onrender.com/health
# {"status":"ok","version":"3.0.0"}
```

## Upgrade path

Render Starter ($7/mo) removes auto-suspend entirely with zero code changes
(§15.4). The keep-alive monitor can then be retired or kept as a liveness check.
