import { useEffect, useState } from 'react';
import { useApp } from '@/stitch/context/AppContext';
import {
  API_BASE_URL,
  downloadAuditExport,
  fetchAuditLogs,
  fetchMyQuotas,
} from '@/stitch/services/api';
import { AuditLogItem, QuotaItem } from '@/stitch/types';
import { StatusIndicator } from '@/stitch/components/StatusIndicator';
import { ServerUnreachable } from '@/stitch/components/ServerUnreachable';

export function SettingsPage() {
  const {
    user,
    openSignInDialog,
    signOut,
    healthState,
    healthServices,
    healthError,
    refreshHealth,
  } = useApp();

  const [quotas, setQuotas] = useState<QuotaItem[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogItem[]>([]);
  const [exporting, setExporting] = useState(false);

  useEffect(() => {
    if (!user) {
      setQuotas([]);
      setAuditLogs([]);
      return;
    }
    void fetchMyQuotas().then(setQuotas).catch(() => setQuotas([]));
    void fetchAuditLogs().then(setAuditLogs).catch(() => setAuditLogs([]));
  }, [user]);

  useEffect(() => {
    if (window.location.hash === '#settings-health') {
      const target = document.getElementById('settings-health');
      target?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }, []);

  return (
    <>
      <div className="flex flex-col gap-xs">
        <h1 className="font-title text-title-lg text-on-surface">Settings</h1>
        <p className="font-body text-body-md text-on-surface-muted">
          Account session details, API endpoint configuration, and local service health.
        </p>
      </div>

      {/* Account */}
      <section className="border border-border rounded bg-surface p-md flex flex-col gap-md">
        <div className="flex flex-wrap items-center justify-between gap-sm">
          <div>
            <h2 className="font-title text-title-md text-on-surface">Account</h2>
            <p className="font-body text-body-sm text-on-surface-muted mt-xs">
              {user
                ? `Signed in as ${user.name} (${user.email}).`
                : 'Currently signed out. Sign in to manage workspace settings.'}
            </p>
          </div>
          <div className="flex items-center gap-sm">
            {user ? (
              <>
                <button
                  type="button"
                  onClick={() => openSignInDialog('signin')}
                  className="h-8 px-md rounded bg-surface border border-border-strong font-label text-label-md text-on-surface hover:bg-surface-elevated whitespace-nowrap"
                >
                  Switch account
                </button>
                <button
                  type="button"
                  onClick={() => {
                    void signOut();
                  }}
                  className="h-8 px-md rounded bg-surface border border-border-strong font-label text-label-md text-on-surface hover:bg-surface-elevated whitespace-nowrap"
                >
                  Sign out
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={() => openSignInDialog('signin')}
                className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover whitespace-nowrap"
              >
                Sign in
              </button>
            )}
          </div>
        </div>
      </section>

      {/* API Configuration */}
      <section className="border border-border rounded bg-surface p-md flex flex-col gap-sm">
        <h2 className="font-title text-title-md text-on-surface">Backend service</h2>
        <p className="font-body text-body-sm text-on-surface-muted">
          This client connects to the existing FastAPI service under the configured base URL below.
        </p>
        <div className="h-8 px-sm rounded bg-code border border-border font-mono text-mono-sm text-on-surface flex items-center w-full max-w-[448px]">
          {API_BASE_URL}
        </div>
      </section>

      {/* Service Health */}
      <section id="settings-health" className="flex flex-col gap-sm">
        <div className="flex items-center justify-between gap-sm">
          <h2 className="font-title text-title-md text-on-surface">Service health</h2>
          <button
            type="button"
            disabled={healthState === 'loading'}
            onClick={() => {
              void refreshHealth();
            }}
            className="h-7 px-sm rounded bg-surface border border-border-strong font-label text-label-sm text-on-surface hover:bg-surface-elevated disabled:opacity-50 whitespace-nowrap"
          >
            {healthState === 'loading' ? 'Checking...' : 'Check status'}
          </button>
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
          <table className="w-full text-left border-collapse min-w-[560px]">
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

      {user && (
        <>
          {/* Usage Quotas */}
          <section className="flex flex-col gap-sm">
            <h2 className="font-title text-title-md text-on-surface">Usage quotas</h2>
            {quotas.length === 0 ? (
              <p className="font-body text-body-sm text-on-surface-muted">
                No custom quotas configured yet.
              </p>
            ) : (
              <div className="border border-border rounded bg-surface overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="h-9 border-b border-border bg-canvas font-label text-label-sm text-on-surface-muted">
                      <th className="px-md font-medium">Metric</th>
                      <th className="px-md font-medium">Scope</th>
                      <th className="px-md font-medium text-right">Used</th>
                      <th className="px-md font-medium text-right">Limit</th>
                      <th className="px-md font-medium text-right">Remaining</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border font-body text-body-sm">
                    {quotas.map((q) => (
                      <tr key={q.id} className="h-9">
                        <td className="px-md font-mono text-mono-sm text-on-surface">{q.metric}</td>
                        <td className="px-md text-on-surface-muted">{q.scope}</td>
                        <td className="px-md font-mono text-right">{q.usedValue}</td>
                        <td className="px-md font-mono text-right">{q.limitValue}</td>
                        <td className="px-md font-mono text-right text-accent-text">
                          {q.remainingValue}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Audit Trail & Export */}
          <section className="flex flex-col gap-sm">
            <div className="flex flex-wrap items-center justify-between gap-sm">
              <h2 className="font-title text-title-md text-on-surface">Audit trail</h2>
              <div className="flex items-center gap-xs">
                <button
                  type="button"
                  disabled={exporting}
                  onClick={() => {
                    setExporting(true);
                    void downloadAuditExport('json').finally(() => setExporting(false));
                  }}
                  className="h-7 px-sm rounded bg-surface border border-border-strong font-label text-label-sm text-on-surface hover:bg-surface-elevated disabled:opacity-50"
                >
                  Export JSON
                </button>
                <button
                  type="button"
                  disabled={exporting}
                  onClick={() => {
                    setExporting(true);
                    void downloadAuditExport('csv').finally(() => setExporting(false));
                  }}
                  className="h-7 px-sm rounded bg-surface border border-border-strong font-label text-label-sm text-on-surface hover:bg-surface-elevated disabled:opacity-50"
                >
                  Export CSV
                </button>
              </div>
            </div>
            <div className="border border-border rounded bg-surface overflow-x-auto max-h-64">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="h-9 border-b border-border bg-canvas font-label text-label-sm text-on-surface-muted">
                    <th className="px-md font-medium">Action</th>
                    <th className="px-md font-medium">Resource</th>
                    <th className="px-md font-medium">Actor</th>
                    <th className="px-md font-medium text-right">Time</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border font-body text-body-sm">
                  {auditLogs.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="px-md py-md text-center text-on-surface-muted">
                        No audit events recorded yet.
                      </td>
                    </tr>
                  ) : (
                    auditLogs.slice(0, 50).map((log) => (
                      <tr key={log.id} className="h-9">
                        <td className="px-md font-mono text-mono-sm text-on-surface">{log.action}</td>
                        <td className="px-md text-on-surface-muted">
                          {log.resourceType}
                          {log.resourceId ? `:${log.resourceId}` : ''}
                        </td>
                        <td className="px-md font-mono text-mono-sm text-on-surface-muted">
                          {log.actorId ?? '—'}
                        </td>
                        <td className="px-md text-on-surface-muted text-right whitespace-nowrap">
                          {log.createdAt ? new Date(log.createdAt).toLocaleString() : '—'}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          {/* IDE Integration */}
          <section className="flex flex-col gap-sm">
            <h2 className="font-title text-title-md text-on-surface">IDE Integration (VS Code)</h2>
            <div className="border border-border rounded bg-surface p-md flex flex-col gap-xs">
              <p className="font-body text-body-sm text-on-surface">
                Connect the CodeLens AI VS Code extension (<code className="font-mono">vscode-extension/</code>) to{' '}
                <code className="font-mono">codelens.apiBaseUrl</code> for inline security diagnostics, code explanations, and approval-gated patch application.
              </p>
              <p className="font-mono text-mono-sm text-on-surface-muted">
                Commands: CodeLens AI: Sign In · Select Project · Analyze Project · Scan Security · Explain Selected Code · Propose &amp; Apply Fix
              </p>
            </div>
          </section>
        </>
      )}
    </>
  );
}
