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
  it("success card shows verification badges only from explanation.verifications", () => {
    const r = ask("net sales by region");
    r.explanation!.verifications = [{ name: "Totals match", passed: false, detail: "off by 1" }];
    render(<AnswerCard r={r} />);
    fireEvent.click(screen.getByRole("tab", { name: "Explanation & Evidence" }));
    expect(screen.getByText("Totals match")).toBeTruthy();
    expect(screen.getByText("(failed)")).toBeTruthy();
    expect(screen.queryByText(/\(passed\)/)).toBeNull();
  });
  it("success card with no verifications states none were run", () => {
    const r = ask("net sales by region");
    r.explanation!.verifications = [];
    render(<AnswerCard r={r} />);
    fireEvent.click(screen.getByRole("tab", { name: "Explanation & Evidence" }));
    expect(screen.getByText(/No verification checks were run/)).toBeTruthy();
  });
});
