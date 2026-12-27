import { useMemo, useState } from 'react';
import { useApp } from '@/stitch/context/AppContext';
import { STATIC_GENERATOR_TEMPLATES } from '@/stitch/constants/product';
import { ApiError, generateArtifact } from '@/stitch/services/api';
import { ServerUnreachable } from '@/stitch/components/ServerUnreachable';

export function GeneratorPage() {
  const { projects, projectsLoading, projectsError, refreshProjects } = useApp();
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [selectedTemplateId, setSelectedTemplateId] = useState(STATIC_GENERATOR_TEMPLATES[0].id);
  const [outputFilename, setOutputFilename] = useState<string | null>(null);
  const [generatedCode, setGeneratedCode] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [genError, setGenError] = useState<string | null>(null);
  const [genUnreachable, setGenUnreachable] = useState(false);
  const [copied, setCopied] = useState(false);

  const selectedProject = useMemo(() => {
    if (selectedProjectId) {
      return projects.find((p) => p.id === selectedProjectId) ?? null;
    }
    return projects[0] ?? null;
  }, [projects, selectedProjectId]);

  const selectedTemplate = useMemo(
    () =>
      STATIC_GENERATOR_TEMPLATES.find((t) => t.id === selectedTemplateId) ??
      STATIC_GENERATOR_TEMPLATES[0],
    [selectedTemplateId]
  );

  const handleGenerate = async () => {
    if (!selectedProject) return;
    setGenerating(true);
    setGenError(null);
    setGenUnreachable(false);
    setGeneratedCode(null);
    setOutputFilename(null);
    try {
      const result = await generateArtifact({
        projectId: selectedProject.id,
        templateId: selectedTemplate.id,
      });
      setGeneratedCode(result.content);
      setOutputFilename(result.filename ?? null);
    } catch (err) {
      if (err instanceof ApiError && err.kind === 'unreachable') {
        setGenUnreachable(true);
      } else if (err instanceof ApiError && err.kind === 'not_implemented') {
        setGenError('Code generator endpoint is not yet implemented on the backend.');
      } else if (err instanceof Error) {
        setGenError(err.message);
      } else {
        setGenUnreachable(true);
      }
    } finally {
      setGenerating(false);
    }
  };

  const handleCopy = async () => {
    if (!generatedCode) return;
    try {
      await navigator.clipboard.writeText(generatedCode);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };

  return (
    <>
      <div className="flex flex-col gap-xs">
        <h1 className="font-title text-title-lg text-on-surface">Generator</h1>
        <p className="font-body text-body-md text-on-surface-muted">
          Create client wrappers, verification checks, and scan manifests from project metadata.
        </p>
      </div>

      {projectsError && (
        <ServerUnreachable
          message={projectsError}
          onRetry={() => {
            void refreshProjects();
          }}
          retrying={projectsLoading}
        />
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-md">
        <div className="border border-border rounded bg-surface p-md flex flex-col gap-md">
          <div className="flex flex-col gap-xs">
            <label htmlFor="gen-project" className="font-label text-label-sm text-on-surface">
              Target project
            </label>
            <select
              id="gen-project"
              disabled={projectsLoading || Boolean(projectsError) || projects.length === 0}
              value={selectedProject?.id ?? ''}
              onChange={(e) => setSelectedProjectId(e.target.value)}
              className="h-8 pl-sm pr-lg rounded bg-surface border border-border font-body text-body-sm text-on-surface disabled:opacity-50 focus:border-accent-text focus:ring-1 focus:ring-accent-text"
            >
              {projectsLoading ? (
                <option value="">Loading projects...</option>
              ) : projects.length === 0 ? (
                <option value="">No projects available</option>
              ) : (
                projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))
              )}
            </select>
          </div>

          <div className="flex flex-col gap-xs">
            <span className="font-label text-label-sm text-on-surface">Template</span>
            <div className="flex flex-col gap-xs">
              {STATIC_GENERATOR_TEMPLATES.map((tpl) => {
                const active = tpl.id === selectedTemplate.id;
                return (
                  <button
                    key={tpl.id}
                    type="button"
                    onClick={() => {
                      setSelectedTemplateId(tpl.id);
                      setGeneratedCode(null);
                      setOutputFilename(null);
                      setGenError(null);
                      setGenUnreachable(false);
                    }}
                    className={`p-sm rounded border text-left transition-colors duration-state-change ease-state-change focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text ${
                      active
                        ? 'bg-accent-soft border-border text-accent-text'
                        : 'bg-surface border-border text-on-surface hover:bg-surface-elevated'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-sm">
                      <span className="font-label text-label-sm">{tpl.name}</span>
                      <span className="font-mono text-mono-sm text-on-surface-muted">
                        {tpl.target}
                      </span>
                    </div>
                    <p className="font-body text-body-sm text-on-surface-muted mt-xs">
                      {tpl.description}
                    </p>
                  </button>
                );
              })}
            </div>
          </div>

          <button
            type="button"
            disabled={!selectedProject || generating}
            onClick={() => {
              void handleGenerate();
            }}
            className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text transition-colors duration-state-change ease-state-change"
          >
            {generating ? 'Generating...' : 'Generate'}
          </button>
        </div>

        <div className="lg:col-span-2 border border-border rounded bg-surface overflow-hidden flex flex-col">
          <div className="h-10 px-md border-b border-border bg-canvas flex items-center justify-between gap-sm">
            <span className="font-mono text-mono-sm text-on-surface-muted truncate">
              {outputFilename ?? selectedTemplate.name}
            </span>
            <button
              type="button"
              disabled={!generatedCode}
              onClick={() => {
                void handleCopy();
              }}
              className="h-7 px-sm rounded bg-surface border border-border-strong font-label text-label-sm text-on-surface hover:bg-surface-elevated disabled:opacity-50 shrink-0 whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text"
            >
              {copied ? 'Copied' : 'Copy'}
            </button>
          </div>

          {genUnreachable ? (
            <div className="p-md">
              <ServerUnreachable
                message="Can't reach server"
                onRetry={() => {
                  void handleGenerate();
                }}
                retrying={generating}
              />
            </div>
          ) : genError ? (
            <div className="p-md font-body text-body-sm text-status-error-text" role="alert">
              {genError}
            </div>
          ) : generating ? (
            <div className="p-lg bg-code font-body text-body-sm text-on-surface-muted flex-1">
              Generating output...
            </div>
          ) : generatedCode ? (
            <pre className="p-md bg-code font-mono text-mono-sm text-on-surface overflow-x-auto flex-1 leading-relaxed">
              <code>{generatedCode}</code>
            </pre>
          ) : (
            <div className="p-lg bg-code font-body text-body-sm text-on-surface-muted flex-1 flex items-center justify-center text-center">
              {projects.length === 0
                ? 'Import or load a project to generate output.'
                : 'Select a project and template, then click Generate.'}
            </div>
          )}
        </div>
      </div>
    </>
  );
}
