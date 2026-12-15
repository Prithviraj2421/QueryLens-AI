import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { EvaluationView, modeLabel } from "./EvaluationPage";

describe("Evaluation Lab", () => {
  it("shows an honest empty state with the benchmark command when unavailable", () => {
    render(<EvaluationView data={{ available: false }} />);
    expect(screen.getByText("No benchmark results saved yet")).toBeTruthy();
    expect(screen.getByText(/run_benchmark.py --mode demo/)).toBeTruthy();
  });
  it("renders a partial JSON (missing summary, categories, security) without crashing", () => {
    render(<EvaluationView data={{ available: true, mode: "demo_rules", generated_at: "2026-01-02T03:04:05Z", results: [{ question: "Q1" }, { id: "x", passed: false, failure_category: "wrong_result", expected: [[1, 2]], actual: { a: 1 } }] }} />);
    expect(screen.getByText(/Saved benchmark results/)).toBeTruthy();
    expect(screen.getByText(/Demo rules - rule-based planner, no LLM/)).toBeTruthy();
    expect(screen.getByText("No category breakdown recorded.")).toBeTruthy();
    expect(screen.getByText("No security cases recorded.")).toBeTruthy();
  });
  it("filters tests by pass/fail and expands a failing row", () => {
    render(<EvaluationView data={{ available: true, mode: "live_llm", provider: "p", model: "m", results: [
      { id: "a", question: "Passing one", passed: true }, { id: "b", question: "Failing one", passed: false, failure_category: "wrong_sql", sql: "SELECT 1" }] }} />);
    expect(screen.getByText(/Live LLM \(p\/m\)/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Failed" }));
    expect(screen.queryByText("Passing one")).toBeNull();
    fireEvent.click(screen.getByText("Failing one"));
    expect(screen.getByText("wrong_sql")).toBeTruthy();
  });
  it("never implies live for replay or unknown modes", () => {
    expect(modeLabel("replay").text).toMatch(/not a live run/);
    expect(modeLabel(undefined).text).toBe("Mode not recorded");
  });
});
