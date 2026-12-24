"""Static multi-ecosystem dependency manifest parser.

Extracts declared dependencies without executing build scripts, installing
packages, or evaluating arbitrary repository code.

Important accuracy note:
    A declared dependency indicates configuration presence only
    (``EvidenceStatus.CONFIGURATION_CONFIRMED`` or ``UNKNOWN`` for unresolved
    dynamic declarations). It does NOT prove the package is imported or
    actively used in source code.

Supported manifests:
    - Python: ``requirements.txt``, ``requirements*.txt``, ``requirements/*.txt``,
      ``pyproject.toml`` (PEP 621, optional-dependencies, build-system, Poetry),
      ``Pipfile``
    - JavaScript / TypeScript: ``package.json`` (dependencies, devDependencies,
      optionalDependencies, peerDependencies)
    - Java / Kotlin: ``pom.xml`` (Maven), ``build.gradle``, ``build.gradle.kts``
    - Go: ``go.mod``
    - Rust: ``Cargo.toml``
    - PHP: ``composer.json``
    - Ruby: ``Gemfile``
"""

from __future__ import annotations

import json
import re
import tomllib
import xml.etree.ElementTree as ET
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any
from xml.parsers import expat

from intelligence.repository.scanner import ScannedFile
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch
from shared.utilities import redact_secrets

# Backward-compatible regex retained for external/simple inspection.
_REQUIREMENTS_FILENAME_RE = re.compile(r"^requirements[A-Za-z0-9_.\-]*\.txt$")
_PEP508_NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")
_PEP508_RE = re.compile(
    r"^\s*([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)"
    r"(?:\s*\[\s*([^\]]+)\s*\])?"
    r"(?:\s*(@\s*\S+|\([^)]*\)|[<>=!~]=?\s*.+))?\s*$"
)
_PEP508_SPEC_CLAUSE_RE = re.compile(
    r"^(?:===|==|~=|!=|<=|>=|<|>)\s*[A-Za-z0-9.*+\-_!]+$"
)
_TOML_LINE_NO_RE = re.compile(r"at line (\d+)")
_XML_DTD_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_XML_PLACEHOLDER_RE = re.compile(r"\$\{([^}]+)\}")

# Gradle common dependency configurations -> normalized dependency group.
_GRADLE_CONFIG_GROUPS: dict[str, str] = {
    "implementation": "production",
    "api": "production",
    "runtimeonly": "production",
    "compile": "production",
    "runtime": "production",
    "testimplementation": "development",
    "testruntimeonly": "development",
    "testcompileonly": "development",
    "testcompile": "development",
    "androidtestimplementation": "development",
    "developmentonly": "development",
    "compileonly": "optional",
    "compileonlyapi": "optional",
    "annotationprocessor": "build",
    "kapt": "build",
    "ksp": "build",
    "classpath": "build",
}
_GRADLE_STRING_DEP_RE = re.compile(
    r"^\s*([A-Za-z][A-Za-z0-9_]*)\s*(?:\(\s*|\s+)['\"]([^'\"]+)['\"]\s*\)?"
)
_GRADLE_MAP_DEP_RE = re.compile(
    r"^\s*([A-Za-z][A-Za-z0-9_]*)\s*\(?\s*(?=.*group\s*:)(?=.*name\s*:)(.+?)\s*\)?\s*$"
)
_GRADLE_MAP_KV_RE = re.compile(r"\b(group|name|version)\s*:\s*['\"]([^'\"]+)['\"]")
_GRADLE_LIBS_DEP_RE = re.compile(
    r"^\s*([A-Za-z][A-Za-z0-9_]*)\s*(?:\(\s*|\s+)(libs\.[A-Za-z0-9_.\-]+)\s*\)?"
)
_GRADLE_PLATFORM_DEP_RE = re.compile(
    r"^\s*([A-Za-z][A-Za-z0-9_]*)\s*\(\s*(enforcedPlatform|platform)\s*\(\s*(['\"])([^'\"]+)\3\s*\)\s*\)"
)
_GRADLE_PLATFORM_DYNAMIC_RE = re.compile(
    r"^\s*([A-Za-z][A-Za-z0-9_]*)\s*\(\s*(enforcedPlatform|platform)\s*\(\s*([^)]+)\s*\)\s*\)"
)
_GRADLE_PROJECT_DEP_RE = re.compile(
    r"^\s*([A-Za-z][A-Za-z0-9_]*)\s*\(?\s*project\s*\("
)

_GOMOD_REQUIRE_LINE_RE = re.compile(r"^([^\s]+)\s+([^\s]+)(.*)$")
_GEM_LINE_RE = re.compile(r"^\s*gem\s+(['\"])([^'\"]+)\1(?:\s*,\s*(.*))?$")
_GEM_GROUP_START_RE = re.compile(r"^\s*group\s+([:\w,\s]+)\s+do\b")
_GEM_BLOCK_KEYWORD_RE = re.compile(
    r"^(?:if|unless|case|while|until|for|begin|def|class|module)\b"
)
_GEM_TRAILING_DO_RE = re.compile(r"\bdo\s*(?:\|[^|]*\|)?\s*$")
_GEM_VERSION_QUOTED_RE = re.compile(r"(['\"])([^'\"]+)\1")
_GEM_GROUP_OPT_RE = re.compile(r"\bgroup\s*:\s*(\[[^\]]+\]|:[A-Za-z_][A-Za-z0-9_]*)")
_DEV_GROUP_NAMES = frozenset({"dev", "development", "test", "tests", "lint", "typing", "docs"})
_TOML_ARRAY_STR_RE = re.compile(r"""(['"])((?:\\.|(?!\1).)*)\1""")
_TOML_KEY_RE = re.compile(r"""^\s*(?:"([^"]+)"|'([^']+)'|([A-Za-z0-9_.\-]+))\s*=""")
_TOML_HEADER_RE = re.compile(r"^\s*(\[\[?)([^\]]+)(\]\]?)\s*(?:#.*)?$")
# Positional (non-anchored) pattern used with .match(content, idx) to avoid O(N^2) slicing.
_JSON_KEY_COLON_RE = re.compile(r'"((?:\\.|[^"\\])*)"\s*:')


def normalize_package_name(name: str, ecosystem: str = "unknown") -> str:
    """Normalize package names per ecosystem conventions without mutating display names."""
    cleaned = name.strip()
    eco = ecosystem.lower()
    if eco == "python":
        return re.sub(r"[-_.]+", "-", cleaned).lower()
    if eco == "rust":
        return re.sub(r"[-_]+", "-", cleaned).lower()
    if eco == "go":
        return cleaned
    return cleaned.lower()


@dataclass(frozen=True)
class DeclaredDependency:
    """Single declared dependency extracted statically from a manifest file.

    Preserves the original first four fields for backward compatibility with
    all existing callers inside ``intelligence/``.
    """

    name: str
    version: str | None
    manifest_file: str
    line_number: int | None = None
    ecosystem: str = "unknown"
    group: str = "production"  # production | development | optional | peer | build | unresolved
    extras: tuple[str, ...] = ()
    markers: str | None = None
    normalized_name: str = ""
    detection_method: str = "manifest_parse"
    raw_declaration: str = ""
    is_dynamic: bool = False

    def __post_init__(self) -> None:
        if not self.normalized_name:
            object.__setattr__(
                self, "normalized_name", normalize_package_name(self.name, self.ecosystem)
            )


@dataclass(frozen=True)
class ManifestParseWarning:
    """Non-fatal warning emitted when a manifest entry or file cannot be parsed reliably."""

    manifest_file: str
    line_number: int | None
    code: str
    message: str


