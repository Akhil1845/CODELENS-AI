"""Tests for Phase D static testing framework and test-structure discovery."""

from __future__ import annotations

import json
from pathlib import Path

from intelligence.discovery.testing import analyze_testing_with_diagnostics
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency
from intelligence.service import IntelligenceService
from shared.enums import EvidenceStatus


def _sf(
    rel_path: str,
    content: str,
    *,
    category: str = "code",
    language: str = "python",
) -> ScannedFile:
    fname = rel_path.rsplit("/", 1)[-1]
    ext = f".{fname.rsplit('.', 1)[-1].lower()}" if "." in fname else ""
    return ScannedFile(
        relative_path=rel_path,
        absolute_path=Path(rel_path),
        filename=fname,
        extension=ext,
        language=language,
        category=category,
        size_bytes=len(content.encode("utf-8")),
        line_count=max(1, len(content.splitlines())),
        content=content,
        is_readable=True,
        scan_status="scanned",
    )


def _dep(name: str, ecosystem: str = "python", manifest: str = "requirements.txt", line: int = 1) -> DeclaredDependency:
    return DeclaredDependency(
        name=name,
        version=None,
        normalized_name=name.lower().replace("_", "-"),
        ecosystem=ecosystem,
        manifest_file=manifest,
        line_number=line,
        raw_declaration=name,
    )


