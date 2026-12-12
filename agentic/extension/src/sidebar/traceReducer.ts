// DESIGN §17.2 — pure reducer: TraceEvent stream → TraceViewState for AgentTracePanel.
// Lanes: one per claim (created on `claims_extracted`) plus a run lane ("run") for
// claim-less work (intake, extraction, cross-claim audit). Each lane keeps its stages
// with status, its agent runs (with a running/done state for "thinking…" spinners) and an
// ordered activity list (queries by purpose, page fetches as domain chips, other tool calls,
// validation retries, source selection, re-research requests, degradations).

import type {
  AgentName,
  BudgetWarningData,
  ClaimType,
  ClaimVerdictData,
  ModelTier,
  RunErrorData,
  SearchPurpose,
  Stage,
  StageStatus,
  TraceEvent,
  Usage,
} from "./types";

export const RUN_LANE = "run";

export type ItemStatus = "pending" | "ok" | "error" | "skipped";
export type AgentStatus = "running" | "done" | "failed";

export interface StageView {
  stage: Stage;
  status: StageStatus;
  durationMs: number | null;
  detail: string | null;
}

export interface AgentView {
  key: string;
  agent: AgentName;
  round: number;
  tier: ModelTier;
  model: string;
  status: AgentStatus;
  turns: number;
  toolCalls: number;
  llmCalls: number;
  durationMs: number | null;
  finishStatus: string | null;
  failureReason: string | null;
  terminalTool: string | null;
}

export type LaneItem =
  | {
      kind: "query";
      id: string;
      agent: AgentName | null;
      round: number;
      query: string;
      purpose: SearchPurpose | null;
      status: ItemStatus;
      summary: string | null;
    }
  | {
      kind: "fetch";
      id: string;
      agent: AgentName | null;
      sourceIds: string[];
      domain: string | null;
      status: ItemStatus;
      summary: string | null;
    }
  | {
      kind: "tool";
      id: string;
      agent: AgentName | null;
      tool: string;
      terminal: boolean;
      detail: string | null;
      status: ItemStatus;
      summary: string | null;
    }
  | { kind: "validation"; id: string; agent: AgentName | null; tool: string; message: string }
  | {
      kind: "sources";
      id: string;
      round: number;
      sourceIds: string[];
      domains: string[];
      counterEvidenceFound: boolean;
      droppedLowCredibility: number;
    }
  | {
      kind: "research";
      id: string;
      round: number;
      target: string;
      missing: string;
      suggestedQueries: string[];
      granted: boolean;
    }
  | { kind: "degradation"; id: string; flag: string; detail: string };

export interface Lane {
  id: string;
  label: string;
  text: string | null;
  claimType: ClaimType | null;
  stages: StageView[];
  agents: AgentView[];
  items: LaneItem[];
  round: number;
  verdict: ClaimVerdictData | null;
  /** source_id → domain, learned from sources_selected (labels fetch chips). */
  domains: Record<string, string>;
}

export type RunStatus = "idle" | "running" | "finished" | "error";

export interface TraceViewState {
  status: RunStatus;
  requestId: string | null;
  startedAt: string | null;
  lastEventAt: string | null;
  models: Record<string, string>;
  laneOrder: string[];
  lanes: Record<string, Lane>;
  llmCalls: number;
  toolCalls: number;
  usage: Usage;
  estimatedCostUsd: number | null;
  durationMs: number | null;
  cacheHitAgeS: number | null;
  budgetWarnings: BudgetWarningData[];
  error: RunErrorData | null;
  lastSeq: number;
  eventCount: number;
}

const ZERO_USAGE: Usage = {
  input_tokens: 0,
  output_tokens: 0,
  cache_read_tokens: 0,
  cache_write_tokens: 0,
};

// DESIGN §17.2 — initial (empty) state.
export function initialTraceState(): TraceViewState {
  return {
    status: "idle",
    requestId: null,
    startedAt: null,
    lastEventAt: null,
    models: {},
    laneOrder: [RUN_LANE],
    lanes: { [RUN_LANE]: newLane(RUN_LANE, "Request", null, null) },
    llmCalls: 0,
    toolCalls: 0,
    usage: { ...ZERO_USAGE },
    estimatedCostUsd: null,
    durationMs: null,
    cacheHitAgeS: null,
    budgetWarnings: [],
    error: null,
    lastSeq: -1,
    eventCount: 0,
  };
}

function newLane(id: string, label: string, text: string | null, type: ClaimType | null): Lane {
  return {
    id,
    label,
    text,
    claimType: type,
    stages: [],
    agents: [],
    items: [],
    round: 1,
    verdict: null,
    domains: {},
  };
}

