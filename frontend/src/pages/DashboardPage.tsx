import { Link } from 'react-router-dom';
import { useApp } from '@/stitch/context/AppContext';
import { StatusIndicator } from '@/stitch/components/StatusIndicator';
import { ServerUnreachable } from '@/stitch/components/ServerUnreachable';

export function DashboardPage() {
  const {
    projects,
    projectsLoading,
    projectsError,
    refreshProjects,
    healthState,
    healthServices,
    healthError,
    refreshHealth,
  } = useApp();

  return (
    <>
      <div className="flex flex-col gap-xs">
        <h1 className="font-title text-title-lg text-on-surface">Dashboard</h1>
        <p className="font-body text-body-md text-on-surface-muted">
          Recent codebase scans and local service status.
        </p>
      </div>

      <section className="flex flex-col gap-sm">
        <div className="flex items-center justify-between">
          <h2 className="font-title text-title-md text-on-surface">Recent projects</h2>
          {!projectsLoading && !projectsError && (
            <span className="font-body text-body-sm text-on-surface-muted tabular-nums">
              {projects.length} {projects.length === 1 ? 'project' : 'projects'}
            </span>
          )}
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

        <div className="border border-border rounded bg-surface overflow-x-auto">
          <table className="w-full text-left border-collapse min-w-[600px]">
            <thead>
              <tr className="h-10 border-b border-border bg-canvas font-label text-label-sm text-on-surface-muted">
                <th className="px-md font-medium">Name</th>
                <th className="px-md font-medium">Source</th>
                <th className="px-md font-medium text-right">Files</th>
                <th className="px-md font-medium">Status</th>
                <th className="px-md font-medium text-right">Last scan</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border font-body text-body-sm">
              {projectsLoading ? (
                <tr className="h-12">
                  <td colSpan={5} className="px-md text-center text-on-surface-muted">
                    Loading projects...
                  </td>
                </tr>
              ) : projectsError ? (
                <tr className="h-12">
                  <td colSpan={5} className="px-md text-center text-on-surface-muted">
                    Unable to load projects.
                  </td>
                </tr>
              ) : projects.length === 0 ? (
                <tr className="h-12">
                  <td colSpan={5} className="px-md text-center text-on-surface-muted">
                    No projects yet.
                  </td>
                </tr>
              ) : (
                projects.map((project) => (
                  <tr
                    key={project.id}
                    className="h-10 hover:bg-surface-elevated transition-colors duration-state-change ease-state-change"
                  >
                    <td className="px-md font-label text-label-sm text-on-surface whitespace-nowrap">
                      <Link
                        to={`/projects?selected=${encodeURIComponent(project.id)}`}
                        className="hover:text-accent-text focus-visible:outline-none focus-visible:underline"
                      >
                        {project.name}
                      </Link>
                    </td>
                    <td className="px-md font-mono text-mono-sm text-on-surface-muted whitespace-nowrap">
                      {project.source ?? '—'}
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
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section className="flex flex-col gap-sm">
        <div className="flex items-center justify-between">
          <h2 className="font-title text-title-md text-on-surface">Service health</h2>
          <Link
            to="/settings#settings-health"
            className="font-body text-body-sm text-accent-text hover:underline"
          >
            View details
          </Link>
        </div>

        {healthState === 'unreachable' && (
          <ServerUnreachable
            message={healthError || "Can't reach server"}
            onRetry={() => {
              void refreshHealth();
            }}
          />
        )}

        <div className="border border-border rounded bg-surface overflow-x-auto">
          <table className="w-full text-left border-collapse min-w-[540px]">
            <thead>
              <tr className="h-10 border-b border-border bg-canvas font-label text-label-sm text-on-surface-muted">
                <th className="px-md font-medium">Service</th>
                <th className="px-md font-medium">Endpoint</th>
                <th className="px-md font-medium">Status</th>
                <th className="px-md font-medium text-right">Response</th>
                <th className="px-md font-medium text-right">Last check</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border font-body text-body-sm">
              {healthServices.map((svc) => (
                <tr key={svc.id} className="h-10">
                  <td className="px-md font-label text-label-sm text-on-surface whitespace-nowrap">
                    {svc.name}
                  </td>
                  <td className="px-md font-mono text-mono-sm text-on-surface-muted whitespace-nowrap">
                    {svc.endpoint ?? '—'}
                  </td>
                  <td className="px-md whitespace-nowrap">
                    <StatusIndicator label={svc.status} />
                  </td>
                  <td className="px-md font-mono text-mono-sm text-on-surface tabular-nums text-right whitespace-nowrap">
                    {typeof svc.latencyMs === 'number' ? `${svc.latencyMs}ms` : '—'}
                  </td>
                  <td className="px-md text-on-surface-muted tabular-nums text-right whitespace-nowrap">
                    {svc.lastCheck ?? '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
