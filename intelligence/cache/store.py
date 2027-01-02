"""Versioned, isolated, atomic JSON per-file fact cache store (Phase F).

Security and reliability guarantees:
    - Strict JSON serialization only (never pickle, eval, or unsafe YAML).
    - Application-controlled storage location outside analyzed repositories.
    - Refuses writing inside the analyzed repository root.
    - Namespace isolation via SHA-256 repository identity & context key.
    - Path traversal protection via ``safe_resolve_path`` and relative-path checks.
    - Atomic write (temp file + flush + fsync + ``os.replace``) with per-repo
      thread lock and non-blocking advisory lock file.
    - Graceful fallback on corruption, incompatible schema version, size limits,
      or lock contention.
    - Zero raw source contents or credentials stored.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from intelligence.cache.fingerprints import FileFingerprint, normalize_cache_rel_path
from shared.exceptions import PathTraversalError
from shared.utilities import safe_resolve_path

CACHE_SCHEMA_VERSION = "1"
ANALYZER_VERSIONS: Mapping[str, str] = MappingProxyType(
    {
        "language": "1.0.0",
        "manifest": "1.0.0",
        "infrastructure": "1.0.0",
        "api_spec": "1.0.0",
        "schema": "1.0.0",
        "module_imports": "2.0.0",
    }
)

MAX_CACHED_FILES = 5000
MAX_CACHE_FILE_BYTES = 16 * 1024 * 1024
MAX_FACT_ENTRY_BYTES = 512 * 1024
MAX_CACHED_REPOS = 50
_STALE_LOCK_SECONDS = 30.0
_CACHE_FILENAME = f"facts.v{CACHE_SCHEMA_VERSION}.json"

_THREAD_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: dict[str, threading.Lock] = {}


def _get_repo_thread_lock(repo_dir_str: str) -> threading.Lock:
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(repo_dir_str)
        if lock is None:
            lock = threading.Lock()
            _THREAD_LOCKS[repo_dir_str] = lock
        return lock


def default_cache_dir() -> Path:
    """Return the application-controlled cache directory outside analyzed repos."""
    env_override = os.environ.get("CODELENS_INTELLIGENCE_CACHE_DIR", "").strip()
    if env_override:
        return Path(env_override).resolve()
    base = (
        os.environ.get("LOCALAPPDATA")
        or os.environ.get("XDG_CACHE_HOME")
        or tempfile.gettempdir()
    )
    return (Path(base) / "codelens_ai" / "intelligence_cache").resolve()


def _is_path_within(candidate: Path, root: Path) -> bool:
    try:
        candidate.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def _validate_repo_key(repo_key: str) -> bool:
    if not repo_key.startswith("repo_") or len(repo_key) != 29:
        return False
    return all(ch in "0123456789abcdef" for ch in repo_key[5:])


@dataclass(frozen=True)
class CachedFileEntry:
    """Versioned file-local fact slots attached to one validated SHA-256 fingerprint."""

    fingerprint: FileFingerprint
    facts: dict[str, dict[str, Any]] = field(default_factory=dict)  # slot -> {"version": str, "data": dict}


@dataclass(frozen=True)
class LoadedCache:
    """Result returned when loading one repository's persisted fact cache."""

    status: str  # "ok" | "missing" | "corrupted" | "schema_mismatch" | "oversized" | "error"
    entries: dict[str, CachedFileEntry] = field(default_factory=dict)
    invalidated_entries: int = 0


@dataclass(frozen=True)
class CacheStatistics:
    """Safe, non-secret telemetry distinguishing cache hits from runtime verification."""

    enabled: bool = False
    cache_status: str = "disabled"
    schema_version: str = CACHE_SCHEMA_VERSION
    analyzer_versions: dict[str, str] = field(default_factory=lambda: dict(ANALYZER_VERSIONS))
    files_considered: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    slot_cache_hits: int = 0
    slot_cache_misses: int = 0
    changed_files: int = 0
    added_files: int = 0
    removed_files: int = 0
    renamed_files: int = 0
    invalidated_entries: int = 0
    unstable_files: int = 0
    failed_files: int = 0
    analysis_duration_ms: float = 0.0
    runtime_verified: bool = False

    def to_metadata(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "cache_status": self.cache_status,
            "schema_version": self.schema_version,
            "analyzer_versions": dict(sorted(self.analyzer_versions.items())),
            "files_considered": self.files_considered,
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "slot_cache_hits": self.slot_cache_hits,
            "slot_cache_misses": self.slot_cache_misses,
            "changed_files": self.changed_files,
            "added_files": self.added_files,
            "removed_files": self.removed_files,
            "renamed_files": self.renamed_files,
            "invalidated_entries": self.invalidated_entries,
            "unstable_files": self.unstable_files,
            "failed_files": self.failed_files,
            "analysis_duration_ms": round(self.analysis_duration_ms, 2),
            "runtime_verified": False,
        }


