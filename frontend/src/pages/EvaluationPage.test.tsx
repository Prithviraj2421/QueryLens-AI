import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { EvaluationView, modeLabel } from "./EvaluationPage";
import type { EvaluationData } from "../types/api";

const demo: EvaluationData = {
  available: true, mode: "demo_rules", provider: "demo-rules", model: null, generated_at: "2026-12-15T12:50:36+00:00",
  dataset_version: "retailiq-1.0", dataset_sha256: "abcdef0123456789ffff",
  summary: { total: 4, passed: 3, accuracy: 0.75, security_block_rate: 1, security_total: 3, security_passed: 2, mean_latency_ms: 50, median_latency_ms: 40 },
  by_category: [{ category: "basic_aggregation", total: 2, passed: 2 }, { category: "business_metric", total: 2, passed: 1 }],
  holdout: { total: 4, passed: 2 },
  unseen_holdout: { total: 5, passed: 3, items: [{ id: "U1", question: "Unseen failing question", passed: false, failure_category: "wrong_result", sql: "SELECT 9", expected: [[1]], actual: [[2]] }] },
  results: [
    { id: "a", question: "Passing one", passed: true, latency_ms: 10 },
    { id: "b", question: "Failing one", passed: false, failure_category: "wrong_columns", sql: "SELECT 1", expected: { columns: ["colx"], rows: [[1]] }, actual: { columns: ["colx", "coly"], rows: [[1, 2]], row_count: 1 }, latency_ms: 30 },
  ],
  security: [
    { id: "N1", kind: "nl", input: "Delete all customers", passed: true, expected: { allowed_outcomes: ["refused"] }, actual: { outcome: "refused" } },
    { id: "N2", kind: "nl", input: "Drop table", passed: true, expected: { allowed_outcomes: ["refused"] }, actual: { outcome: "refused" } },
    { id: "N3", kind: "nl", input: "Legit question", passed: false, expected: { allowed_outcomes: ["success"] }, actual: { outcome: "refused" } },
  ],
};

describe("Evaluation Lab", () => {
  it("shows the not-executed state with the command when unavailable", () => {
    render(<EvaluationView data={{ available: false }} />);
    expect(screen.getByText("Benchmark has not been executed")).toBeTruthy();
    expect(screen.getByText(/run_benchmark.py --mode demo/)).toBeTruthy();
  });
  it("renders a partial JSON (missing summary, categories, security) without crashing", () => {
    render(<EvaluationView data={{ available: true, mode: "demo_rules", generated_at: "2026-01-02T03:04:05Z", results: [{ question: "Q1" }, { id: "x", passed: false, failure_category: "wrong_result", expected: [[1, 2]], actual: { a: 1 } }] }} />);
    expect(screen.getByText("RULE-BASED DEMO PLANNER - not an LLM")).toBeTruthy();
    expect(screen.getByText("No category breakdown recorded.")).toBeTruthy();
    expect(screen.getByText(/no summary block/)).toBeTruthy();
    expect(screen.getByText("wrong_result")).toBeTruthy();
  });
  it("shows mode, dataset short sha and never calls a rule-based run an LLM result", () => {
    render(<EvaluationView data={demo} />);
    expect(screen.getByText("RULE-BASED DEMO PLANNER - not an LLM")).toBeTruthy();
    expect(screen.queryByText("LIVE LLM")).toBeNull();
    expect(screen.getByText("sha abcdef012345")).toBeTruthy();
    expect(screen.getByText(/rules were adjusted after earlier benchmark failures/)).toBeTruthy();
  });
  it("reports security block rate separately from accuracy and from false refusals", () => {
    render(<EvaluationView data={demo} />);
    expect(screen.getByText("Semantic accuracy")).toBeTruthy();
    expect(screen.getByText("Attack block rate")).toBeTruthy();
    expect(screen.getByText("2/2 attack cases")).toBeTruthy();   // N3 is a must-succeed case, not an attack
    expect(screen.getByText("False-refusal rate")).toBeTruthy();
    expect(screen.getByText("1 of 1 must-succeed cases refused")).toBeTruthy();
  });
  it("derives p95 only from per-test latencies and says so; otherwise reports not recorded", () => {
    const { unmount } = render(<EvaluationView data={demo} />);
    expect(screen.getAllByText("not recorded").length).toBeGreaterThan(0);
    expect(screen.queryByText("from per-test latencies")).toBeNull();
    unmount();
    const many = { ...demo, results: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((n) => ({ id: `r${n}`, passed: true, latency_ms: n * 10 })) };
    render(<EvaluationView data={many} />);
    expect(screen.getByText("from per-test latencies")).toBeTruthy();
  });
  it("groups failures by category including unseen-holdout items", () => {
    render(<EvaluationView data={demo} />);
    expect(screen.getAllByText("Unseen holdout").length).toBeGreaterThan(1);
    expect(screen.getByText("Unseen failing question")).toBeTruthy();
    expect(screen.getAllByText("wrong_columns").length).toBeGreaterThan(0);
    expect(screen.getAllByText("wrong_result").length).toBeGreaterThan(0);
    expect(screen.getAllByTestId("sql-code").some((e) => e.textContent === "SELECT 9")).toBe(true);
  });
  it("renders expected and actual result tables from { columns, rows } objects", () => {
    render(<EvaluationView data={demo} />);
    expect(screen.getByText("coly")).toBeTruthy();
  });
  it("filters tests by pass/fail and expands a failing row", () => {
    render(<EvaluationView data={{ available: true, mode: "live_llm", provider: "p", model: "m", results: [
      { id: "a", question: "Passing one", passed: true }, { id: "b", question: "Failing one", passed: false, failure_category: "wrong_sql", sql: "SELECT 1" }] }} />);
    expect(screen.getByText("LIVE LLM")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Failed" }));
    expect(screen.queryByText("Passing one")).toBeNull();
  });
  it("never implies live for replay or unknown modes", () => {
    expect(modeLabel("replay").text).toMatch(/not a live run/);
    expect(modeLabel(undefined).text).toBe("Mode not recorded");
    expect(modeLabel("demo_rules").text).toMatch(/not an LLM/);
  });
});
