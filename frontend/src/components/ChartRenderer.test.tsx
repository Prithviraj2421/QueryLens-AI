import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import ChartRenderer from "./ChartRenderer";
import type { ChartSpec, ChartType } from "../types/api";
import { prepare } from "../lib/chartUtils";

const spec = (type: ChartType, over: Partial<ChartSpec> = {}): ChartSpec => ({
  type, title: "T", x: "region", y: ["v"], series: null, x_label: "Region", y_label: "Value", y_format: "currency",
  data: [{ region: "West", v: 1234567 }, { region: "East", v: 99000 }], reason: "because", warnings: [], ...over,
});

describe("ChartRenderer", () => {
  it.each(["line", "multi_line", "bar", "hbar", "scatter", "donut"] as ChartType[])("renders %s without crashing and tags the chart type", (type) => {
    render(<ChartRenderer spec={spec(type, type === "scatter" ? { x: "a", y: ["b"], data: [{ a: 1, b: 2 }] } : {})} />);
    expect(screen.getByTestId("chart").getAttribute("data-chart-type")).toBe(type);
    expect(screen.getByText(/Chart choice: because/)).toBeTruthy();
  });
  it("renders KPI values with Indian INR grouping from spec.data only", () => {
    render(<ChartRenderer spec={spec("kpi", { x: null, data: [{ v: 1234567 }] })} />);
    expect(screen.getByText("₹12,34,567")).toBeTruthy();
  });
  it("shows an empty state for the empty type and a pointer for the table type", () => {
    const { unmount } = render(<ChartRenderer spec={spec("empty", { data: [] })} />);
    expect(screen.getByText("No data to chart")).toBeTruthy();
    unmount();
    render(<ChartRenderer spec={spec("table")} />);
    expect(screen.getByText(/best read as a table/)).toBeTruthy();
  });
  it("shows chart warnings", () => {
    render(<ChartRenderer spec={spec("bar", { warnings: ["Showing first 500 rows"] })} />);
    expect(screen.getByText(/Showing first 500 rows/)).toBeTruthy();
  });
  it("does not crash on empty data or missing values", () => {
    render(<ChartRenderer spec={spec("line", { data: [{ region: "A", v: null }] })} />);
    expect(screen.getByTestId("chart")).toBeTruthy();
  });
  it("pivots long-format series data verbatim into wide rows", () => {
    const p = prepare(spec("multi_line", { x: "m", y: ["v"], series: "yr", data: [{ m: "Jan", yr: "2024", v: 1 }, { m: "Jan", yr: "2025", v: 2 }, { m: "Feb", yr: "2025", v: 3 }] }));
    expect(p.keys).toEqual(["2024", "2025"]);
    expect(p.rows).toEqual([{ m: "Jan", "2024": 1, "2025": 2 }, { m: "Feb", "2025": 3 }]);
  });
});

describe("ChartRenderer real SVG output", () => {
  it("draws an svg for a bar chart whose container has a size", () => {
    const { container } = render(<ChartRenderer spec={spec("bar")} />);
    expect(container.querySelector("svg.recharts-surface")).toBeTruthy();
  });
});