@dataclass(frozen=True)
class ManifestParseResult:
    """Structured result containing declared dependencies, warnings, and coverage info."""

    dependencies: list[DeclaredDependency] = field(default_factory=list)
    warnings: list[ManifestParseWarning] = field(default_factory=list)
    manifests_parsed: list[str] = field(default_factory=list)
    manifests_skipped: list[str] = field(default_factory=list)


def _is_requirements_file(relative_path: str) -> bool:
    lower = relative_path.lower().replace("\\", "/")
    filename = lower.rsplit("/", 1)[-1]
    if _REQUIREMENTS_FILENAME_RE.match(filename):
        return True
    parts = lower.split("/")
    return len(parts) >= 2 and parts[-2] == "requirements" and filename.endswith(".txt")


def _infer_requirements_group(relative_path: str) -> str:
    lower = relative_path.lower().rsplit("/", 1)[-1]
    if any(token in lower for token in ("dev", "test", "lint", "typing", "doc")):
        return "development"
    if any(token in lower for token in ("optional", "extra")):
        return "optional"
    return "production"


def _strip_inline_hash_comment(line: str) -> str:
    """Strip ``#`` comments outside quotes while preserving URL ``#egg=...`` fragments."""
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def _split_marker(spec: str) -> tuple[str, str | None]:
    """Split a PEP 508 requirement string into ``(requirement, marker)`` outside quotes."""
    in_single = False
    in_double = False
    for idx, ch in enumerate(spec):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == ";" and not in_single and not in_double:
            marker = spec[idx + 1 :].strip() or None
            return spec[:idx].strip(), marker
    return spec.strip(), None


def _is_valid_pep508_specifier(spec: str) -> bool:
    cleaned = spec.strip()
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = cleaned[1:-1].strip()
    if not cleaned:
        return True
    if cleaned.startswith("@"):
        return len(cleaned[1:].strip()) > 0
    clauses = [c.strip() for c in cleaned.split(",")]
    return all(_PEP508_SPEC_CLAUSE_RE.match(clause) for clause in clauses)


# Matches URL userinfo (both user:password@ and token-only@).
_URL_CRED_RE = re.compile(r"([A-Za-z][A-Za-z0-9+.\-]*://)([^/\s@]+)(@)")


def _redact_url_userinfo(match: re.Match[str]) -> str:
    scheme, userinfo, at = match.group(1), match.group(2), match.group(3)
    # Preserve conventional non-secret SSH username "git@".
    if scheme.lower().endswith("ssh://") and userinfo == "git":
        return match.group(0)
    return f"{scheme}[REDACTED]{at}"


def _safe_text(text: str, max_len: int = 200) -> str:
    scrubbed_urls = _URL_CRED_RE.sub(_redact_url_userinfo, text.strip())
    return redact_secrets(scrubbed_urls)[:max_len]


def _extract_egg_name(url: str) -> str | None:
    match = re.search(r"[#&]egg=([A-Za-z0-9._\-]+)", url)
    return match.group(1) if match else None


def _parse_pep508_requirement(
    raw: str,
    *,
    manifest_file: str,
    line_number: int | None,
    group: str,
    detection_method: str,
    warnings: list[ManifestParseWarning],
) -> DeclaredDependency | None:
    """Parse a single PEP 508 dependency declaration string."""
    req_part, markers = _split_marker(raw)
    if not req_part:
        warnings.append(
            ManifestParseWarning(
                manifest_file=manifest_file,
                line_number=line_number,
                code="malformed_requirement",
                message="Empty requirement declaration.",
            )
        )
        return None

    match = _PEP508_RE.match(req_part)
    if not match:
        warnings.append(
            ManifestParseWarning(
                manifest_file=manifest_file,
                line_number=line_number,
                code="malformed_requirement",
                message="Unable to parse Python requirement syntax.",
            )
        )
        return None

    name = match.group(1)
    if not _PEP508_NAME_RE.match(name):
        warnings.append(
            ManifestParseWarning(
                manifest_file=manifest_file,
                line_number=line_number,
                code="malformed_requirement",
                message="Invalid Python package name in requirement.",
            )
        )
        return None

    raw_extras = match.group(2)
    extras: tuple[str, ...] = ()
    if raw_extras:
        extras_list = [item.strip() for item in raw_extras.split(",") if item.strip()]
        if not all(_PEP508_NAME_RE.match(item) for item in extras_list):
            warnings.append(
                ManifestParseWarning(
                    manifest_file=manifest_file,
                    line_number=line_number,
                    code="malformed_requirement",
                    message="Invalid extra identifier in requirement.",
                )
            )
            return None
        extras = tuple(extras_list)

    raw_spec = (match.group(3) or "").strip()
    if raw_spec and not _is_valid_pep508_specifier(raw_spec):
        warnings.append(
            ManifestParseWarning(
                manifest_file=manifest_file,
                line_number=line_number,
                code="malformed_requirement",
                message="Invalid version specifier syntax in requirement.",
            )
        )
        return None

    is_dynamic = raw_spec.startswith("@")
    version_out: str | None = _safe_text(raw_spec) if raw_spec else None

    return DeclaredDependency(
        name=name,
        version=version_out,
        manifest_file=manifest_file,
        line_number=line_number,
        ecosystem="python",
        group=group,
        extras=extras,
        markers=_safe_text(markers) if markers else None,
        detection_method=detection_method,
        raw_declaration=_safe_text(raw),
        is_dynamic=is_dynamic,
    )


def _logical_lines_with_continuations(content: str) -> list[tuple[int, str]]:
    """Collapse trailing-backslash continuations while retaining starting 1-based line numbers."""
    logical: list[tuple[int, str]] = []
    buffer: list[str] = []
    start_line: int | None = None

    for idx, line in enumerate(content.splitlines(), start=1):
        stripped_comment = _strip_inline_hash_comment(line)
        if start_line is None:
            start_line = idx
        if stripped_comment.endswith("\\"):
            buffer.append(stripped_comment[:-1].strip())
            continue
        buffer.append(stripped_comment.strip())
        logical.append((start_line, " ".join(part for part in buffer if part).strip()))
        buffer = []
        start_line = None

    if buffer and start_line is not None:
        logical.append((start_line, " ".join(part for part in buffer if part).strip()))
    return logical


def _parse_requirements_txt(
    f: ScannedFile, warnings: list[ManifestParseWarning]
) -> list[DeclaredDependency]:
    result: list[DeclaredDependency] = []
    group = _infer_requirements_group(f.relative_path)

    for start_line, line in _logical_lines_with_continuations(f.content):
        if not line:
            continue
        # Remove inline --hash=... fragments before parsing requirement syntax.
        line = re.sub(r"\s+--hash=\S+", "", line).strip()
        if not line:
            continue

        if line.startswith("-e ") or line.startswith("--editable "):
            target = line.split(None, 1)[1].strip()
            egg_name = _extract_egg_name(target)
            if egg_name:
                result.append(
                    DeclaredDependency(
                        name=egg_name,
                        version=_safe_text(f"@ {target}"),
                        manifest_file=f.relative_path,
                        line_number=start_line,
                        ecosystem="python",
                        group=group,
                        detection_method="requirements_editable",
                        raw_declaration=_safe_text(line),
                        is_dynamic=True,
                    )
                )
            else:
                warnings.append(
                    ManifestParseWarning(
                        manifest_file=f.relative_path,
                        line_number=start_line,
                        code="dynamic_declaration",
                        message="Skipped unresolved editable requirement entry.",
                    )
                )
            continue

        if line.startswith("-"):
            # Skip pip options (-r, -c, -i, --index-url, --extra-index-url, etc.) safely.
            continue

        if line.startswith(("git+", "hg+", "svn+", "bzr+", "http://", "https://")):
            egg_name = _extract_egg_name(line)
            if egg_name:
                result.append(
                    DeclaredDependency(
                        name=egg_name,
                        version=_safe_text(f"@ {line}"),
                        manifest_file=f.relative_path,
                        line_number=start_line,
                        ecosystem="python",
                        group=group,
                        detection_method="requirements_vcs",
                        raw_declaration=_safe_text(line),
                        is_dynamic=True,
                    )
                )
            else:
                warnings.append(
                    ManifestParseWarning(
                        manifest_file=f.relative_path,
                        line_number=start_line,
                        code="dynamic_declaration",
                        message="Skipped direct VCS/URL requirement without package name.",
                    )
                )
            continue

        dep = _parse_pep508_requirement(
            line,
            manifest_file=f.relative_path,
            line_number=start_line,
            group=group,
            detection_method="requirements_txt",
            warnings=warnings,
        )
        if dep is not None:
            result.append(dep)
    return result