def _acquire_file_lock(lock_path: Path, *, timeout_seconds: float = 1.5) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                os.write(fd, str(os.getpid()).encode("ascii", errors="ignore"))
            finally:
                os.close(fd)
            return True
        except FileExistsError:
            try:
                age = time.time() - lock_path.stat().st_mtime
                if age > _STALE_LOCK_SECONDS:
                    lock_path.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.02)
        except OSError:
            return False


def _release_file_lock(lock_path: Path) -> None:
    try:
        lock_path.unlink(missing_ok=True)
    except OSError:
        pass


class IncrementalCacheStore:
    """Thread-safe, process-safe, bounded JSON store for per-file intelligence facts."""

    def __init__(self, cache_dir: Path | str | None = None) -> None:
        self._root = (Path(cache_dir) if cache_dir is not None else default_cache_dir()).resolve()

    @property
    def root_dir(self) -> Path:
        return self._root

    def _repo_dir(self, repo_key: str) -> Path | None:
        if not _validate_repo_key(repo_key):
            return None
        try:
            return safe_resolve_path(self._root, repo_key)
        except PathTraversalError:
            return None

    def is_safe_for_repo(self, project_root: Path) -> bool:
        """Return False if cache storage would reside inside the analyzed repository."""
        return not _is_path_within(self._root, project_root)

    def load_repo_cache(
        self,
        repo_key: str,
        *,
        expected_context: Mapping[str, str],
        analyzer_versions: Mapping[str, str],
    ) -> LoadedCache:
        """Load and strictly validate cached entries; never raises on bad cache state."""
        repo_dir = self._repo_dir(repo_key)
        if repo_dir is None:
            return LoadedCache(status="error")
        cache_path = repo_dir / _CACHE_FILENAME
        if not cache_path.exists():
            return LoadedCache(status="missing")

        try:
            if cache_path.is_symlink() or not cache_path.is_file():
                return LoadedCache(status="corrupted")
            st_size = cache_path.stat().st_size
            if st_size > MAX_CACHE_FILE_BYTES:
                return LoadedCache(status="oversized")
            raw_text = cache_path.read_text(encoding="utf-8")
            payload = json.loads(raw_text)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
            return LoadedCache(status="corrupted")

        if not isinstance(payload, dict):
            return LoadedCache(status="corrupted")
        if payload.get("schema_version") != CACHE_SCHEMA_VERSION:
            return LoadedCache(status="schema_mismatch")
        if payload.get("repo_key") != repo_key:
            return LoadedCache(status="schema_mismatch")
        stored_ctx = payload.get("context")
        if not isinstance(stored_ctx, dict) or stored_ctx != dict(expected_context):
            return LoadedCache(status="schema_mismatch")

        raw_files = payload.get("files")
        if not isinstance(raw_files, dict) or len(raw_files) > MAX_CACHED_FILES:
            return LoadedCache(status="corrupted")

        entries: dict[str, CachedFileEntry] = {}
        invalidated = 0
        for raw_rel, raw_entry in raw_files.items():
            if not isinstance(raw_rel, str):
                invalidated += 1
                continue
            norm_rel = normalize_cache_rel_path(raw_rel)
            if norm_rel is None or not isinstance(raw_entry, dict):
                invalidated += 1
                continue
            fp = FileFingerprint.from_dict(raw_entry.get("fingerprint"))
            if fp is None or fp.relative_path != norm_rel:
                invalidated += 1
                continue
            raw_facts = raw_entry.get("facts")
            if not isinstance(raw_facts, dict):
                invalidated += 1
                continue
            valid_facts: dict[str, dict[str, Any]] = {}
            for slot, slot_obj in raw_facts.items():
                if not isinstance(slot, str) or not isinstance(slot_obj, dict):
                    invalidated += 1
                    continue
                expected_ver = analyzer_versions.get(slot)
                if expected_ver is None or slot_obj.get("version") != expected_ver:
                    invalidated += 1
                    continue
                data = slot_obj.get("data")
                if not isinstance(data, dict):
                    invalidated += 1
                    continue
                valid_facts[slot] = {"version": expected_ver, "data": data}
            entries[norm_rel] = CachedFileEntry(fingerprint=fp, facts=valid_facts)

        return LoadedCache(status="ok", entries=entries, invalidated_entries=invalidated)

    def save_repo_cache(
        self,
        repo_key: str,
        *,
        project_root: Path,
        context: Mapping[str, str],
        entries: Mapping[str, CachedFileEntry],
    ) -> str:
        """Persist validated entries atomically. Returns write status code."""
        if not self.is_safe_for_repo(project_root):
            return "write_refused_inside_repo"
        repo_dir = self._repo_dir(repo_key)
        if repo_dir is None:
            return "write_failed"
        if len(entries) > MAX_CACHED_FILES:
            return "write_skipped_limit"

        ordered_files: dict[str, Any] = {}
        for rel_path in sorted(entries.keys()):
            entry = entries[rel_path]
            safe_facts: dict[str, Any] = {}
            for slot in sorted(entry.facts.keys()):
                slot_obj = entry.facts[slot]
                encoded_slot = json.dumps(slot_obj, sort_keys=True, separators=(",", ":"))
                if len(encoded_slot.encode("utf-8")) <= MAX_FACT_ENTRY_BYTES:
                    safe_facts[slot] = slot_obj
            ordered_files[rel_path] = {
                "fingerprint": entry.fingerprint.to_dict(),
                "facts": safe_facts,
            }

        payload = {
            "schema_version": CACHE_SCHEMA_VERSION,
            "repo_key": repo_key,
            "context": dict(sorted(context.items())),
            "files": ordered_files,
        }
        try:
            serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
            raw_bytes = serialized.encode("utf-8")
        except (TypeError, ValueError):
            return "write_failed"
        if len(raw_bytes) > MAX_CACHE_FILE_BYTES:
            return "write_skipped_limit"

        thread_lock = _get_repo_thread_lock(str(repo_dir))
        if not thread_lock.acquire(timeout=1.5):
            return "locked"
        try:
            repo_dir.mkdir(parents=True, exist_ok=True)
            lock_path = repo_dir / ".lock"
            if not _acquire_file_lock(lock_path):
                return "locked"
            tmp_path: Path | None = None
            try:
                fd, raw_tmp = tempfile.mkstemp(
                    dir=str(repo_dir),
                    prefix=".tmp_",
                    suffix=".json",
                )
                tmp_path = Path(raw_tmp)
                with os.fdopen(fd, "wb") as handle:
                    handle.write(raw_bytes)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(str(tmp_path), str(repo_dir / _CACHE_FILENAME))
                tmp_path = None
                return "saved"
            except OSError:
                return "write_failed"
            finally:
                if tmp_path is not None:
                    try:
                        tmp_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                _release_file_lock(lock_path)
        except OSError:
            return "write_failed"
        finally:
            thread_lock.release()

    def invalidate_repo(self, repo_key: str) -> bool:
        """Delete all cached artifacts for one repository namespace safely."""
        repo_dir = self._repo_dir(repo_key)
        if repo_dir is None or not repo_dir.exists():
            return False
        try:
            shutil.rmtree(repo_dir)
            return True
        except OSError:
            return False

    def cleanup_stale_repos(self, *, max_repos: int = MAX_CACHED_REPOS) -> int:
        """Keep at most ``max_repos`` most recently updated repository cache directories."""
        if not self._root.exists():
            return 0
        candidates: list[tuple[float, Path]] = []
        try:
            for child in self._root.iterdir():
                if not child.is_dir() or child.is_symlink() or not _validate_repo_key(child.name):
                    continue
                cache_file = child / _CACHE_FILENAME
                try:
                    mtime = cache_file.stat().st_mtime if cache_file.exists() else child.stat().st_mtime
                except OSError:
                    mtime = 0.0
                candidates.append((mtime, child))
        except OSError:
            return 0

        if len(candidates) <= max_repos:
            return 0
        candidates.sort(key=lambda item: (item[0], item[1].name))
        to_remove = candidates[: len(candidates) - max_repos]
        removed = 0
        for _mtime, path in to_remove:
            try:
                shutil.rmtree(path)
                removed += 1
            except OSError:
                pass
        return removed


_DEFAULT_STORE: IncrementalCacheStore | None = None
_DEFAULT_STORE_LOCK = threading.Lock()


def get_incremental_cache_store() -> IncrementalCacheStore:
    """Return the process-wide default application-controlled cache store."""
    global _DEFAULT_STORE
    with _DEFAULT_STORE_LOCK:
        if _DEFAULT_STORE is None:
            _DEFAULT_STORE = IncrementalCacheStore()
        return _DEFAULT_STORE
