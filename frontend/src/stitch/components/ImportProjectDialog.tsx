import React, { useState } from 'react';
import { X } from 'lucide-react';
import { useApp } from '../context/AppContext';
import { ApiError } from '../services/api';
import { ServerUnreachable } from './ServerUnreachable';

export function ImportProjectDialog() {
  const { importOpen, setImportOpen, importProject } = useApp();
  const [name, setName] = useState('');
  const [sourceType, setSourceType] = useState<'github_url' | 'local_directory' | 'zip_upload'>(
    'github_url'
  );
  const [source, setSource] = useState('');
  const [branch, setBranch] = useState('');
  const [zipFile, setZipFile] = useState<File | null>(null);
  const [language, setLanguage] = useState('TypeScript');
  const [error, setError] = useState<string | null>(null);
  const [unreachable, setUnreachable] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  if (!importOpen) return null;

  const handleClose = () => {
    setError(null);
    setUnreachable(false);
    setImportOpen(false);
  };

  const executeImport = async () => {
    setError(null);
    setUnreachable(false);

    if (!name.trim()) {
      setError('Project name is required.');
      return;
    }
    if (sourceType === 'zip_upload' && !zipFile) {
      setError('Please select a .zip archive to upload.');
      return;
    }
    if (sourceType !== 'zip_upload' && !source.trim()) {
      setError('Repository source URL or directory path is required.');
      return;
    }

    setSubmitting(true);
    try {
      await importProject({
        name: name.trim(),
        source: sourceType === 'zip_upload' ? zipFile?.name ?? '' : source.trim(),
        language,
        sourceType,
        branch: branch.trim() || undefined,
        zipFile: zipFile ?? undefined,
      });
      setName('');
      setSource('');
      setBranch('');
      setZipFile(null);
      setLanguage('TypeScript');
      setImportOpen(false);
    } catch (err) {
      if (err instanceof ApiError && err.kind === 'unreachable') {
        setUnreachable(true);
      } else if (err instanceof Error) {
        setError(err.message);
      } else {
        setUnreachable(true);
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void executeImport();
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="import-dialog-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) handleClose();
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-on-surface/30 p-md"
    >
      <div className="w-[420px] max-w-[calc(100vw-32px)] bg-surface border border-border rounded shadow-sm p-lg flex flex-col gap-md">
        <div className="flex items-center justify-between gap-sm">
          <h2 id="import-dialog-title" className="font-title text-title-md text-on-surface">
            Import project
          </h2>
          <button
            type="button"
            onClick={handleClose}
            aria-label="Close dialog"
            className="w-8 h-8 rounded flex items-center justify-center text-on-surface-muted hover:text-on-surface hover:bg-surface-elevated focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text"
          >
            <X className="w-[18px] h-[18px]" strokeWidth={1.75} aria-hidden="true" />
          </button>
        </div>

        <form className="flex flex-col gap-md" onSubmit={handleSubmit} noValidate>
          {unreachable && (
            <ServerUnreachable
              message="Can't reach server"
              onRetry={() => {
                void executeImport();
              }}
              retrying={submitting}
            />
          )}

          {error && (
            <div className="p-sm rounded bg-canvas border border-border flex items-start gap-sm" role="alert">
              <span className="w-2 h-2 rounded-full bg-status-error mt-1.5 shrink-0" aria-hidden="true" />
              <p className="font-body text-body-sm text-on-surface">{error}</p>
            </div>
          )}

          <div className="flex flex-col gap-xs">
            <label htmlFor="import-name" className="font-label text-label-sm text-on-surface">
              Project name
            </label>
            <input
              id="import-name"
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Project name"
              className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface placeholder-on-surface-muted focus:border-accent-text focus:ring-1 focus:ring-accent-text"
            />
          </div>

          <div className="flex flex-col gap-xs">
            <label htmlFor="import-type" className="font-label text-label-sm text-on-surface">
              Source type
            </label>
            <select
              id="import-type"
              value={sourceType}
              onChange={(e) =>
                setSourceType(e.target.value as 'github_url' | 'local_directory' | 'zip_upload')
              }
              className="h-8 pl-sm pr-lg rounded bg-surface border border-border font-body text-body-sm text-on-surface focus:border-accent-text focus:ring-1 focus:ring-accent-text"
            >
              <option value="github_url">GitHub URL</option>
              <option value="local_directory">Local directory</option>
              <option value="zip_upload">ZIP archive upload</option>
            </select>
          </div>

          {sourceType === 'zip_upload' ? (
            <div className="flex flex-col gap-xs">
              <label htmlFor="import-zip" className="font-label text-label-sm text-on-surface">
                Archive (.zip)
              </label>
              <input
                id="import-zip"
                type="file"
                accept=".zip,application/zip"
                onChange={(e) => setZipFile(e.target.files?.[0] ?? null)}
                className="font-body text-body-sm text-on-surface file:mr-sm file:py-1 file:px-sm file:rounded file:border file:border-border-strong file:bg-surface file:text-on-surface file:font-label file:text-label-sm"
              />
            </div>
          ) : (
            <>
              <div className="flex flex-col gap-xs">
                <label htmlFor="import-source" className="font-label text-label-sm text-on-surface">
                  {sourceType === 'github_url' ? 'GitHub repository URL' : 'Local directory path'}
                </label>
                <input
                  id="import-source"
                  type="text"
                  value={source}
                  onChange={(e) => setSource(e.target.value)}
                  placeholder={
                    sourceType === 'github_url'
                      ? 'https://github.com/org/repo'
                      : 'D:\\Projects\\my-app'
                  }
                  className="h-8 px-sm rounded bg-surface border border-border font-mono text-mono-sm text-on-surface placeholder-on-surface-muted focus:border-accent-text focus:ring-1 focus:ring-accent-text"
                />
              </div>

              {sourceType === 'github_url' && (
                <div className="flex flex-col gap-xs">
                  <label htmlFor="import-branch" className="font-label text-label-sm text-on-surface">
                    Branch (optional)
                  </label>
                  <input
                    id="import-branch"
                    type="text"
                    value={branch}
                    onChange={(e) => setBranch(e.target.value)}
                    placeholder="main"
                    className="h-8 px-sm rounded bg-surface border border-border font-mono text-mono-sm text-on-surface placeholder-on-surface-muted focus:border-accent-text focus:ring-1 focus:ring-accent-text"
                  />
                </div>
              )}
            </>
          )}

          <div className="flex flex-col gap-xs">
            <label htmlFor="import-lang" className="font-label text-label-sm text-on-surface">
              Primary language
            </label>
            <select
              id="import-lang"
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
              className="h-8 pl-sm pr-lg rounded bg-surface border border-border font-body text-body-sm text-on-surface focus:border-accent-text focus:ring-1 focus:ring-accent-text"
            >
              <option value="TypeScript">TypeScript</option>
              <option value="Python">Python</option>
              <option value="Go">Go</option>
              <option value="Rust">Rust</option>
            </select>
          </div>

          <div className="flex items-center justify-end gap-sm mt-xs">
            <button
              type="button"
              onClick={handleClose}
              className="h-8 px-md rounded bg-surface border border-border-strong font-label text-label-md text-on-surface hover:bg-surface-elevated focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text"
            >
              {submitting ? 'Importing...' : 'Import'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