def _strip_toml_comment(line: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "'" and not in_double:
            in_single = not in_single
        elif ch == "#" and not in_single and not in_double:
            return line[:idx]
    return line


def _extract_toml_key_path(raw_key: str) -> tuple[str, ...]:
    """Split a dotted TOML key/header path respecting single and double quotes."""
    parts: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    escaped = False

    for ch in raw_key:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            continue
        if ch == "." and not in_single and not in_double:
            token = "".join(buf).strip()
            if token:
                parts.append(token)
            buf = []
            continue
        buf.append(ch)

    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return tuple(parts)


def _bracket_delta(text: str) -> int:
    """Compute net ``[`` / ``]`` bracket depth change outside strings."""
    depth = 0
    in_single = False
    in_double = False
    escaped = False
    for ch in text:
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "'" and not in_double:
            in_single = not in_single
        elif not in_single and not in_double:
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
    return depth


def _build_toml_line_index(
    content: str,
) -> tuple[dict[tuple[str, ...], int], dict[tuple[tuple[str, ...], str], int]]:
    """Index TOML key paths and array string items to exact 1-based line numbers.

    Returns ``(key_lines, array_item_lines)`` where ``key_lines`` maps full
    section+key tuples to line numbers and ``array_item_lines`` maps
    ``(section+key tuple, string item)`` to line numbers.
    """
    key_lines: dict[tuple[str, ...], int] = {}
    array_item_lines: dict[tuple[tuple[str, ...], str], int] = {}
    current_section: tuple[str, ...] = ()
    active_array_key: tuple[str, ...] | None = None
    array_depth = 0
    multiline_quote: str | None = None

    for idx, raw_line in enumerate(content.splitlines(), start=1):
        if multiline_quote is not None:
            if multiline_quote in raw_line:
                multiline_quote = None
            continue

        code = _strip_toml_comment(raw_line)
        stripped = code.strip()
        if not stripped:
            continue

        if active_array_key is not None:
            for str_match in _TOML_ARRAY_STR_RE.finditer(code):
                item_val = str_match.group(2)
                array_item_lines.setdefault((active_array_key, item_val), idx)
            array_depth += _bracket_delta(code)
            if array_depth <= 0:
                active_array_key = None
                array_depth = 0
            continue

        header_match = _TOML_HEADER_RE.match(stripped)
        if header_match:
            current_section = _extract_toml_key_path(header_match.group(2))
            continue

        key_match = _TOML_KEY_RE.match(code)
        if key_match:
            raw_key = key_match.group(1) or key_match.group(2) or key_match.group(3) or ""
            key_path = current_section + _extract_toml_key_path(raw_key)
            key_lines.setdefault(key_path, idx)

            rhs = code[key_match.end() :].strip()
            if rhs.startswith('"""') and rhs.count('"""') < 2:
                multiline_quote = '"""'
                continue
            if rhs.startswith("'''") and rhs.count("'''") < 2:
                multiline_quote = "'''"
                continue
            if rhs.startswith("["):
                for str_match in _TOML_ARRAY_STR_RE.finditer(rhs):
                    item_val = str_match.group(2)
                    array_item_lines.setdefault((key_path, item_val), idx)
                delta = _bracket_delta(rhs)
                if delta > 0:
                    active_array_key = key_path
                    array_depth = delta

    return key_lines, array_item_lines


def _extract_toml_error_line(exc: tomllib.TOMLDecodeError) -> int | None:
    match = _TOML_LINE_NO_RE.search(str(exc))
    return int(match.group(1)) if match else None


def _parse_poetry_entry(
    pkg_name: str,
    spec: Any,
    *,
    manifest_file: str,
    line_number: int | None,
    default_group: str,
    detection_method: str,
    warnings: list[ManifestParseWarning],
) -> list[DeclaredDependency]:
    if pkg_name.lower() == "python":
        return []

    if isinstance(spec, list):
        deps: list[DeclaredDependency] = []
        for elem in spec:
            deps.extend(
                _parse_poetry_entry(
                    pkg_name,
                    elem,
                    manifest_file=manifest_file,
                    line_number=line_number,
                    default_group=default_group,
                    detection_method=detection_method,
                    warnings=warnings,
                )
            )
        return deps

    if isinstance(spec, str):
        return [
            DeclaredDependency(
                name=pkg_name,
                version=_safe_text(spec),
                manifest_file=manifest_file,
                line_number=line_number,
                ecosystem="python",
                group=default_group,
                detection_method=detection_method,
                raw_declaration=_safe_text(f"{pkg_name} = {spec}"),
            )
        ]

    if isinstance(spec, dict):
        group = "optional" if spec.get("optional") is True else default_group
        raw_extras = spec.get("extras")
        extras = (
            tuple(str(x) for x in raw_extras if isinstance(x, str))
            if isinstance(raw_extras, list)
            else ()
        )
        markers = str(spec["markers"]) if isinstance(spec.get("markers"), str) else None
        version: str | None = None
        is_dynamic = False
        if isinstance(spec.get("version"), str):
            version = _safe_text(spec["version"])
        elif any(k in spec for k in ("git", "path", "url")):
            source_key = next(k for k in ("git", "path", "url") if k in spec)
            ref = spec.get("tag") or spec.get("rev") or spec.get("branch")
            version = _safe_text(
                f"{source_key}:{spec[source_key]}" + (f"@{ref}" if ref else "")
            )
            is_dynamic = not bool(spec.get("tag") or spec.get("rev"))
        return [
            DeclaredDependency(
                name=pkg_name,
                version=version,
                manifest_file=manifest_file,
                line_number=line_number,
                ecosystem="python",
                group=group,
                extras=extras,
                markers=_safe_text(markers) if markers else None,
                detection_method=detection_method,
                raw_declaration=_safe_text(f"{pkg_name} = {spec}"),
                is_dynamic=is_dynamic,
            )
        ]

    warnings.append(
        ManifestParseWarning(
            manifest_file=manifest_file,
            line_number=line_number,
            code="unsupported_syntax",
            message=f"Unsupported Poetry dependency value type for '{pkg_name}'.",
        )
    )
    return []


def _parse_pyproject_toml(
    f: ScannedFile, warnings: list[ManifestParseWarning]
) -> list[DeclaredDependency]:
    try:
        data = tomllib.loads(f.content)
    except tomllib.TOMLDecodeError as exc:
        warnings.append(
            ManifestParseWarning(
                manifest_file=f.relative_path,
                line_number=_extract_toml_error_line(exc),
                code="malformed_manifest",
                message="Invalid TOML syntax in pyproject.toml.",
            )
        )
        return []

    key_lines, array_item_lines = _build_toml_line_index(f.content)
    result: list[DeclaredDependency] = []

    project_block = data.get("project")
    if isinstance(project_block, dict):
        prod_deps = project_block.get("dependencies")
        if isinstance(prod_deps, list):
            for item in prod_deps:
                if not isinstance(item, str):
                    continue
                line_no = array_item_lines.get((("project", "dependencies"), item))
                dep = _parse_pep508_requirement(
                    item,
                    manifest_file=f.relative_path,
                    line_number=line_no,
                    group="production",
                    detection_method="pyproject_pep621",
                    warnings=warnings,
                )
                if dep is not None:
                    result.append(dep)

        optional_block = project_block.get("optional-dependencies")
        if isinstance(optional_block, dict):
            for extra_group, items in optional_block.items():
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, str):
                        continue
                    line_no = array_item_lines.get(
                        (("project", "optional-dependencies", str(extra_group)), item)
                    )
                    dep = _parse_pep508_requirement(
                        item,
                        manifest_file=f.relative_path,
                        line_number=line_no,
                        group="optional",
                        detection_method=f"pyproject_optional:{extra_group}",
                        warnings=warnings,
                    )
                    if dep is not None:
                        result.append(dep)

    build_block = data.get("build-system")
    if isinstance(build_block, dict):
        build_reqs = build_block.get("requires")
        if isinstance(build_reqs, list):
            for item in build_reqs:
                if not isinstance(item, str):
                    continue
                line_no = array_item_lines.get((("build-system", "requires"), item))
                dep = _parse_pep508_requirement(
                    item,
                    manifest_file=f.relative_path,
                    line_number=line_no,
                    group="build",
                    detection_method="pyproject_build_system",
                    warnings=warnings,
                )
                if dep is not None:
                    result.append(dep)

    tool_block = data.get("tool")
    poetry_block = tool_block.get("poetry") if isinstance(tool_block, dict) else None
    if isinstance(poetry_block, dict):
        poetry_deps = poetry_block.get("dependencies")
        if isinstance(poetry_deps, dict):
            for pkg, spec in poetry_deps.items():
                line_no = key_lines.get(("tool", "poetry", "dependencies", str(pkg)))
                result.extend(
                    _parse_poetry_entry(
                        str(pkg),
                        spec,
                        manifest_file=f.relative_path,
                        line_number=line_no,
                        default_group="production",
                        detection_method="poetry_dependencies",
                        warnings=warnings,
                    )
                )

        poetry_dev = poetry_block.get("dev-dependencies")
        if isinstance(poetry_dev, dict):
            for pkg, spec in poetry_dev.items():
                line_no = key_lines.get(("tool", "poetry", "dev-dependencies", str(pkg)))
                result.extend(
                    _parse_poetry_entry(
                        str(pkg),
                        spec,
                        manifest_file=f.relative_path,
                        line_number=line_no,
                        default_group="development",
                        detection_method="poetry_dev_dependencies",
                        warnings=warnings,
                    )
                )

        poetry_groups = poetry_block.get("group")
        if isinstance(poetry_groups, dict):
            for group_name, group_cfg in poetry_groups.items():
                if not isinstance(group_cfg, dict):
                    continue
                group_deps = group_cfg.get("dependencies")
                if not isinstance(group_deps, dict):
                    continue
                mapped_group = (
                    "development"
                    if str(group_name).lower() in _DEV_GROUP_NAMES
                    else "optional"
                )
                for pkg, spec in group_deps.items():
                    line_no = key_lines.get(
                        ("tool", "poetry", "group", str(group_name), "dependencies", str(pkg))
                    )
                    result.extend(
                        _parse_poetry_entry(
                            str(pkg),
                            spec,
                            manifest_file=f.relative_path,
                            line_number=line_no,
                            default_group=mapped_group,
                            detection_method=f"poetry_group:{group_name}",
                            warnings=warnings,
                        )
                    )

    return result


