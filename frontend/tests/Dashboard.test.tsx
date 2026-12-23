import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { EvidenceBadge } from "@/components/EvidenceBadge";
import { DashboardModule } from "@/modules/dashboard/DashboardModule";

vi.mock("@/services/api", () => ({
  codelensApi: {
    getHealth: vi.fn().mockResolvedValue({
      status: "healthy",
      app_name: "CodeLens AI",
      version: "0.1.0",
      components: [
        { name: "api", healthy: true, status: "healthy", details: "FastAPI ok" },
        { name: "database", healthy: true, status: "healthy", details: "Postgres ok" },
      ],
      timestamp: new Date().toISOString(),
    }),
    listProjects: vi.fn().mockResolvedValue([]),
  },
}));

describe("CodeLens Frontend Foundation", () => {
  it("renders EvidenceBadge labels clearly", () => {
    render(<EvidenceBadge status="source_confirmed" />);
    expect(screen.getByText("SOURCE CONFIRMED")).toBeInTheDocument();
  });

  it("renders DashboardModule control plane and subsystem health", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <DashboardModule />
        </MemoryRouter>
      </QueryClientProvider>
    );

    expect(screen.getByText("Engineering Control Plane")).toBeInTheDocument();
    expect(await screen.findByText("HEALTHY")).toBeInTheDocument();
    expect(await screen.findByText("database")).toBeInTheDocument();
  });
});
