import { STATIC_SERVICES } from '../constants/product';
import {
  AgentRuntimeItem,
  ApprovalItem,
  AsyncHealthState,
  AuditLogItem,
  BackgroundJobItem,
  HealthStatus,
  OrganizationItem,
  OrganizationMemberItem,
  ProjectItem,
  QuotaItem,
  ServiceHealthItem,
  UserProfile,
  VaultCredentialItem,
} from '../types';

/**
 * Single configurable API client for the FastAPI backend under /api/v1/*.
 * Configure the base URL via VITE_API_BASE_URL (defaults to "/api/v1").
 */
export const API_BASE_URL =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim().replace(/\/+$/, '') ||
  '/api/v1';

export const CSRF_COOKIE_NAME = 'codelens_csrf';

export function getCsrfToken(): string | null {
  try {
    const match = document.cookie
      .split('; ')
      .find((row) => row.startsWith(`${CSRF_COOKIE_NAME}=`));
    return match ? decodeURIComponent(match.split('=').slice(1).join('=')) : null;
  } catch {
    return null;
  }
}

function buildMutationHeaders(base?: HeadersInit): Headers {
  const headers = new Headers(base);
  const csrf = getCsrfToken();
  if (csrf && !headers.has('X-CSRF-Token')) {
    headers.set('X-CSRF-Token', csrf);
  }
  return headers;
}

export type ApiErrorKind = 'unreachable' | 'unauthorized' | 'conflict' | 'http' | 'not_implemented';

export class ApiError extends Error {
  kind: ApiErrorKind;
  status?: number;

  constructor(message: string, kind: ApiErrorKind, status?: number) {
    super(message);
    this.name = 'ApiError';
    this.kind = kind;
    this.status = status;
  }
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const url = `${API_BASE_URL}${path.startsWith('/') ? path : `/${path}`}`;
  const method = (init.method || 'GET').toUpperCase();
  const isMutation = !['GET', 'HEAD', 'OPTIONS'].includes(method);
  const headers = isMutation ? buildMutationHeaders(init.headers) : new Headers(init.headers);
  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  let response: Response;
  try {
    response = await fetch(url, {
      credentials: 'include',
      ...init,
      headers,
    });
  } catch {
    throw new ApiError("Can't reach server", 'unreachable');
  }

  const contentType = response.headers.get('content-type') || '';

  let parsedBody: { detail?: unknown; message?: unknown } | null = null;
  if (!response.ok && contentType.includes('application/json')) {
    try {
      parsedBody = (await response.json()) as { detail?: unknown; message?: unknown };
    } catch {
      parsedBody = null;
    }
  }

  if (response.status >= 500) {
    if (
      response.status === 503 &&
      parsedBody &&
      typeof parsedBody.detail === 'string' &&
      parsedBody.detail.trim()
    ) {
      throw new ApiError(parsedBody.detail, 'http', 503);
    }
    throw new ApiError("Can't reach server", 'unreachable', response.status);
  }

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    if (parsedBody) {
      if (typeof parsedBody.detail === 'string') {
        message = parsedBody.detail;
      } else if (typeof parsedBody.message === 'string') {
        message = parsedBody.message;
      }
    }

    if (response.status === 401) {
      throw new ApiError(message, 'unauthorized', 401);
    }
    if (response.status === 409) {
      throw new ApiError(message, 'conflict', 409);
    }
    if (response.status === 404) {
      throw new ApiError(message, 'not_implemented', 404);
    }
    throw new ApiError(message, 'http', response.status);
  }

  if (!contentType.includes('application/json')) {
    // Prevents SPA fallback HTML (200 text/html) from being mistaken for a real API response.
    throw new ApiError("Can't reach server", 'unreachable', response.status);
  }

  return (await response.json()) as T;
}

export interface HealthCheckResult {
  state: AsyncHealthState;
  services: ServiceHealthItem[];
  error: string | null;
}

function normalizeHealthStatus(raw: unknown): HealthStatus {
  if (typeof raw !== 'string') return 'Unknown';
  const v = raw.toLowerCase();
  if (v === 'healthy' || v === 'ok' || v === 'up' || v === 'connected') return 'Healthy';
  if (v === 'degraded' || v === 'warning') return 'Degraded';
  if (v === 'offline' || v === 'down' || v === 'error' || v === 'unhealthy' || v === 'unavailable') {
    return 'Offline';
  }
  return 'Unknown';
}

