import path from "node:path";
import { buildDesktopConfig } from "./config.js";

// Electron is loaded dynamically so unit tests and headless environments do not require GPU/GUI bindings.
async function startDesktop(): Promise<void> {
  const electron = await import("electron");
  const { app, BrowserWindow, shell } = electron;
  const cfg = buildDesktopConfig(process.env);

  const createWindow = () => {
    const win = new BrowserWindow({
      width: 1360,
      height: 860,
      title: cfg.windowTitle,
      webPreferences: {
        preload: path.join(__dirname, "preload.js"),
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: cfg.sandboxEnabled,
      },
    });
    win.webContents.setWindowOpenHandler(({ url }) => {
      if (url.startsWith("https://") || url.startsWith("http://")) {
        void shell.openExternal(url);
      }
      return { action: "deny" };
    });
    void win.loadURL(cfg.webUrl);
  };

  await app.whenReady();
  createWindow();
  app.on("window-all-closed", () => {
    if (process.platform !== "darwin") app.quit();
  });
}

void startDesktop();
