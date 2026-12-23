import { useQuery } from "@tanstack/react-query";
import { codelensApi } from "@/services/api";

export function SettingsModule() {
  const { data: models, isLoading } = useQuery({
    queryKey: ["model-providers"],
    queryFn: codelensApi.listModelProviders,
  });

  return (
    <div className="space-y-6 max-w-3xl">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Platform &amp; Model Settings</h1>
        <p className="text-sm text-slate-400 mt-1">
          Inspect backend-configured LLM providers (Ollama local &amp; optional cloud keys).
          Credentials remain strictly on the backend.
        </p>
      </div>

      <div className="rounded-xl border border-slate-800 bg-surface-900 p-5">
        {isLoading ? (
          <p className="text-sm text-slate-400">Inspecting model router availability...</p>
        ) : (
          <pre className="text-xs text-slate-300 overflow-x-auto">
            {JSON.stringify(models, null, 2)}
          </pre>
        )}
      </div>
    </div>
  );
}
