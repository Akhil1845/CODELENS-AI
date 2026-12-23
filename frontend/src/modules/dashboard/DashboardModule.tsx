import { Activity, AlertTriangle, CheckCircle2, FolderKanban } from "lucide-react";
import { Link } from "react-router-dom";
import { useHealth, useProjects } from "@/hooks/useCodeLensQueries";

export function DashboardModule() {
  const { data: health, isLoading: healthLoading, isError: healthError } = useHealth();
  const { data: projects = [], isLoading: projectsLoading } = useProjects();

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Engineering Control Plane</h1>
        <p className="text-sm text-slate-400 mt-1">
          Inspect repositories, coordinate LangGraph agents, query project RAG, and review
          evidence-backed findings.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="rounded-xl border border-slate-800 bg-surface-900 p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>API & Infrastructure</span>
            <Activity className="h-4 w-4 text-brand-400" />
          </div>
          <div className="mt-2 text-xl font-semibold">
            {healthLoading ? "Loading..." : healthError ? "Offline" : health?.status.toUpperCase()}
          </div>
          <p className="text-xs text-slate-400 mt-1">
            {health?.app_name ?? "CodeLens AI"} v{health?.version ?? "0.1.0"}
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-surface-900 p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Managed Projects</span>
            <FolderKanban className="h-4 w-4 text-brand-400" />
          </div>
          <div className="mt-2 text-xl font-semibold">
            {projectsLoading ? "..." : projects.length}
          </div>
          <Link to="/projects" className="text-xs text-brand-400 hover:underline mt-1 inline-block">
            Open projects & import &rarr;
          </Link>
        </div>

        <div className="rounded-xl border border-slate-800 bg-surface-900 p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Verification Policy</span>
            <CheckCircle2 className="h-4 w-4 text-emerald-400" />
          </div>
          <div className="mt-2 text-sm font-medium text-slate-200">
            Evidence-Only Reporting
          </div>
          <p className="text-xs text-slate-400 mt-1">
            Unverified integrations are labeled NOT DETECTED or BLOCKED.
          </p>
        </div>
      </div>

      <section className="rounded-xl border border-slate-800 bg-surface-900 p-5">
        <h2 className="text-sm font-semibold text-slate-200 mb-3">Observed Subsystem Health</h2>
        {healthError && (
          <div className="flex items-center gap-2 text-sm text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-lg p-3">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>Unable to connect to FastAPI backend (/api/v1/health). Start backend first.</span>
          </div>
        )}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          {health?.components.map((comp) => (
            <div
              key={comp.name}
              className="rounded-lg border border-slate-800 bg-surface-950/70 p-3"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  {comp.name}
                </span>
                <span
                  className={`text-[11px] font-medium px-2 py-0.5 rounded-full ${
                    comp.healthy
                      ? "bg-emerald-500/15 text-emerald-300"
                      : "bg-amber-500/15 text-amber-300"
                  }`}
                >
                  {comp.status}
                </span>
              </div>
              <p className="text-xs text-slate-400 mt-2 line-clamp-2">{comp.details}</p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
