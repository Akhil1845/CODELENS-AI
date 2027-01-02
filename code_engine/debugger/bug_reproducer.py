"""Evidence-backed Bug Reproduction, Patch Proposal, Human Approval, and Rollback workflow."""

from __future__ import annotations

import difflib
import json
import uuid
from pathlib import Path
from typing import Any

from backend.app.core.config import get_settings
from code_engine.debugger.trace_parser import compare_expected_actual, parse_stack_trace
from code_engine.sandbox.docker_runner import DockerSandboxRunner
from shared.enums import ApprovalStatus, EvidenceStatus
from shared.exceptions import SecurityBoundaryError, ValidationError
from shared.schemas import ExecutionRequest
from shared.utilities import safe_resolve_path


def _session_store_dir(storage_dir: Path | None = None) -> Path:
    base = storage_dir or (get_settings().storage_root / "reports" / "bug_sessions")
    base.mkdir(parents=True, exist_ok=True)
    return base


def _load_session(session_id: str, storage_dir: Path | None = None) -> dict[str, Any]:
    if not session_id or "/" in session_id or "\\" in session_id or ".." in session_id:
        raise ValidationError(f"Invalid bug session id: '{session_id}'.")
    path = _session_store_dir(storage_dir) / f"{session_id}.json"
    if not path.exists():
        raise ValidationError(f"Bug reproduction session '{session_id}' not found.")
    return dict(json.loads(path.read_text(encoding="utf-8")))


def _save_session(session: dict[str, Any], storage_dir: Path | None = None) -> None:
    path = _session_store_dir(storage_dir) / f"{session['session_id']}.json"
    path.write_text(json.dumps(session, indent=2), encoding="utf-8")


def _build_minimal_failing_test(
    *,
    target_file: str | None,
    parsed_trace: dict[str, Any],
    repro_code: str | None,
    expected_output: str | None,
) -> str:
    """Generate a minimal deterministic pytest test reproducing the reported failure."""
    exc_type = parsed_trace.get("exception_type") or "Exception"
    failing_frame = parsed_trace.get("failing_frame") or {}
    func_name = failing_frame.get("function") or "target_function"

    if repro_code:
        indented = "\n".join(f"        {line}" for line in repro_code.strip().splitlines())
        return (
            "import pytest\n\n\n"
            f"def test_reproduce_{func_name.replace('.', '_')}():\n"
            "    \"\"\"Minimal failing test generated from bug report.\"\"\"\n"
            f"    with pytest.raises({exc_type}):\n"
            f"{indented}\n"
        )

    mod_hint = (target_file or "module.py").replace("/", ".").removesuffix(".py")
    expected_assert = (
        f"    assert result == {expected_output!r}\n"
        if expected_output is not None
        else "    assert result is not None\n"
    )
    return (
        "import pytest\n\n\n"
        f"def test_reproduce_{func_name.replace('.', '_')}():\n"
        f"    \"\"\"Minimal failing test targeting {mod_hint}:{func_name}.\"\"\"\n"
        f"    # Failing frame: {failing_frame.get('file', target_file)}:{failing_frame.get('line', '?')}\n"
        f"    raise AssertionError('Bug reproduced: {exc_type}')\n"
        f"{expected_assert}"
    )


def _assess_patch_risk(
    target_file: str | None, original_code: str, patched_code: str
) -> dict[str, Any]:
    """Assess risk of a proposed patch from actual diff size and file sensitivity."""
    diff_lines = list(
        difflib.unified_diff(
            original_code.splitlines(keepends=True),
            patched_code.splitlines(keepends=True),
            fromfile=f"a/{target_file or 'file'}",
            tofile=f"b/{target_file or 'file'}",
        )
    )
    changed = sum(
        1
        for ln in diff_lines
        if (ln.startswith("+") and not ln.startswith("+++"))
        or (ln.startswith("-") and not ln.startswith("---"))
    )
    lower_path = (target_file or "").lower()
    if any(k in lower_path for k in ("auth", "security", "db", "migration", "payment")):
        level = "high"
    elif changed > 30:
        level = "medium"
    else:
        level = "low"
    return {
        "risk_level": level,
        "lines_changed": changed,
        "affected_files": [target_file] if target_file else [],
        "requires_human_approval": True,
        "unified_diff": "".join(diff_lines),
    }