/**
 * Checks backend health via GET /api/v1/health.
 * Supports FastAPI's `components` array as well as `services` maps/arrays.
 */
export async function checkHealth(): Promise<HealthCheckResult> {
  try {
    const data = await requestJson<unknown>('/health');

    let services: ServiceHealthItem[] = STATIC_SERVICES.map((svc) => ({
      id: svc.id,
      name: svc.name,
      status: 'Unknown',
    }));

    let state: AsyncHealthState = 'degraded';

    if (Array.isArray(data)) {
      services = data.map((entry, idx) => {
        const item = entry as Record<string, unknown>;
        return {
          id: String(item.id ?? item.name ?? idx),
          name: String(item.name ?? 'Unknown'),
          endpoint: typeof item.endpoint === 'string' ? item.endpoint : undefined,
          status: normalizeHealthStatus(item.status),
          latencyMs: typeof item.latencyMs === 'number' ? item.latencyMs : undefined,
          lastCheck: typeof item.lastCheck === 'string' ? item.lastCheck : undefined,
        };
      });
    } else if (data && typeof data === 'object') {
      const record = data as Record<string, unknown>;
      const topStatus = normalizeHealthStatus(record.status);
      const components = Array.isArray(record.components)
        ? (record.components as Record<string, unknown>[])
        : null;
      const nestedServices =
        record.services && typeof record.services === 'object'
          ? (record.services as Record<string, unknown>)
          : null;

      services = STATIC_SERVICES.map((svc) => {
        if (components) {
          const aliasMap: Record<string, string[]> = {
            api: ['api'],
            postgres: ['postgres', 'postgresql', 'database'],
            redis: ['redis'],
            chromadb: ['chroma', 'chromadb', 'vector_store'],
          };
          const aliases = aliasMap[svc.id] ?? [svc.id, svc.name.toLowerCase()];
          const match = components.find((c) => {
            const name = typeof c.name === 'string' ? c.name.toLowerCase() : '';
            return aliases.includes(name);
          });
          if (match) {
            return {
              id: svc.id,
              name: svc.name,
              status: normalizeHealthStatus(match.status),
              lastCheck: typeof record.timestamp === 'string' ? record.timestamp : undefined,
            };
          }
        }

        const matchedKey = nestedServices
          ? Object.keys(nestedServices).find(
              (k) => k.toLowerCase() === svc.id || k.toLowerCase() === svc.name.toLowerCase()
            )
          : undefined;
        if (nestedServices && matchedKey) {
          const val = nestedServices[matchedKey];
          if (typeof val === 'string') {
            return { id: svc.id, name: svc.name, status: normalizeHealthStatus(val) };
          }
          if (val && typeof val === 'object') {
            const detail = val as Record<string, unknown>;
            return {
              id: svc.id,
              name: svc.name,
              endpoint: typeof detail.endpoint === 'string' ? detail.endpoint : undefined,
              status: normalizeHealthStatus(detail.status),
              latencyMs: typeof detail.latencyMs === 'number' ? detail.latencyMs : undefined,
              lastCheck: typeof detail.lastCheck === 'string' ? detail.lastCheck : undefined,
            };
          }
        }
        if (svc.id === 'api' && topStatus !== 'Unknown') {
          return { id: svc.id, name: svc.name, status: topStatus };
        }
        return { id: svc.id, name: svc.name, status: 'Unknown' };
      });
    }

    const statuses = services.map((s) => s.status);
    if (statuses.length > 0 && statuses.every((s) => s === 'Healthy')) {
      state = 'healthy';
    } else if (statuses.some((s) => s === 'Healthy' || s === 'Degraded')) {
      state = 'degraded';
    } else {
      state = 'degraded';
    }

    return { state, services, error: null };
  } catch (err) {
    const message = err instanceof Error ? err.message : "Can't reach server";
    return {
      state: 'unreachable',
      services: STATIC_SERVICES.map((svc) => ({
        id: svc.id,
        name: svc.name,
        status: 'Unreachable',
      })),
      error: message,
    };
  }
}

