import { Link, NavLink, Outlet } from "react-router-dom";
import {
  Activity,
  Bot,
  FolderGit2,
  LayoutDashboard,
  Settings,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { useHealth } from "@/hooks/useCodeLensQueries";

const navItems = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard },
  { to: "/projects", label: "Projects", icon: FolderGit2 },
  { to: "/generator", label: "Project Generator", icon: Sparkles },
  { to: "/agents", label: "Agent Registry", icon: Bot },
  { to: "/settings", label: "Settings", icon: Settings },
];

export function AppLayout() {
  const { data: health, isLoading, isError } = useHealth();

  return (
    <div className="min-h-screen flex bg-surface-950 text-slate-100">
      <aside className="w-64 shrink-0 border-r border-slate-800/80 bg-surface-900 flex flex-col">
        <div className="px-5 py-5 border-b border-slate-800/80 flex items-center gap-3">
          <div className="h-9 w-9 rounded-lg bg-brand-500/20 border border-brand-400/30 flex items-center justify-center text-brand-400">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <Link to="/" className="font-semibold tracking-tight text-slate-100 block">
              CodeLens AI
            </Link>
            <span className="text-xs text-slate-400">Evidence-Backed Studio</span>
          </div>
        </div>

        <nav className="flex-1 p-3 space-y-1">
          {navItems.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                `flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors ${
                  isActive
                    ? "bg-brand-500/15 text-brand-400 border border-brand-500/30"
                    : "text-slate-300 hover:bg-surface-800 hover:text-white"
                }`
              }
            >
              <Icon className="h-4 w-4" />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="p-4 border-t border-slate-800/80 text-xs">
          <div className="flex items-center gap-2 text-slate-300 font-medium mb-1">
            <Activity className="h-3.5 w-3.5 text-brand-400" />
            <span>Backend Status</span>
          </div>
          {isLoading ? (
            <span className="text-slate-400">Checking /api/v1/health...</span>
          ) : isError ? (
            <span className="text-rose-400">Backend unreachable</span>
          ) : (
            <span
              className={
                health?.status === "healthy" ? "text-emerald-400" : "text-amber-300"
              }
            >
              {health?.status.toUpperCase()} ({health?.components.filter((c) => c.healthy).length}/
              {health?.components.length} healthy)
            </span>
          )}
        </div>
      </aside>

      <main className="flex-1 min-w-0 overflow-y-auto p-6 lg:p-8">
        <Outlet />
      </main>
    </div>
  );
}
