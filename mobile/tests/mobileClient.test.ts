import assert from "node:assert/strict";
import test from "node:test";
import { CodeLensMobileClient } from "../src/api/client.js";

test("CodeLensMobileClient attaches Bearer token for projects and approvals", async () => {
  const originalFetch = globalThis.fetch;
  const calls: Array<{ url: string; auth?: string }> = [];
  globalThis.fetch = (async (input: string | URL | Request, init?: RequestInit) => {
    const headers = (init?.headers ?? {}) as Record<string, string>;
    calls.push({ url: String(input), auth: headers.Authorization });
    return new Response(JSON.stringify([{ id: "p1", name: "Demo", status: "ready", source_type: "local_directory" }]), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }) as typeof fetch;

  try {
    const client = new CodeLensMobileClient("http://localhost:8000", "tok-mobile-1");
    const projects = await client.listProjects();
    assert.equal(projects.length, 1);
    assert.equal(calls[0].auth, "Bearer tok-mobile-1");
  } finally {
    globalThis.fetch = originalFetch;
  }
});
