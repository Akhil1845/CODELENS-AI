export const colorTokens = {
  canvas: '#F4F8FC',
  sidebar: '#FFFFFF',
  surface: '#FFFFFF',
  surfaceElevated: '#F0F7FD',
  code: '#F8FAFC',
  border: '#E2ECF5',
  borderStrong: '#CBD5E1',
  onSurface: '#1E293B',
  onSurfaceMuted: '#5E6E84',
  accent: '#1476B5',
  accentHover: '#0369A1',
  accentSoft: '#E0F2FE',
  accentText: '#0369A1',
  onAccent: '#FFFFFF',
  statusVerified: '#34D399',
  statusVerifiedText: '#047857',
  statusWarning: '#F59E0B',
  statusWarningText: '#92400E',
  statusError: '#EF4444',
  statusErrorText: '#B91C1C',
  statusInfo: '#38BDF8',
  statusMuted: '#94A3B8',
} as const;

export const fontTokens = {
  title: '"Inter", sans-serif',
  body: '"Inter", sans-serif',
  label: '"Inter", sans-serif',
  mono: '"JetBrains Mono", monospace',
} as const;

export const spacingTokens = {
  xs: '4px',
  sm: '8px',
  md: '16px',
  lg: '24px',
  xl: '32px',
  '2xl': '48px',
} as const;

export const radiusTokens = {
  sm: '4px',
  default: '6px',
  md: '6px',
  full: '9999px',
} as const;
