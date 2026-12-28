/**
 * Official lightweight JavaScript / Node.js SDK for the CodeLens AI /api/v1 REST API.
 */
export class CodeLensClient {
  constructor(baseUrl = 'http://127.0.0.1:8000/api/v1', token = null) {
    this.baseUrl = String(baseUrl).replace(/\/+$/, '');
    this.token = token;
  }

  async _request(method, path, body = undefined) {
    const headers = { 'Content-Type': 'application/json' };
    if (this.token) headers.Authorization = `Bearer ${this.token}`;
    const res = await fetch(`${this.baseUrl}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    const text = await res.text();
    const data = text ? JSON.parse(text) : null;
    if (!res.ok) {
      throw new Error(data?.detail || data?.error?.message || `HTTP ${res.status}`);
    }
    return data;
  }

  health() {
    return this._request('GET', '/health');
  }

  async login(email, password, rememberMe = false) {
    const data = await this._request('POST', '/auth/login', {
      email,
      password,
      remember_me: rememberMe,
    });
    this.token = data.access_token;
    return data;
  }

  listProjects() {
    return this._request('GET', '/projects');
  }

  analyzeProject(projectId) {
    return this._request('POST', '/intelligence/analyze', { project_id: projectId });
  }

  scanSecurity(projectId) {
    return this._request('POST', '/security/scan', { project_id: projectId });
  }
}