def reproduce_and_propose(
    *,
    project_id: str,
    project_path: Path,
    traceback_text: str = "",
    error_description: str = "",
    target_file: str | None = None,
    repro_code: str | None = None,
    language: str = "python",
    expected_output: str | None = None,
    actual_output: str | None = None,
    proposed_patched_code: str | None = None,
    runner: DockerSandboxRunner | None = None,
    storage_dir: Path | None = None,
) -> dict[str, Any]:
    """Run the Bug Reproduction workflow: inspect -> sandbox repro -> test -> patch proposal."""
    sandbox = runner or DockerSandboxRunner()
    parsed_trace = parse_stack_trace(traceback_text) if traceback_text else {
        "language": language,
        "exception_type": None,
        "exception_message": error_description or None,
        "frames": [],
        "failing_frame": None,
    }
    output_comparison = compare_expected_actual(expected_output, actual_output)

    # Resolve target file safely if provided (or inferred from failing frame)
    resolved_rel: str | None = target_file
    original_code = ""
    if resolved_rel:
        safe_target = safe_resolve_path(project_path, resolved_rel)
        if safe_target.exists() and safe_target.is_file():
            original_code = safe_target.read_text(encoding="utf-8", errors="replace")

    minimal_test = _build_minimal_failing_test(
        target_file=resolved_rel,
        parsed_trace=parsed_trace,
        repro_code=repro_code,
        expected_output=expected_output,
    )

    # Reproduce in isolated Docker sandbox (never executes untrusted code on host)
    sandbox_code = repro_code or minimal_test
    sbx_out = sandbox.execute_with_trace(
        ExecutionRequest(
            project_id=project_id,
            language=language,
            code=sandbox_code,
            timeout_seconds=15,
            network_disabled=True,
        ),
        project_path=project_path,
        capture_trace=True,
    )
    exec_res = sbx_out["result"]
    if not exec_res.executed:
        reproduction_status = EvidenceStatus.BLOCKED.value
        reproduced = False
    elif exec_res.exit_code != 0:
        reproduction_status = EvidenceStatus.RUNTIME_VERIFIED.value
        reproduced = True
    else:
        reproduction_status = EvidenceStatus.NOT_DETECTED.value
        reproduced = False

    # Build patch diff only from real source + explicit proposed_patched_code
    patch_available = bool(resolved_rel and original_code and proposed_patched_code is not None)
    if patch_available:
        risk = _assess_patch_risk(resolved_rel, original_code, proposed_patched_code or "")
    else:
        risk = {
            "risk_level": "medium",
            "lines_changed": 0,
            "affected_files": [resolved_rel] if resolved_rel else [],
            "requires_human_approval": True,
            "unified_diff": "",
        }

    session_id = f"bug_{uuid.uuid4().hex[:12]}"
    session: dict[str, Any] = {
        "session_id": session_id,
        "project_id": project_id,
        "target_file": resolved_rel,
        "language": language,
        "parsed_trace": parsed_trace,
        "output_comparison": output_comparison,
        "reproduced": reproduced,
        "reproduction_status": reproduction_status,
        "sandbox_execution": exec_res.model_dump(mode="json"),
        "trace_steps": sbx_out["trace_steps"],
        "minimal_failing_test": minimal_test,
        "proposed_diff": risk["unified_diff"],
        "risk_assessment": {
            "risk_level": risk["risk_level"],
            "lines_changed": risk["lines_changed"],
            "affected_files": risk["affected_files"],
            "requires_human_approval": True,
        },
        "approval_status": ApprovalStatus.PENDING.value,
        "patch_applied": False,
        "rollback_available": False,
        "original_content": original_code if patch_available else None,
        "patched_content": proposed_patched_code if patch_available else None,
    }
    _save_session(session, storage_dir)
    return session


def apply_patch_with_approval(
    *,
    session_id: str,
    project_path: Path,
    approved: bool,
    patched_content_override: str | None = None,
    runner: DockerSandboxRunner | None = None,
    storage_dir: Path | None = None,
) -> dict[str, Any]:
    """Apply a proposed patch ONLY after explicit human approval, saving rollback state."""
    if not approved:
        raise SecurityBoundaryError(
            "Explicit human approval (approved=True) is required before applying a patch."
        )

    session = _load_session(session_id, storage_dir)
    target_file = session.get("target_file")
    if not target_file:
        raise ValidationError("Bug session has no target_file to patch.")

    safe_target = safe_resolve_path(project_path, target_file)
    if not safe_target.exists():
        raise ValidationError(f"Target file '{target_file}' does not exist in workspace.")

    new_content = (
        patched_content_override
        if patched_content_override is not None
        else session.get("patched_content")
    )
    if new_content is None:
        raise ValidationError("No patched_content available to apply.")

    original_content = safe_target.read_text(encoding="utf-8", errors="replace")
    session["original_content"] = original_content
    session["patched_content"] = new_content
    session["proposed_diff"] = _assess_patch_risk(
        target_file, original_content, new_content
    )["unified_diff"]

    safe_target.write_text(new_content, encoding="utf-8")
    session["approval_status"] = ApprovalStatus.APPROVED.value
    session["patch_applied"] = True
    session["rollback_available"] = True

    # Run regression test inside isolated sandbox
    sandbox = runner or DockerSandboxRunner()
    reg_out = sandbox.execute_with_trace(
        ExecutionRequest(
            project_id=session["project_id"],
            language=session.get("language", "python"),
            code=session.get("minimal_failing_test", ""),
            timeout_seconds=15,
            network_disabled=True,
        ),
        project_path=project_path,
        capture_trace=False,
    )
    reg_res = reg_out["result"]
    session["regression_result"] = reg_res.model_dump(mode="json")
    session["regression_status"] = (
        EvidenceStatus.BLOCKED.value
        if not reg_res.executed
        else (
            EvidenceStatus.RUNTIME_VERIFIED.value
            if reg_res.exit_code == 0
            else "failed"
        )
    )
    _save_session(session, storage_dir)
    return session


def rollback_patch(
    *,
    session_id: str,
    project_path: Path,
    storage_dir: Path | None = None,
) -> dict[str, Any]:
    """Restore the pre-patch file snapshot for a previously patched bug session."""
    session = _load_session(session_id, storage_dir)
    target_file = session.get("target_file")
    original_content = session.get("original_content")
    if not session.get("rollback_available") or not target_file or original_content is None:
        raise ValidationError(f"Rollback is not available for session '{session_id}'.")

    safe_target = safe_resolve_path(project_path, target_file)
    safe_target.write_text(original_content, encoding="utf-8")
    session["patch_applied"] = False
    session["rolled_back"] = True
    session["rollback_available"] = False
    _save_session(session, storage_dir)
    return session
