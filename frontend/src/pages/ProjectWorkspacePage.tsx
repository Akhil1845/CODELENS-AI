import { useMutation } from "@tanstack/react-query";
import * as Tabs from "@radix-ui/react-tabs";
import { useParams } from "react-router-dom";
import { useProject } from "@/hooks/useCodeLensQueries";
import { AgentWorkflowPanel } from "@/modules/agents/AgentWorkflowPanel";
import { CodeAnalyzerPanel } from "@/modules/code-analyzer/CodeAnalyzerPanel";
import { DebuggingPanel } from "@/modules/debugging/DebuggingPanel";
import { DeploymentPanel } from "@/modules/deployment/DeploymentPanel";
import { ProjectAnalysisPanel } from "@/modules/project-analysis/ProjectAnalysisPanel";
import { RagChatbotPanel } from "@/modules/chatbot/RagChatbotPanel";
import { SecurityPanel } from "@/modules/security/SecurityPanel";
import { TestingPanel } from "@/modules/testing/TestingPanel";
import { codelensApi } from "@/services/api";

export function ProjectWorkspacePage() {
  const { projectId } = useParams<{ projectId: string }>();
  const { data: project, isLoading, isError } = useProject(projectId);

  const workflowMutation = useMutation({
    mutationFn: () =>
      codelensApi.runAgents({
        project_id: projectId!,
        instruction: "Run full LangGraph multi-agent project analysis",
      }),
  });

  if (isLoading) return <p className="text-sm text-slate-400">Loading project workspace...</p>;
  if (isError || !project) {
    return <p className="text-sm text-rose-400">Project not found or backend unreachable.</p>;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{project.name}</h1>
          <p className="text-xs text-slate-400 font-mono mt-1">
            ID: {project.id} &bull; Source: {project.source_type} &bull; Status: {project.status}
          </p>
        </div>
        <button
          onClick={() => workflowMutation.mutate()}
          disabled={workflowMutation.isPending}
          className="rounded-lg bg-brand-500 hover:bg-brand-600 disabled:opacity-50 px-4 py-2 text-xs font-semibold text-slate-950"
        >
          {workflowMutation.isPending ? "Running LangGraph..." : "Run Full Multi-Agent Workflow"}
        </button>
      </div>

      {workflowMutation.data && (
        <div className="rounded-xl border border-brand-500/30 bg-surface-900 p-4 text-xs space-y-1">
          <div className="font-semibold text-brand-400">
            LangGraph Status: {workflowMutation.data.status.toUpperCase()}
          </div>
          <p className="text-slate-300">{workflowMutation.data.summary}</p>
        </div>
      )}

      <Tabs.Root defaultValue="intelligence" className="space-y-4">
        <Tabs.List className="flex flex-wrap gap-1 rounded-xl border border-slate-800 bg-surface-900 p-1.5">
          {[
            { id: "intelligence", label: "Intelligence" },
            { id: "code", label: "Code Analyzer" },
            { id: "debug", label: "Debug & Sandbox" },
            { id: "security", label: "Security QA" },
            { id: "testing", label: "Testing" },
            { id: "rag", label: "RAG Chat" },
            { id: "deploy", label: "Deployment" },
            { id: "agents", label: "AI Agents" },
          ].map((tab) => (
            <Tabs.Trigger
              key={tab.id}
              value={tab.id}
              className="rounded-lg px-3 py-1.5 text-xs font-medium text-slate-300 data-[state=active]:bg-brand-500/20 data-[state=active]:text-brand-400"
            >
              {tab.label}
            </Tabs.Trigger>
          ))}
        </Tabs.List>

        <div className="rounded-xl border border-slate-800 bg-surface-900 p-5">
          <Tabs.Content value="intelligence">
            <ProjectAnalysisPanel projectId={project.id} />
          </Tabs.Content>
          <Tabs.Content value="code">
            <CodeAnalyzerPanel projectId={project.id} />
          </Tabs.Content>
          <Tabs.Content value="debug">
            <DebuggingPanel projectId={project.id} />
          </Tabs.Content>
          <Tabs.Content value="security">
            <SecurityPanel projectId={project.id} />
          </Tabs.Content>
          <Tabs.Content value="testing">
            <TestingPanel projectId={project.id} />
          </Tabs.Content>
          <Tabs.Content value="rag">
            <RagChatbotPanel projectId={project.id} />
          </Tabs.Content>
          <Tabs.Content value="deploy">
            <DeploymentPanel projectId={project.id} />
          </Tabs.Content>
          <Tabs.Content value="agents">
            <AgentWorkflowPanel projectId={project.id} />
          </Tabs.Content>
        </div>
      </Tabs.Root>
    </div>
  );
}
