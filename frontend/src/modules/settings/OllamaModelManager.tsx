import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { codelensApi } from "@/services/api";
import { StatusIndicator } from "@/stitch/components/StatusIndicator";
import type { OllamaPullProgressEvent, OllamaStatusResponse } from "@/types/api";

function formatBytes(bytes?: number | null): string {
  if (typeof bytes !== "number" || bytes <= 0) return "—";
  const units = ["B", "KB", "MB", "GB"];
  let val = bytes;
  let idx = 0;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  return `${val.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
}

export function OllamaModelManager() {
  const [status, setStatus] = useState<OllamaStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [modelInput, setModelInput] = useState("llama3.2");
  const [pulling, setPulling] = useState(false);
  const [pullEvent, setPullEvent] = useState<OllamaPullProgressEvent | null>(null);
  const [pullError, setPullError] = useState<string | null>(null);
  const [pullSuccess, setPullSuccess] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  const refreshStatus = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const data = await codelensApi.getOllamaStatus();
      setStatus(data);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "Failed to inspect Ollama status.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshStatus();
  }, [refreshStatus]);

  const handlePull = async (e: FormEvent) => {
    e.preventDefault();
    const target = modelInput.trim();
    if (!target || pulling) return;

    const controller = new AbortController();
    abortRef.current = controller;
    setPulling(true);
    setPullError(null);
    setPullSuccess(null);
    setPullEvent(null);

    try {
      let confirmedSuccess = false;
      await codelensApi.pullOllamaModelStream(
        target,
        (event) => {
          setPullEvent(event);
          if (event.error || event.status === "error") {
            setPullError(event.error || "Ollama reported a pull error.");
          } else if (event.status === "success") {
            confirmedSuccess = true;
          }
        },
        controller.signal
      );

      if (confirmedSuccess) {
        setPullSuccess(`Model '${target}' installed and verified via Ollama.`);
        await refreshStatus();
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        setPullError("Model download cancelled.");
      } else {
        setPullError(err instanceof Error ? err.message : "Ollama model pull failed.");
      }
    } finally {
      setPulling(false);
      abortRef.current = null;
    }
  };

  const handleCancel = () => {
    abortRef.current?.abort();
  };

  return (
    <section className="border border-border rounded bg-surface p-md flex flex-col gap-md">
      <div className="flex flex-wrap items-center justify-between gap-sm">
        <div>
          <h2 className="font-title text-title-md text-on-surface">Ollama Model Manager</h2>
          <p className="font-body text-body-sm text-on-surface-muted mt-xs">
            Inspect local Ollama availability, installed models, and pull new models with live progress.
          </p>
        </div>
        <div className="flex items-center gap-sm">
          {status && (
            <StatusIndicator label={status.reachable ? "Connected" : "Unavailable"} />
          )}
          <button
            type="button"
            disabled={loading}
            onClick={() => void refreshStatus()}
            className="h-7 px-sm rounded bg-surface border border-border-strong font-label text-label-sm text-on-surface hover:bg-surface-elevated disabled:opacity-50 whitespace-nowrap"
          >
            {loading ? "Checking..." : "Refresh models"}
          </button>
        </div>
      </div>

      {loadError && (
        <div className="rounded border border-status-error-border bg-status-error-bg px-sm py-xs font-body text-body-sm text-status-error-text">
          {loadError}
        </div>
      )}

      {status && !status.reachable && (
        <div className="rounded border border-border bg-canvas px-sm py-xs font-body text-body-sm text-on-surface-muted">
          {status.error || "Local Ollama service is unavailable. Start Ollama to list or pull models."}
        </div>
      )}

      {/* Pull Model Form */}
      <form onSubmit={handlePull} className="flex flex-wrap items-center gap-sm">
        <input
          type="text"
          value={modelInput}
          onChange={(e) => setModelInput(e.target.value)}
          placeholder="e.g. llama3.2 or nomic-embed-text"
          aria-label="Ollama model name"
          disabled={pulling}
          className="h-8 flex-1 min-w-[220px] px-sm rounded bg-canvas border border-border font-mono text-mono-sm text-on-surface"
        />
        <button
          type="submit"
          disabled={pulling || !modelInput.trim() || !status?.reachable}
          className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover disabled:opacity-50 whitespace-nowrap"
        >
          {pulling ? "Pulling..." : "Pull model"}
        </button>
        {pulling && (
          <button
            type="button"
            onClick={handleCancel}
            className="h-8 px-md rounded bg-surface border border-border-strong font-label text-label-md text-on-surface hover:bg-surface-elevated whitespace-nowrap"
          >
            Cancel
          </button>
        )}
      </form>

      {/* Live Pull Progress (driven strictly by actual Ollama stream events) */}
      {pullEvent && (
        <div className="rounded border border-border bg-canvas p-sm flex flex-col gap-xs">
          <div className="flex items-center justify-between gap-sm font-mono text-mono-sm text-on-surface">
            <span>{pullEvent.status}</span>
            <span>
              {typeof pullEvent.percentage === "number" ? `${pullEvent.percentage.toFixed(1)}%` : ""}
            </span>
          </div>
          {typeof pullEvent.percentage === "number" && (
            <div className="h-2 w-full rounded bg-surface-elevated overflow-hidden">
              <div
                className="h-full bg-accent transition-all"
                style={{ width: `${pullEvent.percentage}%` }}
              />
            </div>
          )}
          <div className="flex flex-wrap justify-between gap-sm font-mono text-mono-xs text-on-surface-muted">
            <span>{pullEvent.digest ? `Layer: ${pullEvent.digest.slice(0, 19)}` : ""}</span>
            <span>
              {typeof pullEvent.completed === "number" && typeof pullEvent.total === "number"
                ? `${formatBytes(pullEvent.completed)} / ${formatBytes(pullEvent.total)}`
                : ""}
            </span>
          </div>
        </div>
      )}

      {pullError && (
        <div className="rounded border border-status-error-border bg-status-error-bg px-sm py-xs font-body text-body-sm text-status-error-text">
          {pullError}
        </div>
      )}

      {pullSuccess && (
        <div className="rounded border border-emerald-500/40 bg-emerald-500/10 px-sm py-xs font-body text-body-sm text-emerald-300">
          {pullSuccess}
        </div>
      )}

      {/* Installed Models Table */}
      <div className="border border-border rounded bg-canvas overflow-x-auto">
        <table className="w-full text-left border-collapse min-w-[520px]">
          <thead>
            <tr className="h-9 border-b border-border bg-surface font-label text-label-sm text-on-surface-muted">
              <th className="px-md font-medium">Model</th>
              <th className="px-md font-medium">Family / Params</th>
              <th className="px-md font-medium text-right">Size</th>
              <th className="px-md font-medium text-right">Modified</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border font-body text-body-sm">
            {loading && !status ? (
              <tr className="h-10">
                <td colSpan={4} className="px-md text-on-surface-muted">
                  Checking local Ollama models...
                </td>
              </tr>
            ) : !status?.models?.length ? (
              <tr className="h-10">
                <td colSpan={4} className="px-md text-on-surface-muted">
                  {status?.reachable
                    ? "No local Ollama models installed yet."
                    : "Unavailable while Ollama is offline."}
                </td>
              </tr>
            ) : (
              status.models.map((m) => (
                <tr key={m.name} className="h-10">
                  <td className="px-md font-mono text-mono-sm text-on-surface">{m.name}</td>
                  <td className="px-md text-on-surface-muted">
                    {[m.details?.family, m.details?.parameter_size, m.details?.quantization_level]
                      .filter(Boolean)
                      .join(" · ") || "—"}
                  </td>
                  <td className="px-md font-mono text-mono-sm text-on-surface text-right tabular-nums">
                    {formatBytes(m.size)}
                  </td>
                  <td className="px-md text-on-surface-muted text-right tabular-nums">
                    {m.modified_at ? new Date(m.modified_at).toLocaleDateString() : "—"}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
