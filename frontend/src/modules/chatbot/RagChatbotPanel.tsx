import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { EvidenceBadge } from "@/components/EvidenceBadge";
import { codelensApi } from "@/services/api";
import type { ChatAskResponse } from "@/types/api";

export function RagChatbotPanel({ projectId }: { projectId: string }) {
  const [question, setQuestion] = useState("");
  const [history, setHistory] = useState<Array<{ q: string; res: ChatAskResponse }>>([]);

  const [pullModel, setPullModel] = useState("");
  const [memTitle, setMemTitle] = useState("");
  const [memContent, setMemContent] = useState("");
  const [memType, setMemType] = useState("project");

  const indexMutation = useMutation({
    mutationFn: () => codelensApi.ingestKnowledge(projectId),
  });
  const ollamaMutation = useMutation({
    mutationFn: async () => {
      const [models, hardware] = await Promise.all([
        codelensApi.listOllamaModels(),
        codelensApi.getOllamaHardware(),
      ]);
      return { ...models, hardware };
    },
  });
  const pullMutation = useMutation({
    mutationFn: (name: string) => codelensApi.pullOllamaModel(name),
    onSuccess: () => {
      setPullModel("");
      ollamaMutation.mutate();
    },
  });
  const memoryMutation = useMutation({
    mutationFn: () => codelensApi.inspectProjectMemory(projectId),
  });
  const createMemoryMutation = useMutation({
    mutationFn: () =>
      codelensApi.createProjectMemory(projectId, {
        memory_type: memType,
        title: memTitle.trim(),
        content: memContent.trim(),
      }),
    onSuccess: () => {
      setMemTitle("");
      setMemContent("");
      memoryMutation.mutate();
    },
  });
  const deleteMemoryItemMutation = useMutation({
    mutationFn: (memoryId: string) => codelensApi.deleteProjectMemoryItem(projectId, memoryId),
    onSuccess: () => memoryMutation.mutate(),
  });
  const clearMemoryMutation = useMutation({
    mutationFn: () => codelensApi.clearProjectMemory(projectId),
    onSuccess: () => memoryMutation.mutate(),
  });

  const askMutation = useMutation({
    mutationFn: (q: string) => codelensApi.askChat({ project_id: projectId, question: q }),
    onSuccess: (res, q) => {
      setHistory((prev) => [...prev, { q, res }]);
      setQuestion("");
    },
  });

  const handleAsk = (e: FormEvent) => {
    e.preventDefault();
    if (!question.trim()) return;
    askMutation.mutate(question.trim());
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-base font-semibold">Project-Isolated RAG Assistant</h3>
          <p className="text-xs text-slate-400">
            Retrieves project chunks strictly filtered by project_id and returns source citations.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => ollamaMutation.mutate()}
            disabled={ollamaMutation.isPending}
            className="rounded-lg border border-border-strong bg-surface hover:bg-surface-elevated px-3 py-1.5 text-xs font-medium text-on-surface"
          >
            {ollamaMutation.isPending ? "Checking Ollama..." : "Ollama Models"}
          </button>
          <button
            type="button"
            onClick={() => memoryMutation.mutate()}
            disabled={memoryMutation.isPending}
            className="rounded-lg border border-border-strong bg-surface hover:bg-surface-elevated px-3 py-1.5 text-xs font-medium text-on-surface"
          >
            {memoryMutation.isPending ? "Loading Memory..." : "Inspect Memory"}
          </button>
          <button
            onClick={() => indexMutation.mutate()}
            disabled={indexMutation.isPending}
            className="rounded-lg border border-border-strong bg-surface hover:bg-surface-elevated px-3 py-1.5 text-xs font-medium text-on-surface"
          >
            {indexMutation.isPending ? "Indexing..." : "Index / Refresh RAG"}
          </button>
        </div>
      </div>

      {ollamaMutation.data && (
        <div className="rounded border border-border bg-canvas p-3 text-xs space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="font-semibold text-on-surface">
              Ollama ({ollamaMutation.data.base_url}):{" "}
              {ollamaMutation.data.online ? "Online" : "Offline"}
            </div>
            {ollamaMutation.data.hardware && (
              <span className="font-mono text-on-surface-muted">
                {ollamaMutation.data.hardware.cpu_cores} CPU ·{" "}
                {ollamaMutation.data.hardware.ram_gb ?? "?"} GB RAM
                {ollamaMutation.data.hardware.gpu_name
                  ? ` · ${ollamaMutation.data.hardware.gpu_name} (${ollamaMutation.data.hardware.vram_mb ?? "?"} MB VRAM)`
                  : ""}
                {" · "}Rec: {ollamaMutation.data.hardware.recommended_max_params}
              </span>
            )}
          </div>
          {ollamaMutation.data.error ? (
            <p className="text-status-warning-text">{ollamaMutation.data.error}</p>
          ) : ollamaMutation.data.models.length === 0 ? (
            <p className="text-on-surface-muted">No Ollama models installed.</p>
          ) : (
            <ul className="flex flex-wrap gap-1.5 font-mono">
              {ollamaMutation.data.models.map((m) => (
                <li key={m.name} className="px-2 py-0.5 rounded border border-border bg-surface text-on-surface">
                  {m.name}
                </li>
              ))}
            </ul>
          )}
          <div className="flex items-center gap-2 pt-1">
            <input
              type="text"
              value={pullModel}
              onChange={(e) => setPullModel(e.target.value)}
              placeholder="Pull model (e.g. llama3.2:3b)"
              className="h-7 px-2 rounded border border-border bg-surface text-on-surface flex-1"
            />
            <button
              type="button"
              disabled={!pullModel.trim() || pullMutation.isPending}
              onClick={() => pullMutation.mutate(pullModel.trim())}
              className="h-7 px-2.5 rounded bg-accent text-on-accent disabled:opacity-50"
            >
              {pullMutation.isPending ? "Pulling..." : "Pull Model"}
            </button>
          </div>
        </div>
      )}

      {memoryMutation.data && (
        <div className="rounded border border-border bg-canvas p-3 text-xs space-y-2">
          <div className="flex items-center justify-between">
            <span className="font-semibold text-on-surface">
              Project Memory ({memoryMutation.data.count} entries)
            </span>
            {memoryMutation.data.count > 0 && (
              <button
                type="button"
                onClick={() => clearMemoryMutation.mutate()}
                className="text-status-error-text hover:underline"
              >
                Clear Memory
              </button>
            )}
          </div>
          <div className="flex flex-wrap gap-1.5">
            <select
              value={memType}
              onChange={(e) => setMemType(e.target.value)}
              className="h-7 px-2 rounded border border-border bg-surface text-on-surface"
            >
              <option value="project">project</option>
              <option value="decision">decision</option>
              <option value="bug_fix">bug_fix</option>
              <option value="user">user</option>
              <option value="preference">preference</option>
            </select>
            <input
              type="text"
              value={memTitle}
              onChange={(e) => setMemTitle(e.target.value)}
              placeholder="Memory title"
              className="h-7 px-2 rounded border border-border bg-surface text-on-surface w-40"
            />
            <input
              type="text"
              value={memContent}
              onChange={(e) => setMemContent(e.target.value)}
              placeholder="Architecture decision, preference, or fix note"
              className="h-7 px-2 rounded border border-border bg-surface text-on-surface flex-1"
            />
            <button
              type="button"
              disabled={!memTitle.trim() || !memContent.trim() || createMemoryMutation.isPending}
              onClick={() => createMemoryMutation.mutate()}
              className="h-7 px-2.5 rounded bg-accent text-on-accent disabled:opacity-50"
            >
              Save
            </button>
          </div>
          {memoryMutation.data.persisted_entries && memoryMutation.data.persisted_entries.length > 0 && (
            <ul className="space-y-1">
              {memoryMutation.data.persisted_entries.map((item) => (
                <li
                  key={item.id}
                  className="flex items-center justify-between gap-2 px-2 py-1 rounded border border-border bg-surface"
                >
                  <span className="truncate text-on-surface">
                    <span className="font-mono text-on-surface-muted">[{item.memory_type}]</span>{" "}
                    <strong>{item.title}:</strong> {item.content}
                  </span>
                  <button
                    type="button"
                    onClick={() => deleteMemoryItemMutation.mutate(item.id)}
                    className="text-status-error-text hover:underline shrink-0"
                  >
                    Delete
                  </button>
                </li>
              ))}
            </ul>
          )}
          {memoryMutation.data.entries.length === 0 ? (
            <p className="text-on-surface-muted">No stored agent memory for this project.</p>
          ) : (
            !memoryMutation.data.persisted_entries?.length && (
              <ul className="space-y-1">
                {memoryMutation.data.entries.slice(0, 8).map((entry, idx) => (
                  <li key={idx} className="font-mono text-on-surface-muted truncate">
                    {JSON.stringify(entry)}
                  </li>
                ))}
              </ul>
            )
          )}
        </div>
      )}

      {indexMutation.data && (
        <div className="text-xs text-emerald-300 bg-emerald-500/10 border border-emerald-500/30 rounded p-2">
          Indexed {indexMutation.data.indexed_files} file(s), {indexMutation.data.total_chunks} chunk(s)
          into {indexMutation.data.vector_store}.
        </div>
      )}

      <form onSubmit={handleAsk} className="flex gap-2">
        <input
          type="text"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask about files, endpoints, models, or dependencies in this project..."
          className="flex-1 rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-slate-100"
        />
        <button
          type="submit"
          disabled={askMutation.isPending}
          className="rounded-lg bg-brand-500 hover:bg-brand-600 px-4 py-2 text-sm font-semibold text-slate-950"
        >
          {askMutation.isPending ? "Asking..." : "Ask"}
        </button>
      </form>

      <div className="space-y-3">
        {history.map(({ q, res }, idx) => (
          <div key={idx} className="rounded-lg border border-slate-800 bg-surface-950 p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-brand-400">Q: {q}</span>
              <EvidenceBadge status={res.answer_status} />
            </div>
            <p className="text-xs text-slate-200 whitespace-pre-wrap">{res.answer}</p>
            {res.citations.length > 0 && (
              <div className="pt-2 border-t border-slate-800">
                <div className="text-[11px] font-semibold text-slate-400 mb-1">Citations</div>
                <ul className="space-y-1">
                  {res.citations.map((c) => (
                    <li key={c.chunk_id} className="text-[11px] font-mono text-slate-400">
                      {c.file_path} (L{c.line_start}-L{c.line_end}, score {c.score.toFixed(3)})
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
