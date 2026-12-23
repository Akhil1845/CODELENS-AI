import { useMutation } from "@tanstack/react-query";
import { EvidenceBadge } from "@/components/EvidenceBadge";
import { codelensApi } from "@/services/api";

export function SecurityPanel({ projectId }: { projectId: string }) {
  const mutation = useMutation({
    mutationFn: () => codelensApi.scanSecurity(projectId),
  });
  const report = mutation.data;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-base font-semibold">Security &amp; Vulnerability Scan</h3>
          <p className="text-xs text-slate-400">
            Runs secret scanning, OWASP checks, Bandit, Semgrep, and Trivy when available.
          </p>
        </div>
        <button
          onClick={() => mutation.mutate()}
          disabled={mutation.isPending}
          className="rounded-lg bg-brand-500 hover:bg-brand-600 disabled:opacity-50 px-3 py-1.5 text-xs font-semibold text-slate-950"
        >
          {mutation.isPending ? "Scanning..." : "Run Security Scan"}
        </button>
      </div>

      {report && (
        <div className="space-y-3 text-xs">
          <div className="flex flex-wrap gap-2">
            <span className="text-slate-300">
              Executed: {report.scanners_executed.join(", ") || "none"}
            </span>
          </div>
          {Object.keys(report.scanners_unavailable).length > 0 && (
            <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-amber-200">
              Unavailable tools:{" "}
              {Object.entries(report.scanners_unavailable)
                .map(([k, v]) => `${k} (${v})`)
                .join("; ")}
            </div>
          )}
          <div className="space-y-2">
            {report.findings.map((f) => (
              <div key={f.id} className="rounded-lg border border-slate-800 bg-surface-950 p-3">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-slate-100">{f.title}</span>
                  <EvidenceBadge status={f.evidence_status} />
                </div>
                <p className="text-slate-400 mt-1">{f.description}</p>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
