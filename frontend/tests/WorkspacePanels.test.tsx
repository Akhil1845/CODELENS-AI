import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DebuggingPanel } from "@/modules/debugging/DebuggingPanel";
import { SecurityPanel } from "@/modules/security/SecurityPanel";

vi.mock("@/services/api", () => ({
  codelensApi: {
    scanSecurity: vi.fn().mockResolvedValue({
      project_id: "p1",
      findings_count: 1,
      findings: [
        {
          id: "SEC-TEST-1",
          title: "Hardcoded secret pattern",
          severity: "high",
          category: "secrets",
          file_path: "app.py",
          line_number: 4,
          evidence: "API_KEY = '...'",
          remediation: "Move secret to environment variable.",
          evidence_status: "source_confirmed",
        },
      ],
      stride_summary: {},
    }),
    generateSbom: vi.fn().mockResolvedValue({
      bomFormat: "CycloneDX",
      specVersion: "1.5",
      component_count: 2,
      manifests_scanned: ["requirements.txt"],
      components: [
        { name: "fastapi", version: "0.115.0", ecosystem: "pypi", source_file: "requirements.txt" },
      ],
    }),
    scanAccessibility: vi.fn().mockResolvedValue({
      standard: "WCAG 2.1 AA",
      findings_count: 1,
      findings: [
        {
          id: "WCAG-IMG-ALT",
          title: "Image missing alt attribute",
          severity: "medium",
          description: "Add descriptive alt text.",
        },
      ],
    }),
    executeCode: vi.fn().mockResolvedValue({
      status: "completed",
      stdout: "[0, 1]\n",
      stderr: "",
      exit_code: 0,
    }),
    traceCode: vi.fn().mockResolvedValue({
      status: "completed",
      steps: [
        {
          step: 1,
          event: "line",
          line: 1,
          function: "<module>",
          depth: 0,
          locals: { nums: [2, 7, 11, 15] },
          stdout: "",
        },
      ],
    }),
    analyzeTraceback: vi.fn(),
    reproduceBug: vi.fn(),
  },
}));

function renderWithQuery(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("Workspace Security & Debugging Panels", () => {
  it("runs WCAG scan and CycloneDX SBOM generation in SecurityPanel", async () => {
    renderWithQuery(<SecurityPanel projectId="p1" />);
    fireEvent.click(screen.getByRole("button", { name: /WCAG Scan/i }));
    expect(await screen.findByText(/Image missing alt attribute/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Generate SBOM/i }));
    expect(await screen.findByText(/CycloneDX/i)).toBeInTheDocument();
  });

  it("executes code in sandbox and renders output in DebuggingPanel", async () => {
    renderWithQuery(<DebuggingPanel projectId="p1" />);
    fireEvent.click(screen.getByRole("button", { name: /Run in Docker Sandbox/i }));
    expect(await screen.findByText(/\[0, 1\]/)).toBeInTheDocument();
  });
});
