import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { Bookmark, Database, FlaskConical, MessageSquareText, ScrollText, ScanSearch } from "lucide-react";
import { isMockMode } from "../services/api";

const NAV = [
  { to: "/", label: "Ask Data", icon: MessageSquareText, end: true },
  { to: "/schema", label: "Schema", icon: Database, end: false },
  { to: "/audit", label: "Audit", icon: ScrollText, end: false },
  { to: "/evaluation", label: "Evaluation", icon: FlaskConical, end: false },
  { to: "/saved", label: "Saved", icon: Bookmark, end: false },
];

export function Brand() {
  return (
    <div className="flex items-center gap-2.5">
      <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent-700 text-white" aria-hidden="true">
        <ScanSearch size={18} />
      </span>
      <div className="leading-tight">
        <div className="text-[15px] font-semibold tracking-tight text-slate-900">QueryLens AI</div>
        <div className="text-[11px] text-slate-500">Read-only text-to-SQL analytics</div>
      </div>
    </div>
  );
}

export default function Layout({ children }: { children: ReactNode }) {
  const mock = isMockMode();
  return (
    <div className="flex h-full flex-col">
      {mock && (
        <div role="status" className="shrink-0 bg-amber-400 px-3 py-1 text-center text-xs font-bold tracking-wide text-amber-950">
          MOCK DATA - fixtures for UI development. Results are not from the real database or backend.
        </div>
      )}
      <div className="flex min-h-0 flex-1 flex-col md:flex-row">
        <header className="flex shrink-0 items-center border-b border-slate-200 bg-white px-4 py-2 md:hidden">
          <Brand />
        </header>
        <aside className="hidden w-56 shrink-0 flex-col border-r border-slate-200 bg-white md:flex" aria-label="Sidebar">
          <div className="border-b border-slate-200 px-4 py-3.5"><Brand /></div>
          <nav aria-label="Workspaces" className="flex flex-1 flex-col gap-0.5 p-2.5">
            {NAV.map(({ to, label, icon: Icon, end }) => (
              <NavLink key={to} to={to} end={end}
                className={({ isActive }) => `flex items-center gap-2.5 rounded-md px-3 py-2 text-sm font-medium ${isActive ? "bg-accent-50 text-accent-800 ring-1 ring-inset ring-accent-100" : "text-slate-700 hover:bg-slate-100"}`}>
                <Icon size={18} aria-hidden="true" />{label}
              </NavLink>
            ))}
          </nav>
          <div className="border-t border-slate-200 p-4 text-xs leading-relaxed text-slate-500">Read-only. Every request is recorded in the audit log.</div>
        </aside>
        <main className="min-h-0 min-w-0 flex-1 overflow-y-auto" id="main">{children}</main>
        <nav aria-label="Workspaces" className="grid shrink-0 grid-cols-5 border-t border-slate-200 bg-white md:hidden">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink key={to} to={to} end={end}
              className={({ isActive }) => `flex flex-col items-center gap-0.5 py-2 text-[11px] font-medium ${isActive ? "text-accent-800" : "text-slate-600"}`}>
              <Icon size={18} aria-hidden="true" />{label}
            </NavLink>
          ))}
        </nav>
      </div>
    </div>
  );
}
