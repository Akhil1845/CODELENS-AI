import { useMutation } from "@tanstack/react-query";
import { EvidenceBadge } from "@/components/EvidenceBadge";
import { codelensApi } from "@/services/api";

export function CodeAnalyzerPanel({ projectId }: { projectId: string }) {
  const mutation = useMutation({
    mutationFn: () => codelensApi.analyzeCode(projectId),
  });

  const report = mutation.data;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-base font-semibold">AST &amp; Complexity Analyzer</h3>
          <p className="text-xs text-slate-400">
            Inspects functions, classes, complexity hotspots, and duplicate code blocks.
          </p>
        </div>
        <button
          onClick={() => mutation.mutate()}
          disabled={mutation.isPending}
          className="rounded-lg bg-brand-500 hover:bg-brand-600 disabled:opacity-50 px-3 py-1.5 text-xs font-semibold text-slate-950"
        >
          {mutation.isPending ? "Analyzing AST..." : "Analyze Source Code"}
        </button>
      </div>

      {report && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-4 text-xs text-slate-300">
            <span>Files: {report.files_analyzed}</span>
            <span>Symbols: {report.symbols.length}</span>
            <span>Avg Complexity: {report.average_complexity}</span>
            <span>Max Complexity: {report.max_complexity}</span>
            <EvidenceBadge status={report.status} />
          </div>
          {report.findings.length > 0 && (
            <div className="space-y-2">
              {report.findings.slice(0, 10).map((f) => (
                <div
                  key={f.id}
                  className="rounded-lg border border-slate-800 bg-surface-950 p-3 text-xs"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-slate-100">{f.title}</span>
                    <EvidenceBadge status={f.evidence_status} />
                  </div>
                  <p className="text-slate-400 mt-1">{f.description}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
