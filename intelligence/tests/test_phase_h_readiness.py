"""Phase H readiness regression tests for IntelligenceService, cache context, and scanner."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import intelligence.service as service_mod
from intelligence.cache import compute_repository_id
from intelligence.repository import scanner as scanner_mod
from intelligence.service import IntelligenceService
from shared.constants import DEFAULT_MAX_INDEX_FILE_BYTES
from shared.enums import EvidenceStatus
from shared.schemas import IntelligenceReport


def _normalize_report(report_dict: dict[str, Any]) -> dict[str, Any]:
    """Strip timestamps and cache telemetry for strict report equivalence checks."""
    copy_d = json.loads(json.dumps(report_dict))
    copy_d.pop("generated_at", None)
    copy_d["findings"] = [
        f for f in copy_d.get("findings", []) if f.get("category") != "analysis_cache"
    ]
    return copy_d


def _cache_finding(report: IntelligenceReport) -> Any:
    return next(f for f in report.findings if f.category == "analysis_cache")


def _coverage_finding(report: IntelligenceReport) -> Any | None:
    return next((f for f in report.findings if f.category == "analysis_coverage"), None)


def _graph_finding(report: IntelligenceReport) -> Any:
    return next(f for f in report.findings if f.category == "architecture_graph")


def _build_layered_repo(root: Path) -> None:
    (root / "app").mkdir(parents=True, exist_ok=True)
    (root / "requirements.txt").write_text("fastapi>=0.115\n", encoding="utf-8")
    (root / "app" / "__init__.py").write_text("", encoding="utf-8")
    (root / "app" / "service.py").write_text(
        "class ItemService:\n"
        "    def list_items(self):\n"
        "        return []\n",
        encoding="utf-8",
    )
    (root / "app" / "main.py").write_text(
        "from fastapi import FastAPI\n"
        "from app.service import ItemService\n"
        "app = FastAPI()\n"
        "@app.get('/items')\n"
        "def get_items():\n"
        "    return ItemService().list_items()\n",
        encoding="utf-8",
    )


def test_analyze_project_with_diagrams_single_pass_and_metadata_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    cache_dir = tmp_path / "cache"
    _build_layered_repo(repo)

    calls = {"scan": 0, "graph": 0, "render": 0}
    real_scan = service_mod.scan_repository
    real_graph = service_mod.build_module_architecture_graph
    real_render = service_mod.render_architecture_diagrams

    def _wrapped_scan(*args: Any, **kwargs: Any) -> Any:
        calls["scan"] += 1
        return real_scan(*args, **kwargs)

    def _wrapped_graph(*args: Any, **kwargs: Any) -> Any:
        calls["graph"] += 1
        return real_graph(*args, **kwargs)

    def _wrapped_render(*args: Any, **kwargs: Any) -> Any:
        calls["render"] += 1
        return real_render(*args, **kwargs)

    monkeypatch.setattr(service_mod, "scan_repository", _wrapped_scan)
    monkeypatch.setattr(service_mod, "build_module_architecture_graph", _wrapped_graph)
    monkeypatch.setattr(service_mod, "render_architecture_diagrams", _wrapped_render)

    svc = IntelligenceService(cache_dir=cache_dir, enable_cache=True)
    report, diagrams = svc.analyze_project_with_diagrams("proj_h_single", repo)

    assert isinstance(report, IntelligenceReport)
    assert calls == {"scan": 1, "graph": 1, "render": 1}
    assert set(diagrams.keys()) == {"layered_architecture", "module_dependencies"}
    assert diagrams["layered_architecture"].startswith("flowchart ")
    assert diagrams["module_dependencies"].startswith("flowchart ")

    mg_finding = _graph_finding(report)
    assert mg_finding.metadata["mermaid_diagrams"] == diagrams
    assert mg_finding.evidence[0].details["mermaid_diagrams"] == diagrams

    # build_architecture_diagrams() also executes in a single pass and matches.
    calls["scan"] = 0
    calls["graph"] = 0
    calls["render"] = 0
    direct_diagrams = svc.build_architecture_diagrams("proj_h_single", repo)
    assert calls == {"scan": 1, "graph": 1, "render": 1}
    assert direct_diagrams == diagrams

    # analyze_project() retains IntelligenceReport return type and matches report output.
    compat_report = svc.analyze_project("proj_h_single", repo)
    assert isinstance(compat_report, IntelligenceReport)
    assert _normalize_report(compat_report.model_dump(mode="json")) == _normalize_report(
        report.model_dump(mode="json")
    )


def test_max_file_bytes_propagation_and_default_cache_sharing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    cache_dir = tmp_path / "cache"
    _build_layered_repo(repo)

    seen_limits: list[int | None] = []
    real_scan = service_mod.scan_repository

    def _wrapped_scan(path: Path | str, *, max_bytes: int | None = None, **kwargs: Any) -> Any:
        seen_limits.append(max_bytes)
        return real_scan(path, max_bytes=max_bytes, **kwargs)

    monkeypatch.setattr(service_mod, "scan_repository", _wrapped_scan)
    svc = IntelligenceService(cache_dir=cache_dir, enable_cache=True)

    r_none = svc.analyze_project("proj_h_default", repo)
    r_explicit_default = svc.analyze_project(
        "proj_h_default", repo, max_file_bytes=DEFAULT_MAX_INDEX_FILE_BYTES
    )
    r_custom = svc.analyze_project("proj_h_default", repo, max_file_bytes=4096)

    assert seen_limits == [
        DEFAULT_MAX_INDEX_FILE_BYTES,
        DEFAULT_MAX_INDEX_FILE_BYTES,
        4096,
    ]
    assert _cache_finding(r_none).metadata["cache_status"] == "cold"
    assert _cache_finding(r_explicit_default).metadata["cache_status"] == "warm"
    assert _cache_finding(r_custom).metadata["cache_status"] == "cold"

    default_key = compute_repository_id("proj_h_default", repo)
    default_cache = json.loads((cache_dir / default_key / "facts.v1.json").read_text(encoding="utf-8"))
    assert default_cache["context"]["max_file_bytes"] == str(DEFAULT_MAX_INDEX_FILE_BYTES)

    with pytest.raises(ValueError, match="non-negative"):
        svc.analyze_project("proj_h_default", repo, max_file_bytes=-1)


def test_changing_max_file_bytes_up_and_down_isolates_cache_and_matches_uncached(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    cache_dir = tmp_path / "cache"
    _build_layered_repo(repo)
    large_file = repo / "app" / "large_module.py"
    large_file.write_text("# " + ("x" * 600) + "\nVALUE = 1\n", encoding="utf-8")

    svc = IntelligenceService(cache_dir=cache_dir, enable_cache=True)
    small_limit = 300
    large_limit = 4096

    # Small -> Large -> Small -> Large: distinct cache namespaces prevent reuse or churn.
    r_small_cold = svc.analyze_project("proj_h_limits", repo, max_file_bytes=small_limit)
    r_large_cold = svc.analyze_project("proj_h_limits", repo, max_file_bytes=large_limit)
    r_small_warm = svc.analyze_project("proj_h_limits", repo, max_file_bytes=small_limit)
    r_large_warm = svc.analyze_project("proj_h_limits", repo, max_file_bytes=large_limit)

    assert _cache_finding(r_small_cold).metadata["cache_status"] == "cold"
    assert _cache_finding(r_large_cold).metadata["cache_status"] == "cold"
    assert _cache_finding(r_small_warm).metadata["cache_status"] == "warm"
    assert _cache_finding(r_large_warm).metadata["cache_status"] == "warm"

    assert r_large_cold.file_count == r_small_cold.file_count + 1
    assert r_small_warm.file_count == r_small_cold.file_count
    assert r_large_warm.file_count == r_large_cold.file_count

    small_key = compute_repository_id(
        "proj_h_limits", repo, context_key=f"default|max_file_bytes={small_limit}"
    )
    large_key = compute_repository_id(
        "proj_h_limits", repo, context_key=f"default|max_file_bytes={large_limit}"
    )
    assert small_key != large_key
    small_payload = json.loads((cache_dir / small_key / "facts.v1.json").read_text(encoding="utf-8"))
    large_payload = json.loads((cache_dir / large_key / "facts.v1.json").read_text(encoding="utf-8"))
    assert small_payload["context"]["max_file_bytes"] == str(small_limit)
    assert large_payload["context"]["max_file_bytes"] == str(large_limit)

    # Cached and uncached outputs match identically for both limits.
    r_small_uncached = svc.analyze_project(
        "proj_h_limits", repo, use_cache=False, max_file_bytes=small_limit
    )
    r_large_uncached = svc.analyze_project(
        "proj_h_limits", repo, use_cache=False, max_file_bytes=large_limit
    )
    assert _normalize_report(r_small_warm.model_dump(mode="json")) == _normalize_report(
        r_small_uncached.model_dump(mode="json")
    )
    assert _normalize_report(r_large_warm.model_dump(mode="json")) == _normalize_report(
        r_large_uncached.model_dump(mode="json")
    )

    # Legacy cache entry lacking context.max_file_bytes safely falls back.
    del small_payload["context"]["max_file_bytes"]
    (cache_dir / small_key / "facts.v1.json").write_text(
        json.dumps(small_payload), encoding="utf-8"
    )
    r_legacy_fallback = svc.analyze_project("proj_h_limits", repo, max_file_bytes=small_limit)
    assert _cache_finding(r_legacy_fallback).metadata["cache_status"] == "schema_mismatch"
    assert _cache_finding(r_legacy_fallback).evidence_status == EvidenceStatus.UNKNOWN
    assert any("[cache_schema_mismatch]" in w for w in r_legacy_fallback.warnings)
    legacy_norm = _normalize_report(r_legacy_fallback.model_dump(mode="json"))
    legacy_norm["warnings"] = [
        w for w in legacy_norm["warnings"] if not w.startswith("[cache_schema_mismatch]")
    ]
    assert legacy_norm == _normalize_report(r_small_uncached.model_dump(mode="json"))

    # Manual context_key mimicking the suffix with default max_file_bytes cannot collide.
    colliding_svc = IntelligenceService(
        cache_dir=cache_dir,
        enable_cache=True,
        context_key=f"default|max_file_bytes={large_limit}",
    )
    r_collision_safe = colliding_svc.analyze_project("proj_h_limits", repo)
    assert _cache_finding(r_collision_safe).metadata["cache_status"] == "schema_mismatch"
    assert _cache_finding(r_collision_safe).evidence_status == EvidenceStatus.UNKNOWN


def test_pdf_and_docx_excluded_from_text_documentation_scanning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("# Demo\nMarkdown doc.\n", encoding="utf-8")
    (repo / "notes.txt").write_text("Plain text documentation.\n", encoding="utf-8")
    (repo / "guide.rst").write_text("Title\n=====\n", encoding="utf-8")
    binary_pdf = repo / "manual.pdf"
    binary_pdf.write_bytes(b"%PDF-1.4\x00\x01\x02binary")
    binary_docx = repo / "spec.docx"
    binary_docx.write_bytes(b"PK\x03\x04\x00\x00binarydocx")
    utf8_pdf = repo / "synthetic_utf8.pdf"
    utf8_pdf.write_text("%PDF-1.4\nstream\n(Hello CodeLens PDF) Tj\nendstream\n", encoding="utf-8")
    utf8_docx = repo / "UPPER.DOCX"
    utf8_docx.write_text("plain utf-8 content pretending to be docx\n", encoding="utf-8")

    # Even if shared SUPPORTED_DOC_EXTENSIONS includes .pdf/.docx (as in Development),
    # default scanner classifications keep them excluded.
    ext_map = scanner_mod._build_default_extension_classifications(
        {".md": "markdown", ".txt": "text", ".rst": "restructuredtext", ".pdf": "pdf", ".docx": "docx"}
    )
    assert ".pdf" not in ext_map
    assert ".docx" not in ext_map
    assert ext_map[".md"] == ("markdown", "documentation")
    assert ext_map[".txt"] == ("text", "documentation")
    assert ext_map[".rst"] == ("restructuredtext", "documentation")

    opened_paths: list[str] = []
    real_open = Path.open

    def _spy_open(self: Path, *args: Any, **kwargs: Any) -> Any:
        opened_paths.append(self.name)
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", _spy_open)

    scan = scanner_mod.scan_repository(repo)
    scanned_names = [f.filename for f in scan.files]
    assert scanned_names == ["README.md", "guide.rst", "notes.txt"]
    assert all(f.category == "documentation" for f in scan.files)

    skipped_by_name = {rec.filename: rec for rec in scan.skipped_files}
    for blocked_name in ("manual.pdf", "spec.docx", "synthetic_utf8.pdf", "UPPER.DOCX"):
        assert blocked_name in skipped_by_name
        assert skipped_by_name[blocked_name].reason == "unsupported_file"
        assert skipped_by_name[blocked_name].status == "skipped"
        assert blocked_name not in opened_paths

    # Verify IntelligenceService report counts and coverage remain accurate.
    report = IntelligenceService(cache_dir=tmp_path / "cache").analyze_project(
        "proj_h_docs", repo
    )
    assert report.file_count == 3
    assert report.total_lines == 8
    assert scan.total_discovered_files == 7
    assert _coverage_finding(report) is None
    assert not any("[scan_error]" in w for w in report.warnings)
    no_llm = next(f for f in report.findings if f.id.endswith(":intel:no_llm"))
    assert no_llm.metadata["unsupported_files_count"] == 4
    assert no_llm.metadata["excluded_files_count"] == 0
    assert no_llm.metadata["scanner_errors"] == 0
