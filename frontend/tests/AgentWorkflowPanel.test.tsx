import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AgentWorkflowPanel, agentStatusesFromEvents } from "@/modules/agents/AgentWorkflowPanel";
import { parseSseMessages } from "@/services/api";
import type { AgentExecutionEvent } from "@/types/api";

const base = { task_id: "t1", project_id: "p1", node: "n" };

vi.mock("@/services/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/services/api")>();
  return {
    ...actual,
    codelensApi: {
      streamAgents: vi.fn(async (_payload, onEvent: (e: AgentExecutionEvent) => void) => {
        onEvent({ ...base, event: "plan_resolved", details: { execution_plan: ["project_analysis", "code_generation"] } });
        onEvent({ ...base, event: "agent_completed", agent_id: "project_analysis", status: "completed" });
        onEvent({ ...base, event: "agent_started", agent_id: "code_generation" });
        return {
          execution_id: "e1",
          project_id: "p1",
          thread_id: "t1",
          status: "completed",
          routing_reason: "intent:bug_fix",
          execution_plan: ["project_analysis", "code_generation"],
          agent_outputs: {},
          summary: "Executed 2 agent(s).",
          errors: [],
          pending_actions: [
            { agent_id: "code_generation", action: "apply_code_patch", files: ["app.py"], requires_approval: true, applied: false },
          ],
        };
      }),
      resolveAgentApproval: vi.fn(),
    },
  };
});

describe("AgentWorkflowPanel", () => {
  it("parses SSE blocks and keeps incomplete remainder", () => {
    const { messages, rest } = parseSseMessages(
      'event: progress\ndata: {"event":"workflow_started"}\n\nevent: result\ndata: {"status":"comp'
    );
    expect(messages).toEqual([{ event: "progress", data: { event: "workflow_started" } }]);
    expect(rest).toBe('event: result\ndata: {"status":"comp');
  });

  it("derives agent statuses only from recorded events", () => {
    const { plan, statuses } = agentStatusesFromEvents([
      { ...base, event: "plan_resolved", details: { execution_plan: ["a", "b"] } },
      { ...base, event: "agent_started", agent_id: "a" },
      { ...base, event: "agent_failed", agent_id: "a", status: "failed" },
    ]);
    expect(plan).toEqual(["a", "b"]);
    expect(statuses).toEqual({ a: "failed" });
  });

  it("streams progress and shows unapplied proposals", async () => {
    render(<AgentWorkflowPanel projectId="p1" />);
    fireEvent.click(screen.getByText("Run Agents"));
    expect(await screen.findByText("Workflow status: COMPLETED")).toBeInTheDocument();
    expect(screen.getByText("Progress: 1/2 agents")).toBeInTheDocument();
    expect(screen.getByText("(intent:bug_fix)")).toBeInTheDocument();
    expect(screen.getByText(/not applied, approval/)).toBeInTheDocument();
  });
});
