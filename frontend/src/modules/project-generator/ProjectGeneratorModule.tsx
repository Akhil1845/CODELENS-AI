import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { codelensApi } from "@/services/api";

export function ProjectGeneratorModule() {
  const [name, setName] = useState("");
  const [spec, setSpec] = useState("");

  const mutation = useMutation({
    mutationFn: async () => {
      const created = await codelensApi.importProject({
        name: name.trim(),
        source_type: "natural_language",
        description: spec.trim(),
        auto_index: true,
      });
      const agentRun = await codelensApi.runAgents({
        project_id: created.project.id,
        instruction: spec.trim(),
        agents: ["project_generation"],
      });
      return { created, agentRun };
    },
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !spec.trim()) return;
    mutation.mutate();
  };

  return (
    <div className="space-y-6 max-w-3xl">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Natural-Language Project Generator</h1>
        <p className="text-sm text-slate-400 mt-1">
          Initializes a project specification workspace and invokes the Project Generation agent via
          configured local Ollama or cloud LLM adapters.
        </p>
      </div>

      <form
        onSubmit={handleSubmit}
        className="rounded-xl border border-slate-800 bg-surface-900 p-5 space-y-4"
      >
        <input
          type="text"
          required
          placeholder="New Project Name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="w-full rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-slate-100"
        />
        <textarea
          rows={4}
          required
          placeholder="Describe the architecture, endpoints, and stack to design..."
          value={spec}
          onChange={(e) => setSpec(e.target.value)}
          className="w-full rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-slate-100"
        />
        <button
          type="submit"
          disabled={mutation.isPending}
          className="rounded-lg bg-brand-500 hover:bg-brand-600 px-4 py-2 text-sm font-semibold text-slate-950"
        >
          {mutation.isPending ? "Generating..." : "Create Spec & Generate Blueprint"}
        </button>
      </form>

      {mutation.data && (
        <div className="rounded-xl border border-slate-800 bg-surface-900 p-5 space-y-2 text-xs">
          <div className="font-semibold text-slate-200">
            Status: {mutation.data.agentRun.status.toUpperCase()}
          </div>
          <p className="text-slate-300">{mutation.data.agentRun.summary}</p>
          {mutation.data.agentRun.errors.length > 0 && (
            <p className="text-amber-300">{mutation.data.agentRun.errors.join("; ")}</p>
          )}
        </div>
      )}
    </div>
  );
}
