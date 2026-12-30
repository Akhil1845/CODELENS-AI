import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { EvidenceBadge } from "@/components/EvidenceBadge";
import { codelensApi } from "@/services/api";
import type { ChatConversation, ChatMessageItem } from "@/types/api";

export function RagChatbotPanel({ projectId }: { projectId: string }) {
  const queryClient = useQueryClient();
  const [question, setQuestion] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  const [lastWarnings, setLastWarnings] = useState<string[]>([]);
  const [exportError, setExportError] = useState<string | null>(null);

  const conversationsQuery = useQuery({
    queryKey: ["chat-conversations", projectId, searchQuery.trim()],
    queryFn: () =>
      searchQuery.trim()
        ? codelensApi.searchConversations(projectId, searchQuery.trim())
        : codelensApi.listConversations(projectId),
  });

  useEffect(() => {
    setActiveConversationId(null);
    setMessages([]);
    setLastWarnings([]);
    setExportError(null);
  }, [projectId]);

  const indexMutation = useMutation({
    mutationFn: () => codelensApi.ingestKnowledge(projectId),
  });

  const askMutation = useMutation({
    mutationFn: (q: string) =>
      codelensApi.askChat({
        project_id: projectId,
        question: q,
        conversation_id: activeConversationId ?? undefined,
      }),
    onSuccess: (res, q) => {
      setActiveConversationId(res.conversation_id);
      setLastWarnings(res.warnings || []);
      setMessages((prev) => [
        ...prev,
        { role: "user", content: q },
        { role: "assistant", content: res.answer, citations: res.citations },
      ]);
      setQuestion("");
      void queryClient.invalidateQueries({ queryKey: ["chat-conversations", projectId] });
    },
  });

  const handleAsk = (e: FormEvent) => {
    e.preventDefault();
    const trimmed = question.trim();
    if (!trimmed || askMutation.isPending) return;
    askMutation.mutate(trimmed);
  };

  const handleSelectConversation = (convo: ChatConversation) => {
    setActiveConversationId(convo.id);
    setMessages(convo.messages || []);
    setLastWarnings([]);
    setExportError(null);
  };

  const handleNewConversation = () => {
    setActiveConversationId(null);
    setMessages([]);
    setLastWarnings([]);
    setExportError(null);
  };

  const handleExport = async (format: "markdown" | "json") => {
    if (!activeConversationId) return;
    setExportError(null);
    try {
      const content = await codelensApi.exportConversation(
        projectId,
        activeConversationId,
        format
      );
      const blob = new Blob([content], {
        type: format === "json" ? "application/json" : "text/markdown;charset=utf-8",
      });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `conversation-${activeConversationId}.${format === "json" ? "json" : "md"}`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "Failed to export conversation.");
    }
  };

  const conversations = conversationsQuery.data ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-base font-semibold">Project-Isolated RAG Assistant</h3>
          <p className="text-xs text-slate-400">
            Multi-turn persisted conversations grounded in project-isolated chunks and citations.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleNewConversation}
            className="rounded-lg border border-slate-700 bg-surface-950 hover:bg-surface-800 px-3 py-1.5 text-xs font-medium text-slate-200"
          >
            New Chat
          </button>
          <button
            type="button"
            onClick={() => indexMutation.mutate()}
            disabled={indexMutation.isPending}
            className="rounded-lg border border-slate-700 bg-surface-950 hover:bg-surface-800 px-3 py-1.5 text-xs font-medium text-slate-200 disabled:opacity-50"
          >
            {indexMutation.isPending ? "Indexing..." : "Index / Refresh RAG"}
          </button>
        </div>
      </div>

      {indexMutation.isError && (
        <div className="text-xs text-red-300 bg-red-500/10 border border-red-500/30 rounded p-2">
          {indexMutation.error instanceof Error
            ? indexMutation.error.message
            : "Failed to index project knowledge."}
        </div>
      )}

      {indexMutation.data && (
        <div className="text-xs text-emerald-300 bg-emerald-500/10 border border-emerald-500/30 rounded p-2">
          Indexed {indexMutation.data.indexed_files} file(s), {indexMutation.data.total_chunks} chunk(s)
          into {indexMutation.data.vector_store}.
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-4 gap-4">
        {/* Conversation History & Search Sidebar */}
        <aside className="rounded-lg border border-slate-800 bg-surface-950 p-3 space-y-3">
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search conversations..."
            aria-label="Search conversations"
            className="w-full rounded border border-slate-700 bg-surface-900 px-2.5 py-1.5 text-xs text-slate-100"
          />

          {conversationsQuery.isLoading ? (
            <p className="text-xs text-slate-400">Loading conversations...</p>
          ) : conversationsQuery.isError ? (
            <p className="text-xs text-red-300">Failed to load conversation history.</p>
          ) : conversations.length === 0 ? (
            <p className="text-xs text-slate-400">
              {searchQuery.trim()
                ? "No conversations match your search."
                : "No persisted conversations yet. Ask a question to start one."}
            </p>
          ) : (
            <ul className="space-y-1.5 max-h-80 overflow-y-auto">
              {conversations.map((convo) => {
                const isSelected = convo.id === activeConversationId;
                return (
                  <li key={convo.id}>
                    <button
                      type="button"
                      onClick={() => handleSelectConversation(convo)}
                      className={`w-full text-left rounded px-2.5 py-2 text-xs transition ${
                        isSelected
                          ? "bg-brand-500/20 border border-brand-500/40 text-slate-100"
                          : "hover:bg-surface-800 text-slate-300 border border-transparent"
                      }`}
                    >
                      <div className="font-medium truncate">{convo.title || "Untitled chat"}</div>
                      <div className="text-[10px] text-slate-400 mt-0.5">
                        {(convo.messages || []).length} message(s)
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </aside>

        {/* Active Conversation Thread */}
        <div className="lg:col-span-3 space-y-3">
          {activeConversationId && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-surface-950 px-3 py-2">
              <span className="text-xs font-mono text-slate-400">
                Conversation: {activeConversationId}
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => void handleExport("markdown")}
                  className="rounded border border-slate-700 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-surface-800"
                >
                  Export .md
                </button>
                <button
                  type="button"
                  onClick={() => void handleExport("json")}
                  className="rounded border border-slate-700 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-surface-800"
                >
                  Export .json
                </button>
              </div>
            </div>
          )}

          {exportError && (
            <div className="text-xs text-red-300 bg-red-500/10 border border-red-500/30 rounded p-2">
              {exportError}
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
              disabled={askMutation.isPending || !question.trim()}
              className="rounded-lg bg-brand-500 hover:bg-brand-600 px-4 py-2 text-sm font-semibold text-slate-950 disabled:opacity-50"
            >
              {askMutation.isPending ? "Asking..." : "Ask"}
            </button>
          </form>

          {askMutation.isError && (
            <div className="text-xs text-red-300 bg-red-500/10 border border-red-500/30 rounded p-2">
              {askMutation.error instanceof Error
                ? askMutation.error.message
                : "Failed to send chat message."}
            </div>
          )}

          {lastWarnings.length > 0 && (
            <div className="text-xs text-amber-300 bg-amber-500/10 border border-amber-500/30 rounded p-2 space-y-1">
              {lastWarnings.map((w, i) => (
                <div key={i}>{w}</div>
              ))}
            </div>
          )}

          {messages.length === 0 ? (
            <div className="rounded-lg border border-slate-800 bg-surface-950 p-6 text-center text-xs text-slate-400">
              Ask a question about this project or select a persisted conversation from the left.
            </div>
          ) : (
            <div className="space-y-3">
              {messages.map((msg, idx) => (
                <div
                  key={idx}
                  className={`rounded-lg border p-4 space-y-2 ${
                    msg.role === "user"
                      ? "border-brand-500/30 bg-brand-500/5"
                      : "border-slate-800 bg-surface-950"
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-brand-400">
                      {msg.role === "user" ? "You" : "CodeLens Assistant"}
                    </span>
                    {msg.role === "assistant" && (
                      <EvidenceBadge
                        status={
                          msg.citations && msg.citations.length > 0
                            ? "source_confirmed"
                            : "not_detected"
                        }
                      />
                    )}
                  </div>
                  <p className="text-xs text-slate-200 whitespace-pre-wrap">{msg.content}</p>
                  {msg.citations && msg.citations.length > 0 && (
                    <div className="pt-2 border-t border-slate-800">
                      <div className="text-[11px] font-semibold text-slate-400 mb-1">Citations</div>
                      <ul className="space-y-1">
                        {msg.citations.map((c) => (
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
          )}
        </div>
      </div>
    </div>
  );
}
