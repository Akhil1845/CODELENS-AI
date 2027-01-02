import { buildDesktopConfig } from "./config.js";

export function getDesktopBridgeInfo() {
  const cfg = buildDesktopConfig(process.env);
  return {
    platform: process.platform,
    apiUrl: cfg.apiUrl,
    webUrl: cfg.webUrl,
  };
}
