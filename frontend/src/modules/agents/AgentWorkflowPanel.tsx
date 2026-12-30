import { useState } from "react";
import { codelensApi } from "@/services/api";
import type { AgentExecutionEvent, AgentRunResponse } from "@/types/api";

const WORKFLOWS = [
  "full_analysis",
  "project_analysis",
  "architecture_review",
  "code_review",
  "debugging",
  "security_audit",
  "testing",
  "rag_assistant",
  "documentation",
  "project_generation",
  "deployment_readiness",
  "code_generation",
  "bug_fix",
];

const FINISHED_EVENTS = new Set(["agent_completed", "agent_failed", "agent_timed_out", "agent_blocked"]);

export function agentStatusesFromEvents(events: AgentExecutionEvent[]): {
  plan: string[];
  statuses: Record<string, string>;
} {
  let plan: string[] = [];
  const statuses: Record<string, string> = {};
  for (const e of events) {
    if (e.event === "plan_resolved" && Array.isArray(e.details?.execution_plan)) {
      plan = e.details.execution_plan as string[];
    }
    if (!e.agent_id) continue;
    if (e.event === "agent_started") statuses[e.agent_id] = "running";
    else if (e.event === "agent_retry_scheduled") statuses[e.agent_id] = "retrying";
    else if (FINISHED_EVENTS.has(e.event)) statuses[e.agent_id] = e.status ?? e.event;
  }
  return { plan, statuses };
}

