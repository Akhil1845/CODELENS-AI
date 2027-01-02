import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ProjectAnalysisPanel } from "@/modules/project-analysis/ProjectAnalysisPanel";
import { codelensApi } from "@/services/api";

vi.mock("@/services/api", () => ({
  codelensApi: {
    listProjectReports: vi.fn().mockResolvedValue([
      {
        id: "rep-1",
        project_id: "p1",
        report_type: "intelligence",
        evidence_status: "source_confirmed",
        summary: "FastAPI + React workspace",
        created_at: "2026-12-30T00:00:00Z",
        payload: {
          project_id: "p1",
          project_path: "/tmp/p1",
          file_count: 14,
          total_lines: 820,
          languages: [
            {
              name: "Python",
              category: "language",
              status: "source_confirmed",
              evidence: [{ source: "app.py", file_path: "app.py", line_start: 1, status: "source_confirmed", confidence: 1, collector: "ast" }],
            },
          ],
          frameworks: [],
          dependencies: [
            {
              name: "fastapi",
              category: "dependency",
              version: "0.115.0",
              status: "configuration_confirmed",
              evidence: [],
            },
          ],
          databases: [],
          apis: [],
          llms: [],
          agents: [],
          rag_components: [],
          infrastructure: [],
          architecture_summary: "FastAPI service with persisted report.",
          findings: [
            {
              id: "f-1",
              title: "Missing README",
              description: "Add README.md for onboarding.",
              category: "docs",
              severity: "low",
              evidence_status: "source_confirmed",
              file_path: "app.py",
              line_start: 1,
            },
          ],
          warnings: ["Partial scan: node_modules skipped."],
        },
      },
    ]),
    analyzeIntelligence: vi.fn().mockResolvedValue({
      project_id: "p1",
      project_path: "/tmp/p1",
      file_count: 15,
      total_lines: 900,
      languages: [],
      frameworks: [],
      dependencies: [],
      databases: [],
      apis: [],
      llms: [],
      agents: [],
      rag_components: [],
      infrastructure: [],
      architecture_summary: "Fresh scan completed.",
      findings: [],
      warnings: [],
    }),
    getArchitectureGraph: vi.fn().mockResolvedValue({
      project_id: "p1",
      mermaid: "flowchart LR\n  project[\"Demo\"]",
      diagrams: { system: "flowchart LR\n  project[\"Demo\"]" },
      nodes: [{ id: "project", label: "Demo", kind: "project", evidence: "workspace" }],
      edges: [],
      evidence_note: "Derived from parsed source files.",
    }),
  },
}));

function renderWithQuery(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("ProjectAnalysisPanel", () => {
  it("loads persisted intelligence report on mount with categories, dependencies, findings, and warnings", async () => {
    renderWithQuery(<ProjectAnalysisPanel projectId="p1" />);
    expect(await screen.findByText(/FastAPI service with persisted report\./i)).toBeInTheDocument();
    expect(screen.getByText(/14 files · 820 lines/i)).toBeInTheDocument();
    expect(screen.getByText(/fastapi \(0\.115\.0\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Missing README/i)).toBeInTheDocument();
    expect(screen.getByText(/Partial scan: node_modules skipped\./i)).toBeInTheDocument();
  });

  it("renders Architecture Graph SVG and Mermaid source toggle", async () => {
    renderWithQuery(<ProjectAnalysisPanel projectId="p1" />);
    fireEvent.click(screen.getByRole("button", { name: /Architecture Graph/i }));
    expect(await screen.findByRole("img", { name: /Architecture Graph/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Mermaid Source/i }));
    expect(screen.getByText(/flowchart LR/i)).toBeInTheDocument();
  });

  it("shows empty state when no persisted intelligence report exists", async () => {
    vi.mocked(codelensApi.listProjectReports).mockResolvedValueOnce([]);
    renderWithQuery(<ProjectAnalysisPanel projectId="p2" />);
    expect(await screen.findByText(/No intelligence report persisted yet/i)).toBeInTheDocument();
  });
});
