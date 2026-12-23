import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { EvidenceBadge } from "@/components/EvidenceBadge";
import { codelensApi } from "@/services/api";

export function DebuggingPanel({ projectId }: { projectId: string }) {
  const [traceback, setTraceback] = useState("");
  const [snippet, setSnippet] = useState('print("sandbox check")');

  const traceMutation = useMutation({
    mutationFn: () => codelensApi.analyzeTraceback({ project_id: projectId, traceback_text: traceback }),
  });

  const execMutation = useMutation({
    mutationFn: () => codelensApi.executeCode({ project_id: projectId, code: snippet }),
  });

  return (
    <div className="space-y-5">
      <div>
        <h3 className="text-base font-semibold">Sandboxed Execution &amp; Stack Trace Debugger</h3>
        <p className="text-xs text-slate-400">
          Executes Python snippets strictly inside an isolated Docker sandbox (never directly on host).
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="space-y-2 rounded-lg border border-slate-800 bg-surface-950 p-3">
          <div className="text-xs font-semibold text-slate-300">Sandboxed Python Snippet</div>
          <textarea
            rows={4}
            value={snippet}
            onChange={(e) => setSnippet(e.target.value)}
            className="w-full rounded border border-slate-700 bg-surface-900 p-2 font-mono text-xs text-slate-100"
          />
          <button
            onClick={() => execMutation.mutate()}
            disabled={execMutation.isPending}
            className="rounded bg-brand-500 px-3 py-1.5 text-xs font-semibold text-slate-950"
          >
            {execMutation.isPending ? "Running..." : "Run in Docker Sandbox"}
          </button>
          {execMutation.data && (
            <div className="text-xs space-y-1 pt-2 border-t border-slate-800">
              <EvidenceBadge status={execMutation.data.status} />
              {execMutation.data.error_message && (
                <p className="text-rose-300">{execMutation.data.error_message}</p>
              )}
              {execMutation.data.stdout && (
                <pre className="bg-surface-900 p-2 rounded overflow-x-auto text-emerald-300">
                  {execMutation.data.stdout}
                </pre>
              )}
            </div>
          )}
        </div>

        <div className="space-y-2 rounded-lg border border-slate-800 bg-surface-950 p-3">
          <div className="text-xs font-semibold text-slate-300">Traceback Frame Parser</div>
          <textarea
            rows={4}
            placeholder="Paste a Python traceback here..."
            value={traceback}
            onChange={(e) => setTraceback(e.target.value)}
            className="w-full rounded border border-slate-700 bg-surface-900 p-2 font-mono text-xs text-slate-100"
          />
          <button
            onClick={() => traceMutation.mutate()}
            disabled={traceMutation.isPending || !traceback.trim()}
            className="rounded bg-slate-700 hover:bg-slate-600 px-3 py-1.5 text-xs font-semibold text-white"
          >
            Parse Traceback
          </button>
          {traceMutation.data && (
            <pre className="text-xs bg-surface-900 p-2 rounded overflow-x-auto text-slate-300">
              {JSON.stringify(traceMutation.data, null, 2)}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
}
