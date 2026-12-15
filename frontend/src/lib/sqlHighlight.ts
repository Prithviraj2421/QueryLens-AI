// Tiny dependency-free SQL tokenizer for display only. Never used for validation.
export type SqlTokenType = "keyword" | "string" | "number" | "comment" | "function" | "plain";
export interface SqlToken { type: SqlTokenType; text: string }

const KEYWORDS = new Set((
  "select from where group by order having limit offset join left right inner outer full cross on as and or not in is null " +
  "between like case when then else end distinct union all intersect except with asc desc over partition cast exists using"
).split(" "));

const RE = /(--[^\n]*|\/\*[\s\S]*?\*\/)|('(?:[^']|'')*')|(\b\d+(?:\.\d+)?\b)|([A-Za-z_][A-Za-z0-9_]*)(\s*\()?|(\s+|.)/g;

export function tokenizeSql(sql: string): SqlToken[] {
  const out: SqlToken[] = [];
  for (const m of sql.matchAll(RE)) {
    if (m[1]) out.push({ type: "comment", text: m[1] });
    else if (m[2]) out.push({ type: "string", text: m[2] });
    else if (m[3]) out.push({ type: "number", text: m[3] });
    else if (m[4]) {
      const word = m[4];
      if (KEYWORDS.has(word.toLowerCase()) && !m[5]) out.push({ type: "keyword", text: word });
      else if (m[5]) {
        out.push({ type: KEYWORDS.has(word.toLowerCase()) ? "keyword" : "function", text: word });
        out.push({ type: "plain", text: m[5] });
      } else out.push({ type: "plain", text: word });
    } else out.push({ type: "plain", text: m[0] });
  }
  return out;
}
