"""Debugging specialist agent parsing tracebacks or surfacing AST errors."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agent_engine.agents.base_specialist import (
    run_blocking,
    upstream_error_message,
    upstream_output,
)
from agent_engine.tools.file_tools import read_project_file
from agent_engine.tools.shared_tools import SharedAgentToolbox, get_shared_toolbox
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus

CONTEXT_RADIUS = 3


def _project_relative(project_root: Path, frame_file: str) -> str | None:
    """Map a traceback frame path onto the project workspace, or ``None`` if external."""
    root = project_root.resolve()
    candidate = Path(frame_file)
    resolved = candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()
    try:
        rel = resolved.relative_to(root)
    except ValueError:
        return None
    return rel.as_posix() if resolved.is_file() else None


def locate_project_frames(project_path: str | None, frames: list[dict[str, Any]]) -> list[dict]:
    """Attach real source context to traceback frames that point inside the project."""
    if not project_path or not Path(project_path).is_dir():
        return []
    root = Path(project_path)
    located: list[dict[str, Any]] = []
    for frame in frames:
        rel = _project_relative(root, str(frame.get("file") or ""))
        if rel is None:
            continue
        snap = read_project_file(root, rel)
        if not snap.exists or snap.error:
            continue
        line_no = int(frame.get("line") or 0)
        lines = snap.content.splitlines()
        start = max(1, line_no - CONTEXT_RADIUS)
        end = min(len(lines), line_no + CONTEXT_RADIUS)
        located.append(
            {
                **frame,
                "project_file": rel,
                "context_start_line": start,
                "context": "\n".join(lines[start - 1 : end]),
            }
        )
    return located


class DebuggingAgent(BaseAgent):
    def __init__(self, toolbox: SharedAgentToolbox | None = None) -> None:
        self._descriptor = AgentDescriptor(
            agent_id="debugging",
            name="Debugging Agent",
            description="Parses supplied stack traces and surfaces syntax/runtime blockers.",
            owner_module="code_engine",
            required_tools=["code_engine.analyze_traceback"],
            depends_on=["code_analysis"],
        )
        self.toolbox = toolbox or get_shared_toolbox()

    @property
    def descriptor(self) -> AgentDescriptor:
        return self._descriptor

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        traceback_text = str(agent_input.parameters.get("traceback_text") or "")
        if traceback_text.strip():
            parsed = await run_blocking(self.toolbox.code_engine.analyze_traceback, traceback_text)
            project_frames = await run_blocking(
                locate_project_frames, agent_input.project_path, parsed.get("frames", [])
            )
            innermost = project_frames[-1] if project_frames else None
            location = (
                f" Innermost project frame: {innermost['project_file']}:{innermost['line']}."
                if innermost
                else " No frame points inside the project workspace."
            )
            return AgentOutput(
                agent_id=self.descriptor.agent_id,
                status=AgentStatus.COMPLETED,
                project_id=agent_input.project_id,
                summary=(
                    f"Parsed traceback: {parsed.get('exception_type') or 'unknown'} "
                    f"({len(parsed.get('frames', []))} frame(s))." + location
                ),
                artifacts={
                    "parsed_traceback": parsed,
                    "project_frames": project_frames,
                    "innermost_project_frame": innermost,
                },
            )

        upstream_err = upstream_error_message(agent_input, "code_analysis")
        code_artifact = upstream_output(agent_input, "code_analysis")
        findings = code_artifact.get("findings", [])
        syntax_errors = [
            f for f in findings if isinstance(f, dict) and f.get("category") == "syntax_error"
        ]
        status = AgentStatus.PARTIALLY_COMPLETED if upstream_err else AgentStatus.COMPLETED
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=status,
            project_id=agent_input.project_id,
            errors=[upstream_err] if upstream_err else [],
            summary=(
                "No runtime traceback supplied. "
                f"Inspected AST syntax errors: {len(syntax_errors)} found."
            ),
            artifacts={"syntax_errors": syntax_errors},
        )
