// DESIGN §17 — sidebar app: receives the selection from the content script, streams the
// verification (live agent trace), then renders the overall summary, cross-claim conflicts
// and one VerdictCard per claim. Error states: request errors (per code, 429 wait text) and
// the all-claims-failed single Retry. AbortController cancels the stream on close/unmount.
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { isAbortError, verifyStream } from "./api";
import type { StreamOptions } from "./api";
import { initialTraceState, traceReducer } from "./traceReducer";
import type { TraceViewState } from "./traceReducer";
import type { TraceEvent, VerificationResult, VerifyRequest } from "./types";
import type { ClaimReply, ContentToSidebarMessage, SidebarToContentMessage } from "../messages";
import { readNonce } from "../backgroundRouter";
import {
  VERDICT_LABEL,
  allClaimsFailedMessage,
  errorView,
  overallSummary,
  pct,
} from "./resultState";
import type { ErrorView } from "./resultState";
import { AgentTracePanel } from "./components/AgentTracePanel";
import { VerdictCard } from "./components/VerdictCard";
import { CrossClaimConflicts } from "./components/ConflictNote";
import { ErrorBanner } from "./components/ErrorBanner";
import { FallbackProgress } from "./components/FallbackProgress";
import { VerdictPill } from "./components/VerdictPill";

export type VerifyFn = (
  req: VerifyRequest,
  onEvent: (event: TraceEvent) => void,
  signal: AbortSignal,
  opts?: StreamOptions,
) => Promise<VerificationResult>;

type Phase =
  | { status: "idle" }
  | { status: "running"; fallback: boolean }
  | { status: "success"; result: VerificationResult }
  | { status: "error"; view: ErrorView };

type TraceAction = { kind: "event"; event: TraceEvent } | { kind: "reset" };

function traceStore(state: TraceViewState, action: TraceAction): TraceViewState {
  return action.kind === "reset" ? initialTraceState() : traceReducer(state, action.event);
}

// DESIGN §17.3 — text for the ARIA live region once verdicts arrive.
export function announcement(result: VerificationResult): string {
  const parts = result.verdicts.map(
    (v, i) => `Claim ${i + 1}: ${v.error_flag ? "could not be checked" : VERDICT_LABEL[v.verdict]}`,
  );
  return `Verification complete. ${parts.join(". ")}.`;
}

/** AUDIT-SEC-M-3 — claims the stashed verify request from the background by nonce. */
export type ClaimRequestFn = (nonce: string) => Promise<ClaimReply>;

const defaultClaimRequest: ClaimRequestFn = async (nonce) => {
  try {
    const reply = (await chrome.runtime.sendMessage({ type: "CT_CLAIM_REQUEST", nonce })) as ClaimReply | undefined;
    return reply ?? null;
  } catch {
    return null; // not running inside the extension (tests / dev page)
  }
};

// One claim per (claim function, nonce): React StrictMode re-runs effects in development, and a
// stashed request can be claimed only once.
const claimCache = new WeakMap<ClaimRequestFn, Map<string, Promise<ClaimReply>>>();

function claimOnce(fn: ClaimRequestFn, nonce: string): Promise<ClaimReply> {
  let perFn = claimCache.get(fn);
  if (!perFn) {
    perFn = new Map();
    claimCache.set(fn, perFn);
  }
  let pending = perFn.get(nonce);
  if (!pending) {
    pending = fn(nonce);
    perFn.set(nonce, pending);
  }
  return pending;
}

function postToParent(msg: SidebarToContentMessage, targetOrigin: string | null): void {
  // AUDIT-SEC-M-3 — only to the page origin the background vouched for; never "*".
  if (targetOrigin && window.parent && window.parent !== window) window.parent.postMessage(msg, targetOrigin);
}

function openOptions(): void {
  try {
    void chrome.runtime.sendMessage({ type: "CT_OPEN_OPTIONS" });
  } catch {
    // not running inside the extension (tests / dev page)
  }
}

export interface AppProps {
  verify?: VerifyFn;
  /** Start immediately with this request (tests / dev harness) instead of waiting for the content script. */
  initialRequest?: VerifyRequest;
  /** AUDIT-SEC-M-3 — how to claim the request (default: chrome.runtime → background stash). */
  claimRequest?: ClaimRequestFn;
  /** AUDIT-SEC-M-3 — the request nonce (default: from location.hash, `#req=<nonce>`). */
  nonce?: string | null;
}

