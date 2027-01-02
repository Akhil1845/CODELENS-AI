"""SHA-256 file fingerprinting and rename/change diff utilities (Phase F).

Never retains raw file contents or secrets; operates strictly on normalized
repository-relative paths, content digests, and safe non-secret metadata.
"""

from __future__ import annotations

import hashlib
import os
import stat
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from intelligence.repository.scanner import ScannedFile


def normalize_cache_rel_path(relative_path: str) -> str | None:
    """Validate and normalize a repository-relative POSIX path for cache keys.

    Returns ``None`` if the path is empty, absolute, contains NUL bytes, or
    attempts parent-directory traversal (``..``).
    """
    if not isinstance(relative_path, str) or "\x00" in relative_path:
        return None
    posix = relative_path.replace("\\", "/")
    if not posix or posix.startswith("/") or (len(posix) >= 2 and posix[1] == ":"):
        return None
    parts: list[str] = []
    for seg in posix.split("/"):
        if not seg or seg == ".":
            continue
        if seg == "..":
            return None
        parts.append(seg)
    return "/".join(parts) if parts else None


@dataclass(frozen=True)
class FileFingerprint:
    """Safe, content-free SHA-256 fingerprint and classification metadata for one file."""

    relative_path: str
    sha256: str
    size_bytes: int
    line_count: int
    extension: str
    language: str
    category: str
    is_special_file: bool
    mtime_ns: int | None = None

    def matches_content_and_meta(self, other: FileFingerprint) -> bool:
        """Return True only when content digest and scanner classification match exactly."""
        return (
            self.relative_path == other.relative_path
            and self.sha256 == other.sha256
            and self.size_bytes == other.size_bytes
            and self.extension == other.extension
            and self.language == other.language
            and self.category == other.category
            and self.is_special_file == other.is_special_file
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "relative_path": self.relative_path,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "line_count": self.line_count,
            "extension": self.extension,
            "language": self.language,
            "category": self.category,
            "is_special_file": self.is_special_file,
            "mtime_ns": self.mtime_ns,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> FileFingerprint | None:
        if not isinstance(raw, dict):
            return None
        rel = normalize_cache_rel_path(str(raw.get("relative_path") or ""))
        digest = raw.get("sha256")
        if rel is None or not isinstance(digest, str) or len(digest) != 64:
            return None
        if not all(ch in "0123456789abcdef" for ch in digest):
            return None
        size_b = raw.get("size_bytes")
        lines = raw.get("line_count")
        ext = raw.get("extension")
        lang = raw.get("language")
        cat = raw.get("category")
        is_spec = raw.get("is_special_file")
        mtime_ns = raw.get("mtime_ns")
        if (
            not isinstance(size_b, int)
            or isinstance(size_b, bool)
            or size_b < 0
            or not isinstance(lines, int)
            or isinstance(lines, bool)
            or lines < 0
            or not isinstance(ext, str)
            or not isinstance(lang, str)
            or not isinstance(cat, str)
            or not isinstance(is_spec, bool)
        ):
            return None
        safe_mtime = (
            mtime_ns
            if isinstance(mtime_ns, int) and not isinstance(mtime_ns, bool)
            else None
        )
        return cls(
            relative_path=rel,
            sha256=digest,
            size_bytes=size_b,
            line_count=lines,
            extension=ext,
            language=lang,
            category=cat,
            is_special_file=is_spec,
            mtime_ns=safe_mtime,
        )


@dataclass(frozen=True)
class FingerprintDiff:
    """Deterministic classification of file changes between previous and current scans."""

    unchanged: tuple[str, ...] = ()
    changed: tuple[str, ...] = ()
    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    renamed: tuple[tuple[str, str], ...] = ()


def compute_repository_id(
    project_id: str,
    root: Path,
    *,
    context_key: str = "default",
) -> str:
    """Compute a collision-resistant, secret-free cache namespace identifier."""
    canonical_root = str(root.resolve()).replace("\\", "/").lower()
    payload = f"codelens-intel|{project_id}|{canonical_root}|{context_key}"
    digest = hashlib.sha256(payload.encode("utf-8", errors="replace")).hexdigest()[:24]
    return f"repo_{digest}"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_file_fingerprint(file: ScannedFile) -> tuple[FileFingerprint, bool]:
    """Compute SHA-256 fingerprint for a ``ScannedFile`` and verify disk stability.

    Returns ``(fingerprint, is_stable)``. When the backing file exists on disk
    and its bytes differ from ``file.content`` (rapid concurrent modification
    between scan and fingerprinting), ``is_stable`` is ``False`` so callers
    avoid caching potentially stale or torn facts.
    """
    norm_rel = normalize_cache_rel_path(file.relative_path) or file.relative_path.replace("\\", "/")
    encoded = file.content.encode("utf-8", errors="replace")
    digest = _sha256_bytes(encoded)
    size_bytes = file.size_bytes if file.size_bytes >= 0 else len(encoded)
    if file.size_bytes == 0 and encoded:
        size_bytes = len(encoded)

    mtime_ns: int | None = None
    is_stable = True
    abs_path = file.absolute_path

    # Check disk stability only for real regular files (never follow symlinks).
    try:
        st = os.lstat(abs_path)
    except OSError:
        st = None

    if st is not None:
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            is_stable = False
        else:
            mtime_ns = int(st.st_mtime_ns)
            if int(st.st_size) != len(encoded):
                is_stable = False
            else:
                # Guard against in-place same-size edits between scan and fingerprint.
                try:
                    with abs_path.open("rb") as handle:
                        live_bytes = handle.read(len(encoded) + 1)
                    if len(live_bytes) != len(encoded) or _sha256_bytes(live_bytes) != digest:
                        is_stable = False
                except OSError:
                    is_stable = False

    fp = FileFingerprint(
        relative_path=norm_rel,
        sha256=digest,
        size_bytes=size_bytes,
        line_count=file.line_count,
        extension=file.extension.lower(),
        language=file.language.strip().lower(),
        category=file.category.strip().lower(),
        is_special_file=file.is_special_file,
        mtime_ns=mtime_ns,
    )
    return fp, is_stable


def diff_fingerprints(
    previous: Mapping[str, FileFingerprint],
    current: Mapping[str, FileFingerprint],
) -> FingerprintDiff:
    """Deterministically classify unchanged, changed, added, removed, and renamed files."""
    prev_keys = set(previous.keys())
    curr_keys = set(current.keys())

    unchanged: list[str] = []
    changed: list[str] = []
    for path in sorted(prev_keys & curr_keys):
        if previous[path].matches_content_and_meta(current[path]):
            unchanged.append(path)
        else:
            changed.append(path)

    raw_removed = sorted(prev_keys - curr_keys)
    raw_added = sorted(curr_keys - prev_keys)

    # Detect unique content-identical renames cleanly without guessing ambiguous duplicates.
    removed_by_hash: dict[str, list[str]] = defaultdict(list)
    added_by_hash: dict[str, list[str]] = defaultdict(list)
    for p in raw_removed:
        removed_by_hash[previous[p].sha256].append(p)
    for p in raw_added:
        added_by_hash[current[p].sha256].append(p)

    renamed: list[tuple[str, str]] = []
    matched_removed: set[str] = set()
    matched_added: set[str] = set()
    for digest in sorted(set(removed_by_hash) & set(added_by_hash)):
        rem_list = removed_by_hash[digest]
        add_list = added_by_hash[digest]
        if len(rem_list) == 1 and len(add_list) == 1:
            old_p, new_p = rem_list[0], add_list[0]
            renamed.append((old_p, new_p))
            matched_removed.add(old_p)
            matched_added.add(new_p)

    return FingerprintDiff(
        unchanged=tuple(unchanged),
        changed=tuple(changed),
        added=tuple(p for p in raw_added if p not in matched_added),
        removed=tuple(p for p in raw_removed if p not in matched_removed),
        renamed=tuple(sorted(renamed)),
    )
