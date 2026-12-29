"""Comprehensive Phase F tests for SHA-256 fingerprints, incremental fact cache, and equivalence."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from intelligence.cache import (
    ANALYZER_VERSIONS,
    IncrementalCacheStore,
    compute_file_fingerprint,
    compute_repository_id,
    diff_fingerprints,
    normalize_cache_rel_path,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.service import IntelligenceService
from shared.enums import EvidenceStatus


def _normalize_report_for_equivalence(report_dict: dict[str, Any]) -> dict[str, Any]:
    """Strip timing/timestamp/cache-telemetry fields so cold vs warm outputs compare strictly."""
    copy_d = json.loads(json.dumps(report_dict))
    copy_d.pop("generated_at", None)
    copy_d["findings"] = [
        f for f in copy_d.get("findings", []) if f.get("category") != "analysis_cache"
    ]
    return copy_d


def _build_sample_repo(root: Path) -> None:
    (root / "app").mkdir(parents=True, exist_ok=True)
    (root / "tests").mkdir(parents=True, exist_ok=True)
    (root / "requirements.txt").write_text("fastapi>=0.115\nhttpx>=0.27\npytest>=8.0\n", encoding="utf-8")
    (root / "Dockerfile").write_text("FROM python:3.12-slim\nEXPOSE 8000\n", encoding="utf-8")
    (root / "openapi.json").write_text(
        json.dumps(
            {
                "openapi": "3.1.0",
                "info": {"title": "Demo API", "version": "1.0.0"},
                "paths": {"/items": {"get": {}}},
            }
        ),
        encoding="utf-8",
    )
    (root / "schema.sql").write_text(
        "CREATE TABLE items (id INT PRIMARY KEY, title TEXT);\n",
        encoding="utf-8",
    )
    (root / "app" / "__init__.py").write_text("", encoding="utf-8")
    (root / "app" / "main.py").write_text(
        "from fastapi import FastAPI\n"
        "from app.service import ItemService\n"
        "app = FastAPI()\n"
        "@app.get('/items')\n"
        "def list_items():\n"
        "    return ItemService().all_items()\n",
        encoding="utf-8",
    )
    (root / "app" / "service.py").write_text(
        "import httpx\n"
        "class ItemService:\n"
        "    def all_items(self):\n"
        "        httpx.get('https://partner.example.com/ok')\n"
        "        return []\n",
        encoding="utf-8",
    )
    (root / "tests" / "test_app.py").write_text(
        "import pytest\nfrom app.service import ItemService\ndef test_ok():\n    assert ItemService().all_items() == []\n",
        encoding="utf-8",
    )


def _cache_finding(report: Any) -> Any:
    return next(f for f in report.findings if f.category == "analysis_cache")


def test_cold_warm_changed_added_removed_and_renamed_lifecycle(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    cache_dir = tmp_path / "cache"
    _build_sample_repo(repo)
    svc = IntelligenceService(cache_dir=cache_dir, enable_cache=True)

    # 1. Cold cache run.
    r_cold = svc.analyze_project("proj_f", repo)
    c_cold = _cache_finding(r_cold)
    assert c_cold.metadata["cache_status"] == "cold"
    assert c_cold.metadata["cache_hits"] == 0
    assert c_cold.metadata["cache_misses"] == r_cold.file_count
    assert c_cold.metadata["runtime_verified"] is False
    assert c_cold.evidence_status == EvidenceStatus.CONFIGURATION_CONFIRMED

    # Verify cache was NOT written inside the analyzed repository.
    assert not any("intelligence_cache" in str(p) or p.name.startswith("facts.v") for p in repo.rglob("*"))

    # 2. Warm cache run — 100% file hits and EXACT output equivalence with cold + disabled runs.
    r_warm = svc.analyze_project("proj_f", repo)
    c_warm = _cache_finding(r_warm)
    assert c_warm.metadata["cache_status"] == "warm"
    assert c_warm.metadata["cache_hits"] == r_warm.file_count
    assert c_warm.metadata["cache_misses"] == 0

    r_full = svc.analyze_project("proj_f", repo, use_cache=False)
    c_full = _cache_finding(r_full)
    assert c_full.metadata["cache_status"] == "disabled"
    assert _normalize_report_for_equivalence(r_cold.model_dump(mode="json")) == _normalize_report_for_equivalence(
        r_warm.model_dump(mode="json")
    )
    assert _normalize_report_for_equivalence(r_warm.model_dump(mode="json")) == _normalize_report_for_equivalence(
        r_full.model_dump(mode="json")
    )

    # 3. Single file change invalidates ONLY that file.
    (repo / "app" / "service.py").write_text(
        "import httpx\n"
        "from app.helper import fmt\n"
        "class ItemService:\n"
        "    def all_items(self):\n"
        "        httpx.get('https://partner.example.com/ok')\n"
        "        return [fmt()]\n",
        encoding="utf-8",
    )
    r_changed = svc.analyze_project("proj_f", repo)
    c_ch = _cache_finding(r_changed)
    assert c_ch.metadata["cache_status"] == "partial"
    assert c_ch.metadata["changed_files"] == 1
    assert c_ch.metadata["cache_misses"] == 1
    assert c_ch.metadata["cache_hits"] == r_changed.file_count - 1
    # Unresolved import to app.helper surfaces immediately via cross-file refresh!
    mg_ch = next(f for f in r_changed.findings if f.category == "architecture_graph")
    assert any(u["specifier"] == "app.helper" for u in mg_ch.metadata["unresolved_imports"])

    # 4. Added file resolves previous unresolved import & refreshes module graph.
    (repo / "app" / "helper.py").write_text("def fmt():\n    return 'ok'\n", encoding="utf-8")
    r_added = svc.analyze_project("proj_f", repo)
    c_add = _cache_finding(r_added)
    assert c_add.metadata["added_files"] == 1
    assert c_add.metadata["cache_misses"] == 1
    mg_add = next(f for f in r_added.findings if f.category == "architecture_graph")
    assert not any(u["specifier"] == "app.helper" for u in mg_add.metadata["unresolved_imports"])
    assert any(
        e["source"] == "module:app/service.py" and e["target"] == "module:app/helper.py"
        for e in mg_add.metadata["edges"]
    )

    # 5. Renamed file purges obsolete path and emits only the new path in evidence.
    (repo / "app" / "helper.py").rename(repo / "app" / "formatter.py")
    r_renamed = svc.analyze_project("proj_f", repo)
    c_ren = _cache_finding(r_renamed)
    assert c_ren.metadata["renamed_files"] == 1
    mg_ren = next(f for f in r_renamed.findings if f.category == "architecture_graph")
    node_ids_ren = {n["id"] for n in mg_ren.metadata["nodes"]}
    assert "module:app/formatter.py" in node_ids_ren
    assert "module:app/helper.py" not in node_ids_ren

    # 6. Removed file leaves zero stale infrastructure nodes or findings.
    (repo / "Dockerfile").unlink()
    r_removed = svc.analyze_project("proj_f", repo)
    c_rem = _cache_finding(r_removed)
    assert c_rem.metadata["removed_files"] == 1
    assert not any(m.name == "Docker Image" for m in r_removed.infrastructure)
    assert not any(f.category == "container" for f in r_removed.findings)
    assert _normalize_report_for_equivalence(r_removed.model_dump(mode="json")) == _normalize_report_for_equivalence(
        svc.analyze_project("proj_f", repo, use_cache=False).model_dump(mode="json")
    )


def test_analyzer_version_and_schema_version_invalidation(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    cache_dir = tmp_path / "cache"
    _build_sample_repo(repo)

    svc_v1 = IntelligenceService(cache_dir=cache_dir, enable_cache=True)
    r1 = svc_v1.analyze_project("proj_ver", repo)
    assert _cache_finding(r1).metadata["cache_status"] == "cold"

    # Bump ONLY `infrastructure` analyzer version — other 5 slots remain cache hits!
    bumped_versions = dict(ANALYZER_VERSIONS)
    bumped_versions["infrastructure"] = "2.0.0"
    svc_v2 = IntelligenceService(
        cache_dir=cache_dir,
        enable_cache=True,
        analyzer_versions=bumped_versions,
    )
    r2 = svc_v2.analyze_project("proj_ver", repo)
    c2 = _cache_finding(r2)
    assert c2.metadata["cache_status"] == "partial"
    assert c2.metadata["invalidated_entries"] == r2.file_count
    assert c2.metadata["slot_cache_hits"] == r2.file_count * (len(ANALYZER_VERSIONS) - 1)
    assert c2.metadata["slot_cache_misses"] == r2.file_count

    # Incompatible schema version in persisted file triggers clean schema_mismatch fallback.
    repo_key = compute_repository_id("proj_ver", repo)
    cache_file = cache_dir / repo_key / "facts.v1.json"
    raw = json.loads(cache_file.read_text(encoding="utf-8"))
    raw["schema_version"] = "999"
    cache_file.write_text(json.dumps(raw), encoding="utf-8")

    r3 = svc_v2.analyze_project("proj_ver", repo)
    c3 = _cache_finding(r3)
    assert c3.metadata["cache_status"] == "schema_mismatch"
    assert c3.evidence_status == EvidenceStatus.UNKNOWN
    assert c3.metadata["cache_misses"] == r3.file_count


def test_corrupted_truncated_cache_and_refuse_writing_inside_repo(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    cache_dir = tmp_path / "cache"
    _build_sample_repo(repo)
    svc = IntelligenceService(cache_dir=cache_dir, enable_cache=True)
    svc.analyze_project("proj_corrupt", repo)

    # Corrupt cache file with truncated JSON.
    repo_key = compute_repository_id("proj_corrupt", repo)
    cache_file = cache_dir / repo_key / "facts.v1.json"
    cache_file.write_text('{"schema_version": "1", "files": {', encoding="utf-8")

    r_rec = svc.analyze_project("proj_corrupt", repo)
    c_rec = _cache_finding(r_rec)
    assert c_rec.metadata["cache_status"] == "corrupted"
    assert c_rec.evidence_status == EvidenceStatus.UNKNOWN
    assert any("[cache_corrupted]" in w for w in r_rec.warnings)
    assert any(m.name == "Docker Image" for m in r_rec.infrastructure)

    # Refuse writing cache inside the analyzed repository.
    inside_cache = repo / ".codelens_cache"
    svc_inside = IntelligenceService(cache_dir=inside_cache, enable_cache=True)
    r_in = svc_inside.analyze_project("proj_inside", repo)
    assert _cache_finding(r_in).metadata["cache_status"] == "fallback_full"
    assert not inside_cache.exists()


def test_manifest_change_isolation_empty_binary_and_repo_isolation(tmp_path: Path) -> None:
    repo_a = tmp_path / "repo_a"
    repo_b = tmp_path / "repo_b"
    empty_repo = tmp_path / "empty_repo"
    cache_dir = tmp_path / "cache"
    _build_sample_repo(repo_a)
    _build_sample_repo(repo_b)
    empty_repo.mkdir()

    # Add binary and unreadable-extension files to repo_a.
    (repo_a / "blob.bin").write_bytes(b"\x00\x01\x02\x03")

    svc = IntelligenceService(cache_dir=cache_dir, enable_cache=True)
    ra = svc.analyze_project("proj_a", repo_a)
    rb = svc.analyze_project("proj_b", repo_b)
    re_empty = svc.analyze_project("proj_empty", empty_repo)

    # Distinct repo directories produce distinct isolated cache namespaces.
    assert compute_repository_id("proj_a", repo_a) != compute_repository_id("proj_b", repo_b)
    assert compute_repository_id("proj_a", repo_a) != compute_repository_id("proj_a", repo_b)
    assert _cache_finding(ra).metadata["cache_status"] == "cold"
    assert _cache_finding(rb).metadata["cache_status"] == "cold"
    assert re_empty.file_count == 0
    assert _cache_finding(re_empty).metadata["cache_status"] == "cold"
    assert _cache_finding(svc.analyze_project("proj_empty", empty_repo)).metadata["cache_status"] == "warm"

    # Changing manifest invalidates dependency declarations and refreshes report cleanly.
    (repo_a / "requirements.txt").write_text("fastapi>=0.115\nopenai>=1.0\n", encoding="utf-8")
    ra2 = svc.analyze_project("proj_a", repo_a)
    assert any(m.name == "OpenAI SDK / Compatible API" for m in ra2.llms)
    assert not any(d.name.lower() == "httpx" for d in ra2.dependencies)
    assert _normalize_report_for_equivalence(ra2.model_dump(mode="json")) == _normalize_report_for_equivalence(
        svc.analyze_project("proj_a", repo_a, use_cache=False).model_dump(mode="json")
    )


def test_secret_privacy_in_cache_and_disk_stability_toctou_detection(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    cache_dir = tmp_path / "cache"
    _build_sample_repo(repo)
    cred_sentinel = "CACHE_PRIVACY_FAKE_VAL_445566"
    (repo / "app" / "cfg.py").write_text(
        f"API_KEY = '{cred_sentinel}'\nimport os\n",
        encoding="utf-8",
    )

    svc = IntelligenceService(cache_dir=cache_dir, enable_cache=True)
    report = svc.analyze_project("proj_priv", repo)
    repo_key = compute_repository_id("proj_priv", repo)
    cache_text = (cache_dir / repo_key / "facts.v1.json").read_text(encoding="utf-8")
    assert cred_sentinel not in cache_text
    assert cred_sentinel not in report.model_dump_json()

    # Rapid mid-analysis modification detected by compute_file_fingerprint().
    target = repo / "app" / "service.py"
    stale_sf = ScannedFile(
        relative_path="app/service.py",
        absolute_path=target,
        extension=".py",
        language="python",
        line_count=1,
        content="OLD_CONTENT_BEFORE_RACE = 1\n",
        size_bytes=len("OLD_CONTENT_BEFORE_RACE = 1\n"),
    )
    _fp, is_stable = compute_file_fingerprint(stale_sf)
    assert is_stable is False


def test_concurrent_cache_access_and_cleanup_and_path_traversal_guards(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    cache_dir = tmp_path / "cache"
    _build_sample_repo(repo)
    svc = IntelligenceService(cache_dir=cache_dir, enable_cache=True)

    errors: list[Exception] = []

    def _worker() -> None:
        try:
            rep = svc.analyze_project("proj_conc", repo)
            assert rep.file_count >= 5
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []

    # Path traversal keys rejected cleanly.
    assert normalize_cache_rel_path("../escape.py") is None
    assert normalize_cache_rel_path("/etc/passwd") is None
    assert normalize_cache_rel_path("a\\..\\b.py") is None
    assert normalize_cache_rel_path("a\\b.py") == "a/b.py"

    # Store invalidation & cleanup_stale_repos work safely.
    store = IncrementalCacheStore(cache_dir)
    assert store.load_repo_cache("../../bad", expected_context={}, analyzer_versions=ANALYZER_VERSIONS).status == "error"
    for idx in range(5):
        rdir = tmp_path / f"r_{idx}"
        rdir.mkdir()
        (rdir / "a.py").write_text("x = 1\n", encoding="utf-8")
        svc.analyze_project(f"p_{idx}", rdir)
    removed = store.cleanup_stale_repos(max_repos=2)
    assert removed >= 3

    # diff_fingerprints determinism check.
    sf_a = ScannedFile(
        relative_path="a.py",
        absolute_path=Path("a.py"),
        extension=".py",
        language="python",
        line_count=1,
        content="same = 1\n",
    )
    sf_b = ScannedFile(
        relative_path="b.py",
        absolute_path=Path("b.py"),
        extension=".py",
        language="python",
        line_count=1,
        content="same = 1\n",
    )
    fp_a, _ = compute_file_fingerprint(sf_a)
    fp_b, _ = compute_file_fingerprint(sf_b)
    d = diff_fingerprints({"a.py": fp_a}, {"b.py": fp_b})
    assert d.renamed == (("a.py", "b.py"),)
    assert d.added == ()
    assert d.removed == ()
