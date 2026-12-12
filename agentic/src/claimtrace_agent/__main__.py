"""`python -m claimtrace_agent` → uvicorn on $PORT (DESIGN §4, §20.4)."""

import sys

import uvicorn

from claimtrace_agent.config import get_settings, startup_validation


# DESIGN §20.4 — bind 0.0.0.0:$PORT with proxy headers (v1 commit 2dcf25c lesson)
def main() -> None:
    settings = get_settings()
    # DESIGN §15.3, §0 wp7.8 — readable pre-flight summary before the JSON logs start (no secrets)
    problems = startup_validation(settings)
    if problems:
        print(f"ClaimTrace configuration problems ({len(problems)}):", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print("  /ready will answer 503 until these are fixed (see .env.example).", file=sys.stderr)
    uvicorn.run(
        "claimtrace_agent.service.app:app",
        host="0.0.0.0",  # noqa: S104 — container entry point
        port=settings.port,
        proxy_headers=True,
        log_config=None,
        access_log=False,  # DESIGN §16.1 — access lines would carry raw client IPs
    )


if __name__ == "__main__":
    main()
