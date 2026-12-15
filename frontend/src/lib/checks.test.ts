import { describe, expect, it } from "vitest";
import { approvedRelations, buildChecks } from "./checks";
import { mockAsk } from "../services/mockData";

const base = () => mockAsk("net sales by region", "sess-1234", 1);

describe("buildChecks", () => {
  it("lists policy and approved-relations checks from meta.validation and the trace", () => {
    const r = base();
    expect(approvedRelations(r)).toEqual(["v_sales_lines"]);
    const c = buildChecks(r);
    expect(c.map((x) => x.title)).toContain("Read-only policy passed");
    expect(c.find((x) => x.id === "relations")!.detail).toContain("v_sales_lines");
  });
  it("maps numeric verifications to one Arithmetic consistency item and chart_matches_table to the chart check", () => {
    const r = base();
    r.explanation!.verifications = [
      { name: "numeric_claims_grounded", passed: true, detail: "ok" }, { name: "total_recomputed", passed: true, detail: "ok2" },
      { name: "chart_matches_table", passed: false, detail: "chart differs" },
    ];
    const c = buildChecks(r);
    expect(c.filter((x) => x.title === "Arithmetic consistency")).toHaveLength(1);
    expect(c.find((x) => x.id === "arithmetic")!.status).toBe("pass");
    expect(c.find((x) => x.id === "chart")!.status).toBe("fail");
  });
  it("does not invent checks that were not reported", () => {
    const r = base();
    r.explanation!.verifications = [];
    expect(buildChecks(r).some((x) => x.id === "arithmetic" || x.id === "chart")).toBe(false);
    r.meta.validation = "not_run";
    expect(buildChecks(r)).toHaveLength(0);
  });
  it("marks a blocked validation as failed and warns about truncation", () => {
    const r = base();
    r.meta.validation = "blocked";
    r.meta.truncated = true;
    const c = buildChecks(r);
    expect(c.find((x) => x.id === "policy")!.status).toBe("fail");
    expect(c.find((x) => x.id === "relations")).toBeUndefined();
    expect(c.find((x) => x.id === "truncated")!.title).toMatch(/^Result truncated to \d+ rows$/);
  });
});
