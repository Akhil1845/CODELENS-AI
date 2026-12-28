import { Outlet, Route, Routes } from "react-router-dom";
import { AppProvider } from "@/stitch/context/AppContext";
import { AppLayout as StitchAppLayout } from "@/stitch/components/AppLayout";
import { AuthDialog } from "@/stitch/components/AuthDialog";
import { AgentsPage } from "@/pages/AgentsPage";
import { ApprovalsPage } from "@/pages/ApprovalsPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { GeneratorPage } from "@/pages/GeneratorPage";
import { LandingPage } from "@/pages/LandingPage";
import { OrganizationsPage } from "@/pages/OrganizationsPage";
import { ProfilePage } from "@/pages/ProfilePage";
import { ProjectsPage } from "@/pages/ProjectsPage";
import { ResetPasswordPage } from "@/pages/ResetPasswordPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { VaultPage } from "@/pages/VaultPage";
import { ProjectWorkspacePage } from "@/pages/ProjectWorkspacePage";

function StitchRoot() {
  return (
    <AppProvider>
      <Outlet />
      <AuthDialog />
    </AppProvider>
  );
}

function StitchShell() {
  return (
    <StitchAppLayout>
      <Outlet />
    </StitchAppLayout>
  );
}

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<StitchRoot />}>
        <Route path="/" element={<LandingPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route element={<StitchShell />}>
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/projects/:projectId" element={<ProjectWorkspacePage />} />
          <Route path="/generator" element={<GeneratorPage />} />
          <Route path="/agents" element={<AgentsPage />} />
          <Route path="/organizations" element={<OrganizationsPage />} />
          <Route path="/vault" element={<VaultPage />} />
          <Route path="/approvals" element={<ApprovalsPage />} />
          <Route path="/profile" element={<ProfilePage />} />
          <Route path="/settings" element={<SettingsPage />} />
        </Route>
      </Route>
    </Routes>
  );
}
