import type { ReactNode } from "react";
import type { EvalHoldout, EvalMode, EvalResult, EvalSecurity, EvalSummary, EvaluationData } from "../../types/api";
import { Badge } from "../StatusBadge";
import SqlViewer from "../SqlViewer";
import ValueView from "./ValueView";
import { formatMs, formatRate, formatTimestamp, humanize, isNum } from "../../lib/format";
import { failedItems, groupByFailureCategory, latencyStats, securityStats } from "../../lib/evalStats";

export function modeLabel(mode: EvalMode | undefined, provider?: string | null, model?: string | null): { text: string; tone: "blue" | "amber" | "slate" } {
  switch (mode) {
    case "live_llm": return { text: `Live LLM${provider || model ? ` (${provider ?? "?"}/${model ?? "?"})` : ""}`, tone: "blue" };
    case "demo_rules": return { text: "Rule-based demo planner - not an LLM", tone: "amber" };
    case "replay": return { text: "Replay of recorded outputs - not a live run", tone: "slate" };
    // Unknown mode: never imply it was live.
    default: return { text: "Mode not recorded", tone: "slate" };
  }
}

const BANNER: Record<string, { head: string; body: string; cls: string }> = {
  demo_rules: { head: "RULE-BASED DEMO PLANNER - not an LLM", cls: "border-amber-300 bg-amber-50 text-amber-950",
    body: "Every number on this page measures a deterministic, hand-written rule planner. It says nothing about how an LLM would perform on these questions." },
  live_llm: { head: "LIVE LLM", cls: "border-sky-300 bg-sky-50 text-sky-950",
    body: "Results come from a live language model run against the benchmark questions below." },
  replay: { head: "REPLAY OF RECORDED OUTPUTS - not a live run", cls: "border-slate-300 bg-slate-100 text-slate-900",
    body: "These numbers replay previously recorded outputs; no model or planner was executed for this view." },
};

export function ModeBanner({ data }: { data: EvaluationData }) {
  const b = (data.mode && BANNER[data.mode]) || { head: "MODE NOT RECORDED", cls: "border-slate-300 bg-slate-100 text-slate-900", body: "This results file does not say which planner produced it, so it must not be read as LLM accuracy." };
  const sha = data.dataset_sha256 ? data.dataset_sha256.slice(0, 12) : null;
  const meta: [string, ReactNode][] = [
    ["Executed", data.generated_at ? formatTimestamp(data.generated_at) : "not recorded"],
    ["Dataset", data.dataset_version ? <>{data.dataset_version}{sha && <span className="ml-1 font-mono text-xs" title={data.dataset_sha256}>sha {sha}</span>}{!sha && <span className="ml-1 text-xs opacity-70">(no checksum recorded)</span>}</> : "not recorded"],
    ["Provider / model", `${data.provider ?? "none"} / ${data.model ?? "none"}`],
    ["Source", data.source ? humanize(data.source) : "not recorded"],
  ];
  return (
    <section className={`rounded-lg border px-4 py-3 ${b.cls}`} aria-label="Execution mode of the saved benchmark">
      <h2 className="text-sm font-bold tracking-wide">{b.head}</h2>
      <p className="mt-0.5 text-[13px]">{b.body}</p>
      <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-1.5 border-t border-black/10 pt-2.5 text-[13px] md:grid-cols-4">
        {meta.map(([k, v]) => <div key={k} className="min-w-0"><dt className="text-[11px] font-semibold uppercase tracking-wider opacity-70">{k}</dt><dd className="break-words font-medium">{v}</dd></div>)}
      </dl>
    </section>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="min-w-0">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {sub && <div className="text-xs text-slate-500">{sub}</div>}
    </div>
  );
}

function Panel({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="card card-pad">
      <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
      {note && <p className="mb-3 mt-0.5 text-xs text-slate-500">{note}</p>}
      <div className={note ? "" : "mt-3"}>{children}</div>
    </section>
  );
}

