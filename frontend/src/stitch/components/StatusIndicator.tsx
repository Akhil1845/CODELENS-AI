interface StatusIndicatorProps {
  label: string;
}

const dotColorMap: Record<string, string> = {
  'Runtime verified': 'bg-status-verified',
  'Source confirmed': 'bg-status-verified',
  'Configuration confirmed': 'bg-accent',
  Inferred: 'bg-status-warning',
  'Not detected': 'bg-status-muted',
  Blocked: 'bg-status-error',
  Active: 'bg-status-verified',
  Healthy: 'bg-status-verified',
  'Scan warning': 'bg-status-warning',
  Warning: 'bg-status-warning',
  Degraded: 'bg-status-warning',
  Idle: 'bg-status-muted',
  Checking: 'bg-status-muted',
  Unknown: 'bg-status-muted',
  Failed: 'bg-status-error',
  Offline: 'bg-status-error',
  Unreachable: 'bg-status-error',
};

export function StatusIndicator({ label }: StatusIndicatorProps) {
  const dotClass = dotColorMap[label] ?? 'bg-status-muted';
  return (
    <span className="inline-flex items-center gap-sm whitespace-nowrap">
      <span className={`w-2 h-2 rounded-full shrink-0 ${dotClass}`} aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
