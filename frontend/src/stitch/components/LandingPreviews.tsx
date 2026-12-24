import React from 'react';
import { FileCode, FolderOpen } from 'lucide-react';
import { StatusIndicator } from './StatusIndicator';

// Static example data used exclusively for non-interactive previews on the landing page.
// Do not import this file into application screens.

interface PreviewChromeProps {
  title: string;
  subtitle?: string;
  children: React.ReactNode;
}

function ExampleBadge() {
  return (
    <span className="inline-flex items-center px-sm py-xs rounded-sm border border-border bg-surface font-label text-label-sm text-on-surface-muted whitespace-nowrap shrink-0">
      Example
    </span>
  );
}

function PreviewChrome({ title, subtitle, children }: PreviewChromeProps) {
  return (
    <div className="w-full border border-border rounded bg-surface overflow-hidden pointer-events-none select-none">
      <div className="px-md py-sm border-b border-border bg-canvas flex items-center justify-between gap-sm">
        <div className="flex items-center gap-sm min-w-0">
          <span className="font-mono text-mono-sm text-on-surface-muted truncate">
            {subtitle ? `${subtitle} /` : 'example-api /'}
          </span>
          <span className="font-title text-title-md text-on-surface truncate">{title}</span>
        </div>
        <ExampleBadge />
      </div>
      {children}
    </div>
  );
}

const INTELLIGENCE_CATEGORIES = [
  { name: 'All findings', count: 12, active: false },
  { name: 'Architecture', count: 4, active: true },
  { name: 'Endpoints', count: 5, active: false },
  { name: 'Security', count: 2, active: false },
  { name: 'Configuration', count: 1, active: false },
];

const INTELLIGENCE_SNIPPET = [
  { line: 18, code: 'def create_app() -> FastAPI:', highlight: false },
  { line: 19, code: '    app = FastAPI(title="Items API")', highlight: false },
  { line: 20, code: '    app.include_router(health.router)', highlight: false },
  { line: 21, code: '    app.include_router(items.router, prefix="/api/v1")', highlight: true },
  { line: 22, code: '    return app', highlight: false },
];

