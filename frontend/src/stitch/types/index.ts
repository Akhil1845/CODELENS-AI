export type ProjectStatus = 'Runtime verified' | 'Source confirmed' | 'Scan warning' | 'Failed';

export type HealthStatus = 'Healthy' | 'Degraded' | 'Offline' | 'Unreachable' | 'Checking' | 'Unknown';

export type AgentStatus = 'Active' | 'Idle' | 'Warning' | 'Unknown';

// TODO: Align field names with the FastAPI /openapi.json schemas once available.
export interface ProjectItem {
  id: string;
  name: string;
  source?: string;
  files?: number;
  status?: ProjectStatus | string;
  lastScan?: string;
  language?: string;
  branch?: string;
}

export interface AgentDefinition {
  id: string;
  name: string;
  description: string;
}

// TODO: Align agent runtime fields with the FastAPI /openapi.json schema once available.
export interface AgentRuntimeItem {
  id: string;
  name?: string;
  description?: string;
  scope?: string;
  status?: AgentStatus | string;
  runs?: number;
  lastRun?: string;
}

export interface ServiceDefinition {
  id: string;
  name: string;
}

// TODO: Align service health fields with the FastAPI /api/v1/health response schema.
export interface ServiceHealthItem {
  id: string;
  name: string;
  endpoint?: string;
  status: HealthStatus;
  latencyMs?: number;
  lastCheck?: string;
}

export interface GeneratorTemplateDefinition {
  id: string;
  name: string;
  target: string;
  description: string;
}

// TODO: Align user profile fields with the FastAPI auth response schema.
export interface UserProfile {
  id?: string;
  name: string;
  email: string;
  role?: string;
  organization?: string;
  isActive?: boolean;
  createdAt?: string;
}

export type AuthTabMode = 'signin' | 'create';

export type AsyncHealthState = 'loading' | 'healthy' | 'degraded' | 'unreachable';

export type ThemeMode = 'light' | 'dark';

export interface OrganizationItem {
  id: string;
  name: string;
  slug: string;
  role: string;
  createdAt?: string;
}

export interface OrganizationMemberItem {
  userId: string;
  email: string;
  fullName: string;
  role: string;
  createdAt?: string;
}

export interface BackgroundJobItem {
  id: string;
  projectId?: string;
  jobType: string;
  status: string;
  celeryTaskId?: string;
  errorMessage?: string;
  createdAt?: string;
  updatedAt?: string;
}

export interface VaultCredentialItem {
  id: string;
  name: string;
  credentialType: string;
  provider?: string;
  scope: string;
  maskedValue: string;
  keyVersion: number;
  status: string;
  lastRotatedAt?: string;
  createdAt?: string;
}

export interface ApprovalItem {
  id: string;
  projectId: string;
  actionType: string;
  status: string;
  requestedBy: string;
  approvedBy?: string;
  resourceId?: string;
  decisionReason?: string;
  createdAt?: string;
}

export interface AuditLogItem {
  id: string;
  projectId?: string;
  actorId?: string;
  action: string;
  resourceType: string;
  resourceId?: string;
  createdAt?: string;
}

export interface QuotaItem {
  id: string;
  scope: string;
  metric: string;
  limitValue: number;
  usedValue: number;
  remainingValue: number;
}
