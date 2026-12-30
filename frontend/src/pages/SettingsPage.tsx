import { useEffect } from 'react';
import { useApp } from '@/stitch/context/AppContext';
import { API_BASE_URL } from '@/stitch/services/api';
import { StatusIndicator } from '@/stitch/components/StatusIndicator';
import { ServerUnreachable } from '@/stitch/components/ServerUnreachable';
import { OllamaModelManager } from '@/modules/settings/OllamaModelManager';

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

      {/* Ollama Model Manager */}
      <OllamaModelManager />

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
    </>
  );
}
