interface ServerUnreachableProps {
  message?: string | null;
  onRetry: () => void;
  retrying?: boolean;
}

export function ServerUnreachable({
  message,
  onRetry,
  retrying = false,
}: ServerUnreachableProps) {
  return (
    <div
      className="p-sm rounded bg-canvas border border-border flex items-center justify-between gap-sm"
      role="alert"
    >
      <div className="flex items-start gap-sm min-w-0">
        <span
          className="w-2 h-2 rounded-full bg-status-error mt-1.5 shrink-0"
          aria-hidden="true"
        />
        <p className="font-body text-body-sm text-on-surface">
          {message || "Can't reach server"}
        </p>
      </div>
      <button
        type="button"
        disabled={retrying}
        onClick={onRetry}
        className="h-7 px-sm rounded bg-surface border border-border-strong font-label text-label-sm text-on-surface hover:bg-surface-elevated focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text disabled:opacity-50 shrink-0 whitespace-nowrap transition-colors duration-state-change ease-state-change"
      >
        {retrying ? 'Retrying...' : 'Retry'}
      </button>
    </div>
  );
}
