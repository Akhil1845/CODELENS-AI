"""Approval-gated patch proposal, application, regression verification, and rollback."""

from __future__ import annotations

import difflib
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from backend.app.models.entities import PatchProposalRecord
from security_qa.service import get_security_qa_service
from shared.exceptions import SecurityBoundaryError, ValidationError
from shared.utilities import safe_resolve_path


@dataclass
class PatchProposal:
    patch_id: str
    project_id: str
    file_path: str
    original_content: str
    proposed_content: str
    diff: str
    reason: str
    risk_summary: str
    status: str = "pending_approval"


_PATCH_STORE: dict[str, PatchProposal] = {}


def propose_patch(
    *,
    project_id: str,
    project_path: Path,
    file_path: str,
    proposed_content: str,
    reason: str,
    risk_summary: str = "Modifies project source file; review diff before applying.",
    db: Session | None = None,
) -> dict[str, Any]:
    target = safe_resolve_path(project_path, file_path)
    if not target.exists() or not target.is_file():
        raise ValidationError(f"Target file '{file_path}' does not exist in project workspace.")

    original = target.read_text(encoding="utf-8", errors="replace")
    diff_lines = list(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            proposed_content.splitlines(keepends=True),
            fromfile=f"a/{file_path}",
            tofile=f"b/{file_path}",
        )
    )
    diff_text = "".join(diff_lines)
    patch_id = uuid.uuid4().hex[:12]

    if db is not None:
        record = PatchProposalRecord(
            id=patch_id,
            project_id=project_id,
            file_path=file_path,
            original_content=original,
            proposed_content=proposed_content,
            diff=diff_text,
            reason=reason,
            risk_summary=risk_summary,
            status="pending_approval",
        )
        db.add(record)
        db.commit()
    else:
        _PATCH_STORE[patch_id] = PatchProposal(
            patch_id=patch_id,
            project_id=project_id,
            file_path=file_path,
            original_content=original,
            proposed_content=proposed_content,
            diff=diff_text,
            reason=reason,
            risk_summary=risk_summary,
        )

    return {
        "patch_id": patch_id,
        "project_id": project_id,
        "file_path": file_path,
        "diff": diff_text,
        "reason": reason,
        "risk_summary": risk_summary,
        "status": "pending_approval",
    }


def _load_patch(patch_id: str, project_id: str, db: Session | None) -> PatchProposal | PatchProposalRecord:
    if db is not None:
        record = (
            db.query(PatchProposalRecord)
            .filter(
                PatchProposalRecord.id == patch_id,
                PatchProposalRecord.project_id == project_id,
            )
            .first()
        )
        if not record:
            raise ValidationError("Patch proposal not found for this project.")
        return record
    proposal = _PATCH_STORE.get(patch_id)
    if not proposal or proposal.project_id != project_id:
        raise ValidationError("Patch proposal not found for this project.")
    return proposal


def apply_approved_patch(
    *,
    patch_id: str,
    project_id: str,
    project_path: Path,
    approved: bool,
    db: Session | None = None,
) -> dict[str, Any]:
    proposal = _load_patch(patch_id, project_id, db)
    if not approved:
        raise SecurityBoundaryError("Explicit human approval (approved=true) is required to apply a patch.")

    target = safe_resolve_path(project_path, proposal.file_path)
    target.write_text(proposal.proposed_content, encoding="utf-8")
    proposal.status = "applied"
    if db is not None:
        db.commit()

    test_report = get_security_qa_service().run_tests(project_id, project_path)
    return {
        "patch_id": patch_id,
        "status": proposal.status,
        "file_path": proposal.file_path,
        "regression_tests": test_report.model_dump(mode="json"),
    }


def rollback_patch(
    *,
    patch_id: str,
    project_id: str,
    project_path: Path,
    db: Session | None = None,
) -> dict[str, Any]:
    proposal = _load_patch(patch_id, project_id, db)
    target = safe_resolve_path(project_path, proposal.file_path)
    target.write_text(proposal.original_content, encoding="utf-8")
    proposal.status = "rolled_back"
    if db is not None:
        db.commit()
    return {
        "patch_id": patch_id,
        "status": proposal.status,
        "file_path": proposal.file_path,
    }