def test_python_pytest_unittest_hypothesis_and_import_backed_links() -> None:
    src_service = _sf("app/billing.py", "def charge(amount: int) -> int:\n    return amount\n")
    src_unrelated = _sf("app/unrelated.py", "def noop() -> None:\n    pass\n")
    conftest = _sf(
        "tests/conftest.py",
        "import pytest\n\n@pytest.fixture\ndef sample_amount():\n    return 100\n",
    )
    py_test = _sf(
        "tests/test_billing.py",
        """
import pytest
import unittest
from hypothesis import given, strategies as st
from app.billing import charge

@pytest.mark.parametrize("amt", [1, 2])
def test_charge(amt):
    assert charge(amt) == amt

@given(st.integers())
def test_prop(x):
    assert isinstance(x, int)

class BillingCase(unittest.TestCase):
    def test_unit(self):
        self.assertEqual(charge(3), 3)
""",
    )
    # Filename matches unrelated.py, but it does NOT import app.unrelated.
    no_import_test = _sf(
        "tests/test_unrelated.py",
        "def test_standalone():\n    assert 1 == 1\n",
    )
    pytest_ini = _sf("pytest.ini", "[pytest]\naddopts = -q\n", category="config", language="config")
    coveragerc = _sf(".coveragerc", "[run]\nbranch = True\n", category="config", language="config")
    deps = [_dep("pytest"), _dep("pytest-cov"), _dep("nose2")]

    result = analyze_testing_with_diagnostics(
        [src_service, src_unrelated, conftest, py_test, no_import_test, pytest_ini, coveragerc],
        deps,
    )
    assert result.diagnostics.test_parse_errors == 0
    by_name = {m.name: m for m in result.matches}

    assert by_name["pytest"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["unittest"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Hypothesis"].status == EvidenceStatus.SOURCE_CONFIRMED
    # Declared in manifest only -> CONFIGURATION_CONFIRMED.
    assert by_name["nose2"].status == EvidenceStatus.CONFIGURATION_CONFIRMED

    struct = by_name["Test Structure & Coverage"]
    assert struct.status == EvidenceStatus.SOURCE_CONFIRMED
    det = struct.evidence[0].details
    assert det["runtime_verified"] is False
    assert det["test_file_count"] == 3
    assert det["fixture_count"] == 1
    assert det["parameterized_test_count"] == 1
    assert det["test_function_count"] == 4
    assert det["test_class_count"] == 1
    assert "pytest-cov" in det["coverage_tools"]
    assert "pytest.ini" in det["configuration_files"]
    assert ".coveragerc" in det["configuration_files"]

    links = det["test_source_relationships"]
    assert any(
        lk["test_file"] == "tests/test_billing.py"
        and lk["source_file"] == "app/billing.py"
        and lk["verification"] == "direct"
        for lk in links
    )
    assert all(lk["source_file"] != "app/unrelated.py" for lk in links)


def test_jsts_multi_ecosystem_and_script_secret_privacy() -> None:
    script_sentinel = "PKG_SCRIPT_CRED_887766"
    pkg_json = _sf(
        "package.json",
        json.dumps(
            {
                "name": "web",
                "scripts": {
                    "test": f"KEY={script_sentinel} vitest run",
                    "e2e": "playwright test",
                },
            }
        ),
        category="config",
        language="json",
    )
    vitest_spec = _sf(
        "src/app.test.ts",
        "import { describe, it, expect } from 'vitest';\ndescribe('app', () => { it('works', () => expect(1).toBe(1)); });\n",
        language="typescript",
    )
    cypress_spec = _sf(
        "cypress/e2e/home.spec.js",
        "import 'cypress';\ndescribe('home', () => { it('loads', () => cy.visit('/')); });\n",
        language="javascript",
    )
    node_test = _sf(
        "src/util.test.mjs",
        "import test from 'node:test';\ntest('ok', () => {});\n",
        language="javascript",
    )
    go_test = _sf(
        "pkg/calc_test.go",
        'package pkg\nimport "testing"\nfunc TestAdd(t *testing.T) {}\n',
        language="go",
    )
    rust_test = _sf(
        "src/lib.rs",
        "#[cfg(test)]\nmod tests {\n    #[test]\n    fn it_works() { assert_eq!(2 + 2, 4); }\n}\n",
        language="rust",
    )
    junit5_test = _sf(
        "src/test/java/AppTest.java",
        "import org.junit.jupiter.api.Test;\nclass AppTest { @Test void ok() {} }\n",
        language="java",
    )
    php_test = _sf(
        "tests/AppTest.php",
        "<?php\nuse PHPUnit\\Framework\\TestCase;\nclass AppTest extends TestCase {}\n",
        language="php",
    )
    ruby_spec = _sf(
        "spec/app_spec.rb",
        "RSpec.describe 'App' do\n  it 'works' do\n  end\nend\n",
        language="ruby",
    )
    # Comments alone must not trigger false positive Jest detection.
    comment_only = _sf(
        "src/comment.js",
        "// import { test } from 'jest';\n/* test('fake', () => {}); */\nexport const x = 1;\n",
        language="javascript",
    )
    deps = [_dep("jest", ecosystem="npm", manifest="package.json")]

    result = analyze_testing_with_diagnostics(
        [
            pkg_json,
            vitest_spec,
            cypress_spec,
            node_test,
            go_test,
            rust_test,
            junit5_test,
            php_test,
            ruby_spec,
            comment_only,
        ],
        deps,
    )
    by_name = {m.name: m for m in result.matches}
    assert by_name["Vitest"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Cypress"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Node.js Test Runner"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Go testing"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Rust test"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["JUnit 5"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["PHPUnit"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["RSpec"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert by_name["Playwright"].status == EvidenceStatus.CONFIGURATION_CONFIRMED
    # Jest only declared in package.json, NOT triggered by comment_only.
    assert by_name["Jest"].status == EvidenceStatus.CONFIGURATION_CONFIRMED

    serialized = json.dumps([m.model_dump(mode="json") for m in result.matches])
    assert script_sentinel not in serialized


def test_broken_test_file_emits_unknown_coverage_finding(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_broken.py").write_text("def test_oops(:\n    pass\n", encoding="utf-8")

    report = IntelligenceService().analyze_project("proj-test-err", tmp_path)
    cov = next(f for f in report.findings if f.id.endswith(":intel:analysis_coverage"))
    assert cov.evidence_status == EvidenceStatus.UNKNOWN
    assert cov.metadata["test_parse_errors"] == 1
    assert "tests/test_broken.py" in cov.metadata["test_error_files"]
    struct = next(m for m in report.frameworks if m.category == "test_structure")
    assert struct.status == EvidenceStatus.UNKNOWN
    assert any("[test_error] tests/test_broken.py:" in w for w in report.warnings)


def test_broken_python_file_without_tests_emits_unknown_no_tests_finding(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("def broken(:\n    pass\n", encoding="utf-8")

    report = IntelligenceService().analyze_project("proj-py-err", tmp_path)
    no_tests = next(f for f in report.findings if f.id.endswith(":intel:no_tests"))
    assert no_tests.evidence_status == EvidenceStatus.UNKNOWN
    assert no_tests.metadata["python_parse_errors"] == 1


def test_no_tests_repository_emits_not_detected(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("def greet() -> str:\n    return 'hi'\n", encoding="utf-8")

    report = IntelligenceService().analyze_project("proj-no-tests", tmp_path)
    no_tests = next(f for f in report.findings if f.id.endswith(":intel:no_tests"))
    assert no_tests.evidence_status == EvidenceStatus.NOT_DETECTED
