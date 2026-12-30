import axios from "axios";
import type {
  AgentDescriptor,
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
  headers: {
    "Content-Type": "application/json",
  },
});

apiClient.interceptors.request.use((config) => {
  const token = localStorage.getItem("codelens_token");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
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

  runAgents: async (payload: {
    project_id: string;
    instruction: string;
    agents?: string[];
  }): Promise<AgentRunResponse> => {
    const { data } = await apiClient.post<AgentRunResponse>("/agents/run", payload);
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
};
