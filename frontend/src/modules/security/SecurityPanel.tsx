import { useMutation } from "@tanstack/react-query";
import { EvidenceBadge } from "@/components/EvidenceBadge";
import { codelensApi } from "@/services/api";

interface SbomComponent {
  name: string;
  version: string;
  ecosystem: string;
  source_file: string;
}

export function SecurityPanel({ projectId }: { projectId: string }) {
  const mutation = useMutation({
    mutationFn: () => codelensApi.scanSecurity(projectId),
  });
  const sbomMutation = useMutation({
    mutationFn: () => codelensApi.generateSbom(projectId),
  });
  const wcagMutation = useMutation({
    mutationFn: () => codelensApi.scanAccessibility(projectId),
  });
  const legalMutation = useMutation({
    mutationFn: () => codelensApi.runLegalReview(projectId),
  });

  const report = mutation.data;
  const legal = legalMutation.data;
  const wcag = wcagMutation.data as
    | {
        standard: string;
        findings_count: number;
        findings: Array<{ id: string; title: string; severity: string; description: string }>;
      }
    | undefined;
  const sbom = sbomMutation.data as
    | {
        bomFormat: string;
        specVersion: string;
        component_count: number;
        manifests_scanned: string[];
        components: SbomComponent[];
      }
    | undefined;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="font-title text-title-md text-on-surface">
            Security &amp; Vulnerability Scan
          </h3>
          <p className="font-body text-body-sm text-on-surface-muted">
            Runs secret scanning, OWASP checks, STRIDE threat modeling, Bandit, Semgrep, Trivy, and CycloneDX SBOM generation.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => legalMutation.mutate()}
            disabled={legalMutation.isPending}
            className="h-8 px-3 rounded border border-border-strong bg-surface hover:bg-surface-elevated disabled:opacity-50 font-label text-label-sm text-on-surface"
          >
            {legalMutation.isPending ? "Reviewing..." : "Legal Counsel"}
          </button>
          <button
            type="button"
            onClick={() => wcagMutation.mutate()}
            disabled={wcagMutation.isPending}
            className="h-8 px-3 rounded border border-border-strong bg-surface hover:bg-surface-elevated disabled:opacity-50 font-label text-label-sm text-on-surface"
          >
            {wcagMutation.isPending ? "Checking WCAG..." : "WCAG Scan"}
          </button>
          <button
            type="button"
            onClick={() => sbomMutation.mutate()}
            disabled={sbomMutation.isPending}
            className="h-8 px-3 rounded border border-border-strong bg-surface hover:bg-surface-elevated disabled:opacity-50 font-label text-label-sm text-on-surface"
          >
            {sbomMutation.isPending ? "Generating SBOM..." : "Generate SBOM"}
          </button>
          <button
            type="button"
            onClick={() => mutation.mutate()}
            disabled={mutation.isPending}
            className="h-8 px-3 rounded bg-accent hover:bg-accent-hover disabled:opacity-50 font-label text-label-sm text-on-accent"
          >
            {mutation.isPending ? "Scanning..." : "Run Security Scan"}
          </button>
        </div>
      </div>

      {report && (
        <div className="space-y-3 text-xs">
          <div className="flex flex-wrap gap-2">
            <span className="text-on-surface-muted">
              Executed: <strong className="text-on-surface">{report.scanners_executed.join(", ") || "none"}</strong>
            </span>
          </div>
          {Object.keys(report.scanners_unavailable).length > 0 && (
            <div className="rounded border border-border bg-canvas p-2.5 text-status-warning-text">
              Unavailable tools:{" "}
              {Object.entries(report.scanners_unavailable)
                .map(([k, v]) => `${k} (${v})`)
                .join("; ")}
            </div>
          )}
          <div className="space-y-2">
            {report.findings.map((f) => (
              <div key={f.id} className="rounded border border-border bg-canvas p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-label text-label-sm text-on-surface">{f.title}</span>
                  <EvidenceBadge status={f.evidence_status} />
                </div>
                <p className="font-body text-body-sm text-on-surface-muted mt-1">{f.description}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {legal && (
        <div className="space-y-2 pt-3 border-t border-border text-xs">
          <div className="flex items-center justify-between">
            <h4 className="font-title text-title-md text-on-surface">
              Legal License Counsel ({legal.policy})
            </h4>
            <span className="font-mono text-mono-sm text-on-surface-muted">
              {legal.status} · {legal.flagged_count} flagged
            </span>
          </div>
          <p className="text-on-surface-muted">{legal.disclaimer}</p>
        </div>
      )}

      {wcag && (
        <div className="space-y-2 pt-3 border-t border-border text-xs">
          <div className="flex items-center justify-between">
            <h4 className="font-title text-title-md text-on-surface">
              Accessibility ({wcag.standard})
            </h4>
            <span className="font-mono text-mono-sm text-on-surface-muted">
              {wcag.findings_count} findings
            </span>
          </div>
          {wcag.findings.length === 0 ? (
            <p className="font-body text-body-sm text-on-surface-muted">
              No static WCAG 2.1 issues detected in HTML/JSX/TSX files.
            </p>
          ) : (
            <div className="space-y-2">
              {wcag.findings.map((f) => (
                <div key={f.id} className="rounded border border-border bg-canvas p-2.5">
                  <div className="font-label text-label-sm text-on-surface">{f.title}</div>
                  <p className="font-body text-body-sm text-on-surface-muted mt-0.5">{f.description}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {sbom && (
        <div className="space-y-2 pt-3 border-t border-border">
          <div className="flex items-center justify-between">
            <h4 className="font-title text-title-md text-on-surface">
              SBOM ({sbom.bomFormat} {sbom.specVersion})
            </h4>
            <span className="font-mono text-mono-sm text-on-surface-muted">
              {sbom.component_count} components from {sbom.manifests_scanned.length} manifests
            </span>
          </div>
          {sbom.components.length > 0 ? (
            <div className="border border-border rounded overflow-x-auto max-h-64">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="h-8 border-b border-border bg-canvas text-on-surface-muted">
                    <th className="px-3 font-medium">Package</th>
                    <th className="px-3 font-medium">Version</th>
                    <th className="px-3 font-medium">Ecosystem</th>
                    <th className="px-3 font-medium">Manifest</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {sbom.components.slice(0, 100).map((c, idx) => (
                    <tr key={`${c.name}-${idx}`} className="h-8">
                      <td className="px-3 font-mono text-on-surface">{c.name}</td>
                      <td className="px-3 font-mono text-on-surface-muted">{c.version}</td>
                      <td className="px-3 text-on-surface-muted">{c.ecosystem}</td>
                      <td className="px-3 font-mono text-on-surface-muted">{c.source_file}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="font-body text-body-sm text-on-surface-muted">
              No dependency manifests found in workspace.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
