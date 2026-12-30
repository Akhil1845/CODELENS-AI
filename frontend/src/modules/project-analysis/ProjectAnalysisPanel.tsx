import { useState } from "react";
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
        <ArchitectureGraphCard graph={graph} />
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

interface ArchGraphData {
  project_id: string;
  mermaid: string;
  diagrams?: Record<string, string>;
  nodes: Array<{ id: string; label: string; kind: string; evidence: string }>;
  edges: Array<{ from: string; to: string; label: string; status: string }>;
  evidence_note: string;
}

const KIND_COLORS: Record<string, string> = {
  project: "#0284c7",
  framework: "#0d9488",
  database: "#7c3aed",
  api: "#d97706",
  llm: "#2563eb",
  agent: "#059669",
};

function ArchitectureGraphCard({ graph }: { graph: ArchGraphData }) {
  const diagramKeys = Object.keys(graph.diagrams || { system: graph.mermaid });
  const [activeView, setActiveView] = useState<string>(diagramKeys[0] || "system");
  const [showCode, setShowCode] = useState(false);

  const nonRoot = graph.nodes.filter((n) => n.id !== "project");
  const width = 680;
  const height = Math.max(220, Math.ceil(nonRoot.length / 2) * 58 + 60);
  const positions: Record<string, { x: number; y: number }> = {
    project: { x: 110, y: Math.round(height / 2) },
  };
  nonRoot.forEach((n, idx) => {
    const col = idx % 2;
    const row = Math.floor(idx / 2);
    positions[n.id] = { x: 350 + col * 190, y: 42 + row * 56 };
  });

  const activeMermaid = (graph.diagrams && graph.diagrams[activeView]) || graph.mermaid;

  return (
    <div className="rounded border border-border bg-canvas p-3 space-y-2 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-title text-title-sm text-on-surface">
          Architecture &amp; Knowledge Graph ({graph.nodes.length} nodes, {graph.edges.length} edges)
        </span>
        <div className="flex items-center gap-1.5">
          {diagramKeys.map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => setActiveView(key)}
              className={`h-6 px-2 rounded border text-[11px] ${
                activeView === key
                  ? "border-accent bg-accent text-on-accent"
                  : "border-border bg-surface text-on-surface"
              }`}
            >
              {key}
            </button>
          ))}
          <button
            type="button"
            onClick={() => setShowCode((v) => !v)}
            className="h-6 px-2 rounded border border-border bg-surface text-on-surface text-[11px]"
          >
            {showCode ? "Hide Mermaid" : "Mermaid Source"}
          </button>
        </div>
      </div>
      <p className="text-on-surface-muted">{graph.evidence_note}</p>
      <div className="rounded border border-border bg-surface p-2 overflow-x-auto">
        <svg viewBox={`0 0 ${width} ${height}`} className="w-full min-w-[520px] h-auto" role="img" aria-label="Architecture Graph">
          {graph.edges.map((e, idx) => {
            const p1 = positions[e.from];
            const p2 = positions[e.to];
            if (!p1 || !p2) return null;
            return (
              <g key={`${e.from}-${e.to}-${idx}`}>
                <line x1={p1.x} y1={p1.y} x2={p2.x} y2={p2.y} stroke="#64748b" strokeWidth={1.5} strokeDasharray="3 2" />
              </g>
            );
          })}
          {graph.nodes.map((n) => {
            const pos = positions[n.id];
            if (!pos) return null;
            const fill = KIND_COLORS[n.kind] || "#334155";
            return (
              <g key={n.id} transform={`translate(${pos.x - 74}, ${pos.y - 16})`}>
                <rect width={148} height={32} rx={6} fill={fill} opacity={0.92} />
                <text x={74} y={14} textAnchor="middle" fill="#ffffff" fontSize={10} fontWeight={600}>
                  {n.label.slice(0, 20)}
                </text>
                <text x={74} y={25} textAnchor="middle" fill="#e2e8f0" fontSize={8}>
                  {n.kind} · {n.evidence}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
      {showCode && (
        <pre className="p-2.5 rounded border border-border bg-code font-mono text-mono-sm text-on-surface overflow-x-auto">
          <code>{activeMermaid}</code>
        </pre>
      )}
    </div>
  );
}
