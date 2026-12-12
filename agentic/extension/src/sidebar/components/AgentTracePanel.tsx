// DESIGN §17.2 — live agent trace: per-claim lanes with stage status, agent spinners,
// queries tagged by purpose (counter/context highlighted), fetches as domain chips, tool
// results, re-research requests and the final verdict chip. Header: elapsed time, LLM
// calls, tokens and estimated cost. Collapsible; stays above results ("How this was checked").
import { useEffect, useState } from "react";
import type { AgentView, Lane, LaneItem, TraceViewState } from "../traceReducer";
import { orderedLanes, totalTokens } from "../traceReducer";
import { AGENT_LABEL, PURPOSE_LABEL, STAGE_LABEL, humanize } from "./labels";
import { VerdictPill } from "./VerdictPill";
import { pct } from "../resultState";

const STATUS_ICON: Record<string, string> = {
  started: "◌",
  ok: "✓",
  partial: "◐",
  failed: "✕",
  skipped: "–",
};

export function formatElapsed(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s}s`;
  return `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
}

function formatTokens(n: number): string {
  return n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);
}

function useElapsed(state: TraceViewState, now: () => number): number | null {
  const [tick, setTick] = useState(0);
  const running = state.status === "running";
  useEffect(() => {
    if (!running) return undefined;
    const id = setInterval(() => setTick((t) => t + 1), 1000);
    return () => clearInterval(id);
  }, [running]);
  if (state.durationMs !== null) return state.durationMs;
  if (!state.startedAt) return null;
  const start = Date.parse(state.startedAt);
  if (Number.isNaN(start)) return null;
  void tick;
  const end = running ? now() : Date.parse(state.lastEventAt ?? state.startedAt);
  return Math.max(0, end - start);
}

function AgentRow({ a }: { a: AgentView }) {
  return (
    <li className="ct-agent" data-status={a.status}>
      {a.status === "running" ? (
        <span className="ct-spinner" aria-hidden="true" />
      ) : (
        <span className="ct-agent-icon" aria-hidden="true">
          {a.status === "failed" ? "✕" : "✓"}
        </span>
      )}
      <span className="ct-agent-name">{AGENT_LABEL[a.agent] ?? a.agent}</span>
      {a.round > 1 && <span className="ct-chip ct-chip-xs">round {a.round}</span>}
      <span className="ct-dim ct-small">
        {a.status === "running"
          ? "thinking…"
          : `${a.turns} turn${a.turns === 1 ? "" : "s"} · ${a.toolCalls} tool call${a.toolCalls === 1 ? "" : "s"}${
              a.durationMs !== null ? ` · ${formatElapsed(a.durationMs)}` : ""
            }`}
        {a.failureReason ? ` · ${humanize(a.failureReason)}` : ""}
      </span>
    </li>
  );
}

function ItemRow({ item }: { item: LaneItem }) {
  switch (item.kind) {
    case "query":
      return (
        <li className="ct-item" data-kind="query" data-status={item.status}>
          <span
            className="ct-purpose"
            data-purpose={item.purpose ?? "direct"}
            data-highlight={item.purpose === "counter" || item.purpose === "context" ? "true" : undefined}
          >
            {item.purpose ? PURPOSE_LABEL[item.purpose] : "search"}
          </span>
          <span className="ct-query-text">{item.query}</span>
          {item.status === "pending" ? (
            <span className="ct-spinner ct-spinner-sm" aria-label="searching" />
          ) : (
            item.summary && <span className="ct-item-summary">{item.summary}</span>
          )}
        </li>
      );
    case "fetch":
      return (
        <li className="ct-item" data-kind="fetch" data-status={item.status}>
          <span className="ct-item-label">read</span>
          <span className="ct-domain-chip" data-status={item.status} title={item.summary ?? undefined}>
            {item.domain ?? item.sourceIds.join(", ")}
            {item.domain && item.sourceIds[0] ? ` · ${item.sourceIds[0]}` : ""}
          </span>
          {item.status === "error" && <span className="ct-item-summary">{item.summary ?? "failed"}</span>}
        </li>
      );
    case "tool":
      return (
        <li className="ct-item" data-kind="tool" data-status={item.status}>
          <span className="ct-item-label">{item.terminal ? "submit" : "tool"}</span>
          <span className="ct-mono">{item.tool}</span>
          {item.detail && <span className="ct-dim ct-small">{item.detail}</span>}
          {item.summary && <span className="ct-item-summary">{item.summary}</span>}
        </li>
      );
    case "validation":
      return (
        <li className="ct-item" data-kind="validation">
          <span className="ct-item-label">retry</span>
          <span className="ct-small">
            {item.tool} rejected: {item.message}
          </span>
        </li>
      );
    case "sources":
      return (
        <li className="ct-item" data-kind="sources">
          <span className="ct-item-label">selected</span>
          <span className="ct-small">
            {item.sourceIds.length} source{item.sourceIds.length === 1 ? "" : "s"}
            {item.round > 1 ? " (round 2)" : ""}
            {item.counterEvidenceFound ? " · counter-evidence found" : ""}
            {item.droppedLowCredibility > 0 ? ` · ${item.droppedLowCredibility} low-credibility dropped` : ""}
          </span>
        </li>
      );
    case "research":
      return (
        <li className="ct-item" data-kind="research">
          <span className="ct-item-label">re-research</span>
          <span className="ct-small">
            Judge asked for more evidence: {item.missing}
            {item.granted ? "" : " (not granted)"}
          </span>
        </li>
      );
    case "degradation":
      return (
        <li className="ct-item" data-kind="degradation">
          <span className="ct-item-label">note</span>
          <span className="ct-small">
            {humanize(item.flag)}
            {item.detail ? `: ${item.detail}` : ""}
          </span>
        </li>
      );
  }
}

