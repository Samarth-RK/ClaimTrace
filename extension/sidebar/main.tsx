// §6.5, FR-7, FR-35, AC-19, §5.2, AC-23 — Full render tree + retry + language-gate message

import React, { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { verify, VerifyError } from "./api";
import type {
  VerificationResult,
  ContentToSidebarMessage,
  SidebarToContentMessage,
} from "./types";
import { ClaimCard } from "./components/ClaimCard";
import { LoadingState } from "./components/LoadingState";
import { RequestError } from "./components/RequestError";
import { InterConflictBanner } from "./components/InterConflictBanner";
import { allClaimsFailedMessage } from "./lib/resultState";
import "./styles.css";

type SidebarState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "success"; result: VerificationResult }
  | { status: "error"; message: string; retryAfter: number | null; canRetry: boolean };

function mapError(err: unknown): {
  message: string;
  retryAfter: number | null;
  canRetry: boolean;
} {
  if (err instanceof VerifyError) {
    if (err.status === 422 && err.errorCode === "language_not_supported") {
      return {
        message: "ClaimTrace currently supports English text only.",
        retryAfter: null,
        canRetry: false,
      };
    }
    if (err.status === 422 && err.errorCode === "no_claims") {
      return {
        message: "No verifiable factual claims were found in your selection.",
        retryAfter: null,
        canRetry: false,
      };
    }
    if (err.errorCode === "llm_unavailable") {
      // 503 — transient upstream LLM outage (NFR-8a). Retriable, not "no claims".
      return {
        message: "The analysis service is temporarily unavailable — please try again in a moment.",
        retryAfter: null,
        canRetry: true,
      };
    }
    if (err.status === 429) {
      return {
        message: "Too many requests — please wait before trying again.",
        retryAfter: err.retryAfterSeconds,
        canRetry: true,
      };
    }
    if (err.status === 0) {
      return {
        message: "No connection — check your network and retry.",
        retryAfter: null,
        canRetry: true,
      };
    }
  }
  return {
    message: "Verification failed — please try again.",
    retryAfter: null,
    canRetry: true,
  };
}