function mapUserProfile(userObj: Record<string, unknown>, fallbackName = '', fallbackEmail = ''): UserProfile {
  const email = typeof userObj.email === 'string' ? userObj.email : fallbackEmail;
  const fullName =
    typeof userObj.full_name === 'string' && userObj.full_name.trim()
      ? userObj.full_name
      : typeof userObj.name === 'string' && userObj.name.trim()
        ? userObj.name
        : fallbackName || email;
  return {
    id: typeof userObj.id === 'string' ? userObj.id : undefined,
    name: fullName,
    email,
    role: typeof userObj.role === 'string' ? userObj.role : undefined,
    organization:
      typeof userObj.organization === 'string'
        ? userObj.organization
        : typeof userObj.organization_id === 'string'
          ? userObj.organization_id
          : undefined,
    isActive: typeof userObj.is_active === 'boolean' ? userObj.is_active : undefined,
    createdAt: typeof userObj.created_at === 'string' ? userObj.created_at : undefined,
  };
}

export async function loginRequest(
  email: string,
  password: string,
  rememberMe = false
): Promise<UserProfile> {
  const data = await requestJson<Record<string, unknown>>('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password, remember_me: rememberMe }),
  });
  const userObj = (data.user as Record<string, unknown> | undefined) ?? data;
  return mapUserProfile(userObj, email, email);
}

export async function registerRequest(payload: {
  name: string;
  email: string;
  password: string;
  google_signup_token?: string;
}): Promise<UserProfile> {
  const data = await requestJson<Record<string, unknown>>('/auth/register', {
    method: 'POST',
    body: JSON.stringify({
      full_name: payload.name,
      email: payload.email,
      password: payload.password,
      google_signup_token: payload.google_signup_token,
    }),
  });
  const userObj = (data.user as Record<string, unknown> | undefined) ?? data;
  return mapUserProfile(userObj, payload.name, payload.email);
}

export async function fetchCurrentUser(): Promise<UserProfile | null> {
  try {
    const data = await requestJson<Record<string, unknown>>('/users/me');
    return mapUserProfile(data);
  } catch (err) {
    if (err instanceof ApiError && err.kind === 'unauthorized') {
      return null;
    }
    throw err;
  }
}

export interface GoogleAuthConfig {
  enabled: boolean;
  client_id?: string | null;
  nonce?: string | null;
}

export async function getGoogleAuthConfig(): Promise<GoogleAuthConfig> {
  return requestJson<GoogleAuthConfig>('/auth/google/config');
}

export type GoogleSignInResult =
  | { status: 'authenticated'; user: UserProfile }
  | { status: 'needs_registration'; signupToken: string; email: string; fullName: string };

export async function googleSignInRequest(
  credential: string,
  nonce: string
): Promise<GoogleSignInResult> {
  const data = await requestJson<Record<string, unknown>>('/auth/google', {
    method: 'POST',
    body: JSON.stringify({ credential, nonce }),
  });
  if (data.needs_registration === true && typeof data.signup_token === 'string') {
    return {
      status: 'needs_registration',
      signupToken: data.signup_token,
      email: typeof data.email === 'string' ? data.email : '',
      fullName: typeof data.full_name === 'string' ? data.full_name : '',
    };
  }
  const userObj = (data.user as Record<string, unknown> | undefined) ?? data;
  return { status: 'authenticated', user: mapUserProfile(userObj) };
}

export async function requestPasswordReset(email: string): Promise<{ message: string }> {
  return requestJson<{ message: string }>('/auth/password/forgot', {
    method: 'POST',
    body: JSON.stringify({ email }),
  });
}

export async function confirmPasswordReset(
  token: string,
  newPassword: string
): Promise<{ message: string }> {
  return requestJson<{ message: string }>('/auth/password/reset', {
    method: 'POST',
    body: JSON.stringify({ token, new_password: newPassword }),
  });
}

export async function updateProfile(fullName: string): Promise<UserProfile> {
  const data = await requestJson<Record<string, unknown>>('/users/me', {
    method: 'PATCH',
    body: JSON.stringify({ full_name: fullName }),
  });
  return mapUserProfile(data, fullName);
}

export async function changePassword(
  currentPassword: string,
  newPassword: string
): Promise<{ message: string }> {
  return requestJson<{ message: string }>('/users/me/change-password', {
    method: 'POST',
    body: JSON.stringify({
      current_password: currentPassword,
      new_password: newPassword,
    }),
  });
}

export async function logoutRequest(): Promise<void> {
  try {
    await fetch(`${API_BASE_URL}/auth/logout`, {
      method: 'POST',
      credentials: 'include',
      headers: buildMutationHeaders(),
    });
  } catch {
    // Clear local session even if backend is unreachable
  }
}

