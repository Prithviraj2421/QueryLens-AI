import type { ReactNode } from "react";

export default function EmptyState({ icon, title, children, action, tone = "neutral" }: {
  icon?: ReactNode; title: string; children?: ReactNode; action?: ReactNode; tone?: "neutral" | "warn" | "danger";
}) {
  const ring = tone === "danger" ? "border-red-200 bg-red-50" : tone === "warn" ? "border-amber-200 bg-amber-50" : "border-slate-200 bg-white";
  return (
    <div role="status" className={`flex flex-col items-center gap-2 rounded-lg border border-dashed px-6 py-10 text-center ${ring}`}>
      {icon && <div className="text-slate-500" aria-hidden="true">{icon}</div>}
      <h3 className="text-base font-semibold text-slate-900">{title}</h3>
      {children && <div className="max-w-xl text-sm text-slate-700">{children}</div>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}
