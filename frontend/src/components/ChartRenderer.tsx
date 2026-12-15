import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer,
  Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis,
} from "recharts";
import type { ChartSpec } from "../types/api";
import { formatAxisTick, formatByYFormat } from "../lib/format";
import { PALETTE, formatXLabel, prepare, toNum, truncateLabel } from "../lib/chartUtils";
import EmptyState from "./EmptyState";
import { BarChart3 } from "lucide-react";

const AXIS = { fontSize: 12, fill: "#475569" };
const GRID = "#e2e8f0";

function Kpi({ spec }: { spec: ChartSpec }) {
  const row = spec.data[0] ?? {};
  const keys = spec.y.length ? spec.y : Object.keys(row);
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" data-testid="kpi-grid">
      {keys.map((k) => (
        <div key={k} className="rounded-lg border border-slate-200 bg-slate-50 p-4">
          <div className="label-xs">{spec.y_label ?? k.replace(/_/g, " ")}</div>
          <div className="mt-1 text-3xl font-semibold tabular-nums text-slate-900">{formatByYFormat(toNum(row[k]), spec.y_format)}</div>
        </div>
      ))}
    </div>
  );
}

function Frame({ children, height = 320 }: { children: React.ReactElement; height?: number }) {
  return <div style={{ width: "100%", height }}><ResponsiveContainer width="100%" height="100%">{children}</ResponsiveContainer></div>;
}

