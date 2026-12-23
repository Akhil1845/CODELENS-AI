import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { FolderPlus, GitBranch, Upload } from "lucide-react";
import { codelensApi } from "@/services/api";
import { useProjects } from "@/hooks/useCodeLensQueries";
import type { ProjectSourceType } from "@/types/api";

export function ProjectsModule() {
  const queryClient = useQueryClient();
  const { data: projects = [], isLoading, isError } = useProjects();

  const [name, setName] = useState("");
  const [sourceType, setSourceType] = useState<ProjectSourceType>("github_url");
  const [sourceUri, setSourceUri] = useState("");
  const [description, setDescription] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);

  const importMutation = useMutation({
    mutationFn: codelensApi.importProject,
    onSuccess: (res) => {
      setFeedback(`Created project ${res.project.name} (${res.project.id}).`);
      setName("");
      setSourceUri("");
      setDescription("");
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
    onError: (err: Error) => {
      setFeedback(`Import failed: ${err.message}`);
    },
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    importMutation.mutate({
      name: name.trim(),
      source_type: sourceType,
      source_uri: sourceUri.trim() || undefined,
      description: description.trim() || undefined,
      auto_index: true,
    });
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Projects &amp; Ingestion</h1>
        <p className="text-sm text-slate-400 mt-1">
          Create a workspace from a GitHub URL, ZIP archive, local directory, deployed URL, or
          natural-language specification.
        </p>
      </div>

      <form
        onSubmit={handleSubmit}
        className="rounded-xl border border-slate-800 bg-surface-900 p-5 space-y-4"
      >
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
          <FolderPlus className="h-4 w-4 text-brand-400" />
          <span>Import or Create Project</span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <input
            type="text"
            required
            placeholder="Project Name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-slate-100 focus:outline-none focus:border-brand-400"
          />

          <select
            value={sourceType}
            onChange={(e) => setSourceType(e.target.value as ProjectSourceType)}
            className="rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-slate-100 focus:outline-none focus:border-brand-400"
          >
            <option value="github_url">GitHub Repository URL</option>
            <option value="zip_archive">ZIP Archive Upload</option>
            <option value="local_directory">Local Directory Path</option>
            <option value="deployed_url">Deployed URL</option>
            <option value="natural_language">Natural Language Spec</option>
          </select>

          <input
            type="text"
            placeholder={
              sourceType === "github_url"
                ? "https://github.com/org/repo"
                : sourceType === "local_directory"
                  ? "D:/path/to/project"
                  : "Optional URI or reference"
            }
            value={sourceUri}
            onChange={(e) => setSourceUri(e.target.value)}
            className="rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-slate-100 focus:outline-none focus:border-brand-400"
          />
        </div>

        <textarea
          rows={2}
          placeholder="Optional description or project specification..."
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          className="w-full rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-slate-100 focus:outline-none focus:border-brand-400"
        />

        <div className="flex items-center justify-between gap-4">
          <button
            type="submit"
            disabled={importMutation.isPending}
            className="rounded-lg bg-brand-500 hover:bg-brand-600 disabled:opacity-50 px-4 py-2 text-sm font-medium text-slate-950 transition-colors"
          >
            {importMutation.isPending ? "Importing..." : "Create & Ingest Project"}
          </button>
          {feedback && <span className="text-xs text-slate-300">{feedback}</span>}
        </div>
      </form>

      <section className="rounded-xl border border-slate-800 bg-surface-900 p-5">
        <h2 className="text-sm font-semibold text-slate-200 mb-3">Registered Workspaces</h2>
        {isLoading && <p className="text-sm text-slate-400">Loading projects...</p>}
        {isError && (
          <p className="text-sm text-rose-400">Failed to load projects from backend API.</p>
        )}
        {!isLoading && !projects.length && (
          <p className="text-sm text-slate-400">No projects registered yet.</p>
        )}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {projects.map((project) => (
            <Link
              key={project.id}
              to={`/projects/${project.id}`}
              className="rounded-lg border border-slate-800 bg-surface-950/70 p-4 hover:border-brand-500/50 transition-colors block"
            >
              <div className="flex items-center justify-between">
                <span className="font-medium text-slate-100">{project.name}</span>
                <span className="text-[11px] uppercase px-2 py-0.5 rounded bg-surface-800 text-slate-300">
                  {project.status}
                </span>
              </div>
              <div className="flex items-center gap-2 text-xs text-slate-400 mt-2">
                {project.source_type === "zip_archive" ? (
                  <Upload className="h-3.5 w-3.5" />
                ) : (
                  <GitBranch className="h-3.5 w-3.5" />
                )}
                <span>{project.source_type}</span>
                <span className="text-slate-600">&bull;</span>
                <span className="font-mono text-[11px]">{project.id}</span>
              </div>
            </Link>
          ))}
        </div>
      </section>
    </div>
  );
}
