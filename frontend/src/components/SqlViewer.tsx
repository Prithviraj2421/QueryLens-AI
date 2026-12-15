import { useMemo, useState } from "react";
import { Check, Copy } from "lucide-react";
import { tokenizeSql } from "../lib/sqlHighlight";

export default function SqlViewer({ sql }: { sql: string | null | undefined }) {
  const [copied, setCopied] = useState<"ok" | "fail" | null>(null);
  const tokens = useMemo(() => (sql ? tokenizeSql(sql) : []), [sql]);
  if (!sql) return <p className="text-sm text-slate-600">No SQL was generated for this request.</p>;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(sql);
      setCopied("ok");
    } catch {
      // Clipboard API can be denied (insecure context / permissions): fall back to a hidden textarea.
      const ta = document.createElement("textarea");
      ta.value = sql;
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      setCopied(ok ? "ok" : "fail");
    }
    setTimeout(() => setCopied(null), 2000);
  };

  return (
    <div className="overflow-hidden rounded-md border border-slate-700 bg-slate-900">
      <div className="flex items-center justify-between border-b border-slate-700 px-3 py-1.5">
        <span className="text-xs font-medium text-slate-300">SQL (read-only, validated before execution)</span>
        <button className="btn btn-sm border-slate-600 bg-slate-800 text-slate-100 hover:bg-slate-700" onClick={copy} aria-label="Copy SQL">
          {copied === "ok" ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
          {copied === "ok" ? "Copied" : copied === "fail" ? "Copy failed" : "Copy"}
        </button>
      </div>
      <pre className="m-0 overflow-x-auto p-4 font-mono text-[13px] leading-relaxed text-slate-100" data-testid="sql-code"><code>
        {tokens.map((t, i) => (t.type === "plain" ? t.text : <span key={i} className={`sql-${t.type}`}>{t.text}</span>))}
      </code></pre>
    </div>
  );
}
