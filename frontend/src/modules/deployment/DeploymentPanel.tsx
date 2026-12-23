import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { codelensApi } from "@/services/api";

export function DeploymentPanel({ projectId }: { projectId: string }) {
  const [provider, setProvider] = useState("docker");
  const [environment, setEnvironment] = useState("staging");

  const mutation = useMutation({
    mutationFn: () =>
      codelensApi.prepareDeployment({ project_id: projectId, provider, environment }),
  });

  return (
    <div className="space-y-4">
      <div>
        <h3 className="text-base font-semibold">Deployment Preparation (Approval-Gated)</h3>
        <p className="text-xs text-slate-400">
          Prepares deployment plans for review; never pushes to production automatically.
        </p>
      </div>

      <div className="flex flex-wrap gap-3">
        <select
          value={provider}
          onChange={(e) => setProvider(e.target.value)}
          className="rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-xs"
        >
          <option value="docker">Docker Compose</option>
          <option value="vercel">Vercel</option>
          <option value="render">Render</option>
        </select>

        <select
          value={environment}
          onChange={(e) => setEnvironment(e.target.value)}
          className="rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-xs"
        >
          <option value="staging">Staging</option>
          <option value="production">Production (Approval Required)</option>
        </select>

        <button
          onClick={() => mutation.mutate()}
          disabled={mutation.isPending}
          className="rounded-lg bg-brand-500 px-3 py-2 text-xs font-semibold text-slate-950"
        >
          {mutation.isPending ? "Preparing..." : "Prepare Deployment Plan"}
        </button>
      </div>

      {mutation.data && (
        <pre className="rounded-lg border border-slate-800 bg-surface-950 p-3 text-xs text-slate-300 overflow-x-auto">
          {JSON.stringify(mutation.data, null, 2)}
        </pre>
      )}
    </div>
  );
}