export function IntelligencePreview() {
  const tabs = ['Overview', 'Intelligence', 'Files', 'Security & tests', 'Assistant'];

  return (
    <div className="w-full border border-border rounded bg-surface overflow-hidden pointer-events-none select-none">
      {/* Header + static tab bar */}
      <div className="px-md pt-sm border-b border-border bg-canvas flex flex-wrap items-center justify-between gap-sm">
        <div className="flex items-center gap-lg min-w-0 overflow-x-auto">
          <span className="font-mono text-mono-sm text-on-surface-muted pb-sm whitespace-nowrap shrink-0">
            example-api
          </span>
          <div className="flex items-center gap-md">
            {tabs.map((tab) => (
              <span
                key={tab}
                className={`pb-sm -mb-px border-b-2 font-label text-label-sm whitespace-nowrap shrink-0 ${
                  tab === 'Intelligence'
                    ? 'border-accent-text text-on-surface'
                    : 'border-transparent text-on-surface-muted'
                }`}
              >
                {tab}
              </span>
            ))}
          </div>
        </div>
        <div className="pb-sm">
          <ExampleBadge />
        </div>
      </div>

      {/* Body: categories + summary & findings */}
      <div className="grid grid-cols-1 md:grid-cols-12">
        <aside className="md:col-span-3 border-b md:border-b-0 md:border-r border-border p-md flex flex-col gap-xs bg-canvas/40">
          <div className="font-label text-label-sm text-on-surface-muted pb-xs">Categories</div>
          {INTELLIGENCE_CATEGORIES.map((category) => (
            <div
              key={category.name}
              className={`h-8 px-sm rounded flex items-center justify-between gap-sm font-label text-label-sm ${
                category.active
                  ? 'bg-accent-soft text-accent-text border border-border'
                  : 'text-on-surface-muted'
              }`}
            >
              <span className="truncate">{category.name}</span>
              <span className="font-mono text-mono-sm shrink-0">{category.count}</span>
            </div>
          ))}
        </aside>

        <div className="md:col-span-9 p-md flex flex-col gap-md min-w-0">
          {/* Architecture summary */}
          <div className="border border-border rounded bg-canvas/50 p-md flex flex-col gap-xs">
            <div className="flex flex-wrap items-center justify-between gap-sm">
              <span className="font-title text-title-md text-on-surface">
                Architecture summary
              </span>
              <span className="font-body text-body-sm text-status-verified-text">
                <StatusIndicator label="Source confirmed" />
              </span>
            </div>
            <p className="font-body text-body-sm text-on-surface-muted">
              FastAPI service exposing versioned HTTP routes from{' '}
              <span className="font-mono text-mono-sm text-on-surface">app/main.py</span>, using a
              scoped PostgreSQL session dependency and a dedicated health endpoint.
            </p>
          </div>

          {/* Findings table with one expanded code snippet */}
          <div className="border border-border rounded bg-surface overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="h-9 border-b border-border bg-canvas font-label text-label-sm text-on-surface-muted">
                  <th className="px-md font-medium whitespace-nowrap">Finding</th>
                  <th className="px-md font-medium whitespace-nowrap">Location</th>
                  <th className="px-md font-medium whitespace-nowrap">Evidence</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border font-body text-body-sm">
                <tr className="h-10 bg-surface-elevated/60">
                  <td className="px-md font-label text-label-sm text-on-surface whitespace-nowrap">
                    Versioned router registration
                  </td>
                  <td className="px-md font-mono text-mono-sm text-on-surface-muted whitespace-nowrap">
                    app/main.py:18–22
                  </td>
                  <td className="px-md text-status-verified-text whitespace-nowrap">
                    <StatusIndicator label="Source confirmed" />
                  </td>
                </tr>
                <tr>
                  <td colSpan={3} className="p-0 bg-code">
                    <div className="py-sm overflow-x-auto font-mono text-mono-sm">
                      {INTELLIGENCE_SNIPPET.map((row) => (
                        <div
                          key={row.line}
                          className={`px-md py-0.5 flex items-baseline gap-md whitespace-pre ${
                            row.highlight ? 'bg-accent-soft/70 text-on-surface' : 'text-on-surface-muted'
                          }`}
                        >
                          <span className="w-6 text-right shrink-0 select-none text-status-muted">
                            {row.line}
                          </span>
                          <span className={row.highlight ? 'text-on-surface' : ''}>{row.code}</span>
                        </div>
                      ))}
                    </div>
                  </td>
                </tr>
                <tr className="h-10">
                  <td className="px-md text-on-surface whitespace-nowrap">
                    Database pool settings
                  </td>
                  <td className="px-md font-mono text-mono-sm text-on-surface-muted whitespace-nowrap">
                    app/db.py:9–14
                  </td>
                  <td className="px-md text-accent-text whitespace-nowrap">
                    <StatusIndicator label="Configuration confirmed" />
                  </td>
                </tr>
                <tr className="h-10">
                  <td className="px-md text-on-surface whitespace-nowrap">
                    Health check response
                  </td>
                  <td className="px-md font-mono text-mono-sm text-on-surface-muted whitespace-nowrap">
                    app/routes/health.py:6–12
                  </td>
                  <td className="px-md text-status-verified-text whitespace-nowrap">
                    <StatusIndicator label="Runtime verified" />
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}

const FILES_TREE = [
  { name: 'app', depth: 0, kind: 'folder-open' as const, active: false },
  { name: 'main.py', depth: 1, kind: 'file' as const, active: false },
  { name: 'db.py', depth: 1, kind: 'file' as const, active: false },
  { name: 'routes', depth: 1, kind: 'folder-open' as const, active: false },
  { name: 'items.py', depth: 2, kind: 'file' as const, active: true },
  { name: 'health.py', depth: 2, kind: 'file' as const, active: false },
  { name: 'Dockerfile', depth: 0, kind: 'file' as const, active: false },
];

const FILES_CODE = [
  { line: 12, code: '@router.get("/items")', highlight: false },
  { line: 13, code: 'def list_items(', highlight: false },
  { line: 14, code: '    limit: int = 20,', highlight: true },
  { line: 15, code: '    db: Session = Depends(get_db),', highlight: true },
  { line: 16, code: '):', highlight: false },
  { line: 17, code: '    return db.query(Item).limit(limit).all()', highlight: false },
];

export function FilesPreview() {
  return (
    <PreviewChrome title="Files">
      <div className="grid grid-cols-1 sm:grid-cols-12">
        {/* File tree */}
        <div className="sm:col-span-4 border-b sm:border-b-0 sm:border-r border-border p-sm bg-canvas/40 flex flex-col gap-0.5">
          {FILES_TREE.map((node) => (
            <div
              key={`${node.depth}-${node.name}`}
              className={`h-7 px-sm rounded-sm flex items-center gap-xs font-mono text-mono-sm ${
                node.depth === 1 ? 'pl-4' : node.depth === 2 ? 'pl-6' : ''
              } ${
                node.active
                  ? 'bg-accent-soft text-accent-text'
                  : 'text-on-surface-muted'
              }`}
            >
              {node.kind === 'folder-open' ? (
                <FolderOpen className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
              ) : (
                <FileCode className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
              )}
              <span className="truncate">{node.name}</span>
            </div>
          ))}
        </div>

        {/* Code preview + linked finding */}
        <div className="sm:col-span-8 flex flex-col min-w-0">
          <div className="px-md py-xs border-b border-border bg-canvas flex flex-wrap items-center justify-between gap-xs font-mono text-mono-sm">
            <span className="text-on-surface">app/routes/items.py</span>
            <span className="text-on-surface-muted">sha256: 4f9c…a18e</span>
          </div>

          <div className="py-sm bg-code overflow-x-auto font-mono text-mono-sm">
            {FILES_CODE.map((row) => (
              <div
                key={row.line}
                className={`px-md py-0.5 flex items-baseline gap-md whitespace-pre ${
                  row.highlight ? 'bg-accent-soft/70 text-on-surface' : 'text-on-surface-muted'
                }`}
              >
                <span className="w-5 text-right shrink-0 text-status-muted">{row.line}</span>
                <span>{row.code}</span>
              </div>
            ))}
          </div>

          <div className="border-t border-border bg-surface px-md py-sm flex flex-col gap-xs">
            <div className="flex flex-wrap items-center justify-between gap-xs">
              <span className="font-label text-label-sm text-on-surface">Linked finding</span>
              <span className="font-body text-body-sm text-status-verified-text">
                <StatusIndicator label="Source confirmed" />
              </span>
            </div>
            <p className="font-body text-body-sm text-on-surface-muted">
              Scoped database session injected on{' '}
              <span className="font-mono text-mono-sm text-on-surface">GET /items</span> at lines
              14–15.
            </p>
          </div>
        </div>
      </div>
    </PreviewChrome>
  );
}

const SECURITY_FINDINGS = [
  {
    check: 'Hardcoded token pattern',
    location: 'app/config.py:22',
    status: 'Warning',
    tone: 'text-status-warning-text',
  },
  {
    check: 'Parameterized query usage',
    location: 'app/routes/items.py:17',
    status: 'Source confirmed',
    tone: 'text-status-verified-text',
  },
  {
    check: 'Unit tests (pytest)',
    location: 'tests/test_items.py',
    status: 'Runtime verified',
    tone: 'text-status-verified-text',
  },
];

const UNAVAILABLE_TOOLS = [
  { tool: 'trivy', reason: 'Binary not installed in scan environment.' },
  { tool: 'bandit', reason: 'Skipped because optional scanner was unavailable.' },
];

export function SecurityTestsPreview() {
  return (
    <PreviewChrome title="Security & tests">
      <div className="p-md flex flex-col gap-md">
        <div className="border border-border rounded bg-surface overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="h-9 border-b border-border bg-canvas font-label text-label-sm text-on-surface-muted">
                <th className="px-md font-medium whitespace-nowrap">Check</th>
                <th className="px-md font-medium whitespace-nowrap">Location</th>
                <th className="px-md font-medium whitespace-nowrap">Result</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border font-body text-body-sm">
              {SECURITY_FINDINGS.map((row) => (
                <tr key={row.check} className="h-10">
                  <td className="px-md text-on-surface whitespace-nowrap">{row.check}</td>
                  <td className="px-md font-mono text-mono-sm text-on-surface-muted whitespace-nowrap">
                    {row.location}
                  </td>
                  <td className={`px-md whitespace-nowrap ${row.tone}`}>
                    <StatusIndicator label={row.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="border border-border rounded bg-canvas/50 p-md flex flex-col gap-sm">
          <div className="flex flex-wrap items-center justify-between gap-xs">
            <span className="font-label text-label-sm text-on-surface">Tools unavailable</span>
            <span className="font-body text-body-sm text-status-error-text">
              <StatusIndicator label="Blocked" />
            </span>
          </div>
          <div className="flex flex-col gap-xs">
            {UNAVAILABLE_TOOLS.map((entry) => (
              <div
                key={entry.tool}
                className="flex flex-wrap items-baseline gap-sm font-body text-body-sm"
              >
                <span className="font-mono text-mono-sm text-on-surface shrink-0">
                  {entry.tool}
                </span>
                <span className="text-on-surface-muted">{entry.reason}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </PreviewChrome>
  );
}

const ASSISTANT_SOURCES = [
  { id: 1, path: 'app/db.py:18–24', status: 'Source confirmed' },
  { id: 2, path: 'app/routes/items.py:14–15', status: 'Source confirmed' },
];

export function AssistantPreview() {
  return (
    <PreviewChrome title="Assistant">
      <div className="p-md flex flex-col gap-md">
        <div className="border border-border rounded bg-canvas/60 px-md py-sm flex flex-col gap-xs">
          <span className="font-label text-label-sm text-on-surface-muted">Question</span>
          <p className="font-body text-body-sm text-on-surface">
            Where is database session cleanup handled after a request finishes?
          </p>
        </div>

        <div className="flex flex-col gap-xs">
          <span className="font-label text-label-sm text-on-surface-muted">Answer</span>
          <p className="font-body text-body-sm text-on-surface leading-relaxed">
            Each request receives a scoped session from{' '}
            <span className="font-mono text-mono-sm">get_db</span>, which yields inside a{' '}
            <span className="font-mono text-mono-sm">try / finally</span> block and calls{' '}
            <span className="font-mono text-mono-sm">session.close()</span> when the route returns{' '}
            <span className="font-mono text-mono-sm text-accent-text">[1]</span>. Handlers wire it
            in through <span className="font-mono text-mono-sm">Depends(get_db)</span>{' '}
            <span className="font-mono text-mono-sm text-accent-text">[2]</span>.
          </p>
        </div>

        <div className="border-t border-border pt-sm flex flex-col gap-xs">
          <span className="font-label text-label-sm text-on-surface-muted">Source citations</span>
          <div className="flex flex-col gap-xs">
            {ASSISTANT_SOURCES.map((source) => (
              <div
                key={source.id}
                className="flex flex-wrap items-center justify-between gap-sm px-sm py-xs rounded-sm border border-border bg-code"
              >
                <span className="inline-flex items-center gap-sm font-mono text-mono-sm text-on-surface">
                  <span className="text-accent-text">[{source.id}]</span>
                  <span>{source.path}</span>
                </span>
                <span className="font-body text-body-sm text-status-verified-text">
                  <StatusIndicator label={source.status} />
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </PreviewChrome>
  );
}
