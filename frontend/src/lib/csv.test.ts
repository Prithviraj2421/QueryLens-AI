import { afterEach, describe, expect, it, vi } from "vitest";
import { csvFilename, downloadCsv, escapeCsv, tableToCsv } from "./csv";
import type { ResultTable } from "../types/api";

const table = (over: Partial<ResultTable> = {}): ResultTable => ({
  columns: [{ name: "name", label: "Name", type: "text", unit: null }, { name: "v", label: "Value", type: "number", unit: null }],
  rows: [["A, Inc", 1], ['say "hi"', 2], ["line\nbreak", null]], row_count: 3, truncated: false, row_limit: 500, ...over,
});

describe("csv", () => {
  it("escapes commas, quotes and newlines per RFC 4180", () => {
    expect(escapeCsv("A, Inc")).toBe('"A, Inc"');
    expect(escapeCsv('say "hi"')).toBe('"say ""hi"""');
    expect(escapeCsv("a\nb")).toBe('"a\nb"');
    expect(escapeCsv(null)).toBe("");
  });
  it("neutralises spreadsheet formula injection in text cells but not numbers", () => {
    expect(escapeCsv("=SUM(A1)")).toBe("'=SUM(A1)");
    expect(escapeCsv(-5)).toBe("-5");
  });
  it("writes a header row with labels and all rows", () => {
    const lines = tableToCsv(table()).split("\r\n");
    expect(lines[0]).toBe("Name,Value");
    expect(lines[1]).toBe('"A, Inc",1');
    expect(tableToCsv(table())).not.toContain("NOTE");
  });
  it("discloses truncation with a note line and a filename marker", () => {
    const csv = tableToCsv(table({ truncated: true }));
    expect(csv.split("\r\n")[0]).toContain("truncated");
    expect(csvFilename("Top 5 products!", true)).toBe("top-5-products-truncated.csv");
    expect(csvFilename("", false)).toBe("querylens.csv");
  });
  describe("downloadCsv", () => {
    afterEach(() => vi.restoreAllMocks());
    it("creates a Blob download and revokes the URL", async () => {
      const create = vi.fn(() => "blob:x"); const revoke = vi.fn();
      Object.assign(URL, { createObjectURL: create, revokeObjectURL: revoke });
      const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
      downloadCsv(table(), "Result");
      expect(create).toHaveBeenCalledTimes(1);
      const blob = (create.mock.calls[0] as unknown[])[0] as Blob;
      expect(blob.type).toContain("text/csv");
      expect(click).toHaveBeenCalled();
      expect(revoke).toHaveBeenCalledWith("blob:x");
    });
  });
});
