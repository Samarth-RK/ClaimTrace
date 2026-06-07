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
import "./styles.css";

const EXTENSION_ORIGIN = chrome.runtime.getURL("").slice(0, -1);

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
      if (event.origin !== EXTENSION_ORIGIN) return; // NFR-16
      const msg = event.data as ContentToSidebarMessage;
      if (msg?.type !== "VERIFY_REQUEST") return;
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

        {state.status === "success" && (
          <>
            <div className="ct-meta">
              <span>
                {state.result.claims_processed}{" "}
                {state.result.claims_processed === 1 ? "claim" : "claims"}
              </span>
              <span>{(state.result.pipeline_duration_ms / 1000).toFixed(1)}s</span>
            </div>
            <InterConflictBanner conflicts={state.result.inter_claim_conflicts} />
            {state.result.verdicts.map((v) => (
              <ClaimCard key={v.claim_id} verdict={v} />
            ))}
          </>
        )}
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
