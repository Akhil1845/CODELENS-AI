import * as path from 'node:path';
import * as vscode from 'vscode';
import { CodeLensIdeClient } from './client';
import { mapFindingsToDiagnostics, type DiagnosticLevel } from './diagnostics';

const TOKEN_SECRET_KEY = 'codelens.jwtToken';

function toVsCodeSeverity(level: DiagnosticLevel): vscode.DiagnosticSeverity {
  if (level === 'error') return vscode.DiagnosticSeverity.Error;
  if (level === 'warning') return vscode.DiagnosticSeverity.Warning;
  return vscode.DiagnosticSeverity.Information;
}

export async function activate(context: vscode.ExtensionContext): Promise<void> {
  const output = vscode.window.createOutputChannel('CodeLens AI');
  const diagnostics = vscode.languages.createDiagnosticCollection('codelens-ai');
  const statusBar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 100);
  statusBar.command = 'codelens.selectProject';
  statusBar.text = '$(shield) CodeLens AI';
  statusBar.tooltip = 'Click to select CodeLens AI project';
  statusBar.show();

  const getBaseUrl = (): string =>
    vscode.workspace.getConfiguration('codelens').get<string>('apiBaseUrl') ||
    'http://127.0.0.1:8000/api/v1';

  const savedToken = (await context.secrets.get(TOKEN_SECRET_KEY)) ?? null;
  const client = new CodeLensIdeClient(getBaseUrl(), savedToken);

  const ensureProjectId = async (): Promise<string | null> => {
    const configured = vscode.workspace.getConfiguration('codelens').get<string>('projectId')?.trim();
    if (configured) return configured;

    const projects = await client.listProjects();
    if (projects.length === 0) {
      vscode.window.showWarningMessage('No CodeLens AI projects found. Create or import one first.');
      return null;
    }
    const picked = await vscode.window.showQuickPick(
      projects.map((p) => ({ label: p.name, description: p.id, id: p.id })),
      { placeHolder: 'Select CodeLens AI project for this workspace' }
    );
    if (!picked) return null;
    await vscode.workspace
      .getConfiguration('codelens')
      .update('projectId', picked.id, vscode.ConfigurationTarget.Workspace);
    statusBar.text = `$(shield) CodeLens: ${picked.label}`;
    return picked.id;
  };

  context.subscriptions.push(
    output,
    diagnostics,
    statusBar,

    vscode.commands.registerCommand('codelens.signIn', async () => {
      const email = await vscode.window.showInputBox({ prompt: 'CodeLens AI email' });
      if (!email) return;
      const password = await vscode.window.showInputBox({ prompt: 'Password', password: true });
      if (!password) return;
      try {
        const res = await client.login(email.trim(), password);
        await context.secrets.store(TOKEN_SECRET_KEY, res.access_token);
        vscode.window.showInformationMessage(`Signed in to CodeLens AI as ${res.user.full_name}.`);
      } catch (err) {
        vscode.window.showErrorMessage(err instanceof Error ? err.message : 'Sign in failed.');
      }
    }),

    vscode.commands.registerCommand('codelens.signOut', async () => {
      try {
        await client.logout();
      } catch {
        // Clear local secret even if server is unreachable
      }
      await context.secrets.delete(TOKEN_SECRET_KEY);
      diagnostics.clear();
      statusBar.text = '$(shield) CodeLens AI';
      vscode.window.showInformationMessage('Signed out of CodeLens AI.');
    }),

    vscode.commands.registerCommand('codelens.selectProject', async () => {
      try {
        const projects = await client.listProjects();
        const picked = await vscode.window.showQuickPick(
          projects.map((p) => ({ label: p.name, description: p.id, id: p.id })),
          { placeHolder: 'Select CodeLens AI project' }
        );
        if (!picked) return;
        await vscode.workspace
          .getConfiguration('codelens')
          .update('projectId', picked.id, vscode.ConfigurationTarget.Workspace);
        statusBar.text = `$(shield) CodeLens: ${picked.label}`;
      } catch (err) {
        vscode.window.showErrorMessage(err instanceof Error ? err.message : 'Failed to load projects.');
      }
    }),

    vscode.commands.registerCommand('codelens.analyzeProject', async () => {
      try {
        const projectId = await ensureProjectId();
        if (!projectId) return;
        await vscode.window.withProgress(
          { location: vscode.ProgressLocation.Notification, title: 'CodeLens AI: Analyzing project...' },
          async () => {
            const report = await client.analyzeProject(projectId);
            output.appendLine(`[Analyze] Project ${projectId}: ${report.findings.length} findings.`);
            output.show(true);
          }
        );
      } catch (err) {
        vscode.window.showErrorMessage(err instanceof Error ? err.message : 'Project analysis failed.');
      }
    }),

    vscode.commands.registerCommand('codelens.scanSecurity', async () => {
      try {
        const projectId = await ensureProjectId();
        if (!projectId) return;
        const editor = vscode.window.activeTextEditor;
        await vscode.window.withProgress(
          { location: vscode.ProgressLocation.Notification, title: 'CodeLens AI: Running security scan...' },
          async () => {
            const scan = await client.scanSecurity(projectId);
            diagnostics.clear();
            const workspaceRoot = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
            const mapped = mapFindingsToDiagnostics(
              scan.findings,
              editor?.document.uri.fsPath
            );
            const grouped = new Map<string, vscode.Diagnostic[]>();
            for (const item of mapped) {
              const targetFsPath =
                path.isAbsolute(item.filePath) || !workspaceRoot
                  ? item.filePath
                  : path.join(workspaceRoot, item.filePath);
              const range = new vscode.Range(item.lineIndex, 0, item.lineIndex, 120);
              const diag = new vscode.Diagnostic(range, item.message, toVsCodeSeverity(item.level));
              diag.source = 'CodeLens AI';
              const list = grouped.get(targetFsPath) ?? [];
              list.push(diag);
              grouped.set(targetFsPath, list);
            }
            for (const [fsPath, list] of grouped.entries()) {
              diagnostics.set(vscode.Uri.file(fsPath), list);
            }
            output.appendLine(
              `[Security] Scanners: ${scan.scanners_executed.join(', ')}. Findings: ${scan.findings.length}.`
            );
            output.show(true);
          }
        );
      } catch (err) {
        vscode.window.showErrorMessage(err instanceof Error ? err.message : 'Security scan failed.');
      }
    }),

    vscode.commands.registerCommand('codelens.explainSelection', async () => {
      const editor = vscode.window.activeTextEditor;
      if (!editor) {
        vscode.window.showInformationMessage('Open a file and select code to explain.');
        return;
      }
      try {
        const projectId = await ensureProjectId();
        if (!projectId) return;
        const selection = editor.document.getText(editor.selection) || editor.document.getText();
        const relPath = vscode.workspace.asRelativePath(editor.document.uri);
        await vscode.window.withProgress(
          { location: vscode.ProgressLocation.Notification, title: 'CodeLens AI: Explaining code...' },
          async () => {
            const res = await client.explainCode(projectId, relPath, selection.slice(0, 8000));
            output.appendLine(`\n--- Explanation (${relPath}) ---\n${res.answer}\n`);
            output.show(true);
          }
        );
      } catch (err) {
        vscode.window.showErrorMessage(err instanceof Error ? err.message : 'Explain failed.');
      }
    }),

    vscode.commands.registerCommand('codelens.proposeFix', async () => {
      const editor = vscode.window.activeTextEditor;
      if (!editor) {
        vscode.window.showInformationMessage('Open a file to propose a fix.');
        return;
      }
      try {
        const projectId = await ensureProjectId();
        if (!projectId) return;
        const reason = await vscode.window.showInputBox({
          prompt: 'Describe the issue or fix to propose',
        });
        if (!reason) return;
        const relPath = vscode.workspace.asRelativePath(editor.document.uri);
        const original = editor.document.getText();
        const proposal = await client.proposePatch(projectId, relPath, original, original, reason);
        output.appendLine(`\n--- Proposed Patch (${proposal.id}) ---\n${proposal.diff || reason}\n`);
        output.show(true);

        const decision = await vscode.window.showInformationMessage(
          `Apply approved patch ${proposal.id} to ${relPath}?`,
          { modal: true },
          'Apply Approved Patch'
        );
        if (decision === 'Apply Approved Patch') {
          await client.applyPatch(proposal.id, 'Approved in VS Code');
          vscode.window.showInformationMessage(`Patch ${proposal.id} applied.`);
        }
      } catch (err) {
        vscode.window.showErrorMessage(err instanceof Error ? err.message : 'Patch proposal failed.');
      }
    }),

    vscode.commands.registerCommand('codelens.runWorkflow', async () => {
      try {
        const projectId = await ensureProjectId();
        if (!projectId) return;
        const instruction = await vscode.window.showInputBox({
          prompt: 'Enter instruction for CodeLens AI agent workflow',
        });
        if (!instruction) return;
        await vscode.window.withProgress(
          { location: vscode.ProgressLocation.Notification, title: 'CodeLens AI: Running agent workflow...' },
          async () => {
            const res = await client.runAgent(projectId, instruction);
            output.appendLine(`\n--- Agent Workflow (${res.status}) ---\n${JSON.stringify(res, null, 2)}\n`);
            output.show(true);
          }
        );
      } catch (err) {
        vscode.window.showErrorMessage(err instanceof Error ? err.message : 'Agent workflow failed.');
      }
    })
  );
}

export function deactivate(): void {
  // Cleaned up via context.subscriptions
}
