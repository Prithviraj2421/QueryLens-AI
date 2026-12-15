import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import ContextChips from "./ContextChips";

describe("ContextChips", () => {
  const chips = [
    { kind: "metric" as const, label: "Metric", value: "Net sales" },
    { kind: "entity" as const, label: "Focus", value: "North" },
  ];
  it("labels entity chips as the top result, not a filter, and keeps other labels", () => {
    render(<ContextChips chips={chips} />);
    expect(screen.getByText("Top result:")).toBeTruthy();
    expect(screen.getByText("Metric:")).toBeTruthy();
    expect(screen.queryByText("Focus:")).toBeNull();
  });
  it("clear button calls onClear and a failure is shown", () => {
    const onClear = vi.fn();
    render(<ContextChips chips={chips} onClear={onClear} error="offline" />);
    fireEvent.click(screen.getByRole("button", { name: "Clear all context" }));
    expect(onClear).toHaveBeenCalled();
    expect(screen.getByRole("alert").textContent).toMatch(/offline/);
  });
});
