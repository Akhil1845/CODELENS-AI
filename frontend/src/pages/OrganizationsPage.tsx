import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '@/stitch/context/AppContext';
import {
  addOrganizationMember,
  ApiError,
  createOrganization,
  fetchAuditLogs,
  fetchOrganizationMembers,
  fetchOrganizations,
} from '@/stitch/services/api';
import { codelensApi } from '@/services/api';
import { AuditLogItem, OrganizationItem, OrganizationMemberItem, ProjectItem } from '@/stitch/types';

const ROLE_OPTIONS = ['developer', 'reviewer', 'viewer', 'maintainer', 'admin'];

export function OrganizationsPage() {
  const { user, projects, openSignInDialog } = useApp();
  const [orgs, setOrgs] = useState<OrganizationItem[]>([]);
  const [selectedOrgId, setSelectedOrgId] = useState<string>('');
  const [members, setMembers] = useState<OrganizationMemberItem[]>([]);
  const [selectedProject, setSelectedProject] = useState<ProjectItem | null>(null);
  const [projectLogs, setProjectLogs] = useState<AuditLogItem[]>([]);
  const [projectReleases, setProjectReleases] = useState<Array<{ id: string; version: string; title: string; status: string }>>([]);
  const [projectComments, setProjectComments] = useState<Array<{ id: string; file_path?: string; body: string; resolved: boolean }>>([]);
  const [loadingUpdates, setLoadingUpdates] = useState(false);
  const [loadingOrgs, setLoadingOrgs] = useState(false);
  const [loadingMembers, setLoadingMembers] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [newOrgName, setNewOrgName] = useState('');
  const [creatingOrg, setCreatingOrg] = useState(false);

  const [memberEmail, setMemberEmail] = useState('');
  const [memberRole, setMemberRole] = useState('developer');
  const [addingMember, setAddingMember] = useState(false);

  const loadOrganizations = useCallback(async () => {
    if (!user) {
      setOrgs([]);
      setSelectedOrgId('');
      return;
    }
    setLoadingOrgs(true);
    setError(null);
    try {
      const list = await fetchOrganizations();
      setOrgs(list);
      setSelectedOrgId((prev) =>
        prev && list.some((o) => o.id === prev) ? prev : list[0]?.id ?? ''
      );
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error ? err.message : "Can't reach server"
      );
    } finally {
      setLoadingOrgs(false);
    }
  }, [user]);

  const loadMembers = useCallback(async (orgId: string) => {
    if (!orgId) {
      setMembers([]);
      return;
    }
    setLoadingMembers(true);
    setError(null);
    try {
      const list = await fetchOrganizationMembers(orgId);
      setMembers(list);
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error ? err.message : "Can't reach server"
      );
    } finally {
      setLoadingMembers(false);
    }
  }, []);

  useEffect(() => {
    void loadOrganizations();
  }, [loadOrganizations]);

  useEffect(() => {
    if (selectedOrgId) {
      void loadMembers(selectedOrgId);
    } else {
      setMembers([]);
    }
  }, [selectedOrgId, loadMembers]);

  const handleSelectProject = async (project: ProjectItem) => {
    setSelectedProject(project);
    setLoadingUpdates(true);
    try {
      const [allLogs, releases, comments] = await Promise.all([
        fetchAuditLogs().catch(() => []),
        codelensApi.listReleases(project.id).catch(() => []),
        codelensApi.listComments(project.id).catch(() => []),
      ]);
      setProjectLogs(allLogs.filter((l) => l.projectId === project.id));
      setProjectReleases(releases);
      setProjectComments(comments);
    } finally {
      setLoadingUpdates(false);
    }
  };

  if (!user) {
    return (
      <>
        <div className="flex flex-col gap-xs">
          <h1 className="font-title text-title-lg text-on-surface">Organizations</h1>
          <p className="font-body text-body-md text-on-surface-muted">
            Manage multi-tenant teams, memberships, and role-based access.
          </p>
        </div>

        <section className="border border-border rounded bg-surface p-lg flex flex-col items-start gap-md">
          <div>
            <h2 className="font-title text-title-md text-on-surface">Sign in required</h2>
            <p className="font-body text-body-sm text-on-surface-muted mt-xs">
              Sign in to view your organizations and manage team members.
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

  const handleCreateOrg = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    const trimmed = newOrgName.trim();
    if (!trimmed) {
      setError('Organization name is required.');
      return;
    }
    setCreatingOrg(true);
    try {
      const created = await createOrganization(trimmed);
      setOrgs((prev) => [created, ...prev]);
      setSelectedOrgId(created.id);
      setNewOrgName('');
      setNotice(`Created organization "${created.name}".`);
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error ? err.message : "Can't reach server"
      );
    } finally {
      setCreatingOrg(false);
    }
  };

  const handleAddMember = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedOrgId) return;
    setError(null);
    setNotice(null);
    const trimmedEmail = memberEmail.trim();
    if (!trimmedEmail) {
      setError('Member email is required.');
      return;
    }
    setAddingMember(true);
    try {
      const added = await addOrganizationMember(selectedOrgId, trimmedEmail, memberRole);
      setMembers((prev) => [...prev, added]);
      setMemberEmail('');
      setNotice(`Added ${added.email} as ${added.role}.`);
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error ? err.message : "Can't reach server"
      );
    } finally {
      setAddingMember(false);
    }
  };

  const selectedOrg = orgs.find((o) => o.id === selectedOrgId) ?? null;

  return (
    <>
      <div className="flex flex-col gap-xs">
        <h1 className="font-title text-title-lg text-on-surface">Organizations</h1>
        <p className="font-body text-body-md text-on-surface-muted">
          Create workspaces, invite teammates, and enforce role-based project isolation.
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

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-md">
        {/* Left: Organizations list & create form */}
        <section className="border border-border rounded bg-surface p-md flex flex-col gap-md">
          <h2 className="font-title text-title-md text-on-surface">Your organizations</h2>

          <form className="flex gap-xs" onSubmit={handleCreateOrg}>
            <input
              type="text"
              value={newOrgName}
              onChange={(e) => setNewOrgName(e.target.value)}
              placeholder="New organization name..."
              aria-label="New organization name"
              className="flex-1 h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface focus:border-accent-text focus:ring-1 focus:ring-accent-text"
            />
            <button
              type="submit"
              disabled={creatingOrg}
              className="h-8 px-sm rounded bg-accent text-on-accent font-label text-label-sm hover:bg-accent-hover disabled:opacity-50 whitespace-nowrap"
            >
              {creatingOrg ? 'Creating...' : 'Create'}
            </button>
          </form>

          {loadingOrgs ? (
            <p className="font-body text-body-sm text-on-surface-muted">Loading organizations...</p>
          ) : orgs.length === 0 ? (
            <p className="font-body text-body-sm text-on-surface-muted">
              No organizations yet. Create one above.
            </p>
          ) : (
            <div className="flex flex-col gap-xs">
              {orgs.map((org) => {
                const active = org.id === selectedOrgId;
                return (
                  <button
                    key={org.id}
                    type="button"
                    onClick={() => setSelectedOrgId(org.id)}
                    className={`p-sm rounded border text-left transition-colors ${
                      active
                        ? 'bg-accent-soft border-border text-accent-text'
                        : 'bg-surface border-border hover:bg-surface-elevated text-on-surface'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-sm">
                      <span className="font-label text-label-sm truncate">{org.name}</span>
                      <span className="font-mono text-mono-sm text-on-surface-muted">{org.role}</span>
                    </div>
                    <div className="font-mono text-mono-sm text-on-surface-muted truncate mt-0.5">
                      {org.slug}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        {/* Right: Members management */}
        <section className="lg:col-span-2 border border-border rounded bg-surface p-md flex flex-col gap-md">
          <div className="flex flex-wrap items-center justify-between gap-sm">
            <div>
              <h2 className="font-title text-title-md text-on-surface">
                {selectedOrg ? `${selectedOrg.name} members` : 'Members'}
              </h2>
              <p className="font-body text-body-sm text-on-surface-muted">
                {selectedOrg
                  ? `Organization ID: ${selectedOrg.id}`
                  : 'Select an organization to manage members.'}
              </p>
            </div>
          </div>

          {selectedOrg && (
            <form className="flex flex-wrap gap-xs" onSubmit={handleAddMember}>
              <input
                type="email"
                value={memberEmail}
                onChange={(e) => setMemberEmail(e.target.value)}
                placeholder="teammate@company.com"
                aria-label="Member email"
                className="flex-1 min-w-[200px] h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface focus:border-accent-text focus:ring-1 focus:ring-accent-text"
              />
              <select
                value={memberRole}
                onChange={(e) => setMemberRole(e.target.value)}
                aria-label="Member role"
                className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface focus:border-accent-text focus:ring-1 focus:ring-accent-text"
              >
                {ROLE_OPTIONS.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
              <button
                type="submit"
                disabled={addingMember}
                className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-sm hover:bg-accent-hover disabled:opacity-50 whitespace-nowrap"
              >
                {addingMember ? 'Adding...' : 'Add member'}
              </button>
            </form>
          )}

          <div className="border border-border rounded overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="h-9 border-b border-border bg-canvas font-label text-label-sm text-on-surface-muted">
                  <th className="px-md font-medium">Name</th>
                  <th className="px-md font-medium">Email</th>
                  <th className="px-md font-medium">Role</th>
                  <th className="px-md font-medium">Active Project</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border font-body text-body-sm">
                {loadingMembers ? (
                  <tr>
                    <td colSpan={4} className="px-md py-md text-center text-on-surface-muted">
                      Loading members...
                    </td>
                  </tr>
                ) : members.length === 0 ? (
                  <tr>
                    <td colSpan={4} className="px-md py-md text-center text-on-surface-muted">
                      {selectedOrg ? 'No members found.' : 'Select an organization first.'}
                    </td>
                  </tr>
                ) : (
                  members.map((m) => (
                    <tr key={m.userId} className="h-10">
                      <td className="px-md font-label text-label-sm text-on-surface">
                        {m.fullName}
                      </td>
                      <td className="px-md font-mono text-mono-sm text-on-surface-muted">
                        {m.email}
                      </td>
                      <td className="px-md">
                        <span className="px-xs py-0.5 rounded-sm bg-accent-soft text-accent-text font-label text-label-sm">
                          {m.role}
                        </span>
                      </td>
                      <td className="px-md">
                        {projects.length === 0 ? (
                          <span className="text-on-surface-muted">No project assigned</span>
                        ) : (
                          <div className="flex flex-wrap gap-xs">
                            {projects.map((p) => (
                              <button
                                key={p.id}
                                type="button"
                                onClick={() => {
                                  void handleSelectProject(p);
                                }}
                                className="text-accent-text hover:underline font-label text-label-sm"
                              >
                                {p.name}
                              </button>
                            ))}
                          </div>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {selectedProject && (
            <div className="border border-border rounded bg-canvas p-md flex flex-col gap-sm">
              <div className="flex flex-wrap items-center justify-between gap-sm">
                <div>
                  <h3 className="font-title text-title-sm text-on-surface">
                    Project Updates: {selectedProject.name}
                  </h3>
                  <p className="font-body text-body-sm text-on-surface-muted">
                    Status: {selectedProject.status} · Source: {selectedProject.source}
                  </p>
                </div>
                <Link
                  to={`/projects/${selectedProject.id}`}
                  className="h-7 px-sm inline-flex items-center rounded bg-accent text-on-accent font-label text-label-sm hover:bg-accent-hover"
                >
                  Open Workspace
                </Link>
              </div>

              {loadingUpdates ? (
                <p className="font-body text-body-sm text-on-surface-muted">
                  Loading project updates...
                </p>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-3 gap-sm text-xs">
                  <div className="rounded border border-border bg-surface p-sm">
                    <div className="font-label text-label-sm text-on-surface mb-xs">
                      Recent Activity ({projectLogs.length})
                    </div>
                    {projectLogs.length === 0 ? (
                      <p className="text-on-surface-muted">No audit activity yet.</p>
                    ) : (
                      <ul className="space-y-1">
                        {projectLogs.slice(0, 5).map((log) => (
                          <li key={log.id} className="font-mono text-on-surface-muted truncate">
                            {log.action}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                  <div className="rounded border border-border bg-surface p-sm">
                    <div className="font-label text-label-sm text-on-surface mb-xs">
                      Releases ({projectReleases.length})
                    </div>
                    {projectReleases.length === 0 ? (
                      <p className="text-on-surface-muted">No releases yet.</p>
                    ) : (
                      <ul className="space-y-1">
                        {projectReleases.slice(0, 5).map((r) => (
                          <li key={r.id} className="text-on-surface">
                            <span className="font-mono font-semibold">{r.version}</span> {r.title} ({r.status})
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                  <div className="rounded border border-border bg-surface p-sm">
                    <div className="font-label text-label-sm text-on-surface mb-xs">
                      Review Comments ({projectComments.length})
                    </div>
                    {projectComments.length === 0 ? (
                      <p className="text-on-surface-muted">No review comments yet.</p>
                    ) : (
                      <ul className="space-y-1">
                        {projectComments.slice(0, 5).map((cm) => (
                          <li key={cm.id} className="text-on-surface truncate">
                            {cm.file_path ? `${cm.file_path}: ` : ''}{cm.body}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}
        </section>
      </div>
    </>
  );
}
