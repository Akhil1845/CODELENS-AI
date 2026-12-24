import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { X } from 'lucide-react';
import { useApp } from '../context/AppContext';
import { AuthTabMode } from '../types';
import { ApiError, loginRequest, registerRequest } from '../services/api';
import { ServerUnreachable } from './ServerUnreachable';

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const PASSWORD_RULE_PATTERN = /^(?=.*[A-Za-z])(?=.*\d).{10,}$/;

export function AuthDialog() {
  const navigate = useNavigate();
  const { authDialogOpen, setAuthDialogOpen, authTab, setAuthTab, setUser, setAccountMenuOpen } =
    useApp();

  const [formError, setFormError] = useState<string | null>(null);
  const [serverUnreachable, setServerUnreachable] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Sign in fields
  const [signinEmail, setSigninEmail] = useState('');
  const [signinPassword, setSigninPassword] = useState('');
  const [showSigninPassword, setShowSigninPassword] = useState(false);
  const [errSigninEmail, setErrSigninEmail] = useState<string | null>(null);
  const [errSigninPassword, setErrSigninPassword] = useState<string | null>(null);

  // Create account fields
  const [createName, setCreateName] = useState('');
  const [createEmail, setCreateEmail] = useState('');
  const [createPassword, setCreatePassword] = useState('');
  const [createConfirmPassword, setCreateConfirmPassword] = useState('');
  const [showCreatePassword, setShowCreatePassword] = useState(false);
  const [showCreateConfirmPassword, setShowCreateConfirmPassword] = useState(false);
  const [errCreateName, setErrCreateName] = useState<string | null>(null);
  const [errCreateEmail, setErrCreateEmail] = useState<string | null>(null);
  const [errCreatePassword, setErrCreatePassword] = useState<string | null>(null);
  const [errCreateConfirmPassword, setErrCreateConfirmPassword] = useState<string | null>(null);

  const clearErrors = () => {
    setFormError(null);
    setServerUnreachable(false);
    setErrSigninEmail(null);
    setErrSigninPassword(null);
    setErrCreateName(null);
    setErrCreateEmail(null);
    setErrCreatePassword(null);
    setErrCreateConfirmPassword(null);
    setIsSubmitting(false);
  };

  if (!authDialogOpen) {
    return null;
  }

  const handleTabChange = (mode: AuthTabMode) => {
    clearErrors();
    setAuthTab(mode);
  };

  const executeSignIn = async () => {
    setFormError(null);
    setServerUnreachable(false);

    const trimmedEmail = signinEmail.trim();
    let hasError = false;

    if (!trimmedEmail) {
      setErrSigninEmail('Email is required.');
      hasError = true;
    } else if (!EMAIL_PATTERN.test(trimmedEmail)) {
      setErrSigninEmail('Enter a valid email address.');
      hasError = true;
    } else {
      setErrSigninEmail(null);
    }

    if (!signinPassword) {
      setErrSigninPassword('Password is required.');
      hasError = true;
    } else {
      setErrSigninPassword(null);
    }

    if (hasError) return;

    setIsSubmitting(true);
    try {
      const user = await loginRequest(trimmedEmail, signinPassword);
      setUser(user);
      setAuthDialogOpen(false);
      setAccountMenuOpen(false);
      navigate('/dashboard');
    } catch (err) {
      if (err instanceof ApiError && err.kind === 'unreachable') {
        setServerUnreachable(true);
      } else if (err instanceof ApiError && err.kind === 'unauthorized') {
        setFormError('Incorrect email or password.');
      } else if (err instanceof Error) {
        setFormError(err.message);
      } else {
        setFormError("Can't reach server");
        setServerUnreachable(true);
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const executeCreate = async () => {
    setFormError(null);
    setServerUnreachable(false);

    const trimmedName = createName.trim();
    const trimmedEmail = createEmail.trim();
    let hasError = false;

    if (!trimmedName) {
      setErrCreateName('Full name is required.');
      hasError = true;
    } else {
      setErrCreateName(null);
    }

    if (!trimmedEmail || !EMAIL_PATTERN.test(trimmedEmail)) {
      setErrCreateEmail('Enter a valid email address.');
      hasError = true;
    } else {
      setErrCreateEmail(null);
    }

    if (!PASSWORD_RULE_PATTERN.test(createPassword)) {
      setErrCreatePassword(
        'Password must be at least 10 characters with one letter and one number.'
      );
      hasError = true;
    } else {
      setErrCreatePassword(null);
    }

    if (createConfirmPassword !== createPassword) {
      setErrCreateConfirmPassword("Passwords don't match");
      hasError = true;
    } else {
      setErrCreateConfirmPassword(null);
    }

    if (hasError) return;

    setIsSubmitting(true);
    try {
      const user = await registerRequest({
        name: trimmedName,
        email: trimmedEmail,
        password: createPassword,
      });
      setUser(user);
      setAuthDialogOpen(false);
      setAccountMenuOpen(false);
      navigate('/dashboard');
    } catch (err) {
      if (err instanceof ApiError && err.kind === 'unreachable') {
        setServerUnreachable(true);
      } else if (err instanceof ApiError && err.kind === 'conflict') {
        setFormError('An account with this email already exists.');
      } else if (err instanceof Error) {
        setFormError(err.message);
      } else {
        setFormError("Can't reach server");
        setServerUnreachable(true);
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleSignInSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void executeSignIn();
  };

  const handleCreateSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void executeCreate();
  };

  const handleRetry = () => {
    if (authTab === 'signin') {
      void executeSignIn();
    } else {
      void executeCreate();
    }
  };

  return (
    <div
      id="auth-dialog-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="auth-dialog-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          setAuthDialogOpen(false);
        }
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-on-surface/30 p-md"
    >
      <div className="w-[400px] max-w-[calc(100vw-32px)] bg-surface border border-border rounded shadow-sm p-lg flex flex-col gap-md">
        {/* Dialog Header */}
        <div className="flex items-center justify-between gap-sm">
          <h2 id="auth-dialog-title" className="font-title text-title-md text-on-surface">
            Account
          </h2>
          <button
            type="button"
            onClick={() => setAuthDialogOpen(false)}
            aria-label="Close dialog"
            className="w-8 h-8 rounded flex items-center justify-center text-on-surface-muted hover:text-on-surface hover:bg-surface-elevated focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text transition-colors duration-state-change ease-state-change"
          >
            <X className="w-[18px] h-[18px]" strokeWidth={1.75} aria-hidden="true" />
          </button>
        </div>

        {/* Two Tabs: Sign in / Create account */}
        <div
          role="tablist"
          aria-label="Authentication mode"
          className="flex items-center gap-lg border-b border-border"
        >
          <button
            type="button"
            role="tab"
            aria-selected={authTab === 'signin'}
            onClick={() => handleTabChange('signin')}
            className={`pb-sm -mb-px border-b-2 font-label text-label-md whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text transition-colors duration-state-change ease-state-change ${
              authTab === 'signin'
                ? 'border-accent-text text-on-surface'
                : 'border-transparent text-on-surface-muted hover:text-on-surface'
            }`}
          >
            Sign in
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={authTab === 'create'}
            onClick={() => handleTabChange('create')}
            className={`pb-sm -mb-px border-b-2 font-label text-label-md whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text transition-colors duration-state-change ease-state-change ${
              authTab === 'create'
                ? 'border-accent-text text-on-surface'
                : 'border-transparent text-on-surface-muted hover:text-on-surface'
            }`}
          >
            Create account
          </button>
        </div>

        {/* Form-level Error Banner */}
        {formError && (
          <div className="p-sm rounded bg-canvas border border-border flex items-start gap-sm" role="alert">
            <span
              className="w-2 h-2 rounded-full bg-status-error mt-1.5 shrink-0"
              aria-hidden="true"
            />
            <p className="font-body text-body-sm text-on-surface">{formError}</p>
          </div>
        )}

        {/* Server Unreachable Banner with Retry */}
        {serverUnreachable && (
          <ServerUnreachable
            message="Can't reach server"
            onRetry={handleRetry}
            retrying={isSubmitting}
          />
        )}

        {/* SIGN IN FORM */}
        {authTab === 'signin' && (
          <form className="flex flex-col gap-md" onSubmit={handleSignInSubmit} noValidate>
            <div className="flex flex-col gap-xs">
              <label htmlFor="signin-email" className="font-label text-label-sm text-on-surface">
                Email
              </label>
              <input
                id="signin-email"
                type="email"
                autoComplete="email"
                value={signinEmail}
                onChange={(e) => {
                  setSigninEmail(e.target.value);
                  if (errSigninEmail) setErrSigninEmail(null);
                }}
                placeholder="name@company.com"
                className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface placeholder-on-surface-muted focus:border-accent-text focus:ring-1 focus:ring-accent-text"
              />
              {errSigninEmail && (
                <p className="font-body text-body-sm text-status-error-text">{errSigninEmail}</p>
              )}
            </div>

            <div className="flex flex-col gap-xs">
              <label htmlFor="signin-password" className="font-label text-label-sm text-on-surface">
                Password
              </label>
              <div className="relative flex items-center">
                <input
                  id="signin-password"
                  type={showSigninPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  value={signinPassword}
                  onChange={(e) => {
                    setSigninPassword(e.target.value);
                    if (errSigninPassword) setErrSigninPassword(null);
                  }}
                  placeholder="Enter your password"
                  className="w-full h-8 pl-sm pr-14 rounded bg-surface border border-border font-body text-body-sm text-on-surface placeholder-on-surface-muted focus:border-accent-text focus:ring-1 focus:ring-accent-text"
                />
                <button
                  type="button"
                  aria-pressed={showSigninPassword}
                  onClick={() => setShowSigninPassword((prev) => !prev)}
                  className="absolute right-1 h-6 px-xs rounded-sm font-label text-label-sm text-on-surface-muted hover:text-on-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text"
                >
                  {showSigninPassword ? 'Hide' : 'Show'}
                </button>
              </div>
              {errSigninPassword && (
                <p className="font-body text-body-sm text-status-error-text">{errSigninPassword}</p>
              )}
            </div>

            <button
              type="submit"
              disabled={isSubmitting}
              className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text disabled:opacity-50 disabled:cursor-not-allowed transition-colors duration-state-change ease-state-change mt-xs"
            >
              {isSubmitting ? 'Signing in...' : 'Sign in'}
            </button>
          </form>
        )}

        {/* CREATE ACCOUNT FORM */}
        {authTab === 'create' && (
          <form className="flex flex-col gap-md" onSubmit={handleCreateSubmit} noValidate>
            <div className="flex flex-col gap-xs">
              <label htmlFor="create-name" className="font-label text-label-sm text-on-surface">
                Full name
              </label>
              <input
                id="create-name"
                type="text"
                autoComplete="name"
                value={createName}
                onChange={(e) => {
                  setCreateName(e.target.value);
                  if (errCreateName) setErrCreateName(null);
                }}
                placeholder="Full name"
                className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface placeholder-on-surface-muted focus:border-accent-text focus:ring-1 focus:ring-accent-text"
              />
              {errCreateName && (
                <p className="font-body text-body-sm text-status-error-text">{errCreateName}</p>
              )}
            </div>

            <div className="flex flex-col gap-xs">
              <label htmlFor="create-email" className="font-label text-label-sm text-on-surface">
                Email
              </label>
              <input
                id="create-email"
                type="email"
                autoComplete="email"
                value={createEmail}
                onChange={(e) => {
                  setCreateEmail(e.target.value);
                  if (errCreateEmail) setErrCreateEmail(null);
                }}
                placeholder="name@company.com"
                className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface placeholder-on-surface-muted focus:border-accent-text focus:ring-1 focus:ring-accent-text"
              />
              {errCreateEmail && (
                <p className="font-body text-body-sm text-status-error-text">{errCreateEmail}</p>
              )}
            </div>

            <div className="flex flex-col gap-xs">
              <label htmlFor="create-password" className="font-label text-label-sm text-on-surface">
                Password
              </label>
              <div className="relative flex items-center">
                <input
                  id="create-password"
                  type={showCreatePassword ? 'text' : 'password'}
                  autoComplete="new-password"
                  value={createPassword}
                  onChange={(e) => {
                    const nextPassword = e.target.value;
                    setCreatePassword(nextPassword);
                    if (errCreatePassword) setErrCreatePassword(null);
                    if (errCreateConfirmPassword && nextPassword === createConfirmPassword) {
                      setErrCreateConfirmPassword(null);
                    }
                  }}
                  placeholder="Create a password"
                  className="w-full h-8 pl-sm pr-14 rounded bg-surface border border-border font-body text-body-sm text-on-surface placeholder-on-surface-muted focus:border-accent-text focus:ring-1 focus:ring-accent-text"
                />
                <button
                  type="button"
                  aria-pressed={showCreatePassword}
                  onClick={() => setShowCreatePassword((prev) => !prev)}
                  className="absolute right-1 h-6 px-xs rounded-sm font-label text-label-sm text-on-surface-muted hover:text-on-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text"
                >
                  {showCreatePassword ? 'Hide' : 'Show'}
                </button>
              </div>
              <p className="font-body text-body-sm text-on-surface-muted">
                At least 10 characters, including one letter and one number.
              </p>
              {errCreatePassword && (
                <p className="font-body text-body-sm text-status-error-text">{errCreatePassword}</p>
              )}
            </div>

            <div className="flex flex-col gap-xs">
              <label
                htmlFor="create-confirm-password"
                className="font-label text-label-sm text-on-surface"
              >
                Confirm password
              </label>
              <div className="relative flex items-center">
                <input
                  id="create-confirm-password"
                  type={showCreateConfirmPassword ? 'text' : 'password'}
                  autoComplete="new-password"
                  value={createConfirmPassword}
                  onChange={(e) => {
                    setCreateConfirmPassword(e.target.value);
                    if (errCreateConfirmPassword) setErrCreateConfirmPassword(null);
                  }}
                  onBlur={() => {
                    if (createConfirmPassword !== createPassword) {
                      setErrCreateConfirmPassword("Passwords don't match");
                    } else {
                      setErrCreateConfirmPassword(null);
                    }
                  }}
                  placeholder="Confirm your password"
                  className="w-full h-8 pl-sm pr-14 rounded bg-surface border border-border font-body text-body-sm text-on-surface placeholder-on-surface-muted focus:border-accent-text focus:ring-1 focus:ring-accent-text"
                />
                <button
                  type="button"
                  aria-pressed={showCreateConfirmPassword}
                  onClick={() => setShowCreateConfirmPassword((prev) => !prev)}
                  className="absolute right-1 h-6 px-xs rounded-sm font-label text-label-sm text-on-surface-muted hover:text-on-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text"
                >
                  {showCreateConfirmPassword ? 'Hide' : 'Show'}
                </button>
              </div>
              {errCreateConfirmPassword && (
                <p className="font-body text-body-sm text-status-error-text">
                  {errCreateConfirmPassword}
                </p>
              )}
            </div>

            <button
              type="submit"
              disabled={isSubmitting}
              className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text disabled:opacity-50 disabled:cursor-not-allowed transition-colors duration-state-change ease-state-change mt-xs"
            >
              {isSubmitting ? 'Creating account...' : 'Create account'}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
