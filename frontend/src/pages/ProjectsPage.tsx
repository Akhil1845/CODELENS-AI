import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useApp } from '@/stitch/context/AppContext';
import { ProjectStatus } from '@/stitch/types';
import { StatusIndicator } from '@/stitch/components/StatusIndicator';
import { ServerUnreachable } from '@/stitch/components/ServerUnreachable';

const statusFilters: ('All' | ProjectStatus)[] = [
  'All',
  'Runtime verified',
  'Source confirmed',
  'Scan warning',
];

export function ProjectsPage() {
  const { projects, projectsLoading, projectsError, refreshProjects, setImportOpen } = useApp();
  const [searchParams, setSearchParams] = useSearchParams();
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<'All' | ProjectStatus>('All');

  const selectedId = searchParams.get('selected');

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

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-md">
        <div className="flex flex-col gap-xs">
          <h1 className="font-title text-title-lg text-on-surface">Projects</h1>
          <p className="font-body text-body-md text-on-surface-muted">
            Tracked repositories and latest verification status.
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

      <div className="flex flex-wrap items-center justify-between gap-sm">
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Filter by name, source, or language..."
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

      <section className="flex flex-col gap-sm">
        <div className="flex items-center justify-between">
          <h2 className="font-title text-title-md text-on-surface">Repositories</h2>
          {!projectsLoading && !projectsError && (
            <span className="font-body text-body-sm text-on-surface-muted tabular-nums">
              {filtered.length} {filtered.length === 1 ? 'project' : 'projects'}
            </span>
          )}
        </div>

        <div className="border border-border rounded bg-surface overflow-x-auto">
          <table className="w-full text-left border-collapse min-w-[680px]">
            <thead>
              <tr className="h-10 border-b border-border bg-canvas font-label text-label-sm text-on-surface-muted">
                <th className="px-md font-medium">Name</th>
                <th className="px-md font-medium">Source</th>
                <th className="px-md font-medium">Language</th>
                <th className="px-md font-medium text-right">Files</th>
                <th className="px-md font-medium">Status</th>
                <th className="px-md font-medium text-right">Last scan</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border font-body text-body-sm">
              {projectsLoading ? (
                <tr>
                  <td colSpan={6} className="px-md py-lg text-center text-on-surface-muted">
                    Loading projects...
                  </td>
                </tr>
              ) : projectsError ? (
                <tr>
                  <td colSpan={6} className="px-md py-lg text-center text-on-surface-muted">
                    Unable to load repositories.
                  </td>
                </tr>
              ) : filtered.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-md py-lg text-center text-on-surface-muted">
                    {projects.length === 0
                      ? 'No repositories imported yet.'
                      : 'No matching repositories found.'}
                  </td>
                </tr>
              ) : (
                filtered.map((project) => {
                  const isSelected = project.id === selectedId;
                  return (
                    <tr
                      key={project.id}
                      onClick={() => setSearchParams({ selected: project.id })}
                      className={`h-10 cursor-pointer transition-colors duration-state-change ease-state-change ${
                        isSelected ? 'bg-surface-elevated' : 'hover:bg-surface-elevated'
                      }`}
                    >
                      <td className="px-md font-label text-label-sm text-on-surface whitespace-nowrap">
                        {project.name}
                      </td>
                      <td className="px-md font-mono text-mono-sm text-on-surface-muted whitespace-nowrap">
                        {project.source ?? '—'}
                      </td>
                      <td className="px-md text-on-surface-muted whitespace-nowrap">
                        {project.language ?? '—'}
                      </td>
                      <td className="px-md font-mono text-mono-sm text-on-surface tabular-nums text-right whitespace-nowrap">
                        {typeof project.files === 'number' ? project.files.toLocaleString() : '—'}
                      </td>
                      <td className="px-md whitespace-nowrap">
                        {project.status ? <StatusIndicator label={project.status} /> : '—'}
                      </td>
                      <td className="px-md text-on-surface-muted tabular-nums text-right whitespace-nowrap">
                        {project.lastScan ?? '—'}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>

      {selectedProject && (
        <section className="border border-border rounded bg-surface p-md flex flex-col gap-sm">
          <div className="flex items-center justify-between gap-sm">
            <div>
              <h3 className="font-title text-title-md text-on-surface">
                {selectedProject.name}
              </h3>
              {selectedProject.source && (
                <p className="font-mono text-mono-sm text-on-surface-muted">
                  {selectedProject.source}
                </p>
              )}
            </div>
            <div className="flex items-center gap-sm">
              <Link
                to={`/projects/${selectedProject.id}`}
                className="h-7 px-sm rounded bg-accent text-on-accent font-label text-label-sm hover:bg-accent-hover inline-flex items-center whitespace-nowrap"
              >
                Open workspace
              </Link>
              <button
                type="button"
                onClick={() => setSearchParams({})}
                className="h-7 px-sm rounded bg-surface border border-border-strong font-label text-label-sm text-on-surface hover:bg-surface-elevated"
              >
                Close
              </button>
            </div>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-md pt-sm border-t border-border font-body text-body-sm">
            <div>
              <div className="text-on-surface-muted">Branch</div>
              <div className="font-mono text-mono-sm text-on-surface">
                {selectedProject.branch ?? '—'}
              </div>
            </div>
            <div>
              <div className="text-on-surface-muted">Language</div>
              <div className="text-on-surface">{selectedProject.language ?? '—'}</div>
            </div>
            <div>
              <div className="text-on-surface-muted">Indexed files</div>
              <div className="font-mono text-mono-sm text-on-surface tabular-nums">
                {typeof selectedProject.files === 'number'
                  ? selectedProject.files.toLocaleString()
                  : '—'}
              </div>
            </div>
            <div>
              <div className="text-on-surface-muted">Status</div>
              <div className="text-on-surface">
                {selectedProject.status ? (
                  <StatusIndicator label={selectedProject.status} />
                ) : (
                  '—'
                )}
              </div>
            </div>
          </div>
        </section>
      )}
    </>
  );
}
