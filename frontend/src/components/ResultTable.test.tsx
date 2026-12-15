import { describe, expect, it } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import ResultTable from "./ResultTable";
import type { ResultTable as T } from "../types/api";

const table = (over: Partial<T> = {}): T => ({
  columns: [{ name: "n", label: "Name", type: "text", unit: null }, { name: "v", label: "Sales", type: "currency", unit: "INR" }],
  rows: [["B", 250000], ["A", 1234567], ["C", 5]], row_count: 3, truncated: false, row_limit: 500, ...over,
});
const firstColumn = () => within(screen.getAllByRole("rowgroup")[1]).getAllByRole("row").map((r) => within(r).getAllByRole("cell")[0].textContent);

describe("ResultTable", () => {
  it("formats currency cells with Indian grouping", () => {
    render(<ResultTable table={table()} />);
    expect(screen.getByText("₹12,34,567")).toBeTruthy();
  });
  it("sorts ascending, descending, then back to original order on repeated header clicks", () => {
    render(<ResultTable table={table()} />);
    expect(firstColumn()).toEqual(["B", "A", "C"]);
    const btn = screen.getByLabelText("Sort by Sales");
    fireEvent.click(btn);
    expect(firstColumn()).toEqual(["C", "B", "A"]);
    fireEvent.click(btn);
    expect(firstColumn()).toEqual(["A", "B", "C"]);
    fireEvent.click(btn);
    expect(firstColumn()).toEqual(["B", "A", "C"]);
  });
  it("shows the truncated banner only when truncated", () => {
    const { unmount } = render(<ResultTable table={table({ truncated: true })} />);
    expect(screen.getByRole("alert").textContent).toContain("truncated");
    unmount();
    render(<ResultTable table={table()} />);
    expect(screen.queryByRole("alert")).toBeNull();
  });
  it("disables CSV export when there are no rows", () => {
    render(<ResultTable table={table({ rows: [], row_count: 0 })} />);
    expect((screen.getByText("Export CSV").closest("button") as HTMLButtonElement).disabled).toBe(true);
  });
});
