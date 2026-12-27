import type { Config } from "tailwindcss";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        surface: {
          DEFAULT: "var(--cl-surface)",
          950: "#070b14",
          900: "#0d1322",
          800: "#141d33",
          700: "#1e2942",
        },
        brand: {
          400: "#38bdf8",
          500: "#0ea5e9",
          600: "#0284c7",
        },
        // Stitch design tokens (backed by CSS variables for light & dark themes)
        canvas: "var(--cl-canvas)",
        sidebar: "var(--cl-sidebar)",
        "surface-elevated": "var(--cl-surface-elevated)",
        code: "var(--cl-code)",
        border: "var(--cl-border)",
        "border-strong": "var(--cl-border-strong)",
        "on-surface": "var(--cl-on-surface)",
        "on-surface-muted": "var(--cl-on-surface-muted)",
        accent: "#1476B5",
        "accent-hover": "#0369A1",
        "accent-soft": "var(--cl-accent-soft)",
        "accent-text": "var(--cl-accent-text)",
        "on-accent": "#FFFFFF",
        "status-verified": "#34D399",
        "status-verified-text": "#047857",
        "status-warning": "#F59E0B",
        "status-warning-text": "#92400E",
        "status-error": "#EF4444",
        "status-error-text": "#B91C1C",
        "status-info": "#38BDF8",
        "status-muted": "#94A3B8",
      },
      fontFamily: {
        title: ['"Inter"', "sans-serif"],
        body: ['"Inter"', "sans-serif"],
        label: ['"Inter"', "sans-serif"],
        mono: ['"JetBrains Mono"', "monospace"],
      },
      fontSize: {
        "title-lg": [
          "18px",
          { lineHeight: "24px", letterSpacing: "-0.2px", fontWeight: "600" },
        ],
        "title-md": [
          "14px",
          { lineHeight: "20px", letterSpacing: "-0.1px", fontWeight: "600" },
        ],
        "body-md": ["13px", { lineHeight: "20px", fontWeight: "400" }],
        "body-sm": ["12px", { lineHeight: "16px", fontWeight: "400" }],
        "label-md": ["13px", { lineHeight: "18px", fontWeight: "500" }],
        "label-sm": ["12px", { lineHeight: "16px", fontWeight: "500" }],
        "mono-sm": ["12px", { lineHeight: "16px", fontWeight: "400" }],
      },
      spacing: {
        xs: "4px",
        sm: "8px",
        md: "16px",
        lg: "24px",
        xl: "32px",
        "2xl": "48px",
      },
      borderRadius: {
        sm: "4px",
        DEFAULT: "6px",
        md: "6px",
      },
      transitionDuration: {
        "state-change": "100ms",
      },
      transitionTimingFunction: {
        "state-change": "ease-out",
      },
    },
  },
  plugins: [
    function ({ addVariant }: { addVariant: (name: string, selector: string) => void }) {
      addVariant("selection", "&::selection");
    },
  ],
} satisfies Config;
