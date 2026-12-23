import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { EvidenceBadge } from "@/components/EvidenceBadge";
import { codelensApi } from "@/services/api";
import type { ChatAskResponse } from "@/types/api";

export function RagChatbotPanel({ projectId }: { projectId: string }) {
  const [question, setQuestion] = useState("");
  const [history, setHistory] = useState<Array<{ q: string; res: ChatAskResponse }>>([]);

  const indexMutation = useMutation({
    mutationFn: () => codelensApi.ingestKnowledge(projectId),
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
        <button
          onClick={() => indexMutation.mutate()}
          disabled={indexMutation.isPending}
          className="rounded-lg border border-slate-700 bg-surface-950 hover:bg-surface-800 px-3 py-1.5 text-xs font-medium text-slate-200"
        >
          {indexMutation.isPending ? "Indexing..." : "Index / Refresh RAG"}
        </button>
      </div>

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