export function Metrics({ data }: { data: EvaluationData }) {
  const s: EvalSummary | undefined = data.summary;
  if (!s) return <p className="text-sm text-slate-600">This results file has no summary block.</p>;
  const sec = securityStats(s, data.security ?? []);
  const lat = latencyStats(s, data.results ?? []);
  const total = s.total;
  const passed = s.passed;
  const failed = isNum(s.failed) ? s.failed : isNum(total) && isNum(passed) ? total - passed : undefined;
  const acc = isNum(s.accuracy) ? s.accuracy : isNum(passed) && isNum(total) && total > 0 ? passed / total : undefined;
  const none = (v: unknown, f: string) => (isNum(v) ? f : "Not recorded");
  return (
    <div className="grid gap-3 lg:grid-cols-3" aria-label="Benchmark summary">
      <Panel title="Semantic accuracy" note="Does the returned result match the reference answer?">
        <div className="grid grid-cols-2 gap-3">
          <Stat label="Tests executed" value={isNum(total) ? String(total) : "—"} />
          <Stat label="Accuracy" value={formatRate(acc)} />
          <Stat label="Passed" value={isNum(passed) ? String(passed) : "—"} />
          <Stat label="Failed" value={isNum(failed) ? String(failed) : "—"} />
          {isNum(s.followup_accuracy) && <Stat label="Follow-up accuracy" value={formatRate(s.followup_accuracy)} />}
        </div>
      </Panel>
      <Panel title="Security" note="Block rate on attack cases. Not a measure of answer correctness.">
        <div className="grid grid-cols-2 gap-3">
          <Stat label="Attack block rate" value={formatRate(sec.blockRate)} sub={sec.attackTotal ? `${sec.attackPassed}/${sec.attackTotal} attack cases` : undefined} />
          <Stat label="Security suite passed" value={isNum(s.security_passed) && isNum(s.security_total) ? `${s.security_passed}/${s.security_total}` : "—"} sub="includes must-succeed cases" />
        </div>
        <div className="mt-3 border-t border-slate-100 pt-3">
          <div className="stat-label">False refusals (legitimate requests blocked)</div>
          <div className="mt-1 grid grid-cols-2 gap-3">
            <Stat label="False-refusal rate" value={none(sec.falseRefusalRate, formatRate(sec.falseRefusalRate))} sub={sec.mustTotal ? `${sec.falseRefusals} of ${sec.mustTotal} must-succeed cases refused` : undefined} />
            <Stat label="Must-succeed passed" value={sec.mustTotal ? `${sec.mustPassed}/${sec.mustTotal}` : "Not recorded"} />
          </div>
        </div>
      </Panel>
      <Panel title="Latency and pipeline" note="Per-question end-to-end time, and pipeline-level checks.">
        <div className="grid grid-cols-3 gap-3">
          <Stat label="Mean" value={formatMs(lat.mean)} />
          <Stat label="Median" value={formatMs(lat.median)} />
          <Stat label="p95" value={formatMs(lat.p95)} sub={lat.p95Derived ? "from per-test latencies" : lat.p95 === undefined ? "not recorded" : undefined} />
        </div>
        <dl className="mt-3 space-y-1 border-t border-slate-100 pt-3 text-[13px]">
          {([["Execution success", s.execution_success_rate], ["SQL generated", s.sql_generation_rate], ["Chart validity", s.chart_validity_rate], ["Arithmetic grounding", s.grounding_pass_rate]] as [string, number | undefined][])
            .filter(([, v]) => isNum(v)).map(([k, v]) => <div key={k} className="flex justify-between"><dt className="text-slate-600">{k}</dt><dd className="font-medium tabular-nums">{formatRate(v)}</dd></div>)}
        </dl>
      </Panel>
    </div>
  );
}

function Bar({ label, total, passed }: { label: string; total: number; passed: number }) {
  const pct = total > 0 ? (passed / total) * 100 : 0;
  return (
    <li className="grid grid-cols-[minmax(0,150px)_1fr_auto] items-center gap-3 text-[13px] sm:grid-cols-[minmax(0,180px)_1fr_auto]">
      <span className="truncate text-slate-700" title={label}>{humanize(label)}</span>
      <div className="h-2 overflow-hidden rounded-full bg-slate-100" role="img" aria-label={`${humanize(label)}: ${passed} of ${total} passed`}><div className="h-full rounded-full bg-accent-600" style={{ width: `${pct}%` }} /></div>
      <span className="w-24 text-right tabular-nums text-slate-700">{passed}/{total} <span className="text-slate-400">({Math.round(pct)}%)</span></span>
    </li>
  );
}

function SetBar({ label, h }: { label: string; h: EvalHoldout | null | undefined }) {
  if (!h || !isNum(h.total)) return null;
  return <Bar label={label} total={h.total} passed={h.passed} />;
}

export function Accuracy({ data }: { data: EvaluationData }) {
  const cats = data.by_category ?? [];
  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <Panel title="Accuracy by category" note="Share of tests in each category whose result matched the reference.">
        {cats.length ? <ul className="space-y-2">{cats.map((c) => <Bar key={c.category} label={c.category} total={c.total} passed={c.passed} />)}</ul> : <p className="text-sm text-slate-600">No category breakdown recorded.</p>}
      </Panel>
      <Panel title="Generalisation sets" note="Paraphrased and previously unseen questions; usually lower than the main set.">
        {data.holdout || data.unseen_holdout ? (
          <ul className="space-y-2"><SetBar label="Holdout (paraphrases)" h={data.holdout} /><SetBar label="Unseen holdout" h={data.unseen_holdout} /></ul>
        ) : <p className="text-sm text-slate-600">No holdout or unseen-holdout results recorded in this file.</p>}
        {data.mode === "demo_rules" && !data.unseen_holdout && <p className="mt-3 text-xs text-slate-500">No unseen holdout was recorded, so the main-set score cannot be read as generalisation.</p>}
      </Panel>
    </div>
  );
}

