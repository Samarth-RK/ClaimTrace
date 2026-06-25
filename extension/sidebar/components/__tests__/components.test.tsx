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
import { InterConflictBanner } from "../InterConflictBanner";
import { FIXTURE_ALL_VERDICTS } from "../../fixtures";
import type { RankedSource, Verdict } from "../../types";

function mkSource(
  domain: string,
  role: RankedSource["role"],
  extra: Partial<RankedSource> = {},
): RankedSource {
  return {
    url: `https://${domain}/x`,
    title: `Report from ${domain}`,
    snippet: "Evidence snippet of sufficient length to pass.",
    domain,
    published_at: null,
    retrieved_at: "2024-01-15T10:00:00Z",
    credibility_score: 7.0,
    relevance_score: 8.0,
    recency_score: 9.0,
    composite_score: 7.0,
    role,
    recency_estimated: false,
    summary: "s",
    domain_unknown: false,
    ...extra,
  };
}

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

// ── ConfidenceMeter: two-axis breakdown (Phase A) ────────────────────────────
describe("ConfidenceMeter", () => {
  it("shows headline confidence as a meter plus the two drivers", () => {
    // VERIFIED fixture: confidence 0.78, no contradicting sources → Strong agreement
    render(<ConfidenceMeter verdict={FIXTURE_ALL_VERDICTS.verdicts[0]} />);
    const meter = screen.getByRole("meter");
    expect(meter).toHaveAttribute("aria-valuenow", "78");
    expect(within(meter).getByText("78%")).toBeInTheDocument();
    expect(screen.getByText("Source quality")).toBeInTheDocument();
    expect(screen.getByText("Agreement")).toBeInTheDocument();
    expect(screen.getByText("Strong")).toBeInTheDocument();
  });

  it("clamps an out-of-range confidence to 100", () => {
    const v = { ...FIXTURE_ALL_VERDICTS.verdicts[0], confidence: 1.5 };
    render(<ConfidenceMeter verdict={v} />);
    expect(screen.getByRole("meter")).toHaveAttribute("aria-valuenow", "100");
  });

  it("labels agreement Weak when most sources contradict", () => {
    const v = {
      ...FIXTURE_ALL_VERDICTS.verdicts[0],
      sources: [
        mkSource("a.com", "CONTRADICTING"),
        mkSource("b.com", "CONTRADICTING"),
        mkSource("c.com", "SUPPORTING"),
      ],
    };
    render(<ConfidenceMeter verdict={v} />);
    expect(screen.getByText("Weak")).toBeInTheDocument();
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

// ── AC-16: reasoning panel — plain-English narrative + sources, raw trace under
//          a secondary "Technical details" toggle (Phase A) ────────────────────
describe("AC-16 ReasoningPanel", () => {
  it("is collapsed by default and reveals the narrative + sources when expanded", () => {
    render(<ReasoningPanel verdict={FIXTURE_ALL_VERDICTS.verdicts[0]} />);
    const toggle = screen.getByRole("button", { name: /view analysis/i });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: /technical details/i })).not.toBeInTheDocument();

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");

    const region = screen.getByRole("region", { name: /how we checked/i });
    // Friendly narrative steps (not a metrics dump)
    expect(within(region).getByText("How we checked this")).toBeInTheDocument();
    expect(within(region).getByText("Evidence we found")).toBeInTheDocument();
    expect(within(region).getByText("What this means")).toBeInTheDocument();
    // Sources list still present
    expect(within(region).getByText(/^sources \(\d+\)$/i)).toBeInTheDocument();

    fireEvent.click(toggle);
    expect(screen.queryByRole("button", { name: /view analysis/i }))
      .toHaveAttribute("aria-expanded", "false");
  });

  it("keeps the raw pipeline trace available under Technical details", () => {
    render(<ReasoningPanel verdict={FIXTURE_ALL_VERDICTS.verdicts[0]} />);
    fireEvent.click(screen.getByRole("button", { name: /view analysis/i }));

    const tech = screen.getByRole("button", { name: /technical details/i });
    expect(tech).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(tech);

    const trace = screen.getByRole("region", { name: /raw pipeline trace/i });
    for (const label of ["Extraction", "Retrieval", "Ranking", "Context", "Conflict", "Metrics", "Verdict"]) {
      expect(within(trace).getByText(label)).toBeInTheDocument();
    }
  });

  it("shows the arbiter note (in technical details) when present", () => {
    const disputed = FIXTURE_ALL_VERDICTS.verdicts.find((v) => v.verdict === "DISPUTED")!;
    render(<ReasoningPanel verdict={disputed} />);
    fireEvent.click(screen.getByRole("button", { name: /view analysis/i }));
    fireEvent.click(screen.getByRole("button", { name: /technical details/i }));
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

// ── Step 1: transparency display — source grouping, tier/unknown flags, tally ─
describe("Step 1 SourceList grouping & flags", () => {
  it("groups sources by stance with counts", () => {
    const sources = [
      mkSource("a.com", "SUPPORTING"),
      mkSource("b.com", "SUPPORTING"),
      mkSource("c.com", "CONTRADICTING"),
      mkSource("d.com", "NEUTRAL"),
    ];
    render(<SourceList sources={sources} />);
    expect(screen.getByText("Supporting (2)")).toBeInTheDocument();
    expect(screen.getByText("Opposing (1)")).toBeInTheDocument();
    expect(screen.getByText("Neutral (1)")).toBeInTheDocument();
    expect(screen.getAllByRole("link").length).toBe(4);
  });

  it("flags an unverified (unknown) domain and shows a credibility tier", () => {
    render(
      <SourceList
        sources={[mkSource("rando.xyz", "SUPPORTING", { credibility_score: 4.5, domain_unknown: true })]}
      />,
    );
    expect(screen.getByText(/unverified source/i)).toBeInTheDocument();
    expect(screen.getByText("low trust")).toBeInTheDocument(); // 4.5 → low tier
  });
});

describe("Step 1 ClaimCard evidence tally", () => {
  it("shows support / contradict / neutral counts from the sources", () => {
    const base = FIXTURE_ALL_VERDICTS.verdicts[0];
    const verdict = {
      ...base,
      sources: [
        mkSource("a.com", "SUPPORTING"),
        mkSource("b.com", "SUPPORTING"),
        mkSource("c.com", "CONTRADICTING"),
      ],
    };
    render(<ClaimCard verdict={verdict} />);
    expect(screen.getByText("2 support")).toBeInTheDocument();
    expect(screen.getByText("1 contradict")).toBeInTheDocument();
    expect(screen.getByText("0 neutral")).toBeInTheDocument();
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

// ── V2-1: UNVERIFIABLE wording distinguishes "not checkable" from "no evidence" ─
describe("V2-1 UNVERIFIABLE reason wording", () => {
  const base = FIXTURE_ALL_VERDICTS.verdicts.find((v) => v.verdict === "UNVERIFIABLE")!;

  it("says 'can't fact-check yet' when UNVERIFIABLE still has credible sources", () => {
    const verdict = {
      ...base,
      sources: [mkSource("a.com", "SUPPORTING"), mkSource("b.com", "SUPPORTING")],
    };
    render(<ClaimCard verdict={verdict} />);
    expect(screen.getByText(/can't fact-check this one yet/i)).toBeInTheDocument();
    expect(screen.queryByText(/not enough credible evidence/i)).not.toBeInTheDocument();
  });

  it("says 'not enough credible evidence' when UNVERIFIABLE has too few sources", () => {
    const verdict = { ...base, sources: [mkSource("a.com", "SUPPORTING")] };
    render(<ClaimCard verdict={verdict} />);
    expect(screen.getByText(/not enough credible evidence/i)).toBeInTheDocument();
    expect(screen.queryByText(/can't fact-check this one yet/i)).not.toBeInTheDocument();
  });
});

// ── V2-2: inter-claim conflict banner spells out which sources and why ──────────
describe("V2-2 InterConflictBanner detail", () => {
  it("renders nothing when there are no conflicts", () => {
    const { container } = render(<InterConflictBanner conflicts={[]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the conflict description and the two source hosts", () => {
    render(
      <InterConflictBanner
        conflicts={[
          {
            claim_a_id: "c1",
            claim_b_id: "c2",
            source_a_url: "https://www.reuters.com/a",
            source_b_url: "https://apnews.com/b",
            conflict_description: "One source says the blockade is lifted; the other says patrols continue.",
            severity: 0.7,
          },
        ]}
      />,
    );
    expect(screen.getByText(/blockade is lifted/i)).toBeInTheDocument();
    expect(screen.getByText(/reuters\.com vs apnews\.com/i)).toBeInTheDocument();
  });
});
