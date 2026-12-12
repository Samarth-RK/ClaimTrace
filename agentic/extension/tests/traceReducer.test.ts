// UT-UI-02 — traceReducer builds lanes from the hand-written fixture trace_stream.json.
import { describe, expect, it } from "vitest";
import { RUN_LANE, initialTraceState, orderedLanes, reduceAll, traceReducer } from "../src/sidebar/traceReducer";
import type { TraceEvent } from "../src/sidebar/types";
import { TRACE_EVENTS, clone } from "./helpers";

describe("UT-UI-02 traceReducer", () => {
  const state = reduceAll(TRACE_EVENTS);

  it("ut_ui_02_builds_run_lane_then_claim_lanes_in_order", () => {
    expect(state.laneOrder).toEqual([RUN_LANE, "c1", "c2"]);
    const lanes = orderedLanes(state);
    expect(lanes.map((l) => l.label)).toEqual(["Request", "Claim 1", "Claim 2"]);
    expect(state.lanes.c1?.text).toContain("Country Z produces");
    expect(state.lanes.c2?.claimType).toBe("economic");
  });

  it("ut_ui_02_run_metadata_and_final_totals", () => {
    expect(state.status).toBe("finished");
    expect(state.requestId).toBe("7f1c2b9e4d3a4c55");
    expect(state.models.smart).toBe("anthropic:claude-opus-5-5");
    expect(state.durationMs).toBe(41230);
    expect(state.llmCalls).toBe(13);
    expect(state.toolCalls).toBe(22);
    expect(state.estimatedCostUsd).toBe(0.21);
    expect(state.budgetWarnings).toEqual([{ dimension: "tokens", used: 160000, limit: 200000 }]);
    expect(state.eventCount).toBe(TRACE_EVENTS.length);
  });

  it("ut_ui_02_stage_statuses_per_lane", () => {
    const c1 = state.lanes.c1!;
    const byStage = Object.fromEntries(c1.stages.map((s) => [s.stage, s.status]));
    expect(byStage).toMatchObject({ research: "ok", analysis: "ok", conflict_audit: "skipped", judgement: "ok" });
    const c2 = state.lanes.c2!;
    expect(c2.stages.find((s) => s.stage === "research")?.status).toBe("partial");
    expect(c2.stages.find((s) => s.stage === "re_research")?.status).toBe("ok");
    expect(state.lanes[RUN_LANE]!.stages.map((s) => s.stage)).toEqual(["intake", "extraction", "cross_claim_audit", "assembly"]);
  });

  it("ut_ui_02_queries_tagged_by_purpose_with_results", () => {
    const queries = state.lanes.c1!.items.filter((i) => i.kind === "query");
    expect(queries.map((q) => q.kind === "query" && q.purpose)).toEqual(["direct", "counter"]);
    const c2q = state.lanes.c2!.items.filter((i) => i.kind === "query");
    expect(c2q.map((q) => q.kind === "query" && [q.purpose, q.status])).toEqual([
      ["official", "ok"],
      ["context", "error"],
      ["followup", "ok"],
    ]);
    const first = queries[0];
    expect(first?.kind === "query" && first.summary).toBe("8 results, 6 new sources (S1-S6)");
  });

  it("ut_ui_02_fetches_become_domain_chips", () => {
    const fetches = state.lanes.c1!.items.filter((i) => i.kind === "fetch");
    expect(fetches).toHaveLength(1);
    // domain back-filled from sources_selected (fetch_page args carry only the id)
    expect(fetches[0]).toMatchObject({ sourceIds: ["S1"], domain: "iea.org", status: "ok" });
    const c2fetch = state.lanes.c2!.items.find((i) => i.kind === "fetch");
    expect(c2fetch).toMatchObject({ sourceIds: ["S3"], domain: "carbonbrief.org", status: "error" });
  });

  it("ut_ui_02_agents_run_and_finish_with_rounds", () => {
    const c2 = state.lanes.c2!;
    expect(c2.agents.map((a) => [a.agent, a.round, a.status])).toEqual([
      ["researcher", 1, "done"],
      ["evidence_analyst", 1, "done"],
      ["verdict_judge", 1, "done"],
      ["researcher", 2, "done"],
      ["verdict_judge", 2, "done"],
    ]);
    expect(c2.round).toBe(2);
    expect(state.lanes[RUN_LANE]!.agents.map((a) => a.agent)).toEqual(["claim_extractor", "cross_claim_auditor"]);
  });

  it("ut_ui_02_research_request_validation_degradation_and_verdicts", () => {
    const c2 = state.lanes.c2!;
    expect(c2.items.find((i) => i.kind === "research")).toMatchObject({ granted: true, target: "context" });
    expect(c2.items.find((i) => i.kind === "validation")).toMatchObject({ tool: "submit_evidence" });
    expect(c2.items.find((i) => i.kind === "degradation")).toMatchObject({ flag: "search_fallback_used" });
    expect(c2.items.filter((i) => i.kind === "tool" && i.terminal).length).toBeGreaterThan(0);
    expect(state.lanes.c1!.verdict).toMatchObject({ verdict: "VERIFIED", rule_agrees: true });
    expect(c2.verdict).toMatchObject({ verdict: "MISLEADING_CONTEXT", rule_agrees: false });
  });

  it("ut_ui_02_spinner_state_mid_run", () => {
    const idx = TRACE_EVENTS.findIndex((e) => e.type === "agent_started" && e.agent === "researcher");
    const mid = reduceAll(TRACE_EVENTS.slice(0, idx + 1));
    expect(mid.status).toBe("running");
    expect(mid.lanes.c1!.agents[0]?.status).toBe("running");
  });

  it("ut_ui_02_duplicate_and_stale_seq_are_ignored", () => {
    const once = reduceAll(TRACE_EVENTS.slice(0, 20));
    const again = traceReducer(once, TRACE_EVENTS[10]!);
    expect(again).toBe(once);
  });

  it("ut_ui_02_run_error_closes_spinners", () => {
    const start = TRACE_EVENTS.slice(0, 5);
    const err = {
      ...clone(TRACE_EVENTS[0]!),
      seq: 99,
      type: "run_error",
      data: { error: "no_claims", detail: "No checkable factual claims were found in the selected text." },
    } as TraceEvent;
    const s = reduceAll([...start, err]);
    expect(s.status).toBe("error");
    expect(s.error?.error).toBe("no_claims");
    expect(Object.values(s.lanes).every((l) => l.agents.every((a) => a.status !== "running"))).toBe(true);
  });

  it("audit_cor_m2_agents_without_agent_finished_show_failed_not_done", () => {
    // AUDIT-COR-M-2 — an agent still "running" when the run ends never finished: it timed out or
    // was cancelled, so it must not be rendered as a successful "done".
    const start = TRACE_EVENTS.slice(0, 5);
    const err = {
      ...clone(TRACE_EVENTS[0]!),
      seq: 99,
      type: "run_error",
      data: { error: "internal_error", detail: "boom" },
    } as TraceEvent;
    const before = reduceAll(start);
    const running = Object.values(before.lanes).flatMap((l) => l.agents).filter((a) => a.status === "running");
    expect(running.length).toBeGreaterThan(0);
    const s = reduceAll([...start, err]);
    const closed = Object.values(s.lanes).flatMap((l) => l.agents).filter((a) => running.some((r) => r.agent === a.agent));
    expect(closed.every((a) => a.status === "failed")).toBe(true);
    expect(closed.every((a) => a.failureReason === "unfinished")).toBe(true);
  });

  it("ut_ui_02_cache_hit_stream", () => {
    const ev = { ...clone(TRACE_EVENTS[0]!), seq: 0, type: "cache_hit", data: { age_s: 120 } } as TraceEvent;
    const s = traceReducer(initialTraceState(), ev);
    expect(s.cacheHitAgeS).toBe(120);
    expect(s.status).toBe("running");
  });
});
