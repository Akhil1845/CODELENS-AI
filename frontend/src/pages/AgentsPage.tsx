import { useCallback, useEffect, useState } from 'react';
import { STATIC_AGENTS } from '@/stitch/constants/product';
import { useApp } from '@/stitch/context/AppContext';
import {
  ApiError,
  fetchAgents,
  registerCustomAgent,
  triggerAgentRun,
  triggerAllAgentsRun,
} from '@/stitch/services/api';
import { AgentRuntimeItem } from '@/stitch/types';
import { StatusIndicator } from '@/stitch/components/StatusIndicator';
import { ServerUnreachable } from '@/stitch/components/ServerUnreachable';

export function AgentsPage() {
  const { projects } = useApp();
  const [runtimeMap, setRuntimeMap] = useState<Record<string, AgentRuntimeItem>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [runningId, setRunningId] = useState<string | null>(null);
  const [runningAll, setRunningAll] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [showAddForm, setShowAddForm] = useState(false);
  const [newAgentName, setNewAgentName] = useState('');
  const [newAgentDesc, setNewAgentDesc] = useState('');
  const [newAgentCaps, setNewAgentCaps] = useState('');
  const [selectedTools, setSelectedTools] = useState<string[]>(['read_file', 'code_analyzer']);
  const [workflowOrder, setWorkflowOrder] = useState('understand -> analyze -> propose_diff');
  const [addingAgent, setAddingAgent] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const activeProjectId = selectedProjectId || projects[0]?.id;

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
    setNotice(null);
    try {
      const updated = await triggerAgentRun(id, activeProjectId);
      if (updated) {
        setRuntimeMap((prev) => ({
          ...prev,
          [id]: { ...prev[id], ...updated, runs: (prev[id]?.runs ?? 0) + 1 },
        }));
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

  const allAgents =
    Object.keys(runtimeMap).length > 0
      ? Object.values(runtimeMap).map((rt) => ({
          id: rt.id,
          name: rt.name ?? rt.id,
          description:
            rt.description ?? (rt.scope ? `Module: ${rt.scope}` : 'Registered LangGraph agent'),
        }))
      : STATIC_AGENTS;

  const trimmedQuery = searchQuery.trim().toLowerCase();
  const filteredAgents = trimmedQuery
    ? allAgents.filter(
        (a) =>
          a.name.toLowerCase().includes(trimmedQuery) ||
          a.id.toLowerCase().includes(trimmedQuery) ||
          a.description.toLowerCase().includes(trimmedQuery)
      )
    : allAgents;

  const handleRunAll = async () => {
    if (filteredAgents.length === 0) return;
    setRunningAll(true);
    setRunError(null);
    setNotice(null);
    try {
      const updates = await triggerAllAgentsRun(
        filteredAgents.map((a) => a.id),
        activeProjectId
      );
      setRuntimeMap((prev) => {
        const next = { ...prev };
        for (const [id, item] of Object.entries(updates)) {
          next[id] = { ...prev[id], ...item, runs: (prev[id]?.runs ?? 0) + 1 };
        }
        return next;
      });
      setNotice(`Executed ${filteredAgents.length} agent(s) on the selected project.`);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Can't reach server");
    } finally {
      setRunningAll(false);
    }
  };

  const handleAddAgent = async (e: React.FormEvent) => {
    e.preventDefault();
    setAddingAgent(true);
    setRunError(null);
    setNotice(null);
    try {
      const created = await registerCustomAgent({
        name: newAgentName.trim(),
        description: newAgentDesc.trim(),
        capabilities: newAgentCaps
          .split(',')
          .map((c) => c.trim())
          .filter(Boolean),
      });
      setRuntimeMap((prev) => ({ ...prev, [created.id]: created }));
      setNewAgentName('');
      setNewAgentDesc('');
      setNewAgentCaps('');
      setShowAddForm(false);
      setNotice(`Added agent "${created.name}" (${created.id}) to registry.`);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : 'Failed to register agent');
    } finally {
      setAddingAgent(false);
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
        <div className="flex flex-wrap items-center justify-between gap-sm">
          <h2 className="font-title text-title-md text-on-surface">
            Configured agents ({filteredAgents.length})
          </h2>
          <div className="flex flex-wrap items-center gap-xs">
            <input
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search agents (e.g. security, docs, custom)..."
              className="h-8 w-64 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface"
            />
            {projects.length > 0 && (
              <select
                aria-label="Target project"
                value={activeProjectId ?? ''}
                onChange={(e) => setSelectedProjectId(e.target.value)}
                className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface"
              >
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            )}
            <button
              type="button"
              onClick={() => {
                if (!showAddForm && searchQuery.trim()) {
                  setNewAgentName(searchQuery.trim());
                }
                setShowAddForm((v) => !v);
              }}
              className="h-8 px-sm rounded border border-border-strong bg-surface hover:bg-surface-elevated font-label text-label-sm text-on-surface"
            >
              {showAddForm ? 'Close' : '+ Add Agent'}
            </button>
            <button
              type="button"
              disabled={loading || runningAll || filteredAgents.length === 0}
              onClick={() => {
                void handleRunAll();
              }}
              className="h-8 px-md rounded bg-accent text-on-accent hover:bg-accent-hover disabled:opacity-50 font-label text-label-sm"
            >
              {runningAll ? 'Running All...' : `Run All (${filteredAgents.length})`}
            </button>
          </div>
        </div>

        {notice && (
          <div className="rounded border border-status-success-border bg-status-success-bg px-md py-sm font-body text-body-sm text-status-success-text">
            {notice}
          </div>
        )}

        {showAddForm && (
          <form
            onSubmit={(e) => {
              void handleAddAgent(e);
            }}
            className="border border-border rounded bg-surface p-md flex flex-col gap-sm"
          >
            <div className="flex items-center justify-between">
              <div className="font-title text-title-sm text-on-surface">
                Visual Custom Agent &amp; Tool-Binding Builder
              </div>
              <span className="font-mono text-mono-sm text-on-surface-muted">
                Tools: {selectedTools.length} selected
              </span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-sm">
              <input
                type="text"
                required
                minLength={2}
                placeholder="Agent name (e.g. Performance Profiler)"
                value={newAgentName}
                onChange={(e) => setNewAgentName(e.target.value)}
                className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface"
              />
              <input
                type="text"
                required
                minLength={5}
                placeholder="Description of what this agent checks..."
                value={newAgentDesc}
                onChange={(e) => setNewAgentDesc(e.target.value)}
                className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface"
              />
              <input
                type="text"
                placeholder="Extra capabilities (comma-separated)"
                value={newAgentCaps}
                onChange={(e) => setNewAgentCaps(e.target.value)}
                className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface"
              />
            </div>
            <div className="flex flex-wrap items-center gap-sm text-xs">
              <span className="text-on-surface-muted font-medium">Attach Tools:</span>
              {['read_file', 'code_analyzer', 'security_scan', 'rag_retrieve', 'mcp_tool'].map(
                (toolId) => {
                  const active = selectedTools.includes(toolId);
                  return (
                    <button
                      key={toolId}
                      type="button"
                      onClick={() => {
                        const next = active
                          ? selectedTools.filter((t) => t !== toolId)
                          : [...selectedTools, toolId];
                        setSelectedTools(next);
                        setNewAgentCaps(next.join(', '));
                      }}
                      className={`h-7 px-2.5 rounded border font-mono ${
                        active
                          ? 'border-accent bg-accent text-on-accent'
                          : 'border-border bg-canvas text-on-surface'
                      }`}
                    >
                      {toolId}
                    </button>
                  );
                }
              )}
            </div>
            <div className="flex flex-wrap items-center gap-sm">
              <span className="text-xs text-on-surface-muted font-medium">Workflow Stages:</span>
              <input
                type="text"
                value={workflowOrder}
                onChange={(e) => setWorkflowOrder(e.target.value)}
                className="h-7 px-sm rounded bg-canvas border border-border font-mono text-mono-sm text-on-surface flex-1"
              />
            </div>
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={addingAgent || newAgentName.trim().length < 2 || newAgentDesc.trim().length < 5}
                className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-sm disabled:opacity-50"
              >
                {addingAgent ? 'Adding...' : 'Add Agent to Workspace'}
              </button>
            </div>
          </form>
        )}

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
              {filteredAgents.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-md py-lg text-center text-on-surface-muted">
                    No agent matched &ldquo;{searchQuery}&rdquo;.{' '}
                    <button
                      type="button"
                      onClick={() => {
                        setNewAgentName(searchQuery.trim());
                        setShowAddForm(true);
                      }}
                      className="text-accent-text underline font-medium"
                    >
                      Add &ldquo;{searchQuery.trim()}&rdquo; as a custom agent
                    </button>
                  </td>
                </tr>
              ) : (
                filteredAgents.map((agent) => {
                  const runtime = runtimeMap[agent.id];
                  const isRunning = runningId === agent.id || runningAll;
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
                        disabled={isRunning || loading}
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
              })
              )}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
