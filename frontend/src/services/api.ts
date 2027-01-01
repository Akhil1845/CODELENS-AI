import axios from "axios";
import type {
  AgentDescriptor,
  AgentExecutionEvent,
  AgentRunRequest,
  AgentRunResponse,
  ChatAskResponse,
  CodeAnalysisReport,
  DevOpsActionProposal,
  HealthStatus,
  IntelligenceReport,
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

  analyzeCode: async (projectId: string): Promise<CodeAnalysisReport> => {
    const { data } = await apiClient.post<CodeAnalysisReport>("/code/analyze", {
      project_id: projectId,
    });
    return data;
  },

  executeCode: async (payload: { project_id: string; code: string }) => {
    const { data } = await apiClient.post("/code/execute", {
      project_id: payload.project_id,
      language: "python",
      code: payload.code,
    });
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

  runAgents: async (payload: AgentRunRequest): Promise<AgentRunResponse> => {
    const { data } = await apiClient.post<AgentRunResponse>("/agents/run", payload);
    return data;
  },

  streamAgents: async (
    payload: AgentRunRequest,
    onEvent: (event: AgentExecutionEvent) => void
  ): Promise<AgentRunResponse> => {
    const token = localStorage.getItem("codelens_token");
    const response = await fetch(`${baseURL}/agents/run/stream`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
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

  login: async (payload: { email: string; password: string }) => {
    const { data } = await apiClient.post("/auth/login", payload);
    return data;
  },

  register: async (payload: { email: string; full_name: string; password: string }) => {
    const { data } = await apiClient.post("/auth/register", payload);
    return data;
  },
};

export interface SseMessage {
  event: string;
  data: unknown;
}

export function parseSseMessages(buffer: string): { messages: SseMessage[]; rest: string } {
  const normalized = buffer.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const blocks = normalized.split("\n\n");
  const rest = blocks.pop() ?? "";
  const messages: SseMessage[] = [];
  for (const block of blocks) {
    let event = "message";
    const dataLines: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
    }
    if (dataLines.length === 0) continue;
    try {
      messages.push({ event, data: JSON.parse(dataLines.join("\n")) });
    } catch {
      // Skip malformed SSE payloads rather than breaking the whole stream.
    }
  }
  return { messages, rest };
}
