"""Repository scanner package."""

from intelligence.repository.scanner import (
    DEFAULT_EXTENSION_CLASSIFICATIONS,
    DEFAULT_IGNORED_DIRECTORIES,
    DEFAULT_SPECIAL_FILENAMES,
    RepositoryScanResult,
    ScannedFile,
    SkippedFileRecord,
    classify_file,
    is_sensitive_filename,
    scan_repository,
    scan_repository_files,
)

__all__ = [
    "DEFAULT_EXTENSION_CLASSIFICATIONS",
    "DEFAULT_IGNORED_DIRECTORIES",
    "DEFAULT_SPECIAL_FILENAMES",
    "RepositoryScanResult",
    "ScannedFile",
    "SkippedFileRecord",
    "classify_file",
    "is_sensitive_filename",
    "scan_repository",
    "scan_repository_files",
]
