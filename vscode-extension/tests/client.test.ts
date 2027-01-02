import assert from 'node:assert/strict';
import test from 'node:test';
import { CodeLensClientError, CodeLensIdeClient } from '../src/client';
import { mapFindingsToDiagnostics } from '../src/diagnostics';

test('CodeLensIdeClient attaches Bearer token and handles errors', async () => {
  const originalFetch = globalThis.fetch;
  const calls: Array<{ url: string; auth?: string }> = [];

  globalThis.fetch = (async (input: string | URL | Request, init?: RequestInit) => {
    const headers = (init?.headers ?? {}) as Record<string, string>;
    calls.push({ url: String(input), auth: headers.Authorization });
    if (String(input).endsWith('/projects')) {
      return new Response(JSON.stringify([{ id: 'proj_1', name: 'Demo', status: 'ready' }]), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    return new Response(JSON.stringify({ detail: 'Unauthorized' }), {
      status: 401,
      headers: { 'Content-Type': 'application/json' },
    });
  }) as typeof fetch;

  try {
    const client = new CodeLensIdeClient('http://127.0.0.1:8000/api/v1/', 'jwt-secret-token');
    const projects = await client.listProjects();
    assert.equal(projects.length, 1);
    assert.equal(calls[0].url, 'http://127.0.0.1:8000/api/v1/projects');
    assert.equal(calls[0].auth, 'Bearer jwt-secret-token');

    await assert.rejects(
      () => client.analyzeProject('proj_1'),
      (err: unknown) => err instanceof CodeLensClientError && err.statusCode === 401
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('mapFindingsToDiagnostics maps severities and 1-based lines to 0-based diagnostics', () => {
  const mapped = mapFindingsToDiagnostics([
    { title: 'Hardcoded key', severity: 'critical', file_path: 'app/config.py', line_number: 12, remediation: 'Use Vault' },
    { title: 'Weak TLS', severity: 'medium', file_path: 'app/http.py', line_number: 4 },
    { title: 'Style note', severity: 'low', file_path: 'README.md' },
  ]);

  assert.equal(mapped.length, 3);
  assert.equal(mapped[0].level, 'error');
  assert.equal(mapped[0].lineIndex, 11);
  assert.match(mapped[0].message, /Use Vault/);
  assert.equal(mapped[1].level, 'warning');
  assert.equal(mapped[1].lineIndex, 3);
  assert.equal(mapped[2].level, 'info');
  assert.equal(mapped[2].lineIndex, 0);
});
