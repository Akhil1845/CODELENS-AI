"""Static repository directory and source file scanner.

Preserves backward compatibility with ``ScannedFile`` and ``scan_repository_files``
while exposing ``scan_repository`` and ``RepositoryScanResult`` for structured
scan metadata, safety reporting, and extensible file classification.

Configuration boundary:
    This scanner depends only on the Python standard library and ``shared.*``.
    It defaults ``max_bytes`` to ``shared.constants.DEFAULT_MAX_INDEX_FILE_BYTES``
    rather than importing ``backend.app.core.config``. Callers requiring runtime
    environment overrides (such as ``MAX_INDEX_FILE_SIZE_KB``) should pass
    ``max_bytes=get_settings().max_index_file_bytes`` explicitly.

Security reminder for downstream consumers:
    Sensitive credential files (``.env``, keys, credential configs) are never
    read. Ordinary source files may still contain hardcoded secrets inside
    ``ScannedFile.content``; evidence collectors, loggers, and report builders
    must redact snippets (e.g., via ``shared.utilities.redact_secrets``) before
    persistence, display, or external transmission.
"""

from __future__ import annotations

import os
import re
import stat
from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from shared.constants import (
    DEFAULT_MAX_INDEX_FILE_BYTES,
    IGNORED_DIRECTORIES,
    SUPPORTED_CODE_EXTENSIONS,
    SUPPORTED_CONFIG_EXTENSIONS,
    SUPPORTED_DOC_EXTENSIONS,
)
from shared.exceptions import PathTraversalError
from shared.utilities import safe_resolve_path

# Extensible directory ignore list relative to the project root.
# Excludes unconditionally generated/tooling folders while removing "coverage"
# from blind name-based exclusion so source packages like security_qa/coverage/
# are scanned; generated coverage/ output is detected via artifact markers.
DEFAULT_IGNORED_DIRECTORIES: frozenset[str] = (IGNORED_DIRECTORIES - {"coverage"}) | frozenset(
    {
        ".idea",
        ".vscode",
        ".nuxt",
        "vendor",
    }
)

# Direct-child markers identifying generated coverage output directories.
_GENERATED_COVERAGE_MARKERS: frozenset[str] = frozenset(
    {
        "lcov.info",
        "clover.xml",
        "coverage.xml",
        "cobertura-coverage.xml",
        "coverage-final.json",
        "coverage-summary.json",
        "coverage.json",
        ".coverage",
        "status.json",
    }
)
_GENERATED_COVERAGE_DIRS: frozenset[str] = frozenset({"lcov-report", "html-report"})
_GENERATED_COVERAGE_HTML_ASSETS: frozenset[str] = frozenset(
    {
        "base.css",
        "prettify.js",
        "sorter.js",
        "block-navigation.js",
        "coverage_html.js",
        "style.css",
    }
)

# Extensible extension -> (language, category) catalog reusing shared constants.
_ADDITIONAL_CODE_EXTENSIONS: dict[str, tuple[str, str]] = {
    ".c": ("c", "code"),
    ".cpp": ("cpp", "code"),
    ".cc": ("cpp", "code"),
    ".cxx": ("cpp", "code"),
    ".h": ("c_header", "code"),
    ".hpp": ("cpp_header", "code"),
    ".cs": ("csharp", "code"),
    ".php": ("php", "code"),
    ".rb": ("ruby", "code"),
    ".kt": ("kotlin", "code"),
    ".kts": ("kotlin", "code"),
    ".swift": ("swift", "code"),
    ".html": ("html", "code"),
    ".htm": ("html", "code"),
    ".css": ("css", "code"),
    ".scss": ("scss", "code"),
    ".sass": ("sass", "code"),
    ".vue": ("vue", "code"),
    ".svelte": ("svelte", "code"),
    ".mjs": ("javascript", "code"),
    ".cjs": ("javascript", "code"),
    ".mts": ("typescript", "code"),
    ".cts": ("typescript", "code"),
    ".tf": ("terraform", "infrastructure"),
}

