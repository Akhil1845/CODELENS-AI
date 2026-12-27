import React from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '@/stitch/context/AppContext';
import {
  AssistantPreview,
  FilesPreview,
  IntelligencePreview,
  SecurityTestsPreview,
} from '@/stitch/components/LandingPreviews';

const EVIDENCE_LEVELS = [
  {
    level: 'Runtime verified',
    dotClass: 'bg-status-verified',
    meaning: 'Observed during execution in the isolated sandbox or test runner.',
  },
  {
    level: 'Source confirmed',
    dotClass: 'bg-status-verified',
    meaning: 'Directly matched in parsed symbols, imports, or source lines.',
  },
  {
    level: 'Configuration confirmed',
    dotClass: 'bg-accent',
    meaning: 'Read from explicit config files such as Dockerfiles, workflows, or manifests.',
  },
  {
    level: 'Inferred',
    dotClass: 'bg-status-warning',
    meaning: 'Derived from naming conventions or indirect usage; the reason is always stated.',
  },
  {
    level: 'Not detected',
    dotClass: 'bg-status-muted',
    meaning: 'Checked against expected patterns and not found in the repository.',
  },
  {
    level: 'Blocked',
    dotClass: 'bg-status-error',
    meaning: 'Could not be verified because a required tool, model, or service was unavailable.',
  },
] as const;

