# ClaimTrace Agentic service image (DESIGN §20.4). Build from `agentic/`:
#   docker build -t claimtrace-agentic .
# No secrets are baked in: every key comes from the runtime environment (Render: sync:false).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# pyproject's readme points at docs/DESIGN.md, so hatchling needs it at build time.
COPY pyproject.toml ./
COPY docs/DESIGN.md ./docs/DESIGN.md
COPY src/ ./src/
RUN pip install .

# Offline demo / snapshot-replay data (relative paths resolve from /app).
COPY eval_data/ ./eval_data/

RUN useradd --create-home --uid 10001 appuser && chown -R appuser /app
USER appuser

EXPOSE 8000
# Shell form so ${PORT} (injected by Render) expands at runtime (v1 commit 2dcf25c lesson).
# --no-access-log: access lines would carry raw client IPs (DESIGN §16.1).
CMD ["sh","-c","uvicorn claimtrace_agent.service.app:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --no-access-log"]