_ADDITIONAL_SCHEMA_EXTENSIONS: dict[str, tuple[str, str]] = {
    ".graphql": ("graphql", "schema"),
    ".gql": ("graphql", "schema"),
    ".proto": ("protobuf", "schema"),
    ".prisma": ("prisma", "schema"),
}

# Binary document formats (even when present in shared SUPPORTED_DOC_EXTENSIONS for
# RAG document loaders) must not be scanned as plain UTF-8 documentation.
_EXCLUDED_DOC_EXTENSIONS: frozenset[str] = frozenset({".pdf", ".docx"})


def _build_default_extension_classifications(
    doc_extensions: Mapping[str, str],
) -> dict[str, tuple[str, str]]:
    """Build default extension map while excluding binary document formats."""
    return {
        **{ext: (lang, "code") for ext, lang in SUPPORTED_CODE_EXTENSIONS.items()},
        **{ext: (lang, "config") for ext, lang in SUPPORTED_CONFIG_EXTENSIONS.items()},
        **{
            ext: (lang, "documentation")
            for ext, lang in doc_extensions.items()
            if ext.lower() not in _EXCLUDED_DOC_EXTENSIONS
        },
        **_ADDITIONAL_CODE_EXTENSIONS,
        **_ADDITIONAL_SCHEMA_EXTENSIONS,
    }


DEFAULT_EXTENSION_CLASSIFICATIONS: dict[str, tuple[str, str]] = (
    _build_default_extension_classifications(SUPPORTED_DOC_EXTENSIONS)
)

# Exact lowercase filename -> (language, category) for manifests, build, and infra files.
DEFAULT_SPECIAL_FILENAMES: dict[str, tuple[str, str]] = {
    # Dependency manifests
    "requirements.txt": ("requirements", "manifest"),
    "package.json": ("json", "manifest"),
    "pyproject.toml": ("toml", "manifest"),
    "pipfile": ("toml", "manifest"),
    "pom.xml": ("xml", "manifest"),
    "build.gradle": ("gradle", "manifest"),
    "build.gradle.kts": ("kotlin", "manifest"),
    "go.mod": ("go_mod", "manifest"),
    "cargo.toml": ("toml", "manifest"),
    "gemfile": ("ruby", "manifest"),
    "composer.json": ("json", "manifest"),
    # Infrastructure, container, CI/CD, and repo config
    "dockerfile": ("dockerfile", "infrastructure"),
    "containerfile": ("containerfile", "infrastructure"),
    "docker-compose.yml": ("yaml", "infrastructure"),
    "docker-compose.yaml": ("yaml", "infrastructure"),
    "compose.yml": ("yaml", "infrastructure"),
    "compose.yaml": ("yaml", "infrastructure"),
    "makefile": ("makefile", "infrastructure"),
    "jenkinsfile": ("jenkinsfile", "infrastructure"),
    "procfile": ("procfile", "infrastructure"),
    "alembic.ini": ("ini", "infrastructure"),
    "vercel.json": ("json", "infrastructure"),
    "render.yaml": ("yaml", "infrastructure"),
    "render.yml": ("yaml", "infrastructure"),
    ".gitlab-ci.yml": ("yaml", "infrastructure"),
    ".gitlab-ci.yaml": ("yaml", "infrastructure"),
    "azure-pipelines.yml": ("yaml", "infrastructure"),
    "azure-pipelines.yaml": ("yaml", "infrastructure"),
    "bitbucket-pipelines.yml": ("yaml", "infrastructure"),
    "bitbucket-pipelines.yaml": ("yaml", "infrastructure"),
    "netlify.toml": ("toml", "infrastructure"),
    "fly.toml": ("toml", "infrastructure"),
    "railway.json": ("json", "infrastructure"),
    "railway.toml": ("toml", "infrastructure"),
    "nginx.conf": ("nginx", "infrastructure"),
    "caddyfile": ("caddyfile", "infrastructure"),
    "serverless.yml": ("yaml", "infrastructure"),
    "serverless.yaml": ("yaml", "infrastructure"),
    "chart.yaml": ("yaml", "infrastructure"),
    "chart.yml": ("yaml", "infrastructure"),
    "pytest.ini": ("ini", "config"),
    "tox.ini": ("ini", "config"),
    "setup.cfg": ("ini", "config"),
    ".coveragerc": ("ini", "config"),
    ".gitignore": ("gitignore", "config"),
    ".dockerignore": ("dockerignore", "config"),
    # Project-local MCP configuration files
    ".mcp.json": ("json", "config"),
    "mcp.json": ("json", "config"),
    "mcp_config.json": ("json", "config"),
    "claude_desktop_config.json": ("json", "config"),
}

