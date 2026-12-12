// Sidebar App: live trace panel from streamed events, results for every verdict type,
// error states (per code, 429 wait), all-claims-failed single Retry, abort on unmount (UT-UI-07).
import { describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { App, announcement } from "../src/sidebar/App";
import type { VerifyFn } from "../src/sidebar/App";
import { AgentTracePanel, formatElapsed } from "../src/sidebar/components/AgentTracePanel";
import { ApiError } from "../src/sidebar/api";
import { reduceAll } from "../src/sidebar/traceReducer";
import type { VerificationResult, VerifyRequest } from "../src/sidebar/types";
import { ALL_FAILED, ALL_VERDICTS, RESULT, TRACE_EVENTS } from "./helpers";

const REQ: VerifyRequest = {
  highlighted_text: "Country Z produces more solar power than any other nation.",
  source_url: "https://news.example.com/article/123",
};

function resolvingVerify(result: VerificationResult, emitAll = true): VerifyFn {
  return vi.fn(async (_req, onEvent) => {
    if (emitAll) TRACE_EVENTS.forEach(onEvent);
    return result;
  });
}

describe("App", () => {
  it("renders the trace panel, overall summary, cross-claim conflicts and every verdict type", async () => {
    render(<App verify={resolvingVerify(ALL_VERDICTS)} initialRequest={REQ} />);
    await screen.findByText("1 of 5 claims false");
    expect(screen.getByRole("region", { name: "Agent trace" })).toBeInTheDocument();
    expect(screen.getByText("How this was checked")).toBeInTheDocument();
    for (const label of ["Verified", "False", "Disputed", "Misleading", "Unverifiable"]) {
      expect(screen.getAllByRole("article", { name: new RegExp(`: ${label}$`) }).length).toBeGreaterThan(0);
    }
    expect(screen.getByRole("note", { name: "Conflicts between claims" })).toBeInTheDocument();
  });

  it("announces verdicts in the ARIA live region", async () => {
    render(<App verify={resolvingVerify(RESULT)} initialRequest={REQ} />);
    await waitFor(() =>
      expect(screen.getByText(/Verification complete\. Claim 1: Verified\. Claim 2: Misleading\./)).toBeInTheDocument(),
    );
    expect(announcement(RESULT)).toBe("Verification complete. Claim 1: Verified. Claim 2: Misleading.");
  });

  it("all-claims-failed shows a single Retry that re-runs the same request", async () => {
    const verify = vi.fn<VerifyFn>().mockResolvedValueOnce(ALL_FAILED).mockResolvedValueOnce(RESULT);
    render(<App verify={verify} initialRequest={REQ} />);
    await screen.findByText("Verification timed out. Please try again.");
    expect(screen.getAllByRole("button", { name: "Retry" })).toHaveLength(1);
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await screen.findByText("1 of 2 claims misleading");
    expect(verify).toHaveBeenCalledTimes(2);
    expect(verify.mock.calls[1]![0]).toEqual(REQ);
  });

  it("429 shows the wait text and a Retry", async () => {
    const verify = vi.fn<VerifyFn>().mockRejectedValue(new ApiError("rate_limit_exceeded", 429, "x", 42));
    render(<App verify={verify} initialRequest={REQ} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many requests");
    expect(screen.getByText("Please wait 42 seconds before retrying.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("no_claims (in-stream error) shows its message without Retry", async () => {
    const verify = vi.fn<VerifyFn>().mockRejectedValue(new ApiError("no_claims", 422, "x"));
    render(<App verify={verify} initialRequest={REQ} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("No checkable factual claims");
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  it("network error offers the backend-URL settings shortcut", async () => {
    const verify = vi.fn<VerifyFn>().mockRejectedValue(new ApiError("network_error", 0, "x"));
    render(<App verify={verify} initialRequest={REQ} />);
    await screen.findByRole("alert");
    expect(screen.getByRole("button", { name: "Check backend URL" })).toBeInTheDocument();
  });

  it("shows fake staged progress when the stream fell back to JSON", async () => {
    const verify: VerifyFn = (_r, _e, _s, opts) => {
      opts?.onFallback?.();
      return new Promise(() => undefined);
    };
    render(<App verify={verify} initialRequest={REQ} />);
    expect(await screen.findByText(/Live agent trace unavailable/)).toBeInTheDocument();
  });

  it("ut_ui_07_unmount_aborts_the_in_flight_stream", async () => {
    let seen: AbortSignal | null = null;
    const verify: VerifyFn = (_r, _e, signal) => {
      seen = signal;
      return new Promise(() => undefined);
    };
    const { unmount } = render(<App verify={verify} initialRequest={REQ} />);
    await waitFor(() => expect(seen).not.toBeNull());
    expect(seen!.aborted).toBe(false);
    unmount();
    expect(seen!.aborted).toBe(true);
  });

  it("ut_ui_07_close_button_aborts_and_asks_the_page_to_close", async () => {
    let seen: AbortSignal | null = null;
    const verify: VerifyFn = (_r, _e, signal) => {
      seen = signal;
      return new Promise(() => undefined);
    };
    render(<App verify={verify} initialRequest={REQ} />);
    await waitFor(() => expect(seen).not.toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "Close ClaimTrace sidebar" }));
    expect(seen!.aborted).toBe(true);
  });

  it("starts on VERIFY_REQUEST only from the embedding parent window", async () => {
    const verify = resolvingVerify(RESULT, false);
    render(<App verify={verify} />);
    act(() => {
      window.dispatchEvent(new MessageEvent("message", { data: { type: "VERIFY_REQUEST", payload: REQ }, source: null }));
    });
    expect(verify).not.toHaveBeenCalled();
  });
});

describe("AgentTracePanel", () => {
  it("renders lanes, purposes, domain chips, re-research and header stats", () => {
    render(<AgentTracePanel state={reduceAll(TRACE_EVENTS)} />);
    expect(screen.getByText("How this was checked")).toBeInTheDocument();
    expect(screen.getByText("41s")).toBeInTheDocument();
    expect(screen.getByText("13 LLM calls")).toBeInTheDocument();
    expect(screen.getByText("$0.210")).toBeInTheDocument();
    expect(screen.getByRole("listitem", { name: "Claim 1" })).toBeInTheDocument();
    const counter = screen.getByText("counter");
    expect(counter).toHaveAttribute("data-highlight", "true");
    expect(screen.getByText("Country Z solar generation 2025 TWh ranking")).toBeInTheDocument();
    expect(screen.getByText("iea.org · S1")).toBeInTheDocument();
    expect(screen.getByText(/Judge asked for more evidence: Share of coal/)).toBeInTheDocument();
    expect(screen.getByText(/Budget nearly used: Tokens/)).toBeInTheDocument();
  });

  it("shows thinking spinners mid-run and collapses", () => {
    const idx = TRACE_EVENTS.findIndex((e) => e.type === "tool_call" && e.claim_id === "c1");
    render(<AgentTracePanel state={reduceAll(TRACE_EVENTS.slice(0, idx + 1))} now={() => Date.parse("2026-12-11T10:00:30Z")} />);
    expect(screen.getByText("Agents at work")).toBeInTheDocument();
    expect(screen.getAllByText("thinking…").length).toBeGreaterThan(0);
    expect(screen.getByLabelText("searching")).toBeInTheDocument();
    const toggle = screen.getByRole("button", { expanded: true });
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("thinking…")).not.toBeInTheDocument();
  });

  it("formats elapsed time", () => {
    expect([formatElapsed(900), formatElapsed(59_000), formatElapsed(61_000)]).toEqual(["1s", "59s", "1m 01s"]);
  });
});
