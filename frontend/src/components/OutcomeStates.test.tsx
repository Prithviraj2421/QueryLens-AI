import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import AnswerCard from "./AnswerCard";
import EmptyState from "./EmptyState";
import { TransportError } from "./OutcomeStates";
import { mockAsk } from "../services/mockData";

const ask = (q: string) => mockAsk(q, "sess-1234", 1);

describe("outcome states", () => {
  it("renders EmptyState title and children", () => {
    render(<EmptyState title="Nothing here">details</EmptyState>);
    expect(screen.getByText("Nothing here")).toBeTruthy();
    expect(screen.getByText("details")).toBeTruthy();
  });
  it("refusal explains read-only, shows category and audit note", () => {
    render(<AnswerCard r={ask("drop table orders")} />);
    expect(screen.getByText(/QueryLens is read-only/, { selector: "h3" })).toBeTruthy();
    expect(screen.getByText("write_operation")).toBeTruthy();
    expect(screen.getByText(/recorded in the Query Audit log/)).toBeTruthy();
  });
  it("clarification re-asks with a quick reply", () => {
    const onAsk = vi.fn();
    render(<AnswerCard r={ask("which is best")} onAsk={onAsk} />);
    expect(screen.getByText("Do you mean best by net sales or by profit?")).toBeTruthy();
    fireEvent.click(screen.getByText("Best region by profit"));
    expect(onAsk).toHaveBeenCalledWith("Best region by profit");
  });
  it("provider failure offers retry", () => {
    const onRetry = vi.fn();
    render(<AnswerCard r={ask("provider down")} onRetry={onRetry} />);
    fireEvent.click(screen.getByText("Retry"));
    expect(onRetry).toHaveBeenCalled();
  });
  it.each([["weather today", "Not supported by this dataset"], ["slow timeout", "Query timed out"], ["empty 2019", "No rows matched"], ["internal crash", "Internal error"]])("%s -> %s", (q, title) => {
    render(<AnswerCard r={ask(q)} />);
    expect(screen.getByText(title)).toBeTruthy();
  });
  it("429 and network transport errors render distinct states", () => {
    const { unmount } = render(<TransportError kind="rate_limited" message="slow" retryAfterS={20} />);
    expect(screen.getByText("Too many requests")).toBeTruthy();
    expect(screen.getByText(/about 20 seconds/)).toBeTruthy();
    unmount();
    render(<TransportError kind="network" message="offline" retryAfterS={null} onRetry={() => {}} />);
    expect(screen.getByText("Network error")).toBeTruthy();
  });
  it("evidence tab shows a failed arithmetic check as failed, never as passed", () => {
    const r = ask("net sales by region");
    r.explanation!.verifications = [{ name: "total_recomputed", passed: false, detail: "off by 1" }];
    render(<AnswerCard r={r} />);
    fireEvent.click(screen.getByRole("tab", { name: "Evidence" }));
    expect(screen.getByText("Arithmetic consistency")).toBeTruthy();
    expect(screen.getByLabelText("Failed")).toBeTruthy();
    expect(screen.getByText(/do not match the returned results/)).toBeTruthy();
  });
  it("evidence tab lists only checks that were reported and always carries the limits note", () => {
    const r = ask("net sales by region");
    r.explanation!.verifications = [];
    r.meta.validation = "not_run";
    render(<AnswerCard r={r} />);
    fireEvent.click(screen.getByRole("tab", { name: "Evidence" }));
    expect(screen.getByText(/No checks were recorded/)).toBeTruthy();
    expect(screen.queryByText("Arithmetic consistency")).toBeNull();
    expect(screen.getByText(/do not prove the question was interpreted correctly/)).toBeTruthy();
  });
  it("shows the fallback notice and the interpretation only when the data says so", () => {
    const r = ask("net sales by region");
    const { unmount } = render(<AnswerCard r={r} />);
    expect(screen.queryByTestId("fallback-notice")).toBeNull();
    expect(screen.getByTestId("interpreted-as").textContent).toContain(r.resolved_question);
    unmount();
    r.meta.fallback_note = "The live LLM was unavailable (quota).";
    render(<AnswerCard r={r} />);
    expect(screen.getByTestId("fallback-notice").textContent).toMatch(/Answered by the rule-based planner because the live LLM was unavailable/);
  });
});
