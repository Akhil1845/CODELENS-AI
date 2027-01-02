import assert from "node:assert/strict";
import test from "node:test";
import { buildDesktopConfig } from "../src/config.js";

test("buildDesktopConfig enforces http/https and sandbox defaults", () => {
  const cfg = buildDesktopConfig({});
  assert.equal(cfg.webUrl, "http://127.0.0.1:5173");
  assert.equal(cfg.sandboxEnabled, true);
  assert.throws(() => buildDesktopConfig({ CODELENS_WEB_URL: "file:///etc/passwd" }));
});
