import { useMemo } from "react";
import type { Relationship, SchemaTable } from "../../types/api";

interface Props { tables: SchemaTable[]; relationships: Relationship[]; selected?: string | null; onSelect?: (name: string) => void }

const W = 720, H = 460, NODE_W = 130, NODE_H = 30;

/** Deterministic circular layout: nodes sorted by name and placed evenly on an ellipse. No physics, same output every render. */
export function layoutNodes(names: string[]): Record<string, { x: number; y: number }> {
  const sorted = [...names].sort();
  const n = sorted.length;
  const out: Record<string, { x: number; y: number }> = {};
  sorted.forEach((name, i) => {
    const a = (2 * Math.PI * i) / Math.max(n, 1) - Math.PI / 2;
    out[name] = { x: W / 2 + (W / 2 - NODE_W / 2 - 16) * Math.cos(a), y: H / 2 + (H / 2 - NODE_H / 2 - 16) * Math.sin(a) };
  });
  return out;
}

export default function RelationshipGraph({ tables, relationships, selected, onSelect }: Props) {
  const kinds = useMemo(() => new Map(tables.map((t) => [t.name, t.kind])), [tables]);
  const names = useMemo(() => {
    const inRel = new Set<string>();
    relationships.forEach((r) => { inRel.add(r.from_table); inRel.add(r.to_table); });
    return [...inRel].filter((n) => kinds.has(n));
  }, [relationships, kinds]);
  const pos = useMemo(() => layoutNodes(names), [names]);
  if (names.length === 0) return <p className="text-sm text-slate-600">No foreign-key relationships were reported.</p>;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full rounded-md border border-slate-200 bg-white" role="img" aria-label="Foreign key relationship graph">
      <defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="#64748b" /></marker></defs>
      {relationships.map((r, i) => {
        const a = pos[r.from_table], b = pos[r.to_table];
        if (!a || !b) return null;
        return (
          <g key={i}>
            <title>{`${r.from_table}.${r.from_column} → ${r.to_table}.${r.to_column}`}</title>
            <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke="#94a3b8" strokeWidth={1.5} markerEnd="url(#arrow)" />
          </g>
        );
      })}
      {names.map((n) => {
        const p = pos[n]; const sel = n === selected;
        return (
          <g key={n} transform={`translate(${p.x - NODE_W / 2},${p.y - NODE_H / 2})`} tabIndex={0} role="button" aria-label={`Table ${n}`}
            style={{ cursor: "pointer" }} onClick={() => onSelect?.(n)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") onSelect?.(n); }}>
            <rect width={NODE_W} height={NODE_H} rx={6} fill={sel ? "#065f46" : kinds.get(n) === "view" ? "#f0fdfa" : "#f8fafc"} stroke={sel ? "#065f46" : "#475569"} strokeWidth={1.25} />
            <text x={NODE_W / 2} y={NODE_H / 2 + 4} textAnchor="middle" fontSize={12} fontWeight={600} fill={sel ? "#fff" : "#0f172a"}>{n.length > 18 ? `${n.slice(0, 17)}…` : n}</text>
          </g>
        );
      })}
    </svg>
  );
}
