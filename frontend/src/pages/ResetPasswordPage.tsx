import React, { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { ApiError, confirmPasswordReset } from '@/stitch/services/api';
import { useApp } from '@/stitch/context/AppContext';
import { ServerUnreachable } from '@/stitch/components/ServerUnreachable';
import { PasswordStrengthBar } from '@/stitch/components/PasswordStrengthBar';

export function ResetPasswordPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { openSignInDialog } = useApp();
  const token = searchParams.get('token')?.trim() ?? '';

  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [unreachable, setUnreachable] = useState(false);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setUnreachable(false);

    if (!token) {
      setError('Reset token is missing from the URL. Please request a new password reset link.');
      return;
    }
    if (newPassword.length < 6) {
      setError('Password must be at least 6 characters.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("Passwords don't match.");
      return;
    }

    setSubmitting(true);
    try {
      const res = await confirmPasswordReset(token, newPassword);
      setSuccessMessage(res.message);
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

  return (
    <div className="min-h-screen bg-canvas text-on-surface flex items-center justify-center p-md">
      <div className="w-[420px] max-w-full bg-surface border border-border rounded shadow-sm p-lg flex flex-col gap-md">
        <div className="flex flex-col gap-xs">
          <h1 className="font-title text-title-lg text-on-surface">Reset password</h1>
          <p className="font-body text-body-md text-on-surface-muted">
            Choose a new password for your CodeLens AI account.
          </p>
        </div>

        {unreachable && (
          <ServerUnreachable
            message="Can't reach server"
            onRetry={() => {
              setUnreachable(false);
            }}
          />
        )}

        {error && (
          <div className="p-sm rounded bg-canvas border border-border flex items-start gap-sm" role="alert">
            <span className="w-2 h-2 rounded-full bg-status-error mt-1.5 shrink-0" aria-hidden="true" />
            <p className="font-body text-body-sm text-on-surface">{error}</p>
          </div>
        )}

        {successMessage ? (
          <div className="flex flex-col gap-md">
            <div
              className="p-sm rounded bg-accent-soft border border-border flex items-start gap-sm"
              role="status"
            >
              <span
                className="w-2 h-2 rounded-full bg-status-verified mt-1.5 shrink-0"
                aria-hidden="true"
              />
              <p className="font-body text-body-sm text-on-surface">{successMessage}</p>
            </div>
            <button
              type="button"
              onClick={() => {
                navigate('/');
                openSignInDialog('signin');
              }}
              className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover transition-colors duration-state-change ease-state-change"
            >
              Sign in with new password
            </button>
          </div>
        ) : (
          <form className="flex flex-col gap-md" onSubmit={handleSubmit} noValidate>
            <div className="flex flex-col gap-xs">
              <label htmlFor="reset-password" className="font-label text-label-sm text-on-surface">
                New password
              </label>
              <div className="relative flex items-center">
                <input
                  id="reset-password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="new-password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="At least 6 characters"
                  className="w-full h-8 pl-sm pr-14 rounded bg-surface border border-border font-body text-body-sm text-on-surface placeholder-on-surface-muted focus:border-accent-text focus:ring-1 focus:ring-accent-text"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  className="absolute right-1 h-6 px-xs rounded-sm font-label text-label-sm text-on-surface-muted hover:text-on-surface"
                >
                  {showPassword ? 'Hide' : 'Show'}
                </button>
              </div>
              <PasswordStrengthBar password={newPassword} />
            </div>

            <div className="flex flex-col gap-xs">
              <label htmlFor="reset-confirm-password" className="font-label text-label-sm text-on-surface">
                Confirm new password
              </label>
              <input
                id="reset-confirm-password"
                type={showPassword ? 'text' : 'password'}
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="Repeat new password"
                className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface placeholder-on-surface-muted focus:border-accent-text focus:ring-1 focus:ring-accent-text"
              />
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed transition-colors duration-state-change ease-state-change"
            >
              {submitting ? 'Updating password...' : 'Update password'}
            </button>

            <Link
              to="/"
              className="font-label text-label-sm text-accent-text hover:underline text-center"
            >
              Back to home
            </Link>
          </form>
        )}
      </div>
    </div>
  );
}