function addUsage(a: Usage, b: Partial<Usage> | undefined): Usage {
  if (!b) return a;
  return {
    input_tokens: a.input_tokens + (b.input_tokens ?? 0),
    output_tokens: a.output_tokens + (b.output_tokens ?? 0),
    cache_read_tokens: a.cache_read_tokens + (b.cache_read_tokens ?? 0),
    cache_write_tokens: a.cache_write_tokens + (b.cache_write_tokens ?? 0),
  };
}

/** Tools whose successful call ends an agent loop (§6.1). */
export function isTerminalTool(tool: string): boolean {
  return tool.startsWith("submit_") || tool === "request_more_research";
}

function str(v: unknown): string | null {
  return typeof v === "string" && v.length > 0 ? v : null;
}

function strList(v: unknown): string[] {
  if (Array.isArray(v)) return v.filter((x): x is string => typeof x === "string");
  const s = str(v);
  return s ? [s] : [];
}

const PURPOSES: ReadonlySet<string> = new Set([
  "direct",
  "official",
  "counter",
  "context",
  "followup",
  "adjudication",
]);

// --------------------------------------------------------------- lane helpers

function laneIdFor(event: TraceEvent): string {
  return event.claim_id ?? RUN_LANE;
}

function withLane(
  state: TraceViewState,
  laneId: string,
  update: (lane: Lane) => Lane,
): TraceViewState {
  const existing = state.lanes[laneId];
  const lane = existing ?? newLane(laneId, laneId, null, null);
  const laneOrder = existing ? state.laneOrder : [...state.laneOrder, laneId];
  return { ...state, laneOrder, lanes: { ...state.lanes, [laneId]: update(lane) } };
}

function upsertStage(lane: Lane, stage: StageView): Lane {
  const idx = lane.stages.findIndex((s) => s.stage === stage.stage);
  if (idx === -1) return { ...lane, stages: [...lane.stages, stage] };
  const stages = lane.stages.slice();
  stages[idx] = stage;
  return { ...lane, stages };
}

function updateItem(lane: Lane, id: string, patch: (item: LaneItem) => LaneItem): Lane {
  const idx = lane.items.findIndex((i) => i.id === id);
  if (idx === -1) return lane;
  const items = lane.items.slice();
  const current = items[idx];
  if (current) items[idx] = patch(current);
  return { ...lane, items };
}

/** Index of the latest running run of `agent` in the lane (or -1). */
function runningAgentIndex(lane: Lane, agent: AgentName | null): number {
  for (let i = lane.agents.length - 1; i >= 0; i--) {
    const a = lane.agents[i];
    if (a && a.status === "running" && (agent === null || a.agent === agent)) return i;
  }
  return -1;
}

function patchRunningAgent(
  lane: Lane,
  agent: AgentName | null,
  patch: (a: AgentView) => AgentView,
): Lane {
  const idx = runningAgentIndex(lane, agent);
  if (idx === -1) return lane;
  const agents = lane.agents.slice();
  const current = agents[idx];
  if (current) agents[idx] = patch(current);
  return { ...lane, agents };
}

// --------------------------------------------------------------- reducer

