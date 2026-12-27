import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useApp } from '@/stitch/context/AppContext';
import {
  ApiError,
  changePassword,
  requestPasswordReset,
  updateProfile,
} from '@/stitch/services/api';

function getInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return 'U';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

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

export function ProfilePage() {
  const navigate = useNavigate();
  const { user, setUser, projects, openSignInDialog, signOut } = useApp();

  const [fullName, setFullName] = useState(user?.name ?? '');
  const [profileSaving, setProfileSaving] = useState(false);
  const [profileMessage, setProfileMessage] = useState<string | null>(null);
  const [profileError, setProfileError] = useState<string | null>(null);

  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPasswords, setShowPasswords] = useState(false);
  const [passwordSaving, setPasswordSaving] = useState(false);
  const [passwordMessage, setPasswordMessage] = useState<string | null>(null);
  const [passwordError, setPasswordError] = useState<string | null>(null);

  const [resetSending, setResetSending] = useState(false);

  useEffect(() => {
    setFullName(user?.name ?? '');
  }, [user?.name]);

  if (!user) {
    return (
      <>
        <div className="flex flex-col gap-xs">
          <h1 className="font-title text-title-lg text-on-surface">Profile</h1>
          <p className="font-body text-body-md text-on-surface-muted">
            Manage your account details, security, and workspace identity.
          </p>
        </div>

        <section className="border border-border rounded bg-surface p-lg flex flex-col items-start gap-md">
          <div>
            <h2 className="font-title text-title-md text-on-surface">You are signed out</h2>
            <p className="font-body text-body-sm text-on-surface-muted mt-xs">
              Sign in or create an account to view and edit your profile.
            </p>
          </div>
          <div className="flex items-center gap-sm">
            <button
              type="button"
              onClick={() => openSignInDialog('signin')}
              className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover"
            >
              Sign in
            </button>
            <button
              type="button"
              onClick={() => openSignInDialog('create')}
              className="h-8 px-md rounded bg-surface border border-border-strong font-label text-label-md text-on-surface hover:bg-surface-elevated"
            >
              Create account
            </button>
          </div>
        </section>
      </>
    );
  }

  const handleProfileSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setProfileMessage(null);
    setProfileError(null);
    const trimmed = fullName.trim();
    if (!trimmed) {
      setProfileError('Full name cannot be empty.');
      return;
    }
    setProfileSaving(true);
    try {
      const updated = await updateProfile(trimmed);
      setUser(updated);
      setProfileMessage('Profile updated.');
    } catch (err) {
      setProfileError(
        err instanceof ApiError || err instanceof Error ? err.message : "Can't reach server"
      );
    } finally {
      setProfileSaving(false);
    }
  };

  const handlePasswordChange = async (e: React.FormEvent) => {
    e.preventDefault();
    setPasswordMessage(null);
    setPasswordError(null);

    if (!currentPassword) {
      setPasswordError('Enter your current password.');
      return;
    }
    if (newPassword.length < 6) {
      setPasswordError('New password must be at least 6 characters.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setPasswordError("New passwords don't match.");
      return;
    }

    setPasswordSaving(true);
    try {
      const res = await changePassword(currentPassword, newPassword);
      setPasswordMessage(res.message);
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
    } catch (err) {
      setPasswordError(
        err instanceof ApiError || err instanceof Error ? err.message : "Can't reach server"
      );
    } finally {
      setPasswordSaving(false);
    }
  };

  const handleSendResetEmail = async () => {
    setPasswordMessage(null);
    setPasswordError(null);
    setResetSending(true);
    try {
      const res = await requestPasswordReset(user.email);
      setPasswordMessage(res.message);
    } catch (err) {
      setPasswordError(
        err instanceof ApiError || err instanceof Error ? err.message : "Can't reach server"
      );
    } finally {
      setResetSending(false);
    }
  };

  const strength = getPasswordStrength(newPassword);

  return (
    <>
      <div className="flex flex-col gap-xs">
        <h1 className="font-title text-title-lg text-on-surface">Profile</h1>
        <p className="font-body text-body-md text-on-surface-muted">
          Manage your personal details, password, and workspace session.
        </p>
      </div>

      {/* Identity Summary */}
      <section className="border border-border rounded bg-surface p-md flex flex-wrap items-center justify-between gap-md">
        <div className="flex items-center gap-md min-w-0">
          <div
            className="w-12 h-12 rounded-full bg-accent-soft text-accent-text font-title text-title-md flex items-center justify-center shrink-0"
            aria-hidden="true"
          >
            {getInitials(user.name)}
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-sm flex-wrap">
              <h2 className="font-title text-title-md text-on-surface truncate">{user.name}</h2>
              {user.role && (
                <span className="px-xs py-0.5 rounded-sm bg-accent-soft text-accent-text font-label text-label-sm">
                  {user.role}
                </span>
              )}
              <span className="px-xs py-0.5 rounded-sm bg-canvas border border-border text-status-verified-text font-label text-label-sm">
                {user.isActive === false ? 'Inactive' : 'Active'}
              </span>
            </div>
            <p className="font-body text-body-sm text-on-surface-muted truncate mt-0.5">
              {user.email}
            </p>
            <p className="font-body text-body-sm text-on-surface-muted mt-0.5">
              {projects.length} {projects.length === 1 ? 'project' : 'projects'}
              {user.createdAt
                ? ` · Member since ${new Date(user.createdAt).toLocaleDateString()}`
                : ''}
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={() => {
            void signOut().then(() => navigate('/'));
          }}
          className="h-8 px-md rounded bg-surface border border-border-strong font-label text-label-md text-on-surface hover:bg-surface-elevated whitespace-nowrap"
        >
          Sign out
        </button>
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-md">
        {/* Edit Profile Details */}
        <section className="border border-border rounded bg-surface p-md flex flex-col gap-md">
          <div>
            <h2 className="font-title text-title-md text-on-surface">Personal details</h2>
            <p className="font-body text-body-sm text-on-surface-muted mt-xs">
              Update your display name shown across the workspace.
            </p>
          </div>

          {profileError && (
            <div className="p-sm rounded bg-canvas border border-border flex items-start gap-sm" role="alert">
              <span className="w-2 h-2 rounded-full bg-status-error mt-1.5 shrink-0" aria-hidden="true" />
              <p className="font-body text-body-sm text-on-surface">{profileError}</p>
            </div>
          )}

          {profileMessage && (
            <div className="p-sm rounded bg-accent-soft border border-border flex items-start gap-sm" role="status">
              <span className="w-2 h-2 rounded-full bg-status-verified mt-1.5 shrink-0" aria-hidden="true" />
              <p className="font-body text-body-sm text-on-surface">{profileMessage}</p>
            </div>
          )}

          <form className="flex flex-col gap-md" onSubmit={handleProfileSave}>
            <div className="flex flex-col gap-xs">
              <label htmlFor="profile-name" className="font-label text-label-sm text-on-surface">
                Full name
              </label>
              <input
                id="profile-name"
                type="text"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface focus:border-accent-text focus:ring-1 focus:ring-accent-text"
              />
            </div>

            <div className="flex flex-col gap-xs">
              <label htmlFor="profile-email" className="font-label text-label-sm text-on-surface">
                Email
              </label>
              <input
                id="profile-email"
                type="email"
                value={user.email}
                readOnly
                className="h-8 px-sm rounded bg-canvas border border-border font-body text-body-sm text-on-surface-muted cursor-not-allowed"
              />
            </div>

            <div className="flex flex-col gap-xs">
              <label htmlFor="profile-org" className="font-label text-label-sm text-on-surface">
                Organization ID
              </label>
              <input
                id="profile-org"
                type="text"
                value={user.organization ?? 'Personal workspace'}
                readOnly
                className="h-8 px-sm rounded bg-canvas border border-border font-mono text-mono-sm text-on-surface-muted cursor-not-allowed"
              />
            </div>

            <div>
              <button
                type="submit"
                disabled={profileSaving}
                className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover disabled:opacity-50"
              >
                {profileSaving ? 'Saving...' : 'Save changes'}
              </button>
            </div>
          </form>
        </section>

        {/* Security / Change Password */}
        <section className="border border-border rounded bg-surface p-md flex flex-col gap-md">
          <div className="flex items-start justify-between gap-sm">
            <div>
              <h2 className="font-title text-title-md text-on-surface">Password & security</h2>
              <p className="font-body text-body-sm text-on-surface-muted mt-xs">
                Change your password or send a reset link to your email.
              </p>
            </div>
            <button
              type="button"
              disabled={resetSending}
              onClick={() => {
                void handleSendResetEmail();
              }}
              className="h-7 px-sm rounded bg-surface border border-border-strong font-label text-label-sm text-on-surface hover:bg-surface-elevated disabled:opacity-50 whitespace-nowrap"
            >
              {resetSending ? 'Sending...' : 'Email reset link'}
            </button>
          </div>

          {passwordError && (
            <div className="p-sm rounded bg-canvas border border-border flex items-start gap-sm" role="alert">
              <span className="w-2 h-2 rounded-full bg-status-error mt-1.5 shrink-0" aria-hidden="true" />
              <p className="font-body text-body-sm text-on-surface">{passwordError}</p>
            </div>
          )}

          {passwordMessage && (
            <div className="p-sm rounded bg-accent-soft border border-border flex items-start gap-sm" role="status">
              <span className="w-2 h-2 rounded-full bg-status-verified mt-1.5 shrink-0" aria-hidden="true" />
              <p className="font-body text-body-sm text-on-surface">{passwordMessage}</p>
            </div>
          )}

          <form className="flex flex-col gap-md" onSubmit={handlePasswordChange}>
            <div className="flex flex-col gap-xs">
              <label htmlFor="current-password" className="font-label text-label-sm text-on-surface">
                Current password
              </label>
              <div className="relative flex items-center">
                <input
                  id="current-password"
                  type={showPasswords ? 'text' : 'password'}
                  autoComplete="current-password"
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  className="w-full h-8 pl-sm pr-14 rounded bg-surface border border-border font-body text-body-sm text-on-surface focus:border-accent-text focus:ring-1 focus:ring-accent-text"
                />
                <button
                  type="button"
                  onClick={() => setShowPasswords((prev) => !prev)}
                  className="absolute right-1 h-6 px-xs rounded-sm font-label text-label-sm text-on-surface-muted hover:text-on-surface"
                >
                  {showPasswords ? 'Hide' : 'Show'}
                </button>
              </div>
            </div>

            <div className="flex flex-col gap-xs">
              <label htmlFor="new-password" className="font-label text-label-sm text-on-surface">
                New password
              </label>
              <input
                id="new-password"
                type={showPasswords ? 'text' : 'password'}
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="At least 6 characters"
                className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface focus:border-accent-text focus:ring-1 focus:ring-accent-text"
              />
              {newPassword && (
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
              )}
            </div>

            <div className="flex flex-col gap-xs">
              <label htmlFor="confirm-new-password" className="font-label text-label-sm text-on-surface">
                Confirm new password
              </label>
              <input
                id="confirm-new-password"
                type={showPasswords ? 'text' : 'password'}
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                className="h-8 px-sm rounded bg-surface border border-border font-body text-body-sm text-on-surface focus:border-accent-text focus:ring-1 focus:ring-accent-text"
              />
            </div>

            <div>
              <button
                type="submit"
                disabled={passwordSaving}
                className="h-8 px-md rounded bg-accent text-on-accent font-label text-label-md hover:bg-accent-hover disabled:opacity-50"
              >
                {passwordSaving ? 'Updating...' : 'Update password'}
              </button>
            </div>
          </form>
        </section>
      </div>
    </>
  );
}