export function LandingPage() {
  const { openSignInDialog } = useApp();

  const handleScrollTo = (e: React.MouseEvent<HTMLAnchorElement>, id: string) => {
    e.preventDefault();
    const target = document.getElementById(id);
    if (target) {
      target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  const handleOpenSignIn = (e: React.MouseEvent<HTMLAnchorElement | HTMLButtonElement>) => {
    e.preventDefault();
    openSignInDialog('signin');
  };

  return (
    <div className="min-h-screen bg-canvas text-on-surface font-body antialiased selection:bg-accent selection:text-on-accent">
      {/* 1. Top Navigation */}
      <header className="w-full border-b border-border bg-canvas">
        <div className="w-full max-w-[1100px] mx-auto px-md md:px-lg h-14 flex items-center justify-between gap-md">
          <Link
            to="/"
            className="font-title text-title-md text-on-surface tracking-tight shrink-0 whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text rounded-sm"
          >
            CodeLens AI
          </Link>

          <nav aria-label="Primary" className="flex items-center gap-md md:gap-lg shrink-0">
            <a
              href="#how-it-works"
              onClick={(e) => handleScrollTo(e, 'how-it-works')}
              className="hidden sm:inline font-label text-label-sm text-on-surface-muted hover:text-on-surface whitespace-nowrap"
            >
              How it works
            </a>
            <a
              href="#features"
              onClick={(e) => handleScrollTo(e, 'features')}
              className="hidden sm:inline font-label text-label-sm text-on-surface-muted hover:text-on-surface whitespace-nowrap"
            >
              Features
            </a>
            <button
              type="button"
              onClick={handleOpenSignIn}
              className="font-label text-label-sm text-on-surface-muted hover:text-on-surface whitespace-nowrap shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text rounded-sm"
            >
              Sign in
            </button>
            <button
              type="button"
              onClick={handleOpenSignIn}
              className="inline-flex items-center justify-center h-8 px-md rounded bg-surface border border-border-strong text-on-surface font-label text-label-sm hover:bg-surface-elevated focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text whitespace-nowrap shrink-0"
            >
              Get started
            </button>
          </nav>
        </div>
      </header>

      <main className="w-full max-w-[1100px] mx-auto px-md md:px-lg">
        {/* 2. Hero */}
        <section className="w-full py-xl md:py-2xl flex flex-col items-start gap-lg border-b border-border">
          <div className="w-full max-w-[700px] flex flex-col items-start gap-md">
            <h1 className="w-full max-w-[700px] font-title text-3xl md:text-4xl leading-tight font-semibold tracking-tight text-on-surface md:whitespace-nowrap">
              Understand a codebase, with proof.
            </h1>
            <p className="w-full max-w-[560px] font-body text-body-md md:text-base leading-normal text-on-surface-muted">
              CodeLens AI inspects repositories, runs static and sandboxed checks, and backs every finding with exact file paths and line numbers.
            </p>
            <div className="pt-xs">
              <button
                type="button"
                onClick={handleOpenSignIn}
                data-component-id="button-primary"
                data-component-type="button"
                data-component-variant="primary"
                className="inline-flex items-center justify-center h-9 px-lg rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text focus-visible:ring-offset-2 focus-visible:ring-offset-canvas transition-colors whitespace-nowrap shrink-0"
              >
                Get started
              </button>
            </div>
          </div>

          <IntelligencePreview />
        </section>

        {/* 3. How it works */}
        <section
          id="how-it-works"
          className="py-xl md:py-2xl border-b border-border flex flex-col gap-lg"
        >
          <h2 className="font-title text-title-lg text-on-surface">How it works</h2>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-lg">
            <div className="flex flex-col gap-xs pt-sm border-t border-border">
              <span className="font-mono text-mono-sm text-on-surface-muted">01</span>
              <h3 className="font-title text-title-md text-on-surface">Import</h3>
              <p className="font-body text-body-md text-on-surface-muted">
                Connect a GitHub repository, upload a ZIP archive, or point to a local folder.
              </p>
            </div>

            <div className="flex flex-col gap-xs pt-sm border-t border-border">
              <span className="font-mono text-mono-sm text-on-surface-muted">02</span>
              <h3 className="font-title text-title-md text-on-surface">Analyze</h3>
              <p className="font-body text-body-md text-on-surface-muted">
                Specialized agents map technologies, symbols, security issues, and test coverage.
              </p>
            </div>

            <div className="flex flex-col gap-xs pt-sm border-t border-border">
              <span className="font-mono text-mono-sm text-on-surface-muted">03</span>
              <h3 className="font-title text-title-md text-on-surface">Review</h3>
              <p className="font-body text-body-md text-on-surface-muted">
                Inspect every finding beside its source lines, evidence level, and diff.
              </p>
            </div>
          </div>
        </section>

        {/* 4. Features (three rows alternating text and real screenshots) */}
        <section
          id="features"
          className="w-full py-xl md:py-2xl border-b border-border flex flex-col gap-2xl"
        >
          {/* Feature 1: Findings linked to source lines */}
          <div className="w-full grid grid-cols-1 md:grid-cols-2 gap-lg lg:gap-xl items-center">
            <div className="w-full flex flex-col gap-sm">
              <h2 className="font-title text-title-lg text-on-surface">
                Findings linked to source lines
              </h2>
              <p className="font-body text-body-md text-on-surface-muted">
                Click any architectural or code finding to jump directly to the exact file, line range, and SHA-256 hash in the repository tree.
              </p>
            </div>
            <FilesPreview />
          </div>

          {/* Feature 2: Security and tests */}
          <div className="w-full grid grid-cols-1 md:grid-cols-2 gap-lg lg:gap-xl items-center">
            <div className="w-full order-2 md:order-1 min-w-0">
              <SecurityTestsPreview />
            </div>
            <div className="w-full order-1 md:order-2 flex flex-col gap-sm">
              <h2 className="font-title text-title-lg text-on-surface">Security and tests</h2>
              <p className="font-body text-body-md text-on-surface-muted">
                Secret scanning, OWASP pattern checks, and unit test runs report what passed, what failed, and which tools were unavailable.
              </p>
            </div>
          </div>

          {/* Feature 3: Asking questions about the code */}
          <div className="w-full grid grid-cols-1 md:grid-cols-2 gap-lg lg:gap-xl items-center">
            <div className="w-full flex flex-col gap-sm">
              <h2 className="font-title text-title-lg text-on-surface">
                Asking questions about the code
              </h2>
              <p className="font-body text-body-md text-on-surface-muted">
                Ask plain-language questions and receive answers grounded only in your indexed files, with numbered citations that open the matching source lines.
              </p>
            </div>
            <AssistantPreview />
          </div>
        </section>

        {/* 5. Evidence levels */}
        <section
          id="evidence"
          className="py-xl md:py-2xl border-b border-border flex flex-col gap-md"
        >
          <div className="flex flex-col gap-xs">
            <h2 className="font-title text-title-lg text-on-surface">Evidence levels</h2>
            <p className="font-body text-body-md text-on-surface-muted text-balance">
              Every claim in CodeLens AI carries an explicit verification level.
            </p>
          </div>

          <div className="border border-border rounded bg-surface overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="h-10 border-b border-border bg-canvas font-label text-label-sm text-on-surface-muted">
                  <th scope="col" className="px-md font-medium whitespace-nowrap">
                    Level
                  </th>
                  <th scope="col" className="px-md font-medium">
                    Meaning
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border font-body text-body-sm">
                {EVIDENCE_LEVELS.map((row) => (
                  <tr key={row.level} className="h-10">
                    <td className="px-md whitespace-nowrap">
                      <span className="inline-flex items-center gap-sm text-on-surface font-label text-label-sm">
                        <span
                          className={`w-2 h-2 rounded-full ${row.dotClass} shrink-0`}
                          aria-hidden="true"
                        />
                        <span>{row.level}</span>
                      </span>
                    </td>
                    <td className="px-md text-on-surface-muted">{row.meaning}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        {/* 6. Safety */}
        <section
          id="safety"
          className="py-xl md:py-2xl border-b border-border flex flex-col gap-lg"
        >
          <h2 className="font-title text-title-lg text-on-surface">Safety</h2>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-lg">
            <div className="flex flex-col gap-xs pt-sm border-t border-border">
              <h3 className="font-title text-title-md text-on-surface">Read-only analysis</h3>
              <p className="font-body text-body-md text-on-surface-muted">
                Repository scanning and code intelligence never modify your files.
              </p>
            </div>

            <div className="flex flex-col gap-xs pt-sm border-t border-border">
              <h3 className="font-title text-title-md text-on-surface">Sandboxed code runs</h3>
              <p className="font-body text-body-md text-on-surface-muted">
                Debug snippets run in an isolated Docker container with no network, a 15 s limit, and 256 MB memory.
              </p>
            </div>

            <div className="flex flex-col gap-xs pt-sm border-t border-border">
              <h3 className="font-title text-title-md text-on-surface">
                Nothing deploys without approval
              </h3>
              <p className="font-body text-body-md text-on-surface-muted">
                Deployment plans show exact file diffs and risks, and require explicit approval before any release.
              </p>
            </div>
          </div>
        </section>

        {/* 7. Final Get started */}
        <section id="get-started" className="w-full py-xl md:py-2xl flex flex-col items-start gap-md">
          <h2 className="font-title text-title-lg text-on-surface">
            Inspect your first repository.
          </h2>
          <button
            type="button"
            onClick={handleOpenSignIn}
            className="inline-flex items-center justify-center h-9 px-lg rounded bg-surface border border-border-strong text-on-surface font-label text-label-md hover:bg-surface-elevated focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text transition-colors whitespace-nowrap shrink-0"
          >
            Get started
          </button>
        </section>
      </main>

      {/* One-line footer */}
      <footer className="w-full border-t border-border bg-canvas">
        <div className="w-full max-w-[1100px] mx-auto px-md md:px-lg py-lg flex flex-wrap items-center justify-between gap-md font-body text-body-sm text-on-surface-muted">
          <span>CodeLens AI — Evidence-backed codebase analysis.</span>
          <div className="flex items-center gap-md">
            <a
              href="#how-it-works"
              onClick={(e) => handleScrollTo(e, 'how-it-works')}
              className="hover:text-on-surface"
            >
              How it works
            </a>
            <a
              href="#features"
              onClick={(e) => handleScrollTo(e, 'features')}
              className="hover:text-on-surface"
            >
              Features
            </a>
            <a
              href="#evidence"
              onClick={(e) => handleScrollTo(e, 'evidence')}
              className="hover:text-on-surface"
            >
              Evidence
            </a>
            <a
              href="#safety"
              onClick={(e) => handleScrollTo(e, 'safety')}
              className="hover:text-on-surface"
            >
              Safety
            </a>
          </div>
        </div>
      </footer>
    </div>
  );
}
