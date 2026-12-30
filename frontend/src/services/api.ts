import axios from "axios";
import type {
  AgentDescriptor,
  AgentExecutionEvent,
  AgentRunRequest,
  AgentRunResponse,
  ChatAskResponse,
  ChatConversation,
  CodeAnalysisReport,
  DevOpsActionProposal,
  HealthStatus,
  IntelligenceReport,
  OllamaPullProgressEvent,
  OllamaStatusResponse,
  Project,
  ProjectSourceType,
  SecurityScanReport,
  TestRunReport,
} from "@/types/api";

const baseURL = import.meta.env.VITE_API_BASE_URL || "/api/v1";

export const apiClient = axios.create({
  baseURL,
  timeout: 30000,
  withCredentials: true,
  headers: {
    "Content-Type": "application/json",
  },
});

function readCsrfCookie(): string | null {
  try {
    const match = document.cookie
      .split("; ")
      .find((row) => row.startsWith("codelens_csrf="));
    return match ? decodeURIComponent(match.split("=").slice(1).join("=")) : null;
  } catch {
    return null;
  }
}

apiClient.interceptors.request.use((config) => {
  const method = (config.method || "get").toUpperCase();
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    const csrf = readCsrfCookie();
    if (csrf) {
      config.headers["X-CSRF-Token"] = csrf;
    }
  }
  return config;
});

