import type { EvidenceStatus } from "@/types/api";

export function formatEvidenceLabel(status: EvidenceStatus | string): string {
  return status.replace(/_/g, " ").toUpperCase();
}

export function evidenceBadgeClass(status: EvidenceStatus | string): string {
  switch (status) {
    case "runtime_verified":
      return "bg-emerald-500/15 text-emerald-300 border-emerald-500/30";
    case "source_confirmed":
      return "bg-sky-500/15 text-sky-300 border-sky-500/30";
    case "configuration_confirmed":
      return "bg-indigo-500/15 text-indigo-300 border-indigo-500/30";
    case "blocked":
      return "bg-rose-500/15 text-rose-300 border-rose-500/30";
    case "not_detected":
    case "not_implemented":
      return "bg-slate-700/40 text-slate-300 border-slate-600/50";
    default:
      return "bg-amber-500/15 text-amber-300 border-amber-500/30";
  }
}