function normalizeProjectStatus(raw: unknown): string | undefined {
  if (typeof raw !== 'string') return undefined;
  const v = raw.toLowerCase();
  if (v === 'ready' || v === 'indexed' || v === 'completed' || v === 'runtime verified') {
    return 'Runtime verified';
  }
  if (v === 'created' || v === 'imported' || v === 'source confirmed') {
    return 'Source confirmed';
  }
  if (v === 'warning' || v === 'degraded' || v === 'scan warning') {
    return 'Scan warning';
  }
  if (v === 'error' || v === 'failed') {
    return 'Failed';
  }
  return raw;
}

function mapProjectItem(item: Record<string, unknown>, fallbackIdx = 0): ProjectItem {
  const sourceUri = typeof item.source_uri === 'string' ? item.source_uri : undefined;
  const sourceType = typeof item.source_type === 'string' ? item.source_type : undefined;
  const source =
    typeof item.source === 'string'
      ? item.source
      : sourceUri || sourceType;
  const lastScan =
    typeof item.lastScan === 'string'
      ? item.lastScan
      : typeof item.updated_at === 'string'
        ? new Date(item.updated_at).toLocaleString()
        : undefined;

  return {
    id: String(item.id ?? fallbackIdx),
    name: typeof item.name === 'string' ? item.name : '',
    source,
    files: typeof item.files === 'number' ? item.files : undefined,
    status: normalizeProjectStatus(item.status),
    lastScan,
    language: typeof item.language === 'string' ? item.language : undefined,
    branch: typeof item.branch === 'string' ? item.branch : undefined,
  };
}

export async function fetchProjects(): Promise<ProjectItem[]> {
  const data = await requestJson<unknown>('/projects');
  if (!Array.isArray(data)) {
    return [];
  }
  return data
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map((item, idx) => mapProjectItem(item, idx));
}

export async function createProject(input: {
  name: string;
  source: string;
  language?: string;
  sourceType?: 'github_url' | 'local_directory' | 'zip_upload';
  branch?: string;
  zipFile?: File;
}): Promise<ProjectItem> {
  if (input.sourceType === 'zip_upload' && input.zipFile) {
    const created = await requestJson<Record<string, unknown>>('/projects', {
      method: 'POST',
      body: JSON.stringify({
        name: input.name,
        source_type: 'zip_upload',
        source_uri: input.zipFile.name,
        description: input.language ? `Language: ${input.language}` : undefined,
      }),
    });
    const projectId = String(created.id ?? '');
    const formData = new FormData();
    formData.append('file', input.zipFile);
    const uploadResp = await fetch(
      `${API_BASE_URL}/projects/${encodeURIComponent(projectId)}/upload`,
      {
        method: 'POST',
        credentials: 'include',
        headers: buildMutationHeaders(),
        body: formData,
      }
    );
    if (!uploadResp.ok) {
      throw new ApiError(`ZIP upload failed (${uploadResp.status})`, 'http', uploadResp.status);
    }
    return {
      ...mapProjectItem(created),
      language: input.language,
    };
  }

  const trimmedSource = input.source.trim();
  const isUrl = /^https?:\/\//i.test(trimmedSource);
  const resolvedType = input.sourceType ?? (isUrl ? 'github_url' : 'local_directory');
  const item = await requestJson<Record<string, unknown>>('/projects', {
    method: 'POST',
    body: JSON.stringify({
      name: input.name,
      source_type: resolvedType,
      source_uri: trimmedSource,
      description: input.language ? `Language: ${input.language}` : undefined,
    }),
  });
  return {
    ...mapProjectItem(item),
    branch: input.branch,
    language: input.language,
  };
}

export async function fetchOrganizations(): Promise<OrganizationItem[]> {
  const data = await requestJson<unknown>('/organizations/me');
  if (!Array.isArray(data)) return [];
  return data
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map((item) => ({
      id: String(item.id ?? ''),
      name: typeof item.name === 'string' ? item.name : '',
      slug: typeof item.slug === 'string' ? item.slug : '',
      role: typeof item.role === 'string' ? item.role : 'developer',
      createdAt: typeof item.created_at === 'string' ? item.created_at : undefined,
    }));
}

