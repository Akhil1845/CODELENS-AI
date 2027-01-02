export interface MobileProjectSummary {
  id: string;
  name: string;
  status: string;
  source_type: string;
}

export interface MobileApprovalSummary {
  id: string;
  action_type: string;
  status: string;
}

export class CodeLensMobileClient {
  constructor(
    private readonly baseUrl: string,
    private token: string | null = null,
  ) {}

  setToken(token: string | null): void {
    this.token = token;
  }

  private headers(): Record<string, string> {
    return {
      "Content-Type": "application/json",
      ...(this.token ? { Authorization: `Bearer ${this.token}` } : {}),
    };
  }

  async login(email: string, password: string): Promise<string> {
    const res = await fetch(`${this.baseUrl}/api/v1/auth/login`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({ email, password }),
    });
    if (!res.ok) throw new Error(`Login failed (${res.status})`);
    const data = (await res.json()) as { access_token: string };
    this.token = data.access_token;
    return data.access_token;
  }

  async listProjects(): Promise<MobileProjectSummary[]> {
    const res = await fetch(`${this.baseUrl}/api/v1/projects`, { headers: this.headers() });
    if (!res.ok) throw new Error(`Failed to load projects (${res.status})`);
    return (await res.json()) as MobileProjectSummary[];
  }

  async listApprovals(): Promise<MobileApprovalSummary[]> {
    const res = await fetch(`${this.baseUrl}/api/v1/approvals`, { headers: this.headers() });
    if (!res.ok) throw new Error(`Failed to load approvals (${res.status})`);
    return (await res.json()) as MobileApprovalSummary[];
  }
}
