import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { PasswordStrengthBar } from "@/stitch/components/PasswordStrengthBar";
import { ResetPasswordPage } from "@/pages/ResetPasswordPage";
import { ProfilePage } from "@/pages/ProfilePage";
import { ProjectsPage } from "@/pages/ProjectsPage";
import { OrganizationsPage } from "@/pages/OrganizationsPage";
import { VaultPage } from "@/pages/VaultPage";
import { ApprovalsPage } from "@/pages/ApprovalsPage";
import { SecurityPanel } from "@/modules/security/SecurityPanel";
import { DebuggingPanel } from "@/modules/debugging/DebuggingPanel";
import { AppProvider } from "@/stitch/context/AppContext";

vi.mock("@/stitch/services/api", async () => {
  const actual = await vi.importActual<typeof import("@/stitch/services/api")>(
    "@/stitch/services/api"
  );
  return {
    ...actual,
    checkHealth: vi.fn().mockResolvedValue({
      state: "healthy",
      services: [],
      error: null,
    }),
    fetchCurrentUser: vi.fn().mockResolvedValue(null),
    fetchProjects: vi.fn().mockResolvedValue([]),
  };
});

describe("Stitch Auth & Profile Pages", () => {
  it("renders PasswordStrengthBar labels for weak and strong passwords", () => {
    const { rerender } = render(<PasswordStrengthBar password="abc" />);
    expect(screen.getByText("Weak")).toBeInTheDocument();

    rerender(<PasswordStrengthBar password="StrongPass123!" />);
    expect(screen.getByText("Strong")).toBeInTheDocument();
  });

  it("renders ResetPasswordPage with PasswordStrengthBar", async () => {
    await act(async () => {
      render(
        <MemoryRouter initialEntries={["/reset-password?token=testtoken123"]}>
          <AppProvider>
            <ResetPasswordPage />
          </AppProvider>
        </MemoryRouter>
      );
    });

    expect(screen.getByText("Reset password")).toBeInTheDocument();
    expect(screen.getByText("At least 6 characters.")).toBeInTheDocument();
  });

  it("renders ProfilePage signed-out state with Sign in action", async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <AppProvider>
            <ProfilePage />
          </AppProvider>
        </MemoryRouter>
      );
    });

    expect(screen.getByText("You are signed out")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });


  it("renders ProjectsPage and OrganizationsPage", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    let rerender!: ReturnType<typeof render>["rerender"];
    await act(async () => {
      ({ rerender } = render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <AppProvider>
              <ProjectsPage />
            </AppProvider>
          </MemoryRouter>
        </QueryClientProvider>
      ));
    });
    expect(screen.getByText("Project / Audit")).toBeInTheDocument();

    await act(async () => {
      rerender(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <AppProvider>
              <OrganizationsPage />
            </AppProvider>
          </MemoryRouter>
        </QueryClientProvider>
      );
    });
    expect(screen.getByText("Organizations")).toBeInTheDocument();
  });

  it("renders SecurityPanel and DebuggingPanel with SBOM and Patch controls", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <SecurityPanel projectId="proj_test" />
          <DebuggingPanel projectId="proj_test" />
        </MemoryRouter>
      </QueryClientProvider>
    );
    expect(screen.getByRole("button", { name: "Generate SBOM" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Step-by-Step Trace" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Propose Patch Diff" })).toBeInTheDocument();
  });

  it("renders VaultPage and ApprovalsPage signed-out states", async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <AppProvider>
            <VaultPage />
            <ApprovalsPage />
          </AppProvider>
        </MemoryRouter>
      );
    });
    expect(screen.getByText("Credential Vault")).toBeInTheDocument();
    expect(screen.getByText("Approval Gates")).toBeInTheDocument();
  });
});