export default function ChartRenderer({ spec }: { spec: ChartSpec }) {
  const fmt = (v: unknown) => formatByYFormat(v, spec.y_format);
  const tick = (v: unknown) => formatAxisTick(v, spec.y_format);
  const xKey = spec.x ?? "";
  const { rows, keys } = prepare(spec);
  const multi = keys.length > 1;
  const yLabel = spec.y_label ? { value: spec.y_label, angle: -90, position: "insideLeft" as const, style: { ...AXIS, textAnchor: "middle" as const } } : undefined;
  const xLabel = spec.x_label ? { value: spec.x_label, position: "insideBottom" as const, offset: -4, style: AXIS } : undefined;
  const tipStyle = { borderRadius: 8, border: "1px solid #cbd5e1", fontSize: 13 };

  let body: React.ReactNode;
  switch (spec.type) {
    case "kpi": body = <Kpi spec={spec} />; break;
    case "empty": body = <EmptyState icon={<BarChart3 size={28} />} title="No data to chart">The query returned no rows, so there is nothing to plot.</EmptyState>; break;
    case "table": body = <p className="rounded-md bg-slate-50 p-4 text-sm text-slate-700">This result is best read as a table. Open the Table tab for the full rows.</p>; break;
    case "line": case "multi_line":
      body = (
        <Frame><LineChart data={rows} margin={{ top: 8, right: 16, bottom: 20, left: 8 }}>
          <CartesianGrid stroke={GRID} vertical={false} />
          <XAxis dataKey={xKey} tick={AXIS} tickFormatter={formatXLabel} label={xLabel} minTickGap={16} />
          <YAxis tick={AXIS} tickFormatter={tick} label={yLabel} width={76} />
          <Tooltip formatter={(v) => fmt(v)} labelFormatter={formatXLabel} contentStyle={tipStyle} />
          {multi && <Legend verticalAlign="top" height={28} />}
          {keys.map((k, i) => <Line key={k} type="monotone" dataKey={k} name={k} stroke={PALETTE[i % PALETTE.length]} strokeWidth={2.25} dot={rows.length <= 24} isAnimationActive={false} connectNulls />)}
        </LineChart></Frame>
      ); break;
    case "bar":
      body = (
        <Frame><BarChart data={rows} margin={{ top: 8, right: 16, bottom: 20, left: 8 }}>
          <CartesianGrid stroke={GRID} vertical={false} />
          <XAxis dataKey={xKey} tick={AXIS} tickFormatter={(v) => truncateLabel(formatXLabel(v), 16)} label={xLabel} interval={0} />
          {/* Bars always start at zero (domain min is min(0, data)) so bar length stays proportional. */}
          <YAxis tick={AXIS} tickFormatter={tick} label={yLabel} width={76} domain={[(min: number) => Math.min(0, min), "auto"]} />
          <Tooltip formatter={(v) => fmt(v)} labelFormatter={formatXLabel} contentStyle={tipStyle} cursor={{ fill: "#f1f5f9" }} />
          {multi && <Legend verticalAlign="top" height={28} />}
          {keys.map((k, i) => <Bar key={k} dataKey={k} name={k} fill={PALETTE[i % PALETTE.length]} radius={[3, 3, 0, 0]} isAnimationActive={false} />)}
        </BarChart></Frame>
      ); break;
    case "hbar":
      body = (
        <Frame height={Math.max(260, Math.min(720, rows.length * 34 + 70))}><BarChart data={rows} layout="vertical" margin={{ top: 8, right: 24, bottom: 20, left: 8 }}>
          <CartesianGrid stroke={GRID} horizontal={false} />
          <XAxis type="number" tick={AXIS} tickFormatter={tick} domain={[(min: number) => Math.min(0, min), "auto"]} label={spec.y_label ? { value: spec.y_label, position: "insideBottom", offset: -4, style: AXIS } : undefined} />
          <YAxis type="category" dataKey={xKey} tick={AXIS} width={150} tickFormatter={(v) => truncateLabel(formatXLabel(v), 22)} interval={0} />
          <Tooltip formatter={(v) => fmt(v)} contentStyle={tipStyle} cursor={{ fill: "#f1f5f9" }} />
          {multi && <Legend verticalAlign="top" height={28} />}
          {keys.map((k, i) => <Bar key={k} dataKey={k} name={k} fill={PALETTE[i % PALETTE.length]} radius={[0, 3, 3, 0]} isAnimationActive={false} />)}
        </BarChart></Frame>
      ); break;
    case "scatter": {
      const pts = spec.data.map((r) => ({ ...r, [xKey]: toNum(r[xKey]), [spec.y[0]]: toNum(r[spec.y[0]]) })).filter((r) => r[xKey] !== null && r[spec.y[0]] !== null);
      body = (
        <Frame><ScatterChart margin={{ top: 8, right: 16, bottom: 24, left: 8 }}>
          <CartesianGrid stroke={GRID} />
          <XAxis type="number" dataKey={xKey} name={spec.x_label ?? xKey} tick={AXIS} label={xLabel} />
          <YAxis type="number" dataKey={spec.y[0]} name={spec.y_label ?? spec.y[0]} tick={AXIS} tickFormatter={tick} label={yLabel} width={76} />
          <ZAxis range={[70, 70]} />
          <Tooltip cursor={{ strokeDasharray: "3 3" }} contentStyle={tipStyle} formatter={(v, n) => (n === (spec.y_label ?? spec.y[0]) ? fmt(v) : String(v))} />
          <Scatter data={pts} fill={PALETTE[0]} isAnimationActive={false} />
        </ScatterChart></Frame>
      ); break;
    }
    case "donut": {
      const k = spec.y[0];
      const data = spec.data.map((r) => ({ name: String(r[xKey]), value: toNum(r[k]) ?? 0 }));
      body = (
        <Frame height={340}><PieChart>
          <Pie data={data} dataKey="value" nameKey="name" innerRadius="55%" outerRadius="85%" paddingAngle={1} isAnimationActive={false}>
            {data.map((_, i) => <Cell key={i} fill={PALETTE[i % PALETTE.length]} />)}
          </Pie>
          <Tooltip formatter={(v) => fmt(v)} contentStyle={tipStyle} />
          <Legend verticalAlign="bottom" />
        </PieChart></Frame>
      ); break;
    }
    default: body = <p className="text-sm text-slate-600">Unsupported chart type “{String((spec as { type: unknown }).type)}”. See the Table tab.</p>;
  }
  return (
    <figure data-testid="chart" data-chart-type={spec.type} aria-label={`${spec.title}. ${spec.reason}`} className="m-0">
      {spec.title && spec.type !== "kpi" && <figcaption className="mb-2 text-sm font-semibold text-slate-800">{spec.title}</figcaption>}
      {body}
      {spec.reason && <p className="mt-2 text-xs text-slate-500">Chart choice: {spec.reason}</p>}
      {spec.warnings.map((w) => <p key={w} className="mt-1 text-xs font-medium text-amber-800">⚠ {w}</p>)}
    </figure>
  );
}
