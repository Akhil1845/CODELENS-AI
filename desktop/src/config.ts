export interface DesktopRuntimeConfig {
  webUrl: string;
  apiUrl: string;
  windowTitle: string;
  sandboxEnabled: boolean;
}

export function buildDesktopConfig(env: Record<string, string | undefined>): DesktopRuntimeConfig {
  const webUrl = (env.CODELENS_WEB_URL || "http://127.0.0.1:5173").trim();
  const apiUrl = (env.CODELENS_API_URL || "http://127.0.0.1:8000").trim();
  if (!webUrl.startsWith("http://") && !webUrl.startsWith("https://")) {
    throw new Error("CODELENS_WEB_URL must use http:// or https://");
  }
  return {
    webUrl,
    apiUrl,
    windowTitle: "CodeLens AI Desktop",
    sandboxEnabled: true,
  };
}
