import { Route, Routes } from "react-router-dom";
import { AppLayout } from "@/layouts/AppLayout";
import { DashboardModule } from "@/modules/dashboard/DashboardModule";
import { ProjectGeneratorModule } from "@/modules/project-generator/ProjectGeneratorModule";
import { ProjectsModule } from "@/modules/projects/ProjectsModule";
import { SettingsModule } from "@/modules/settings/SettingsModule";
import { AgentRegistryPage } from "@/pages/AgentRegistryPage";
import { ProjectWorkspacePage } from "@/pages/ProjectWorkspacePage";

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route path="/" element={<DashboardModule />} />
        <Route path="/projects" element={<ProjectsModule />} />
        <Route path="/projects/:projectId" element={<ProjectWorkspacePage />} />
        <Route path="/generator" element={<ProjectGeneratorModule />} />
        <Route path="/agents" element={<AgentRegistryPage />} />
        <Route path="/settings" element={<SettingsModule />} />
      </Route>
    </Routes>
  );
}
