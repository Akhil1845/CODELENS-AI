import { STATIC_SERVICES } from '../constants/product';
import {
  AgentRuntimeItem,
  AsyncHealthState,
  HealthStatus,
  ProjectItem,
  ServiceHealthItem,
  UserProfile,
} from '../types';

/**
 * Single configurable API client for the existing FastAPI backend under /api/v1/*.
 * Configure the base URL via VITE_API_BASE_URL (defaults to "/api/v1").
 */
export const API_BASE_URL =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim().replace(/\/+$/, '') ||
  '/api/v1';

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
  const headers = new Headers(init.headers);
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

  if (response.status >= 500) {
    throw new ApiError("Can't reach server", 'unreachable', response.status);
  }

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    if (contentType.includes('application/json')) {
      try {
        const body = (await response.json()) as { detail?: string; message?: string };
        if (typeof body.detail === 'string') {
          message = body.detail;
        } else if (typeof body.message === 'string') {
          message = body.message;
        }
      } catch {
        // Keep status message
      }
    }

    if (response.status === 401) {
      throw new ApiError(message, 'unauthorized', 401);
    }
    if (response.status === 409) {
      throw new ApiError(message, 'conflict', 409);
    }
    if (response.status === 404) {
      throw new ApiError("Can't reach server", 'unreachable', 404);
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
  if (v === 'offline' || v === 'down' || v === 'error' || v === 'unhealthy') return 'Offline';
  return 'Unknown';
}

/**
 * Checks backend health via GET /api/v1/health.
 * TODO: Confirm the exact response schema from FastAPI /openapi.json.
 * Currently handles either a top-level health status or a per-service map/list without
 * inventing statuses, latencies, or timestamps when fields are absent.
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
      const nestedServices =
        record.services && typeof record.services === 'object'
          ? (record.services as Record<string, unknown>)
          : null;

      services = STATIC_SERVICES.map((svc) => {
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

// TODO: Confirm login endpoint path, request payload, and response schema with FastAPI /openapi.json.
export async function loginRequest(email: string, password: string): Promise<UserProfile> {
  const data = await requestJson<Record<string, unknown>>('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
  });
  const userObj = (data.user as Record<string, unknown> | undefined) ?? data;
  return {
    name: typeof userObj.name === 'string' ? userObj.name : email,
    email: typeof userObj.email === 'string' ? userObj.email : email,
    role: typeof userObj.role === 'string' ? userObj.role : undefined,
    organization: typeof userObj.organization === 'string' ? userObj.organization : undefined,
  };
}

// TODO: Confirm registration endpoint path, request payload, and response schema with FastAPI /openapi.json.
export async function registerRequest(payload: {
  name: string;
  email: string;
  password: string;
}): Promise<UserProfile> {
  const data = await requestJson<Record<string, unknown>>('/auth/register', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  const userObj = (data.user as Record<string, unknown> | undefined) ?? data;
  return {
    name: typeof userObj.name === 'string' ? userObj.name : payload.name,
    email: typeof userObj.email === 'string' ? userObj.email : payload.email,
    role: typeof userObj.role === 'string' ? userObj.role : undefined,
    organization: typeof userObj.organization === 'string' ? userObj.organization : undefined,
  };
}

// TODO: Confirm logout endpoint path with FastAPI /openapi.json.
export async function logoutRequest(): Promise<void> {
  try {
    await fetch(`${API_BASE_URL}/auth/logout`, {
      method: 'POST',
      credentials: 'include',
    });
  } catch {
    // Clearing local session state even if backend cannot be reached
  }
}

// TODO: Confirm projects list endpoint path and response schema with FastAPI /openapi.json.
export async function fetchProjects(): Promise<ProjectItem[]> {
  const data = await requestJson<unknown>('/projects');
  if (!Array.isArray(data)) {
    return [];
  }
  return data
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map((item, idx) => ({
      id: String(item.id ?? idx),
      name: typeof item.name === 'string' ? item.name : '',
      source: typeof item.source === 'string' ? item.source : undefined,
      files: typeof item.files === 'number' ? item.files : undefined,
      status: typeof item.status === 'string' ? item.status : undefined,
      lastScan: typeof item.lastScan === 'string' ? item.lastScan : undefined,
      language: typeof item.language === 'string' ? item.language : undefined,
      branch: typeof item.branch === 'string' ? item.branch : undefined,
    }));
}

// TODO: Confirm project import/create endpoint path, request body, and response schema with FastAPI /openapi.json.
export async function createProject(input: {
  name: string;
  source: string;
  language?: string;
}): Promise<ProjectItem> {
  const item = await requestJson<Record<string, unknown>>('/projects', {
    method: 'POST',
    body: JSON.stringify(input),
  });
  return {
    id: String(item.id ?? ''),
    name: typeof item.name === 'string' ? item.name : input.name,
    source: typeof item.source === 'string' ? item.source : input.source,
    files: typeof item.files === 'number' ? item.files : undefined,
    status: typeof item.status === 'string' ? item.status : undefined,
    lastScan: typeof item.lastScan === 'string' ? item.lastScan : undefined,
    language: typeof item.language === 'string' ? item.language : input.language,
    branch: typeof item.branch === 'string' ? item.branch : undefined,
  };
}

// TODO: Confirm agents status/list endpoint path and response schema with FastAPI /openapi.json.
export async function fetchAgents(): Promise<AgentRuntimeItem[]> {
  const data = await requestJson<unknown>('/agents');
  if (!Array.isArray(data)) {
    return [];
  }
  return data
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map((item) => ({
      id: String(item.id ?? ''),
      scope: typeof item.scope === 'string' ? item.scope : undefined,
      status: typeof item.status === 'string' ? item.status : undefined,
      runs: typeof item.runs === 'number' ? item.runs : undefined,
      lastRun: typeof item.lastRun === 'string' ? item.lastRun : undefined,
    }));
}

// TODO: Confirm agent execution endpoint path, request body, and response schema with FastAPI /openapi.json.
export async function triggerAgentRun(agentId: string): Promise<AgentRuntimeItem | null> {
  const data = await requestJson<Record<string, unknown>>(
    `/agents/${encodeURIComponent(agentId)}/run`,
    { method: 'POST' }
  );
  if (!data || typeof data !== 'object') return null;
  return {
    id: String(data.id ?? agentId),
    scope: typeof data.scope === 'string' ? data.scope : undefined,
    status: typeof data.status === 'string' ? data.status : undefined,
    runs: typeof data.runs === 'number' ? data.runs : undefined,
    lastRun: typeof data.lastRun === 'string' ? data.lastRun : undefined,
  };
}

// TODO: Confirm code generation endpoint path, request body, and response schema with FastAPI /openapi.json.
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