function Sidebar() {
  const [state, setState] = useState<SidebarState>({ status: "idle" });
  const abortRef = useRef<AbortController | null>(null);
  const lastPayload = useRef<{ highlighted_text: string; source_url: string } | null>(null);
  const headingRef = useRef<HTMLSpanElement | null>(null);

  const runVerification = useCallback((highlighted_text: string, source_url: string) => {
    abortRef.current?.abort();
    abortRef.current = new AbortController();
    lastPayload.current = { highlighted_text, source_url };
    setState({ status: "loading" });

    verify(highlighted_text, source_url, abortRef.current.signal)
      .then((result) => setState({ status: "success", result }))
      .catch((err: unknown) => {
        if ((err as Error).name === "AbortError") {
          setState({ status: "idle" });
          return;
        }
        setState({ status: "error", ...mapError(err) });
      });
  }, []);

  useEffect(() => {
    // Announce readiness to content.js (§6.5). content.js validates origin on
    // its side, so sending to "*" here is safe — SIDEBAR_READY carries no data.
    window.parent.postMessage(
      { type: "SIDEBAR_READY" } satisfies SidebarToContentMessage,
      "*"
    );
    // Move focus into the sidebar for keyboard users (FR-8a, AC-23)
    headingRef.current?.focus();

    const handleMessage = (event: MessageEvent) => {
      // NFR-16 — VERIFY_REQUEST is posted by content.js, which runs in the HOST
      // PAGE's context, so event.origin is the page origin (e.g.
      // https://en.wikipedia.org), NOT the extension origin. The correct trust
      // boundary for an embedded iframe is therefore SENDER IDENTITY: only accept
      // messages from our immediate embedder (window.parent); ignore anything
      // from nested frames or other windows.
      if (event.source !== window.parent) return;
      const msg = event.data as ContentToSidebarMessage;

      // Wheel forwarded from the host-page content script (cross-origin iframe
      // scroll fix) — scroll our own document by the delta.
      if (msg?.type === "SCROLL_SIDEBAR") {
        window.scrollBy(0, msg.deltaY);
        return;
      }

      if (msg?.type !== "VERIFY_REQUEST") return;
      console.log("[ClaimTrace] sidebar received VERIFY_REQUEST — verifying");
      runVerification(msg.payload.highlighted_text, msg.payload.source_url);
    };

    window.addEventListener("message", handleMessage);
    return () => {
      window.removeEventListener("message", handleMessage);
      abortRef.current?.abort();
    };
  }, [runVerification]);

  const handleClose = () => {
    window.parent.postMessage(
      { type: "CLOSE_SIDEBAR" } satisfies SidebarToContentMessage,
      "*"
    );
  };

  const handleRetry = () => {
    if (lastPayload.current) {
      runVerification(lastPayload.current.highlighted_text, lastPayload.current.source_url);
    }
  };

  // §5.2 / FR-35 — if every claim failed (e.g. all timed out), show a single
  // top-level retry instead of N error cards. Otherwise render the card list.
  const renderSuccess = (result: VerificationResult) => {
    const allFailedMessage = allClaimsFailedMessage(result.verdicts);
    if (allFailedMessage) {
      return (
        <RequestError
          message={allFailedMessage}
          retryAfter={null}
          canRetry
          onRetry={handleRetry}
        />
      );
    }

    const goodVerdicts = result.verdicts.filter((v) => !v.error_flag);
    const trustScore =
      goodVerdicts.length > 0
        ? Math.round(
            (goodVerdicts.reduce((s, v) => s + v.confidence, 0) /
              goodVerdicts.length) *
              100
          )
        : 0;

    const scoreColor =
      trustScore >= 65 ? "ct-score-high" :
      trustScore >= 40 ? "ct-score-mid"  :
                         "ct-score-low";

    return (
      <>
        <div
          className="ct-trust-bar"
          title="Average confidence across all claims, from 0 to 100 — higher means stronger, more-agreeing sources"
        >
          <div className={`ct-trust-score ${scoreColor}`}>{trustScore}</div>
          <div className="ct-trust-meta">
            <div className="ct-trust-label">Overall confidence (0–100)</div>
            <div className="ct-trust-track">
              <div className={`ct-trust-fill ${scoreColor}`} style={{ width: `${trustScore}%` }} />
            </div>
          </div>
          <div className="ct-scan-tag">
            {result.claims_processed}{" "}
            {result.claims_processed === 1 ? "claim" : "claims"}
          </div>
        </div>
        <InterConflictBanner conflicts={result.inter_claim_conflicts} />
        {result.verdicts.map((v, i) => (
          <ClaimCard key={v.claim_id} verdict={v} index={i + 1} />
        ))}
      </>
    );
  };

  return (
    <div className="ct-root">
      <header className="ct-header">
        <span className="ct-wordmark" ref={headingRef} tabIndex={-1}>
          CLAIM<span>TRACE</span>
        </span>
        <button className="ct-close" onClick={handleClose} aria-label="Close ClaimTrace sidebar">
          ✕
        </button>
      </header>

      <main className="ct-body">
        {state.status === "idle" && (
          <p className="ct-info">Waiting for a selection to verify…</p>
        )}

        {state.status === "loading" && <LoadingState />}

        {state.status === "error" && (
          <RequestError
            message={state.message}
            retryAfter={state.retryAfter}
            canRetry={state.canRetry}
            onRetry={handleRetry}
          />
        )}

        {state.status === "success" && renderSuccess(state.result)}
      </main>
    </div>
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("ClaimTrace: #root element not found in sidebar.");
createRoot(root).render(
  <React.StrictMode>
    <Sidebar />
  </React.StrictMode>
);
