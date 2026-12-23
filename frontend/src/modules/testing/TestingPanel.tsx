import { useMutation } from "@tanstack/react-query";
import { EvidenceBadge } from "@/components/EvidenceBadge";
import { codelensApi } from "@/services/api";

export function TestingPanel({ projectId }: { projectId: string }) {
  const mutation = useMutation({
    mutationFn: () => codelensApi.runTests(projectId),
  });

  const report = mutation.data;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-base font-semibold">Sandboxed Test Runner</h3>
          <p className="text-xs text-slate-400">
            Executes pytest inside Docker when available; reports exact observed output.
          </p>
        </div>
        <button
          onClick={() => mutation.mutate()}
          disabled={mutation.isPending}
          className="rounded-lg bg-brand-500 hover:bg-brand-600 disabled:opacity-50 px-3 py-1.5 text-xs font-semibold text-slate-950"
        >
          {mutation.isPending ? "Running..." : "Execute Project Tests"}
        </button>
      </div>

      {report && (
        <div className="rounded-lg border border-slate-800 bg-surface-950 p-3 space-y-2 text-xs">
          <div className="flex items-center gap-3">
            <EvidenceBadge status={report.status} />
            <span>Passed: {report.passed}</span>
            <span>Failed: {report.failed}</span>
            <span>Skipped: {report.skipped}</span>
          </div>
          <pre className="bg-surface-900 p-2 rounded overflow-x-auto text-slate-300 whitespace-pre-wrap">
            {report.output}
          </pre>
        </div>
      )}
    </div>
  );
}
