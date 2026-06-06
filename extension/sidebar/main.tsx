// §6.5, FR-5, FR-7, FR-8, §5.1, AC-13 — Phase 7 stub: postMessage handshake + API call

import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { verify, VerifyError } from "./api";
import type {
  VerificationResult,
  ContentToSidebarMessage,
  SidebarToContentMessage,
} from "./types";

const EXTENSION_ORIGIN = chrome.runtime.getURL("").slice(0, -1);

type SidebarState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "success"; result: VerificationResult }
  | { status: "error"; message: string; retryAfter: number | null };

function Sidebar() {
  const [state, setState] = useState<SidebarState>({ status: "idle" });
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    // Announce to content.js that the sidebar is mounted and ready (§6.5)
    // Using "*" targetOrigin: SIDEBAR_READY contains no sensitive data and
    // content.js validates all incoming messages against EXTENSION_ORIGIN.
    window.parent.postMessage(
      { type: "SIDEBAR_READY" } satisfies SidebarToContentMessage,
      "*"
    );

    const handleMessage = (event: MessageEvent) => {
      if (event.origin !== EXTENSION_ORIGIN) return;

      const msg = event.data as ContentToSidebarMessage;
      if (msg?.type !== "VERIFY_REQUEST") return;

      const { highlighted_text, source_url } = msg.payload;

      abortRef.current?.abort();
      abortRef.current = new AbortController();

      setState({ status: "loading" });

      verify(highlighted_text, source_url, abortRef.current.signal)
        .then((result) => {
          setState({ status: "success", result });
        })
        .catch((err: unknown) => {
          if ((err as Error).name === "AbortError") {
            setState({ status: "idle" });
            return;
          }
          let message = "An unexpected error occurred.";
          let retryAfter: number | null = null;
          if (err instanceof VerifyError) {
            if (err.status === 429) {
              message = "Too many requests — please wait before retrying.";
              retryAfter = err.retryAfterSeconds;
            } else if (err.status === 0) {
              message = "No connection — check your network and retry.";
            } else {
              message = `Verification failed (${err.errorCode ?? err.status}).`;
            }
          }
          setState({ status: "error", message, retryAfter });
        });
    };

    window.addEventListener("message", handleMessage);

    return () => {
      window.removeEventListener("message", handleMessage);
      abortRef.current?.abort();
    };
  }, []);

  const handleClose = () => {
    window.parent.postMessage(
      { type: "CLOSE_SIDEBAR" } satisfies SidebarToContentMessage,
      "*"
    );
  };

  // ── Phase 7 stub render — Phase 8 replaces with full component tree ────
  return (
    <div
      style={{
        fontFamily: "system-ui, -apple-system, sans-serif",
        fontSize: "13px",
        background: "#0f172a",
        color: "#e2e8f0",
        height: "100vh",
        display: "flex",
        flexDirection: "column",
        overflow: "hidden",
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          padding: "12px 16px",
          borderBottom: "1px solid #1e293b",
          flexShrink: 0,
        }}
      >
        <span style={{ fontWeight: 700, letterSpacing: "0.05em" }}>
          CLAIMTRACE
        </span>
        <button
          onClick={handleClose}
          aria-label="Close ClaimTrace sidebar"
          style={{
            background: "none",
            border: "none",
            color: "#94a3b8",
            cursor: "pointer",
            fontSize: "18px",
            lineHeight: 1,
            padding: "4px",
          }}
        >
          ✕
        </button>
      </div>

      <div style={{ flex: 1, overflow: "auto", padding: "16px" }}>
        {state.status === "idle" && (
          <p style={{ color: "#64748b" }}>Waiting for verification request…</p>
        )}
        {state.status === "loading" && (
          <p style={{ color: "#94a3b8" }}>Verifying claims…</p>
        )}
        {state.status === "error" && (
          <div>
            <p style={{ color: "#f87171" }}>{state.message}</p>
            {state.retryAfter != null && (
              <p style={{ color: "#94a3b8" }}>
                Retry in {state.retryAfter} seconds.
              </p>
            )}
          </div>
        )}
        {state.status === "success" && (
          // Phase 8 replaces this pre block with ClaimCard components
          <pre
            style={{
              fontSize: "10px",
              color: "#94a3b8",
              whiteSpace: "pre-wrap",
              wordBreak: "break-all",
              margin: 0,
            }}
          >
            {JSON.stringify(state.result, null, 2)}
          </pre>
        )}
      </div>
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
