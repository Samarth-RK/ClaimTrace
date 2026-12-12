// UT-UI-04 — VerdictCard renders basis, rule-agreement badge, floor note, missing_context;
// plus a render check for every verdict type and the per-claim error card.
import { describe, expect, it } from "vitest";
import { render, screen, within, fireEvent } from "@testing-library/react";
import { VerdictCard } from "../src/sidebar/components/VerdictCard";
import type { ClaimVerdict, Verdict } from "../src/sidebar/types";
import { ALL_VERDICTS, ALL_FAILED, clone } from "./helpers";

function byVerdict(v: Verdict): ClaimVerdict {
  const found = ALL_VERDICTS.verdicts.find((x) => x.verdict === v);
  if (!found) throw new Error(`fixture missing ${v}`);
  return clone(found);
}

describe("UT-UI-04 VerdictCard", () => {
  it("ut_ui_04_renders_basis_chip_and_rule_agrees_badge", () => {
    render(<VerdictCard verdict={byVerdict("VERIFIED")} index={1} />);
    expect(screen.getByText("Evidence supports")).toBeInTheDocument();
    expect(screen.getByText("Rule agrees")).toBeInTheDocument();
    expect(screen.queryByText(/Safety floor applied/)).not.toBeInTheDocument();
  });

  it("ut_ui_04_rule_disagrees_badge_names_the_advisory_verdict", () => {
    render(<VerdictCard verdict={byVerdict("MISLEADING_CONTEXT")} index={2} />);
    expect(screen.getByText("Rule disagrees: False")).toBeInTheDocument();
    expect(screen.getByText("True but incomplete")).toBeInTheDocument();
  });

  it("ut_ui_04_floor_note_when_floor_applied", () => {
    render(<VerdictCard verdict={byVerdict("UNVERIFIABLE")} index={5} />);
    expect(screen.getByRole("note")).toHaveTextContent(/Safety floor applied/);
    expect(screen.getByText("Insufficient evidence")).toBeInTheDocument();
    expect(screen.getByText("Future prediction")).toBeInTheDocument();
    expect(screen.getByText("unrecognised outlet")).toBeInTheDocument();
  });

  it("ut_ui_04_missing_context_shown_with_literal_vs_implied", () => {
    const v = byVerdict("MISLEADING_CONTEXT");
    render(<VerdictCard verdict={v} index={2} />);
    const ctx = screen.getByRole("region", { name: "Missing context" });
    expect(within(ctx).getByText("Literally stated")).toBeInTheDocument();
    expect(within(ctx).getByText(/The literal statement holds: 67%/)).toBeInTheDocument();
    expect(within(ctx).getByText("What it implies")).toBeInTheDocument();
    expect(within(ctx).getByText(v.missing_context!)).toBeInTheDocument();
    // amendment wp7.5: literal_core / implied_conclusion are quoted directly
    expect(within(ctx).getByText(v.literal_core!)).toBeInTheDocument();
    expect(within(ctx).getByText(v.implied_conclusion!)).toBeInTheDocument();
  });

  it("ut_ui_04_misleading_without_implied_conclusion_falls_back_to_missing_context", () => {
    const v = byVerdict("MISLEADING_CONTEXT");
    v.implied_conclusion = null;
    v.literal_core = null;
    render(<VerdictCard verdict={v} index={2} />);
    const ctx = screen.getByRole("region", { name: "Missing context" });
    const implies = within(ctx).getByText("What it implies").parentElement!;
    expect(within(implies).getByText(v.missing_context!)).toBeInTheDocument();
    expect(within(ctx).getAllByText(v.missing_context!)).toHaveLength(1);
    expect(within(ctx).getByText(/The literal statement holds: 67%/)).toBeInTheDocument();
  });

  it("ut_ui_04_no_rule_badge_when_no_advisory", () => {
    const v = byVerdict("VERIFIED");
    v.advisory_verdict = null;
    v.rule_agrees = null;
    render(<VerdictCard verdict={v} index={1} />);
    expect(screen.queryByText(/Rule (agrees|disagrees)/)).not.toBeInTheDocument();
  });

  it.each<[Verdict, string]>([
    ["VERIFIED", "Verified"],
    ["FALSE", "False"],
    ["DISPUTED", "Disputed"],
    ["MISLEADING_CONTEXT", "Misleading"],
    ["UNVERIFIABLE", "Unverifiable"],
  ])("renders %s with a text label, confidence and sources", (verdict, label) => {
    const v = byVerdict(verdict);
    const { container } = render(<VerdictCard verdict={v} index={1} />);
    const card = screen.getByRole("article", { name: `Claim 1: ${label}` });
    expect(card).toHaveAttribute("data-verdict", verdict);
    expect(container.querySelector(`.ct-pill[data-verdict="${verdict}"]`)).toHaveTextContent(label);
    expect(screen.getByText(v.claim_text)).toBeInTheDocument();
    expect(screen.getByRole("meter", { name: `Confidence ${Math.round(v.confidence * 100)} percent` })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Evidence sources" })).toBeInTheDocument();
  });

  it("sources show credibility, stance group and verbatim quote", () => {
    render(<VerdictCard verdict={byVerdict("FALSE")} index={3} />);
    expect(screen.getByText("Contradicting (2)")).toBeInTheDocument();
    expect(screen.getByText(/106 GW of new coal capacity/)).toBeInTheDocument();
    expect(screen.getAllByText(/credibility 8\.5/).length).toBe(2);
    const link = screen.getAllByRole("link")[0]!;
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("core stance shown when it differs from stance as stated", () => {
    render(<VerdictCard verdict={byVerdict("MISLEADING_CONTEXT")} index={2} />);
    expect(screen.getAllByText(/Toward the literal core fact/).length).toBeGreaterThan(0);
  });

  it("searches and reasoning chain disclosures expand", () => {
    render(<VerdictCard verdict={byVerdict("MISLEADING_CONTEXT")} index={2} />);
    fireEvent.click(screen.getByRole("button", { name: /Searches run \(3\)/ }));
    expect(screen.getByText("Country Z electricity mix coal share 2025")).toBeInTheDocument();
    expect(screen.getByText(/round 2/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /How this verdict was reached/ }));
    expect(screen.getByText(/contradiction_score\(0\.67\)/)).toBeInTheDocument();
  });

  it("per-claim error card shows the flag text instead of a verdict", () => {
    render(<VerdictCard verdict={clone(ALL_FAILED.verdicts[0]!)} index={1} />);
    expect(screen.getByRole("article", { name: "Claim 1: could not be checked" })).toBeInTheDocument();
    expect(screen.getByText("This claim took too long to check.")).toBeInTheDocument();
    expect(screen.queryByRole("meter")).not.toBeInTheDocument();
  });
});
