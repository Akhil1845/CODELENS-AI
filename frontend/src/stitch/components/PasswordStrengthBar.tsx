export function getPasswordStrength(password: string): {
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

export function PasswordStrengthBar({ password }: { password: string }) {
  if (!password) {
    return (
      <p className="font-body text-body-sm text-on-surface-muted">
        At least 6 characters.
      </p>
    );
  }

  const strength = getPasswordStrength(password);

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
}