export function App({ verify = verifyStream, initialRequest, claimRequest = defaultClaimRequest, nonce }: AppProps) {
  const parentOrigin = useRef<string | null>(null);
  const [phase, setPhase] = useState<Phase>({ status: "idle" });
  const [trace, dispatch] = useReducer(traceStore, undefined, initialTraceState);
  const [live, setLive] = useState("");
  const abortRef = useRef<AbortController | null>(null);
  const lastRequest = useRef<VerifyRequest | null>(null);
  const headingRef = useRef<HTMLHeadingElement | null>(null);

  const run = useCallback(
    (req: VerifyRequest) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      lastRequest.current = req;
      dispatch({ kind: "reset" });
      setPhase({ status: "running", fallback: false });
      setLive("Checking the selected text…");
      verify(req, (event) => dispatch({ kind: "event", event }), controller.signal, {
        onFallback: () => {
          if (!controller.signal.aborted) setPhase({ status: "running", fallback: true });
        },
      })
        .then((result) => {
          if (controller.signal.aborted) return;
          setPhase({ status: "success", result });
          setLive(announcement(result));
        })
        .catch((err: unknown) => {
          if (controller.signal.aborted || isAbortError(err)) return;
          const view = errorView(err);
          setPhase({ status: "error", view });
          setLive(`Verification failed. ${view.message}`);
        });
    },
    [verify],
  );

  const close = useCallback(() => {
    abortRef.current?.abort();
    postToParent({ type: "CLOSE_SIDEBAR" }, parentOrigin.current);
  }, []);

  useEffect(() => {
    // AUDIT-SEC-M-3 — the request comes only from the background stash, keyed by our nonce.
    const token = nonce === undefined ? readNonce(window.location.hash) : nonce;
    if (!token) return;
    let cancelled = false;
    void claimOnce(claimRequest, token).then((reply) => {
      if (cancelled || !reply) return;
      parentOrigin.current = reply.parentOrigin;
      run({ highlighted_text: reply.request.highlighted_text, source_url: reply.request.source_url });
    });
    return () => {
      cancelled = true;
    };
  }, [nonce, claimRequest, run]);

  useEffect(() => {
    headingRef.current?.focus(); // DESIGN §17.3 — keyboard focus moves to the sidebar
    const onMessage = (event: MessageEvent): void => {
      // Only our embedder, from the page origin the background vouched for, and only scrolling:
      // the sidebar never accepts a verify request through postMessage (AUDIT-SEC-M-3).
      if (event.source !== window.parent || window.parent === window) return;
      if (!parentOrigin.current || event.origin !== parentOrigin.current) return;
      const msg = event.data as ContentToSidebarMessage | null;
      if (!msg || typeof msg !== "object") return;
      if (msg.type === "SCROLL_SIDEBAR" && typeof msg.deltaY === "number") window.scrollBy(0, msg.deltaY);
    };
    const onKey = (e: KeyboardEvent): void => {
      if (e.key === "Escape") close();
    };
    window.addEventListener("message", onMessage);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("message", onMessage);
      window.removeEventListener("keydown", onKey);
      abortRef.current?.abort();
    };
  }, [close]);

  useEffect(() => {
    if (initialRequest) run(initialRequest);
  }, [initialRequest, run]);

  const retry = (): void => {
    if (lastRequest.current) run(lastRequest.current);
  };

  const showTrace = trace.eventCount > 0;

  return (
    <div className="ct-root">
      <header className="ct-header">
        <h1 className="ct-wordmark" ref={headingRef} tabIndex={-1}>
          CLAIM<span>TRACE</span>
        </h1>
        <div className="ct-header-actions">
          <button type="button" className="ct-icon-btn" onClick={openOptions} aria-label="Open ClaimTrace settings">
            ⚙
          </button>
          <button type="button" className="ct-icon-btn" onClick={close} aria-label="Close ClaimTrace sidebar">
            ✕
          </button>
        </div>
      </header>

      <div className="ct-sr-only" role="status" aria-live="polite" aria-atomic="true">
        {live}
      </div>

      <main className="ct-body">
        {phase.status === "idle" && <p className="ct-dim">Waiting for a selection to verify…</p>}

        {showTrace && <AgentTracePanel state={trace} defaultOpen={phase.status === "running"} key={trace.requestId ?? "trace"} />}

        {phase.status === "running" && !showTrace && (phase.fallback ? <FallbackProgress /> : <Connecting />)}

        {phase.status === "error" && (
          <>
            <ErrorBanner
              message={phase.view.message}
              retryAfter={phase.view.retryAfter}
              canRetry={phase.view.canRetry}
              onRetry={retry}
            />
            {(phase.view.code === "network_error" || phase.view.code === "forbidden_origin") && (
              <button type="button" className="ct-btn" onClick={openOptions}>
                Check backend URL
              </button>
            )}
          </>
        )}

        {phase.status === "success" && <Results result={phase.result} onRetry={retry} />}
      </main>
    </div>
  );
}

function Connecting() {
  return (
    <div className="ct-connecting" role="status">
      <span className="ct-spinner" aria-hidden="true" /> Connecting to the agents…
    </div>
  );
}

// DESIGN §17.1/§17.3 — overall summary, cross-claim conflicts and the claim cards.
export function Results({ result, onRetry }: { result: VerificationResult; onRetry: () => void }) {
  const allFailed = allClaimsFailedMessage(result.verdicts);
  if (allFailed) {
    return <ErrorBanner title="No claim could be checked" message={allFailed} retryAfter={null} canRetry onRetry={onRetry} />;
  }
  const summary = overallSummary(result.verdicts);
  const labelFor = (claimId: string): string => {
    const idx = result.verdicts.findIndex((v) => v.claim_id === claimId);
    return idx === -1 ? claimId : `Claim ${idx + 1}`;
  };
  return (
    <>
      <section className="ct-overall" aria-label="Overall result">
        <div className="ct-overall-top">
          {summary.headline && <VerdictPill verdict={summary.headline} />}
          <span className="ct-overall-text">{summary.headlineText}</span>
        </div>
        <div className="ct-overall-meta">
          <span>
            {result.claims_processed} claim{result.claims_processed === 1 ? "" : "s"}
          </span>
          {summary.averageConfidence !== null && <span>avg confidence {pct(summary.averageConfidence)}</span>}
          {summary.errored > 0 && <span>{summary.errored} could not be checked</span>}
          {result.cache_hit && <span>cached</span>}
        </div>
      </section>
      <CrossClaimConflicts conflicts={result.inter_claim_conflicts} claimLabel={labelFor} />
      {result.verdicts.map((v, i) => (
        <VerdictCard key={v.claim_id} verdict={v} index={i + 1} />
      ))}
    </>
  );
}