# Prefix rules for special filenames carrying suffixes (e.g., Dockerfile.backend).
DEFAULT_SPECIAL_FILE_PREFIXES: tuple[tuple[str, str, str], ...] = (
    ("dockerfile.", "dockerfile", "infrastructure"),
    ("containerfile.", "containerfile", "infrastructure"),
    ("makefile.", "makefile", "infrastructure"),
    ("jenkinsfile.", "jenkinsfile", "infrastructure"),
)

_REQUIREMENTS_TXT_RE = re.compile(r"^requirements[A-Za-z0-9_.\-]*\.txt$")
_COMPOSE_VARIANT_RE = re.compile(r"^(?:docker-)?compose[A-Za-z0-9_.\-]*\.ya?ml$")

# Conservative sensitive-file protection: never open or include contents of these files.
SENSITIVE_FILENAMES: frozenset[str] = frozenset(
    {
        ".env",
        ".envrc",
        "credentials",
        "aws_credentials",
        "credentials.json",
        "credentials.toml",
        "secret",
        "secrets",
        "secrets.json",
        "secrets.toml",
        "secrets.yaml",
        "secrets.yml",
        "service-account.json",
        "service_account.json",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        ".npmrc",
        ".pypirc",
        ".netrc",
        ".htpasswd",
        "kubeconfig",
        "terraform.tfvars",
        "terraform.tfvars.json",
    }
)

SENSITIVE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".pem",
        ".key",
        ".crt",
        ".cer",
        ".der",
        ".p12",
        ".pfx",
        ".jks",
        ".keystore",
        ".kdbx",
        ".ovpn",
        ".ppk",
        ".tfvars",
    }
)

_SENSITIVE_TEMPLATE_SUFFIXES: tuple[str, ...] = (".example", ".sample", ".template")
_SENSITIVE_DATA_NAME_RE = re.compile(
    r"(?:^|[._-])(?:client[-_]?secret|service[-_]?account|credentials?|secrets?)"
    r"(?:[._-].*)?\.(?:json|ya?ml|toml|xml|ini|conf|cfg|txt|properties)$"
)
_SENSITIVE_EXTENSIONLESS_RE = re.compile(
    r"^(?:id_(?:rsa|dsa|ecdsa|ed25519)(?:[_-][a-z0-9]+)*|aws[-_]?credentials|credentials?|secrets?)$"
)
_BINARY_SAMPLE_BYTES = 8192
_BINARY_CONTROL_RATIO_THRESHOLD = 0.30
_TEXT_CONTROL_BYTES = frozenset({7, 8, 9, 10, 12, 13, 27})


@dataclass(frozen=True)
class ScannedFile:
    """Text source, manifest, or configuration file safely collected from a workspace.

    Note: ``content`` holds raw UTF-8 text from ordinary (non-sensitive) files.
    Downstream evidence and reporting consumers must redact snippets (e.g., via
    ``shared.utilities.redact_secrets``) before persistence or external transmission.
    """

    relative_path: str
    absolute_path: Path
    extension: str
    language: str
    line_count: int
    content: str
    filename: str = ""
    size_bytes: int = 0
    category: str = "other"
    is_readable: bool = True
    is_special_file: bool = False
    scan_status: str = "scanned"

    def __post_init__(self) -> None:
        if not self.filename:
            object.__setattr__(self, "filename", self.relative_path.rsplit("/", 1)[-1])


