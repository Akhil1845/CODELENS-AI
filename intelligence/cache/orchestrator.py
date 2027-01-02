"""Incremental file-local fact extraction, cache merge, and fallback orchestration (Phase F).

Caches strictly verified file-local facts per SHA-256 fingerprint and per-analyzer
version, while leaving all cross-file resolution, dependency usage, route/auth/DB
linking, module graphs, Mermaid diagrams, and findings to run fresh against the
current repository snapshot.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from intelligence.architecture.module_graph import extract_file_import_facts
from intelligence.cache.fingerprints import (
    FileFingerprint,
    compute_file_fingerprint,
    compute_repository_id,
    diff_fingerprints,
    normalize_cache_rel_path,
)
from intelligence.cache.store import (
    ANALYZER_VERSIONS,
    CACHE_SCHEMA_VERSION,
    CachedFileEntry,
    CacheStatistics,
    IncrementalCacheStore,
)
from intelligence.discovery.apis.specs import discover_api_specs
from intelligence.discovery.databases.schema_extractor import (
    MAX_ENTITIES,
    MAX_ENUMS,
    MAX_INDEXES,
    MAX_MIGRATIONS,
    MAX_RELATIONSHIPS,
    SchemaExtractionResult,
    extract_database_schemas,
)
from intelligence.discovery.infrastructure.detector import (
    InfrastructureAnalysisResult,
    InfrastructureDiagnostics,
    analyze_infrastructure_with_diagnostics,
)
from intelligence.evidence.collector import sanitize_snippet
from intelligence.repository.scanner import ScannedFile, SkippedFileRecord
from intelligence.scanners.manifest_parser import (
    DeclaredDependency,
    ManifestParseResult,
    ManifestParseWarning,
    parse_manifests,
)
from shared.constants import DEFAULT_MAX_INDEX_FILE_BYTES
from shared.schemas import TechnologyMatch


@dataclass
class IncrementalFactsBundle:
    """Merged deterministic results from cached and freshly analyzed file-local facts."""

    ordered_files: list[ScannedFile] = field(default_factory=list)
    manifest_result: ManifestParseResult = field(default_factory=ManifestParseResult)
    infra_result: InfrastructureAnalysisResult = field(default_factory=InfrastructureAnalysisResult)
    api_specs: tuple[list[TechnologyMatch], int, list[str]] = field(
        default_factory=lambda: ([], 0, [])
    )
    schema_result: SchemaExtractionResult = field(default_factory=SchemaExtractionResult)
    import_facts_by_file: dict[str, dict[str, Any]] = field(default_factory=dict)
    stats: CacheStatistics = field(default_factory=CacheStatistics)
    warnings: list[str] = field(default_factory=list)


def _serialize_dep(dep: DeclaredDependency) -> dict[str, Any]:
    return {
        "name": dep.name,
        "version": dep.version,
        "manifest_file": dep.manifest_file,
        "line_number": dep.line_number,
        "ecosystem": dep.ecosystem,
        "group": dep.group,
        "extras": list(dep.extras),
        "markers": dep.markers,
        "normalized_name": dep.normalized_name,
        "detection_method": dep.detection_method,
        "raw_declaration": sanitize_snippet(dep.raw_declaration, max_length=200) or "",
        "is_dynamic": dep.is_dynamic,
    }


def _deserialize_dep(raw: Any, expected_manifest: str) -> DeclaredDependency | None:
    if not isinstance(raw, dict):
        return None
    name = raw.get("name")
    if not isinstance(name, str) or not name:
        return None
    extras_raw = raw.get("extras")
    extras = (
        tuple(str(e) for e in extras_raw)
        if isinstance(extras_raw, list)
        else ()
    )
    ln = raw.get("line_number")
    safe_ln = ln if isinstance(ln, int) and not isinstance(ln, bool) and ln >= 1 else None
    return DeclaredDependency(
        name=name,
        version=raw["version"] if isinstance(raw.get("version"), str) else None,
        manifest_file=expected_manifest,
        line_number=safe_ln,
        ecosystem=str(raw.get("ecosystem") or "unknown"),
        group=str(raw.get("group") or "production"),
        extras=extras,
        markers=raw["markers"] if isinstance(raw.get("markers"), str) else None,
        normalized_name=str(raw.get("normalized_name") or ""),
        detection_method=str(raw.get("detection_method") or "manifest_parse"),
        raw_declaration=str(raw.get("raw_declaration") or ""),
        is_dynamic=bool(raw.get("is_dynamic", False)),
    )


def _compute_language_slot(file: ScannedFile) -> dict[str, Any]:
    return {
        "language": file.language,
        "category": file.category,
        "extension": file.extension,
        "line_count": file.line_count,
        "is_special_file": file.is_special_file,
    }


def _compute_manifest_slot(file: ScannedFile) -> dict[str, Any]:
    res = parse_manifests([file])
    return {
        "dependencies": [_serialize_dep(d) for d in res.dependencies],
        "warnings": [
            {
                "manifest_file": w.manifest_file,
                "line_number": w.line_number,
                "code": w.code,
                "message": sanitize_snippet(w.message, max_length=220) or "",
            }
            for w in res.warnings
        ],
        "manifests_parsed": list(res.manifests_parsed),
        "manifests_skipped": list(res.manifests_skipped),
    }


def _compute_infra_slot(file: ScannedFile) -> dict[str, Any]:
    res = analyze_infrastructure_with_diagnostics([file])
    return {
        "matches": [m.model_dump(mode="json") for m in res.matches],
        "parse_errors": res.diagnostics.infra_parse_errors,
        "error_files": list(res.diagnostics.infra_error_files),
    }


def _compute_api_spec_slot(file: ScannedFile) -> dict[str, Any]:
    specs, errs, err_files = discover_api_specs([file])
    return {
        "matches": [m.model_dump(mode="json") for m in specs],
        "parse_errors": errs,
        "error_files": list(err_files),
    }


def _compute_schema_slot(file: ScannedFile) -> dict[str, Any]:
    s = extract_database_schemas([file])
    return {
        "entities": list(s.entities),
        "relationships": list(s.relationships),
        "indexes": list(s.indexes),
        "enums": list(s.enums),
        "migrations": list(s.migrations),
        "schema_parse_errors": s.schema_parse_errors,
        "schema_error_files": list(s.schema_error_files),
        "entities_truncated": s.entities_truncated,
        "relationships_truncated": s.relationships_truncated,
        "indexes_truncated": s.indexes_truncated,
        "enums_truncated": s.enums_truncated,
        "migrations_truncated": s.migrations_truncated,
        "dynamic_declarations": s.dynamic_declarations,
    }


def _validate_slot_data(slot: str, data: Mapping[str, Any]) -> bool:
    try:
        if slot == "language":
            return isinstance(data.get("language"), str) and isinstance(data.get("line_count"), int)
        if slot == "manifest":
            return isinstance(data.get("dependencies"), list) and isinstance(data.get("warnings"), list)
        if slot in {"infrastructure", "api_spec"}:
            if not isinstance(data.get("matches"), list):
                return False
            for raw_m in data["matches"]:
                TechnologyMatch.model_validate(raw_m)
            return isinstance(data.get("parse_errors"), int)
        if slot == "schema":
            return all(
                isinstance(data.get(k), list)
                for k in ("entities", "relationships", "indexes", "enums", "migrations")
            )
        if slot == "module_imports":
            kind = data.get("kind")
            if not isinstance(kind, str) or not isinstance(data.get("parse_error"), bool):
                return False
            if kind == "jsts":
                return data.get("schema") == 2 and isinstance(data.get("entries"), list)
            return True
    except Exception:  # noqa: BLE001 — reject malformed cached entries cleanly
        return False
    return False


def _compute_slot(slot: str, file: ScannedFile) -> dict[str, Any]:
    if slot == "language":
        return _compute_language_slot(file)
    if slot == "manifest":
        return _compute_manifest_slot(file)
    if slot == "infrastructure":
        return _compute_infra_slot(file)
    if slot == "api_spec":
        return _compute_api_spec_slot(file)
    if slot == "schema":
        return _compute_schema_slot(file)
    if slot == "module_imports":
        return extract_file_import_facts(file)
    raise ValueError(f"Unknown cache slot: {slot}")


def _append_bounded(bucket: list[Any], items: list[Any], limit: int) -> bool:
    truncated = False
    for item in items:
        if len(bucket) >= limit:
            truncated = True
            break
        bucket.append(item)
    return truncated


def _merge_facts(
    ordered_files: list[ScannedFile],
    facts_by_path: Mapping[str, Mapping[str, dict[str, Any]]],
    skipped_files: Sequence[SkippedFileRecord],
) -> tuple[
    ManifestParseResult,
    InfrastructureAnalysisResult,
    tuple[list[TechnologyMatch], int, list[str]],
    SchemaExtractionResult,
    dict[str, dict[str, Any]],
]:
    deps: list[DeclaredDependency] = []
    m_warnings: list[ManifestParseWarning] = []
    m_parsed: list[str] = []
    m_skipped: list[str] = []

    infra_matches: list[TechnologyMatch] = []
    infra_errs = 0
    infra_err_files: list[str] = []

    spec_matches: list[TechnologyMatch] = []
    spec_errs = 0
    spec_err_files: list[str] = []

    merged_schema = SchemaExtractionResult()
    import_facts: dict[str, dict[str, Any]] = {}

    for f in ordered_files:
        norm = normalize_cache_rel_path(f.relative_path) or f.relative_path.replace("\\", "/")
        per_file = facts_by_path.get(norm, {})

        mf = per_file.get("manifest")
        if mf:
            for raw_d in mf.get("dependencies", []):
                dep = _deserialize_dep(raw_d, f.relative_path)
                if dep is not None:
                    deps.append(dep)
            for raw_w in mf.get("warnings", []):
                if isinstance(raw_w, dict):
                    ln_w = raw_w.get("line_number")
                    safe_ln_w = (
                        ln_w
                        if isinstance(ln_w, int) and not isinstance(ln_w, bool) and ln_w >= 1
                        else None
                    )
                    m_warnings.append(
                        ManifestParseWarning(
                            manifest_file=f.relative_path,
                            line_number=safe_ln_w,
                            code=str(raw_w.get("code") or "manifest_warning"),
                            message=str(raw_w.get("message") or ""),
                        )
                    )
            m_parsed.extend(f.relative_path for _ in mf.get("manifests_parsed", []))
            m_skipped.extend(f.relative_path for _ in mf.get("manifests_skipped", []))

        inf = per_file.get("infrastructure")
        if inf:
            for raw_m in inf.get("matches", []):
                infra_matches.append(TechnologyMatch.model_validate(raw_m))
            infra_errs += int(inf.get("parse_errors", 0))
            for ef in inf.get("error_files", []):
                if len(infra_err_files) < 20:
                    infra_err_files.append(str(ef))

        sp = per_file.get("api_spec")
        if sp:
            for raw_s in sp.get("matches", []):
                spec_matches.append(TechnologyMatch.model_validate(raw_s))
            spec_errs += int(sp.get("parse_errors", 0))
            for ef in sp.get("error_files", []):
                if len(spec_err_files) < 20:
                    spec_err_files.append(str(ef))

        sc = per_file.get("schema")
        if sc:
            if _append_bounded(merged_schema.entities, sc.get("entities", []), MAX_ENTITIES):
                merged_schema.entities_truncated = True
            if _append_bounded(
                merged_schema.relationships, sc.get("relationships", []), MAX_RELATIONSHIPS
            ):
                merged_schema.relationships_truncated = True
            if _append_bounded(merged_schema.indexes, sc.get("indexes", []), MAX_INDEXES):
                merged_schema.indexes_truncated = True
            if _append_bounded(merged_schema.enums, sc.get("enums", []), MAX_ENUMS):
                merged_schema.enums_truncated = True
            if _append_bounded(merged_schema.migrations, sc.get("migrations", []), MAX_MIGRATIONS):
                merged_schema.migrations_truncated = True
            merged_schema.entities_truncated = merged_schema.entities_truncated or bool(
                sc.get("entities_truncated")
            )
            merged_schema.relationships_truncated = merged_schema.relationships_truncated or bool(
                sc.get("relationships_truncated")
            )
            merged_schema.indexes_truncated = merged_schema.indexes_truncated or bool(
                sc.get("indexes_truncated")
            )
            merged_schema.enums_truncated = merged_schema.enums_truncated or bool(
                sc.get("enums_truncated")
            )
            merged_schema.migrations_truncated = merged_schema.migrations_truncated or bool(
                sc.get("migrations_truncated")
            )
            merged_schema.schema_parse_errors += int(sc.get("schema_parse_errors", 0))
            for ef in sc.get("schema_error_files", []):
                if len(merged_schema.schema_error_files) < 20:
                    merged_schema.schema_error_files.append(str(ef))
            merged_schema.dynamic_declarations += int(sc.get("dynamic_declarations", 0))

        imp = per_file.get("module_imports")
        if imp:
            import_facts[norm] = imp

    tfvars_excluded = sum(
        1
        for rec in skipped_files
        if rec.extension.lower() == ".tfvars" or rec.filename.lower().endswith(".tfvars.json")
    )

    return (
        ManifestParseResult(
            dependencies=deps,
            warnings=m_warnings,
            manifests_parsed=m_parsed,
            manifests_skipped=m_skipped,
        ),
        InfrastructureAnalysisResult(
            matches=infra_matches,
            diagnostics=InfrastructureDiagnostics(
                infra_parse_errors=infra_errs,
                infra_error_files=tuple(infra_err_files),
                tfvars_files_excluded=tfvars_excluded,
            ),
        ),
        (spec_matches, spec_errs, spec_err_files),
        merged_schema,
        import_facts,
    )


def _partition_manifest_result(
    missed_files: Sequence[ScannedFile],
    batch_res: ManifestParseResult,
) -> dict[str, dict[str, Any]]:
    """Partition a single ``parse_manifests`` batch result into per-file cache slots."""
    deps_by_path: dict[str, list[dict[str, Any]]] = {}
    warns_by_path: dict[str, list[dict[str, Any]]] = {}
    parsed_set = {
        normalize_cache_rel_path(p) or p.replace("\\", "/") for p in batch_res.manifests_parsed
    }
    skipped_set = {
        normalize_cache_rel_path(p) or p.replace("\\", "/") for p in batch_res.manifests_skipped
    }
    for d in batch_res.dependencies:
        norm = normalize_cache_rel_path(d.manifest_file) or d.manifest_file.replace("\\", "/")
        deps_by_path.setdefault(norm, []).append(_serialize_dep(d))
    for w in batch_res.warnings:
        norm = normalize_cache_rel_path(w.manifest_file) or w.manifest_file.replace("\\", "/")
        warns_by_path.setdefault(norm, []).append(
            {
                "manifest_file": w.manifest_file,
                "line_number": w.line_number,
                "code": w.code,
                "message": sanitize_snippet(w.message, max_length=220) or "",
            }
        )
    out: dict[str, dict[str, Any]] = {}
    for f in missed_files:
        norm = normalize_cache_rel_path(f.relative_path) or f.relative_path.replace("\\", "/")
        out[norm] = {
            "dependencies": deps_by_path.get(norm, []),
            "warnings": warns_by_path.get(norm, []),
            "manifests_parsed": [f.relative_path] if norm in parsed_set else [],
            "manifests_skipped": [f.relative_path] if norm in skipped_set else [],
        }
    return out


def collect_incremental_facts(
    *,
    project_id: str,
    project_root: Path,
    files: Sequence[ScannedFile],
    skipped_files: Sequence[SkippedFileRecord],
    store: IncrementalCacheStore | None,
    enable_cache: bool,
    analyzer_versions: Mapping[str, str] | None = None,
    context_key: str = "default",
    max_file_bytes: int | None = None,
    manifest_parser: Callable[[list[ScannedFile]], ManifestParseResult] | None = None,
) -> IncrementalFactsBundle:
    """Compute/reuse deterministic file-local facts with safe full-analysis fallback."""
    t0 = time.perf_counter()
    effective_max_bytes = (
        DEFAULT_MAX_INDEX_FILE_BYTES if max_file_bytes is None else int(max_file_bytes)
    )
    if effective_max_bytes < 0:
        raise ValueError("max_file_bytes must be non-negative.")
    versions = dict(analyzer_versions) if analyzer_versions is not None else dict(ANALYZER_VERSIONS)
    active_manifest_parser = manifest_parser if manifest_parser is not None else parse_manifests
    ordered_files = sorted(
        files,
        key=lambda f: normalize_cache_rel_path(f.relative_path) or f.relative_path.replace("\\", "/"),
    )
    cache_warnings: list[str] = []

    if not enable_cache or store is None:
        fresh_facts: dict[str, dict[str, dict[str, Any]]] = {}
        failed_files = 0
        manifest_batch: dict[str, dict[str, Any]] = {}
        if "manifest" in versions and ordered_files:
            try:
                manifest_batch = _partition_manifest_result(
                    ordered_files, active_manifest_parser(ordered_files)
                )
            except Exception:  # noqa: BLE001 — fall back to per-file isolation
                manifest_batch = {}
        for f in ordered_files:
            norm = normalize_cache_rel_path(f.relative_path) or f.relative_path.replace("\\", "/")
            slot_map: dict[str, dict[str, Any]] = {}
            for slot in versions:
                if slot == "manifest" and norm in manifest_batch:
                    slot_map[slot] = manifest_batch[norm]
                    continue
                try:
                    slot_map[slot] = _compute_slot(slot, f)
                except Exception:  # noqa: BLE001 — isolate per-file errors safely
                    failed_files += 1
                    cache_warnings.append(
                        f"[cache_error] {f.relative_path}: Unable to extract file-local facts."
                    )
            fresh_facts[norm] = slot_map

        manifest_r, infra_r, api_sp, schema_r, imp_facts = _merge_facts(
            ordered_files, fresh_facts, skipped_files
        )
        return IncrementalFactsBundle(
            ordered_files=ordered_files,
            manifest_result=manifest_r,
            infra_result=infra_r,
            api_specs=api_sp,
            schema_result=schema_r,
            import_facts_by_file=imp_facts,
            stats=CacheStatistics(
                enabled=False,
                cache_status="disabled",
                schema_version=CACHE_SCHEMA_VERSION,
                analyzer_versions=versions,
                files_considered=len(ordered_files),
                cache_hits=0,
                cache_misses=len(ordered_files),
                failed_files=failed_files,
                analysis_duration_ms=(time.perf_counter() - t0) * 1000.0,
                runtime_verified=False,
            ),
            warnings=cache_warnings,
        )

    effective_context_key = (
        context_key
        if effective_max_bytes == DEFAULT_MAX_INDEX_FILE_BYTES
        else f"{context_key}|max_file_bytes={effective_max_bytes}"
    )
    repo_key = compute_repository_id(
        project_id, project_root, context_key=effective_context_key
    )
    context_meta = {
        "project_id": project_id,
        "context_key": context_key,
        "max_file_bytes": str(effective_max_bytes),
    }
    loaded = store.load_repo_cache(
        repo_key,
        expected_context=context_meta,
        analyzer_versions=versions,
    )
    if loaded.status == "corrupted":
        cache_warnings.append(
            "[cache_corrupted] File fact cache was corrupted; performed clean full recomputation."
        )
    elif loaded.status == "schema_mismatch":
        cache_warnings.append(
            "[cache_schema_mismatch] Cache schema or context changed; performed clean full recomputation."
        )
    elif loaded.status in {"oversized", "error"}:
        cache_warnings.append(
            "[cache_fallback] File fact cache could not be loaded; fell back to full analysis."
        )

    # Fingerprint current snapshot and detect mid-analysis disk changes.
    current_fps: dict[str, FileFingerprint] = {}
    file_by_norm: dict[str, ScannedFile] = {}
    unstable_paths: set[str] = set()
    for f in ordered_files:
        fp, stable = compute_file_fingerprint(f)
        current_fps[fp.relative_path] = fp
        file_by_norm[fp.relative_path] = f
        if not stable:
            unstable_paths.add(fp.relative_path)

    prev_fps = {p: e.fingerprint for p, e in loaded.entries.items()}
    diff = diff_fingerprints(prev_fps, current_fps)
    unchanged_set = set(diff.unchanged)

    facts_by_path: dict[str, dict[str, dict[str, Any]]] = {}
    new_entries: dict[str, CachedFileEntry] = {}
    file_hits = 0
    file_misses = 0
    slot_hits = 0
    slot_misses = 0
    invalidated = loaded.invalidated_entries
    failed_files = 0

    # Precompute missed manifest files in ONE batch call to preserve single-parse contract.
    missed_manifest_files: list[ScannedFile] = []
    if "manifest" in versions:
        m_ver = versions["manifest"]
        for norm in sorted(current_fps.keys()):
            is_unstable = norm in unstable_paths
            prev_entry = loaded.entries.get(norm) if (norm in unchanged_set and not is_unstable) else None
            cached_m = prev_entry.facts.get("manifest") if prev_entry is not None else None
            if (
                cached_m is not None
                and cached_m.get("version") == m_ver
                and isinstance(cached_m.get("data"), dict)
                and _validate_slot_data("manifest", cached_m["data"])
            ):
                continue
            missed_manifest_files.append(file_by_norm[norm])

    manifest_batch_cached: dict[str, dict[str, Any]] = {}
    if missed_manifest_files:
        try:
            manifest_batch_cached = _partition_manifest_result(
                missed_manifest_files, active_manifest_parser(missed_manifest_files)
            )
        except Exception:  # noqa: BLE001 — isolate unexpected batch failure cleanly
            manifest_batch_cached = {}

    for norm in sorted(current_fps.keys()):
        f = file_by_norm[norm]
        fp = current_fps[norm]
        is_unstable = norm in unstable_paths
        prev_entry = loaded.entries.get(norm) if (norm in unchanged_set and not is_unstable) else None

        merged_slots_data: dict[str, dict[str, Any]] = {}
        persisted_slots: dict[str, dict[str, Any]] = {}
        all_slots_hit = prev_entry is not None
        file_had_error = False

        for slot in sorted(versions.keys()):
            ver = versions[slot]
            cached_slot = prev_entry.facts.get(slot) if prev_entry is not None else None
            if (
                cached_slot is not None
                and cached_slot.get("version") == ver
                and isinstance(cached_slot.get("data"), dict)
                and _validate_slot_data(slot, cached_slot["data"])
            ):
                slot_hits += 1
                merged_slots_data[slot] = cached_slot["data"]
                persisted_slots[slot] = {"version": ver, "data": cached_slot["data"]}
                continue

            if cached_slot is not None:
                invalidated += 1
            all_slots_hit = False
            slot_misses += 1
            try:
                computed = (
                    manifest_batch_cached[norm]
                    if slot == "manifest" and norm in manifest_batch_cached
                    else _compute_slot(slot, f)
                )
                merged_slots_data[slot] = computed
                persisted_slots[slot] = {"version": ver, "data": computed}
            except Exception:  # noqa: BLE001 — isolate one broken file from the cache
                file_had_error = True
                failed_files += 1
                cache_warnings.append(
                    f"[cache_error] {f.relative_path}: Unable to extract '{slot}' fact."
                )

        if all_slots_hit and prev_entry is not None:
            file_hits += 1
        else:
            file_misses += 1

        facts_by_path[norm] = merged_slots_data
        # Never persist torn (mid-edit) or failed entries into the cache.
        if not is_unstable and not file_had_error:
            new_entries[norm] = CachedFileEntry(fingerprint=fp, facts=persisted_slots)

    manifest_r, infra_r, api_sp, schema_r, imp_facts = _merge_facts(
        ordered_files, facts_by_path, skipped_files
    )

    write_status = store.save_repo_cache(
        repo_key,
        project_root=project_root,
        context=context_meta,
        entries=new_entries,
    )
    if write_status == "write_refused_inside_repo":
        cache_warnings.append(
            "[cache_fallback] Refused writing cache inside analyzed repository."
        )
    elif write_status == "locked":
        cache_warnings.append(
            "[cache_locked] Concurrent cache write in progress; skipped persisting cache update."
        )
    elif write_status in {"write_failed", "write_skipped_limit"}:
        cache_warnings.append(
            "[cache_fallback] Unable to persist file fact cache; report remains valid."
        )

    if write_status == "locked":
        cache_status = "locked"
    elif write_status in {"write_failed", "write_refused_inside_repo", "write_skipped_limit"}:
        cache_status = "fallback_full"
    elif loaded.status in {"corrupted", "schema_mismatch"}:
        cache_status = loaded.status
    elif loaded.status in {"oversized", "error"}:
        cache_status = "fallback_full"
    elif loaded.status == "missing":
        cache_status = "cold"
    elif file_misses == 0 and not diff.removed and not diff.renamed:
        cache_status = "warm"
    else:
        cache_status = "partial"

    return IncrementalFactsBundle(
        ordered_files=ordered_files,
        manifest_result=manifest_r,
        infra_result=infra_r,
        api_specs=api_sp,
        schema_result=schema_r,
        import_facts_by_file=imp_facts,
        stats=CacheStatistics(
            enabled=True,
            cache_status=cache_status,
            schema_version=CACHE_SCHEMA_VERSION,
            analyzer_versions=versions,
            files_considered=len(ordered_files),
            cache_hits=file_hits,
            cache_misses=file_misses,
            slot_cache_hits=slot_hits,
            slot_cache_misses=slot_misses,
            changed_files=len(diff.changed),
            added_files=len(diff.added),
            removed_files=len(diff.removed),
            renamed_files=len(diff.renamed),
            invalidated_entries=invalidated,
            unstable_files=len(unstable_paths),
            failed_files=failed_files,
            analysis_duration_ms=(time.perf_counter() - t0) * 1000.0,
            runtime_verified=False,
        ),
        warnings=cache_warnings,
    )