def _parse_pipfile(
    f: ScannedFile, warnings: list[ManifestParseWarning]
) -> list[DeclaredDependency]:
    try:
        data = tomllib.loads(f.content)
    except tomllib.TOMLDecodeError as exc:
        warnings.append(
            ManifestParseWarning(
                manifest_file=f.relative_path,
                line_number=_extract_toml_error_line(exc),
                code="malformed_manifest",
                message="Invalid TOML syntax in Pipfile.",
            )
        )
        return []

    key_lines, _ = _build_toml_line_index(f.content)
    result: list[DeclaredDependency] = []
    for section, default_group in (("packages", "production"), ("dev-packages", "development")):
        block = data.get(section)
        if not isinstance(block, dict):
            continue
        for pkg, spec in block.items():
            line_no = key_lines.get((section, str(pkg)))
            result.extend(
                _parse_poetry_entry(
                    str(pkg),
                    spec,
                    manifest_file=f.relative_path,
                    line_number=line_no,
                    default_group=default_group,
                    detection_method=f"pipfile:{section}",
                    warnings=warnings,
                )
            )
    return result


def _find_json_section_key_lines(
    content: str, section_names: Collection[str]
) -> dict[tuple[str, str], int]:
    """Scan JSON text and map ``(top_level_section, child_key)`` to 1-based line numbers."""
    targets = set(section_names)
    found: dict[tuple[str, str], int] = {}
    length = len(content)
    idx = 0
    line = 1
    depth = 0
    current_section: str | None = None

    while idx < length:
        ch = content[idx]
        if ch == "\n":
            line += 1
            idx += 1
            continue
        if ch == "{":
            depth += 1
            idx += 1
            continue
        if ch == "}":
            if depth == 2:
                current_section = None
            depth = max(0, depth - 1)
            idx += 1
            continue
        if ch == '"':
            key_line = line
            match = _JSON_KEY_COLON_RE.match(content, idx)
            if match:
                raw_key = match.group(1)
                try:
                    decoded_key = str(json.loads(f'"{raw_key}"'))
                except json.JSONDecodeError:
                    decoded_key = raw_key
                if depth == 1:
                    current_section = decoded_key if decoded_key in targets else None
                elif depth == 2 and current_section is not None:
                    found.setdefault((current_section, decoded_key), key_line)
                end_pos = match.end()
                line += content.count("\n", idx, end_pos)
                idx = end_pos
                continue
            # Skip non-key string literal safely, tracking newlines and escapes.
            idx += 1
            while idx < length:
                c = content[idx]
                if c == "\\":
                    idx += 2
                    continue
                if c == "\n":
                    line += 1
                if c == '"':
                    idx += 1
                    break
                idx += 1
            continue
        idx += 1

    return found


def _parse_package_json(
    f: ScannedFile, warnings: list[ManifestParseWarning]
) -> list[DeclaredDependency]:
    try:
        data = json.loads(f.content)
    except json.JSONDecodeError as exc:
        warnings.append(
            ManifestParseWarning(
                manifest_file=f.relative_path,
                line_number=exc.lineno,
                code="malformed_manifest",
                message="Invalid JSON syntax in package.json.",
            )
        )
        return []
    if not isinstance(data, dict):
        warnings.append(
            ManifestParseWarning(
                manifest_file=f.relative_path,
                line_number=1,
                code="malformed_manifest",
                message="package.json root must be a JSON object.",
            )
        )
        return []

    section_map = {
        "dependencies": "production",
        "devDependencies": "development",
        "optionalDependencies": "optional",
        "peerDependencies": "peer",
    }
    key_lines = _find_json_section_key_lines(f.content, section_map.keys())
    result: list[DeclaredDependency] = []

    for section, group in section_map.items():
        block = data.get(section)
        if not isinstance(block, dict):
            continue
        for pkg, ver in block.items():
            pkg_name = str(pkg)
            line_no = key_lines.get((section, pkg_name))
            if not isinstance(ver, str):
                warnings.append(
                    ManifestParseWarning(
                        manifest_file=f.relative_path,
                        line_number=line_no,
                        code="unsupported_syntax",
                        message=f"Non-string version specification for '{pkg_name}' in {section}.",
                    )
                )
                continue
            ver_clean = _safe_text(ver)
            is_dynamic = ver.strip().startswith(
                ("workspace:", "file:", "link:", "git+", "http://", "https://", "catalog:")
            )
            result.append(
                DeclaredDependency(
                    name=pkg_name,
                    version=ver_clean,
                    manifest_file=f.relative_path,
                    line_number=line_no,
                    ecosystem="npm",
                    group=group,
                    detection_method=f"package_json:{section}",
                    raw_declaration=_safe_text(f'"{pkg_name}": "{ver}"'),
                    is_dynamic=is_dynamic,
                )
            )
    return result