// DESIGN §17.2 — apply one event. Duplicate / out-of-order (seq ≤ lastSeq) events are ignored.
export function traceReducer(state: TraceViewState, event: TraceEvent): TraceViewState {
  if (typeof event.seq === "number" && event.seq <= state.lastSeq) return state;
  let next: TraceViewState = {
    ...state,
    lastSeq: typeof event.seq === "number" ? event.seq : state.lastSeq,
    eventCount: state.eventCount + 1,
    lastEventAt: event.ts ?? state.lastEventAt,
    requestId: state.requestId ?? event.request_id ?? null,
    status: state.status === "idle" ? "running" : state.status,
  };
  const laneId = laneIdFor(event);

  switch (event.type) {
    case "run_started": {
      const d = event.data;
      next = { ...next, startedAt: event.ts, models: { ...d.models }, requestId: event.request_id };
      break;
    }
    case "cache_hit":
      next = { ...next, cacheHitAgeS: event.data.age_s };
      break;
    case "stage_started":
    case "stage_finished": {
      const d = event.data;
      const status: StageStatus = event.type === "stage_started" ? "started" : d.status;
      next = withLane(next, laneId, (lane) =>
        upsertStage(lane, {
          stage: d.stage ?? event.stage ?? "intake",
          status,
          durationMs: d.duration_ms ?? null,
          detail: d.detail ?? null,
        }),
      );
      break;
    }
    case "claims_extracted": {
      let s = next;
      event.data.claims.forEach((c, i) => {
        const existing = s.lanes[c.id];
        const lane: Lane = existing
          ? { ...existing, label: `Claim ${i + 1}`, text: c.text, claimType: c.type }
          : newLane(c.id, `Claim ${i + 1}`, c.text, c.type);
        s = {
          ...s,
          laneOrder: s.laneOrder.includes(c.id) ? s.laneOrder : [...s.laneOrder, c.id],
          lanes: { ...s.lanes, [c.id]: lane },
        };
      });
      next = s;
      break;
    }
    case "agent_started": {
      const d = event.data;
      next = withLane(next, laneId, (lane) => ({
        ...lane,
        round: Math.max(lane.round, d.round ?? 1),
        agents: [
          ...lane.agents,
          {
            key: `${d.agent}#${lane.agents.length}`,
            agent: d.agent,
            round: d.round ?? 1,
            tier: d.tier,
            model: d.model,
            status: "running",
            turns: 0,
            toolCalls: 0,
            llmCalls: 0,
            durationMs: null,
            finishStatus: null,
            failureReason: null,
            terminalTool: null,
          },
        ],
      }));
      break;
    }
    case "llm_call": {
      const d = event.data;
      next = {
        ...next,
        llmCalls: next.llmCalls + 1,
        usage: addUsage(next.usage, d.usage),
      };
      next = withLane(next, laneId, (lane) =>
        patchRunningAgent(lane, event.agent, (a) => ({
          ...a,
          llmCalls: a.llmCalls + 1,
          turns: Math.max(a.turns, event.turn ?? a.turns),
        })),
      );
      break;
    }
    case "tool_call": {
      const d = event.data;
      const args = d.args_preview ?? {};
      const round = next.lanes[laneId]?.round ?? 1;
      let item: LaneItem;
      if (d.tool === "web_search") {
        const purpose = str(args.purpose);
        item = {
          kind: "query",
          id: d.call_id,
          agent: event.agent,
          round,
          query: str(args.query) ?? "(query hidden)",
          purpose: purpose && PURPOSES.has(purpose) ? (purpose as SearchPurpose) : null,
          status: "pending",
          summary: null,
        };
      } else if (d.tool === "fetch_page") {
        const ids = [...strList(args.source_id), ...strList(args.source_ids)];
        const known = next.lanes[laneId]?.domains ?? {};
        const firstId = ids[0];
        item = {
          kind: "fetch",
          id: d.call_id,
          agent: event.agent,
          sourceIds: ids,
          domain: str(args.domain) ?? (firstId ? (known[firstId] ?? null) : null),
          status: "pending",
          summary: null,
        };
      } else {
        const domains = [...strList(args.domain), ...strList(args.domains)];
        item = {
          kind: "tool",
          id: d.call_id,
          agent: event.agent,
          tool: d.tool,
          terminal: isTerminalTool(d.tool),
          detail: domains.length > 0 ? domains.join(", ") : null,
          status: "pending",
          summary: null,
        };
      }
      next = { ...next, toolCalls: next.toolCalls + 1 };
      next = withLane(next, laneId, (lane) => {
        const withItem = { ...lane, items: [...lane.items, item] };
        return patchRunningAgent(withItem, event.agent, (a) => ({
          ...a,
          toolCalls: a.toolCalls + 1,
        }));
      });
      break;
    }
    case "tool_result": {
      const d = event.data;
      const status: ItemStatus = d.skipped ? "skipped" : d.ok ? "ok" : "error";
      next = withLane(next, laneId, (lane) =>
        updateItem(lane, d.call_id, (item) =>
          item.kind === "query" || item.kind === "fetch" || item.kind === "tool"
            ? { ...item, status, summary: d.summary || null }
            : item,
        ),
      );
      break;
    }
    case "validation_error": {
      const d = event.data;
      next = withLane(next, laneId, (lane) => ({
        ...lane,
        items: [
          ...lane.items,
          {
            kind: "validation",
            id: `v${event.seq}`,
            agent: event.agent,
            tool: d.tool,
            message: d.message,
          },
        ],
      }));
      break;
    }
    case "agent_finished": {
      const d = event.data;
      const failed = d.failure_reason !== null && d.failure_reason !== undefined;
      next = withLane(next, laneId, (lane) =>
        patchRunningAgent(lane, event.agent, (a) => ({
          ...a,
          status: failed ? "failed" : "done",
          turns: d.turns,
          toolCalls: d.tool_calls,
          durationMs: d.duration_ms,
          finishStatus: d.status,
          failureReason: d.failure_reason ?? null,
          terminalTool: d.terminal_tool ?? null,
        })),
      );
      break;
    }
    case "sources_selected": {
      const d = event.data;
      next = withLane(next, laneId, (lane) => {
        const domains = { ...lane.domains };
        d.source_ids.forEach((id, i) => {
          const dom = d.domains[i];
          if (dom) domains[id] = dom;
        });
        // Back-fill domains on fetch chips that were issued before selection.
        const items = lane.items.map((it) =>
          it.kind === "fetch" && !it.domain && it.sourceIds[0] && domains[it.sourceIds[0]]
            ? { ...it, domain: domains[it.sourceIds[0]] ?? null }
            : it,
        );
        return {
          ...lane,
          domains,
          items: [
            ...items,
            {
              kind: "sources",
              id: `s${event.seq}`,
              round: d.round,
              sourceIds: d.source_ids,
              domains: d.domains,
              counterEvidenceFound: d.counter_evidence_found,
              droppedLowCredibility: d.dropped_low_credibility,
            },
          ],
        };
      });
      break;
    }
    case "research_requested": {
      const d = event.data;
      next = withLane(next, laneId, (lane) => ({
        ...lane,
        round: d.granted ? Math.max(lane.round, d.round) : lane.round,
        items: [
          ...lane.items,
          {
            kind: "research",
            id: `r${event.seq}`,
            round: d.round,
            target: d.target,
            missing: d.missing,
            suggestedQueries: d.suggested_queries,
            granted: d.granted,
          },
        ],
      }));
      break;
    }
    case "claim_verdict": {
      const d = event.data;
      next = withLane(next, d.claim_id ?? laneId, (lane) => ({ ...lane, verdict: d }));
      break;
    }
    case "budget_warning":
      next = { ...next, budgetWarnings: [...next.budgetWarnings, event.data] };
      break;
    case "degradation": {
      const d = event.data;
      next = withLane(next, laneId, (lane) => ({
        ...lane,
        items: [
          ...lane.items,
          { kind: "degradation", id: `d${event.seq}`, flag: d.flag, detail: d.detail ?? "" },
        ],
      }));
      break;
    }
    case "run_finished": {
      const d = event.data;
      next = {
        ...next,
        status: "finished",
        durationMs: d.duration_ms,
        llmCalls: d.llm_calls,
        toolCalls: d.tool_calls,
        usage: { ...ZERO_USAGE, ...d.usage },
        estimatedCostUsd: d.estimated_cost_usd,
      };
      next = closeRunningAgents(next);
      break;
    }
    case "run_error":
      next = closeRunningAgents({ ...next, status: "error", error: event.data });
      break;
    default:
      // Unknown event types (forward-compatible) only bump counters.
      break;
  }
  return next;
}

