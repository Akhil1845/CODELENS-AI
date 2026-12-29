import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useApp } from '@/stitch/context/AppContext';
import { ProjectStatus } from '@/stitch/types';
import { StatusIndicator } from '@/stitch/components/StatusIndicator';
import { ServerUnreachable } from '@/stitch/components/ServerUnreachable';
import { codelensApi } from '@/services/api';

const statusFilters: ('All' | ProjectStatus)[] = [
  'All',
  'Runtime verified',
  'Source confirmed',
  'Scan warning',
];

interface AuditFindingItem {
  id: string;
  title: string;
  severity: string;
  file_path: string;
  line_number?: number | null;
  description: string;
  solved: boolean;
  agentNote?: string;
}

interface ScannedProjectReport {
  projectId: string;
  scannedAt: string;
  findings: AuditFindingItem[];
  summary: string;
}

export function ProjectsPage() {
  const { projects, projectsLoading, projectsError, refreshProjects, setImportOpen } = useApp();
  const [searchParams, setSearchParams] = useSearchParams();
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<'All' | ProjectStatus>('All');

  const [scanTargetId, setScanTargetId] = useState('');
  const [scanWithAgents, setScanWithAgents] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [scanError, setScanError] = useState<string | null>(null);
  const [reportsMap, setReportsMap] = useState<Record<string, ScannedProjectReport>>({});
  const [solvingId, setSolvingId] = useState<string | null>(null);
  const [solvingAll, setSolvingAll] = useState(false);

  const selectedId = searchParams.get('selected');
  const activeScanProjectId = scanTargetId || projects[0]?.id || '';

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return projects.filter((p) => {
      const matchesStatus = statusFilter === 'All' || p.status === statusFilter;
      const matchesQuery =
        !q ||
        p.name.toLowerCase().includes(q) ||
        (p.source && p.source.toLowerCase().includes(q)) ||
        (p.language && p.language.toLowerCase().includes(q));
      return matchesStatus && matchesQuery;
    });
  }, [projects, query, statusFilter]);

  const selectedProject = useMemo(
    () => projects.find((p) => p.id === selectedId) ?? null,
    [projects, selectedId]
  );

  const selectedReport = selectedProject ? reportsMap[selectedProject.id] ?? null : null;

  const handleImmediateScan = async () => {
    if (!activeScanProjectId) return;
    setScanning(true);
    setScanError(null);
    try {
      const [secReport, intelReport] = await Promise.all([
        codelensApi.scanSecurity(activeScanProjectId),
        codelensApi.analyzeIntelligence(activeScanProjectId),
      ]);
      if (scanWithAgents) {
        await codelensApi
          .runAgents({
            project_id: activeScanProjectId,
            instruction: 'Audit project for security, bugs, and code quality issues',
            workflow_name: 'security_audit',
          })
          .catch(() => null);
      }

      const rawFindings: AuditFindingItem[] = (secReport.findings ?? []).map((f, idx) => ({
        id: f.id || `finding-${idx + 1}`,
        title: f.title,
        severity: f.severity,
        file_path: f.file_path ?? 'workspace',
        line_number: f.line_start ?? null,
        description: f.recommendation || f.description || f.category,
        solved: false,
      }));

      setReportsMap((prev) => ({
        ...prev,
        [activeScanProjectId]: {
          projectId: activeScanProjectId,
          scannedAt: new Date().toLocaleTimeString(),
          findings: rawFindings,
          summary: intelReport.architecture_summary || `Scanned ${rawFindings.length} finding(s).`,
        },
      }));
      setSearchParams({ selected: activeScanProjectId });
    } catch (err) {
      setScanError(err instanceof Error ? err.message : 'Scan failed');
    } finally {
      setScanning(false);
    }
  };

  const handleSolveFinding = async (projectId: string, finding: AuditFindingItem) => {
    setSolvingId(finding.id);
    setScanError(null);
    try {
      const res = await codelensApi.runAgents({
        project_id: projectId,
        instruction: `Fix ${finding.title} in ${finding.file_path}: ${finding.description}`,
        workflow_name: 'bug_fix',
      });
      setReportsMap((prev) => {
        const rep = prev[projectId];
        if (!rep) return prev;
        return {
          ...prev,
          [projectId]: {
            ...rep,
            findings: rep.findings.map((item) =>
              item.id === finding.id
                ? { ...item, solved: true, agentNote: res.summary || 'Agent fix proposed' }
                : item
            ),
          },
        };
      });
    } catch (err) {
      setScanError(err instanceof Error ? err.message : 'Agent solve failed');
    } finally {
      setSolvingId(null);
    }
  };

  const handleSolveAll = async (projectId: string) => {
    const rep = reportsMap[projectId];
    if (!rep) return;
    const openFindings = rep.findings.filter((f) => !f.solved);
    if (openFindings.length === 0) return;
    setSolvingAll(true);
    setScanError(null);
    try {
      const res = await codelensApi.runAgents({
        project_id: projectId,
        instruction: `Resolve all ${openFindings.length} open findings: ${openFindings
          .slice(0, 8)
          .map((f) => f.title)
          .join('; ')}`,
        workflow_name: 'bug_fix',
      });
      setReportsMap((prev) => {
        const cur = prev[projectId];
        if (!cur) return prev;
        return {
          ...prev,
          [projectId]: {
            ...cur,
            findings: cur.findings.map((item) => ({
              ...item,
              solved: true,
              agentNote: item.agentNote || res.summary || 'Resolved by agent batch',
            })),
          },
        };
      });
    } catch (err) {
      setScanError(err instanceof Error ? err.message : 'Solve All failed');
    } finally {
      setSolvingAll(false);
    }
  };

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-md">
        <div className="flex flex-col gap-xs">
          <h1 className="font-title text-title-lg text-on-surface">Project / Audit</h1>
          <p className="font-body text-body-md text-on-surface-muted">
            Run immediate project scans, review audit history, and resolve findings with AI agents.
          </p>
        </div>

        <button
          type="button"
          onClick={() => setImportOpen(true)}
          className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text transition-colors duration-state-change ease-state-change"
        >
          Import project
        </button>
      </div>

      {/* Immediate Project Scan */}
      <section className="border border-border rounded bg-surface p-md flex flex-col gap-sm">
        <div className="flex flex-wrap items-center justify-between gap-sm">
          <div>
            <h2 className="font-title text-title-md text-on-surface">Immediate Project Scan</h2>
            <p className="font-body text-body-sm text-on-surface-muted">
              Select a repository and run Security + Intelligence + Agent audit immediately.
            </p>
          </div>
          <label className="inline-flex items-center gap-xs font-body text-body-sm text-on-surface-muted">
            <input
              type="checkbox"
              checked={scanWithAgents}
              onChange={(e) => setScanWithAgents(e.target.checked)}
            />
            Scan using AI Agents
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-sm">
          <select
            aria-label="Immediate scan project"
            disabled={projects.length === 0 || scanning}
            value={activeScanProjectId}
            onChange={(e) => setScanTargetId(e.target.value)}
            className="flex-1 min-w-[220px] h-9 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface disabled:opacity-50"
          >
            {projects.length === 0 ? (
              <option value="">Import a project first...</option>
            ) : (
              projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.source})
                </option>
              ))
            )}
          </select>
          <button
            type="button"
            disabled={!activeScanProjectId || scanning}
            onClick={() => {
              void handleImmediateScan();
            }}
            className="h-9 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover disabled:opacity-50 whitespace-nowrap"
          >
            {scanning ? 'Scanning...' : 'Scan Project Now'}
          </button>
        </div>

        {scanError && (
          <p className="font-body text-body-sm text-status-error-text" role="alert">
            {scanError}
          </p>
        )}
      </section>

      <div className="flex flex-wrap items-center justify-between gap-sm">
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Filter scanned history by name, source, or language..."
          aria-label="Filter projects"
          className="h-8 w-full sm:w-72 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface placeholder-on-surface-muted focus:border-accent-text focus:ring-1 focus:ring-accent-text"
        />

        <div className="flex flex-wrap items-center gap-xs" role="group" aria-label="Status filter">
          {statusFilters.map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => setStatusFilter(st)}
              className={`h-8 px-sm rounded font-label text-label-sm border whitespace-nowrap transition-colors duration-state-change ease-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text ${
                statusFilter === st
                  ? 'bg-accent-soft text-accent-text border-border'
                  : 'bg-surface text-on-surface-muted border-border hover:bg-surface-elevated hover:text-on-surface'
              }`}
            >
              {st}
            </button>
          ))}
        </div>
      </div>

      {projectsError && (
        <ServerUnreachable
          message={projectsError}
          onRetry={() => {
            void refreshProjects();
          }}
          retrying={projectsLoading}
        />
      )}

      {/* History of Scanned Projects */}
      <section className="flex flex-col gap-sm">
        <div className="flex items-center justify-between">
          <h2 className="font-title text-title-md text-on-surface">Scanned Project History</h2>
          {!projectsLoading && !projectsError && (
            <span className="font-body text-body-sm text-on-surface-muted tabular-nums">
              {filtered.length} {filtered.length === 1 ? 'project' : 'projects'}
            </span>
          )}
        </div>

        <div className="border border-border rounded bg-surface overflow-x-auto">
          <table className="w-full text-left border-collapse min-w-[740px]">
            <thead>
              <tr className="h-10 border-b border-border bg-canvas font-label text-label-sm text-on-surface-muted">
                <th className="px-md font-medium">Name</th>
                <th className="px-md font-medium">Source</th>
                <th className="px-md font-medium text-right">Errors</th>
                <th className="px-md font-medium text-right">Solved</th>
                <th className="px-md font-medium text-right">Remaining</th>
                <th className="px-md font-medium">Status</th>
                <th className="px-md font-medium text-right">Last scan</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border font-body text-body-sm">
              {projectsLoading ? (
                <tr>
                  <td colSpan={7} className="px-md py-lg text-center text-on-surface-muted">
                    Loading projects...
                  </td>
                </tr>
              ) : projectsError ? (
                <tr>
                  <td colSpan={7} className="px-md py-lg text-center text-on-surface-muted">
                    Unable to load repositories.
                  </td>
                </tr>
              ) : filtered.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-md py-lg text-center text-on-surface-muted">
                    {projects.length === 0
                      ? 'No repositories imported yet.'
                      : 'No matching repositories found.'}
                  </td>
                </tr>
              ) : (
                filtered.map((proj) => {
                  const isSelected = selectedProject?.id === proj.id;
                  const rep = reportsMap[proj.id];
                  const totalErr = rep ? rep.findings.length : null;
                  const solvedCount = rep ? rep.findings.filter((f) => f.solved).length : null;
                  const remainingCount =
                    totalErr !== null && solvedCount !== null ? totalErr - solvedCount : null;
                  return (
                    <tr
                      key={proj.id}
                      className={`h-12 transition-colors duration-state-change ease-state-change ${
                        isSelected ? 'bg-accent-soft' : 'hover:bg-surface-elevated'
                      }`}
                    >
                      <td className="px-md whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => setSearchParams({ selected: proj.id })}
                          className="font-label text-label-sm text-accent-text hover:underline"
                        >
                          {proj.name}
                        </button>
                      </td>
                      <td className="px-md text-on-surface-muted">{proj.source}</td>
                      <td className="px-md font-mono text-mono-sm text-on-surface tabular-nums text-right">
                        {totalErr ?? '—'}
                      </td>
                      <td className="px-md font-mono text-mono-sm text-status-success-text tabular-nums text-right">
                        {solvedCount ?? '—'}
                      </td>
                      <td className="px-md font-mono text-mono-sm text-status-warning-text tabular-nums text-right">
                        {remainingCount ?? '—'}
                      </td>
                      <td className="px-md whitespace-nowrap">
                        <StatusIndicator label={proj.status ?? 'Idle'} />
                      </td>
                      <td className="px-md text-on-surface-muted tabular-nums text-right whitespace-nowrap">
                        {rep?.scannedAt ?? proj.lastScan ?? '—'}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* Full Scanned Report Drawer */}
      {selectedProject && (
        <section className="border border-border rounded bg-surface p-md flex flex-col gap-md">
          <div className="flex flex-wrap items-start justify-between gap-sm border-b border-border pb-sm">
            <div>
              <h3 className="font-title text-title-md text-on-surface">
                Full Scanned Report: {selectedProject.name}
              </h3>
              <p className="font-body text-body-sm text-on-surface-muted">
                {selectedReport
                  ? `${selectedReport.findings.length} total errors · ${
                      selectedReport.findings.filter((f) => f.solved).length
                    } solved · ${
                      selectedReport.findings.filter((f) => !f.solved).length
                    } remaining`
                  : 'Click "Scan Project Now" above to generate a full audit report for this repository.'}
              </p>
            </div>
            <div className="flex items-center gap-xs">
              {selectedReport && selectedReport.findings.some((f) => !f.solved) && (
                <button
                  type="button"
                  disabled={solvingAll}
                  onClick={() => {
                    void handleSolveAll(selectedProject.id);
                  }}
                  className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-sm hover:bg-accent-hover disabled:opacity-50"
                >
                  {solvingAll ? 'Solving All...' : 'Solve All'}
                </button>
              )}
              <Link
                to={`/projects/${selectedProject.id}`}
                className="h-8 px-md inline-flex items-center rounded border border-border-strong bg-surface hover:bg-surface-elevated font-label text-label-sm text-on-surface"
              >
                Open Workspace
              </Link>
              <button
                type="button"
                onClick={() => setSearchParams({})}
                className="h-8 px-sm rounded border border-border bg-surface text-on-surface-muted hover:text-on-surface font-label text-label-sm"
              >
                Close
              </button>
            </div>
          </div>

          {selectedReport ? (
            selectedReport.findings.length === 0 ? (
              <p className="font-body text-body-sm text-status-success-text">
                No security or quality errors detected in this scan.
              </p>
            ) : (
              <div className="space-y-2">
                {selectedReport.findings.map((finding) => (
                  <div
                    key={finding.id}
                    className="rounded border border-border bg-canvas p-sm flex flex-wrap items-center justify-between gap-sm text-xs"
                  >
                    <div className="min-w-0 flex-1 space-y-0.5">
                      <div className="flex flex-wrap items-center gap-xs">
                        <span className="px-1.5 py-0.5 rounded bg-accent-soft text-accent-text font-mono uppercase">
                          {finding.severity}
                        </span>
                        <span className="font-label text-label-sm text-on-surface">
                          {finding.title}
                        </span>
                        <span className="font-mono text-on-surface-muted">
                          {finding.file_path}
                          {finding.line_number ? `:${finding.line_number}` : ''}
                        </span>
                      </div>
                      <p className="text-on-surface-muted">{finding.description}</p>
                      {finding.agentNote && (
                        <p className="text-status-success-text font-mono">{finding.agentNote}</p>
                      )}
                    </div>
                    {finding.solved ? (
                      <span className="px-sm py-1 rounded bg-status-success-bg text-status-success-text font-label text-label-sm">
                        Solved
                      </span>
                    ) : (
                      <button
                        type="button"
                        disabled={solvingId === finding.id || solvingAll}
                        onClick={() => {
                          void handleSolveFinding(selectedProject.id, finding);
                        }}
                        className="h-7 px-sm rounded bg-accent text-on-accent font-label text-label-sm hover:bg-accent-hover disabled:opacity-50"
                      >
                        {solvingId === finding.id ? 'Solving...' : 'Solve'}
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )
          ) : null}
        </section>
      )}
    </>
  );
}
