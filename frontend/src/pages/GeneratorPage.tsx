import { useMemo, useState } from 'react';
import { useApp } from '@/stitch/context/AppContext';
import { STATIC_GENERATOR_TEMPLATES } from '@/stitch/constants/product';
import {
  ApiError,
  downloadGeneratedProjectZip,
  generateArtifact,
  generateProject,
  generateUiComponent,
  type GeneratedProjectResponse,
  type GeneratedUiResponse,
} from '@/stitch/services/api';
import { ServerUnreachable } from '@/stitch/components/ServerUnreachable';

export function GeneratorPage() {
  const { projects, projectsLoading, projectsError, refreshProjects } = useApp();
  const [mode, setMode] = useState<'project' | 'ui' | 'template'>('project');
  const [uiComponentName, setUiComponentName] = useState('');
  const [uiPrompt, setUiPrompt] = useState('');
  const [uiResult, setUiResult] = useState<GeneratedUiResponse | null>(null);
  const [newProjectName, setNewProjectName] = useState('');
  const [newProjectDesc, setNewProjectDesc] = useState('');
  const [stackChoice, setStackChoice] = useState<'auto' | 'python-fastapi' | 'node-express'>('auto');
  const [projectResult, setProjectResult] = useState<GeneratedProjectResponse | null>(null);
  const [selectedFilePath, setSelectedFilePath] = useState<string>('');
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

  const handleGenerateProject = async () => {
    if (!newProjectName.trim() || !newProjectDesc.trim()) return;
    setGenerating(true);
    setGenError(null);
    setGenUnreachable(false);
    setProjectResult(null);
    try {
      const res = await generateProject({
        project_name: newProjectName.trim(),
        description: newProjectDesc.trim(),
        stack: stackChoice,
        verify_in_sandbox: true,
      });
      setProjectResult(res);
      setSelectedFilePath(res.files[0]?.path ?? '');
    } catch (err) {
      if (err instanceof ApiError && err.kind === 'unreachable') {
        setGenUnreachable(true);
      } else if (err instanceof Error) {
        setGenError(err.message);
      } else {
        setGenUnreachable(true);
      }
    } finally {
      setGenerating(false);
    }
  };

  const handleDownloadZip = async () => {
    if (!projectResult) return;
    try {
      const blob = await downloadGeneratedProjectZip({
        project_name: projectResult.project_name,
        description: newProjectDesc.trim() || projectResult.project_name,
        stack: stackChoice,
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${projectResult.slug}.zip`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setGenError(err instanceof Error ? err.message : 'Failed to download ZIP archive.');
    }
  };

  const activeGeneratedFile = useMemo(
    () => projectResult?.files.find((f) => f.path === selectedFilePath) ?? projectResult?.files[0] ?? null,
    [projectResult, selectedFilePath]
  );

  const handleGenerateUi = async () => {
    if (!uiComponentName.trim() || !uiPrompt.trim()) return;
    setGenerating(true);
    setGenError(null);
    setUiResult(null);
    try {
      const res = await generateUiComponent({
        component_name: uiComponentName.trim(),
        prompt: uiPrompt.trim(),
      });
      setUiResult(res);
    } catch (err) {
      setGenError(err instanceof Error ? err.message : 'UI generation failed.');
    } finally {
      setGenerating(false);
    }
  };

  const handleCopy = async () => {
    const textToCopy =
      mode === 'project'
        ? activeGeneratedFile?.content
        : mode === 'ui'
          ? uiResult?.tsx_code
          : generatedCode;
    if (!textToCopy) return;
    try {
      await navigator.clipboard.writeText(textToCopy);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };

  return (
    <>
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-sm">
        <div className="flex flex-col gap-xs">
          <h1 className="font-title text-title-lg text-on-surface">Generator</h1>
          <p className="font-body text-body-md text-on-surface-muted">
            Generate runnable multi-file projects with sandbox verification or single-file workspace templates.
          </p>
        </div>
        <div className="inline-flex rounded border border-border bg-surface p-0.5 self-start">
          <button
            type="button"
            onClick={() => {
              setMode('project');
              setGenError(null);
            }}
            className={`px-sm py-xs rounded font-label text-label-sm transition-colors ${
              mode === 'project' ? 'bg-accent text-on-accent' : 'text-on-surface-muted hover:text-on-surface'
            }`}
          >
            Multi-File Project
          </button>
          <button
            type="button"
            onClick={() => {
              setMode('ui');
              setGenError(null);
            }}
            className={`px-sm py-xs rounded font-label text-label-sm transition-colors ${
              mode === 'ui' ? 'bg-accent text-on-accent' : 'text-on-surface-muted hover:text-on-surface'
            }`}
          >
            Visual UI Builder
          </button>
          <button
            type="button"
            onClick={() => {
              setMode('template');
              setGenError(null);
            }}
            className={`px-sm py-xs rounded font-label text-label-sm transition-colors ${
              mode === 'template' ? 'bg-accent text-on-accent' : 'text-on-surface-muted hover:text-on-surface'
            }`}
          >
            Single-File Template
          </button>
        </div>
      </div>

      {mode === 'ui' ? (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-md">
          <div className="border border-border rounded bg-surface p-md flex flex-col gap-md">
            <div className="flex flex-col gap-xs">
              <label htmlFor="gen-ui-name" className="font-label text-label-sm text-on-surface">
                Component name
              </label>
              <input
                id="gen-ui-name"
                type="text"
                value={uiComponentName}
                onChange={(e) => setUiComponentName(e.target.value)}
                placeholder="MetricsDashboard"
                className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface"
              />
            </div>
            <div className="flex flex-col gap-xs">
              <label htmlFor="gen-ui-prompt" className="font-label text-label-sm text-on-surface">
                UI description (Design-to-Code)
              </label>
              <textarea
                id="gen-ui-prompt"
                rows={4}
                value={uiPrompt}
                onChange={(e) => setUiPrompt(e.target.value)}
                placeholder="Responsive dashboard with search filter form and metric cards."
                className="p-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface"
              />
            </div>
            <button
              type="button"
              disabled={generating || uiComponentName.trim().length < 2 || uiPrompt.trim().length < 5}
              onClick={() => {
                void handleGenerateUi();
              }}
              className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover disabled:opacity-50"
            >
              {generating ? 'Generating UI...' : 'Generate React Component'}
            </button>
          </div>
          <div className="lg:col-span-2 border border-border rounded bg-surface overflow-hidden flex flex-col">
            <div className="h-10 px-md border-b border-border bg-canvas flex items-center justify-between gap-sm">
              <span className="font-mono text-mono-sm text-on-surface-muted">
                {uiResult ? `${uiResult.filename} + ${uiResult.test_filename}` : 'Generated React + Tailwind TSX'}
              </span>
              <button
                type="button"
                disabled={!uiResult}
                onClick={() => {
                  void handleCopy();
                }}
                className="h-7 px-sm rounded bg-surface border border-border-strong font-label text-label-sm text-on-surface disabled:opacity-50"
              >
                {copied ? 'Copied' : 'Copy TSX'}
              </button>
            </div>
            {genError ? (
              <div className="p-md font-body text-body-sm text-status-error-text" role="alert">
                {genError}
              </div>
            ) : uiResult ? (
              <pre className="p-md bg-code font-mono text-mono-sm text-on-surface overflow-x-auto flex-1 leading-relaxed">
                <code>{uiResult.tsx_code}</code>
              </pre>
            ) : (
              <div className="p-lg bg-code font-body text-body-sm text-on-surface-muted flex-1 flex items-center justify-center text-center">
                Describe a UI component to generate accessible React + Tailwind TSX code and Vitest specs.
              </div>
            )}
          </div>
        </div>
      ) : mode === 'project' ? (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-md">
          <div className="border border-border rounded bg-surface p-md flex flex-col gap-md">
            <div className="flex flex-col gap-xs">
              <label htmlFor="gen-new-name" className="font-label text-label-sm text-on-surface">
                Project name
              </label>
              <input
                id="gen-new-name"
                type="text"
                value={newProjectName}
                onChange={(e) => setNewProjectName(e.target.value)}
                placeholder="Student Management System"
                className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface"
              />
            </div>
            <div className="flex flex-col gap-xs">
              <label htmlFor="gen-new-desc" className="font-label text-label-sm text-on-surface">
                Description & requirements
              </label>
              <textarea
                id="gen-new-desc"
                rows={4}
                value={newProjectDesc}
                onChange={(e) => setNewProjectDesc(e.target.value)}
                placeholder="REST API with CRUD endpoints, database configuration, Dockerfile, and automated tests."
                className="p-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface"
              />
            </div>
            <div className="flex flex-col gap-xs">
              <label htmlFor="gen-stack" className="font-label text-label-sm text-on-surface">
                Target stack
              </label>
              <select
                id="gen-stack"
                value={stackChoice}
                onChange={(e) => setStackChoice(e.target.value as 'auto' | 'python-fastapi' | 'node-express')}
                className="h-8 pl-sm pr-lg rounded bg-surface border border-border font-body text-body-sm text-on-surface"
              >
                <option value="auto">Auto-detect from description</option>
                <option value="python-fastapi">Python (FastAPI)</option>
                <option value="node-express">Node.js (Express)</option>
              </select>
            </div>
            <button
              type="button"
              disabled={generating || newProjectName.trim().length < 2 || newProjectDesc.trim().length < 5}
              onClick={() => {
                void handleGenerateProject();
              }}
              className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover disabled:opacity-50"
            >
              {generating ? 'Generating & Verifying...' : 'Generate & Verify Project'}
            </button>

            {projectResult && (
              <div className="border-t border-border pt-sm flex flex-col gap-xs">
                <div className="flex items-center justify-between text-label-sm">
                  <span className="font-label text-on-surface">Sandbox Verification</span>
                  <span className={projectResult.verified ? 'text-status-success-text font-semibold' : 'text-status-warning-text font-semibold'}>
                    {projectResult.verified ? 'Verified (exit 0)' : projectResult.verification_status}
                  </span>
                </div>
                <p className="font-mono text-mono-sm text-on-surface-muted">
                  Stack: {projectResult.stack} · {projectResult.files.length} files
                </p>
                {projectResult.verification_error && (
                  <p className="font-body text-body-sm text-status-error-text">{projectResult.verification_error}</p>
                )}
              </div>
            )}
          </div>

          <div className="lg:col-span-2 border border-border rounded bg-surface overflow-hidden flex flex-col">
            <div className="h-10 px-md border-b border-border bg-canvas flex items-center justify-between gap-sm">
              <div className="flex items-center gap-xs overflow-x-auto">
                {projectResult?.files.map((f) => (
                  <button
                    key={f.path}
                    type="button"
                    onClick={() => setSelectedFilePath(f.path)}
                    className={`px-sm py-0.5 rounded font-mono text-mono-sm whitespace-nowrap ${
                      activeGeneratedFile?.path === f.path
                        ? 'bg-accent-soft text-accent-text border border-border'
                        : 'text-on-surface-muted hover:text-on-surface'
                    }`}
                  >
                    {f.path}
                  </button>
                ))}
                {!projectResult && (
                  <span className="font-mono text-mono-sm text-on-surface-muted">Generated Project Files</span>
                )}
              </div>
              <div className="flex items-center gap-xs shrink-0">
                <button
                  type="button"
                  disabled={!projectResult}
                  onClick={() => {
                    void handleDownloadZip();
                  }}
                  className="h-7 px-sm rounded bg-accent text-on-accent font-label text-label-sm disabled:opacity-50"
                >
                  Download ZIP
                </button>
                <button
                  type="button"
                  disabled={!activeGeneratedFile}
                  onClick={() => {
                    void handleCopy();
                  }}
                  className="h-7 px-sm rounded bg-surface border border-border-strong font-label text-label-sm text-on-surface disabled:opacity-50"
                >
                  {copied ? 'Copied' : 'Copy'}
                </button>
              </div>
            </div>
            {genError ? (
              <div className="p-md font-body text-body-sm text-status-error-text" role="alert">
                {genError}
              </div>
            ) : activeGeneratedFile ? (
              <pre className="p-md bg-code font-mono text-mono-sm text-on-surface overflow-x-auto flex-1 leading-relaxed">
                <code>{activeGeneratedFile.content}</code>
              </pre>
            ) : (
              <div className="p-lg bg-code font-body text-body-sm text-on-surface-muted flex-1 flex items-center justify-center text-center">
                Enter a project name and description, then click Generate & Verify Project.
              </div>
            )}
          </div>
        </div>
      ) : (
        <>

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
      )}
    </>
  );
}
