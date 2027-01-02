"""Reusable pattern matching engine with strict evidence separation."""

from __future__ import annotations

import ast
import io
import re
import tokenize
from dataclasses import dataclass

from intelligence.evidence.collector import (
    format_evidence_source,
    make_line_evidence,
    normalize_line_number,
    pick_manifest_version,
    sanitize_snippet,
    sanitize_version,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency, normalize_package_name
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch

# Canonical JavaScript/TypeScript source extensions shared across detectors.
JS_TS_EXTENSIONS: frozenset[str] = frozenset(
    {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"}
)

_SLASH_COMMENT_EXTS = (
    frozenset(
        {
            ".java",
            ".c",
            ".cpp",
            ".cc",
            ".cxx",
            ".h",
            ".hpp",
            ".cs",
            ".go",
            ".rs",
            ".kt",
            ".kts",
            ".swift",
            ".php",
            ".css",
            ".scss",
            ".sass",
            ".prisma",
        }
    )
    | JS_TS_EXTENSIONS
)
_HASH_COMMENT_EXTS = frozenset({".py", ".sh", ".ps1", ".rb", ".yaml", ".yml", ".toml", ".ini", ".tf"})
_SQL_COMMENT_EXTS = frozenset({".sql"})


@dataclass(frozen=True)
class DetectionRule:
    """Declarative rule separating source confirmation from config confirmation."""

    name: str
    category: str
    source_patterns: tuple[re.Pattern[str], ...]
    dependency_names: tuple[str, ...] = ()
    extensions: tuple[str, ...] = ()
    notes: str | None = None


def _python_docstring_lines(source: str) -> set[int]:
    """Return 1-indexed line numbers belonging to Python module/class/function docstrings."""
    doc_lines: set[int] = set()
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, TypeError):
        return doc_lines

    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if not node.body:
                continue
            first = node.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                end = first.end_lineno or first.lineno
                doc_lines.update(range(first.lineno, end + 1))
    return doc_lines


def _filter_python_lines(source: str, raw_lines: list[str]) -> list[str]:
    """Mask Python docstrings and comment text while preserving 1-indexed line alignment."""
    doc_lines = _python_docstring_lines(source)
    comment_starts: dict[int, int] = {}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.COMMENT:
                line_no, col = tok.start
                if line_no not in comment_starts or col < comment_starts[line_no]:
                    comment_starts[line_no] = col
    except (tokenize.TokenError, IndentationError):
        # Graceful fallback for malformed Python snippets: strip full-line '#' comments.
        return [
            ""
            if (idx in doc_lines or line.lstrip().startswith("#"))
            else line
            for idx, line in enumerate(raw_lines, start=1)
        ]

    filtered: list[str] = []
    for idx, line in enumerate(raw_lines, start=1):
        if idx in doc_lines:
            filtered.append("")
        elif idx in comment_starts:
            filtered.append(line[: comment_starts[idx]])
        else:
            filtered.append(line)
    return filtered


def _filter_non_python_lines(extension: str, raw_lines: list[str]) -> list[str]:
    """Strip full-line, block, and inline comments while preserving string literals."""
    filtered: list[str] = []
    in_block = False
    is_slash = extension in _SLASH_COMMENT_EXTS
    is_hash = extension in _HASH_COMMENT_EXTS
    is_sql = extension in _SQL_COMMENT_EXTS
    if not (is_slash or is_hash or is_sql):
        return list(raw_lines)

    for line in raw_lines:
        out: list[str] = []
        quote: str | None = None
        i = 0
        length = len(line)
        while i < length:
            ch = line[i]
            if in_block:
                if ch == "*" and i + 1 < length and line[i + 1] == "/":
                    in_block = False
                    out.append(" ")
                    i += 2
                else:
                    i += 1
                continue

            if quote is not None:
                out.append(ch)
                if is_sql and ch == "'" and quote == "'" and i + 1 < length and line[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                if ch == "\\" and not is_sql and i + 1 < length:
                    out.append(line[i + 1])
                    i += 2
                    continue
                if ch == quote:
                    quote = None
                i += 1
                continue

            if ch in {'"', "'"} or (ch == "`" and extension in JS_TS_EXTENSIONS):
                quote = ch
                out.append(ch)
                i += 1
                continue

            if is_slash and ch == "/" and i + 1 < length and (i == 0 or line[i - 1] != "\\"):
                nxt = line[i + 1]
                if nxt == "/":
                    break
                if nxt == "*":
                    in_block = True
                    i += 2
                    continue

            if is_sql and ch == "-" and i + 1 < length and line[i + 1] == "-":
                break

            if is_hash and ch == "#" and (i == 0 or line[i - 1].isspace()):
                break

            out.append(ch)
            i += 1

        filtered.append("".join(out))
    return filtered


def filter_env_template_lines(raw_lines: list[str]) -> list[str]:
    """Strip full-line and whitespace-preceded ``#`` comments from env-template files."""
    return _filter_non_python_lines(".ini", raw_lines)


def _matchable_lines(file: ScannedFile) -> tuple[list[str], list[str]]:
    """Return ``(raw_lines, matchable_lines)`` with identical 1-indexed alignment."""
    raw_lines = file.content.splitlines()
    ext = file.extension.lower()
    if ext == ".py":
        return raw_lines, _filter_python_lines(file.content, raw_lines)
    return raw_lines, _filter_non_python_lines(ext, raw_lines)


def _dependency_lookup_keys(name: str, ecosystem: str) -> tuple[str, ...]:
    """Return normalized lookup keys covering hyphen/underscore/case variants."""
    eco_norm = normalize_package_name(name, ecosystem)
    py_norm = normalize_package_name(name, "python")
    lower = name.strip().lower()
    keys: list[str] = []
    for candidate in (eco_norm, py_norm, lower):
        if candidate and candidate not in keys:
            keys.append(candidate)
    return tuple(keys)


def evaluate_detection_rules(
    files: list[ScannedFile],
    deps: list[DeclaredDependency],
    rules: tuple[DetectionRule, ...],
    *,
    collector: str,
) -> list[TechnologyMatch]:
    """Evaluate rules across scanned files and manifest dependencies without guessing."""
    dep_index: dict[str, list[DeclaredDependency]] = {}
    for dep in deps:
        base_norm = dep.normalized_name or normalize_package_name(dep.name, dep.ecosystem)
        keys = {base_norm, normalize_package_name(dep.name, "python"), dep.name.strip().lower()}
        for key in keys:
            if key:
                dep_index.setdefault(key, []).append(dep)

    # Pre-filter lines once per file rather than once per rule.
    cached_lines: dict[str, tuple[list[str], list[str]]] = {}

    matches: list[TechnologyMatch] = []
    for rule in rules:
        source_ev: list[EvidenceItem] = []
        config_ev: list[EvidenceItem] = []

        for f in files:
            if rule.extensions and f.extension.lower() not in rule.extensions:
                continue
            pair = cached_lines.get(f.relative_path)
            if pair is None:
                pair = _matchable_lines(f)
                cached_lines[f.relative_path] = pair
            raw_lines, matchable = pair
            for line_no, (raw_line, code_line) in enumerate(
                zip(raw_lines, matchable, strict=False), start=1
            ):
                if not code_line.strip():
                    continue
                if any(pat.search(code_line) for pat in rule.source_patterns):
                    source_ev.append(
                        make_line_evidence(
                            f,
                            line_number=line_no,
                            snippet=raw_line,
                            collector=collector,
                            status=EvidenceStatus.SOURCE_CONFIRMED,
                        )
                    )
                    if len(source_ev) >= 5:
                        break
            if len(source_ev) >= 5:
                break

        seen_deps: set[tuple[str, str, str, int | None, str]] = set()
        dep_versions: list[str | None] = []
        for dep_name in rule.dependency_names:
            for key in _dependency_lookup_keys(dep_name, "python"):
                for dep in dep_index.get(key, []):
                    dep_norm = dep.normalized_name or normalize_package_name(
                        dep.name, dep.ecosystem
                    )
                    dedup_key = (
                        dep.ecosystem,
                        dep_norm,
                        dep.manifest_file,
                        normalize_line_number(dep.line_number),
                        dep.group,
                    )
                    if dedup_key in seen_deps:
                        continue
                    seen_deps.add(dedup_key)
                    clean_version = sanitize_version(dep.version)
                    dep_versions.append(clean_version)
                    dep_line_no = normalize_line_number(dep.line_number)
                    dep_details: dict[str, object] = {
                        "ecosystem": dep.ecosystem,
                        "normalized_name": dep_norm,
                        "group": dep.group,
                    }
                    if clean_version is not None:
                        dep_details["version"] = clean_version
                    config_ev.append(
                        EvidenceItem(
                            source=format_evidence_source(dep.manifest_file, dep_line_no),
                            file_path=dep.manifest_file,
                            line_start=dep_line_no,
                            line_end=dep_line_no,
                            snippet=sanitize_snippet(f"{dep.name} {dep.version or ''}".strip()),
                            status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                            confidence=0.9,
                            collector=collector,
                            details=dep_details,
                        )
                    )

        resolved_version = pick_manifest_version(dep_versions)
        if source_ev:
            matches.append(
                TechnologyMatch(
                    name=rule.name,
                    category=rule.category,
                    version=resolved_version,
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    evidence=source_ev + config_ev[:2],
                    notes=rule.notes,
                )
            )
        elif config_ev:
            matches.append(
                TechnologyMatch(
                    name=rule.name,
                    category=rule.category,
                    version=resolved_version,
                    status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                    evidence=config_ev[:3],
                    notes="Declared in dependency/configuration manifest; no active source usage confirmed.",
                )
            )
    return matches