@dataclass(frozen=True)
class SkippedFileRecord:
    """Metadata describing a file skipped or failed during repository scanning.

    Never stores file contents or secret values.
    """

    relative_path: str
    filename: str
    extension: str
    size_bytes: int | None
    category: str
    is_readable: bool
    is_special_file: bool
    status: str  # "skipped" | "error"
    reason: str
    detail: str = ""


@dataclass(frozen=True)
class RepositoryScanResult:
    """Structured repository-level output returned by ``scan_repository``."""

    root_dir: Path
    files: list[ScannedFile] = field(default_factory=list)
    skipped_files: list[SkippedFileRecord] = field(default_factory=list)
    ignored_directories: list[str] = field(default_factory=list)
    discovered_directories: list[str] = field(default_factory=list)
    total_discovered_files: int = 0
    extension_counts: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def scanned_file_count(self) -> int:
        return len(self.files)

    @property
    def skipped_file_count(self) -> int:
        return len(self.skipped_files)


def _is_generated_coverage_dir(dir_path: Path) -> bool:
    """Return True when a ``coverage/`` directory holds generated report artifacts.

    Directories containing ``__init__.py`` are always treated as Python source
    packages and are scanned rather than ignored.
    """
    try:
        names: set[str] = set()
        subdirs: set[str] = set()
        with os.scandir(dir_path) as entries:
            for entry in entries:
                lower = entry.name.lower()
                if lower == "__init__.py":
                    return False
                if entry.is_dir(follow_symlinks=False):
                    subdirs.add(lower)
                else:
                    names.add(lower)
    except OSError:
        return False

    if names & _GENERATED_COVERAGE_MARKERS:
        return True
    if subdirs & _GENERATED_COVERAGE_DIRS:
        return True
    return "index.html" in names and bool(names & _GENERATED_COVERAGE_HTML_ASSETS)


def _is_link_or_junction(path: Path) -> bool:
    """Return True if path is a symbolic link or Windows NTFS junction without following it."""
    try:
        if path.is_symlink():
            return True
    except OSError:
        return True
    is_junction = getattr(os.path, "isjunction", None)
    if callable(is_junction):
        try:
            if is_junction(path):
                return True
        except OSError:
            return True
    return False


def is_sensitive_filename(filename: str) -> bool:
    """Conservatively identify secret-bearing files whose contents must never be read."""
    lower = filename.lower()
    if lower in SENSITIVE_FILENAMES:
        return True
    if (lower.startswith(".env.") or lower.endswith(".env")) and not lower.endswith(
        _SENSITIVE_TEMPLATE_SUFFIXES
    ):
        return True
    if lower.endswith(".tfvars.json") or lower.endswith(".kubeconfig"):
        return True
    ext = Path(lower).suffix
    if ext in SENSITIVE_EXTENSIONS:
        return True
    if not ext and _SENSITIVE_EXTENSIONLESS_RE.match(lower):
        return True
    return bool(_SENSITIVE_DATA_NAME_RE.search(lower))