export async function createOrganization(name: string): Promise<OrganizationItem> {
  const item = await requestJson<Record<string, unknown>>('/organizations', {
    method: 'POST',
    body: JSON.stringify({ name }),
  });
  return {
    id: String(item.id ?? ''),
    name: typeof item.name === 'string' ? item.name : name,
    slug: typeof item.slug === 'string' ? item.slug : '',
    role: typeof item.role === 'string' ? item.role : 'owner',
    createdAt: typeof item.created_at === 'string' ? item.created_at : undefined,
  };
}

export async function fetchOrganizationMembers(
  organizationId: string
): Promise<OrganizationMemberItem[]> {
  const data = await requestJson<unknown>(
    `/organizations/${encodeURIComponent(organizationId)}/members`
  );
  if (!Array.isArray(data)) return [];
  return data
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map((item) => ({
      userId: String(item.user_id ?? ''),
      email: typeof item.email === 'string' ? item.email : '',
      fullName: typeof item.full_name === 'string' ? item.full_name : '',
      role: typeof item.role === 'string' ? item.role : 'developer',
      createdAt: typeof item.created_at === 'string' ? item.created_at : undefined,
    }));
}

export async function addOrganizationMember(
  organizationId: string,
  email: string,
  role: string
): Promise<OrganizationMemberItem> {
  const item = await requestJson<Record<string, unknown>>(
    `/organizations/${encodeURIComponent(organizationId)}/members`,
    {
      method: 'POST',
      body: JSON.stringify({ email, role }),
    }
  );
  return {
    userId: String(item.user_id ?? ''),
    email: typeof item.email === 'string' ? item.email : email,
    fullName: typeof item.full_name === 'string' ? item.full_name : email,
    role: typeof item.role === 'string' ? item.role : role,
    createdAt: typeof item.created_at === 'string' ? item.created_at : undefined,
  };
}

function mapBackgroundJob(item: Record<string, unknown>): BackgroundJobItem {
  return {
    id: String(item.id ?? ''),
    projectId: typeof item.project_id === 'string' ? item.project_id : undefined,
    jobType: typeof item.job_type === 'string' ? item.job_type : 'job',
    status: typeof item.status === 'string' ? item.status : 'queued',
    celeryTaskId: typeof item.celery_task_id === 'string' ? item.celery_task_id : undefined,
    errorMessage: typeof item.error_message === 'string' ? item.error_message : undefined,
    createdAt: typeof item.created_at === 'string' ? item.created_at : undefined,
    updatedAt: typeof item.updated_at === 'string' ? item.updated_at : undefined,
  };
}

export async function enqueueProjectIndex(projectId: string): Promise<BackgroundJobItem> {
  const data = await requestJson<Record<string, unknown>>('/jobs/index', {
    method: 'POST',
    body: JSON.stringify({ project_id: projectId }),
  });
  return mapBackgroundJob(data);
}

export async function enqueueProjectWorkflow(
  projectId: string,
  instruction = 'Run full LangGraph multi-agent project analysis'
): Promise<BackgroundJobItem> {
  const data = await requestJson<Record<string, unknown>>('/jobs/workflow', {
    method: 'POST',
    body: JSON.stringify({ project_id: projectId, instruction }),
  });
  return mapBackgroundJob(data);
}

export async function fetchBackgroundJob(jobId: string): Promise<BackgroundJobItem> {
  const data = await requestJson<Record<string, unknown>>(
    `/jobs/${encodeURIComponent(jobId)}`
  );
  return mapBackgroundJob(data);
}

function mapVaultCredential(item: Record<string, unknown>): VaultCredentialItem {
  return {
    id: String(item.id ?? ''),
    name: typeof item.name === 'string' ? item.name : '',
    credentialType: typeof item.credential_type === 'string' ? item.credential_type : '',
    provider: typeof item.provider === 'string' ? item.provider : undefined,
    scope: typeof item.scope === 'string' ? item.scope : 'user',
    maskedValue: typeof item.masked_value === 'string' ? item.masked_value : '****',
    keyVersion: typeof item.key_version === 'number' ? item.key_version : 1,
    status: typeof item.status === 'string' ? item.status : 'active',
    lastRotatedAt: typeof item.last_rotated_at === 'string' ? item.last_rotated_at : undefined,
    createdAt: typeof item.created_at === 'string' ? item.created_at : undefined,
  };
}

