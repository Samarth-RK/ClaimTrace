# scripts/release_checklist.py
# §16.10 — Release Validation Checklist. Executes every gate in order and fails
# on the first miss. This is the single command that certifies a release.
#
#   STAGING_URL=https://<staging>.onrender.com \
#   PROD_URL=https://<prod>.onrender.com \
#   EXTENSION_ORIGIN=chrome-extension://<id> \
#   python scripts/release_checklist.py
#
# Intended to run in the CI/staging (Linux) environment where curl, npm, and a
# built extension/dist are available.
import os
import subprocess
import sys

STAGING = os.environ.get("STAGING_URL")
PROD = os.environ.get("PROD_URL")
PY = sys.executable


def run(label: str, cmd: str, **env: str) -> None:
    print(f"\n=== {label} ===")
    e = {**os.environ, **env}
    res = subprocess.run(cmd, shell=True, env=e)
    if res.returncode != 0:
        print(f"GATE FAILED: {label}")
        sys.exit(1)
    print(f"OK: {label}")


# Pre-flight
run("Unit tests", f"{PY} -m pytest tests/unit -q")
run("Integration + contract tests", f"{PY} -m pytest tests/integration tests/contract -q")
run("Frontend tests", "cd extension && npm run test && npm run typecheck")
run("Import boundary", "lint-imports --config .importlinter")
run("Staging /health", f"curl -fsS {STAGING}/health > /dev/null")

# Quality gate
run("Golden accuracy + regression", f"{PY} scripts/run_golden.py", GOLDEN_BASE_URL=STAGING or "")
run("Performance p50/p95/cold/concurrency", f"{PY} -m pytest tests/performance -q",
    PERF_BASE_URL=STAGING or "")

# Security gate (SEC-09 manifest review is asserted inside the pytest module)
run("Security SEC-01…09", f"{PY} -m pytest tests/security -q")

# E2E gate
run(
    "E2E API + extension + flow-05",
    "cd tests/e2e && npx jest test_extension_core.spec.ts test_sidebar_ui.spec.ts "
    "test_flows.spec.ts test_stability.spec.ts --testTimeout=600000",
    EXTENSION_DIST_PATH="./extension/dist",
)

# Observability gate
run("Metrics populated", f"curl -fsS {STAGING}/metrics | grep -q claimtrace_requests_total")
# PII audit is run manually with a sentinel + live logs (scripts/audit_log_pii.py);
# record its PASS in the release record.

# Promotion check
run("Production /health", f"curl -fsS {PROD}/health > /dev/null")

print("\nALL RELEASE GATES PASSED — clear to ship v1.0.0")