def _parse_composer_json(
    f: ScannedFile, warnings: list[ManifestParseWarning]
) -> list[DeclaredDependency]:
    try:
        data = json.loads(f.content)
    except json.JSONDecodeError as exc:
        warnings.append(
            ManifestParseWarning(
                manifest_file=f.relative_path,
                line_number=exc.lineno,
                code="malformed_manifest",
                message="Invalid JSON syntax in composer.json.",
            )
        )
        return []
    if not isinstance(data, dict):
        warnings.append(
            ManifestParseWarning(
                manifest_file=f.relative_path,
                line_number=1,
                code="malformed_manifest",
                message="composer.json root must be a JSON object.",
            )
        )
        return []

    section_map = {
        "require": "production",
        "require-dev": "development",
        "suggest": "optional",
    }
    key_lines = _find_json_section_key_lines(f.content, section_map.keys())
    result: list[DeclaredDependency] = []

    for section, group in section_map.items():
        block = data.get(section)
        if not isinstance(block, dict):
            continue
        for pkg, ver in block.items():
            pkg_name = str(pkg)
            # Skip PHP platform runtime constraints (php, ext-*, lib-*).
            lower_pkg = pkg_name.lower()
            if lower_pkg == "php" or lower_pkg.startswith(("ext-", "lib-")):
                continue
            line_no = key_lines.get((section, pkg_name))
            version_val = _safe_text(str(ver)) if section != "suggest" and ver is not None else None
            result.append(
                DeclaredDependency(
                    name=pkg_name,
                    version=version_val,
                    manifest_file=f.relative_path,
                    line_number=line_no,
                    ecosystem="composer",
                    group=group,
                    detection_method=f"composer_json:{section}",
                    raw_declaration=_safe_text(f'"{pkg_name}": "{ver}"'),
                )
            )
    return result


def _xml_local_name(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _xml_child_text(elem: ET.Element, child_name: str) -> str | None:
    for child in elem:
        if _xml_local_name(child.tag) == child_name and child.text:
            return child.text.strip()
    return None


def _resolve_maven_version(
    version: str | None, properties: dict[str, str]
) -> tuple[str | None, bool]:
    if version is None:
        return None, False
    unresolved = False

    def _replace(match: re.Match[str]) -> str:
        nonlocal unresolved
        key = match.group(1).strip()
        if key in properties:
            return properties[key]
        unresolved = True
        return match.group(0)

    resolved = _XML_PLACEHOLDER_RE.sub(_replace, version)
    return resolved, unresolved


def _locate_maven_element_lines(
    content: str,
) -> tuple[list[int], list[int], list[int]]:
    """Collect structural 1-based line numbers for Maven XML elements via expat.

    Ignores XML comments, nested plugin dependencies, pluginManagement, and
    profile blocks so line numbers never shift due to raw regex mismatches.
    """
    direct_lines: list[int] = []
    managed_lines: list[int] = []
    plugin_lines: list[int] = []
    stack: list[str] = []

    parser = expat.ParserCreate(namespace_separator="}")
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)

    def _on_start(tag: str, _attrs: dict[str, str]) -> None:
        lname = _xml_local_name(tag)
        if lname == "dependency":
            if len(stack) == 2 and stack[1] == "dependencies":
                direct_lines.append(parser.CurrentLineNumber)
            elif (
                len(stack) == 3
                and stack[1] == "dependencyManagement"
                and stack[2] == "dependencies"
            ):
                managed_lines.append(parser.CurrentLineNumber)
        elif (
            lname == "plugin"
            and len(stack) == 3
            and stack[1] == "build"
            and stack[2] == "plugins"
        ):
            plugin_lines.append(parser.CurrentLineNumber)
        stack.append(lname)

    def _on_end(_tag: str) -> None:
        if stack:
            stack.pop()

    parser.StartElementHandler = _on_start
    parser.EndElementHandler = _on_end

    try:
        parser.Parse(content, True)
    except expat.ExpatError:
        return [], [], []

    return direct_lines, managed_lines, plugin_lines


def _parse_pom_xml(
    f: ScannedFile, warnings: list[ManifestParseWarning]
) -> list[DeclaredDependency]:
    if _XML_DTD_RE.search(f.content):
        warnings.append(
            ManifestParseWarning(
                manifest_file=f.relative_path,
                line_number=1,
                code="unsafe_xml_dtd",
                message="Skipped pom.xml containing DTD or ENTITY declaration.",
            )
        )
        return []

    try:
        root = ET.fromstring(f.content)  # noqa: S314
    except ET.ParseError as exc:
        line_no = exc.position[0] if getattr(exc, "position", None) else None
        warnings.append(
            ManifestParseWarning(
                manifest_file=f.relative_path,
                line_number=line_no,
                code="malformed_manifest",
                message="Invalid XML syntax in pom.xml.",
            )
        )
        return []

    properties: dict[str, str] = {}
    for child in root:
        if _xml_local_name(child.tag) == "properties":
            for prop in child:
                if prop.text:
                    properties[_xml_local_name(prop.tag)] = prop.text.strip()

    direct_elements: list[ET.Element] = []
    managed_elements: list[ET.Element] = []
    plugin_elements: list[ET.Element] = []

    for child in root:
        lname = _xml_local_name(child.tag)
        if lname == "dependencies":
            for dep in child:
                if _xml_local_name(dep.tag) == "dependency":
                    direct_elements.append(dep)
        elif lname == "dependencyManagement":
            for dm_child in child:
                if _xml_local_name(dm_child.tag) == "dependencies":
                    for dep in dm_child:
                        if _xml_local_name(dep.tag) == "dependency":
                            managed_elements.append(dep)
        elif lname == "build":
            for build_child in child:
                if _xml_local_name(build_child.tag) == "plugins":
                    for plugin in build_child:
                        if _xml_local_name(plugin.tag) == "plugin":
                            plugin_elements.append(plugin)

    direct_lines, managed_lines, plugin_lines = _locate_maven_element_lines(f.content)
    use_direct_lines = len(direct_lines) == len(direct_elements)
    use_managed_lines = len(managed_lines) == len(managed_elements)
    use_plugin_lines = len(plugin_lines) == len(plugin_elements)

    dep_entries: list[tuple[ET.Element, str, str, int | None]] = [
        (elem, "direct", "maven_dependency", direct_lines[idx] if use_direct_lines else None)
        for idx, elem in enumerate(direct_elements)
    ] + [
        (
            elem,
            "managed",
            "maven_dependency_management",
            managed_lines[idx] if use_managed_lines else None,
        )
        for idx, elem in enumerate(managed_elements)
    ]

    result: list[DeclaredDependency] = []
    for dep_elem, kind, method, line_no in dep_entries:
        group_id = _xml_child_text(dep_elem, "groupId")
        artifact_id = _xml_child_text(dep_elem, "artifactId")
        if not artifact_id:
            warnings.append(
                ManifestParseWarning(
                    manifest_file=f.relative_path,
                    line_number=line_no,
                    code="malformed_requirement",
                    message="Maven dependency missing artifactId.",
                )
            )
            continue
        raw_version = _xml_child_text(dep_elem, "version")
        version, unresolved = _resolve_maven_version(raw_version, properties)
        scope = (_xml_child_text(dep_elem, "scope") or "").lower()
        optional_flag = (_xml_child_text(dep_elem, "optional") or "").lower() == "true"

        if unresolved:
            group = "unresolved"
        elif kind == "managed":
            group = "build"
        elif scope == "test":
            group = "development"
        elif scope == "provided" or optional_flag:
            group = "optional"
        elif scope in {"system", "import"}:
            group = "build"
        else:
            group = "production"

        coord = f"{group_id}:{artifact_id}" if group_id else artifact_id
        result.append(
            DeclaredDependency(
                name=coord,
                version=_safe_text(version) if version else None,
                manifest_file=f.relative_path,
                line_number=line_no,
                ecosystem="maven",
                group=group,
                detection_method=method,
                raw_declaration=_safe_text(
                    f"{coord}:{version}" if version else coord
                ),
                is_dynamic=unresolved,
            )
        )

    for idx, plugin_elem in enumerate(plugin_elements):
        group_id = _xml_child_text(plugin_elem, "groupId") or "org.apache.maven.plugins"
        artifact_id = _xml_child_text(plugin_elem, "artifactId")
        if not artifact_id:
            continue
        raw_version = _xml_child_text(plugin_elem, "version")
        version, unresolved = _resolve_maven_version(raw_version, properties)
        coord = f"{group_id}:{artifact_id}"
        result.append(
            DeclaredDependency(
                name=coord,
                version=_safe_text(version) if version else None,
                manifest_file=f.relative_path,
                line_number=plugin_lines[idx] if use_plugin_lines else None,
                ecosystem="maven",
                group="unresolved" if unresolved else "build",
                detection_method="maven_plugin",
                raw_declaration=_safe_text(f"{coord}:{version}" if version else coord),
                is_dynamic=unresolved,
            )
        )

    return result


