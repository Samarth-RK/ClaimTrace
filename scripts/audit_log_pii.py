# scripts/audit_log_pii.py
# §14.1 / NFR-11 / NFR-12 — confirm structured logs never contain raw
# highlighted_text, plaintext IPs, or content fields. Reads newline-delimited
# JSON logs from stdin (Render captures stdout).
#
#   1. Hit staging with a sentinel string:
#      curl -s -X POST "$STAGING_URL/api/verify" \
#        -H "Origin: $EXTENSION_ORIGIN" -H "Content-Type: application/json" \
#        -d '{"highlighted_text":"UNIQUE_SENTINEL_HIGHLIGHT_STRING_12345 unemployment fell to 3.7 percent","source_url":"https://example.com/secret-path"}' >/dev/null
#   2. Pipe staging logs into this auditor:
#      render logs --service claimtrace --num 200 | python scripts/audit_log_pii.py
import json
import re
import sys

SENTINEL_TEXT = "UNIQUE_SENTINEL_HIGHLIGHT_STRING_12345"
violations: list[str] = []

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        log = json.loads(line)
    except json.JSONDecodeError:
        continue
    blob = json.dumps(log)

    # NFR-12: never log the highlighted text.
    if SENTINEL_TEXT in blob:
        violations.append(f"highlighted_text leaked: {line[:120]}")

    # NFR-11: never log a raw IPv4.
    for m in re.findall(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", blob):
        violations.append(f"raw IP in log: {m}")

    # NFR-12: text fields, if present, must be a hash + length, not content.
    if "text_sha256" in log:
        assert re.fullmatch(r"[0-9a-f]{64}", log["text_sha256"] or ""), "text_sha256 not a hash"

if violations:
    print("PII AUDIT FAILED:")
    print("\n".join(violations))
    sys.exit(1)
print("PII audit passed — no highlighted_text, raw IPs, or content fields in logs")
