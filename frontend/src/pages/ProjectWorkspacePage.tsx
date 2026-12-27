import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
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
import { enqueueProjectIndex, fetchBackgroundJob } from "@/stitch/services/api";
import { BackgroundJobItem } from "@/stitch/types";

export function ProjectWorkspacePage() {
  const { projectId } = useParams<{ projectId: string }>();
  const { data: project, isLoading, isError } = useProject(projectId);
  const { data: projectFiles = [], isLoading: filesLoading } = useQuery({
    queryKey: ["project-files", projectId],
    queryFn: () => codelensApi.listProjectFiles(projectId!),
    enabled: Boolean(projectId),
  });
  const [activeJob, setActiveJob] = useState<BackgroundJobItem | null>(null);
  const [jobError, setJobError] = useState<string | null>(null);

  const workflowMutation = useMutation({
    mutationFn: () =>
      codelensApi.runAgents({
        project_id: projectId!,
        instruction: "Run full LangGraph multi-agent project analysis",
      }),
  });

  const indexJobMutation = useMutation({
    mutationFn: () => enqueueProjectIndex(projectId!),
    onSuccess: (job) => {
      setJobError(null);
      setActiveJob(job);
    },
    onError: (err) => {
      setJobError(err instanceof Error ? err.message : "Failed to queue index job.");
    },
  });

  useEffect(() => {
    if (!activeJob || ["completed", "failed", "cancelled"].includes(activeJob.status.toLowerCase())) {
      return;
    }
    const timer = window.setInterval(() => {
      void fetchBackgroundJob(activeJob.id)
        .then((updated) => setActiveJob(updated))
        .catch(() => {
          // Keep current state on transient poll error
        });
    }, 2500);
    return () => window.clearInterval(timer);
  }, [activeJob]);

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
        <div className="flex items-center gap-sm">
          <button
            type="button"
            onClick={() => indexJobMutation.mutate()}
            disabled={indexJobMutation.isPending}
            className="h-8 px-md rounded bg-surface border border-border-strong hover:bg-surface-elevated disabled:opacity-50 font-label text-label-md text-on-surface"
          >
            {indexJobMutation.isPending ? "Queueing..." : "Queue Re-index"}
          </button>
          <button
            onClick={() => workflowMutation.mutate()}
            disabled={workflowMutation.isPending}
            className="h-8 px-md rounded bg-accent hover:bg-accent-hover disabled:opacity-50 font-label text-label-md text-on-accent"
          >
            {workflowMutation.isPending ? "Running LangGraph..." : "Run Full Multi-Agent Workflow"}
          </button>
        </div>
      </div>

      {jobError && (
        <div className="rounded border border-border bg-canvas p-sm text-xs text-status-error-text">
          {jobError}
        </div>
      )}

      {activeJob && (
        <div className="rounded border border-border bg-surface p-sm text-xs flex items-center justify-between gap-sm">
          <span className="font-mono text-mono-sm text-on-surface">
            Job {activeJob.id} ({activeJob.jobType}):{" "}
            <strong className="text-accent-text">{activeJob.status.toUpperCase()}</strong>
          </span>
          {activeJob.errorMessage && (
            <span className="text-status-error-text truncate">{activeJob.errorMessage}</span>
          )}
        </div>
      )}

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
            { id: "files", label: `Files (${projectFiles.length})` },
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
          <Tabs.Content value="files">
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="font-title text-title-md text-on-surface">Synced Project Files</h3>
                <span className="font-mono text-mono-sm text-on-surface-muted">
                  {projectFiles.length} files
                </span>
              </div>
              {filesLoading ? (
                <p className="font-body text-body-sm text-on-surface-muted">Loading files...</p>
              ) : projectFiles.length === 0 ? (
                <p className="font-body text-body-sm text-on-surface-muted">
                  No indexed files yet. Click Queue Re-index above to index this workspace.
                </p>
              ) : (
                <div className="border border-border rounded overflow-x-auto max-h-96">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="h-9 border-b border-border bg-canvas text-on-surface-muted">
                        <th className="px-3 font-medium">Path</th>
                        <th className="px-3 font-medium">Language</th>
                        <th className="px-3 font-medium text-right">Size (bytes)</th>
                        <th className="px-3 font-medium">SHA-256</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {projectFiles.map((f) => (
                        <tr key={f.id} className="h-8 hover:bg-surface-elevated">
                          <td className="px-3 font-mono text-on-surface">{f.relative_path}</td>
                          <td className="px-3 text-on-surface-muted">{f.language ?? "—"}</td>
                          <td className="px-3 font-mono text-right text-on-surface-muted">
                            {f.size_bytes.toLocaleString()}
                          </td>
                          <td className="px-3 font-mono text-on-surface-muted">
                            {f.sha256.slice(0, 12)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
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
