import { useMutation } from "@tanstack/react-query";
import * as Tabs from "@radix-ui/react-tabs";
import { useParams } from "react-router-dom";
import { useProject } from "@/hooks/useCodeLensQueries";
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

  if (isLoading) {
    return <p className="font-body text-body-md text-on-surface-muted">Loading project workspace...</p>;
  }
  if (isError || !project) {
    return (
      <p className="font-body text-body-md text-status-error-text">
        Project not found or backend unreachable.
      </p>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="font-title text-title-lg text-on-surface">{project.name}</h1>
          <p className="font-mono text-mono-sm text-on-surface-muted mt-1">
            ID: {project.id} &bull; Source: {project.source_type} &bull; Status: {project.status}
          </p>
        </div>
        <button
          onClick={() => workflowMutation.mutate()}
          disabled={workflowMutation.isPending}
          className="h-8 px-md rounded bg-accent hover:bg-accent-hover disabled:opacity-50 font-label text-label-md text-on-accent"
        >
          {workflowMutation.isPending ? "Running LangGraph..." : "Run Full Multi-Agent Workflow"}
        </button>
      </div>

      {workflowMutation.data && (
        <div className="rounded border border-border bg-surface p-md text-xs space-y-1">
          <div className="font-label text-label-sm text-accent-text">
            LangGraph Status: {workflowMutation.data.status.toUpperCase()}
          </div>
          <p className="font-body text-body-sm text-on-surface">{workflowMutation.data.summary}</p>
        </div>
      )}

      <Tabs.Root defaultValue="intelligence" className="space-y-4">
        <Tabs.List className="flex flex-wrap gap-1 rounded border border-border bg-surface p-1.5">
          {[
            { id: "intelligence", label: "Intelligence" },
            { id: "code", label: "Code Analyzer" },
            { id: "debug", label: "Debug & Sandbox" },
            { id: "security", label: "Security QA" },
            { id: "testing", label: "Testing" },
            { id: "rag", label: "RAG Chat" },
            { id: "deploy", label: "Deployment" },
          ].map((tab) => (
            <Tabs.Trigger
              key={tab.id}
              value={tab.id}
              className="rounded px-3 py-1.5 font-label text-label-sm text-on-surface-muted hover:text-on-surface data-[state=active]:bg-accent-soft data-[state=active]:text-accent-text"
            >
              {tab.label}
            </Tabs.Trigger>
          ))}
        </Tabs.List>

        <div className="rounded border border-border bg-surface p-5">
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
        </div>
      </Tabs.Root>
    </div>
  );
}