export const codelensApi = {
  getHealth: async (): Promise<HealthStatus> => {
    const { data } = await apiClient.get<HealthStatus>("/health");
    return data;
  },

  listProjects: async (): Promise<Project[]> => {
    const { data } = await apiClient.get<Project[]>("/projects");
    return data;
  },

  createProject: async (payload: {
    name: string;
    description?: string;
    source_type: ProjectSourceType;
    source_uri?: string;
  }): Promise<Project> => {
    const { data } = await apiClient.post<Project>("/projects", payload);
    return data;
  },

  importProject: async (payload: {
    name: string;
    source_type: ProjectSourceType;
    source_uri?: string;
    description?: string;
    auto_index?: boolean;
  }) => {
    const { data } = await apiClient.post<{ project: Project; import_details: Record<string, unknown> }>(
      "/projects/import",
      payload
    );
    return data;
  },

  getProject: async (projectId: string): Promise<Project> => {
    const { data } = await apiClient.get<Project>(`/projects/${projectId}`);
    return data;
  },

  listProjectFiles: async (
    projectId: string
  ): Promise<
    Array<{
      id: string;
      relative_path: string;
      language?: string | null;
      size_bytes: number;
      sha256: string;
    }>
  > => {
    const { data } = await apiClient.get(`/projects/${projectId}/files`);
    return data;
  },

  uploadProjectZip: async (projectId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    const { data } = await apiClient.post(`/projects/${projectId}/upload`, form, {
      headers: { "Content-Type": "multipart/form-data" },
    });
    return data;
  },

  analyzeIntelligence: async (projectId: string): Promise<IntelligenceReport> => {
    const { data } = await apiClient.post<IntelligenceReport>("/intelligence/analyze", {
      project_id: projectId,
    });
    return data;
  },

  ingestKnowledge: async (projectId: string) => {
    const { data } = await apiClient.post("/knowledge/ingest", { project_id: projectId });
    return data;
  },

  askChat: async (payload: {
    project_id: string;
    question: string;
    conversation_id?: string;
  }): Promise<ChatAskResponse> => {
    const { data } = await apiClient.post<ChatAskResponse>("/chat/ask", payload);
    return data;
  },

  listConversations: async (projectId: string): Promise<ChatConversation[]> => {
    const { data } = await apiClient.get<ChatConversation[]>(
      `/chat/${encodeURIComponent(projectId)}/conversations`
    );
    return data;
  },

  searchConversations: async (projectId: string, query: string): Promise<ChatConversation[]> => {
    const { data } = await apiClient.get<ChatConversation[]>(
      `/chat/${encodeURIComponent(projectId)}/conversations/search`,
      { params: { q: query } }
    );
    return data;
  },

  getConversation: async (
    projectId: string,
    conversationId: string
  ): Promise<ChatConversation> => {
    const { data } = await apiClient.get<ChatConversation>(
      `/chat/${encodeURIComponent(projectId)}/conversations/${encodeURIComponent(conversationId)}`
    );
    return data;
  },

  exportConversation: async (
    projectId: string,
    conversationId: string,
    format: "markdown" | "json" = "markdown"
  ): Promise<string> => {
    const { data } = await apiClient.get<string | Record<string, unknown>>(
      `/chat/${encodeURIComponent(projectId)}/conversations/${encodeURIComponent(conversationId)}/export`,
      {
        params: { format },
        responseType: format === "json" ? "json" : "text",
      }
    );
    return typeof data === "string" ? data : JSON.stringify(data, null, 2);
  },

  analyzeCode: async (projectId: string): Promise<CodeAnalysisReport> => {
    const { data } = await apiClient.post<CodeAnalysisReport>("/code/analyze", {
      project_id: projectId,
    });
    return data;
  },

  executeCode: async (payload: { project_id: string; code: string; language?: string }) => {
    const { data } = await apiClient.post("/code/execute", {
      project_id: payload.project_id,
      language: payload.language || "python",
      code: payload.code,
    });
    return data;
  },

  traceCode: async (payload: { project_id: string; code: string; language?: string }) => {
    const { data } = await apiClient.post("/code/trace", {
      project_id: payload.project_id,
      language: payload.language || "python",
      code: payload.code,
    });
    return data;
  },

  reproduceBug: async (payload: {
    project_id: string;
    bug_description: string;
    reproduction_code?: string;
    expected_output?: string;
  }) => {
    const { data } = await apiClient.post("/debugging/reproduce", payload);
    return data;
  },

  proposePatch: async (payload: {
    project_id: string;
    file_path: string;
    proposed_content: string;
    reason: string;
  }) => {
    const { data } = await apiClient.post("/debugging/patches/propose", payload);
    return data;
  },

  applyPatch: async (patchId: string, projectId: string, approved: boolean) => {
    const { data } = await apiClient.post(`/debugging/patches/${encodeURIComponent(patchId)}/apply`, {
      project_id: projectId,
      approved,
    });
    return data;
  },

  rollbackPatch: async (patchId: string, projectId: string) => {
    const { data } = await apiClient.post(
      `/debugging/patches/${encodeURIComponent(patchId)}/rollback`,
      { project_id: projectId, approved: true }
    );
    return data;
  },

  analyzeTraceback: async (payload: { project_id: string; traceback_text: string }) => {
    const { data } = await apiClient.post("/debugging/analyze-trace", payload);
    return data;
  },

  scanSecurity: async (projectId: string): Promise<SecurityScanReport> => {
    const { data } = await apiClient.post<SecurityScanReport>("/security/scan", {
      project_id: projectId,
    });
    return data;
  },

  generateSbom: async (projectId: string) => {
    const { data } = await apiClient.post("/security/sbom", {
      project_id: projectId,
    });
    return data;
  },

  runTests: async (projectId: string): Promise<TestRunReport> => {
    const { data } = await apiClient.post<TestRunReport>("/testing/run", {
      project_id: projectId,
    });
    return data;
  },

  listAgentRegistry: async (): Promise<AgentDescriptor[]> => {
    const { data } = await apiClient.get<AgentDescriptor[]>("/agents/registry");
    return data;
  },

  listModelProviders: async (): Promise<Record<string, unknown>> => {
    const { data } = await apiClient.get<Record<string, unknown>>("/agents/models");
    return data;
  },

  getOllamaStatus: async (): Promise<OllamaStatusResponse> => {
    const { data } = await apiClient.get<OllamaStatusResponse>("/agents/models/ollama/status");
    return data;
  },

  pullOllamaModelStream: async (
    model: string,
    onEvent: (event: OllamaPullProgressEvent) => void,
    signal?: AbortSignal
  ): Promise<void> => {
    const token = localStorage.getItem("codelens_token");
    const response = await fetch(`${baseURL}/agents/models/ollama/pull`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ model }),
      signal,
    });

    if (!response.ok) {
      const text = await response.text();
      throw new Error(text || `Failed to start Ollama pull (HTTP ${response.status}).`);
    }
    if (!response.body) {
      throw new Error("Streaming response body is unavailable.");
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) continue;
        onEvent(JSON.parse(trimmed) as OllamaPullProgressEvent);
      }
    }
    if (buffer.trim()) {
      onEvent(JSON.parse(buffer.trim()) as OllamaPullProgressEvent);
    }
  },

  runAgents: async (payload: AgentRunRequest): Promise<AgentRunResponse> => {
    const { data } = await apiClient.post<AgentRunResponse>("/agents/run", payload);
    return data;
  },

  streamAgents: async (
    payload: AgentRunRequest,
    onEvent: (event: AgentExecutionEvent) => void
  ): Promise<AgentRunResponse> => {
    const csrf = readCsrfCookie();
    const response = await fetch(`${baseURL}/agents/run/stream`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...(csrf ? { "X-CSRF-Token": csrf } : {}),
      },
      body: JSON.stringify(payload),
    });
    if (!response.ok || !response.body) {
      throw new Error(`Agent run failed with HTTP ${response.status}`);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let result: AgentRunResponse | null = null;
    for (;;) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value ?? new Uint8Array(), { stream: !done });
      const { messages, rest } = parseSseMessages(buffer);
      buffer = rest;
      for (const message of messages) {
        if (message.event === "progress") onEvent(message.data as AgentExecutionEvent);
        else if (message.event === "result") result = message.data as AgentRunResponse;
        else if (message.event === "error") {
          throw new Error(String((message.data as { detail?: string }).detail ?? "Agent run failed"));
        }
      }
      if (done) break;
    }
    if (!result) throw new Error("Agent run stream ended without a result.");
    return result;
  },

  resolveAgentApproval: async (
    threadId: string,
    payload: { approved: boolean; actor?: string; reason?: string }
  ): Promise<AgentRunResponse> => {
    const { data } = await apiClient.post<AgentRunResponse>(
      `/agents/approvals/${encodeURIComponent(threadId)}`,
      payload
    );
    return data;
  },

  prepareDeployment: async (payload: {
    project_id: string;
    provider: string;
    environment: string;
  }): Promise<DevOpsActionProposal> => {
    const { data } = await apiClient.post<DevOpsActionProposal>("/deployment/prepare", payload);
    return data;
  },

  detectDeploymentApp: async (projectId: string) => {
    const { data } = await apiClient.post("/deployment/detect", { project_id: projectId });
    return data;
  },

  generateDockerConfigs: async (projectId: string) => {
    const { data } = await apiClient.post("/deployment/docker/generate", {
      project_id: projectId,
      include_dockerfile: true,
      include_compose: true,
    });
    return data;
  },

  generateProviderConfig: async (payload: {
    project_id: string;
    provider: string;
    environment: string;
  }) => {
    const { data } = await apiClient.post("/deployment/config/generate", payload);
    return data;
  },

  validateDeploymentPreflight: async (payload: {
    project_id: string;
    environment: string;
    build_command?: string;
  }) => {
    const { data } = await apiClient.post("/deployment/validate", payload);
    return data;
  },

  getDeploymentHistory: async (projectId: string) => {
    const { data } = await apiClient.get(`/deployment/history/${encodeURIComponent(projectId)}`);
    return data;
  },

  prepareRollback: async (payload: {
    project_id: string;
    target_revision: string;
    environment: string;
  }): Promise<DevOpsActionProposal> => {
    const { data } = await apiClient.post<DevOpsActionProposal>(
      "/deployment/rollback/prepare",
      payload
    );
    return data;
  },

  runBrowserTest: async (payload: { project_id: string; target_url: string }) => {
    const { data } = await apiClient.post("/deployment/browser-test", payload);
    return data;
  },

  inspectWorkflows: async (projectId: string) => {
    const { data } = await apiClient.post("/github/workflows/inspect", {
      project_id: projectId,
    });
    return data;
  },

  analyzeCiLogs: async (payload: { project_id: string; log_text: string; job_name?: string }) => {
    const { data } = await apiClient.post("/github/logs/analyze", payload);
    return data;
  },

  login: async (payload: { email: string; password: string }) => {
    const { data } = await apiClient.post("/auth/login", payload);
    return data;
  },

  register: async (payload: { email: string; full_name: string; password: string }) => {
    const { data } = await apiClient.post("/auth/register", payload);
    return data;
  },

  scanAccessibility: async (projectId: string) => {
    const { data } = await apiClient.post("/security/accessibility", { project_id: projectId });
    return data;
  },

  listReleases: async (projectId: string) => {
    const { data } = await apiClient.get("/releases", { params: { project_id: projectId } });
    return data;
  },

  createRelease: async (payload: {
    project_id: string;
    version: string;
    title: string;
    changelog?: string;
  }) => {
    const { data } = await apiClient.post("/releases", payload);
    return data;
  },

  publishRelease: async (releaseId: string) => {
    const { data } = await apiClient.post(`/releases/${encodeURIComponent(releaseId)}/publish`);
    return data;
  },

  listComments: async (projectId: string) => {
    const { data } = await apiClient.get(`/projects/${encodeURIComponent(projectId)}/comments`);
    return data;
  },

  createComment: async (
    projectId: string,
    payload: { file_path?: string; line_number?: number; body: string }
  ) => {
    const { data } = await apiClient.post(
      `/projects/${encodeURIComponent(projectId)}/comments`,
      payload
    );
    return data;
  },

  resolveComment: async (projectId: string, commentId: string) => {
    const { data } = await apiClient.post(
      `/projects/${encodeURIComponent(projectId)}/comments/${encodeURIComponent(commentId)}/resolve`
    );
    return data;
  },

  listProjectReports: async (projectId: string) => {
    const { data } = await apiClient.get<
      Array<{
        id: string;
        project_id: string;
        report_type: string;
        evidence_status: string;
        summary: string;
        payload: Record<string, unknown>;
        created_at: string;
      }>
    >(`/reports/${encodeURIComponent(projectId)}`);
    return data;
  },

  getArchitectureGraph: async (projectId: string) => {
    const { data } = await apiClient.post<{
      project_id: string;
      mermaid: string;
      diagrams?: Record<string, string>;
      nodes: Array<{ id: string; label: string; kind: string; evidence: string }>;
      edges: Array<{ from: string; to: string; label: string; status: string }>;
      evidence_note: string;
    }>("/intelligence/architecture-graph", { project_id: projectId });
    return data;
  },

  listOllamaModels: async () => {
    const { data } = await apiClient.get<{
      online: boolean;
      base_url: string;
      models: Array<{ name: string; size_bytes: number }>;
      error: string | null;
    }>("/knowledge/ollama/models");
    return data;
  },

  getOllamaHardware: async () => {
    const { data } = await apiClient.get<{
      os: string;
      cpu_cores: number;
      ram_gb: number | null;
      gpu_name: string | null;
      vram_mb: number | null;
      recommended_max_params: string;
    }>("/knowledge/ollama/hardware");
    return data;
  },

  pullOllamaModel: async (model: string) => {
    const { data } = await apiClient.post<{
      pulled: boolean;
      model: string;
      status: string;
    }>("/knowledge/ollama/pull", { model });
    return data;
  },

  inspectProjectMemory: async (projectId: string) => {
    const { data } = await apiClient.get<{
      project_id: string;
      entries: Array<Record<string, unknown>>;
      persisted_entries?: Array<{
        id: string;
        memory_type: string;
        title: string;
        content: string;
      }>;
      count: number;
    }>(`/knowledge/memory/${encodeURIComponent(projectId)}`);
    return data;
  },

  createProjectMemory: async (
    projectId: string,
    payload: { memory_type: string; title: string; content: string },
  ) => {
    const { data } = await apiClient.post(
      `/knowledge/memory/${encodeURIComponent(projectId)}`,
      payload,
    );
    return data;
  },

  deleteProjectMemoryItem: async (projectId: string, memoryId: string) => {
    const { data } = await apiClient.delete(
      `/knowledge/memory/${encodeURIComponent(projectId)}/${encodeURIComponent(memoryId)}`,
    );
    return data;
  },

  clearProjectMemory: async (projectId: string) => {
    const { data } = await apiClient.delete(`/knowledge/memory/${encodeURIComponent(projectId)}`);
    return data;
  },

  getAgentObservability: async (projectId: string) => {
    const { data } = await apiClient.get<{
      project_id: string;
      executions: Array<{
        id: string;
        workflow_name: string;
        status: string;
        instruction: string;
        token_source: string;
        tokens_used: number | null;
        duration_ms: number | null;
        created_at: string | null;
      }>;
      total: number;
      total_tokens?: number;
      evaluation_runs?: number;
    }>(`/agents/observability/${encodeURIComponent(projectId)}`);
    return data;
  },

  listMcpServers: async () => {
    const { data } = await apiClient.get<
      Array<{
        id: string;
        name: string;
        transport: string;
        endpoint_or_command: string;
        requires_approval: boolean;
        approved: boolean;
        last_health_status?: string | null;
      }>
    >("/agents/mcp/servers");
    return data;
  },

  registerMcpServer: async (payload: {
    name: string;
    transport: string;
    endpoint_or_command: string;
    requires_approval?: boolean;
  }) => {
    const { data } = await apiClient.post("/agents/mcp/servers", payload);
    return data;
  },

  approveMcpServer: async (serverId: string) => {
    const { data } = await apiClient.post(`/agents/mcp/servers/${encodeURIComponent(serverId)}/approve`);
    return data;
  },

  checkMcpServerHealth: async (serverId: string) => {
    const { data } = await apiClient.post(`/agents/mcp/servers/${encodeURIComponent(serverId)}/health`);
    return data;
  },

  deleteMcpServer: async (serverId: string) => {
    const { data } = await apiClient.delete(`/agents/mcp/servers/${encodeURIComponent(serverId)}`);
    return data;
  },

  listProjectEvaluations: async (projectId: string) => {
    const { data } = await apiClient.get<
      Array<{
        id: string;
        dataset_name: string;
        model_name: string;
        total_cases: number;
        passed_cases: number;
        accuracy_score: number;
        avg_latency_ms: number;
        created_at: string | null;
      }>
    >(`/agents/evaluations/${encodeURIComponent(projectId)}`);
    return data;
  },

  runProjectEvaluation: async (
    projectId: string,
    payload: { dataset_name: string; model_name: string },
  ) => {
    const { data } = await apiClient.post(
      `/agents/evaluations/${encodeURIComponent(projectId)}`,
      payload,
    );
    return data;
  },

  getSiemConfig: async () => {
    const { data } = await apiClient.get<{
      configured: boolean;
      provider?: string;
      endpoint_url?: string;
      masked_token?: string | null;
      enabled?: boolean;
      last_delivery_status?: string | null;
    }>("/audit/siem/config");
    return data;
  },

  upsertSiemConfig: async (payload: {
    provider: string;
    endpoint_url: string;
    bearer_token?: string;
    enabled: boolean;
  }) => {
    const { data } = await apiClient.put("/audit/siem/config", payload);
    return data;
  },

  testSiemDelivery: async () => {
    const { data } = await apiClient.post<{ delivered: boolean; status: string }>("/audit/siem/test");
    return data;
  },

  listWebhooks: async () => {
    const { data } = await apiClient.get<
      Array<{ id: string; name: string; target_url: string; masked_secret: string; enabled: boolean }>
    >("/webhooks");
    return data;
  },

  createWebhook: async (payload: { name: string; target_url: string; events?: string[] }) => {
    const { data } = await apiClient.post("/webhooks", payload);
    return data;
  },

  deleteWebhook: async (webhookId: string) => {
    const { data } = await apiClient.delete(`/webhooks/${encodeURIComponent(webhookId)}`);
    return data;
  },

  getSubscription: async () => {
    const { data } = await apiClient.get<{
      plan_tier: string;
      status: string;
      monthly_quota_usd: number;
      marketplace_rev_share_pct: number;
    }>("/billing/subscription");
    return data;
  },

  updateSubscription: async (payload: { plan_tier: "free" | "pro" | "enterprise" }) => {
    const { data } = await apiClient.put("/billing/subscription", payload);
    return data;
  },

  getMarketplaceRevenue: async () => {
    const { data } = await apiClient.get<{
      author_share_pct: number;
      platform_share_pct: number;
      approved_plugins_count: number;
    }>("/billing/marketplace/revenue");
    return data;
  },

  getSoc2Evidence: async () => {
    const { data } = await apiClient.get<{
      generated_at: string;
      criteria: Record<string, Record<string, unknown>>;
    }>("/audit/soc2/evidence");
    return data;
  },

  runLegalReview: async (projectId: string, policy = "copyleft_restricted") => {
    const { data } = await apiClient.post<{
      project_id: string;
      policy: string;
      status: string;
      flagged_count: number;
      compliant_count: number;
      flagged_items: Array<{ id: string; title: string; severity: string; recommendation?: string }>;
      disclaimer: string;
    }>("/security/legal-review", { project_id: projectId, policy });
    return data;
  },

  sendVoiceCommand: async (projectId: string, transcript: string) => {
    const { data } = await apiClient.post<{
      project_id: string;
      intent: string;
      transcript: string;
      answer: string;
      conversation_id: string;
    }>("/chat/voice-command", { project_id: projectId, transcript });
    return data;
  },
};

export interface SseMessage {
  event: string;
  data: unknown;
}

export function parseSseMessages(buffer: string): { messages: SseMessage[]; rest: string } {
  const blocks = buffer.split("\n\n");
  const rest = blocks.pop() ?? "";
  const messages: SseMessage[] = [];
  for (const block of blocks) {
    let event = "message";
    const dataLines: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event: ")) event = line.slice(7).trim();
      else if (line.startsWith("data: ")) dataLines.push(line.slice(6));
    }
    if (dataLines.length > 0) messages.push({ event, data: JSON.parse(dataLines.join("\n")) });
  }
  return { messages, rest };
}
