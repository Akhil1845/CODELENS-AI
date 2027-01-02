export type EvidenceStatus =
  | "source_confirmed"
  | "configuration_confirmed"
  | "runtime_verified"
  | "inferred"
  | "unknown"
  | "not_detected"
  | "not_implemented"
  | "blocked";

export type ProjectSourceType =
  | "github_url"
  | "zip_archive"
  | "local_directory"
  | "deployed_url"
  | "natural_language";

export interface HealthComponentStatus {
  name: string;
  healthy: boolean;
  status: string;
  details?: string | null;
}

export interface HealthStatus {
  status: string;
  app_name: string;
  version: string;
  components: HealthComponentStatus[];
  timestamp: string;
}

export interface Project {
  id: string;
  name: string;
  description?: string | null;
  source_type: ProjectSourceType | string;
  source_uri?: string | null;
  workspace_path?: string | null;
  status: string;
  owner_id?: string | null;
  created_at: string;
  updated_at: string;
}

export interface EvidenceItem {
  source: string;
  file_path?: string | null;
  line_start?: number | null;
  line_end?: number | null;
  snippet?: string | null;
  status: EvidenceStatus;
  confidence: number;
  collector: string;
}

export interface TechnologyMatch {
  name: string;
  category: string;
  version?: string | null;
  status: EvidenceStatus;
  evidence: EvidenceItem[];
  notes?: string | null;
}

export interface Finding {
  id: string;
  title: string;
  description: string;
  category: string;
  severity: string;
  evidence_status: EvidenceStatus;
  file_path?: string | null;
  line_start?: number | null;
  line_end?: number | null;
  recommendation?: string | null;
}

export interface IntelligenceReport {
  project_id: string;
  project_path: string;
  file_count: number;
  total_lines: number;
  languages: TechnologyMatch[];
  frameworks: TechnologyMatch[];
  dependencies: TechnologyMatch[];
  databases: TechnologyMatch[];
  apis: TechnologyMatch[];
  llms: TechnologyMatch[];
  agents: TechnologyMatch[];
  rag_components: TechnologyMatch[];
  infrastructure: TechnologyMatch[];
  architecture_summary: string;
  findings: Finding[];
  warnings: string[];
}

export interface Citation {
  project_id: string;
  document_id: string;
  file_path: string;
  line_start: number;
  line_end: number;
  chunk_id: string;
  score: number;
  excerpt: string;
  content_hash: string;
}

export interface ChatAskResponse {
  conversation_id: string;
  project_id: string;
  answer: string;
  answer_status: EvidenceStatus;
  citations: Citation[];
  llm_provider?: string | null;
  llm_used: boolean;
  warnings: string[];
}

export interface ChatMessageItem {
  role: "user" | "assistant" | string;
  content: string;
  citations?: Citation[];
  created_at?: string;
}

export interface ChatConversation {
  id: string;
  project_id: string;
  title: string;
  messages: ChatMessageItem[];
  updated_at: string;
}

export interface OllamaModelInfo {
  name: string;
  size?: number | null;
  digest?: string | null;
  modified_at?: string | null;
  details?: {
    family?: string;
    parameter_size?: string;
    quantization_level?: string;
    [key: string]: unknown;
  };
}

export interface OllamaStatusResponse {
  configured: boolean;
  reachable: boolean;
  default_model: string;
  models: OllamaModelInfo[];
  error_type?: string | null;
  error?: string | null;
}

export interface OllamaPullProgressEvent {
  status: string;
  digest?: string;
  total?: number;
  completed?: number;
  percentage?: number;
  error?: string;
}

export interface CodeAnalysisReport {
  project_id: string;
  files_analyzed: number;
  symbols: Array<{
    name: string;
    kind: string;
    file_path: string;
    line_start: number;
    line_end: number;
    complexity: number;
  }>;
  findings: Finding[];
  average_complexity: number;
  max_complexity: number;
  status: EvidenceStatus;
  errors: string[];
}

export interface SecurityScanReport {
  project_id: string;
  scanners_executed: string[];
  scanners_unavailable: Record<string, string>;
  findings: Finding[];
  status: EvidenceStatus;
}

export interface TestRunReport {
  project_id: string;
  runner: string;
  executed: boolean;
  status: EvidenceStatus;
  total: number;
  passed: number;
  failed: number;
  skipped: number;
  exit_code?: number | null;
  output: string;
  duration_seconds: number;
}

export interface AgentDescriptor {
  agent_id: string;
  name: string;
  description: string;
  owner_module: string;
  depends_on: string[];
  supports_parallel: boolean;
}

export interface AgentRunRequest {
  project_id: string;
  instruction: string;
  agents?: string[];
  workflow_name?: string;
  auto_route?: boolean;
  provider?: string;
  model?: string;
  max_retries?: number;
  timeout_seconds?: number;
  parameters?: Record<string, unknown>;
}

export interface AgentPendingAction {
  agent_id: string;
  action: string;
  files: string[];
  requires_approval: boolean;
  applied: boolean;
}

export interface AgentRunProgress {
  total_agents: number;
  finished_agents: number;
  percent: number;
  last_event?: string | null;
}

export interface AgentRunResponse {
  execution_id: string;
  project_id: string;
  task_id?: string | null;
  thread_id?: string | null;
  status: string;
  routing_reason?: string;
  execution_plan: string[];
  agent_outputs: Record<string, Record<string, unknown>>;
  summary: string;
  errors: string[];
  awaiting_approval?: boolean;
  approval_gate?: Record<string, unknown>;
  pending_actions?: AgentPendingAction[];
  fix_verification?: Record<string, unknown>;
  progress?: AgentRunProgress;
  evaluation_summary?: Record<string, unknown>;
}

export interface AgentExecutionEvent {
  task_id: string;
  project_id: string;
  node: string;
  event: string;
  status?: string | null;
  agent_id?: string | null;
  attempt?: number | null;
  duration_seconds?: number | null;
  details?: Record<string, unknown>;
  timestamp?: string;
}

export interface DevOpsActionProposal {
  project_id: string;
  action_type: string;
  target: string;
  requires_approval: boolean;
  deployment_status: string;
  details: Record<string, unknown>;
}
