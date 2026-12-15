import { describe, expect, it } from "vitest";
import { tokenizeSql } from "./sqlHighlight";

describe("tokenizeSql", () => {
  it("classifies keywords, functions, strings, numbers and comments, and round-trips the text", () => {
    const sql = "SELECT SUM(x) FROM t WHERE a = 'it''s' AND b > 10 -- note";
    const toks = tokenizeSql(sql);
    expect(toks.map((t) => t.text).join("")).toBe(sql);
    const type = (text: string) => toks.find((t) => t.text === text)?.type;
    expect(type("SELECT")).toBe("keyword");
    expect(type("SUM")).toBe("function");
    expect(type("'it''s'")).toBe("string");
    expect(type("10")).toBe("number");
    expect(type("-- note")).toBe("comment");
  });
});
