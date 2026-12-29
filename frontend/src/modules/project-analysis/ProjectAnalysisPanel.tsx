import { useMutation } from "@tanstack/react-query";
import { EvidenceBadge } from "@/components/EvidenceBadge";
import { codelensApi } from "@/services/api";

export function ProjectAnalysisPanel({ projectId }: { projectId: string }) {
  const mutation = useMutation({
    mutationFn: () => codelensApi.analyzeIntelligence(projectId),
  });
  const graphMutation = useMutation({
    mutationFn: () => codelensApi.getArchitectureGraph(projectId),
  });

  const report = mutation.data;
  const graph = graphMutation.data;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="font-title text-title-md text-on-surface">
            Evidence-Backed Project Intelligence
          </h3>
          <p className="font-body text-body-sm text-on-surface-muted">
            Detects languages, frameworks, APIs, databases, LLMs, AI agents, and RAG pipelines.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => graphMutation.mutate()}
            disabled={graphMutation.isPending}
            className="h-8 px-3 rounded border border-border-strong bg-surface hover:bg-surface-elevated disabled:opacity-50 font-label text-label-sm text-on-surface"
          >
            {graphMutation.isPending ? "Building Graph..." : "Architecture Graph"}
          </button>
          <button
            type="button"
            onClick={() => mutation.mutate()}
            disabled={mutation.isPending}
            className="h-8 px-3 rounded bg-accent hover:bg-accent-hover disabled:opacity-50 font-label text-label-sm text-on-accent"
          >
            {mutation.isPending ? "Analyzing..." : "Run Intelligence Scan"}
          </button>
        </div>
      </div>

      {graph && (
        <div className="rounded border border-border bg-canvas p-3 space-y-2 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-title text-title-sm text-on-surface">
              Architecture &amp; Knowledge Graph ({graph.nodes.length} nodes, {graph.edges.length} edges)
            </span>
          </div>
          <p className="text-on-surface-muted">{graph.evidence_note}</p>
          <pre className="p-2.5 rounded border border-border bg-code font-mono text-mono-sm text-on-surface overflow-x-auto">
            <code>{graph.mermaid}</code>
          </pre>
        </div>
      )}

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
