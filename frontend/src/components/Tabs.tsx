import { useId, useState, type ReactNode } from "react";

export interface TabDef { id: string; label: string; content: ReactNode }

export default function Tabs({ tabs, initial }: { tabs: TabDef[]; initial?: string }) {
  const [active, setActive] = useState(initial ?? tabs[0]?.id);
  const uid = useId();
  const current = tabs.find((t) => t.id === active) ?? tabs[0];
  if (!current) return null;
  return (
    <div>
      <div role="tablist" aria-label="Result details" className="flex gap-1 overflow-x-auto border-b border-slate-200">
        {tabs.map((t) => (
          <button key={t.id} role="tab" id={`${uid}-t-${t.id}`} aria-selected={t.id === current.id} aria-controls={`${uid}-p-${t.id}`}
            tabIndex={t.id === current.id ? 0 : -1} onClick={() => setActive(t.id)}
            className={`-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${t.id === current.id ? "border-accent-600 text-accent-800" : "border-transparent text-slate-600 hover:text-slate-900"}`}>
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`${uid}-p-${current.id}`} aria-labelledby={`${uid}-t-${current.id}`} className="pt-4">{current.content}</div>
    </div>
  );
}
