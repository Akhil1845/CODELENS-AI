import { useCallback, useEffect, useState } from 'react';
import { STATIC_AGENTS } from '@/stitch/constants/product';
import { useApp } from '@/stitch/context/AppContext';
import { ApiError, fetchAgents, triggerAgentRun } from '@/stitch/services/api';
import { AgentRuntimeItem } from '@/stitch/types';
import { StatusIndicator } from '@/stitch/components/StatusIndicator';
import { ServerUnreachable } from '@/stitch/components/ServerUnreachable';

export function AgentsPage() {
  const { projects } = useApp();
  const [runtimeMap, setRuntimeMap] = useState<Record<string, AgentRuntimeItem>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [runningId, setRunningId] = useState<string | null>(null);
  const [runError, setRunError] = useState<string | null>(null);

  const loadAgents = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const items = await fetchAgents();
      const map: Record<string, AgentRuntimeItem> = {};
      for (const item of items) {
        map[item.id] = item;
      }
      setRuntimeMap(map);
    } catch (err) {
      setRuntimeMap({});
      setError(err instanceof Error ? err.message : "Can't reach server");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAgents();
  }, [loadAgents]);

  const handleRunAgent = async (id: string) => {
    setRunningId(id);
    setRunError(null);
    try {
      const updated = await triggerAgentRun(id, projects[0]?.id);
      if (updated) {
        setRuntimeMap((prev) => ({ ...prev, [id]: updated }));
      }
    } catch (err) {
      if (err instanceof ApiError && err.kind === 'unreachable') {
        setRunError("Can't reach server");
      } else if (err instanceof Error) {
        setRunError(err.message);
      } else {
        setRunError("Can't reach server");
      }
    } finally {
      setRunningId(null);
    }
  };

  return (
    <>
      <div className="flex flex-col gap-xs">
        <h1 className="font-title text-title-lg text-on-surface">Agents</h1>
        <p className="font-body text-body-md text-on-surface-muted">
          Automated scanners and verification workers configured for your workspace.
        </p>
      </div>

      {error && (
        <ServerUnreachable
          message={error}
          onRetry={() => {
            void loadAgents();
          }}
          retrying={loading}
        />
      )}

      {runError && (
        <ServerUnreachable
          message={runError}
          onRetry={() => {
            setRunError(null);
            void loadAgents();
          }}
        />
      )}

      <section className="flex flex-col gap-sm">
        <div className="flex items-center justify-between">
          <h2 className="font-title text-title-md text-on-surface">Configured agents</h2>
        </div>

        <div className="border border-border rounded bg-surface overflow-x-auto">
          <table className="w-full text-left border-collapse min-w-[680px]">
            <thead>
              <tr className="h-10 border-b border-border bg-canvas font-label text-label-sm text-on-surface-muted">
                <th className="px-md font-medium">Agent</th>
                <th className="px-md font-medium">Description</th>
                <th className="px-md font-medium text-right">Runs</th>
                <th className="px-md font-medium">Status</th>
                <th className="px-md font-medium text-right">Last run</th>
                <th className="px-md font-medium text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border font-body text-body-sm">
              {(Object.keys(runtimeMap).length > 0
                ? Object.values(runtimeMap).map((rt) => ({
                    id: rt.id,
                    name: rt.name ?? rt.id,
                    description: rt.description ?? (rt.scope ? `Module: ${rt.scope}` : 'Registered LangGraph agent'),
                  }))
                : STATIC_AGENTS
              ).map((agent) => {
                const runtime = runtimeMap[agent.id];
                const isRunning = runningId === agent.id;
                return (
                  <tr
                    key={agent.id}
                    className="h-12 hover:bg-surface-elevated transition-colors duration-state-change ease-state-change"
                  >
                    <td className="px-md font-label text-label-sm text-on-surface whitespace-nowrap">
                      {agent.name}
                    </td>
                    <td className="px-md text-on-surface-muted">
                      {agent.description}
                    </td>
                    <td className="px-md font-mono text-mono-sm text-on-surface tabular-nums text-right whitespace-nowrap">
                      {loading ? '…' : typeof runtime?.runs === 'number' ? runtime.runs : '—'}
                    </td>
                    <td className="px-md whitespace-nowrap">
                      {loading ? (
                        <StatusIndicator label="Checking" />
                      ) : runtime?.status ? (
                        <StatusIndicator label={runtime.status} />
                      ) : (
                        '—'
                      )}
                    </td>
                    <td className="px-md text-on-surface-muted tabular-nums text-right whitespace-nowrap">
                      {loading ? '…' : runtime?.lastRun ?? '—'}
                    </td>
                    <td className="px-md text-right whitespace-nowrap">
                      <button
                        type="button"
                        disabled={isRunning}
                        onClick={() => {
                          void handleRunAgent(agent.id);
                        }}
                        className="h-7 px-sm rounded bg-surface border border-border-strong font-label text-label-sm text-on-surface hover:bg-surface-elevated disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text"
                      >
                        {isRunning ? 'Running...' : 'Run'}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
