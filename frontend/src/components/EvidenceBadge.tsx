import type { EvidenceStatus } from "@/types/api";
import { evidenceBadgeClass, formatEvidenceLabel } from "@/utils/evidence";

export function EvidenceBadge({ status }: { status: EvidenceStatus | string }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-medium tracking-wide ${evidenceBadgeClass(
        status
      )}`}
    >
      {formatEvidenceLabel(status)}
    </span>
  );
}
