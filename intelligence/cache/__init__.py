"""Phase F incremental analysis and SHA-256 per-file fact cache package."""

from intelligence.cache.fingerprints import (
    FileFingerprint,
    FingerprintDiff,
    compute_file_fingerprint,
    compute_repository_id,
    diff_fingerprints,
    normalize_cache_rel_path,
)
from intelligence.cache.orchestrator import IncrementalFactsBundle, collect_incremental_facts
from intelligence.cache.store import (
    ANALYZER_VERSIONS,
    CACHE_SCHEMA_VERSION,
    CachedFileEntry,
    CacheStatistics,
    IncrementalCacheStore,
    LoadedCache,
    default_cache_dir,
    get_incremental_cache_store,
)

__all__ = [
    "ANALYZER_VERSIONS",
    "CACHE_SCHEMA_VERSION",
    "CachedFileEntry",
    "CacheStatistics",
    "FileFingerprint",
    "FingerprintDiff",
    "IncrementalCacheStore",
    "IncrementalFactsBundle",
    "LoadedCache",
    "collect_incremental_facts",
    "compute_file_fingerprint",
    "compute_repository_id",
    "default_cache_dir",
    "diff_fingerprints",
    "get_incremental_cache_store",
    "normalize_cache_rel_path",
]
