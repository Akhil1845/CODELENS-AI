import { useMutation } from "@tanstack/react-query";
import { EvidenceBadge } from "@/components/EvidenceBadge";
import { codelensApi } from "@/services/api";

export function ProjectAnalysisPanel({ projectId }: { projectId: string }) {
  const mutation = useMutation({
    mutationFn: () => codelensApi.analyzeIntelligence(projectId),
  });

  const report = mutation.data;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-base font-semibold">Evidence-Backed Project Intelligence</h3>
          <p className="text-xs text-slate-400">
            Detects languages, frameworks, APIs, databases, LLMs, AI agents, and RAG pipelines.
          </p>
        </div>
        <button
          onClick={() => mutation.mutate()}
          disabled={mutation.isPending}
          className="rounded-lg bg-brand-500 hover:bg-brand-600 disabled:opacity-50 px-3 py-1.5 text-xs font-semibold text-slate-950"
        >
          {mutation.isPending ? "Analyzing..." : "Run Intelligence Scan"}
        </button>
      </div>

      {mutation.isError && (
        <p className="text-xs text-rose-400">Analysis request failed. Verify backend connection.</p>
      )}

      {report && (
        <div className="space-y-4">
          <div className="rounded-lg border border-slate-800 bg-surface-950 p-3 text-xs text-slate-300">
            {report.architecture_summary}
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {[
              { label: "Languages", items: report.languages },
              { label: "Frameworks", items: report.frameworks },
              { label: "Databases & Vector Stores", items: report.databases },
              { label: "LLM Integrations", items: report.llms },
              { label: "AI Agents", items: report.agents },
              { label: "RAG Pipelines", items: report.rag_components },
            ].map((group) => (
              <div
                key={group.label}
                className="rounded-lg border border-slate-800 bg-surface-950/70 p-3"
              >
                <div className="text-xs font-semibold text-slate-300 mb-2">{group.label}</div>
                {group.items.length === 0 ? (
                  <EvidenceBadge status="not_detected" />
                ) : (
                  <ul className="space-y-1.5">
                    {group.items.map((item, idx) => (
                      <li key={`${item.name}-${idx}`} className="flex items-center justify-between text-xs">
                        <span className="text-slate-200">{item.name}</span>
                        <EvidenceBadge status={item.status} />
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