export async function fetchVaultCredentials(): Promise<VaultCredentialItem[]> {
  const data = await requestJson<unknown>('/vault');
  if (!Array.isArray(data)) return [];
  return data
    .filter((i): i is Record<string, unknown> => Boolean(i && typeof i === 'object'))
    .map(mapVaultCredential);
}

export async function createVaultCredential(payload: {
  name: string;
  credential_type: string;
  secret_value: string;
  provider?: string;
  scope?: 'user' | 'project' | 'organization';
  project_id?: string;
}): Promise<VaultCredentialItem> {
  const data = await requestJson<Record<string, unknown>>('/vault', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  return mapVaultCredential(data);
}

export async function rotateVaultCredential(
  credentialId: string,
  secretValue: string
): Promise<VaultCredentialItem> {
  const data = await requestJson<Record<string, unknown>>(
    `/vault/${encodeURIComponent(credentialId)}/rotate`,
    {
      method: 'POST',
      body: JSON.stringify({ secret_value: secretValue }),
    }
  );
  return mapVaultCredential(data);
}

export async function revokeVaultCredential(
  credentialId: string,
  reason?: string
): Promise<VaultCredentialItem> {
  const data = await requestJson<Record<string, unknown>>(
    `/vault/${encodeURIComponent(credentialId)}/revoke`,
    {
      method: 'POST',
      body: JSON.stringify(reason ? { reason } : {}),
    }
  );
  return mapVaultCredential(data);
}

export async function deleteVaultCredential(credentialId: string): Promise<void> {
  const resp = await fetch(`${API_BASE_URL}/vault/${encodeURIComponent(credentialId)}`, {
    method: 'DELETE',
    credentials: 'include',
    headers: buildMutationHeaders(),
  });
  if (!resp.ok) {
    throw new ApiError(`Delete failed (${resp.status})`, 'http', resp.status);
  }
}

export async function testVaultCredential(
  credentialId: string
): Promise<{ id: string; status: string; verified: boolean; masked_value: string; message: string }> {
  return requestJson(`/vault/${encodeURIComponent(credentialId)}/test`, {
    method: 'POST',
    body: JSON.stringify({}),
  });
}

export interface SystemSmtpStatus {
  configured: boolean;
  provider: string;
  status: string;
  sender_email?: string;
  masked_password?: string;
  key_version?: number;
  last_verified_at?: string | null;
  last_rotated_at?: string | null;
}

export async function fetchSystemSmtpStatus(): Promise<SystemSmtpStatus> {
  return requestJson<SystemSmtpStatus>('/vault/system/smtp');
}

export async function configureSystemSmtp(payload: {
  sender_email: string;
  app_password: string;
  verify_smtp?: boolean;
  test_recipient?: string;
}): Promise<SystemSmtpStatus> {
  return requestJson<SystemSmtpStatus>('/vault/system/smtp', {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

export async function testSystemSmtp(
  testRecipient?: string
): Promise<{ verified: boolean; sender_email: string; last_verified_at?: string | null }> {
  return requestJson('/vault/system/smtp/test', {
    method: 'POST',
    body: JSON.stringify(testRecipient ? { test_recipient: testRecipient } : {}),
  });
}

function mapApproval(item: Record<string, unknown>): ApprovalItem {
  return {
    id: String(item.id ?? ''),
    projectId: typeof item.project_id === 'string' ? item.project_id : '',
    actionType: typeof item.action_type === 'string' ? item.action_type : '',
    status: typeof item.status === 'string' ? item.status : 'pending',
    requestedBy: typeof item.requested_by === 'string' ? item.requested_by : '',
    approvedBy: typeof item.approved_by === 'string' ? item.approved_by : undefined,
    resourceId: typeof item.resource_id === 'string' ? item.resource_id : undefined,
    decisionReason: typeof item.decision_reason === 'string' ? item.decision_reason : undefined,
    createdAt: typeof item.created_at === 'string' ? item.created_at : undefined,
  };
}

export async function fetchApprovals(statusFilter?: string): Promise<ApprovalItem[]> {
  const query = statusFilter && statusFilter !== 'all' ? `?status=${encodeURIComponent(statusFilter)}` : '';
  const data = await requestJson<unknown>(`/approvals${query}`);
  if (!Array.isArray(data)) return [];
  return data
    .filter((i): i is Record<string, unknown> => Boolean(i && typeof i === 'object'))
    .map(mapApproval);
}

export async function decideApproval(
  approvalId: string,
  decision: 'approve' | 'reject',
  reason?: string
): Promise<ApprovalItem> {
  const data = await requestJson<Record<string, unknown>>(
    `/approvals/${encodeURIComponent(approvalId)}/${decision}`,
    {
      method: 'POST',
      body: JSON.stringify(reason ? { reason } : {}),
    }
  );
  return mapApproval(data);
}

export async function fetchAuditLogs(): Promise<AuditLogItem[]> {
  const data = await requestJson<unknown>('/audit');
  if (!Array.isArray(data)) return [];
  return data
    .filter((i): i is Record<string, unknown> => Boolean(i && typeof i === 'object'))
    .map((item) => ({
      id: String(item.id ?? ''),
      projectId: typeof item.project_id === 'string' ? item.project_id : undefined,
      actorId: typeof item.actor_id === 'string' ? item.actor_id : undefined,
      action: typeof item.action === 'string' ? item.action : '',
      resourceType: typeof item.resource_type === 'string' ? item.resource_type : '',
      resourceId: typeof item.resource_id === 'string' ? item.resource_id : undefined,
      createdAt: typeof item.created_at === 'string' ? item.created_at : undefined,
    }));
}

export async function downloadAuditExport(format: 'json' | 'csv'): Promise<void> {
  const resp = await fetch(`${API_BASE_URL}/audit/export?format=${format}`, {
    credentials: 'include',
  });
  if (!resp.ok) {
    throw new ApiError(`Audit export failed (${resp.status})`, 'http', resp.status);
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `codelens-audit.${format}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export async function fetchMyQuotas(): Promise<QuotaItem[]> {
  const data = await requestJson<unknown>('/quotas/me');
  if (!Array.isArray(data)) return [];
  return data
    .filter((i): i is Record<string, unknown> => Boolean(i && typeof i === 'object'))
    .map((item) => ({
      id: String(item.id ?? ''),
      scope: typeof item.scope === 'string' ? item.scope : 'user',
      metric: typeof item.metric === 'string' ? item.metric : '',
      limitValue: typeof item.limit_value === 'number' ? item.limit_value : 0,
      usedValue: typeof item.used_value === 'number' ? item.used_value : 0,
      remainingValue: typeof item.remaining_value === 'number' ? item.remaining_value : 0,
    }));
}

export async function fetchAgents(): Promise<AgentRuntimeItem[]> {
  const data = await requestJson<unknown>('/agents/registry');
  if (!Array.isArray(data)) {
    return [];
  }
  return data
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map((item) => ({
      id: String(item.agent_id ?? item.id ?? ''),
      name: typeof item.name === 'string' ? item.name : undefined,
      description: typeof item.description === 'string' ? item.description : undefined,
      scope: typeof item.owner_module === 'string' ? item.owner_module : undefined,
      status: typeof item.status === 'string' ? item.status : 'Idle',
      runs: typeof item.runs === 'number' ? item.runs : undefined,
      lastRun: typeof item.lastRun === 'string' ? item.lastRun : undefined,
    }));
}

export async function triggerAgentRun(
  agentId: string,
  projectId?: string
): Promise<AgentRuntimeItem | null> {
  if (!projectId) {
    throw new ApiError('Import or select a project before running an agent.', 'http', 400);
  }
  const data = await requestJson<Record<string, unknown>>('/agents/run', {
    method: 'POST',
    body: JSON.stringify({
      project_id: projectId,
      instruction: `Run ${agentId} agent`,
      agents: [agentId],
    }),
  });
  if (!data || typeof data !== 'object') return null;
  return {
    id: agentId,
    status: typeof data.status === 'string' ? data.status : 'Active',
    lastRun: new Date().toLocaleTimeString(),
  };
}

export async function triggerAllAgentsRun(
  agentIds: string[],
  projectId?: string
): Promise<Record<string, AgentRuntimeItem>> {
  if (!projectId) {
    throw new ApiError('Import or select a project before running agents.', 'http', 400);
  }
  const data = await requestJson<Record<string, unknown>>('/agents/run', {
    method: 'POST',
    body: JSON.stringify({
      project_id: projectId,
      instruction: `Run ${agentIds.length} workspace agents`,
      agents: agentIds,
    }),
  });
  const now = new Date().toLocaleTimeString();
  const outputs =
    data && typeof data === 'object' && data.agent_outputs && typeof data.agent_outputs === 'object'
      ? (data.agent_outputs as Record<string, Record<string, unknown>>)
      : {};
  const result: Record<string, AgentRuntimeItem> = {};
  for (const id of agentIds) {
    const out = outputs[id];
    result[id] = {
      id,
      status:
        out && typeof out.status === 'string'
          ? out.status
          : typeof data?.status === 'string'
            ? data.status
            : 'completed',
      lastRun: now,
    };
  }
  return result;
}

export async function registerCustomAgent(payload: {
  name: string;
  description: string;
  capabilities?: string[];
}): Promise<AgentRuntimeItem> {
  const data = await requestJson<Record<string, unknown>>('/agents/registry', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  return {
    id: String(data.agent_id ?? ''),
    name: typeof data.name === 'string' ? data.name : String(data.agent_id ?? ''),
    description: typeof data.description === 'string' ? data.description : undefined,
    scope: typeof data.owner_module === 'string' ? data.owner_module : undefined,
    status: 'Idle',
  };
}

export async function generateArtifact(input: {
  projectId: string;
  templateId: string;
}): Promise<{ filename?: string; content: string }> {
  const data = await requestJson<Record<string, unknown>>('/generator', {
    method: 'POST',
    body: JSON.stringify(input),
  });
  return {
    filename: typeof data.filename === 'string' ? data.filename : undefined,
    content: typeof data.content === 'string' ? data.content : '',
  };
}

export interface GeneratedProjectResponse {
  project_name: string;
  slug: string;
  stack: string;
  include_database: boolean;
  entry_command: string;
  files: Array<{ path: string; language: string; content: string }>;
  verified: boolean;
  verification_status: string;
  verification_exit_code?: number | null;
  verification_stdout: string;
  verification_stderr: string;
  verification_error?: string | null;
}

export async function generateProject(input: {
  project_name: string;
  description: string;
  stack?: 'auto' | 'python-fastapi' | 'node-express';
  verify_in_sandbox?: boolean;
}): Promise<GeneratedProjectResponse> {
  return requestJson<GeneratedProjectResponse>('/generator/project', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export async function downloadGeneratedProjectZip(input: {
  project_name: string;
  description: string;
  stack?: 'auto' | 'python-fastapi' | 'node-express';
}): Promise<Blob> {
  const headers = buildMutationHeaders({ 'Content-Type': 'application/json' });
  const res = await fetch(`${API_BASE_URL}/generator/project/download`, {
    method: 'POST',
    credentials: 'include',
    headers,
    body: JSON.stringify({ ...input, verify_in_sandbox: false }),
  });
  if (!res.ok) {
    throw new ApiError(`Download failed (${res.status})`, 'http', res.status);
  }
  return res.blob();
}

export interface FeatureFlagItem {
  id: string;
  key: string;
  description: string;
  environment: string;
  enabled: boolean;
  rollout_percentage: number;
  project_id: string | null;
}

export async function fetchFeatureFlags(projectId?: string): Promise<FeatureFlagItem[]> {
  const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : '';
  return requestJson<FeatureFlagItem[]>(`/flags${qs}`);
}

export async function createFeatureFlag(input: {
  key: string;
  description?: string;
  environment?: 'development' | 'staging' | 'production';
  enabled?: boolean;
  rollout_percentage?: number;
  project_id?: string;
}): Promise<FeatureFlagItem> {
  return requestJson<FeatureFlagItem>('/flags', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export async function toggleFeatureFlag(flagId: string, enabled: boolean): Promise<FeatureFlagItem> {
  return requestJson<FeatureFlagItem>(`/flags/${encodeURIComponent(flagId)}`, {
    method: 'PATCH',
    body: JSON.stringify({ enabled }),
  });
}

export async function deleteFeatureFlag(flagId: string): Promise<void> {
  await requestJson<unknown>(`/flags/${encodeURIComponent(flagId)}`, {
    method: 'DELETE',
  });
}

export interface GeneratedUiResponse {
  component_name: string;
  filename: string;
  test_filename: string;
  tsx_code: string;
  test_code: string;
}

export async function generateUiComponent(input: {
  component_name: string;
  prompt: string;
  design_notes?: string;
}): Promise<GeneratedUiResponse> {
  return requestJson<GeneratedUiResponse>('/generator/ui', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}
