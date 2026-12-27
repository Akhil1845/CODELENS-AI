import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { codelensApi } from "@/services/api";

export function DeploymentPanel({ projectId }: { projectId: string }) {
  const [provider, setProvider] = useState("docker");
  const [environment, setEnvironment] = useState("staging");
  const [browserUrl, setBrowserUrl] = useState("");
  const [logText, setLogText] = useState("");
  const [rollbackRevision, setRollbackRevision] = useState("HEAD~1");

  const prepareMutation = useMutation({
    mutationFn: () =>
      codelensApi.prepareDeployment({ project_id: projectId, provider, environment }),
  });

  const detectMutation = useMutation({
    mutationFn: () => codelensApi.detectDeploymentApp(projectId),
  });

  const dockerMutation = useMutation({
    mutationFn: () => codelensApi.generateDockerConfigs(projectId),
  });

  const iacMutation = useMutation({
    mutationFn: () =>
      codelensApi.generateProviderConfig({ project_id: projectId, provider, environment }),
  });

  const validateMutation = useMutation({
    mutationFn: () =>
      codelensApi.validateDeploymentPreflight({ project_id: projectId, environment }),
  });

  const historyMutation = useMutation({
    mutationFn: () => codelensApi.getDeploymentHistory(projectId),
  });

  const rollbackMutation = useMutation({
    mutationFn: () =>
      codelensApi.prepareRollback({
        project_id: projectId,
        target_revision: rollbackRevision || "HEAD~1",
        environment,
      }),
  });

  const browserMutation = useMutation({
    mutationFn: () =>
      codelensApi.runBrowserTest({ project_id: projectId, target_url: browserUrl.trim() }),
  });

  const workflowsMutation = useMutation({
    mutationFn: () => codelensApi.inspectWorkflows(projectId),
  });

  const logsMutation = useMutation({
    mutationFn: () =>
      codelensApi.analyzeCiLogs({ project_id: projectId, log_text: logText }),
  });

  const activeResult =
    prepareMutation.data ??
    detectMutation.data ??
    dockerMutation.data ??
    iacMutation.data ??
    validateMutation.data ??
    historyMutation.data ??
    rollbackMutation.data;

  return (
    <div className="space-y-5">
      <div>
        <h3 className="font-title text-title-md text-on-surface">
          Deployment Center, IaC, CI/CD &amp; Browser Testing
        </h3>
        <p className="font-body text-body-sm text-on-surface-muted">
          Detect runtime requirements, generate Docker/provider configs, validate preflight checks, run Playwright tests, and analyze CI logs.
        </p>
      </div>

      {/* Controls */}
      <div className="flex flex-wrap items-center gap-2">
        <select
          value={provider}
          onChange={(e) => setProvider(e.target.value)}
          aria-label="Deployment provider"
          className="h-8 px-2 rounded border border-border bg-surface font-body text-body-sm text-on-surface"
        >
          <option value="docker">Docker Compose</option>
          <option value="vercel">Vercel</option>
          <option value="netlify">Netlify</option>
          <option value="render">Render</option>
          <option value="railway">Railway</option>
          <option value="fly">Fly.io</option>
        </select>

        <select
          value={environment}
          onChange={(e) => setEnvironment(e.target.value)}
          aria-label="Target environment"
          className="h-8 px-2 rounded border border-border bg-surface font-body text-body-sm text-on-surface"
        >
          <option value="staging">Staging</option>
          <option value="production">Production (Approval Required)</option>
        </select>

        <button
          type="button"
          onClick={() => detectMutation.mutate()}
          disabled={detectMutation.isPending}
          className="h-8 px-3 rounded border border-border-strong bg-surface hover:bg-surface-elevated disabled:opacity-50 font-label text-label-sm text-on-surface"
        >
          Detect Stack
        </button>

        <button
          type="button"
          onClick={() => dockerMutation.mutate()}
          disabled={dockerMutation.isPending}
          className="h-8 px-3 rounded border border-border-strong bg-surface hover:bg-surface-elevated disabled:opacity-50 font-label text-label-sm text-on-surface"
        >
          Generate Docker
        </button>

        <button
          type="button"
          onClick={() => iacMutation.mutate()}
          disabled={iacMutation.isPending}
          className="h-8 px-3 rounded border border-border-strong bg-surface hover:bg-surface-elevated disabled:opacity-50 font-label text-label-sm text-on-surface"
        >
          Generate Provider Config
        </button>

        <button
          type="button"
          onClick={() => validateMutation.mutate()}
          disabled={validateMutation.isPending}
          className="h-8 px-3 rounded border border-border-strong bg-surface hover:bg-surface-elevated disabled:opacity-50 font-label text-label-sm text-on-surface"
        >
          Preflight Check
        </button>

        <button
          type="button"
          onClick={() => historyMutation.mutate()}
          disabled={historyMutation.isPending}
          className="h-8 px-3 rounded border border-border-strong bg-surface hover:bg-surface-elevated disabled:opacity-50 font-label text-label-sm text-on-surface"
        >
          History
        </button>

        <button
          type="button"
          onClick={() => prepareMutation.mutate()}
          disabled={prepareMutation.isPending}
          className="h-8 px-3 rounded bg-accent hover:bg-accent-hover disabled:opacity-50 font-label text-label-sm text-on-accent"
        >
          {prepareMutation.isPending ? "Preparing..." : "Prepare Deployment Plan"}
        </button>
      </div>

      {activeResult && (
        <pre className="rounded border border-border bg-code p-3 font-mono text-xs text-on-surface overflow-x-auto max-h-72">
          {JSON.stringify(activeResult, null, 2)}
        </pre>
      )}

      {/* Rollback + Browser Automation + CI/CD */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="space-y-2 rounded border border-border bg-canvas p-3">
          <div className="font-label text-label-sm text-on-surface">
            Playwright Browser Test &amp; Rollback
          </div>
          <div className="flex gap-2">
            <input
              type="url"
              placeholder="https://your-deployed-app.example.com"
              value={browserUrl}
              onChange={(e) => setBrowserUrl(e.target.value)}
              className="flex-1 h-8 px-2 rounded border border-border bg-surface font-mono text-xs text-on-surface"
            />
            <button
              type="button"
              onClick={() => browserMutation.mutate()}
              disabled={browserMutation.isPending || !browserUrl.trim()}
              className="h-8 px-3 rounded bg-accent hover:bg-accent-hover disabled:opacity-50 font-label text-label-sm text-on-accent whitespace-nowrap"
            >
              {browserMutation.isPending ? "Running..." : "Run Browser Test"}
            </button>
          </div>
          <div className="flex gap-2 pt-1">
            <input
              type="text"
              placeholder="Target revision (e.g. HEAD~1)"
              value={rollbackRevision}
              onChange={(e) => setRollbackRevision(e.target.value)}
              className="flex-1 h-8 px-2 rounded border border-border bg-surface font-mono text-xs text-on-surface"
            />
            <button
              type="button"
              onClick={() => rollbackMutation.mutate()}
              disabled={rollbackMutation.isPending}
              className="h-8 px-3 rounded border border-border-strong bg-surface hover:bg-surface-elevated disabled:opacity-50 font-label text-label-sm text-on-surface whitespace-nowrap"
            >
              Prepare Rollback
            </button>
          </div>
          {browserMutation.data && (
            <pre className="rounded border border-border bg-code p-2 font-mono text-xs text-on-surface overflow-x-auto max-h-48">
              {JSON.stringify(browserMutation.data, null, 2)}
            </pre>
          )}
        </div>

        <div className="space-y-2 rounded border border-border bg-canvas p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="font-label text-label-sm text-on-surface">
              CI/CD Workflows &amp; Log Analyzer
            </span>
            <button
              type="button"
              onClick={() => workflowsMutation.mutate()}
              disabled={workflowsMutation.isPending}
              className="h-7 px-2 rounded border border-border-strong bg-surface hover:bg-surface-elevated font-label text-label-sm text-on-surface"
            >
              Inspect Workflows
            </button>
          </div>
          <textarea
            rows={3}
            placeholder="Paste CI build or deployment logs to diagnose failures..."
            value={logText}
            onChange={(e) => setLogText(e.target.value)}
            className="w-full rounded border border-border bg-code p-2 font-mono text-xs text-on-surface"
          />
          <button
            type="button"
            onClick={() => logsMutation.mutate()}
            disabled={logsMutation.isPending || !logText.trim()}
            className="h-8 px-3 rounded border border-border-strong bg-surface hover:bg-surface-elevated disabled:opacity-50 font-label text-label-sm text-on-surface"
          >
            {logsMutation.isPending ? "Analyzing..." : "Analyze CI Logs"}
          </button>
          {(logsMutation.data || workflowsMutation.data) && (
            <pre className="rounded border border-border bg-code p-2 font-mono text-xs text-on-surface overflow-x-auto max-h-48">
              {JSON.stringify(logsMutation.data ?? workflowsMutation.data, null, 2)}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
}
