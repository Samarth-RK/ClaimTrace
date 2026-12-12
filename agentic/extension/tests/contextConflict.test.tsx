// UT-UI-06 — ContextGap severity and grounded label; ConflictNote shows the arbiter note.
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { ContextGap, severityBand } from "../src/sidebar/components/ContextGap";
import { ConflictNote, CrossClaimConflicts } from "../src/sidebar/components/ConflictNote";
import { ALL_VERDICTS, clone } from "./helpers";

const mis = () => clone(ALL_VERDICTS.verdicts.find((v) => v.verdict === "MISLEADING_CONTEXT")!);
const dis = () => clone(ALL_VERDICTS.verdicts.find((v) => v.verdict === "DISPUTED")!);

describe("UT-UI-06 ContextGap and ConflictNote", () => {
  it("ut_ui_06_severity_band_thresholds", () => {
    expect([severityBand(0.1), severityBand(0.3), severityBand(0.69), severityBand(0.7)]).toEqual([
      "low",
      "medium",
      "medium",
      "high",
    ]);
  });

  it("ut_ui_06_context_gap_shows_severity_meter_archetype_and_grounded", () => {
    render(<ContextGap verdict={mis()} />);
    const region = screen.getByRole("region", { name: "Missing context" });
    expect(region).toHaveAttribute("data-severity", "high");
    expect(screen.getByRole("meter", { name: "Context severity 80%" })).toHaveAttribute("aria-valuenow", "80");
    expect(screen.getByText("Unsupported implication")).toBeInTheDocument();
    expect(screen.getByText("Grounded in sources")).toHaveAttribute("title", "Backed by S4");
  });

  it("ut_ui_06_ungrounded_label", () => {
    const v = mis();
    v.context!.grounded = false;
    v.context!.severity = 0.4;
    render(<ContextGap verdict={v} />);
    expect(screen.getByText("Ungrounded")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Missing context" })).toHaveAttribute("data-severity", "medium");
  });

  it("ut_ui_06_context_gap_hidden_without_context", () => {
    const v = clone(ALL_VERDICTS.verdicts[0]!);
    const { container } = render(<ContextGap verdict={v} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("ut_ui_06_conflict_note_shows_pairs_kind_leaning_and_arbiter_note", () => {
    const v = dis();
    render(<ConflictNote intra={v.intra_conflict} arbiterNote={v.reasoning_chain.arbiter_note} />);
    expect(screen.getByText("Methodological conflict")).toBeInTheDocument();
    expect(screen.getByText("Genuinely split")).toBeInTheDocument();
    expect(screen.getByText(/S1 \(iea\.org\) vs S2 \(bloomberg\.com\)/)).toBeInTheDocument();
    expect(screen.getByText("Arbiter note:")).toBeInTheDocument();
    expect(screen.getByText(/Both figures are correct under their own definitions/)).toBeInTheDocument();
  });

  it("ut_ui_06_arbiter_note_from_reasoning_chain_when_no_adjudication_note", () => {
    const v = dis();
    v.intra_conflict!.adjudication_note = null;
    render(<ConflictNote intra={v.intra_conflict} arbiterNote="Definitions differ: utility-scale vs total." />);
    expect(screen.getByText(/Definitions differ/)).toBeInTheDocument();
  });

  it("ut_ui_06_conflict_note_hidden_without_conflict", () => {
    const { container } = render(<ConflictNote intra={ALL_VERDICTS.verdicts[0]!.intra_conflict} arbiterNote={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("cross-claim conflicts banner names both claims", () => {
    render(
      <CrossClaimConflicts conflicts={ALL_VERDICTS.inter_claim_conflicts} claimLabel={(id) => `Claim ${id.slice(1)}`} />,
    );
    expect(screen.getByText(/Claim 1 \(iea\.org\) vs Claim 4 \(bloomberg\.com\)/)).toBeInTheDocument();
    expect(screen.getByText("Different totals for 2025 solar additions.")).toBeInTheDocument();
  });
});
