import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Search, X } from 'lucide-react';
import { useApp } from '../context/AppContext';
import { StatusIndicator } from './StatusIndicator';
import { ServerUnreachable } from './ServerUnreachable';

export function SearchDialog() {
  const { searchOpen, setSearchOpen, projects, projectsLoading, projectsError, refreshProjects } =
    useApp();
  const [query, setQuery] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();

  useEffect(() => {
    if (searchOpen) {
      setQuery('');
      requestAnimationFrame(() => inputRef.current?.focus());
    }
  }, [searchOpen]);

  const filteredProjects = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return projects;
    return projects.filter(
      (p) =>
        p.name.toLowerCase().includes(q) ||
        (p.source && p.source.toLowerCase().includes(q)) ||
        (p.language && p.language.toLowerCase().includes(q))
    );
  }, [projects, query]);

  if (!searchOpen) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Search projects"
      onClick={(e) => {
        if (e.target === e.currentTarget) setSearchOpen(false);
      }}
      className="fixed inset-0 z-50 flex items-start justify-center pt-[12vh] bg-on-surface/30 p-md"
    >
      <div className="w-[520px] max-w-[calc(100vw-32px)] bg-surface border border-border rounded shadow-sm overflow-hidden flex flex-col">
        <div className="h-11 px-md border-b border-border flex items-center gap-sm">
          <Search
            className="w-4 h-4 text-on-surface-muted shrink-0"
            strokeWidth={1.75}
            aria-hidden="true"
          />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search projects..."
            className="flex-1 bg-transparent font-body text-body-md text-on-surface placeholder-on-surface-muted focus:outline-none"
          />
          <button
            type="button"
            onClick={() => setSearchOpen(false)}
            aria-label="Close search"
            className="w-7 h-7 rounded flex items-center justify-center text-on-surface-muted hover:text-on-surface hover:bg-surface-elevated"
          >
            <X className="w-4 h-4" strokeWidth={1.75} aria-hidden="true" />
          </button>
        </div>

        <div className="max-h-72 overflow-y-auto divide-y divide-border">
          {projectsLoading ? (
            <div className="p-lg text-center font-body text-body-sm text-on-surface-muted">
              Loading projects...
            </div>
          ) : projectsError ? (
            <div className="p-md">
              <ServerUnreachable
                message={projectsError}
                onRetry={() => {
                  void refreshProjects();
                }}
              />
            </div>
          ) : filteredProjects.length === 0 ? (
            <div className="p-lg text-center font-body text-body-sm text-on-surface-muted">
              {query.trim() ? `No projects match "${query}".` : 'No projects found.'}
            </div>
          ) : (
            filteredProjects.map((project) => (
              <button
                key={project.id}
                type="button"
                onClick={() => {
                  setSearchOpen(false);
                  navigate(`/projects?selected=${encodeURIComponent(project.id)}`);
                }}
                className="w-full px-md py-sm flex items-center justify-between gap-md text-left hover:bg-surface-elevated transition-colors duration-state-change ease-state-change focus-visible:outline-none focus-visible:bg-surface-elevated"
              >
                <div className="min-w-0">
                  <div className="font-label text-label-sm text-on-surface truncate">
                    {project.name}
                  </div>
                  {project.source && (
                    <div className="font-mono text-mono-sm text-on-surface-muted truncate">
                      {project.source}
                    </div>
                  )}
                </div>
                {project.status && (
                  <div className="font-body text-body-sm text-on-surface shrink-0">
                    <StatusIndicator label={project.status} />
                  </div>
                )}
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
