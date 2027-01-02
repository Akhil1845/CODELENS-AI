import React, { useCallback, useEffect, useState } from 'react';
import { useApp } from '@/stitch/context/AppContext';
import {
  ApiError,
  configureSystemSmtp,
  createVaultCredential,
  deleteVaultCredential,
  fetchSystemSmtpStatus,
  fetchVaultCredentials,
  revokeVaultCredential,
  rotateVaultCredential,
  testSystemSmtp,
  testVaultCredential,
  type SystemSmtpStatus,
} from '@/stitch/services/api';
import { VaultCredentialItem } from '@/stitch/types';

const CREDENTIAL_TYPES = [
  { value: 'llm_api_key', label: 'LLM API Key' },
  { value: 'github_token', label: 'GitHub Token' },
  { value: 'oauth_credential', label: 'OAuth Credential' },
  { value: 'cloud_credential', label: 'Cloud Provider Credential' },
  { value: 'db_credential', label: 'Database Credential' },
  { value: 'mcp_token', label: 'MCP Token' },
  { value: 'generic_secret', label: 'Generic Secret' },
];

export function VaultPage() {
  const { user, projects, openSignInDialog } = useApp();
  const [items, setItems] = useState<VaultCredentialItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [name, setName] = useState('');
  const [credentialType, setCredentialType] = useState('llm_api_key');
  const [provider, setProvider] = useState('');
  const [scope, setScope] = useState<'user' | 'project'>('user');
  const [projectId, setProjectId] = useState('');
  const [secretValue, setSecretValue] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const [rotatingId, setRotatingId] = useState<string | null>(null);
  const [rotateValue, setRotateValue] = useState('');

  const isAdmin = user?.role === 'admin';
  const [smtpStatus, setSmtpStatus] = useState<SystemSmtpStatus | null>(null);
  const [smtpEmail, setSmtpEmail] = useState('');
  const [smtpPassword, setSmtpPassword] = useState('');
  const [smtpTestRecipient, setSmtpTestRecipient] = useState('');
  const [smtpVerifyOnSave, setSmtpVerifyOnSave] = useState(true);
  const [smtpBusy, setSmtpBusy] = useState(false);

  const loadCredentials = useCallback(async () => {
    if (!user) {
      setItems([]);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const list = await fetchVaultCredentials();
      setItems(list);
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error ? err.message : "Can't reach server"
      );
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => {
    void loadCredentials();
    if (isAdmin) {
      void fetchSystemSmtpStatus()
        .then((s) => {
          setSmtpStatus(s);
          if (s.sender_email) setSmtpEmail(s.sender_email);
        })
        .catch(() => setSmtpStatus(null));
    }
  }, [loadCredentials, isAdmin]);

  if (!user) {
    return (
      <>
        <div className="flex flex-col gap-xs">
          <h1 className="font-title text-title-lg text-on-surface">Credential Vault</h1>
          <p className="font-body text-body-md text-on-surface-muted">
            Store encrypted API keys, tokens, and provider secrets with masked display and rotation.
          </p>
        </div>

        <section className="border border-border rounded bg-surface p-lg flex flex-col items-start gap-md">
          <div>
            <h2 className="font-title text-title-md text-on-surface">Sign in required</h2>
            <p className="font-body text-body-sm text-on-surface-muted mt-xs">
              Sign in to manage your encrypted credentials.
            </p>
          </div>
          <button
            type="button"
            onClick={() => openSignInDialog('signin')}
            className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover"
          >
            Sign in
          </button>
        </section>
      </>
    );
  }

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    if (!name.trim() || !secretValue.trim()) {
      setError('Credential name and secret value are required.');
      return;
    }
    setSubmitting(true);
    try {
      const created = await createVaultCredential({
        name: name.trim(),
        credential_type: credentialType,
        secret_value: secretValue,
        provider: provider.trim() || undefined,
        scope,
        project_id: scope === 'project' ? projectId || projects[0]?.id : undefined,
      });
      setItems((prev) => [created, ...prev]);
      setName('');
      setProvider('');
      setSecretValue('');
      setNotice(`Stored "${created.name}" (${created.maskedValue}).`);
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error ? err.message : "Can't reach server"
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleRotate = async (id: string) => {
    if (!rotateValue.trim()) return;
    setError(null);
    setNotice(null);
    try {
      const updated = await rotateVaultCredential(id, rotateValue);
      setItems((prev) => prev.map((c) => (c.id === id ? updated : c)));
      setRotatingId(null);
      setRotateValue('');
      setNotice(`Rotated "${updated.name}" to key v${updated.keyVersion}.`);
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error ? err.message : "Can't reach server"
      );
    }
  };

  const handleRevoke = async (id: string) => {
    setError(null);
    setNotice(null);
    try {
      const updated = await revokeVaultCredential(id, 'Revoked via UI');
      setItems((prev) => prev.map((c) => (c.id === id ? updated : c)));
      setNotice(`Revoked "${updated.name}".`);
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error ? err.message : "Can't reach server"
      );
    }
  };

  const handleDelete = async (id: string) => {
    setError(null);
    setNotice(null);
    try {
      await deleteVaultCredential(id);
      setItems((prev) => prev.filter((c) => c.id !== id));
      setNotice('Credential deleted.');
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error ? err.message : "Can't reach server"
      );
    }
  };

  return (
    <>
      <div className="flex flex-col gap-xs">
        <h1 className="font-title text-title-lg text-on-surface">Credential Vault</h1>
        <p className="font-body text-body-md text-on-surface-muted">
          Secrets are encrypted at rest and never returned in plaintext after creation.
        </p>
      </div>

      {error && (
        <div className="p-sm rounded bg-canvas border border-border flex items-start gap-sm" role="alert">
          <span className="w-2 h-2 rounded-full bg-status-error mt-1.5 shrink-0" aria-hidden="true" />
          <p className="font-body text-body-sm text-on-surface">{error}</p>
        </div>
      )}

      {notice && (
        <div className="p-sm rounded bg-accent-soft border border-border flex items-start gap-sm" role="status">
          <span className="w-2 h-2 rounded-full bg-status-verified mt-1.5 shrink-0" aria-hidden="true" />
          <p className="font-body text-body-sm text-on-surface">{notice}</p>
        </div>
      )}

      {/* Add Credential */}
      <section className="border border-border rounded bg-surface p-md flex flex-col gap-md">
        <h2 className="font-title text-title-md text-on-surface">Store new credential</h2>
        <form className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-sm" onSubmit={handleCreate}>
          <input
            type="text"
            placeholder="Credential name (e.g. OpenAI Prod)"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface"
          />
          <select
            value={credentialType}
            onChange={(e) => setCredentialType(e.target.value)}
            aria-label="Credential type"
            className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface"
          >
            {CREDENTIAL_TYPES.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
          <input
            type="text"
            placeholder="Provider (optional, e.g. openai, github)"
            value={provider}
            onChange={(e) => setProvider(e.target.value)}
            className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface"
          />
          <select
            value={scope}
            onChange={(e) => setScope(e.target.value as 'user' | 'project')}
            aria-label="Credential scope"
            className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface"
          >
            <option value="user">User scope</option>
            <option value="project">Project scope</option>
          </select>
          {scope === 'project' && (
            <select
              value={projectId || projects[0]?.id || ''}
              onChange={(e) => setProjectId(e.target.value)}
              aria-label="Target project"
              className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          )}
          <input
            type="password"
            autoComplete="off"
            placeholder="Secret value (never displayed again)"
            value={secretValue}
            onChange={(e) => setSecretValue(e.target.value)}
            className="h-8 px-sm rounded bg-surface border border-border font-mono text-mono-sm text-on-surface"
          />
          <div>
            <button
              type="submit"
              disabled={submitting}
              className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-sm hover:bg-accent-hover disabled:opacity-50"
            >
              {submitting ? 'Encrypting...' : 'Store Secret'}
            </button>
          </div>
        </form>
      </section>

      {/* Credentials Table */}
      <section className="border border-border rounded bg-surface overflow-x-auto">
        <table className="w-full text-left border-collapse min-w-[700px]">
          <thead>
            <tr className="h-10 border-b border-border bg-canvas font-label text-label-sm text-on-surface-muted">
              <th className="px-md font-medium">Name</th>
              <th className="px-md font-medium">Type</th>
              <th className="px-md font-medium">Masked Value</th>
              <th className="px-md font-medium">Version</th>
              <th className="px-md font-medium">Status</th>
              <th className="px-md font-medium text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border font-body text-body-sm">
            {loading ? (
              <tr>
                <td colSpan={6} className="px-md py-lg text-center text-on-surface-muted">
                  Loading credentials...
                </td>
              </tr>
            ) : items.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-md py-lg text-center text-on-surface-muted">
                  No credentials stored yet.
                </td>
              </tr>
            ) : (
              items.map((item) => (
                <tr key={item.id} className="h-12">
                  <td className="px-md font-label text-label-sm text-on-surface">
                    {item.name}
                    {item.provider ? ` (${item.provider})` : ''}
                  </td>
                  <td className="px-md text-on-surface-muted">{item.credentialType}</td>
                  <td className="px-md font-mono text-mono-sm text-on-surface">{item.maskedValue}</td>
                  <td className="px-md font-mono text-mono-sm text-on-surface-muted">
                    v{item.keyVersion}
                  </td>
                  <td className="px-md">
                    <span className="px-xs py-0.5 rounded-sm bg-accent-soft text-accent-text font-label text-label-sm">
                      {item.status}
                    </span>
                  </td>
                  <td className="px-md text-right whitespace-nowrap">
                    {rotatingId === item.id ? (
                      <div className="inline-flex items-center gap-xs">
                        <input
                          type="password"
                          placeholder="New secret..."
                          value={rotateValue}
                          onChange={(e) => setRotateValue(e.target.value)}
                          className="h-7 w-36 px-xs rounded border border-border bg-surface font-mono text-xs"
                        />
                        <button
                          type="button"
                          onClick={() => void handleRotate(item.id)}
                          className="h-7 px-xs rounded bg-accent text-on-accent text-xs"
                        >
                          Save
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setRotatingId(null);
                            setRotateValue('');
                          }}
                          className="h-7 px-xs rounded border border-border text-xs"
                        >
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <div className="inline-flex items-center gap-xs">
                        <button
                          type="button"
                          onClick={() => {
                            setError(null);
                            void testVaultCredential(item.id)
                              .then((res) => setNotice(`${item.name}: ${res.message}`))
                              .catch((err) =>
                                setError(err instanceof Error ? err.message : 'Test failed')
                              );
                          }}
                          className="h-7 px-sm rounded border border-border-strong bg-surface hover:bg-surface-elevated text-xs"
                        >
                          Test
                        </button>
                        <button
                          type="button"
                          onClick={() => setRotatingId(item.id)}
                          className="h-7 px-sm rounded border border-border-strong bg-surface hover:bg-surface-elevated text-xs"
                        >
                          Rotate
                        </button>
                        {item.status === 'active' && (
                          <button
                            type="button"
                            onClick={() => void handleRevoke(item.id)}
                            className="h-7 px-sm rounded border border-border-strong bg-surface hover:bg-surface-elevated text-xs"
                          >
                            Revoke
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => void handleDelete(item.id)}
                          className="h-7 px-sm rounded border border-border-strong bg-surface hover:bg-surface-elevated text-status-error-text text-xs"
                        >
                          Delete
                        </button>
                      </div>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      {isAdmin && (
        <section className="border border-border rounded bg-surface p-md flex flex-col gap-md">
          <div className="flex flex-wrap items-center justify-between gap-sm">
            <div>
              <h2 className="font-title text-title-md text-on-surface">
                System Gmail SMTP (Encrypted in PostgreSQL)
              </h2>
              <p className="font-body text-body-sm text-on-surface-muted mt-xs">
                Admin-only encrypted Gmail credential used for Forgot Password emails. Plaintext is never returned.
              </p>
            </div>
            {smtpStatus?.configured && (
              <span className="px-xs py-0.5 rounded-sm bg-accent-soft text-accent-text font-mono text-xs">
                {smtpStatus.sender_email} · {smtpStatus.masked_password} · v{smtpStatus.key_version}
              </span>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-sm">
            <input
              type="email"
              placeholder="Project Gmail address"
              value={smtpEmail}
              onChange={(e) => setSmtpEmail(e.target.value)}
              className="h-9 px-sm rounded border border-border bg-surface text-sm text-on-surface"
            />
            <input
              type="password"
              placeholder="New Gmail App Password (16 chars)"
              value={smtpPassword}
              onChange={(e) => setSmtpPassword(e.target.value)}
              className="h-9 px-sm rounded border border-border bg-surface font-mono text-sm text-on-surface"
            />
            <input
              type="email"
              placeholder="Test recipient (optional)"
              value={smtpTestRecipient}
              onChange={(e) => setSmtpTestRecipient(e.target.value)}
              className="h-9 px-sm rounded border border-border bg-surface text-sm text-on-surface"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-sm">
            <label className="inline-flex items-center gap-xs text-xs text-on-surface-muted">
              <input
                type="checkbox"
                checked={smtpVerifyOnSave}
                onChange={(e) => setSmtpVerifyOnSave(e.target.checked)}
              />
              Verify Gmail SMTP login before activating replacement
            </label>
            <div className="flex items-center gap-xs">
              <button
                type="button"
                disabled={smtpBusy || !smtpEmail.trim() || !smtpPassword.trim()}
                onClick={() => {
                  setSmtpBusy(true);
                  setError(null);
                  setNotice(null);
                  void configureSystemSmtp({
                    sender_email: smtpEmail.trim(),
                    app_password: smtpPassword,
                    verify_smtp: smtpVerifyOnSave,
                    test_recipient: smtpTestRecipient.trim() || undefined,
                  })
                    .then((res) => {
                      setSmtpStatus(res);
                      setSmtpPassword('');
                      setNotice('System Gmail SMTP credential encrypted and saved.');
                    })
                    .catch((err) =>
                      setError(err instanceof Error ? err.message : 'Failed to save SMTP config')
                    )
                    .finally(() => setSmtpBusy(false));
                }}
                className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-sm disabled:opacity-50"
              >
                {smtpBusy ? 'Saving...' : 'Save & Encrypt Gmail'}
              </button>
              {smtpStatus?.configured && (
                <button
                  type="button"
                  disabled={smtpBusy}
                  onClick={() => {
                    setSmtpBusy(true);
                    setError(null);
                    setNotice(null);
                    void testSystemSmtp(smtpTestRecipient.trim() || undefined)
                      .then((res) =>
                        setNotice(`SMTP verified for ${res.sender_email}.`)
                      )
                      .catch((err) =>
                        setError(err instanceof Error ? err.message : 'SMTP verification failed')
                      )
                      .finally(() => setSmtpBusy(false));
                  }}
                  className="h-8 px-md rounded border border-border-strong bg-surface hover:bg-surface-elevated font-label text-label-sm text-on-surface disabled:opacity-50"
                >
                  Test SMTP
                </button>
              )}
            </div>
          </div>
        </section>
      )}
    </>
  );
}