def _parse_gradle(
    f: ScannedFile, warnings: list[ManifestParseWarning]
) -> list[DeclaredDependency]:
    result: list[DeclaredDependency] = []
    in_block_comment = False

    for line_no, raw_line in enumerate(f.content.splitlines(), start=1):
        line = raw_line
        if in_block_comment:
            end_idx = line.find("*/")
            if end_idx == -1:
                continue
            line = line[end_idx + 2 :]
            in_block_comment = False
        while "/*" in line:
            start_idx = line.find("/*")
            end_idx = line.find("*/", start_idx + 2)
            if end_idx == -1:
                line = line[:start_idx]
                in_block_comment = True
                break
            line = line[:start_idx] + line[end_idx + 2 :]

        # Strip single-line // comments outside URLs/quotes crudely (safe for Gradle deps).
        if "//" in line and "http://" not in line and "https://" not in line:
            line = line.split("//", 1)[0]
        stripped = line.strip()
        if not stripped:
            continue

        if _GRADLE_PROJECT_DEP_RE.match(stripped):
            continue

        platform_match = _GRADLE_PLATFORM_DEP_RE.match(stripped)
        if platform_match:
            config = platform_match.group(1)
            if config.lower() not in _GRADLE_CONFIG_GROUPS:
                continue
            platform_kind = platform_match.group(2)
            coord_raw = platform_match.group(4)
            parts = coord_raw.split(":")
            if len(parts) < 2:
                continue
            name = f"{parts[0]}:{parts[1]}"
            version = parts[2] if len(parts) >= 3 and parts[2] else None
            is_dynamic = "$" in coord_raw
            if is_dynamic:
                warnings.append(
                    ManifestParseWarning(
                        manifest_file=f.relative_path,
                        line_number=line_no,
                        code="dynamic_declaration",
                        message=f"Gradle {platform_kind}() dependency uses variable interpolation.",
                    )
                )
            result.append(
                DeclaredDependency(
                    name=name,
                    version=_safe_text(version) if version else None,
                    manifest_file=f.relative_path,
                    line_number=line_no,
                    ecosystem="gradle",
                    group="unresolved" if is_dynamic else _GRADLE_CONFIG_GROUPS[config.lower()],
                    detection_method=f"gradle_{platform_kind}:{config}",
                    raw_declaration=_safe_text(stripped),
                    is_dynamic=is_dynamic,
                )
            )
            continue

        platform_dyn_match = _GRADLE_PLATFORM_DYNAMIC_RE.match(stripped)
        if platform_dyn_match:
            config = platform_dyn_match.group(1)
            if config.lower() not in _GRADLE_CONFIG_GROUPS:
                continue
            platform_kind = platform_dyn_match.group(2)
            expr = platform_dyn_match.group(3).strip()
            warnings.append(
                ManifestParseWarning(
                    manifest_file=f.relative_path,
                    line_number=line_no,
                    code="dynamic_declaration",
                    message=f"Gradle {platform_kind}() reference cannot be resolved statically.",
                )
            )
            result.append(
                DeclaredDependency(
                    name=expr,
                    version=None,
                    manifest_file=f.relative_path,
                    line_number=line_no,
                    ecosystem="gradle",
                    group="unresolved",
                    detection_method=f"gradle_{platform_kind}:{config}",
                    raw_declaration=_safe_text(stripped),
                    is_dynamic=True,
                )
            )
            continue

        str_match = _GRADLE_STRING_DEP_RE.match(stripped)
        if str_match:
            config = str_match.group(1)
            if config.lower() not in _GRADLE_CONFIG_GROUPS:
                continue
            coord_raw = str_match.group(2)
            parts = coord_raw.split(":")
            if len(parts) < 2:
                continue
            name = f"{parts[0]}:{parts[1]}"
            version = parts[2] if len(parts) >= 3 and parts[2] else None
            is_dynamic = "$" in coord_raw
            group = "unresolved" if is_dynamic else _GRADLE_CONFIG_GROUPS[config.lower()]
            if is_dynamic:
                warnings.append(
                    ManifestParseWarning(
                        manifest_file=f.relative_path,
                        line_number=line_no,
                        code="dynamic_declaration",
                        message="Gradle dependency uses variable interpolation.",
                    )
                )
            result.append(
                DeclaredDependency(
                    name=name,
                    version=_safe_text(version) if version else None,
                    manifest_file=f.relative_path,
                    line_number=line_no,
                    ecosystem="gradle",
                    group=group,
                    detection_method=f"gradle:{config}",
                    raw_declaration=_safe_text(stripped),
                    is_dynamic=is_dynamic,
                )
            )
            continue

        map_match = _GRADLE_MAP_DEP_RE.match(stripped)
        if map_match:
            config = map_match.group(1)
            if config.lower() not in _GRADLE_CONFIG_GROUPS:
                continue
            attrs = dict(_GRADLE_MAP_KV_RE.findall(map_match.group(2)))
            group_id = attrs.get("group")
            artifact_id = attrs.get("name")
            if not group_id or not artifact_id:
                continue
            version = attrs.get("version")
            is_dynamic = (
                "$" in group_id
                or "$" in artifact_id
                or bool(version and "$" in version)
            )
            if is_dynamic:
                warnings.append(
                    ManifestParseWarning(
                        manifest_file=f.relative_path,
                        line_number=line_no,
                        code="dynamic_declaration",
                        message="Gradle map dependency uses variable interpolation.",
                    )
                )
            result.append(
                DeclaredDependency(
                    name=f"{group_id}:{artifact_id}",
                    version=_safe_text(version) if version else None,
                    manifest_file=f.relative_path,
                    line_number=line_no,
                    ecosystem="gradle",
                    group="unresolved" if is_dynamic else _GRADLE_CONFIG_GROUPS[config.lower()],
                    detection_method=f"gradle_map:{config}",
                    raw_declaration=_safe_text(stripped),
                    is_dynamic=is_dynamic,
                )
            )
            continue

        libs_match = _GRADLE_LIBS_DEP_RE.match(stripped)
        if libs_match:
            config = libs_match.group(1)
            if config.lower() not in _GRADLE_CONFIG_GROUPS:
                continue
            alias = libs_match.group(2)
            warnings.append(
                ManifestParseWarning(
                    manifest_file=f.relative_path,
                    line_number=line_no,
                    code="dynamic_declaration",
                    message="Gradle version-catalog reference cannot be resolved without catalog file.",
                )
            )
            result.append(
                DeclaredDependency(
                    name=alias,
                    version=None,
                    manifest_file=f.relative_path,
                    line_number=line_no,
                    ecosystem="gradle",
                    group="unresolved",
                    detection_method=f"gradle_catalog:{config}",
                    raw_declaration=_safe_text(stripped),
                    is_dynamic=True,
                )
            )

    return result


