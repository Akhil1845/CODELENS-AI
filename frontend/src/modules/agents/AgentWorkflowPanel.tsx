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

const FINISHED_EVENTS = new Set(["agent_completed", "agent_failed", "agent_blocked"]);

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
        <label className="block text-slate-300 font-medium" htmlFor="agent-instruction">
          Request
        </label>
        <textarea
          id="agent-instruction"
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
          rows={2}
          className="w-full rounded-lg border border-slate-700 bg-surface-800 p-2 text-slate-100"
        />
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Workflow"
            value={mode}
            onChange={(e) => setMode(e.target.value)}
            className="rounded-lg border border-slate-700 bg-surface-800 px-2 py-1.5 text-slate-100"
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
            className="rounded-lg bg-brand-500 hover:bg-brand-600 disabled:opacity-50 px-4 py-1.5 font-semibold text-slate-950"
          >
            {running ? "Running..." : "Run Agents"}
          </button>
        </div>
      </div>

      {error && <p className="text-rose-400">{error}</p>}

      {plan.length > 0 && (
        <div className="space-y-2">
          <div className="flex justify-between text-slate-400">
            <span>
              Progress: {finished.length}/{plan.length} agents
            </span>
            <span>{percent}%</span>
          </div>
          <div className="h-2 rounded bg-surface-800" role="progressbar" aria-valuenow={percent}>
            <div className="h-2 rounded bg-brand-500" style={{ width: `${percent}%` }} />
          </div>
          <ul className="grid grid-cols-2 md:grid-cols-3 gap-1 font-mono">
            {plan.map((aid) => (
              <li key={aid} className="flex justify-between rounded bg-surface-800 px-2 py-1">
                <span className="text-slate-200">{aid}</span>
                <span className="text-slate-400">{statuses[aid] ?? "pending"}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {result && (
        <div className="rounded-xl border border-brand-500/30 bg-surface-900 p-3 space-y-2">
          <div className="font-semibold text-brand-400">
            Workflow status: {result.status.toUpperCase()}
            {result.routing_reason && (
              <span className="ml-2 font-mono text-slate-400">({result.routing_reason})</span>
            )}
          </div>
          <p className="text-slate-300">{result.summary}</p>
          {result.errors.length > 0 && (
            <ul className="list-disc pl-4 text-rose-300">
              {result.errors.slice(0, 10).map((e, i) => (
                <li key={i}>{e}</li>
              ))}
            </ul>
          )}
          {result.awaiting_approval && (
            <div className="flex items-center gap-2">
              <span className="text-amber-300">Human approval required before agents run.</span>
              <button
                onClick={() => decide(true)}
                disabled={running}
                className="rounded bg-emerald-500 px-3 py-1 font-semibold text-slate-950"
              >
                Approve
              </button>
              <button
                onClick={() => decide(false)}
                disabled={running}
                className="rounded bg-rose-500 px-3 py-1 font-semibold text-slate-950"
              >
                Reject
              </button>
            </div>
          )}
          {(() => {
            const usage = result.llm_usage as
              | { total_calls?: number; total_tokens?: number; total_cost_usd?: number }
              | undefined;
            if (!usage || !usage.total_calls) return null;
            return (
              <div className="rounded border border-slate-700 p-2 font-mono text-slate-400">
                LLM usage: {usage.total_calls} call(s), {usage.total_tokens ?? 0} tokens
                {typeof usage.total_cost_usd === "number" && usage.total_cost_usd > 0
                  ? `, $${usage.total_cost_usd.toFixed(6)}`
                  : ""}
              </div>
            );
          })()}
          {(result.pending_actions ?? []).map((action) => (
            <div key={action.agent_id} className="rounded border border-amber-500/40 p-2 text-amber-200">
              {action.agent_id} proposed {action.files.length} file change(s) — not applied, approval
              required: <span className="font-mono">{action.files.join(", ")}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
