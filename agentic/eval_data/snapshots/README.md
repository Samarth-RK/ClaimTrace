# Snapshot sets (DESIGN §13.3)

One directory per set: `eval_data/snapshots/<NAME>/`. Committed sets are reproducible inputs;
`eval_runs/` (outputs) is git-ignored. `demo/` belongs to WP7.

```
<NAME>/
  search/<key>.json    level 1: {query, max_results, backend, hits}   written by SearchService (WP2)
  fetch/<key>.json     level 1: {url, status, text}                   written by PageFetcher (WP2)
  bundles/<key>.json   level 2: {key, golden_id, claim_text, bundle}  written by eval --freeze-bundles
  bundles/index.json   level 2: {golden: {golden_id: [key, ...]}}
```

Fetch snapshots store the claim-independent stripped page `text`; the claim-relevant window is
recomputed for each claim on replay (DESIGN §0 AUDIT-COR-M-1). Older `{url, status, window}`
entries still replay as stored.

Keys: search `sha256("search|" + normalize_for_match(query) + "|" + max_results)[:32]`,
fetch `sha256("fetch|" + canonicalize_url(url))[:32]`,
bundle `sha256(normalize_for_match(extracted claim text))[:16]`.

| Level | Freezes | Command |
|---|---|---|
| 0 | nothing | `--snapshot off` |
| 1 | search + fetch | record: `--snapshot record --snapshot-set NAME`; replay: `--snapshot replay --snapshot-set NAME` |
| 2 | evidence bundle per claim | record: `--freeze-bundles NAME`; replay: `--use-bundles NAME` |
| 3 | LLM responses too | `--cassette eval_data/cassettes/NAME.jsonl --cassette-mode record\|replay` |

- In strict `replay`, a miss never goes live. It becomes an empty search or a failed fetch, plus
  a `snapshot_miss` degradation, and the report shows the miss rate. Re-record if it is not 0.
- `replay_or_live` fills misses live and records them, which makes the set grow.
- Level 2 needs the extracted claim text to match the frozen one. The report lists bundle
  hits and misses. Combine it with level 1 replay so a miss cannot go live.
- Check a set with `python -m claimtrace_agent.eval snapshot verify NAME`. It checks JSON
  validity and required fields, recomputes every key and checks it against the file name.