def _parse_go_mod(
    f: ScannedFile, warnings: list[ManifestParseWarning]
) -> list[DeclaredDependency]:
    result: list[DeclaredDependency] = []
    in_require_block = False

    for line_no, raw_line in enumerate(f.content.splitlines(), start=1):
        comment = ""
        code = raw_line
        if "//" in raw_line:
            code, comment = raw_line.split("//", 1)
        stripped = code.strip()
        if not stripped:
            continue

        if in_require_block:
            if stripped == ")":
                in_require_block = False
                continue
            entry_text = stripped
        elif stripped.startswith("require ("):
            in_require_block = True
            remainder = stripped[len("require (") :].strip()
            if not remainder:
                continue
            if remainder.endswith(")"):
                in_require_block = False
                remainder = remainder[:-1].strip()
            if not remainder:
                continue
            entry_text = remainder
        elif stripped.startswith("require "):
            entry_text = stripped[len("require ") :].strip()
        else:
            continue

        match = _GOMOD_REQUIRE_LINE_RE.match(entry_text)
        if not match:
            warnings.append(
                ManifestParseWarning(
                    manifest_file=f.relative_path,
                    line_number=line_no,
                    code="malformed_requirement",
                    message="Unable to parse go.mod require entry.",
                )
            )
            continue

        mod_path = match.group(1)
        version = match.group(2)
        is_indirect = "indirect" in comment.lower()
        result.append(
            DeclaredDependency(
                name=mod_path,
                version=_safe_text(version),
                manifest_file=f.relative_path,
                line_number=line_no,
                ecosystem="go",
                group="production",
                detection_method="go_mod_indirect" if is_indirect else "go_mod_direct",
                raw_declaration=_safe_text(raw_line),
            )
        )

    return result


def _parse_cargo_entry(
    pkg_name: str,
    spec: Any,
    *,
    manifest_file: str,
    line_number: int | None,
    default_group: str,
    detection_method: str,
    warnings: list[ManifestParseWarning],
) -> DeclaredDependency | None:
    if isinstance(spec, str):
        return DeclaredDependency(
            name=pkg_name,
            version=_safe_text(spec),
            manifest_file=manifest_file,
            line_number=line_number,
            ecosystem="rust",
            group=default_group,
            detection_method=detection_method,
            raw_declaration=_safe_text(f'{pkg_name} = "{spec}"'),
        )
    if isinstance(spec, dict):
        group = "optional" if spec.get("optional") is True else default_group
        raw_features = spec.get("features")
        extras = (
            tuple(str(x) for x in raw_features if isinstance(x, str))
            if isinstance(raw_features, list)
            else ()
        )
        is_dynamic = False
        version: str | None = None
        if isinstance(spec.get("version"), str):
            version = _safe_text(spec["version"])
        elif spec.get("workspace") is True:
            version = "workspace"
            is_dynamic = True
        elif any(k in spec for k in ("git", "path")):
            source_key = "git" if "git" in spec else "path"
            ref = spec.get("tag") or spec.get("rev") or spec.get("branch")
            version = _safe_text(
                f"{source_key}:{spec[source_key]}" + (f"@{ref}" if ref else "")
            )
            is_dynamic = not bool(spec.get("tag") or spec.get("rev"))
        return DeclaredDependency(
            name=pkg_name,
            version=version,
            manifest_file=manifest_file,
            line_number=line_number,
            ecosystem="rust",
            group=group,
            extras=extras,
            detection_method=detection_method,
            raw_declaration=_safe_text(f"{pkg_name} = {spec}"),
            is_dynamic=is_dynamic,
        )

    warnings.append(
        ManifestParseWarning(
            manifest_file=manifest_file,
            line_number=line_number,
            code="unsupported_syntax",
            message=f"Unsupported Cargo.toml dependency entry for '{pkg_name}'.",
        )
    )
    return None


def _parse_cargo_toml(
    f: ScannedFile, warnings: list[ManifestParseWarning]
) -> list[DeclaredDependency]:
    try:
        data = tomllib.loads(f.content)
    except tomllib.TOMLDecodeError as exc:
        warnings.append(
            ManifestParseWarning(
                manifest_file=f.relative_path,
                line_number=_extract_toml_error_line(exc),
                code="malformed_manifest",
                message="Invalid TOML syntax in Cargo.toml.",
            )
        )
        return []

    key_lines, _ = _build_toml_line_index(f.content)
    result: list[DeclaredDependency] = []
    section_groups = (
        ("dependencies", "production"),
        ("dev-dependencies", "development"),
        ("build-dependencies", "build"),
    )

    for section, default_group in section_groups:
        block = data.get(section)
        if not isinstance(block, dict):
            continue
        for pkg, spec in block.items():
            line_no = key_lines.get((section, str(pkg)))
            dep = _parse_cargo_entry(
                str(pkg),
                spec,
                manifest_file=f.relative_path,
                line_number=line_no,
                default_group=default_group,
                detection_method=f"cargo_toml:{section}",
                warnings=warnings,
            )
            if dep is not None:
                result.append(dep)

    targets = data.get("target")
    if isinstance(targets, dict):
        for target_spec, target_cfg in targets.items():
            if not isinstance(target_cfg, dict):
                continue
            for section, default_group in section_groups:
                block = target_cfg.get(section)
                if not isinstance(block, dict):
                    continue
                for pkg, spec in block.items():
                    line_no = key_lines.get(("target", str(target_spec), section, str(pkg)))
                    dep = _parse_cargo_entry(
                        str(pkg),
                        spec,
                        manifest_file=f.relative_path,
                        line_number=line_no,
                        default_group=default_group,
                        detection_method=f"cargo_toml:target.{section}",
                        warnings=warnings,
                    )
                    if dep is not None:
                        result.append(dep)

    return result


def _map_gem_groups(raw_groups: str) -> str:
    tokens = {tok.strip().lstrip(":").lower() for tok in re.split(r"[,\s\[\]]+", raw_groups) if tok.strip()}
    if tokens & _DEV_GROUP_NAMES:
        return "development"
    if "optional" in tokens:
        return "optional"
    return "production"


