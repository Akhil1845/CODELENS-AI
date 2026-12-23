"""Static security analyzer integrating Bandit, Semgrep, and OWASP AST patterns."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from shared.constants import IGNORED_DIRECTORIES
from shared.enums import EvidenceStatus, SeverityLevel
from shared.schemas import EvidenceItem, Finding

_OWASP_PATTERNS: tuple[tuple[str, str, re.Pattern[str], SeverityLevel, str], ...] = (
    (
        "owasp_eval_exec",
        "Dynamic code execution via eval()/exec()",
        re.compile(r"\b(?:eval|exec)\s*\("),
        SeverityLevel.HIGH,
        "Avoid eval/exec on untrusted input; use ast.literal_eval or explicit dispatch.",
    ),
    (
        "owasp_shell_true",
        "Subprocess invocation with shell=True",
        re.compile(r"subprocess\.\w+\(.*shell\s*=\s*True"),
        SeverityLevel.HIGH,
        "Pass argument list with shell=False to prevent command injection.",
    ),
    (
        "owasp_pickle",
        "Unsafe deserialization with pickle.loads/load",
        re.compile(r"\bpickle\.loads?\("),
        SeverityLevel.HIGH,
        "Use JSON or Pydantic validation instead of pickle on untrusted payloads.",
    ),
    (
        "owasp_yaml_load",
        "Unsafe yaml.load() without SafeLoader",
        re.compile(r"\byaml\.load\((?!.*Loader\s*=\s*yaml\.SafeLoader)"),
        SeverityLevel.MEDIUM,
        "Replace yaml.load(...) with yaml.safe_load(...).",
    ),
)


def run_owasp_pattern_checks(project_id: str, project_path: Path) -> list[Finding]:
    """Scan Python source files for high-risk OWASP sinks."""
    findings: list[Finding] = []
    if not project_path.exists():
        return findings

    for item in sorted(project_path.rglob("*.py")):
        if not item.is_file() or item.is_symlink():
            continue
        if any(part in IGNORED_DIRECTORIES for part in item.parts):
            continue
        rel = item.relative_to(project_path).as_posix()
        text = item.read_text(encoding="utf-8", errors="replace")
        for line_no, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            for code, title, pattern, severity, rec in _OWASP_PATTERNS:
                if pattern.search(line):
                    findings.append(
                        Finding(
                            id=f"{project_id}:{code}:{rel}:{line_no}",
                            title=title,
                            description=f"Detected potential unsafe sink in {rel}:{line_no}.",
                            category="owasp_static_check",
                            severity=severity,
                            evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
                            file_path=rel,
                            line_start=line_no,
                            line_end=line_no,
                            recommendation=rec,
                            evidence=[
                                EvidenceItem(
                                    source=f"{rel}:{line_no}",
                                    file_path=rel,
                                    line_start=line_no,
                                    line_end=line_no,
                                    snippet=stripped[:180],
                                    status=EvidenceStatus.SOURCE_CONFIRMED,
                                    confidence=0.9,
                                    collector="owasp_pattern_scanner",
                                )
                            ],
                        )
                    )
    return findings


def run_bandit_scanner(project_id: str, project_path: Path) -> tuple[bool, list[Finding], str | None]:
    """Execute Bandit static analyzer if available, returning actual findings or unavailability reason."""
    bandit_cmd = shutil.which("bandit")
    cmd = [bandit_cmd] if bandit_cmd else [sys.executable, "-m", "bandit"]
    try:
        probe = subprocess.run(  # noqa: S603
            [*cmd, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if probe.returncode != 0:
            return False, [], "Bandit module/CLI is not installed."
    except Exception as exc:
        return False, [], f"Bandit check failed: {exc}"

    try:
        proc = subprocess.run(  # noqa: S603
            [*cmd, "-r", str(project_path), "-f", "json", "-q"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if not proc.stdout.strip():
            return True, [], None
        data = json.loads(proc.stdout)
        findings: list[Finding] = []
        severity_map = {
            "HIGH": SeverityLevel.HIGH,
            "MEDIUM": SeverityLevel.MEDIUM,
            "LOW": SeverityLevel.LOW,
        }
        for issue in data.get("results", []):
            file_raw = str(issue.get("filename", ""))
            try:
                rel = Path(file_raw).resolve().relative_to(project_path.resolve()).as_posix()
            except Exception:
                rel = file_raw
            line_no = int(issue.get("line_number", 1))
            findings.append(
                Finding(
                    id=f"{project_id}:bandit:{issue.get('test_id')}:{rel}:{line_no}",
                    title=f"[Bandit {issue.get('test_id')}] {issue.get('issue_text')}",
                    description=str(issue.get("issue_text", "")),
                    category="bandit_sast",
                    severity=severity_map.get(str(issue.get("issue_severity", "LOW")).upper(), SeverityLevel.LOW),
                    evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
                    file_path=rel,
                    line_start=line_no,
                    line_end=line_no,
                    recommendation=str(issue.get("more_info") or "Review Bandit rule guidance."),
                )
            )
        return True, findings, None
    except Exception as exc:
        return False, [], f"Bandit execution failed: {exc}"


def run_semgrep_scanner(project_id: str, project_path: Path) -> tuple[bool, list[Finding], str | None]:
    """Run Semgrep CLI if installed locally; otherwise report unavailability honestly."""
    semgrep_bin = shutil.which("semgrep")
    if not semgrep_bin:
        return False, [], "Semgrep CLI not installed on PATH."
    try:
        proc = subprocess.run(  # noqa: S603
            [semgrep_bin, "--config", "auto", "--json", str(project_path)],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        if proc.returncode not in (0, 1) or not proc.stdout.strip():
            return False, [], proc.stderr.strip() or "Semgrep failed to produce JSON output."
        data = json.loads(proc.stdout)
        findings: list[Finding] = []
        for idx, res in enumerate(data.get("results", [])):
            path = str(res.get("path", ""))
            start_line = int(res.get("start", {}).get("line", 1))
            findings.append(
                Finding(
                    id=f"{project_id}:semgrep:{idx}:{start_line}",
                    title=f"[Semgrep] {res.get('check_id', 'finding')}",
                    description=str(res.get("extra", {}).get("message", "")),
                    category="semgrep_sast",
                    severity=SeverityLevel.MEDIUM,
                    evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
                    file_path=path,
                    line_start=start_line,
                    line_end=int(res.get("end", {}).get("line", start_line)),
                )
            )
        return True, findings, None
    except Exception as exc:
        return False, [], f"Semgrep execution failed: {exc}"
