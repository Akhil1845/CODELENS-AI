"""Focused unit tests for static Python dependency usage analysis."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from intelligence.discovery.dependencies import (
    ImportOrigin,
    PythonImportAnalyzer,
    SourceImport,
    UsageAnalysisWarning,
    UsageStatus,
    analyze_dependency_usage,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency


def _py_file(rel_path: str, content: Any) -> ScannedFile:
    text = content if isinstance(content, str) else ""
    line_count = text.count("\n") + (1 if text else 0)
    sf = ScannedFile(
        relative_path=rel_path,
        absolute_path=Path("/virtual") / rel_path,
        extension=".py",
        language="python",
        line_count=line_count,
        content=content,
    )
    return sf


def _dep(
    name: str,
    *,
    ecosystem: str = "python",
    group: str = "production",
    manifest_file: str = "requirements.txt",
    line_number: int | None = 1,
    version: str | None = ">=1.0",
    is_dynamic: bool = False,
) -> DeclaredDependency:
    return DeclaredDependency(
        name=name,
        version=version,
        manifest_file=manifest_file,
        line_number=line_number,
        ecosystem=ecosystem,
        group=group,
        is_dynamic=is_dynamic,
    )


def test_import_forms_aliases_multiple_and_nested_paths() -> None:
    src = _py_file(
        "app.py",
        "import yaml, json\n"
        "import requests as req\n"
        "import PIL.Image\n"
        "import sklearn.metrics\n"
        "from bs4 import BeautifulSoup as BS, Tag\n"
        "from dotenv import load_dotenv\n"
        "\n"
        "def run() -> None:\n"
        "    yaml.safe_load('{}')\n"
        "    req.get('https://example.com')\n"
        "    PIL.Image.new('RGB', (1, 1))\n"
        "    BS('<p/>', 'html.parser')\n"
        "    load_dotenv()\n",
    )
    deps = [
        _dep("PyYAML"),
        _dep("requests"),
        _dep("Pillow"),
        _dep("scikit-learn"),
        _dep("beautifulsoup4"),
        _dep("python-dotenv"),
    ]
    report = analyze_dependency_usage([src], deps)
    by_pkg = {r.package_name: r for r in report.dependencies}
    by_imp = {
        (imp.imported_module, imp.imported_symbol): imp for imp in report.observed_imports
    }

    assert by_imp[("yaml", None)].statement_type == "import"
    assert by_imp[("yaml", None)].bound_name == "yaml"
    assert by_imp[("yaml", None)].reference_count == 1
    assert by_imp[("json", None)].origin == ImportOrigin.STDLIB
    assert by_imp[("requests", None)].alias == "req"
    assert by_imp[("requests", None)].bound_name == "req"
    assert by_imp[("requests", None)].reference_count == 1
    assert by_imp[("PIL.Image", None)].reference_count == 1
    assert by_imp[("sklearn.metrics", None)].reference_count == 0
    assert by_imp[("bs4", "BeautifulSoup")].alias == "BS"
    assert by_imp[("bs4", "BeautifulSoup")].reference_count == 1
    assert by_imp[("bs4", "Tag")].reference_count == 0

    assert by_pkg["PyYAML"].status == UsageStatus.REFERENCED
    assert by_pkg["requests"].status == UsageStatus.REFERENCED
    assert by_pkg["Pillow"].status == UsageStatus.REFERENCED
    assert by_pkg["scikit-learn"].status == UsageStatus.IMPORTED_NOT_REFERENCED
    assert by_pkg["beautifulsoup4"].status == UsageStatus.REFERENCED
    assert by_pkg["python-dotenv"].status == UsageStatus.REFERENCED
    assert report.undeclared_third_party_imports == []


def test_dotted_sibling_imports_do_not_cross_count() -> None:
    src = _py_file(
        "app.py",
        "import pydantic.fields\n"
        "import pydantic.types\n"
        "x = pydantic.fields.Field\n",
    )
    report = analyze_dependency_usage([src], [_dep("pydantic")])
    by_mod = {imp.imported_module: imp for imp in report.observed_imports}
    assert by_mod["pydantic.fields"].reference_count == 1
    assert by_mod["pydantic.types"].reference_count == 0
    assert report.dependencies[0].status == UsageStatus.REFERENCED


def test_star_import_classified_as_imported_indeterminate() -> None:
    src = _py_file("app.py", "from click import *\n")
    report = analyze_dependency_usage([src], [_dep("click")])
    rec = report.dependencies[0]
    assert rec.status == UsageStatus.IMPORTED
    assert rec.total_references is None
    assert rec.matched_imports[0].imported_symbol == "*"


def test_relative_stdlib_and_internal_imports_are_excluded_from_third_party() -> None:
    files = [
        _py_file(
            "mypkg/service.py",
            "import os\n"
            "from pathlib import Path\n"
            "from . import helpers\n"
            "from ..shared_util import clean\n"
            "from mypkg.models import Item\n"
            "from helper_top import run_helper\n"
            "import httpx\n"
            "httpx.get('https://example.com')\n",
        ),
        _py_file("mypkg/helpers.py", "VALUE = 1\n"),
        _py_file("mypkg/models.py", "class Item: pass\n"),
        _py_file("src/core_lib/engine.py", "import orjson\n"),
        _py_file("helper_top.py", "def run_helper(): return 1\n"),
    ]
    report = analyze_dependency_usage(files, [_dep("httpx")])
    origins = {(i.imported_module, i.imported_symbol): i.origin for i in report.observed_imports}

    assert origins[("os", None)] == ImportOrigin.STDLIB
    assert origins[("pathlib", "Path")] == ImportOrigin.STDLIB
    assert origins[(".", "helpers")] == ImportOrigin.RELATIVE
    assert origins[("..shared_util", "clean")] == ImportOrigin.RELATIVE
    assert origins[("mypkg.models", "Item")] == ImportOrigin.INTERNAL
    assert origins[("helper_top", "run_helper")] == ImportOrigin.INTERNAL
    assert origins[("httpx", None)] == ImportOrigin.THIRD_PARTY
    assert "mypkg" in report.internal_modules
    assert "core_lib" in report.internal_modules

    undeclared_mods = [imp.top_level_module for imp in report.undeclared_third_party_imports]
    assert undeclared_mods == ["orjson"]


def test_package_name_to_module_mappings_and_no_guessing() -> None:
    src = _py_file(
        "vision.py",
        "import cv2\n"
        "import dateutil.parser\n"
        "from pydantic_settings import BaseSettings\n"
        "import psycopg\n"
        "cv2.imread('a.png')\n"
        "dateutil.parser.parse('2026-01-01')\n"
        "BaseSettings()\n"
        "psycopg.connect('dsn')\n",
    )
    deps = [
        _dep("opencv-python"),
        _dep("python-dateutil"),
        _dep("pydantic-settings"),
        _dep("psycopg"),
        _dep("unknown-custom-pkg"),
    ]
    report = analyze_dependency_usage([src], deps)
    by_pkg = {r.package_name: r for r in report.dependencies}

    assert by_pkg["opencv-python"].status == UsageStatus.REFERENCED
    assert by_pkg["python-dateutil"].status == UsageStatus.REFERENCED
    assert by_pkg["pydantic-settings"].status == UsageStatus.REFERENCED
    assert by_pkg["psycopg"].status == UsageStatus.REFERENCED
    # Unmapped packages are marked UNKNOWN rather than guessing via replace("-", "_").
    assert by_pkg["unknown-custom-pkg"].status == UsageStatus.UNKNOWN
    assert by_pkg["unknown-custom-pkg"].candidate_modules == ()
    assert by_pkg["unknown-custom-pkg"].is_ambiguous is True


def test_declared_not_observed_never_labelled_unused_and_multi_file_counts() -> None:
    files = [
        _py_file("a.py", "import redis\nclient = redis.Redis()\n"),
        _py_file("b.py", "from redis import Redis\nr = Redis()\nr2 = Redis()\n"),
    ]
    report = analyze_dependency_usage(files, [_dep("redis"), _dep("celery")])
    by_pkg = {r.package_name: r for r in report.dependencies}

    assert by_pkg["redis"].status == UsageStatus.REFERENCED
    assert by_pkg["redis"].importing_files == ["a.py", "b.py"]
    assert by_pkg["redis"].total_references == 3

    assert by_pkg["celery"].status == UsageStatus.NOT_OBSERVED
    assert "does not prove" in by_pkg["celery"].notes.lower()
    assert "unused" in by_pkg["celery"].notes.lower()
    assert "runtime execution is not verified" in by_pkg["redis"].notes.lower()


def test_ambiguous_namespace_and_shared_provider_mappings() -> None:
    src = _py_file("app.py", "import cv2\nimg = cv2.imread('x.png')\n")
    deps = [
        _dep("opencv-python"),
        _dep("opencv-python-headless"),
        _dep("google"),
    ]
    report = analyze_dependency_usage([src], deps)
    by_pkg = {r.package_name: r for r in report.dependencies}

    assert by_pkg["opencv-python"].status == UsageStatus.UNKNOWN
    assert by_pkg["opencv-python"].is_ambiguous is True
    assert len(by_pkg["opencv-python"].matched_imports) == 1
    assert by_pkg["opencv-python-headless"].status == UsageStatus.UNKNOWN
    assert by_pkg["opencv-python-headless"].is_ambiguous is True
    assert by_pkg["google"].status == UsageStatus.UNKNOWN
    assert by_pkg["google"].detection_method == "mapping_ambiguous"
    assert any(w.code == "ambiguous_mapping" for w in report.warnings)


def test_syntax_error_invalid_source_and_secret_non_leakage() -> None:
    fake_cred = "sk-SHOULD_NEVER_APPEAR_IN_EVIDENCE_99999"
    bad_syntax = _py_file(
        "broken.py",
        f'API_VALUE = "{fake_cred}\n',  # intentional unclosed string syntax error
    )
    good_file = _py_file(
        "good.py",
        f'import httpx\nCLIENT_VAL = "{fake_cred}"\nhttpx.get("https://example.com")\n',
    )
    invalid_content = _py_file("missing.py", None)

    report = analyze_dependency_usage(
        [bad_syntax, good_file, invalid_content],
        [_dep("httpx"), _dep("redis")],
    )
    by_pkg = {r.package_name: r for r in report.dependencies}

    assert report.files_analyzed == 1
    assert report.files_failed == 2
    # Positive import in valid file still confirmed.
    assert by_pkg["httpx"].status == UsageStatus.REFERENCED
    # Absence cannot be trusted while syntax/source failures exist.
    assert by_pkg["redis"].status == UsageStatus.UNKNOWN

    warning_codes = {w.file_path: w.code for w in report.warnings}
    assert warning_codes["broken.py"] == "syntax_error"
    assert warning_codes["missing.py"] == "invalid_source"

    serialized = " ".join(
        [
            *(f"{w.file_path} {w.code} {w.message}" for w in report.warnings),
            *(str(imp) for imp in report.observed_imports),
            *(f"{r.package_name} {r.notes}" for r in report.dependencies),
        ]
    )
    assert fake_cred not in serialized


def test_non_python_dependency_stays_declared_and_empty_python_sources_unknown() -> None:
    deps = [
        _dep("react", ecosystem="npm", manifest_file="package.json"),
        _dep("fastapi", ecosystem="python", manifest_file="requirements.txt"),
    ]
    report = analyze_dependency_usage([], deps)
    by_pkg = {r.package_name: r for r in report.dependencies}
    assert by_pkg["react"].status == UsageStatus.DECLARED
    assert by_pkg["fastapi"].status == UsageStatus.UNKNOWN
    assert report.summary_counts == {"declared": 1, "unknown": 1}


def test_dotted_namespace_mapping_matches_exact_subpackage() -> None:
    src = _py_file(
        "llm.py",
        "from google import genai\n"
        "client = genai.Client()\n",
    )
    report = analyze_dependency_usage(
        [src],
        [_dep("google-genai"), _dep("protobuf")],
    )
    by_pkg = {r.package_name: r for r in report.dependencies}
    assert by_pkg["google-genai"].status == UsageStatus.REFERENCED
    assert by_pkg["protobuf"].status == UsageStatus.NOT_OBSERVED


def test_dotted_siblings_bare_root_nested_and_aliased_reference_attribution() -> None:
    custom_map = {
        "pkg-alpha": ("pkg",),
        "deep-pkg": ("a",),
        "alias-pkg": ("apkg",),
        "root-only-pkg": ("rpkg",),
        "mix-pkg": ("mpkg",),
    }
    files = [
        # 1. Two siblings + bare root + only pkg.a accessed (no double count, pkg.b indeterminate).
        _py_file(
            "case_bare_and_one.py",
            "import pkg.a\n"
            "import pkg.b\n"
            "use_pkg(pkg)\n"
            "pkg.a.run()\n",
        ),
        # 2. Only one sibling accessed without bare root.
        _py_file(
            "case_one_only.py",
            "import pkg.c\n"
            "import pkg.d\n"
            "pkg.c.go()\n",
        ),
        # 3. Both siblings accessed.
        _py_file(
            "case_both.py",
            "import pkg.e\n"
            "import pkg.f\n"
            "pkg.e.one()\n"
            "pkg.f.two()\n",
        ),
        # 4. Nested dotted import a.b.c -> a.b.c.function() counted once.
        _py_file(
            "case_nested.py",
            "import a.b.c\n"
            "a.b.c.function()\n",
        ),
        # 5. Aliased dotted imports.
        _py_file(
            "case_alias.py",
            "import apkg.a as pa\n"
            "import apkg.b as pb\n"
            "pa.run()\n",
        ),
        # 6. Package-level bare reference without submodule access -> IMPORTED (indeterminate).
        _py_file(
            "case_root_only.py",
            "import rpkg.sub\n"
            "pass_through(rpkg)\n",
        ),
        # 7. Plain root import + dotted sibling import coexisting without double counting.
        _py_file(
            "case_mixed_root.py",
            "import mpkg\n"
            "import mpkg.sub\n"
            "use_root(mpkg)\n"
            "mpkg.sub.call()\n",
        ),
    ]
    deps = [
        _dep("pkg-alpha"),
        _dep("deep-pkg"),
        _dep("alias-pkg"),
        _dep("root-only-pkg"),
        _dep("mix-pkg"),
    ]
    report = analyze_dependency_usage(files, deps, package_module_map=custom_map)
    by_file_mod = {(i.file_path, i.imported_module): i for i in report.observed_imports}
    by_pkg = {r.package_name: r for r in report.dependencies}

    # Case 1
    assert by_file_mod[("case_bare_and_one.py", "pkg.a")].reference_count == 1
    assert by_file_mod[("case_bare_and_one.py", "pkg.b")].reference_count is None
    # Case 2
    assert by_file_mod[("case_one_only.py", "pkg.c")].reference_count == 1
    assert by_file_mod[("case_one_only.py", "pkg.d")].reference_count == 0
    # Case 3
    assert by_file_mod[("case_both.py", "pkg.e")].reference_count == 1
    assert by_file_mod[("case_both.py", "pkg.f")].reference_count == 1
    # Total for pkg-alpha = 1 + 1 + 1 + 1 = 4 (bare root NOT distributed or double-counted).
    assert by_pkg["pkg-alpha"].status == UsageStatus.REFERENCED
    assert by_pkg["pkg-alpha"].total_references == 4
    # Case 4
    assert by_file_mod[("case_nested.py", "a.b.c")].reference_count == 1
    assert by_pkg["deep-pkg"].total_references == 1
    # Case 5
    assert by_file_mod[("case_alias.py", "apkg.a")].reference_count == 1
    assert by_file_mod[("case_alias.py", "apkg.b")].reference_count == 0
    assert by_pkg["alias-pkg"].total_references == 1
    # Case 6: honest IMPORTED rather than falsely REFERENCED.
    assert by_file_mod[("case_root_only.py", "rpkg.sub")].reference_count is None
    assert by_pkg["root-only-pkg"].status == UsageStatus.IMPORTED
    assert by_pkg["root-only-pkg"].total_references is None
    # Case 7: plain root owns bare load, dotted sibling owns mpkg.sub.call().
    assert by_file_mod[("case_mixed_root.py", "mpkg")].reference_count == 1
    assert by_file_mod[("case_mixed_root.py", "mpkg.sub")].reference_count == 1
    assert by_pkg["mix-pkg"].total_references == 2


def test_shared_module_ambiguity_only_for_matched_module_and_caller_override() -> None:
    mapping = {
        "pkg-a": ("mod_a", "mod_shared"),
        "pkg-b": ("mod_shared",),
        "pkg-c": ("mod_shared",),
    }

    # Case 1: Only non-shared "mod_a" is imported -> pkg-a is NOT ambiguous!
    res_unique = analyze_dependency_usage(
        [_py_file("app.py", "import mod_a\nmod_a.run()\n")],
        [_dep("pkg-a"), _dep("pkg-b")],
        package_module_map=mapping,
    )
    by_unique = {r.package_name: r for r in res_unique.dependencies}
    assert by_unique["pkg-a"].status == UsageStatus.REFERENCED
    assert by_unique["pkg-a"].is_ambiguous is False
    assert by_unique["pkg-b"].status == UsageStatus.NOT_OBSERVED

    # Case 2: Shared "mod_shared" IS imported -> genuinely ambiguous for all providers.
    res_shared = analyze_dependency_usage(
        [_py_file("app.py", "import mod_shared\nmod_shared.call()\n")],
        [_dep("pkg-a"), _dep("pkg-b"), _dep("pkg-c")],
        package_module_map=mapping,
    )
    by_shared = {r.package_name: r for r in res_shared.dependencies}
    for name in ("pkg-a", "pkg-b", "pkg-c"):
        assert by_shared[name].status == UsageStatus.UNKNOWN
        assert by_shared[name].detection_method == "mapping_ambiguous"
        assert by_shared[name].is_ambiguous is True
        assert len(by_shared[name].matched_imports) == 1

    # Case 3: Caller override unlocks an entry in AMBIGUOUS_NAMESPACE_PACKAGES;
    # non-overridden namespace packages remain ambiguous.
    res_override = analyze_dependency_usage(
        [_py_file("cloud.py", "from google.cloud import storage\nstorage.Client()\n")],
        [_dep("google"), _dep("azure")],
        package_module_map={"google": ("google.cloud.storage",)},
    )
    by_override = {r.package_name: r for r in res_override.dependencies}
    assert by_override["google"].status == UsageStatus.REFERENCED
    assert by_override["google"].is_ambiguous is False
    assert by_override["azure"].status == UsageStatus.UNKNOWN
    assert by_override["azure"].detection_method == "mapping_ambiguous"
    assert by_override["azure"].is_ambiguous is True


def test_custom_language_analyzer_protocol_isolation_and_extensibility() -> None:
    class _StubNpmAnalyzer:
        ecosystem = "npm"
        detection_method = "stub_npm_analyzer"

        def __init__(self, *, skip_resolution: bool = False) -> None:
            self.received_paths: list[str] = []
            self.skip_resolution = skip_resolution

        def supports_file(self, scanned_file: ScannedFile) -> bool:
            return scanned_file.extension in {".js", ".ts"}

        def discover_internal_roots(
            self, scanned_files: list[ScannedFile]
        ) -> frozenset[str]:
            return frozenset({"./local"})

        def analyze_file(
            self,
            scanned_file: ScannedFile,
            internal_roots: frozenset[str],
        ) -> tuple[list[SourceImport], list[UsageAnalysisWarning], bool]:
            self.received_paths.append(scanned_file.relative_path)
            if "SYNTAX_FAIL" in scanned_file.content:
                return (
                    [],
                    [
                        UsageAnalysisWarning(
                            file_path=scanned_file.relative_path,
                            line_number=1,
                            code="syntax_error",
                            message="Simulated JS parse error.",
                        )
                    ],
                    False,
                )
            imports: list[SourceImport] = []
            if "react" in scanned_file.content:
                imports.append(
                    SourceImport(
                        file_path=scanned_file.relative_path,
                        line_number=1,
                        statement_type="import",
                        imported_module="react",
                        top_level_module="react",
                        imported_symbol="useState",
                        bound_name="useState",
                        alias=None,
                        reference_count=1,
                        origin=ImportOrigin.THIRD_PARTY,
                        detection_method=self.detection_method,
                    )
                )
            return imports, [], True

        def resolve_candidate_modules(
            self,
            normalized_name: str,
            *,
            package_module_map: Mapping[str, tuple[str, ...]] | None = None,
        ) -> tuple[tuple[str, ...], str, bool]:
            if self.skip_resolution:
                return (), "not_analyzed_ecosystem", False
            return (normalized_name,), "stub_mapping", False

        def import_matches_module(
            self, imp: SourceImport, candidate_module: str
        ) -> bool:
            return imp.top_level_module == candidate_module

    js_file = ScannedFile(
        relative_path="web/app.ts",
        absolute_path=Path("/virtual/web/app.ts"),
        extension=".ts",
        language="typescript",
        line_count=1,
        content="import { useState } from 'react';",
    )
    broken_py = _py_file("broken.py", "def bad(:\n")
    deps = [
        _dep("react", ecosystem="npm", manifest_file="package.json"),
        _dep("axios", ecosystem="npm", manifest_file="package.json"),
        _dep("redis", ecosystem="python", manifest_file="requirements.txt"),
    ]

    # Python syntax error must NOT affect npm results; stub receives only .ts files.
    npm_stub = _StubNpmAnalyzer()
    report = analyze_dependency_usage(
        [js_file, broken_py],
        deps,
        analyzers=(PythonImportAnalyzer(), npm_stub),
    )
    assert npm_stub.received_paths == ["web/app.ts"]
    by_pkg = {r.package_name: r for r in report.dependencies}
    assert by_pkg["react"].status == UsageStatus.REFERENCED
    assert by_pkg["react"].detection_method == "stub_npm_analyzer"
    assert by_pkg["axios"].status == UsageStatus.NOT_OBSERVED
    # Python dep stays UNKNOWN because broken.py failed AST parsing.
    assert by_pkg["redis"].status == UsageStatus.UNKNOWN

    # If the analyzer reports not_analyzed_ecosystem, deps stay DECLARED (never NOT_OBSERVED).
    unprocessed_stub = _StubNpmAnalyzer(skip_resolution=True)
    res_unproc = analyze_dependency_usage(
        [js_file],
        [_dep("axios", ecosystem="npm", manifest_file="package.json")],
        analyzers=(unprocessed_stub,),
    )
    assert res_unproc.dependencies[0].status == UsageStatus.DECLARED
    assert res_unproc.dependencies[0].detection_method == "not_analyzed_ecosystem"

    # When an npm file fails parsing, unmatched npm deps become UNKNOWN while Python stays unaffected.
    broken_js = ScannedFile(
        relative_path="web/broken.js",
        absolute_path=Path("/virtual/web/broken.js"),
        extension=".js",
        language="javascript",
        line_count=1,
        content="SYNTAX_FAIL",
    )
    good_py = _py_file("ok.py", "import yaml\nyaml.safe_load('{}')\n")
    res_js_fail = analyze_dependency_usage(
        [broken_js, good_py],
        [
            _dep("axios", ecosystem="npm", manifest_file="package.json"),
            _dep("PyYAML", ecosystem="python", manifest_file="requirements.txt"),
            _dep("celery", ecosystem="python", manifest_file="requirements.txt"),
        ],
        analyzers=(PythonImportAnalyzer(), _StubNpmAnalyzer()),
    )
    by_js_fail = {r.package_name: r for r in res_js_fail.dependencies}
    assert by_js_fail["axios"].status == UsageStatus.UNKNOWN
    assert by_js_fail["PyYAML"].status == UsageStatus.REFERENCED
    assert by_js_fail["celery"].status == UsageStatus.NOT_OBSERVED


def test_nested_overlapping_dotted_imports_attribute_most_specific_prefix() -> None:
    files = [
        _py_file(
            "exact.py",
            "import pkg.a\n"
            "import pkg.a.b\n"
            "pkg.a.b.fn()\n",
        ),
        _py_file(
            "mixed_levels.py",
            "import pkg\n"
            "import pkg.a\n"
            "import pkg.a.b\n"
            "pkg.a.b.fn()\n"
            "pkg.a.b.other()\n"
            "pkg.a.helper()\n",
        ),
        _py_file(
            "with_bare_root.py",
            "import pkg.a\n"
            "import pkg.a.b\n"
            "pkg.a.b.fn()\n"
            "use_pkg(pkg)\n",
        ),
    ]
    report = analyze_dependency_usage(
        files,
        [_dep("pkg-alpha")],
        package_module_map={"pkg-alpha": ("pkg",)},
    )
    by_file_mod = {(i.file_path, i.imported_module): i for i in report.observed_imports}
    rec = report.dependencies[0]

    # Exact prompt case: single call attributed only to pkg.a.b, never doubled onto pkg.a.
    assert by_file_mod[("exact.py", "pkg.a")].reference_count == 0
    assert by_file_mod[("exact.py", "pkg.a.b")].reference_count == 1
    # Multi-level case: each access attributed exactly once to its most specific prefix.
    assert by_file_mod[("mixed_levels.py", "pkg")].reference_count == 0
    assert by_file_mod[("mixed_levels.py", "pkg.a")].reference_count == 1
    assert by_file_mod[("mixed_levels.py", "pkg.a.b")].reference_count == 2
    # Conservative case: bare root load leaves unmatched pkg.a indeterminate (None).
    assert by_file_mod[("with_bare_root.py", "pkg.a")].reference_count is None
    assert by_file_mod[("with_bare_root.py", "pkg.a.b")].reference_count == 1

    assert rec.status == UsageStatus.REFERENCED
    assert rec.total_references == 5


def test_duplicate_imports_preserve_line_evidence_without_multiplying_counts() -> None:
    src = _py_file(
        "dup.py",
        "import yaml\n"
        "import yaml\n"
        "yaml.safe_load(data)\n",
    )
    report = analyze_dependency_usage([src], [_dep("PyYAML")])
    rec = report.dependencies[0]

    assert len(rec.matched_imports) == 2
    assert [imp.line_number for imp in rec.matched_imports] == [1, 2]
    assert [imp.reference_count for imp in rec.matched_imports] == [1, 0]
    assert rec.status == UsageStatus.REFERENCED
    assert rec.total_references == 1
    assert sum(imp.reference_count or 0 for imp in report.observed_imports) == 1

    # Also verify indeterminate duplicate imports stay None (not coerced to 0).
    indet = _py_file(
        "dup_indet.py",
        "import pkg.a\n"
        "import pkg.a\n"
        "import pkg.b\n"
        "use_pkg(pkg)\n",
    )
    indet_report = analyze_dependency_usage(
        [indet],
        [_dep("pkg-alpha")],
        package_module_map={"pkg-alpha": ("pkg",)},
    )
    pkg_a_lines = [
        imp for imp in indet_report.observed_imports if imp.imported_module == "pkg.a"
    ]
    assert [imp.line_number for imp in pkg_a_lines] == [1, 2]
    assert [imp.reference_count for imp in pkg_a_lines] == [None, None]
    assert indet_report.dependencies[0].status == UsageStatus.IMPORTED
    assert indet_report.dependencies[0].total_references is None


def test_attribute_store_and_delete_targets_are_not_counted_as_reads() -> None:
    files = [
        _py_file(
            "assign_sibling.py",
            "import pkg.a\n"
            "import pkg.b\n"
            "pkg.a = 1\n",
        ),
        _py_file(
            "delete_sibling.py",
            "import pkg.a\n"
            "import pkg.b\n"
            "del pkg.a\n",
        ),
        _py_file(
            "root_plus_store.py",
            "import pkg\n"
            "import pkg.a\n"
            "pkg.a = 1\n"
            "del pkg.a\n",
        ),
        _py_file(
            "nested_store.py",
            "import pkg.a\n"
            "import pkg.a.b\n"
            "pkg.a.b = 1\n",
        ),
    ]
    report = analyze_dependency_usage(
        files,
        [_dep("pkg-alpha")],
        package_module_map={"pkg-alpha": ("pkg",)},
    )
    by_file_mod = {(i.file_path, i.imported_module): i for i in report.observed_imports}
    rec = report.dependencies[0]

    assert by_file_mod[("assign_sibling.py", "pkg.a")].reference_count == 0
    assert by_file_mod[("assign_sibling.py", "pkg.b")].reference_count == 0
    assert by_file_mod[("delete_sibling.py", "pkg.a")].reference_count == 0
    assert by_file_mod[("delete_sibling.py", "pkg.b")].reference_count == 0
    assert by_file_mod[("root_plus_store.py", "pkg")].reference_count == 0
    assert by_file_mod[("root_plus_store.py", "pkg.a")].reference_count == 0
    assert by_file_mod[("nested_store.py", "pkg.a")].reference_count == 0
    assert by_file_mod[("nested_store.py", "pkg.a.b")].reference_count == 0

    assert rec.status == UsageStatus.IMPORTED_NOT_REFERENCED
    assert rec.total_references == 0


def test_unresolved_group_dependency_does_not_create_false_ambiguity() -> None:
    src = _py_file("app.py", "import httpx\nhttpx.get('https://example.com')\n")
    valid_dep = _dep("httpx", group="production", is_dynamic=False)
    unresolved_dep = _dep("httpx", group="unresolved", is_dynamic=False)
    # Give unresolved dep a distinct normalized package name mapping to the same module.
    distinct_unresolved = _dep("httpx-unresolved", group="unresolved", is_dynamic=False)

    report = analyze_dependency_usage(
        [src],
        [valid_dep, unresolved_dep, distinct_unresolved],
        package_module_map={"httpx-unresolved": ("httpx",)},
    )
    assert report.dependencies[0].status == UsageStatus.REFERENCED
    assert report.dependencies[0].is_ambiguous is False
    assert report.dependencies[0].total_references == 1
    assert report.dependencies[1].status == UsageStatus.UNKNOWN
    assert report.dependencies[1].is_ambiguous is True
    assert report.dependencies[2].status == UsageStatus.UNKNOWN
    assert report.dependencies[2].is_ambiguous is True
    assert [w.code for w in report.warnings] == ["dynamic_dependency", "dynamic_dependency"]


def test_custom_analyzer_ambiguous_empty_candidates_is_unknown_and_map_is_python_only() -> None:
    class _AmbiguousCustomAnalyzer:
        ecosystem = "custom"
        detection_method = "custom_ast"

        def __init__(self) -> None:
            self.received_maps: list[Mapping[str, tuple[str, ...]] | None] = []

        def supports_file(self, scanned_file: ScannedFile) -> bool:
            return scanned_file.extension == ".cst"

        def discover_internal_roots(
            self, scanned_files: list[ScannedFile]
        ) -> frozenset[str]:
            return frozenset()

        def analyze_file(
            self,
            scanned_file: ScannedFile,
            internal_roots: frozenset[str],
        ) -> tuple[list[SourceImport], list[UsageAnalysisWarning], bool]:
            return [], [], True

        def resolve_candidate_modules(
            self,
            normalized_name: str,
            *,
            package_module_map: Mapping[str, tuple[str, ...]] | None = None,
        ) -> tuple[tuple[str, ...], str, bool]:
            self.received_maps.append(package_module_map)
            return (), "custom_unresolved_kind", True

        def import_matches_module(
            self, imp: SourceImport, candidate_module: str
        ) -> bool:
            return False

    cst_file = ScannedFile(
        relative_path="mod.cst",
        absolute_path=Path("/virtual/mod.cst"),
        extension=".cst",
        language="custom",
        line_count=1,
        content="use widget;",
    )
    py_file = _py_file("app.py", "import yaml\nyaml.safe_load('{}')\n")
    custom_analyzer = _AmbiguousCustomAnalyzer()
    caller_map = {"PyYAML": ("yaml",), "widget": ("widget_mod",)}

    report = analyze_dependency_usage(
        [cst_file, py_file],
        [
            _dep("widget", ecosystem="custom", manifest_file="custom.manifest"),
            _dep("PyYAML", ecosystem="python", manifest_file="requirements.txt"),
        ],
        package_module_map=caller_map,
        analyzers=(PythonImportAnalyzer(), custom_analyzer),
    )
    by_pkg = {r.package_name: r for r in report.dependencies}

    # Custom kind with empty candidates and is_ambig=True must never become NOT_OBSERVED.
    assert by_pkg["widget"].status == UsageStatus.UNKNOWN
    assert by_pkg["widget"].detection_method == "custom_unresolved_kind"
    assert by_pkg["widget"].is_ambiguous is True
    assert by_pkg["widget"].candidate_modules == ()
    assert any(w.code == "ambiguous_mapping" for w in report.warnings)

    # package_module_map applies only to Python and is not passed to non-Python analyzers.
    assert custom_analyzer.received_maps == [None]
    assert by_pkg["PyYAML"].status == UsageStatus.REFERENCED


def test_package_module_map_filters_blank_and_whitespace_module_names() -> None:
    src = _py_file(
        "cloud.py",
        "from google.cloud import storage\n"
        "storage.Client()\n",
    )
    report = analyze_dependency_usage(
        [src],
        [_dep("google"), _dep("requests"), _dep("pydantic")],
        package_module_map={
            "google": ("", "   ", " google.cloud.storage ", "\t"),
            "requests": ("",),
            "pydantic": ("   ", "\n"),
        },
    )
    by_pkg = {r.package_name: r for r in report.dependencies}

    assert by_pkg["google"].candidate_modules == ("google.cloud.storage",)
    assert by_pkg["google"].status == UsageStatus.REFERENCED
    assert by_pkg["google"].is_ambiguous is False

    for name in ("requests", "pydantic"):
        assert by_pkg[name].candidate_modules == ()
        assert by_pkg[name].status == UsageStatus.UNKNOWN
        assert by_pkg[name].detection_method == "mapping_unknown"
        assert by_pkg[name].is_ambiguous is True

    warn_msgs = " ".join(w.message for w in report.warnings)
    assert "unmapped_package" in {w.code for w in report.warnings}
    assert "requests" in warn_msgs
    assert "pydantic" in warn_msgs


def test_duplicate_ecosystem_analyzers_raise_value_error() -> None:
    with pytest.raises(ValueError, match="Duplicate LanguageImportAnalyzer.*'python'"):
        analyze_dependency_usage(
            [],
            [],
            analyzers=(PythonImportAnalyzer(), PythonImportAnalyzer()),
        )
