import { useQuery } from "@tanstack/react-query";
import { codelensApi } from "@/services/api";

export function useHealth() {
  return useQuery({
    queryKey: ["health"],
    queryFn: codelensApi.getHealth,
    refetchInterval: 30000,
    retry: 1,
  });
}

export function useProjects() {
  return useQuery({
    queryKey: ["projects"],
    queryFn: codelensApi.listProjects,
  });
}

export function useProject(projectId: string | undefined) {
  return useQuery({
    queryKey: ["project", projectId],
    queryFn: () => codelensApi.getProject(projectId!),
    enabled: Boolean(projectId),
  });
}

export function useAgentRegistry() {
  return useQuery({
    queryKey: ["agent-registry"],
    queryFn: codelensApi.listAgentRegistry,
  });
}