function LaneView({ lane }: { lane: Lane }) {
  return (
    <li className="ct-lane" aria-label={lane.label}>
      <div className="ct-lane-head">
        <span className="ct-lane-label">{lane.label}</span>
        {lane.verdict && (
          <>
            <VerdictPill verdict={lane.verdict.verdict} error={lane.verdict.error_flag !== null} small />
            {lane.verdict.error_flag === null && (
              <span className="ct-dim ct-small">{pct(lane.verdict.confidence)}</span>
            )}
          </>
        )}
      </div>
      {lane.text && <p className="ct-lane-text">{lane.text}</p>}
      {lane.stages.length > 0 && (
        <ol className="ct-stages" aria-label="Stages">
          {lane.stages.map((s) => (
            <li key={s.stage} className="ct-stage" data-status={s.status} title={s.detail ?? undefined}>
              <span aria-hidden="true">{STATUS_ICON[s.status] ?? "·"}</span> {STAGE_LABEL[s.stage] ?? s.stage}
              <span className="ct-sr-only"> {s.status}</span>
            </li>
          ))}
        </ol>
      )}
      {lane.agents.length > 0 && (
        <ul className="ct-agents">
          {lane.agents.map((a) => (
            <AgentRow key={a.key} a={a} />
          ))}
        </ul>
      )}
      {lane.items.length > 0 && (
        <ul className="ct-items">
          {lane.items.map((it) => (
            <ItemRow key={it.id} item={it} />
          ))}
        </ul>
      )}
    </li>
  );
}

export function AgentTracePanel({
  state,
  defaultOpen = true,
  now = Date.now,
}: {
  state: TraceViewState;
  defaultOpen?: boolean;
  now?: () => number;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const elapsed = useElapsed(state, now);
  const lanes = orderedLanes(state);
  const done = state.status === "finished" || state.status === "error";
  const title = done ? "How this was checked" : "Agents at work";
  const tokens = totalTokens(state.usage);

  return (
    <section className="ct-trace" aria-label="Agent trace" data-status={state.status}>
      <button
        type="button"
        className="ct-trace-toggle"
        aria-expanded={open}
        aria-controls="ct-trace-body"
        onClick={() => setOpen((o) => !o)}
      >
        <span className="ct-trace-title">
          {!done && state.status === "running" && <span className="ct-spinner ct-spinner-sm" aria-hidden="true" />}
          {title}
        </span>
        <span className="ct-trace-stats">
          {elapsed !== null && <span>{formatElapsed(elapsed)}</span>}
          <span>{state.llmCalls} LLM calls</span>
          <span>{state.toolCalls} tool calls</span>
          {tokens > 0 && <span>{formatTokens(tokens)} tokens</span>}
          {state.estimatedCostUsd !== null && <span>${state.estimatedCostUsd.toFixed(3)}</span>}
          <span className="ct-chevron" aria-hidden="true">
            ›
          </span>
        </span>
      </button>
      {open && (
        <div id="ct-trace-body" className="ct-trace-body">
          {state.cacheHitAgeS !== null && (
            <p className="ct-dim ct-small">
              Served from cache (checked {formatElapsed(state.cacheHitAgeS * 1000)} ago). Trace totals are from the
              original run.
            </p>
          )}
          {state.budgetWarnings.length > 0 && (
            <p className="ct-warn-text ct-small">
              Budget nearly used: {state.budgetWarnings.map((w) => humanize(w.dimension)).join(", ")}
            </p>
          )}
          {lanes.length === 0 ? (
            <p className="ct-dim ct-small">Waiting for the first agent…</p>
          ) : (
            <ul className="ct-lanes">
              {lanes.map((l) => (
                <LaneView key={l.id} lane={l} />
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
