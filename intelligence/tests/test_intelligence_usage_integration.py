"""Integration tests for Dependency Usage Analysis inside IntelligenceService."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from intelligence.discovery.dependencies import (
    MAX_IMPORT_EVIDENCE_PER_MATCH,
    DependencyUsageRecord,
    DependencyUsageReport,
    ImportOrigin,
    SourceImport,
    UsageStatus,
    detect_dependencies,
    merge_dependency_usage,
)
from intelligence.reports.builder import build_intelligence_findings
from intelligence.repository.scanner import scan_repository_files
from intelligence.scanners.manifest_parser import (
    DeclaredDependency,
    parse_manifests,
    to_dependency_matches,
)
from intelligence.service import IntelligenceService
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, IntelligenceReport, TechnologyMatch


def _by_name(matches: list[TechnologyMatch]) -> dict[str, TechnologyMatch]:
    return {m.name: m for m in matches}


def _summary_ev(match: TechnologyMatch) -> EvidenceItem:
    return next(ev for ev in match.evidence if ev.collector == "dependency_usage_summary")


def _import_evs(match: TechnologyMatch) -> list[EvidenceItem]:
    return [ev for ev in match.evidence if ev.collector == "dependency_usage_analyzer"]


def test_parse_manifests_called_once_per_analyze_project(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("fastapi==0.115.0\n", encoding="utf-8")
    (tmp_path / "app.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n",
        encoding="utf-8",
    )

    with patch(
        "intelligence.service.parse_manifests", wraps=parse_manifests
    ) as spy_parse:
        report = IntelligenceService().analyze_project("proj_single_parse", tmp_path)

    assert spy_parse.call_count == 1
    assert len(report.dependencies) == 1
    assert report.dependencies[0].status == EvidenceStatus.SOURCE_CONFIRMED


def test_all_six_usage_statuses_and_evidence_end_to_end(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text(
        "requests>=2.31\n"       # REFERENCED
        "click>=8.1\n"           # IMPORTED (wildcard)
        "PyYAML>=6.0\n"          # IMPORTED_NOT_REFERENCED
        "celery>=5.4\n"          # NOT_OBSERVED
        "mystery-unmapped>=1\n", # UNKNOWN
        encoding="utf-8",
    )
    (tmp_path / "package.json").write_text(
        json.dumps({"dependencies": {"react": "^18.2.0"}}),  # DECLARED
        encoding="utf-8",
    )
    (tmp_path / "app.py").write_text(
        "import requests\n"
        "from click import *\n"
        "import yaml\n"
        "import orjson\n"  # undeclared third-party import
        "\n"
        "def run() -> None:\n"
        "    requests.get('https://example.com')\n"
        "    orjson.dumps({})\n",
        encoding="utf-8",
    )

    report = IntelligenceService().analyze_project("proj_statuses", tmp_path)
    deps = _by_name(report.dependencies)

    expected = {
        "requests": ("referenced", EvidenceStatus.SOURCE_CONFIRMED),
        "click": ("imported", EvidenceStatus.SOURCE_CONFIRMED),
        "PyYAML": ("imported_not_referenced", EvidenceStatus.SOURCE_CONFIRMED),
        "celery": ("not_observed", EvidenceStatus.CONFIGURATION_CONFIRMED),
        "mystery-unmapped": ("unknown", EvidenceStatus.UNKNOWN),
        "react": ("declared", EvidenceStatus.CONFIGURATION_CONFIRMED),
    }
    for name, (usage_status, ev_status) in expected.items():
        match = deps[name]
        assert match.status == ev_status
        summary = _summary_ev(match)
        assert summary.details["usage_status"] == usage_status
        assert summary.snippet is None

    # Manifest evidence remains intact alongside import evidence with snippet=None.
    req_match = deps["requests"]
    manifest_evs = [ev for ev in req_match.evidence if ev.collector == "manifest_parser"]
    assert len(manifest_evs) == 1
    assert manifest_evs[0].file_path == "requirements.txt"
    assert manifest_evs[0].line_start == 1
    req_imports = _import_evs(req_match)
    assert len(req_imports) == 1
    assert req_imports[0].file_path == "app.py"
    assert req_imports[0].line_start == 1
    assert req_imports[0].line_end == 1
    assert req_imports[0].source == "app.py:1"
    assert req_imports[0].snippet is None
    assert req_imports[0].status == EvidenceStatus.SOURCE_CONFIRMED
    assert req_imports[0].details["imported_module"] == "requests"
    assert req_imports[0].details["reference_count"] == 1
    assert _summary_ev(req_match).details["total_references"] == 1

    # Cautious wording: neither NOT_OBSERVED nor IMPORTED_NOT_REFERENCED claims unused.
    assert "does not prove" in (deps["celery"].notes or "").lower()
    assert "unused" in (deps["celery"].notes or "").lower()
    assert "does not prove" in (deps["PyYAML"].notes or "").lower()
    assert "unused" in (deps["PyYAML"].notes or "").lower()

    # Aggregate usage data is preserved in the summary finding metadata and evidence JSON.
    summary_finding = next(
        f for f in report.findings if f.id == "proj_statuses:intel:dependency_usage_summary"
    )
    assert summary_finding.metadata["usage_counts"] == {
        "declared": 1,
        "imported": 1,
        "imported_not_referenced": 1,
        "not_observed": 1,
        "referenced": 1,
        "unknown": 1,
    }
    assert summary_finding.metadata["files_analyzed"] == 1
    assert summary_finding.metadata["files_failed"] == 0
    assert summary_finding.metadata["undeclared_third_party_count"] == 1
    assert summary_finding.metadata["undeclared_third_party_preview"][0]["imported_module"] == "orjson"
    assert "app" in summary_finding.metadata["internal_modules_preview"]
    assert summary_finding.evidence[0].details["undeclared_third_party_count"] == 1
    assert "not_observed" in summary_finding.description
    assert "imported_not_referenced" in summary_finding.description
    assert ":None" not in json.dumps(report.model_dump(mode="json"))


def test_dynamic_dependency_in_unsupported_ecosystem_stays_unknown(tmp_path: Path) -> None:
    (tmp_path / "build.gradle").write_text(
        'dependencies {\n'
        '    implementation("com.example:lib:$libVersion")\n'
        '    implementation("org.slf4j:slf4j-api:2.0.12")\n'
        '}\n',
        encoding="utf-8",
    )
    report = IntelligenceService().analyze_project("proj_gradle", tmp_path)
    deps = _by_name(report.dependencies)

    dyn = deps["com.example:lib"]
    assert dyn.status == EvidenceStatus.UNKNOWN
    assert _summary_ev(dyn).details["usage_status"] == "declared"
    assert _summary_ev(dyn).details["has_unresolved_declaration"] is True
    assert _summary_ev(dyn).details["is_ambiguous"] is True

    static_dep = deps["org.slf4j:slf4j-api"]
    assert static_dep.status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert _summary_ev(static_dep).details["usage_status"] == "declared"


def test_multiple_declarations_merge_preserving_manifest_and_confirmed_usage() -> None:
    decl_prod = DeclaredDependency(
        name="requests",
        version=">=2.31",
        manifest_file="requirements.txt",
        line_number=None,  # verify missing line never formats as ":None"
        ecosystem="python",
        group="production",
    )
    decl_opt = DeclaredDependency(
        name="requests",
        version=">=2.31",
        manifest_file="requirements.txt",
        line_number=5,
        ecosystem="python",
        group="optional",
    )
    decl_unresolved = DeclaredDependency(
        name="requests",
        version="${REQ_VER}",
        manifest_file="requirements.txt",
        line_number=9,
        ecosystem="python",
        group="unresolved",
        is_dynamic=True,
    )
    base_matches = to_dependency_matches([decl_prod, decl_opt, decl_unresolved])
    assert len(base_matches) == 1
    original_ev_snapshot = [ev.model_copy(deep=True) for ev in base_matches[0].evidence]

    shared_imp = SourceImport(
        file_path="client.py",
        line_number=3,
        statement_type="import",
        imported_module="requests",
        top_level_module="requests",
        imported_symbol=None,
        bound_name="requests",
        alias=None,
        reference_count=2,
        origin=ImportOrigin.THIRD_PARTY,
    )
    usage_report = DependencyUsageReport(
        dependencies=[
            DependencyUsageRecord(
                package_name="requests",
                normalized_name="requests",
                ecosystem="python",
                group="production",
                manifest_file="requirements.txt",
                manifest_line=None,
                version=">=2.31",
                candidate_modules=("requests",),
                status=UsageStatus.REFERENCED,
                matched_imports=[shared_imp],
                total_references=2,
                importing_files=["client.py"],
                confidence=0.95,
            ),
            DependencyUsageRecord(
                package_name="requests",
                normalized_name="requests",
                ecosystem="python",
                group="optional",
                manifest_file="requirements.txt",
                manifest_line=5,
                version=">=2.31",
                candidate_modules=("requests",),
                status=UsageStatus.REFERENCED,
                matched_imports=[shared_imp],
                total_references=2,
                importing_files=["client.py"],
                confidence=0.95,
            ),
            DependencyUsageRecord(
                package_name="requests",
                normalized_name="requests",
                ecosystem="python",
                group="unresolved",
                manifest_file="requirements.txt",
                manifest_line=9,
                version="${REQ_VER}",
                candidate_modules=("requests",),
                status=UsageStatus.UNKNOWN,
                is_ambiguous=True,
                confidence=0.0,
            ),
        ]
    )

    merged = merge_dependency_usage(base_matches, usage_report)
    assert len(merged) == 1
    # Purity: input base_matches was not mutated.
    assert base_matches[0].evidence == original_ev_snapshot

    match = merged[0]
    assert match.status == EvidenceStatus.SOURCE_CONFIRMED
    # All manifest evidence preserved verbatim.
    assert match.evidence[: len(original_ev_snapshot)] == original_ev_snapshot
    # Same SourceImport across two declarations is deduplicated and not double-counted.
    imp_evs = _import_evs(match)
    assert len(imp_evs) == 1
    assert imp_evs[0].snippet is None
    summary = _summary_ev(match)
    assert summary.source == "requirements.txt"
    assert ":None" not in summary.source
    assert summary.details["usage_status"] == "referenced"
    assert summary.details["total_references"] == 2
    assert summary.details["declaration_count"] == 3
    assert summary.details["has_unresolved_declaration"] is True
    assert summary.details["is_ambiguous"] is True
    assert "dynamic or unresolved" in (match.notes or "").lower()


def test_import_evidence_capped_without_truncating_aggregate_counts() -> None:
    decl = DeclaredDependency(
        name="httpx",
        version=">=0.27",
        manifest_file="requirements.txt",
        line_number=1,
        ecosystem="python",
    )
    base_matches = to_dependency_matches([decl])
    imports = [
        SourceImport(
            file_path=f"pkg/mod_{i:02d}.py",
            line_number=i + 1,
            statement_type="import",
            imported_module="httpx",
            top_level_module="httpx",
            imported_symbol=None,
            bound_name="httpx",
            alias=None,
            reference_count=2,
            origin=ImportOrigin.THIRD_PARTY,
        )
        for i in range(25)
    ]
    usage_report = DependencyUsageReport(
        dependencies=[
            DependencyUsageRecord(
                package_name="httpx",
                normalized_name="httpx",
                ecosystem="python",
                group="production",
                manifest_file="requirements.txt",
                manifest_line=1,
                version=">=0.27",
                candidate_modules=("httpx",),
                status=UsageStatus.REFERENCED,
                matched_imports=imports,
                total_references=50,
                importing_files=[imp.file_path for imp in imports],
                confidence=0.95,
            )
        ]
    )

    merged = merge_dependency_usage(base_matches, usage_report)
    match = merged[0]
    imp_evs = _import_evs(match)
    summary = _summary_ev(match)

    assert len(imp_evs) == MAX_IMPORT_EVIDENCE_PER_MATCH == 20
    assert all(ev.snippet is None for ev in imp_evs)
    assert summary.details["total_matched_imports"] == 25
    assert summary.details["total_references"] == 50
    assert summary.details["importing_file_count"] == 25
    assert len(summary.details["importing_files"]) == 25
    assert summary.details["evidence_truncated"] is True


def test_usage_analysis_failure_isolated_and_no_secret_leakage(tmp_path: Path) -> None:
    source_sentinel = "sk-SOURCE_SENTINEL_SHOULD_NOT_LEAK_777"
    exc_sentinel = "ghp_EXCEPTION_SENTINEL_SHOULD_NOT_LEAK_888"

    (tmp_path / "requirements.txt").write_text("fastapi==0.115.0\n", encoding="utf-8")
    (tmp_path / "app.py").write_text(
        f'from fastapi import FastAPI\nCONFIG_VAL = "{source_sentinel}"\napp = FastAPI()\n',
        encoding="utf-8",
    )

    with patch(
        "intelligence.service.analyze_dependency_usage",
        side_effect=RuntimeError(f"boom {exc_sentinel}"),
    ):
        report = IntelligenceService().analyze_project("proj_fail_iso", tmp_path)

    assert len(report.dependencies) == 1
    assert report.dependencies[0].name == "fastapi"
    assert report.dependencies[0].status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert (
        "Dependency usage analysis failed; retaining manifest-only dependency results."
        in report.warnings
    )
    serialized = json.dumps(report.model_dump(mode="json"))
    assert exc_sentinel not in serialized
    assert source_sentinel not in serialized

    # Also test normal path with a syntax error containing a sentinel value.
    (tmp_path / "broken.py").write_text(
        f'BAD_VAL = "{source_sentinel}\n',
        encoding="utf-8",
    )
    normal_report = IntelligenceService().analyze_project("proj_secret_src", tmp_path)
    normal_serialized = json.dumps(normal_report.model_dump(mode="json"))
    assert source_sentinel not in normal_serialized
    assert any("syntax_error" in w for w in normal_report.warnings)


def test_findings_bounded_and_existing_findings_and_compatibility_preserved(
    tmp_path: Path,
) -> None:
    unmapped = "\n".join(f"unknown-pkg-{i}>=1.0" for i in range(12))
    (tmp_path / "requirements.txt").write_text(f"fastapi==0.115.0\n{unmapped}\n", encoding="utf-8")
    (tmp_path / "app.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n",
        encoding="utf-8",
    )

    report = IntelligenceService().analyze_project("proj_bounded", tmp_path)
    # Existing findings remain intact.
    finding_ids = {f.id for f in report.findings}
    assert "proj_bounded:intel:no_llm" in finding_ids
    assert "proj_bounded:intel:no_agent" in finding_ids
    assert any(f.category == "framework" and "FastAPI" in f.title for f in report.findings)

    dep_findings = [f for f in report.findings if f.category == "dependency_usage"]
    # 1 summary finding + at most 5 notable dependency findings = max 6.
    assert len(dep_findings) == 6
    assert dep_findings[0].id == "proj_bounded:intel:dependency_usage_summary"
    assert dep_findings[0].metadata["ambiguous_or_unknown_count"] == 12

    # Round-trip Pydantic serialization compatibility.
    roundtripped = IntelligenceReport.model_validate(report.model_dump(mode="json"))
    assert roundtripped.project_id == report.project_id
    assert len(roundtripped.dependencies) == len(report.dependencies)

    # Existing public interfaces remain callable as before.
    scanned = scan_repository_files(tmp_path)
    assert len(detect_dependencies(scanned)) == 13
    standalone_findings = build_intelligence_findings(report)
    assert any(f.id == "proj_bounded:intel:dependency_usage_summary" for f in standalone_findings)
