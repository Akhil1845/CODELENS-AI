/**
 * Typed HTTP client for communicating securely with the CodeLens AI backend (/api/v1).
 * Designed cleanly so IntelliJ IDEA / JetBrains plugins can share the same API contract.
 */

export interface IdeProject {
  id: string;
  name: string;
  status: string;
  source_type?: string;
}

export interface IdeFinding {
  id?: string;
  title: string;
  severity: string;
  description?: string;
  remediation?: string;
  file_path?: string | null;
  line_number?: number | null;
}

export interface IdePatchProposal {
  id: string;
  project_id: string;
  file_path: string;
  diff: string;
  status: string;
  risk_summary?: string;
}

export class CodeLensClientError extends Error {
  constructor(
    message: string,
    public readonly statusCode?: number
  ) {
    super(message);
    this.name = 'CodeLensClientError';
  }
}

export class CodeLensIdeClient {
  private readonly baseUrl: string;
  private token: string | null;

  constructor(baseUrl = 'http://127.0.0.1:8000/api/v1', token: string | null = null) {
    this.baseUrl = baseUrl.replace(/\/+$/, '');
    this.token = token;
  }

  setToken(token: string | null): void {
    this.token = token;
  }

  getToken(): string | null {
    return this.token;
  }

  private async request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
      ...(init.headers as Record<string, string> | undefined),
    };
    if (this.token) {
      headers.Authorization = `Bearer ${this.token}`;
    }

    const res = await fetch(`${this.baseUrl}${path}`, {
      ...init,
      headers,
    });

    const text = await res.text();
    let data: unknown = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = text;
      }
    }

    if (!res.ok) {
      const msg =
        typeof data === 'object' &&
        data !== null &&
        'error' in data &&
        typeof (data as { error?: { message?: unknown } }).error?.message === 'string'
          ? ((data as { error: { message: string } }).error.message)
          : typeof data === 'object' &&
              data !== null &&
              'detail' in data &&
              typeof (data as { detail?: unknown }).detail === 'string'
            ? ((data as { detail: string }).detail)
            : `HTTP ${res.status}`;
      throw new CodeLensClientError(msg, res.status);
    }

    return data as T;
  }

  async health(): Promise<{ status: string }> {
    return this.request<{ status: string }>('/health');
  }

  async login(email: string, password: string): Promise<{ access_token: string; user: { email: string; full_name: string } }> {
    const data = await this.request<{ access_token: string; user: { email: string; full_name: string } }>(
      '/auth/login',
      {
        method: 'POST',
        body: JSON.stringify({ email, password, remember_me: false }),
      }
    );
    this.token = data.access_token;
    return data;
  }

  async logout(): Promise<void> {
    if (this.token) {
      await this.request('/auth/logout', { method: 'POST' });
    }
    this.token = null;
  }

  async listProjects(): Promise<IdeProject[]> {
    return this.request<IdeProject[]>('/projects');
  }

  async analyzeProject(projectId: string): Promise<{ languages: unknown[]; findings: IdeFinding[] }> {
    return this.request('/intelligence/analyze', {
      method: 'POST',
      body: JSON.stringify({ project_id: projectId }),
    });
  }

  async scanSecurity(projectId: string): Promise<{ scanners_executed: string[]; findings: IdeFinding[] }> {
    return this.request('/security/scan', {
      method: 'POST',
      body: JSON.stringify({ project_id: projectId }),
    });
  }

  async analyzeCode(
    projectId: string,
    filePath: string,
    code: string,
    language: string
  ): Promise<{ findings?: IdeFinding[]; summary?: string }> {
    return this.request('/code/analyze', {
      method: 'POST',
      body: JSON.stringify({
        project_id: projectId,
        file_path: filePath,
        code,
        language,
      }),
    });
  }

  async explainCode(
    projectId: string,
    filePath: string,
    selection: string,
    question?: string
  ): Promise<{ answer: string; citations?: unknown[] }> {
    const prompt =
      question?.trim() ||
      `Explain the following code from ${filePath} and identify any bugs or risks:\n\n${selection}`;
    return this.request('/chat/ask', {
      method: 'POST',
      body: JSON.stringify({
        project_id: projectId,
        question: prompt,
        top_k: 4,
      }),
    });
  }

  async proposePatch(
    projectId: string,
    filePath: string,
    originalContent: string,
    proposedContent: string,
    reason: string
  ): Promise<IdePatchProposal> {
    return this.request('/debugging/patches/propose', {
      method: 'POST',
      body: JSON.stringify({
        project_id: projectId,
        file_path: filePath,
        original_content: originalContent,
        proposed_content: proposedContent,
        reason,
      }),
    });
  }

  async applyPatch(patchId: string, approvalNote = 'Approved from VS Code'): Promise<{ status: string }> {
    return this.request(`/debugging/patches/${encodeURIComponent(patchId)}/apply`, {
      method: 'POST',
      body: JSON.stringify({ decision_note: approvalNote }),
    });
  }

  async runAgent(
    projectId: string,
    instruction: string,
    agentId = 'project_analysis'
  ): Promise<{ status: string; output?: unknown; summary?: string }> {
    return this.request('/agents/run', {
      method: 'POST',
      body: JSON.stringify({
        project_id: projectId,
        instruction,
        agent_id: agentId,
      }),
    });
  }
}
