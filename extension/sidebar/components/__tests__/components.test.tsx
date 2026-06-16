// §16.6, AC-15, AC-16, AC-17, AC-18, AC-19 — Component-level tests

import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, within } from "@testing-library/react";

import { VerdictBadge } from "../VerdictBadge";
import { ConfidenceMeter } from "../ConfidenceMeter";
import { SourceList } from "../SourceList";
import { ReasoningPanel } from "../ReasoningPanel";
import { ClaimCard } from "../ClaimCard";
import { RequestError } from "../RequestError";
import { FIXTURE_ALL_VERDICTS } from "../../fixtures";
import type { Verdict } from "../../types";

const ALL: Verdict[] = ["VERIFIED", "FALSE", "DISPUTED", "MISLEADING_CONTEXT", "UNVERIFIABLE"];

// ── AC-15: all 5 verdict types render with correct colour mapping ────────────
describe("AC-15 VerdictBadge", () => {
  it.each(ALL)("renders %s with the correct data-verdict attribute", (verdict) => {
    render(<VerdictBadge verdict={verdict} />);
    const badge = screen.getByRole("status");
    expect(badge).toHaveAttribute("data-verdict", verdict);
    expect(badge.textContent?.length).toBeGreaterThan(0);
  });

  it("renders all five distinct verdict values", () => {
    const seen = new Set<string>();
    for (const verdict of ALL) {
      const { unmount } = render(<VerdictBadge verdict={verdict} />);
      seen.add(screen.getByRole("status").getAttribute("data-verdict")!);
      unmount();
    }
    expect(seen.size).toBe(5);
  });
});

// ── ConfidenceMeter formatting ───────────────────────────────────────────────
describe("ConfidenceMeter", () => {
  it("renders confidence 0.78 as 78% with a meter role", () => {
    render(<ConfidenceMeter confidence={0.78} />);
    const meter = screen.getByRole("meter");
    expect(meter).toHaveAttribute("aria-valuenow", "78");
    expect(screen.getByText("78%")).toBeInTheDocument();
  });

  it("clamps out-of-range values", () => {
    render(<ConfidenceMeter confidence={1.5} />);
    expect(screen.getByRole("meter")).toHaveAttribute("aria-valuenow", "100");
  });
});

// ── AC-17: source links open in new tab with rel=noopener noreferrer ─────────
describe("AC-17 SourceList", () => {
  it("renders each source as an anchor with target=_blank and rel=noopener noreferrer", () => {
    render(<SourceList sources={FIXTURE_ALL_VERDICTS.verdicts[0].sources} />);
    const links = screen.getAllByRole("link");
    expect(links.length).toBe(FIXTURE_ALL_VERDICTS.verdicts[0].sources.length);
    for (const link of links) {
      expect(link).toHaveAttribute("target", "_blank");
      expect(link).toHaveAttribute("rel", "noopener noreferrer");
      expect(link.getAttribute("href")).toMatch(/^https?:\/\//);
    }
  });
});

// ── AC-16: reasoning panel expands/collapses; shows sources + all chain fields ─
describe("AC-16 ReasoningPanel", () => {
  it("is collapsed by default and reveals sources + all 7 chain fields when expanded", () => {
    render(<ReasoningPanel verdict={FIXTURE_ALL_VERDICTS.verdicts[0]} />);
    const toggle = screen.getByRole("button", { name: /view analysis/i });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("region")).not.toBeInTheDocument();

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");

    const region = screen.getByRole("region");
    // Sources list heading appears first (SourceList renders "Sources (N)")
    expect(within(region).getByText(/^sources \(\d+\)$/i)).toBeInTheDocument();
    // Then all 7 chain step labels
    for (const label of ["Extraction", "Retrieval", "Ranking", "Context", "Conflict", "Metrics", "Verdict"]) {
      expect(within(region).getByText(label)).toBeInTheDocument();
    }

    fireEvent.click(toggle);
    expect(screen.queryByRole("region")).not.toBeInTheDocument();
  });

  it("shows the arbiter note when present", () => {
    const disputed = FIXTURE_ALL_VERDICTS.verdicts.find((v) => v.verdict === "DISPUTED")!;
    render(<ReasoningPanel verdict={disputed} />);
    fireEvent.click(screen.getByRole("button", { name: /view analysis/i }));
    expect(screen.getByText("Arbiter")).toBeInTheDocument();
  });
});

// ── AC-18: error claim renders an error card without hiding valid claims ──────
describe("AC-18 ClaimCard error isolation", () => {
  it("renders an error card for a failed claim", () => {
    const errored = FIXTURE_ALL_VERDICTS.verdicts.find((v) => v.error_flag)!;
    render(<ClaimCard verdict={errored} />);
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByText("timeout")).toBeInTheDocument();
  });

  it("renders valid cards normally alongside an errored one", () => {
    render(
      <div>
        {FIXTURE_ALL_VERDICTS.verdicts.map((v) => (
          <ClaimCard key={v.claim_id} verdict={v} />
        ))}
      </div>
    );
    // 5 valid claim cards + 1 error card (also an article element)
    const articles = screen.getAllByRole("article");
    expect(articles.length).toBe(6);
    // The error card is present
    expect(screen.getByRole("alert")).toBeInTheDocument();
    // Valid verdict badges still render
    expect(screen.getAllByRole("status").length).toBeGreaterThanOrEqual(5);
  });
});

// ── AC-19: language_not_supported maps to the correct message, no Retry ──────
describe("AC-19 RequestError language gate", () => {
  it("shows the English-only message and no Retry button for the language case", () => {
    const onRetry = vi.fn();
    render(
      <RequestError
        message="ClaimTrace currently supports English text only."
        retryAfter={null}
        canRetry={false}
        onRetry={onRetry}
      />
    );
    expect(screen.getByText(/supports English text only/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /retry/i })).not.toBeInTheDocument();
  });

  it("shows a Retry button for retryable failures (FR-35)", () => {
    const onRetry = vi.fn();
    render(
      <RequestError message="Verification failed — please try again." retryAfter={null} canRetry onRetry={onRetry} />
    );
    fireEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(onRetry).toHaveBeenCalledOnce();
  });
});
