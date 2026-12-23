import { useAgentRegistry } from "@/hooks/useCodeLensQueries";

export function AgentRegistryPage() {
  const { data: agents = [], isLoading, isError } = useAgentRegistry();

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Central LangGraph Agent Registry</h1>
        <p className="text-sm text-slate-400 mt-1">
          All specialist agents implementing the shared BaseAgent contract.
        </p>
      </div>
      {isLoading && <p className="text-sm text-slate-400">Loading registry...</p>}
      {isError && <p className="text-sm text-rose-400">Unable to load agent registry.</p>}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
        {agents.map((agent) => (
          <div
            key={agent.agent_id}
            className="rounded-xl border border-slate-800 bg-surface-900 p-4 space-y-2"
          >
            <div className="flex items-center justify-between">
              <span className="font-semibold text-sm text-slate-100">{agent.name}</span>
              <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-surface-800 text-brand-400">
                {agent.owner_module}
              </span>
            </div>
            <p className="text-xs text-slate-400">{agent.description}</p>
            <div className="text-[11px] text-slate-500 font-mono">
              id: {agent.agent_id}
              {agent.depends_on.length > 0 && ` | depends_on: ${agent.depends_on.join(", ")}`}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