export function AgentWorkflowPanel({ projectId }: { projectId: string }) {
  const [instruction, setInstruction] = useState("Find bugs in my project and fix them");
  const [mode, setMode] = useState<string>("auto");
  const [events, setEvents] = useState<AgentExecutionEvent[]>([]);
  const [result, setResult] = useState<AgentRunResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [obsExecutions, setObsExecutions] = useState<
    Array<{
      id: string;
      workflow_name: string;
      status: string;
      instruction: string;
      token_source: string;
      tokens_used: number | null;
      duration_ms: number | null;
    }>
  >([]);
  const [mcpServers, setMcpServers] = useState<
    Array<{
      id: string;
      name: string;
      transport: string;
      endpoint_or_command: string;
      requires_approval: boolean;
      approved: boolean;
      last_health_status?: string | null;
    }>
  >([]);
  const [evaluations, setEvaluations] = useState<
    Array<{
      id: string;
      dataset_name: string;
      model_name: string;
      total_cases: number;
      passed_cases: number;
      accuracy_score: number;
      avg_latency_ms: number;
    }>
  >([]);
  const [mcpName, setMcpName] = useState("");
  const [mcpEndpoint, setMcpEndpoint] = useState("");

  async function loadObservabilityAndMcp() {
    setError(null);
    try {
      const [obs, servers, evals] = await Promise.all([
        codelensApi.getAgentObservability(projectId),
        codelensApi.listMcpServers(),
        codelensApi.listProjectEvaluations(projectId),
      ]);
      setObsExecutions(obs.executions);
      setMcpServers(servers);
      setEvaluations(evals);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  const { plan, statuses } = agentStatusesFromEvents(events);
  const finished = plan.filter((aid) => statuses[aid] && !["running", "retrying"].includes(statuses[aid]));
  const percent = plan.length ? Math.round((100 * finished.length) / plan.length) : 0;

  async function run() {
    setRunning(true);
    setEvents([]);
    setResult(null);
    setError(null);
    try {
      const response = await codelensApi.streamAgents(
        {
          project_id: projectId,
          instruction,
          ...(mode === "auto" ? { auto_route: true } : { workflow_name: mode }),
        },
        (event) => setEvents((prev) => [...prev, event])
      );
      setResult(response);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(false);
    }
  }

  async function decide(approved: boolean) {
    if (!result?.thread_id) return;
    setRunning(true);
    setError(null);
    try {
      setResult(await codelensApi.resolveAgentApproval(result.thread_id, { approved }));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="space-y-4 text-xs">
      <div className="space-y-2">
        <label className="block text-on-surface font-medium" htmlFor="agent-instruction">
          Request
        </label>
        <textarea
          id="agent-instruction"
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
          rows={2}
          className="w-full rounded-lg border border-border-strong bg-surface p-2 text-on-surface focus:outline-none focus:ring-2 focus:ring-accent"
        />
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Workflow"
            value={mode}
            onChange={(e) => setMode(e.target.value)}
            className="rounded-lg border border-border-strong bg-surface px-2 py-1.5 text-on-surface"
          >
            <option value="auto">Auto-route from request</option>
            {WORKFLOWS.map((wf) => (
              <option key={wf} value={wf}>
                {wf}
              </option>
            ))}
          </select>
          <button
            onClick={run}
            disabled={running || !instruction.trim()}
            className="rounded-lg bg-accent hover:bg-accent-hover disabled:opacity-50 px-4 py-1.5 font-semibold text-on-accent"
          >
            {running ? "Running..." : "Run Agents"}
          </button>
          <button
            type="button"
            onClick={() => void loadObservabilityAndMcp()}
            className="rounded-lg border border-border-strong bg-surface hover:bg-surface-elevated px-3 py-1.5 font-medium text-on-surface"
          >
            Observability &amp; MCP
          </button>
        </div>
      </div>

      {error && (
        <p className="rounded border border-status-danger-border bg-status-danger-bg px-3 py-2 text-status-danger-text">
          {error}
        </p>
      )}

      {plan.length > 0 && (
        <div className="space-y-2">
          <div className="flex justify-between text-on-surface-muted">
            <span>
              Progress: {finished.length}/{plan.length} agents
            </span>
            <span>{percent}%</span>
          </div>
          <div className="h-2 rounded bg-surface-elevated" role="progressbar" aria-valuenow={percent}>
            <div className="h-2 rounded bg-accent" style={{ width: `${percent}%` }} />
          </div>
          <ul className="grid grid-cols-2 md:grid-cols-3 gap-1.5 font-mono">
            {plan.map((aid) => (
              <li
                key={aid}
                className="flex justify-between rounded border border-border bg-canvas px-2.5 py-1.5"
              >
                <span className="text-on-surface">{aid}</span>
                <span className="text-on-surface-muted">{statuses[aid] ?? "pending"}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {result && (
        <div className="rounded-xl border border-border-strong bg-canvas p-3.5 space-y-2">
          <div className="font-semibold text-accent-text">
            Workflow status: {result.status.toUpperCase()}
            {result.routing_reason && (
              <span className="ml-2 font-mono text-on-surface-muted">({result.routing_reason})</span>
            )}
          </div>
          <p className="text-on-surface">{result.summary}</p>
          {result.errors.length > 0 && (
            <ul className="list-disc pl-4 text-status-danger-text">
              {result.errors.slice(0, 10).map((e, i) => (
                <li key={i}>{e}</li>
              ))}
            </ul>
          )}
          {result.awaiting_approval && (
            <div className="flex items-center gap-2 rounded border border-status-warning-border bg-status-warning-bg px-3 py-2">
              <span className="text-status-warning-text">Human approval required before agents run.</span>
              <button
                onClick={() => decide(true)}
                disabled={running}
                className="rounded bg-status-success-text px-3 py-1 font-semibold text-white"
              >
                Approve
              </button>
              <button
                onClick={() => decide(false)}
                disabled={running}
                className="rounded bg-status-danger-text px-3 py-1 font-semibold text-white"
              >
                Reject
              </button>
            </div>
          )}
          {(result.pending_actions ?? []).map((action) => (
            <div
              key={action.agent_id}
              className="rounded border border-status-warning-border bg-status-warning-bg p-2.5 text-status-warning-text"
            >
              {action.agent_id} proposed {action.files.length} file change(s) — not applied, approval
              required: <span className="font-mono">{action.files.join(", ")}</span>
            </div>
          ))}
        </div>
      )}

      {(obsExecutions.length > 0 || mcpServers.length > 0 || mcpName !== "") && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 pt-2 border-t border-border">
          <div className="rounded border border-border bg-canvas p-3 space-y-2">
            <div className="font-semibold text-on-surface">
              Execution History ({obsExecutions.length})
            </div>
            {obsExecutions.length === 0 ? (
              <p className="text-on-surface-muted">No persisted executions yet.</p>
            ) : (
              <ul className="space-y-1">
                {obsExecutions.slice(0, 6).map((ex) => (
                  <li key={ex.id} className="flex justify-between gap-2 text-on-surface">
                    <span className="truncate font-mono">{ex.workflow_name}</span>
                    <span className="text-on-surface-muted">
                      {ex.status} · {ex.tokens_used ?? 0} tok ({ex.token_source})
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div className="rounded border border-border bg-canvas p-3 space-y-2">
            <div className="font-semibold text-on-surface">
              MCP Servers ({mcpServers.length})
            </div>
            <div className="flex gap-1.5">
              <input
                type="text"
                placeholder="MCP name"
                value={mcpName}
                onChange={(e) => setMcpName(e.target.value)}
                className="h-7 px-2 rounded border border-border bg-surface text-on-surface w-28"
              />
              <input
                type="text"
                placeholder="Command or URL"
                value={mcpEndpoint}
                onChange={(e) => setMcpEndpoint(e.target.value)}
                className="h-7 px-2 rounded border border-border bg-surface text-on-surface flex-1"
              />
              <button
                type="button"
                disabled={!mcpName.trim() || !mcpEndpoint.trim()}
                onClick={() => {
                  void codelensApi
                    .registerMcpServer({
                      name: mcpName.trim(),
                      transport: "stdio",
                      endpoint_or_command: mcpEndpoint.trim(),
                      requires_approval: true,
                    })
                    .then(() => {
                      setMcpName("");
                      setMcpEndpoint("");
                      return loadObservabilityAndMcp();
                    });
                }}
                className="h-7 px-2 rounded bg-accent text-on-accent disabled:opacity-50"
              >
                Register
              </button>
            </div>
            {mcpServers.map((s) => (
              <div key={s.id} className="flex flex-wrap items-center justify-between gap-2 font-mono text-on-surface-muted border-t border-border pt-1">
                <span>
                  {s.name} ({s.transport}) · {s.approved ? "approved" : "pending"}
                  {s.last_health_status ? ` · ${s.last_health_status}` : ""}
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => void codelensApi.checkMcpServerHealth(s.id).then(loadObservabilityAndMcp)}
                    className="px-1.5 py-0.5 rounded border border-border bg-surface text-on-surface hover:bg-surface-elevated"
                  >
                    Health
                  </button>
                  <button
                    type="button"
                    onClick={() => void codelensApi.deleteMcpServer(s.id).then(loadObservabilityAndMcp)}
                    className="px-1.5 py-0.5 rounded border border-border text-status-error-text hover:underline"
                  >
                    Remove
                  </button>
                </div>
              </div>
            ))}
          </div>
          <div className="lg:col-span-2 rounded border border-border bg-canvas p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-on-surface">
                AI Quality Evaluations ({evaluations.length})
              </span>
              <button
                type="button"
                onClick={() =>
                  void codelensApi
                    .runProjectEvaluation(projectId, {
                      dataset_name: "core_smoke",
                      model_name: "deterministic-analyzer",
                    })
                    .then(loadObservabilityAndMcp)
                }
                className="h-7 px-2.5 rounded bg-accent text-on-accent"
              >
                Run Benchmark
              </button>
            </div>
            {evaluations.length === 0 ? (
              <p className="text-on-surface-muted">No evaluation runs recorded yet.</p>
            ) : (
              <ul className="space-y-1 font-mono">
                {evaluations.slice(0, 5).map((ev) => (
                  <li key={ev.id} className="flex justify-between text-on-surface">
                    <span>{ev.dataset_name} ({ev.model_name})</span>
                    <span>
                      {ev.passed_cases}/{ev.total_cases} ({Math.round(ev.accuracy_score * 100)}%) · {ev.avg_latency_ms}ms
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
