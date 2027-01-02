# CodeLens AI — VS Code Extension

Connects VS Code directly to your local or deployed **CodeLens AI** `/api/v1` backend.

## Capabilities
- **Secure Authentication:** Stores JWT tokens in VS Code `SecretStorage` (never in workspace settings).
- **Project Intelligence:** Analyze the linked workspace project (`/api/v1/intelligence/analyze`).
- **Inline Security Diagnostics:** Runs `/api/v1/security/scan` and highlights findings directly in the editor via `DiagnosticCollection`.
- **Explain Code:** Explains the active file or selection using `/api/v1/chat/ask`.
- **Approval-Gated Patching:** Proposes diffs via `/api/v1/debugging/patches/propose` and requires explicit modal confirmation before calling `/apply`.
- **Agent Workflows:** Runs `/api/v1/agents/run` with progress notifications and output logging.

## Local Development & Verification
```bash
cd vscode-extension
npm install
npm run typecheck
npm run compile
npm test
```

Press `F5` in VS Code with `vscode-extension/` open to launch an Extension Development Host.