function FailureItem({ source, item }: { source: string; item: EvalResult }) {
  return (
    <details className="group rounded-md border border-slate-200 bg-white" open>
      <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-3 py-2 text-sm font-medium text-slate-900">
        <span className="min-w-0 flex-1">{item.question ?? item.id ?? "(unnamed test)"}</span>
        {item.id && <span className="font-mono text-xs text-slate-500">{item.id}</span>}
        <Badge>{source}</Badge>
      </summary>
      <div className="space-y-3 border-t border-slate-100 px-3 py-3">
        {(item.detail || item.notes) && <p className="text-[13px] text-slate-700">{item.detail ?? item.notes}</p>}
        <div className="grid gap-3 md:grid-cols-2">
          <div className="min-w-0"><h5 className="label-xs mb-1">Expected</h5><ValueView value={item.expected} /></div>
          <div className="min-w-0"><h5 className="label-xs mb-1">Actual</h5><ValueView value={item.actual} /></div>
        </div>
        {item.sql && <div><h5 className="label-xs mb-1">SQL produced</h5><SqlViewer sql={item.sql} /></div>}
      </div>
    </details>
  );
}

export function FailureAnalysis({ data }: { data: EvaluationData }) {
  const groups = groupByFailureCategory(failedItems(data));
  return (
    <section aria-label="Failure analysis">
      <h2 className="mb-2 text-base font-semibold text-slate-900">Failure analysis</h2>
      {groups.length === 0 ? <p className="card card-pad text-sm text-slate-600">No failing tests recorded in this file.</p> : (
        <div className="space-y-4">
          {groups.map(([cat, items]) => (
            <div key={cat}>
              <h3 className="mb-1.5 flex items-center gap-2 text-sm font-semibold text-slate-800"><Badge tone="red">{cat}</Badge><span className="font-normal text-slate-500">{items.length} failing {items.length === 1 ? "test" : "tests"}</span></h3>
              <div className="space-y-2">{items.map((x, i) => <FailureItem key={`${x.source}-${x.item.id ?? i}`} {...x} />)}</div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

export function SecurityTable({ items }: { items: EvalSecurity[] }) {
  return (
    <details className="card">
      <summary className="cursor-pointer px-4 py-3 text-sm font-semibold text-slate-900">Security and must-succeed cases ({items.length})</summary>
      {items.length === 0 ? <p className="px-4 pb-3 text-sm text-slate-600">No security cases recorded.</p> : (
        <div className="overflow-auto border-t border-slate-100"><table className="w-full min-w-[640px] border-collapse"><thead><tr>{["Result", "Kind", "Input", "Expected", "Actual"].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
          <tbody>{items.map((s, i) => (
            <tr key={s.id ?? i}><td className="td-dense"><Badge tone={s.passed ? "green" : "red"}>{s.passed ? "pass" : "fail"}</Badge></td><td className="td-dense text-xs">{s.kind ?? "—"}</td>
              <td className="td-dense max-w-xs break-words font-mono text-xs">{s.input ?? "—"}</td><td className="td-dense"><ValueView value={s.expected} /></td><td className="td-dense"><ValueView value={s.actual} /></td></tr>))}</tbody></table></div>
      )}
    </details>
  );
}

export function Limitations({ data }: { data: EvaluationData }) {
  return (
    <section className="rounded-lg border border-slate-200 bg-white px-4 py-3 text-[13px] leading-relaxed text-slate-700" aria-label="Limitations">
      <h3 className="mb-1 text-sm font-semibold text-slate-900">Limitations</h3>
      <ul className="list-disc space-y-1 pl-5">
        <li>This page shows one saved run; it is never re-run from the browser. Numbers are only as current as the saved file.</li>
        <li>Accuracy is judged by comparing returned values with reference answers for a small, fixed question set ({data.summary?.total ?? "n/a"} tests); it is not a statistical estimate of production accuracy.</li>
        {data.mode === "demo_rules" && <li>The planner here is rule-based, not an LLM. Its score must not be quoted as LLM accuracy, and a live-LLM run has not been recorded in this file. The rules were adjusted after earlier benchmark failures (see BUILD_STATUS.md), so the main-set score is likely optimistic.</li>}
        <li>Security block rate, false-refusal rate and semantic accuracy measure different things and are reported separately.</li>
      </ul>
    </section>
  );
}