def classify_file(
    relative_path: str,
    *,
    extra_extensions: Mapping[str, tuple[str, str]] | None = None,
    extra_special_files: Mapping[str, tuple[str, str]] | None = None,
    special_prefixes: tuple[tuple[str, str, str], ...] = DEFAULT_SPECIAL_FILE_PREFIXES,
) -> tuple[str, str, bool] | None:
    """Classify a file as ``(language, category, is_special_file)`` or ``None`` if unsupported."""
    lower_rel = relative_path.lower()
    filename = lower_rel.rsplit("/", 1)[-1]
    ext = Path(filename).suffix

    if extra_special_files:
        for key, value in extra_special_files.items():
            if filename == key.lower():
                return value[0], value[1], True

    special_match = DEFAULT_SPECIAL_FILENAMES.get(filename)
    if special_match:
        return special_match[0], special_match[1], True

    if _REQUIREMENTS_TXT_RE.match(filename):
        return "requirements", "manifest", True

    if _COMPOSE_VARIANT_RE.match(filename):
        return "yaml", "infrastructure", True

    for prefix, language, category in special_prefixes:
        if filename.startswith(prefix):
            return language, category, True

    if lower_rel.startswith(".github/workflows/") and ext in {".yml", ".yaml"}:
        return "yaml", "infrastructure", True

    if lower_rel in {".circleci/config.yml", ".circleci/config.yaml"}:
        return "yaml", "infrastructure", True

    if extra_extensions:
        lower_extra = {k.lower(): v for k, v in extra_extensions.items()}
        if ext in lower_extra:
            return lower_extra[ext][0], lower_extra[ext][1], False

    ext_match = DEFAULT_EXTENSION_CLASSIFICATIONS.get(ext)
    if ext_match:
        return ext_match[0], ext_match[1], False

    return None


def _is_binary_bytes(sample: bytes) -> bool:
    """Detect binary data using NUL-byte presence and control-character density."""
    if not sample:
        return False
    if b"\x00" in sample:
        return True
    non_text = sum(1 for b in sample if b < 32 and b not in _TEXT_CONTROL_BYTES)
    return (non_text / len(sample)) > _BINARY_CONTROL_RATIO_THRESHOLD


def _read_text_safely(
    path: Path, max_bytes: int
) -> tuple[str | None, int | None, str | None, str]:
    """Read a regular file safely as UTF-8 up to ``max_bytes``.

    Returns ``(content, size_bytes, error_reason, error_detail)``.
    """
    try:
        st = os.lstat(path)
    except OSError as exc:
        return None, None, "stat_error", f"Unable to stat file ({type(exc).__name__})."

    if stat.S_ISLNK(st.st_mode):
        return None, None, "symlink", "Symbolic links are not followed."
    if not stat.S_ISREG(st.st_mode):
        return None, None, "non_regular_file", "Special non-regular filesystem entry skipped."

    size_bytes = int(st.st_size)
    if size_bytes > max_bytes:
        return (
            None,
            size_bytes,
            "oversized_file",
            f"File size ({size_bytes} bytes) exceeds limit ({max_bytes} bytes).",
        )

    try:
        with path.open("rb") as handle:
            raw = handle.read(max_bytes + 1)
    except OSError as exc:
        return None, size_bytes, "read_error", f"Unable to read file ({type(exc).__name__})."

    # Guard against file growth between lstat() and read().
    if len(raw) > max_bytes:
        return (
            None,
            len(raw),
            "oversized_file",
            f"File exceeded maximum allowed size ({max_bytes} bytes) during read.",
        )

    if _is_binary_bytes(raw[:_BINARY_SAMPLE_BYTES]):
        return None, len(raw), "binary_file", "Binary content detected."

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, len(raw), "decode_error", "File is not valid UTF-8 text."

    return text, len(raw), None, ""


def _should_ignore_dir(dir_name: str, ignored_names: frozenset[str]) -> bool:
    """Match a single relative directory segment against ignored directory names."""
    return dir_name in ignored_names or dir_name.lower() in ignored_names


