import React, { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { X } from 'lucide-react';
import { useApp } from '../context/AppContext';
import { AuthTabMode } from '../types';
import {
  ApiError,
  getGoogleAuthConfig,
  googleSignInRequest,
  loginRequest,
  registerRequest,
  requestPasswordReset,
} from '../services/api';

declare global {
  interface Window {
    google?: {
      accounts?: {
        id?: {
          initialize: (config: {
            client_id: string;
            nonce?: string;
            callback: (response: { credential?: string }) => void;
          }) => void;
          renderButton: (
            parent: HTMLElement,
            options: {
              theme?: 'outline' | 'filled_blue' | 'filled_black';
              size?: 'large' | 'medium' | 'small';
              text?: 'signin_with' | 'signup_with' | 'continue_with' | 'signin';
              shape?: 'rectangular' | 'pill' | 'circle' | 'square';
              width?: number;
            }
          ) => void;
          prompt: () => void;
        };
      };
    };
  }
}

function loadGoogleIdentityScript(): Promise<void> {
  if (window.google?.accounts?.id) {
    return Promise.resolve();
  }
  return new Promise((resolve, reject) => {
    const existing = document.querySelector<HTMLScriptElement>(
      'script[src="https://accounts.google.com/gsi/client"]'
    );
    if (existing) {
      existing.addEventListener('load', () => resolve(), { once: true });
      existing.addEventListener('error', () => reject(new Error('Failed to load Google Sign-In')), {
        once: true,
      });
      return;
    }
    const script = document.createElement('script');
    script.src = 'https://accounts.google.com/gsi/client';
    script.async = true;
    script.defer = true;
    script.onload = () => resolve();
    script.onerror = () => reject(new Error('Failed to load Google Sign-In'));
    document.head.appendChild(script);
  });
}
import { ServerUnreachable } from './ServerUnreachable';

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function getPasswordStrength(password: string): {
  score: number;
  label: string;
  barClass: string;
  textClass: string;
} {
  if (!password) {
    return { score: 0, label: '', barClass: 'bg-border', textClass: 'text-on-surface-muted' };
  }
  let score = 0;
  if (password.length >= 6) score += 1;
  if (password.length >= 10) score += 1;
  if (/[A-Z]/.test(password) && /[a-z]/.test(password)) score += 1;
  if (/\d/.test(password) || /[^A-Za-z0-9]/.test(password)) score += 1;

  if (password.length < 6 || score <= 1) {
    return { score: 1, label: 'Weak', barClass: 'bg-status-error', textClass: 'text-status-error-text' };
  }
  if (score === 2) {
    return { score: 2, label: 'Fair', barClass: 'bg-status-warning', textClass: 'text-status-warning-text' };
  }
  if (score === 3) {
    return { score: 3, label: 'Good', barClass: 'bg-accent', textClass: 'text-accent-text' };
  }
  return { score: 4, label: 'Strong', barClass: 'bg-status-verified', textClass: 'text-status-verified-text' };
}

export function AuthDialog() {
  const navigate = useNavigate();
  const { authDialogOpen, setAuthDialogOpen, authTab, setAuthTab, setUser, setAccountMenuOpen } =
    useApp();

  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [serverUnreachable, setServerUnreachable] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [googleReady, setGoogleReady] = useState(false);
  const [googleSignupToken, setGoogleSignupToken] = useState<string | null>(null);
  const googleButtonRef = useRef<HTMLDivElement | null>(null);

  // Sign in fields
  const [signinEmail, setSigninEmail] = useState('');
  const [signinPassword, setSigninPassword] = useState('');
  const [rememberMe, setRememberMe] = useState(false);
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
    setNotice(null);
    setServerUnreachable(false);
    setErrSigninEmail(null);
    setErrSigninPassword(null);
    setErrCreateName(null);
    setErrCreateEmail(null);
    setErrCreatePassword(null);
    setErrCreateConfirmPassword(null);
    setGoogleSignupToken(null);
    setIsSubmitting(false);
  };

  useEffect(() => {
    if (!authDialogOpen) {
      setGoogleReady(false);
      return;
    }

    let cancelled = false;
    void (async () => {
      try {
        const config = await getGoogleAuthConfig();
        if (cancelled || !config.enabled || !config.client_id || !config.nonce) {
          return;
        }
        const nonce = config.nonce;
        await loadGoogleIdentityScript();
        if (cancelled || !googleButtonRef.current) return;
        const gsi = window.google?.accounts?.id;
        if (!gsi) return;

        gsi.initialize({
          client_id: config.client_id,
          nonce,
          callback: async (response) => {
            if (!response.credential) {
              setFormError('Google Sign-In did not return a credential.');
              return;
            }
            setIsSubmitting(true);
            setFormError(null);
            try {
              const result = await googleSignInRequest(response.credential, nonce);
              if (result.status === 'needs_registration') {
                setAuthTab('create');
                setCreateName(result.fullName);
                setCreateEmail(result.email);
                setGoogleSignupToken(result.signupToken);
                setCreatePassword('');
                setCreateConfirmPassword('');
                setErrCreateName(null);
                setErrCreateEmail(null);
                setErrCreatePassword(null);
                setErrCreateConfirmPassword(null);
                setNotice(
                  'Google account verified. Create a password (at least 6 characters) to finish signing up.'
                );
                return;
              }
              setUser(result.user);
              setAuthDialogOpen(false);
              setAccountMenuOpen(false);
              navigate('/dashboard');
            } catch (err) {
              if (err instanceof ApiError && err.kind === 'unreachable') {
                setServerUnreachable(true);
              } else if (err instanceof Error) {
                setFormError(err.message);
              } else {
                setFormError("Can't reach server");
              }
            } finally {
              setIsSubmitting(false);
            }
          },
        });

        googleButtonRef.current.innerHTML = '';
        gsi.renderButton(googleButtonRef.current, {
          theme: 'outline',
          size: 'large',
          text: 'continue_with',
          shape: 'rectangular',
          width: 350,
        });
        setGoogleReady(true);
      } catch {
        // Fallback button remains available to show status/errors on click
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [authDialogOpen, navigate, setAccountMenuOpen, setAuthDialogOpen, setUser]);

  if (!authDialogOpen) {
    return null;
  }

  const handleTabChange = (mode: AuthTabMode) => {
    clearErrors();
    setAuthTab(mode);
  };

  const executeSignIn = async () => {
    setFormError(null);
    setNotice(null);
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
      const user = await loginRequest(trimmedEmail, signinPassword, rememberMe);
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
    setNotice(null);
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

    if (createPassword.length < 6) {
      setErrCreatePassword('Password must be at least 6 characters.');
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
        google_signup_token: googleSignupToken ?? undefined,
      });
      setGoogleSignupToken(null);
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

  const handleGoogleSignIn = async () => {
    setFormError(null);
    setNotice(null);
    setServerUnreachable(false);
    setIsSubmitting(true);
    try {
      const config = await getGoogleAuthConfig();
      if (!config.enabled || !config.client_id || !config.nonce) {
        setNotice(
          'Google Sign-In is not configured on the backend yet. Set GOOGLE_OAUTH_CLIENT_ID in .env.'
        );
        return;
      }

      const nonce = config.nonce;
      await loadGoogleIdentityScript();
      const gsi = window.google?.accounts?.id;
      if (!gsi) {
        setFormError('Google Sign-In SDK did not initialize.');
        return;
      }

      gsi.initialize({
        client_id: config.client_id,
        nonce,
        callback: async (response) => {
          if (!response.credential) {
            setFormError('Google Sign-In did not return a credential.');
            return;
          }
          setIsSubmitting(true);
          try {
            const result = await googleSignInRequest(response.credential, nonce);
            if (result.status === 'needs_registration') {
              setAuthTab('create');
              setCreateName(result.fullName);
              setCreateEmail(result.email);
              setGoogleSignupToken(result.signupToken);
              setCreatePassword('');
              setCreateConfirmPassword('');
              setErrCreateName(null);
              setErrCreateEmail(null);
              setErrCreatePassword(null);
              setErrCreateConfirmPassword(null);
              setNotice(
                'Google account verified. Create a password (at least 6 characters) to finish signing up.'
              );
              return;
            }
            setUser(result.user);
            setAuthDialogOpen(false);
            setAccountMenuOpen(false);
            navigate('/dashboard');
          } catch (err) {
            if (err instanceof ApiError && err.kind === 'unreachable') {
              setServerUnreachable(true);
            } else if (err instanceof Error) {
              setFormError(err.message);
            } else {
              setFormError("Can't reach server");
            }
          } finally {
            setIsSubmitting(false);
          }
        },
      });
      gsi.prompt();
    } catch (err) {
      if (err instanceof ApiError && err.kind === 'unreachable') {
        setServerUnreachable(true);
      } else if (err instanceof Error) {
        setFormError(err.message);
      } else {
        setFormError("Can't reach server");
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleForgotPassword = async () => {
    setFormError(null);
    setNotice(null);
    setServerUnreachable(false);

    const trimmedEmail = signinEmail.trim();
    if (!trimmedEmail || !EMAIL_PATTERN.test(trimmedEmail)) {
      setErrSigninEmail('Enter your account email first to receive a reset link.');
      return;
    }
    setErrSigninEmail(null);
    setIsSubmitting(true);
    try {
      const res = await requestPasswordReset(trimmedEmail);
      setNotice(res.message);
    } catch (err) {
      if (err instanceof ApiError && err.kind === 'unreachable') {
        setServerUnreachable(true);
      } else if (err instanceof Error) {
        setFormError(err.message);
      } else {
        setFormError("Can't reach server");
      }
    } finally {
      setIsSubmitting(false);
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

        {/* Info Notice Banner */}
        {notice && (
          <div
            className="p-sm rounded bg-accent-soft border border-border flex items-start gap-sm"
            role="status"
          >
            <span
              className="w-2 h-2 rounded-full bg-accent mt-1.5 shrink-0"
              aria-hidden="true"
            />
            <p className="font-body text-body-sm text-on-surface">{notice}</p>
          </div>
        )}

        {/* Continue with Google */}
        <div
          ref={googleButtonRef}
          className={googleReady ? 'flex justify-center min-h-[40px]' : 'hidden'}
        />
        {!googleReady && (
          <button
            type="button"
            onClick={handleGoogleSignIn}
            className="w-full h-8 px-md rounded bg-surface border border-border-strong text-on-surface font-label text-label-md hover:bg-surface-elevated flex items-center justify-center gap-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text transition-colors duration-state-change ease-state-change"
          >
            <svg className="w-4 h-4 shrink-0" viewBox="0 0 24 24" aria-hidden="true">
              <path
                fill="#4285F4"
                d="M23.52 12.27c0-.85-.08-1.66-.22-2.45H12v4.64h6.45a5.52 5.52 0 0 1-2.39 3.62v3h3.87c2.26-2.09 3.59-5.16 3.59-8.81z"
              />
              <path
                fill="#34A853"
                d="M12 24c3.24 0 5.96-1.07 7.94-2.91l-3.87-3c-1.07.72-2.45 1.15-4.07 1.15-3.13 0-5.78-2.11-6.73-4.96H1.29v3.09A12 12 0 0 0 12 24z"
              />
              <path
                fill="#FBBC05"
                d="M5.27 14.28A7.2 7.2 0 0 1 4.89 12c0-.79.14-1.56.38-2.28V6.63H1.29a12 12 0 0 0 0 10.74l3.98-3.09z"
              />
              <path
                fill="#EA4335"
                d="M12 4.77c1.76 0 3.34.6 4.58 1.8l3.44-3.44A11.98 11.98 0 0 0 12 0 12 12 0 0 0 1.29 6.63l3.98 3.09C6.22 6.88 8.87 4.77 12 4.77z"
              />
            </svg>
            <span>Continue with Google</span>
          </button>
        )}

        {/* Divider */}
        <div className="flex items-center gap-sm" aria-hidden="true">
          <div className="flex-1 border-t border-border" />
          <span className="font-body text-body-sm text-on-surface-muted whitespace-nowrap">
            or continue with email
          </span>
          <div className="flex-1 border-t border-border" />
        </div>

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
              <div className="flex items-center justify-between gap-sm">
                <label htmlFor="signin-password" className="font-label text-label-sm text-on-surface">
                  Password
                </label>
                <button
                  type="button"
                  onClick={handleForgotPassword}
                  className="font-label text-label-sm text-accent-text hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-text rounded-sm"
                >
                  Forgot password?
                </button>
              </div>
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

            <label className="flex items-center gap-sm cursor-pointer select-none">
              <input
                id="signin-remember-me"
                type="checkbox"
                checked={rememberMe}
                onChange={(e) => setRememberMe(e.target.checked)}
                className="w-4 h-4 rounded border-border text-accent focus:ring-accent-text"
              />
              <span className="font-body text-body-sm text-on-surface">
                Keep me signed in for 30 days
              </span>
            </label>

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
                readOnly={Boolean(googleSignupToken)}
                onChange={(e) => {
                  setCreateEmail(e.target.value);
                  if (errCreateEmail) setErrCreateEmail(null);
                }}
                placeholder="name@company.com"
                className={`h-8 px-sm rounded border border-border font-body text-body-sm text-on-surface placeholder-on-surface-muted focus:border-accent-text focus:ring-1 focus:ring-accent-text ${
                  googleSignupToken ? 'bg-canvas text-on-surface-muted cursor-not-allowed' : 'bg-surface'
                }`}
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
              {createPassword && (() => {
                const strength = getPasswordStrength(createPassword);
                return (
                  <div className="flex flex-col gap-xs mt-0.5">
                    <div className="grid grid-cols-4 gap-xs" aria-hidden="true">
                      {[1, 2, 3, 4].map((step) => (
                        <div
                          key={step}
                          className={`h-1.5 rounded-full transition-colors ${
                            strength.score >= step ? strength.barClass : 'bg-border'
                          }`}
                        />
                      ))}
                    </div>
                    <div className="flex items-center justify-between">
                      <span className="font-body text-body-sm text-on-surface-muted">
                        At least 6 characters.
                      </span>
                      <span className={`font-label text-label-sm ${strength.textClass}`}>
                        {strength.label}
                      </span>
                    </div>
                  </div>
                );
              })()}
              {!createPassword && (
                <p className="font-body text-body-sm text-on-surface-muted">
                  At least 6 characters.
                </p>
              )}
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