def _parse_gemfile(
    f: ScannedFile, warnings: list[ManifestParseWarning]
) -> list[DeclaredDependency]:
    result: list[DeclaredDependency] = []
    group_stack: list[str] = []
    block_stack: list[str] = []

    for line_no, raw_line in enumerate(f.content.splitlines(), start=1):
        stripped = _strip_inline_hash_comment(raw_line).strip()
        if not stripped:
            continue

        group_match = _GEM_GROUP_START_RE.match(stripped)
        if group_match:
            group_stack.append(_map_gem_groups(group_match.group(1)))
            block_stack.append("group")
            continue
        if _GEM_BLOCK_KEYWORD_RE.match(stripped) or _GEM_TRAILING_DO_RE.search(stripped):
            block_stack.append("other")
            continue
        if stripped == "end" and block_stack:
            closed = block_stack.pop()
            if closed == "group" and group_stack:
                group_stack.pop()
            continue

        gem_match = _GEM_LINE_RE.match(stripped)
        if not gem_match:
            continue

        gem_name = gem_match.group(2)
        if "#{" in gem_name:
            warnings.append(
                ManifestParseWarning(
                    manifest_file=f.relative_path,
                    line_number=line_no,
                    code="dynamic_declaration",
                    message="Skipped dynamically interpolated gem declaration.",
                )
            )
            continue

        rest = (gem_match.group(3) or "").strip()
        # Extract version constraints before any keyword option (e.g. group:, git:, path:).
        version_parts: list[str] = []
        options_part = rest
        key_opt_match = re.search(r"\b[a-z_]+\s*:", rest)
        if key_opt_match:
            version_part = rest[: key_opt_match.start()]
            options_part = rest[key_opt_match.start() :]
        else:
            version_part = rest

        for vm in _GEM_VERSION_QUOTED_RE.finditer(version_part):
            version_parts.append(vm.group(2))

        group = group_stack[-1] if group_stack else "production"
        inline_group_match = _GEM_GROUP_OPT_RE.search(options_part)
        if inline_group_match:
            group = _map_gem_groups(inline_group_match.group(1))

        is_dynamic = bool(
            re.search(r"\b(?:git|github|path)\s*:", options_part) or "#{" in rest
        )
        version = ", ".join(version_parts) if version_parts else None
        result.append(
            DeclaredDependency(
                name=gem_name,
                version=_safe_text(version) if version else None,
                manifest_file=f.relative_path,
                line_number=line_no,
                ecosystem="rubygems",
                group=group,
                detection_method="gemfile",
                raw_declaration=_safe_text(stripped),
                is_dynamic=is_dynamic,
            )
        )

    return result


def parse_manifests(files: list[ScannedFile]) -> ManifestParseResult:
    """Parse supported dependency manifests without executing any repository code."""
    deps: list[DeclaredDependency] = []
    warnings: list[ManifestParseWarning] = []
    parsed: list[str] = []
    skipped: list[str] = []

    for f in files:
        filename = f.relative_path.rsplit("/", 1)[-1]
        lower_name = filename.lower()
        before_count = len(warnings)
        found: list[DeclaredDependency] | None = None

        if lower_name == "package.json":
            found = _parse_package_json(f, warnings)
        elif _is_requirements_file(f.relative_path):
            found = _parse_requirements_txt(f, warnings)
        elif lower_name == "pyproject.toml":
            found = _parse_pyproject_toml(f, warnings)
        elif lower_name == "pipfile":
            found = _parse_pipfile(f, warnings)
        elif lower_name == "pom.xml":
            found = _parse_pom_xml(f, warnings)
        elif lower_name in {"build.gradle", "build.gradle.kts"}:
            found = _parse_gradle(f, warnings)
        elif lower_name == "go.mod":
            found = _parse_go_mod(f, warnings)
        elif lower_name == "cargo.toml":
            found = _parse_cargo_toml(f, warnings)
        elif lower_name == "composer.json":
            found = _parse_composer_json(f, warnings)
        elif lower_name == "gemfile":
            found = _parse_gemfile(f, warnings)

        if found is None:
            continue

        deps.extend(found)
        malformed = any(
            w.code in {"malformed_manifest", "unsafe_xml_dtd"} for w in warnings[before_count:]
        )
        if malformed:
            skipped.append(f.relative_path)
        else:
            parsed.append(f.relative_path)

    return ManifestParseResult(
        dependencies=deps,
        warnings=warnings,
        manifests_parsed=parsed,
        manifests_skipped=skipped,
    )


def parse_declared_dependencies(files: list[ScannedFile]) -> list[DeclaredDependency]:
    """Parse supported dependency manifests without executing setup/build code.

    Backward-compatible facade returning declared dependencies only. Use
    ``parse_manifests`` to also retrieve non-fatal parsing warnings.
    """
    return parse_manifests(files).dependencies


def to_dependency_matches(deps: list[DeclaredDependency]) -> list[TechnologyMatch]:
    """Convert manifest declarations to ``TechnologyMatch`` objects.

    Declared packages are never labeled ``SOURCE_CONFIRMED``; static declarations
    receive ``CONFIGURATION_CONFIRMED`` and unresolved dynamic declarations receive
    ``UNKNOWN``.
    """
    grouped: dict[tuple[str, str, str], list[DeclaredDependency]] = {}
    for dep in deps:
        key = (dep.ecosystem, dep.normalized_name, dep.manifest_file)
        grouped.setdefault(key, []).append(dep)

    matches: list[TechnologyMatch] = []
    for entries in grouped.values():
        primary = entries[0]
        all_dynamic = all(item.is_dynamic or item.group == "unresolved" for item in entries)
        status = EvidenceStatus.UNKNOWN if all_dynamic else EvidenceStatus.CONFIGURATION_CONFIRMED

        evidence_items: list[EvidenceItem] = []
        seen_ev: set[tuple[int | None, str, str | None]] = set()
        for item in entries:
            ev_key = (item.line_number, item.group, item.version)
            if ev_key in seen_ev:
                continue
            seen_ev.add(ev_key)
            source_ref = (
                f"{item.manifest_file}:{item.line_number}"
                if item.line_number is not None
                else item.manifest_file
            )
            snippet_parts = [item.name]
            if item.extras:
                snippet_parts[0] = f"{item.name}[{','.join(item.extras)}]"
            if item.version:
                snippet_parts.append(item.version)
            if item.markers:
                snippet_parts.append(f"; {item.markers}")
            item_status = (
                EvidenceStatus.UNKNOWN
                if item.is_dynamic or item.group == "unresolved"
                else EvidenceStatus.CONFIGURATION_CONFIRMED
            )
            evidence_items.append(
                EvidenceItem(
                    source=source_ref,
                    file_path=item.manifest_file,
                    line_start=item.line_number,
                    line_end=item.line_number,
                    snippet=_safe_text(" ".join(snippet_parts)),
                    status=item_status,
                    confidence=0.6 if item.is_dynamic else 1.0,
                    collector="manifest_parser",
                    details={
                        "ecosystem": item.ecosystem,
                        "group": item.group,
                        "extras": list(item.extras),
                        "markers": item.markers,
                        "normalized_name": item.normalized_name,
                        "detection_method": item.detection_method,
                        "is_dynamic": item.is_dynamic,
                    },
                )
            )

        groups_label = ", ".join(sorted({item.group for item in entries}))
        notes = (
            f"Declared in manifest ({groups_label}); "
            "source import/usage is not verified by manifest parsing."
        )
        matches.append(
            TechnologyMatch(
                name=primary.name,
                category="dependency",
                version=primary.version,
                status=status,
                evidence=evidence_items,
                notes=notes,
            )
        )
    return matches