def scan_repository(
    project_path: Path | str,
    *,
    max_bytes: int | None = None,
    ignored_dirs: Collection[str] | None = None,
    extra_extensions: Mapping[str, tuple[str, str]] | None = None,
    extra_special_files: Mapping[str, tuple[str, str]] | None = None,
) -> RepositoryScanResult:
    """Recursively scan a repository safely and return structured file and scan metadata.

    - Ignores directories relative to ``project_path`` (never based on ancestor paths).
    - Distinguishes generated ``coverage/`` report directories from source packages
      such as ``security_qa/coverage/`` when using default ignore rules.
    - Does not follow symlinks or Windows directory junctions.
    - Validates resolved paths remain inside ``project_path`` via ``safe_resolve_path``.
    - Never reads sensitive files (``.env``, keys, credential files), binary files, or
      files exceeding ``max_bytes`` (defaults to ``DEFAULT_MAX_INDEX_FILE_BYTES``; callers
      wanting backend env overrides may pass ``max_bytes=get_settings().max_index_file_bytes``).
    - Continues scanning when individual files or subdirectories cannot be accessed.
    """
    resolved_max_bytes = DEFAULT_MAX_INDEX_FILE_BYTES if max_bytes is None else int(max_bytes)
    if resolved_max_bytes < 0:
        raise ValueError("max_bytes must be non-negative.")

    try:
        root = Path(project_path).resolve()
    except (OSError, RuntimeError) as exc:
        raw_root = Path(project_path)
        return RepositoryScanResult(
            root_dir=raw_root,
            errors=[f"Unable to resolve project root ({type(exc).__name__})."],
        )

    try:
        root_exists = root.exists()
        root_is_dir = root.is_dir() if root_exists else False
    except (OSError, RuntimeError) as exc:
        return RepositoryScanResult(
            root_dir=root,
            errors=[f"Unable to access project root ({type(exc).__name__})."],
        )

    if not root_exists:
        return RepositoryScanResult(
            root_dir=root,
            warnings=[f"Project path does not exist: '{root}'."],
        )
    if not root_is_dir:
        return RepositoryScanResult(
            root_dir=root,
            warnings=[f"Project path is not a directory: '{root}'."],
        )

    ignored_names = frozenset(
        name.lower()
        for name in (ignored_dirs if ignored_dirs is not None else DEFAULT_IGNORED_DIRECTORIES)
    )

    scanned: list[ScannedFile] = []
    skipped: list[SkippedFileRecord] = []
    ignored_found: list[str] = []
    discovered_dirs: list[str] = []
    ext_counter: Counter[str] = Counter()
    warnings: list[str] = []
    errors: list[str] = []

    def _on_walk_error(exc: OSError) -> None:
        errors.append(f"Directory traversal error ({type(exc).__name__}).")

    for current_dir, dirnames, filenames in os.walk(
        root,
        topdown=True,
        followlinks=False,
        onerror=_on_walk_error,
    ):
        current_path = Path(current_dir)
        dirnames.sort()
        filenames.sort()

        kept_dirs: list[str] = []
        for dname in dirnames:
            candidate_dir = current_path / dname
            rel_dir = candidate_dir.relative_to(root).as_posix()

            if _should_ignore_dir(dname, ignored_names):
                ignored_found.append(rel_dir)
                # Allowlist only .vscode/mcp.json without scanning other .vscode/ contents.
                if (
                    ignored_dirs is None
                    and dname.lower() == ".vscode"
                    and not _is_link_or_junction(candidate_dir)
                ):
                    try:
                        safe_vscode_dir = safe_resolve_path(root, candidate_dir)
                    except (PathTraversalError, OSError, RuntimeError):
                        safe_vscode_dir = None
                    if safe_vscode_dir is not None:
                        vscode_mcp = safe_vscode_dir / "mcp.json"
                        if _is_link_or_junction(vscode_mcp):
                            vscode_mcp_ok = False
                        else:
                            try:
                                vscode_mcp_ok = vscode_mcp.exists()
                            except (OSError, RuntimeError):
                                vscode_mcp_ok = False
                        if vscode_mcp_ok:
                            rel_mcp = vscode_mcp.relative_to(root).as_posix()
                            try:
                                safe_mcp = safe_resolve_path(root, vscode_mcp)
                            except PathTraversalError:
                                skipped.append(
                                    SkippedFileRecord(
                                        relative_path=rel_mcp,
                                        filename="mcp.json",
                                        extension=".json",
                                        size_bytes=None,
                                        category="config",
                                        is_readable=False,
                                        is_special_file=True,
                                        status="skipped",
                                        reason="path_escape",
                                        detail="Resolved path escapes project root.",
                                    )
                                )
                            except (OSError, RuntimeError) as exc:
                                detail = f"Unable to resolve path ({type(exc).__name__})."
                                skipped.append(
                                    SkippedFileRecord(
                                        relative_path=rel_mcp,
                                        filename="mcp.json",
                                        extension=".json",
                                        size_bytes=None,
                                        category="config",
                                        is_readable=False,
                                        is_special_file=True,
                                        status="error",
                                        reason="resolve_error",
                                        detail=detail,
                                    )
                                )
                                errors.append(f"{rel_mcp}: {detail}")
                            else:
                                content, size_bytes, err_reason, err_detail = _read_text_safely(
                                    safe_mcp, resolved_max_bytes
                                )
                                if err_reason is not None or content is None:
                                    is_error = err_reason in {"stat_error", "read_error"}
                                    skipped.append(
                                        SkippedFileRecord(
                                            relative_path=rel_mcp,
                                            filename="mcp.json",
                                            extension=".json",
                                            size_bytes=size_bytes,
                                            category="config",
                                            is_readable=err_reason == "oversized_file",
                                            is_special_file=True,
                                            status="error" if is_error else "skipped",
                                            reason=err_reason or "read_error",
                                            detail=err_detail,
                                        )
                                    )
                                    if is_error:
                                        errors.append(f"{rel_mcp}: {err_detail}")
                                else:
                                    line_count = content.count("\n") + (1 if content else 0)
                                    scanned.append(
                                        ScannedFile(
                                            relative_path=rel_mcp,
                                            absolute_path=safe_mcp,
                                            extension=".json",
                                            language="json",
                                            line_count=line_count,
                                            content=content,
                                            filename="mcp.json",
                                            size_bytes=(
                                                size_bytes
                                                if size_bytes is not None
                                                else len(content.encode("utf-8"))
                                            ),
                                            category="config",
                                            is_readable=True,
                                            is_special_file=True,
                                            scan_status="scanned",
                                        )
                                    )
                                    ext_counter[".json"] += 1
                continue

            if _is_link_or_junction(candidate_dir):
                warnings.append(f"Skipped symlinked directory: '{rel_dir}'.")
                continue

            try:
                safe_dir = safe_resolve_path(root, candidate_dir)
            except PathTraversalError:
                warnings.append(f"Skipped directory outside project root: '{rel_dir}'.")
                continue
            except (OSError, RuntimeError) as exc:
                errors.append(
                    f"Skipped directory '{rel_dir}': unable to resolve path ({type(exc).__name__})."
                )
                continue

            if (
                ignored_dirs is None
                and dname.lower() == "coverage"
                and _is_generated_coverage_dir(safe_dir)
            ):
                ignored_found.append(rel_dir)
                continue

            discovered_dirs.append(rel_dir)
            kept_dirs.append(dname)

        # Prune ignored, symlinked, and escaping directories in-place.
        dirnames[:] = kept_dirs

        for fname in filenames:
            candidate_file = current_path / fname
            rel_path = candidate_file.relative_to(root).as_posix()
            ext = candidate_file.suffix.lower()
            classification = classify_file(
                rel_path,
                extra_extensions=extra_extensions,
                extra_special_files=extra_special_files,
            )
            language, category, is_special = (
                classification if classification is not None else ("unknown", "other", False)
            )

            if _is_link_or_junction(candidate_file):
                skipped.append(
                    SkippedFileRecord(
                        relative_path=rel_path,
                        filename=fname,
                        extension=ext,
                        size_bytes=None,
                        category=category,
                        is_readable=False,
                        is_special_file=is_special,
                        status="skipped",
                        reason="symlink",
                        detail="Symbolic link is not followed.",
                    )
                )
                continue

            try:
                safe_file = safe_resolve_path(root, candidate_file)
            except PathTraversalError:
                skipped.append(
                    SkippedFileRecord(
                        relative_path=rel_path,
                        filename=fname,
                        extension=ext,
                        size_bytes=None,
                        category=category,
                        is_readable=False,
                        is_special_file=is_special,
                        status="skipped",
                        reason="path_escape",
                        detail="Resolved path escapes project root.",
                    )
                )
                warnings.append(f"Skipped file outside project root: '{rel_path}'.")
                continue
            except (OSError, RuntimeError) as exc:
                detail = f"Unable to resolve path ({type(exc).__name__})."
                skipped.append(
                    SkippedFileRecord(
                        relative_path=rel_path,
                        filename=fname,
                        extension=ext,
                        size_bytes=None,
                        category=category,
                        is_readable=False,
                        is_special_file=is_special,
                        status="error",
                        reason="resolve_error",
                        detail=detail,
                    )
                )
                errors.append(f"{rel_path}: {detail}")
                continue

            if is_sensitive_filename(fname):
                skipped.append(
                    SkippedFileRecord(
                        relative_path=rel_path,
                        filename=fname,
                        extension=ext,
                        size_bytes=None,
                        category="sensitive",
                        is_readable=False,
                        is_special_file=True,
                        status="skipped",
                        reason="sensitive_file",
                        detail="Sensitive file contents are excluded by scanner policy.",
                    )
                )
                continue

            if classification is None:
                try:
                    size_val: int | None = int(os.lstat(safe_file).st_size)
                except OSError:
                    size_val = None
                skipped.append(
                    SkippedFileRecord(
                        relative_path=rel_path,
                        filename=fname,
                        extension=ext,
                        size_bytes=size_val,
                        category="other",
                        is_readable=False,
                        is_special_file=False,
                        status="skipped",
                        reason="unsupported_file",
                        detail="Extension or filename is not in scanner catalog.",
                    )
                )
                continue

            content, size_bytes, err_reason, err_detail = _read_text_safely(
                safe_file, resolved_max_bytes
            )
            if err_reason is not None or content is None:
                is_error = err_reason in {"stat_error", "read_error"}
                skipped.append(
                    SkippedFileRecord(
                        relative_path=rel_path,
                        filename=fname,
                        extension=ext,
                        size_bytes=size_bytes,
                        category=category,
                        is_readable=err_reason == "oversized_file",
                        is_special_file=is_special,
                        status="error" if is_error else "skipped",
                        reason=err_reason or "read_error",
                        detail=err_detail,
                    )
                )
                if is_error:
                    errors.append(f"{rel_path}: {err_detail}")
                continue

            line_count = content.count("\n") + (1 if content else 0)
            scanned.append(
                ScannedFile(
                    relative_path=rel_path,
                    absolute_path=safe_file,
                    extension=ext,
                    language=language,
                    line_count=line_count,
                    content=content,
                    filename=fname,
                    size_bytes=size_bytes if size_bytes is not None else len(content.encode("utf-8")),
                    category=category,
                    is_readable=True,
                    is_special_file=is_special,
                    scan_status="scanned",
                )
            )
            ext_counter[ext or "<no_extension>"] += 1

    scanned.sort(key=lambda item: item.relative_path)
    skipped.sort(key=lambda item: item.relative_path)
    ignored_found.sort()
    discovered_dirs.sort()

    return RepositoryScanResult(
        root_dir=root,
        files=scanned,
        skipped_files=skipped,
        ignored_directories=ignored_found,
        discovered_directories=discovered_dirs,
        total_discovered_files=len(scanned) + len(skipped),
        extension_counts=dict(sorted(ext_counter.items())),
        warnings=warnings,
        errors=errors,
    )


def scan_repository_files(
    project_path: Path | str,
    *,
    max_bytes: int | None = None,
    ignored_dirs: Collection[str] | None = None,
) -> list[ScannedFile]:
    """Walk workspace safely and return scanned text/code files for static inspection.

    Backward-compatible facade over ``scan_repository``.
    """
    return scan_repository(
        project_path,
        max_bytes=max_bytes,
        ignored_dirs=ignored_dirs,
    ).files