// DESIGN §17.2 — at end of run no spinner may keep spinning. AUDIT-COR-M-2: an agent with no
// agent_finished by then timed out or was cancelled, so it is shown as failed, never as done.
function closeRunningAgents(state: TraceViewState): TraceViewState {
  const lanes: Record<string, Lane> = {};
  for (const [id, lane] of Object.entries(state.lanes)) {
    lanes[id] = lane.agents.some((a) => a.status === "running")
      ? {
          ...lane,
          agents: lane.agents.map((a) => (a.status === "running" ? { ...a, status: "failed", failureReason: a.failureReason ?? "unfinished" } : a)),
        }
      : lane;
  }
  return { ...state, lanes };
}

// DESIGN §17.2 — fold a whole event list (fixtures, replays).
export function reduceAll(events: readonly TraceEvent[], start?: TraceViewState): TraceViewState {
  return events.reduce(traceReducer, start ?? initialTraceState());
}

// DESIGN §17.2 — lanes for display: the run lane first, then claims in extraction order.
export function orderedLanes(state: TraceViewState): Lane[] {
  return state.laneOrder
    .map((id) => state.lanes[id])
    .filter((l): l is Lane => l !== undefined)
    .filter((l) => l.id !== RUN_LANE || l.stages.length > 0 || l.agents.length > 0 || l.items.length > 0);
}

/** Total tokens across all usage kinds (§7.2 Usage.total_tokens). */
export function totalTokens(u: Usage): number {
  return u.input_tokens + u.output_tokens + u.cache_read_tokens + u.cache_write_tokens;
}
