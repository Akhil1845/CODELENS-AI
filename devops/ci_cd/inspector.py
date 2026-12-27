"""CI/CD workflow inspection, log secret masking, and evidence-backed failure classification."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

try:
    import yaml  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover - optional fallback for minimal environments
    yaml = None

from shared.enums import EvidenceStatus
from shared.utilities import redact_secrets

# Extra CI/CD-specific credential patterns layered on top of shared.utilities.redact_secrets.
_EXTRA_LOG_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "[REDACTED_GITHUB_PAT]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\bnpm_[A-Za-z0-9]{20,}\b"), "[REDACTED_NPM_TOKEN]"),
    (re.compile(r"\bsbp_[A-Za-z0-9]{20,}\b"), "[REDACTED_SUPABASE_TOKEN]"),
    (re.compile(r"\b(?:eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})\b"), "[REDACTED_JWT]"),
    (
        re.compile(
            r"(?i)((?:postgres(?:ql)?(?:\+[a-z0-9]+)?|mysql|mariadb|mongodb(?:\+srv)?|redis)://"
            r"[^:\s/'\"]*:)([^@\s/'\"]+)(@)"
        ),
        r"\1[REDACTED]\3",
    ),
    (
        re.compile(r"(?i)(authorization\s*:\s*(?:bearer|basic|token)\s+)([^\s'\",;]+)"),
        r"\1[REDACTED]",
    ),
    (
        re.compile(
            r"(?i)((?:VERCEL_TOKEN|FLY_API_TOKEN|RENDER_API_KEY|RAILWAY_TOKEN|"
            r"NEON_API_KEY|SUPABASE_SERVICE_ROLE_KEY|NETLIFY_AUTH_TOKEN|"
            r"AWS_SECRET_ACCESS_KEY|DOCKER_PASSWORD|GITHUB_TOKEN|NPM_TOKEN)\s*[:=]\s*['\"]?)([^\s'\",;]+)"
        ),
        r"\1[REDACTED]",
    ),
    (
        re.compile(r"(?i)([?&](?:token|api_key|apikey|password|secret|access_token)=)([^&\s'\"]+)"),
        r"\1[REDACTED]",
    ),
)

_PINNED_SHA_RE = re.compile(r"@[0-9a-fA-F]{40}$")
_SECRET_IN_RUN_RE = re.compile(r"\$\{\{\s*secrets\.[^}]+\}\}")

# Failure classification rules grounded strictly in concrete log lines.
_FAILURE_RULES: tuple[dict[str, Any], ...] = (
    {
        "category": "dependency",
        "patterns": (
            re.compile(r"ModuleNotFoundError:\s*No module named ['\"]([^'\"]+)['\"]"),
            re.compile(r"ImportError:\s*cannot import name\b.*"),
            re.compile(r"Could not find a version that satisfies the requirement\s+([^\s]+)"),
            re.compile(r"npm ERR!\s*(?:ERESOLVE|E404|code ETARGET|peer dep)"),
            re.compile(r"Cannot find module ['\"]([^'\"]+)['\"]"),
            re.compile(r"error\[E0432\]: unresolved import|go:\s+missing module"),
            re.compile(r"lockfile.*out of date|--frozen-lockfile"),
        ),
        "root_cause": "Missing, incompatible, or unresolved runtime/build dependency.",
        "suggested_fix": (
            "Install the missing package, align dependency versions in the manifest "
            "(pyproject.toml/requirements.txt/package.json), regenerate the lockfile, "
            "and verify private registry credentials if fetching scoped packages."
        ),
    },
    {
        "category": "testing",
        "patterns": (
            re.compile(r"^FAILED\s+\S+::\S+"),
            re.compile(r"\bAssertionError\b"),
            re.compile(r"\b\d+\s+failed\b.*\bin\s+\d"),
            re.compile(r"FAIL\s+\S+\.(?:test|spec)\.[jt]sx?"),
            re.compile(r"Test Suites:\s+\d+\s+failed"),
            re.compile(r"Coverage threshold .* not met|FAIL\s+coverage"),
            re.compile(r"pytest.*exit code [1-5]\b"),
        ),
        "root_cause": "Automated test suite or coverage check failed.",
        "suggested_fix": (
            "Inspect the failing test case(s) and assertion diffs listed in the evidence lines, "
            "reproduce locally with the same test runner flags, and fix either the regression "
            "or outdated test expectation."
        ),
    },
    {
        "category": "configuration",
        "patterns": (
            re.compile(r"(?i)(?:missing|required|unset)\s+(?:env|environment)\s+(?:var|variable)"),
            re.compile(r"KeyError:\s*['\"][A-Z][A-Z0-9_]{2,}['\"]"),
            re.compile(r"(?i)yaml\.scanner\.ScannerError|invalid yaml|JSONDecodeError|SyntaxError.*JSON"),
            re.compile(r"(?i)CORS.*(?:blocked|error|invalid|misconfig)"),
            re.compile(r"(?i)EADDRINUSE|address already in use"),
            re.compile(r"(?i)connection refused|could not connect to server|authentication failed for user"),
            re.compile(r"(?i)\b401 Unauthorized\b|\b403 Forbidden\b|invalid (?:api[_ ]key|token|credentials)"),
        ),
        "root_cause": "Environment variable, config syntax, authentication, or network configuration error.",
        "suggested_fix": (
            "Verify required secrets and environment variables are configured in GitHub Actions / "
            "deployment settings, validate YAML/JSON config syntax, check DB/service URLs and ports, "
            "and confirm CORS/auth credentials."
        ),
    },
    {
        "category": "deployment",
        "patterns": (
            re.compile(r"(?i)(?:vercel|netlify|render|railway|fly(?:ctl|\.io)?).*(?:error|failed|fatal)"),
            re.compile(r"(?i)health ?check.*failed|readiness probe failed|liveness probe failed"),
            re.compile(r"(?i)OOMKilled|CrashLoopBackOff|ImagePullBackOff|ErrImagePull"),
            re.compile(r"(?i)deployment (?:failed|timed out|rolled back)|rollout.*exceeded its progress deadline"),
            re.compile(r"(?i)manifest unknown|failed to push|denied: requested access to the resource"),
        ),
        "root_cause": "Cloud deployment, container registry, or runtime health-check failure.",
        "suggested_fix": (
            "Check deployment provider credentials and target region/app name, confirm the container "
            "image builds and starts on the configured PORT, verify the health-check endpoint returns "
            "HTTP 200, and check container memory limits if OOMKilled."
        ),
    },
    {
        "category": "build",
        "patterns": (
            re.compile(r"error TS\d+:"),
            re.compile(r"SyntaxError:\s"),
            re.compile(r"ERROR \[.*\]\s+RUN\s|failed to solve:|dockerfile parse error", re.IGNORECASE),
            re.compile(r"Build failed|vite.*build.*error|webpack.*compiled with \d+ error", re.IGNORECASE),
            re.compile(r"Module build failed|TypeError:.*during build"),
            re.compile(r"rustc.*error\[E\d+\]|undefined:\s+\w+.*go"),
        ),
        "root_cause": "Source compilation, TypeScript/bundler build, or Docker image build failure.",
        "suggested_fix": (
            "Review the first compiler/bundler error line above cascading errors, fix the syntax "
            "or type mismatch, and verify the build command succeeds locally and inside Docker."
        ),
    },
)


def inspect_cicd_workflows(project_path: Path) -> dict[str, Any]:
    wf_dir = project_path / ".github" / "workflows"
    if not wf_dir.exists() or not wf_dir.is_dir():
        return {"workflows": [], "ci_configured": False}
    files = sorted(
        p.relative_to(project_path).as_posix()
        for p in wf_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".yml", ".yaml"}
    )
    return {"workflows": files, "ci_configured": bool(files)}


def mask_sensitive_log_data(log_text: str) -> str:
    """Mask secrets, tokens, JWTs, database passwords, and auth headers from CI/CD logs."""
    if not log_text:
        return ""
    masked = redact_secrets(log_text)
    for pattern, replacement in _EXTRA_LOG_SECRET_PATTERNS:
        masked = pattern.sub(replacement, masked)
    return masked


def inspect_workflow_files(project_path: Path | str) -> dict[str, Any]:
    """Parse local GitHub Actions workflow files and flag security/reliability issues."""
    root = Path(project_path).resolve()
    base = inspect_cicd_workflows(root)
    if not base["ci_configured"]:
        return {
            **base,
            "details": [],
            "security_warnings": [],
            "reliability_warnings": [],
        }

    details: list[dict[str, Any]] = []
    security_warnings: list[str] = []
    reliability_warnings: list[str] = []

    for rel_path in base["workflows"]:
        wf_path = root / rel_path
        raw = wf_path.read_text(encoding="utf-8", errors="ignore")
        wf_info: dict[str, Any] = {
            "path": rel_path,
            "name": wf_path.stem,
            "triggers": [],
            "jobs": [],
            "has_permissions": False,
        }

        if yaml is not None:
            try:
                parsed = yaml.safe_load(raw)
            except yaml.YAMLError as exc:
                reliability_warnings.append(f"{rel_path}: Invalid YAML syntax ({exc}).")
                details.append(wf_info)
                continue
            if isinstance(parsed, dict):
                wf_info["name"] = str(parsed.get("name") or wf_path.stem)
                triggers = parsed.get("on", parsed.get(True))  # PyYAML may load bare `on:` as True
                if isinstance(triggers, dict):
                    wf_info["triggers"] = sorted(str(k) for k in triggers)
                elif isinstance(triggers, list):
                    wf_info["triggers"] = [str(k) for k in triggers]
                elif isinstance(triggers, str):
                    wf_info["triggers"] = [triggers]

                wf_info["has_permissions"] = "permissions" in parsed
                if not wf_info["has_permissions"]:
                    security_warnings.append(
                        f"{rel_path}: Missing explicit least-privilege 'permissions:' block."
                    )

                jobs = parsed.get("jobs") if isinstance(parsed.get("jobs"), dict) else {}
                for job_id, job_cfg in jobs.items():
                    if not isinstance(job_cfg, dict):
                        continue
                    steps = job_cfg.get("steps") if isinstance(job_cfg.get("steps"), list) else []
                    wf_info["jobs"].append(
                        {
                            "id": str(job_id),
                            "runs_on": str(job_cfg.get("runs-on") or "unknown"),
                            "step_count": len(steps),
                            "has_timeout": "timeout-minutes" in job_cfg,
                        }
                    )
                    if "timeout-minutes" not in job_cfg:
                        reliability_warnings.append(
                            f"{rel_path} (job '{job_id}'): Missing timeout-minutes."
                        )
                    for step in steps:
                        if not isinstance(step, dict):
                            continue
                        uses = step.get("uses")
                        if isinstance(uses, str) and "@" in uses and not _PINNED_SHA_RE.search(uses):
                            security_warnings.append(
                                f"{rel_path} (job '{job_id}'): Action '{uses}' is not pinned to a commit SHA."
                            )
                        run_cmd = step.get("run")
                        if isinstance(run_cmd, str) and _SECRET_IN_RUN_RE.search(run_cmd):
                            security_warnings.append(
                                f"{rel_path} (job '{job_id}'): Secret interpolated directly in shell 'run:'; pass via 'env:' instead."
                            )
        else:
            # Lightweight line-based fallback when PyYAML is unavailable.
            for line in raw.splitlines():
                stripped = line.strip()
                item = stripped[1:].strip() if stripped.startswith("-") else stripped
                if item.startswith("name:") and wf_info["name"] == wf_path.stem:
                    wf_info["name"] = item.split(":", 1)[1].strip().strip("'\"")
                elif item.startswith("permissions:"):
                    wf_info["has_permissions"] = True
                elif item.startswith("uses:"):
                    uses = item.split(":", 1)[1].strip().strip("'\"")
                    if "@" in uses and not _PINNED_SHA_RE.search(uses):
                        security_warnings.append(
                            f"{rel_path}: Action '{uses}' is not pinned to a commit SHA."
                        )
                elif item.startswith("run:") and _SECRET_IN_RUN_RE.search(item):
                    security_warnings.append(
                        f"{rel_path}: Secret interpolated directly in shell 'run:'; pass via 'env:' instead."
                    )

        details.append(wf_info)

    return {
        **base,
        "details": details,
        "security_warnings": security_warnings,
        "reliability_warnings": reliability_warnings,
    }


def analyze_ci_logs(
    log_text: str,
    *,
    job_name: str | None = None,
    max_evidence_lines: int = 8,
) -> dict[str, Any]:
    """Mask sensitive data and classify CI/CD failure causes strictly from actual log evidence."""
    masked = mask_sensitive_log_data(log_text or "")
    lines = masked.splitlines()
    secrets_redacted = masked != (log_text or "")

    if not masked.strip():
        return {
            "job_name": job_name,
            "failure_detected": False,
            "primary_category": "unknown",
            "categories": [],
            "root_causes": [],
            "suggested_fixes": [],
            "evidence_lines": [],
            "secrets_redacted": False,
            "evidence_status": EvidenceStatus.NOT_DETECTED.value,
            "masked_log_preview": "",
        }

    matched_categories: list[dict[str, Any]] = []
    evidence_lines: list[dict[str, Any]] = []

    for rule in _FAILURE_RULES:
        category = rule["category"]
        cat_matches: list[dict[str, Any]] = []
        for idx, line in enumerate(lines, start=1):
            for pattern in rule["patterns"]:
                if pattern.search(line):
                    item = {
                        "line": idx,
                        "category": category,
                        "text": line.strip()[:300],
                    }
                    cat_matches.append(item)
                    break
            if len(cat_matches) >= max_evidence_lines:
                break

        if cat_matches:
            matched_categories.append(
                {
                    "category": category,
                    "match_count": len(cat_matches),
                    "confidence": min(0.95, 0.65 + 0.08 * len(cat_matches)),
                    "root_cause": rule["root_cause"],
                    "suggested_fix": rule["suggested_fix"],
                }
            )
            evidence_lines.extend(cat_matches)

    matched_categories.sort(key=lambda c: c["match_count"], reverse=True)
    primary = matched_categories[0]["category"] if matched_categories else "none"
    preview_lines = lines[-80:] if len(lines) > 80 else lines

    return {
        "job_name": job_name,
        "failure_detected": bool(matched_categories),
        "primary_category": primary,
        "categories": [c["category"] for c in matched_categories],
        "classifications": matched_categories,
        "root_causes": [c["root_cause"] for c in matched_categories],
        "suggested_fixes": [c["suggested_fix"] for c in matched_categories],
        "evidence_lines": evidence_lines[: max_evidence_lines * 2],
        "secrets_redacted": secrets_redacted,
        "evidence_status": (
            EvidenceStatus.RUNTIME_VERIFIED.value
            if matched_categories
            else EvidenceStatus.NOT_DETECTED.value
        ),
        "masked_log_preview": "\n".join(preview_lines),
    }
