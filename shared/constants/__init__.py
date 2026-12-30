"""Shared constants and safety limits for CodeLens AI."""

import re

PROJECT_ID_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{2,63}$")

IGNORED_DIRECTORIES: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        "env",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "dist",
        "build",
        ".next",
        ".vite",
        "coverage",
        "htmlcov",
        "target",
    }
)

SUPPORTED_CODE_EXTENSIONS: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".go": "go",
    ".rs": "rust",
    ".sql": "sql",
    ".sh": "shell",
    ".ps1": "powershell",
}

SUPPORTED_CONFIG_EXTENSIONS: dict[str, str] = {
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".ini": "ini",
    ".xml": "xml",
}

SUPPORTED_DOC_EXTENSIONS: dict[str, str] = {
    ".md": "markdown",
    ".mdx": "markdown",
    ".txt": "text",
    ".rst": "restructuredtext",
    ".pdf": "pdf",
    ".docx": "docx",
}

ALL_INDEXABLE_EXTENSIONS: frozenset[str] = frozenset(
    {
        *SUPPORTED_CODE_EXTENSIONS.keys(),
        *SUPPORTED_CONFIG_EXTENSIONS.keys(),
        *SUPPORTED_DOC_EXTENSIONS.keys(),
    }
)

DEFAULT_MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # 100 MB
DEFAULT_MAX_INDEX_FILE_BYTES = 2 * 1024 * 1024  # 2 MB
DEFAULT_SANDBOX_TIMEOUT_SECONDS = 15
DEFAULT_SANDBOX_MEMORY_LIMIT = "256m"
DEFAULT_SANDBOX_CPU_LIMIT = "0.5"

UNTRUSTED_DATA_BEGIN = "<<<BEGIN_UNTRUSTED_PROJECT_DATA>>>"
UNTRUSTED_DATA_END = "<<<END_UNTRUSTED_PROJECT_DATA>>>"
