import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { EvidenceBadge } from "@/components/EvidenceBadge";
import { codelensApi } from "@/services/api";

interface TraceStep {
  step: number;
  event: string;
  line: number;
  function: string;
  depth: number;
  locals: Record<string, unknown>;
  stdout: string;
}

export function DebuggingPanel({ projectId }: { projectId: string }) {
  const [language, setLanguage] = useState("python");
  const [snippet, setSnippet] = useState(
    'nums = [2, 7, 11, 15]\ntarget = 9\nseen = {}\nfor i, n in enumerate(nums):\n    if target - n in seen:\n        print([seen[target - n], i])\n    seen[n] = i\n'
  );
  const [traceback, setTraceback] = useState("");

  // Step-by-step trace playback
  const [stepIdx, setStepIdx] = useState(0);
  const [playing, setPlaying] = useState(false);

  // Bug reproduction
  const [bugDescription, setBugDescription] = useState("");
  const [expectedOutput, setExpectedOutput] = useState("");

  // Approval-gated patch
  const [patchFile, setPatchFile] = useState("");
  const [patchContent, setPatchContent] = useState("");
  const [patchReason, setPatchReason] = useState("");
  const [patchId, setPatchId] = useState<string | null>(null);
  const [patchDiff, setPatchDiff] = useState<string | null>(null);
  const [patchStatus, setPatchStatus] = useState<string | null>(null);
  const [patchApproved, setPatchApproved] = useState(false);

  const execMutation = useMutation({
    mutationFn: () => codelensApi.executeCode({ project_id: projectId, code: snippet, language }),
  });

  const stepTraceMutation = useMutation({
    mutationFn: () => codelensApi.traceCode({ project_id: projectId, code: snippet, language }),
    onSuccess: () => {
      setStepIdx(0);
      setPlaying(false);
    },
  });

  const traceMutation = useMutation({
    mutationFn: () => codelensApi.analyzeTraceback({ project_id: projectId, traceback_text: traceback }),
  });

  const reproMutation = useMutation({
    mutationFn: () =>
      codelensApi.reproduceBug({
        project_id: projectId,
        bug_description: bugDescription,
        reproduction_code: snippet,
        expected_output: expectedOutput || undefined,
      }),
  });

  const proposeMutation = useMutation({
    mutationFn: () =>
      codelensApi.proposePatch({
        project_id: projectId,
        file_path: patchFile,
        proposed_content: patchContent,
        reason: patchReason,
      }),
    onSuccess: (res) => {
      setPatchId(res.patch_id);
      setPatchDiff(res.diff);
      setPatchStatus(res.status);
      setPatchApproved(false);
    },
  });

  const applyMutation = useMutation({
    mutationFn: () => codelensApi.applyPatch(patchId!, projectId, patchApproved),
    onSuccess: (res) => {
      setPatchStatus(res.status);
    },
  });

  const rollbackMutation = useMutation({
    mutationFn: () => codelensApi.rollbackPatch(patchId!, projectId),
    onSuccess: (res) => {
      setPatchStatus(res.status);
    },
  });

  const traceData = stepTraceMutation.data as
    | { executed: boolean; status: string; steps: TraceStep[]; stdout: string; error?: string }
    | undefined;
  const steps = traceData?.steps ?? [];
  const currentStep = steps[stepIdx] ?? null;

  useEffect(() => {
    if (!playing || steps.length === 0) return;
    const timer = window.setInterval(() => {
      setStepIdx((prev) => {
        if (prev + 1 >= steps.length) {
          setPlaying(false);
          return prev;
        }
        return prev + 1;
      });
    }, 550);
    return () => window.clearInterval(timer);
  }, [playing, steps.length]);

  const codeLines = snippet.split("\n");

  return (
    <div className="space-y-6">
      <div>
        <h3 className="font-title text-title-md text-on-surface">
          Sandboxed Execution, Step-by-Step Visualizer &amp; Bug Reproduction
        </h3>
        <p className="font-body text-body-sm text-on-surface-muted">
          Executes Python, JavaScript, Java, C, and C++ strictly inside isolated Docker containers.
        </p>
      </div>

      {/* Execution + Step Tracer */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="space-y-3 rounded border border-border bg-canvas p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="font-label text-label-sm text-on-surface">Sandbox Code</span>
            <select
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
              aria-label="Execution language"
              className="h-7 px-2 rounded border border-border bg-surface font-body text-body-sm text-on-surface"
            >
              <option value="python">Python</option>
              <option value="javascript">JavaScript (Node)</option>
              <option value="java">Java</option>
              <option value="c">C</option>
              <option value="cpp">C++</option>
            </select>
          </div>
          <textarea
            rows={7}
            value={snippet}
            onChange={(e) => setSnippet(e.target.value)}
            className="w-full rounded border border-border bg-code p-2 font-mono text-mono-sm text-on-surface"
          />
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => execMutation.mutate()}
              disabled={execMutation.isPending}
              className="h-8 px-3 rounded bg-accent hover:bg-accent-hover disabled:opacity-50 font-label text-label-sm text-on-accent"
            >
              {execMutation.isPending ? "Running..." : "Run in Docker Sandbox"}
            </button>
            <button
              type="button"
              onClick={() => stepTraceMutation.mutate()}
              disabled={
                stepTraceMutation.isPending ||
                (language !== "python" && language !== "javascript")
              }
              className="h-8 px-3 rounded border border-border-strong bg-surface hover:bg-surface-elevated disabled:opacity-50 font-label text-label-sm text-on-surface"
            >
              {stepTraceMutation.isPending ? "Tracing..." : "Step-by-Step Trace"}
            </button>
          </div>

          {execMutation.data && (
            <div className="text-xs space-y-1 pt-2 border-t border-border">
              <EvidenceBadge status={execMutation.data.status} />
              {execMutation.data.error_message && (
                <p className="text-status-error-text">{execMutation.data.error_message}</p>
              )}
              {execMutation.data.stdout && (
                <pre className="bg-code border border-border p-2 rounded overflow-x-auto text-on-surface">
                  {execMutation.data.stdout}
                </pre>
              )}
              {execMutation.data.stderr && (
                <pre className="bg-code border border-border p-2 rounded overflow-x-auto text-status-error-text">
                  {execMutation.data.stderr}
                </pre>
              )}
            </div>
          )}
        </div>

        {/* Step-by-Step Playback Inspector */}
        <div className="space-y-3 rounded border border-border bg-canvas p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="font-label text-label-sm text-on-surface">
              Execution Visualizer {steps.length > 0 ? `(Step ${stepIdx + 1}/${steps.length})` : ""}
            </span>
            {steps.length > 0 && (
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => {
                    setPlaying(false);
                    setStepIdx(0);
                  }}
                  className="h-7 px-2 rounded border border-border bg-surface text-xs"
                >
                  Reset
                </button>
                <button
                  type="button"
                  disabled={stepIdx === 0}
                  onClick={() => setStepIdx((i) => Math.max(0, i - 1))}
                  className="h-7 px-2 rounded border border-border bg-surface text-xs disabled:opacity-40"
                >
                  Prev
                </button>
                <button
                  type="button"
                  onClick={() => setPlaying((p) => !p)}
                  className="h-7 px-2 rounded bg-accent text-on-accent text-xs"
                >
                  {playing ? "Pause" : "Play"}
                </button>
                <button
                  type="button"
                  disabled={stepIdx >= steps.length - 1}
                  onClick={() => setStepIdx((i) => Math.min(steps.length - 1, i + 1))}
                  className="h-7 px-2 rounded border border-border bg-surface text-xs disabled:opacity-40"
                >
                  Next
                </button>
              </div>
            )}
          </div>

          {traceData?.error && (
            <p className="text-xs text-status-error-text">{traceData.error}</p>
          )}

          {currentStep ? (
            <div className="space-y-2 text-xs">
              <div className="rounded border border-border bg-code p-2 font-mono overflow-x-auto max-h-40">
                {codeLines.map((ln, idx) => {
                  const lineNum = idx + 1;
                  const active = lineNum === currentStep.line;
                  return (
                    <div
                      key={lineNum}
                      className={`px-1 ${active ? "bg-accent-soft text-accent-text font-semibold" : "text-on-surface-muted"}`}
                    >
                      <span className="inline-block w-6 select-none">{lineNum}</span>
                      {ln}
                    </div>
                  );
                })}
              </div>
              <div className="text-on-surface-muted">
                Event: <strong className="text-on-surface">{currentStep.event}</strong> · Function:{" "}
                <strong className="text-on-surface">{currentStep.function}</strong> · Depth:{" "}
                <strong className="text-on-surface">{currentStep.depth}</strong>
              </div>
              <pre className="rounded border border-border bg-code p-2 font-mono overflow-x-auto text-on-surface">
                {JSON.stringify(currentStep.locals, null, 2)}
              </pre>
            </div>
          ) : (
            <p className="font-body text-body-sm text-on-surface-muted">
              Click <strong>Step-by-Step Trace (Python)</strong> to inspect line execution, call depth, and variable states.
            </p>
          )}
        </div>
      </div>

      {/* Traceback & Bug Reproduction */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="space-y-2 rounded border border-border bg-canvas p-3">
          <div className="font-label text-label-sm text-on-surface">Traceback Frame Parser</div>
          <textarea
            rows={4}
            placeholder="Paste a Python traceback here..."
            value={traceback}
            onChange={(e) => setTraceback(e.target.value)}
            className="w-full rounded border border-border bg-code p-2 font-mono text-mono-sm text-on-surface"
          />
          <button
            type="button"
            onClick={() => traceMutation.mutate()}
            disabled={traceMutation.isPending || !traceback.trim()}
            className="h-8 px-3 rounded border border-border-strong bg-surface hover:bg-surface-elevated disabled:opacity-50 font-label text-label-sm text-on-surface"
          >
            Parse Traceback
          </button>
          {traceMutation.data && (
            <pre className="text-xs bg-code border border-border p-2 rounded overflow-x-auto text-on-surface">
              {JSON.stringify(traceMutation.data, null, 2)}
            </pre>
          )}
        </div>

        <div className="space-y-2 rounded border border-border bg-canvas p-3">
          <div className="font-label text-label-sm text-on-surface">Isolated Bug Reproduction</div>
          <input
            type="text"
            placeholder="Bug description..."
            value={bugDescription}
            onChange={(e) => setBugDescription(e.target.value)}
            className="w-full h-8 px-2 rounded border border-border bg-surface text-xs text-on-surface"
          />
          <input
            type="text"
            placeholder="Expected stdout (optional)..."
            value={expectedOutput}
            onChange={(e) => setExpectedOutput(e.target.value)}
            className="w-full h-8 px-2 rounded border border-border bg-surface font-mono text-xs text-on-surface"
          />
          <button
            type="button"
            onClick={() => reproMutation.mutate()}
            disabled={reproMutation.isPending || !bugDescription.trim()}
            className="h-8 px-3 rounded bg-accent hover:bg-accent-hover disabled:opacity-50 font-label text-label-sm text-on-accent"
          >
            {reproMutation.isPending ? "Reproducing..." : "Reproduce Bug in Sandbox"}
          </button>
          {reproMutation.data && (
            <pre className="text-xs bg-code border border-border p-2 rounded overflow-x-auto text-on-surface">
              {JSON.stringify(reproMutation.data, null, 2)}
            </pre>
          )}
        </div>
      </div>

      {/* Approval-Gated Patch Propose / Apply / Rollback */}
      <div className="space-y-3 rounded border border-border bg-canvas p-3">
        <div className="font-label text-label-sm text-on-surface">
          Approval-Gated Patch &amp; Regression Verification
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
          <input
            type="text"
            placeholder="Relative file path (e.g. app/main.py)"
            value={patchFile}
            onChange={(e) => setPatchFile(e.target.value)}
            className="h-8 px-2 rounded border border-border bg-surface font-mono text-xs text-on-surface"
          />
          <input
            type="text"
            placeholder="Reason for patch"
            value={patchReason}
            onChange={(e) => setPatchReason(e.target.value)}
            className="h-8 px-2 rounded border border-border bg-surface text-xs text-on-surface"
          />
        </div>
        <textarea
          rows={3}
          placeholder="Proposed file content..."
          value={patchContent}
          onChange={(e) => setPatchContent(e.target.value)}
          className="w-full rounded border border-border bg-code p-2 font-mono text-xs text-on-surface"
        />
        <button
          type="button"
          onClick={() => proposeMutation.mutate()}
          disabled={proposeMutation.isPending || !patchFile.trim() || !patchReason.trim()}
          className="h-8 px-3 rounded border border-border-strong bg-surface hover:bg-surface-elevated disabled:opacity-50 font-label text-label-sm text-on-surface"
        >
          Propose Patch Diff
        </button>

        {patchDiff !== null && patchId && (
          <div className="space-y-2 pt-2 border-t border-border text-xs">
            <div className="text-on-surface-muted">
              Patch ID: <strong className="font-mono text-on-surface">{patchId}</strong> · Status:{" "}
              <strong className="text-accent-text">{patchStatus}</strong>
            </div>
            <pre className="rounded border border-border bg-code p-2 font-mono overflow-x-auto text-on-surface">
              {patchDiff || "(no changes)"}
            </pre>
            <label className="flex items-center gap-2 text-on-surface">
              <input
                type="checkbox"
                checked={patchApproved}
                onChange={(e) => setPatchApproved(e.target.checked)}
              />
              I have reviewed this diff and approve applying it + running regression tests.
            </label>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={!patchApproved || applyMutation.isPending}
                onClick={() => applyMutation.mutate()}
                className="h-8 px-3 rounded bg-accent hover:bg-accent-hover disabled:opacity-50 font-label text-label-sm text-on-accent"
              >
                Apply Approved Patch
              </button>
              <button
                type="button"
                disabled={rollbackMutation.isPending}
                onClick={() => rollbackMutation.mutate()}
                className="h-8 px-3 rounded border border-border-strong bg-surface hover:bg-surface-elevated disabled:opacity-50 font-label text-label-sm text-on-surface"
              >
                Rollback Patch
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
