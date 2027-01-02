import type { IdeFinding } from './client';

export type DiagnosticLevel = 'error' | 'warning' | 'info';

export interface MappedDiagnostic {
  filePath: string;
  lineIndex: number; // 0-based
  level: DiagnosticLevel;
  message: string;
}

export function severityToLevel(severity: string): DiagnosticLevel {
  const norm = severity.trim().toLowerCase();
  if (norm === 'critical' || norm === 'high' || norm === 'error') {
    return 'error';
  }
  if (norm === 'medium' || norm === 'warning') {
    return 'warning';
  }
  return 'info';
}

export function mapFindingsToDiagnostics(
  findings: IdeFinding[],
  fallbackFilePath?: string
): MappedDiagnostic[] {
  const items: MappedDiagnostic[] = [];
  for (const f of findings) {
    const filePath = (f.file_path || fallbackFilePath || '').trim();
    if (!filePath) continue;
    const rawLine = typeof f.line_number === 'number' && f.line_number > 0 ? f.line_number : 1;
    const remediation = f.remediation ? ` — Fix: ${f.remediation}` : '';
    items.push({
      filePath,
      lineIndex: rawLine - 1,
      level: severityToLevel(f.severity || 'info'),
      message: `[CodeLens ${f.severity || 'info'}] ${f.title}${remediation}`,
    });
  }
  return items;
}
