"""Deterministic WCAG 2.1 static accessibility scanner for HTML, JSX, and TSX files."""

from __future__ import annotations

import re
from pathlib import Path

from shared.constants import IGNORED_DIRECTORIES
from shared.enums import EvidenceStatus, SeverityLevel
from shared.schemas import EvidenceItem, Finding

_IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<html\b[^>]*>", re.IGNORECASE)
_INPUT_TAG_RE = re.compile(r"<(?:input|select|textarea)\b[^>]*>", re.IGNORECASE)
_CLICKABLE_DIV_RE = re.compile(r"<(?:div|span)\b[^>]*(?:onClick|onclick)=[^>]*>", re.IGNORECASE)
_LABEL_FOR_RE = re.compile(r"""(?:htmlFor|for)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_ID_ATTR_RE = re.compile(r"""\bid\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _wcag_finding(
    *,
    fid: str,
    project_id: str,
    title: str,
    severity: SeverityLevel,
    description: str,
    remediation: str,
    rel: str,
    line_num: int,
    snippet: str,
) -> Finding:
    return Finding(
        id=fid,
        project_id=project_id,
        category="accessibility",
        title=title,
        severity=severity,
        evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
        description=description,
        remediation=remediation,
        evidence=[
            EvidenceItem(
                source=rel,
                collector="wcag_scanner",
                file_path=rel,
                line_start=line_num,
                line_end=line_num,
                snippet=snippet[:160],
            )
        ],
    )


def scan_accessibility(project_id: str, project_path: Path) -> list[Finding]:
    """Scan HTML/JSX/TSX sources for common WCAG 2.1 Level A/AA issues."""
    findings: list[Finding] = []
    if not project_path.exists():
        return findings

    extensions = {".html", ".htm", ".jsx", ".tsx"}
    for item in sorted(project_path.rglob("*")):
        if not item.is_file() or item.is_symlink() or item.suffix.lower() not in extensions:
            continue
        if any(part in IGNORED_DIRECTORIES for part in item.parts):
            continue
        rel = item.relative_to(project_path).as_posix()
        text = item.read_text(encoding="utf-8", errors="replace")
        label_targets = set(_LABEL_FOR_RE.findall(text))

        # WCAG 3.1.1: Missing lang attribute on <html>
        for m in _HTML_TAG_RE.finditer(text):
            tag = m.group(0)
            if not re.search(r"\blang\s*=", tag, re.IGNORECASE):
                ln = _line_of(text, m.start())
                findings.append(
                    _wcag_finding(
                        fid=f"wcag_lang_{len(findings) + 1}",
                        project_id=project_id,
                        title="WCAG 3.1.1: Missing lang attribute on <html>",
                        severity=SeverityLevel.MEDIUM,
                        description="Document root <html> lacks a lang attribute for screen readers.",
                        remediation='Add lang="en" (or appropriate locale) to <html>.',
                        rel=rel,
                        line_num=ln,
                        snippet=tag,
                    )
                )

        # WCAG 1.1.1: Missing alt attribute on <img>
        for m in _IMG_TAG_RE.finditer(text):
            tag = m.group(0)
            if not re.search(r"\balt\s*=", tag, re.IGNORECASE):
                ln = _line_of(text, m.start())
                findings.append(
                    _wcag_finding(
                        fid=f"wcag_img_alt_{len(findings) + 1}",
                        project_id=project_id,
                        title="WCAG 1.1.1: Image missing alt attribute",
                        severity=SeverityLevel.HIGH,
                        description="<img> element has no alt attribute for assistive technologies.",
                        remediation='Provide descriptive alt="..." or alt="" for decorative images.',
                        rel=rel,
                        line_num=ln,
                        snippet=tag,
                    )
                )

        # WCAG 1.3.1 / 4.1.2: Form control without accessible label
        for m in _INPUT_TAG_RE.finditer(text):
            tag = m.group(0)
            if re.search(r"""type\s*=\s*["'](?:hidden|submit|button|reset)["']""", tag, re.IGNORECASE):
                continue
            has_aria = bool(re.search(r"\b(?:aria-label|aria-labelledby|title)\s*=", tag, re.IGNORECASE))
            id_match = _ID_ATTR_RE.search(tag)
            has_for_label = bool(id_match and id_match.group(1) in label_targets)
            if not has_aria and not has_for_label:
                ln = _line_of(text, m.start())
                findings.append(
                    _wcag_finding(
                        fid=f"wcag_input_label_{len(findings) + 1}",
                        project_id=project_id,
                        title="WCAG 4.1.2: Form input lacks associated label or aria-label",
                        severity=SeverityLevel.MEDIUM,
                        description="Input/select/textarea has no matching <label for/htmlFor> or aria-label.",
                        remediation="Associate a <label htmlFor=...> or add aria-label.",
                        rel=rel,
                        line_num=ln,
                        snippet=tag,
                    )
                )

        # WCAG 2.1.1: Clickable non-semantic div/span without role/tabIndex
        for m in _CLICKABLE_DIV_RE.finditer(text):
            tag = m.group(0)
            has_role = bool(re.search(r"\brole\s*=", tag, re.IGNORECASE))
            has_tabindex = bool(re.search(r"\btabIndex\s*=|\btabindex\s*=", tag, re.IGNORECASE))
            if not has_role or not has_tabindex:
                ln = _line_of(text, m.start())
                findings.append(
                    _wcag_finding(
                        fid=f"wcag_clickable_div_{len(findings) + 1}",
                        project_id=project_id,
                        title="WCAG 2.1.1: Clickable non-semantic element without keyboard/role support",
                        severity=SeverityLevel.MEDIUM,
                        description="Clickable <div> or <span> is missing role or tabIndex for keyboard users.",
                        remediation="Use a native <button> element or add role='button' and tabIndex={0}.",
                        rel=rel,
                        line_num=ln,
                        snippet=tag,
                    )
                )

    return findings
