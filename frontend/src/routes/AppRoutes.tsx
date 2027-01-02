import { Suspense, lazy } from "react";
import { Outlet, Route, Routes } from "react-router-dom";
import { AppProvider } from "@/stitch/context/AppContext";
import { AppLayout as StitchAppLayout } from "@/stitch/components/AppLayout";
import { AuthDialog } from "@/stitch/components/AuthDialog";
import { LandingPage } from "@/pages/LandingPage";

const AgentsPage = lazy(() => import("@/pages/AgentsPage").then((m) => ({ default: m.AgentsPage })));
const ApprovalsPage = lazy(() =>
  import("@/pages/ApprovalsPage").then((m) => ({ default: m.ApprovalsPage }))
);
const DashboardPage = lazy(() =>
  import("@/pages/DashboardPage").then((m) => ({ default: m.DashboardPage }))
);
const GeneratorPage = lazy(() =>
  import("@/pages/GeneratorPage").then((m) => ({ default: m.GeneratorPage }))
);
const OrganizationsPage = lazy(() =>
  import("@/pages/OrganizationsPage").then((m) => ({ default: m.OrganizationsPage }))
);
const ProfilePage = lazy(() =>
  import("@/pages/ProfilePage").then((m) => ({ default: m.ProfilePage }))
);
const ProjectsPage = lazy(() =>
  import("@/pages/ProjectsPage").then((m) => ({ default: m.ProjectsPage }))
);
const ProjectWorkspacePage = lazy(() =>
  import("@/pages/ProjectWorkspacePage").then((m) => ({ default: m.ProjectWorkspacePage }))
);
const ResetPasswordPage = lazy(() =>
  import("@/pages/ResetPasswordPage").then((m) => ({ default: m.ResetPasswordPage }))
);
const SettingsPage = lazy(() =>
  import("@/pages/SettingsPage").then((m) => ({ default: m.SettingsPage }))
);
const VaultPage = lazy(() => import("@/pages/VaultPage").then((m) => ({ default: m.VaultPage })));

function RouteFallback() {
  return (
    <div className="p-lg font-body text-body-sm text-on-surface-muted">
      Loading workspace view...
    </div>
  );
}

function StitchRoot() {
  return (
    <AppProvider>
      <Suspense fallback={<RouteFallback />}>
        <Outlet />
      </Suspense>
      <AuthDialog />
    </AppProvider>
  );
}

function StitchShell() {
  return (
    <StitchAppLayout>
      <Suspense fallback={<RouteFallback />}>
        <Outlet />
      </Suspense>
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
