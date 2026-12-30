import { useEffect, useState } from 'react';
import { codelensApi } from '@/services/api';
import { useApp } from '@/stitch/context/AppContext';
import {
  API_BASE_URL,
  createFeatureFlag,
  deleteFeatureFlag,
  downloadAuditExport,
  fetchAuditLogs,
  fetchFeatureFlags,
  fetchMyQuotas,
  toggleFeatureFlag,
  type FeatureFlagItem,
} from '@/stitch/services/api';
import { AuditLogItem, QuotaItem } from '@/stitch/types';
import { StatusIndicator } from '@/stitch/components/StatusIndicator';
import { ServerUnreachable } from '@/stitch/components/ServerUnreachable';
import {
  getStoredLocale,
  LOCALE_LABELS,
  setStoredLocale,
  t,
  type SupportedLocale,
} from '@/stitch/i18n';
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

  const [quotas, setQuotas] = useState<QuotaItem[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogItem[]>([]);
  const [flags, setFlags] = useState<FeatureFlagItem[]>([]);
  const [flagKey, setFlagKey] = useState('');
  const [flagEnv, setFlagEnv] = useState<'development' | 'staging' | 'production'>('development');
  const [locale, setLocale] = useState<SupportedLocale>(() => getStoredLocale());
  const [exporting, setExporting] = useState(false);
  const [siemProvider, setSiemProvider] = useState<'webhook' | 'splunk' | 'datadog'>('webhook');
  const [siemUrl, setSiemUrl] = useState('');
  const [siemToken, setSiemToken] = useState('');
  const [siemEnabled, setSiemEnabled] = useState(true);
  const [siemStatus, setSiemStatus] = useState<string | null>(null);
  const [webhooks, setWebhooks] = useState<
    Array<{ id: string; name: string; target_url: string; masked_secret: string }>
  >([]);
  const [whName, setWhName] = useState('');
  const [whUrl, setWhUrl] = useState('');
  const [planTier, setPlanTier] = useState<'free' | 'pro' | 'enterprise'>('free');
  const [revShare, setRevShare] = useState<number>(70);
  const [soc2Summary, setSoc2Summary] = useState<string | null>(null);

  useEffect(() => {
    if (!user) {
      setQuotas([]);
      setAuditLogs([]);
      setFlags([]);
      return;
    }
    void fetchMyQuotas().then(setQuotas).catch(() => setQuotas([]));
    void fetchAuditLogs().then(setAuditLogs).catch(() => setAuditLogs([]));
    void fetchFeatureFlags().then(setFlags).catch(() => setFlags([]));
    void codelensApi.listWebhooks().then(setWebhooks).catch(() => setWebhooks([]));
    void codelensApi
      .getSubscription()
      .then((sub) => {
        if (sub.plan_tier === 'pro' || sub.plan_tier === 'enterprise' || sub.plan_tier === 'free') {
          setPlanTier(sub.plan_tier);
        }
        setRevShare(sub.marketplace_rev_share_pct);
      })
      .catch(() => undefined);
    if (user.role === 'admin') {
      void codelensApi
        .getSiemConfig()
        .then((cfg) => {
          if (cfg.configured) {
            if (cfg.provider === 'splunk' || cfg.provider === 'datadog' || cfg.provider === 'webhook') {
              setSiemProvider(cfg.provider);
            }
            setSiemUrl(cfg.endpoint_url ?? '');
            setSiemEnabled(Boolean(cfg.enabled));
            setSiemStatus(cfg.last_delivery_status ?? 'configured');
          }
        })
        .catch(() => setSiemStatus(null));
    }
  }, [user]);

  useEffect(() => {
    if (window.location.hash === '#settings-health') {
      const target = document.getElementById('settings-health');
      target?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }, []);

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-sm">
        <div className="flex flex-col gap-xs">
          <h1 className="font-title text-title-lg text-on-surface">{t(locale, 'settings_title')}</h1>
          <p className="font-body text-body-md text-on-surface-muted">
            Account session details, API endpoint configuration, and local service health.
          </p>
        </div>
        <div className="flex items-center gap-xs">
          <label htmlFor="settings-locale" className="font-label text-label-sm text-on-surface-muted">
            {t(locale, 'language_label')}
          </label>
          <select
            id="settings-locale"
            value={locale}
            onChange={(e) => {
              const next = e.target.value as SupportedLocale;
              setLocale(next);
              setStoredLocale(next);
            }}
            className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface"
          >
            {(Object.keys(LOCALE_LABELS) as SupportedLocale[]).map((code) => (
              <option key={code} value={code}>
                {LOCALE_LABELS[code]}
              </option>
            ))}
          </select>
        </div>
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

          {/* Enterprise SIEM Log Streaming (Admin-only) */}
          {user.role === 'admin' && (
            <section className="flex flex-col gap-sm">
              <div className="flex flex-wrap items-center justify-between gap-sm">
                <h2 className="font-title text-title-md text-on-surface">
                  Enterprise SIEM Log Streaming
                </h2>
                {siemStatus && (
                  <span className="font-mono text-mono-sm text-on-surface-muted">
                    Status: {siemStatus}
                  </span>
                )}
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void codelensApi
                    .upsertSiemConfig({
                      provider: siemProvider,
                      endpoint_url: siemUrl.trim(),
                      bearer_token: siemToken.trim() || undefined,
                      enabled: siemEnabled,
                    })
                    .then(() => {
                      setSiemToken('');
                      setSiemStatus('saved');
                    })
                    .catch((err) =>
                      setSiemStatus(err instanceof Error ? err.message : 'failed')
                    );
                }}
                className="border border-border rounded bg-surface p-md flex flex-wrap items-center gap-sm"
              >
                <select
                  value={siemProvider}
                  onChange={(e) =>
                    setSiemProvider(e.target.value as 'webhook' | 'splunk' | 'datadog')
                  }
                  className="h-8 px-xs rounded bg-canvas border border-border font-body text-body-sm text-on-surface"
                >
                  <option value="webhook">Webhook</option>
                  <option value="splunk">Splunk HEC</option>
                  <option value="datadog">Datadog Logs</option>
                </select>
                <input
                  type="url"
                  required
                  value={siemUrl}
                  onChange={(e) => setSiemUrl(e.target.value)}
                  placeholder="https://http-intake.logs.datadoghq.com/api/v2/logs"
                  className="h-8 px-sm rounded bg-canvas border border-border font-mono text-mono-sm text-on-surface flex-1 min-w-[240px]"
                />
                <input
                  type="password"
                  value={siemToken}
                  onChange={(e) => setSiemToken(e.target.value)}
                  placeholder="Bearer token (encrypted in Vault)"
                  className="h-8 px-sm rounded bg-canvas border border-border font-mono text-mono-sm text-on-surface w-56"
                />
                <label className="flex items-center gap-1.5 text-body-sm text-on-surface">
                  <input
                    type="checkbox"
                    checked={siemEnabled}
                    onChange={(e) => setSiemEnabled(e.target.checked)}
                  />
                  Enabled
                </label>
                <button
                  type="submit"
                  className="h-8 px-sm rounded bg-accent text-on-accent font-label text-label-sm"
                >
                  Save SIEM
                </button>
                <button
                  type="button"
                  onClick={() => {
                    void codelensApi
                      .testSiemDelivery()
                      .then((res) => setSiemStatus(`${res.status} (${res.delivered ? 'ok' : 'failed'})`))
                      .catch(() => setSiemStatus('test failed'));
                  }}
                  className="h-8 px-sm rounded border border-border-strong bg-canvas text-on-surface font-label text-label-sm"
                >
                  Test Delivery
                </button>
              </form>
            </section>
          )}

          {/* Billing & Marketplace Revenue Share */}
          <section className="flex flex-col gap-sm">
            <div className="flex flex-wrap items-center justify-between gap-sm">
              <h2 className="font-title text-title-md text-on-surface">
                Billing &amp; Marketplace Revenue Share
              </h2>
              <span className="font-mono text-mono-sm text-on-surface-muted">
                Plan: {planTier.toUpperCase()} · Author Split: {revShare}% / {100 - revShare}%
              </span>
            </div>
            <div className="border border-border rounded bg-surface p-md flex flex-wrap items-center gap-sm">
              <select
                value={planTier}
                onChange={(e) => {
                  const next = e.target.value as 'free' | 'pro' | 'enterprise';
                  setPlanTier(next);
                  void codelensApi.updateSubscription({ plan_tier: next });
                }}
                className="h-8 px-xs rounded bg-canvas border border-border font-body text-body-sm text-on-surface"
              >
                <option value="free">Free ($0/mo)</option>
                <option value="pro">Pro ($49/mo)</option>
                <option value="enterprise">Enterprise ($299/mo)</option>
              </select>
              {user.role === 'admin' && (
                <button
                  type="button"
                  onClick={() => {
                    void codelensApi
                      .getSoc2Evidence()
                      .then((ev) => setSoc2Summary(JSON.stringify(ev.criteria)))
                      .catch(() => setSoc2Summary('SOC2 evidence unavailable'));
                  }}
                  className="h-8 px-sm rounded border border-border-strong bg-canvas text-on-surface font-label text-label-sm"
                >
                  Collect SOC2 Evidence
                </button>
              )}
            </div>
            {soc2Summary && (
              <pre className="p-sm rounded border border-border bg-code font-mono text-mono-sm text-on-surface overflow-x-auto">
                {soc2Summary}
              </pre>
            )}
          </section>

          {/* Developer Webhooks */}
          <section className="flex flex-col gap-sm">
            <h2 className="font-title text-title-md text-on-surface">Developer Webhooks</h2>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (!whName.trim() || !whUrl.trim()) return;
                void codelensApi
                  .createWebhook({ name: whName.trim(), target_url: whUrl.trim() })
                  .then(() => {
                    setWhName('');
                    setWhUrl('');
                    return codelensApi.listWebhooks().then(setWebhooks);
                  });
              }}
              className="border border-border rounded bg-surface p-md flex flex-wrap items-center gap-sm"
            >
              <input
                type="text"
                placeholder="Webhook name"
                value={whName}
                onChange={(e) => setWhName(e.target.value)}
                className="h-8 px-sm rounded bg-canvas border border-border font-body text-body-sm text-on-surface w-44"
              />
              <input
                type="url"
                placeholder="https://example.com/webhooks/codelens"
                value={whUrl}
                onChange={(e) => setWhUrl(e.target.value)}
                className="h-8 px-sm rounded bg-canvas border border-border font-mono text-mono-sm text-on-surface flex-1 min-w-[220px]"
              />
              <button
                type="submit"
                className="h-8 px-sm rounded bg-accent text-on-accent font-label text-label-sm"
              >
                Add Webhook
              </button>
            </form>
            {webhooks.length > 0 && (
              <div className="border border-border rounded bg-surface p-sm space-y-1 text-xs font-mono">
                {webhooks.map((w) => (
                  <div key={w.id} className="flex items-center justify-between gap-2">
                    <span className="truncate text-on-surface">
                      {w.name} → {w.target_url} ({w.masked_secret})
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        void codelensApi
                          .deleteWebhook(w.id)
                          .then(() => codelensApi.listWebhooks().then(setWebhooks))
                      }
                      className="text-status-error-text hover:underline"
                    >
                      Delete
                    </button>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Feature Flags */}
          <section className="flex flex-col gap-sm">
            <div className="flex flex-wrap items-center justify-between gap-sm">
              <h2 className="font-title text-title-md text-on-surface">Feature flags</h2>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!flagKey.trim()) return;
                  void createFeatureFlag({ key: flagKey.trim(), environment: flagEnv, enabled: false }).then((created) => {
                    setFlags((prev) => [created, ...prev]);
                    setFlagKey('');
                  });
                }}
                className="flex flex-wrap items-center gap-xs"
              >
                <input
                  type="text"
                  value={flagKey}
                  onChange={(e) => setFlagKey(e.target.value)}
                  placeholder="enable_new_scanner"
                  className="h-7 px-sm rounded bg-surface border border-border font-mono text-mono-sm text-on-surface"
                />
                <select
                  value={flagEnv}
                  onChange={(e) => setFlagEnv(e.target.value as 'development' | 'staging' | 'production')}
                  className="h-7 px-xs rounded bg-surface border border-border font-body text-body-sm text-on-surface"
                >
                  <option value="development">development</option>
                  <option value="staging">staging</option>
                  <option value="production">production</option>
                </select>
                <button
                  type="submit"
                  className="h-7 px-sm rounded bg-accent text-on-accent font-label text-label-sm"
                >
                  Add Flag
                </button>
              </form>
            </div>
            <div className="border border-border rounded bg-surface overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="h-9 border-b border-border bg-canvas font-label text-label-sm text-on-surface-muted">
                    <th className="px-md font-medium">Key</th>
                    <th className="px-md font-medium">Environment</th>
                    <th className="px-md font-medium">State</th>
                    <th className="px-md font-medium text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border font-body text-body-sm">
                  {flags.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="px-md py-md text-center text-on-surface-muted">
                        No feature flags configured yet.
                      </td>
                    </tr>
                  ) : (
                    flags.map((f) => (
                      <tr key={f.id} className="h-9">
                        <td className="px-md font-mono text-mono-sm text-on-surface">{f.key}</td>
                        <td className="px-md text-on-surface-muted">{f.environment}</td>
                        <td className="px-md font-mono text-mono-sm text-on-surface">
                          {f.enabled ? 'ENABLED' : 'DISABLED'}
                        </td>
                        <td className="px-md text-right space-x-2">
                          <button
                            type="button"
                            onClick={() => {
                              void toggleFeatureFlag(f.id, !f.enabled).then((updated) => {
                                setFlags((prev) => prev.map((x) => (x.id === updated.id ? updated : x)));
                              });
                            }}
                            className="h-6 px-xs rounded border border-border-strong font-label text-label-sm text-on-surface"
                          >
                            {f.enabled ? 'Disable' : 'Enable'}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              void deleteFeatureFlag(f.id).then(() => {
                                setFlags((prev) => prev.filter((x) => x.id !== f.id));
                              });
                            }}
                            className="h-6 px-xs rounded border border-border font-label text-label-sm text-status-error-text"
                          >
                            Delete
                          </button>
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
