"""Static testing framework and repository test-structure discovery (Phase D).

Strictly static analysis:
    - Never executes tests, Playwright browsers, dev servers, or package scripts.
    - Never retains raw package.json script bodies that may contain credentials.
    - Infers test-to-source mappings strictly from verified imports/references,
      never solely from matching filenames.
    - Emits bounded metadata with explicit truncation flags and
      ``runtime_verified: False``.
"""

from __future__ import annotations

import ast
import json
import re
import tomllib
from dataclasses import dataclass, field
from typing import Any

from intelligence.detectors.pattern_matcher import _filter_non_python_lines
from intelligence.discovery.agents.scope import dotted_name
from intelligence.evidence.collector import (
    format_evidence_source,
    make_line_evidence,
    normalize_line_number,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency, normalize_package_name
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch

MAX_TEST_SOURCE_LINKS = 80
MAX_CONFIG_FILES = 30
MAX_UNSUPPORTED_TESTS = 30
_JS_TS_EXTS: frozenset[str] = frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"})


@dataclass(frozen=True)
class TestingDiagnostics:
    """Safe, non-secret parse diagnostics for test discovery."""

    test_parse_errors: int = 0
    test_error_files: tuple[str, ...] = ()


@dataclass(frozen=True)
class TestingAnalysisResult:
    """Structured output returned by ``analyze_testing_with_diagnostics``."""

    matches: list[TechnologyMatch] = field(default_factory=list)
    diagnostics: TestingDiagnostics = field(default_factory=TestingDiagnostics)


@dataclass
class _FrameworkObs:
    fw_id: str
    name: str
    ecosystem: str
    active_evidence: list[EvidenceItem] = field(default_factory=list)
    import_evidence: list[EvidenceItem] = field(default_factory=list)
    config_evidence: list[EvidenceItem] = field(default_factory=list)
    test_files: set[str] = field(default_factory=set)
    seen_keys: set[tuple[str | None, int | None, str]] = field(default_factory=set)

    def add(self, bucket: list[EvidenceItem], ev: EvidenceItem, limit: int, kind: str) -> None:
        key = (ev.file_path, ev.line_start, kind)
        if key in self.seen_keys or len(bucket) >= limit:
            return
        self.seen_keys.add(key)
        bucket.append(ev)


_FW_SPECS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("pytest", "pytest", "python", ("pytest", "pytest-asyncio")),
    ("unittest", "unittest", "python", ()),
    ("nose2", "nose2", "python", ("nose2",)),
    ("doctest", "doctest", "python", ()),
    ("hypothesis", "Hypothesis", "python", ("hypothesis",)),
    ("jest", "Jest", "npm", ("jest", "ts-jest")),
    ("vitest", "Vitest", "npm", ("vitest",)),
    ("mocha", "Mocha", "npm", ("mocha",)),
    ("jasmine", "Jasmine", "npm", ("jasmine",)),
    ("playwright", "Playwright", "npm", ("@playwright/test", "playwright")),
    ("cypress", "Cypress", "npm", ("cypress",)),
    ("testing_library", "Testing Library", "npm", ("@testing-library/react", "@testing-library/dom", "@testing-library/jest-dom")),
    ("node_test", "Node.js Test Runner", "npm", ()),
    ("junit4", "JUnit 4", "maven", ("junit",)),
    ("junit5", "JUnit 5", "maven", ("junit-jupiter", "junit-jupiter-api", "junit-jupiter-engine")),
    ("testng", "TestNG", "maven", ("testng",)),
    ("go_test", "Go testing", "go", ()),
    ("rust_test", "Rust test", "rust", ()),
    ("phpunit", "PHPUnit", "composer", ("phpunit/phpunit",)),
    ("rspec", "RSpec", "rubygems", ("rspec", "rspec-rails")),
    ("minitest", "Minitest", "rubygems", ("minitest",)),
)

_JS_IMP_RE = re.compile(
    r"""\bimport\s+(?:(type)\s+)?([A-Za-z0-9_${},\s*]+?)\s+from\s+(['"])([^'"\s]+)\3"""
)
_JS_REQ_RE = re.compile(
    r"""\b(?:const|let|var)\s+(\{[^};]+\}|[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*require\s*\(\s*(['"])([^'"\s]+)\2\s*\)"""
)
_JS_SIDE_EFFECT_IMP_RE = re.compile(r"""\bimport\s+(['"])([^'"\s]+)\1""")
_JS_TEST_BLOCK_RE = re.compile(r"""\b(?:it|test)(?:\.(?:each|only|skip))?\s*\(""")
_JS_DESCRIBE_RE = re.compile(r"""\bdescribe(?:\.(?:each|only|skip))?\s*\(""")
_JS_PARAM_RE = re.compile(r"""\b(?:it|test|describe)\.each\s*\(""")


def _is_python_test_file(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").lower()
    fname = norm.rsplit("/", 1)[-1]
    parts = norm.split("/")
    return fname.startswith("test_") or fname.endswith("_test.py") or fname == "conftest.py" or "tests" in parts or "test" in parts


def _is_js_test_file(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").lower()
    fname = norm.rsplit("/", 1)[-1]
    return bool(
        re.search(r"(?:\.test|\.spec|_test|_spec)\.(?:[cm]?[jt]sx?)$", fname)
        or "/__tests__/" in f"/{norm}"
    )


def _dir_of(rel_path: str) -> str:
    norm = rel_path.replace("\\", "/")
    return norm.rsplit("/", 1)[0] if "/" in norm else "."


def _build_python_module_index(files: list[ScannedFile]) -> dict[str, str]:
    index: dict[str, str] = {}
    for f in files:
        if f.extension.lower() != ".py" or _is_python_test_file(f.relative_path):
            continue
        norm = f.relative_path.replace("\\", "/")
        if norm.endswith("/__init__.py"):
            mod = norm[:-12].replace("/", ".")
        elif norm.endswith(".py"):
            mod = norm[:-3].replace("/", ".")
        else:
            continue
        if mod:
            index[mod] = f.relative_path
            if mod.startswith("src."):
                index[mod[4:]] = f.relative_path
    return index


def analyze_testing_with_diagnostics(
    files: list[ScannedFile],
    deps: list[DeclaredDependency],
) -> TestingAnalysisResult:
    """Discover testing frameworks, test structures, coverage configs, and verified mappings."""
    obs_map: dict[str, _FrameworkObs] = {
        fid: _FrameworkObs(fw_id=fid, name=name, ecosystem=eco)
        for fid, name, eco, _deps in _FW_SPECS
    }
    py_mod_index = _build_python_module_index(files)

    test_files_seen: set[str] = set()
    test_dirs: set[str] = set()
    test_func_count = 0
    test_class_count = 0
    fixture_count = 0
    param_test_count = 0
    config_files: set[str] = set()
    coverage_tools: set[str] = set()
    links: list[dict[str, Any]] = []
    links_truncated = False
    unsupported_test_files: list[str] = []
    parse_errors = 0
    error_files: list[str] = []

    def _add_link(test_file: str, target_file: str, framework: str, ref_module: str) -> None:
        nonlocal links_truncated
        if len(links) >= MAX_TEST_SOURCE_LINKS:
            links_truncated = True
            return
        entry = {
            "test_file": test_file,
            "source_file": target_file,
            "framework": framework,
            "imported_module": ref_module,
            "verification": "direct",
        }
        if entry not in links:
            links.append(entry)

    def _record_cfg(fid: str, file: ScannedFile, method: str) -> None:
        obs = obs_map[fid]
        if len(config_files) < MAX_CONFIG_FILES:
            config_files.add(file.relative_path)
        obs.add(
            obs.config_evidence,
            EvidenceItem(
                source=file.relative_path,
                file_path=file.relative_path,
                line_start=1,
                snippet=None,
                status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                confidence=0.95,
                collector="testing_detector",
                details={"framework": fid, "detection_method": method, "runtime_verified": False},
            ),
            3,
            f"cfg:{file.relative_path}",
        )

    def _record_active(fid: str, file: ScannedFile, ln: int | None, method: str, sym: str) -> None:
        obs = obs_map[fid]
        obs.test_files.add(file.relative_path)
        obs.add(
            obs.active_evidence,
            make_line_evidence(
                file,
                line_number=ln,
                snippet=None,
                collector="testing_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.95,
                details={"framework": fid, "detection_method": method, "symbol": sym, "runtime_verified": False},
            ),
            6,
            f"{method}:{sym}",
        )

    def _record_imp(fid: str, file: ScannedFile, ln: int | None, mod: str) -> None:
        obs = obs_map[fid]
        obs.add(
            obs.import_evidence,
            make_line_evidence(
                file,
                line_number=ln,
                snippet=None,
                collector="testing_detector",
                status=EvidenceStatus.INFERRED,
                confidence=0.8,
                details={"framework": fid, "detection_method": "import", "module": mod, "runtime_verified": False},
            ),
            3,
            f"imp:{mod}",
        )

    for f in files:
        if not f.is_readable or f.scan_status != "scanned" or not isinstance(f.content, str):
            continue
        ext = f.extension.lower()
        rel = f.relative_path
        fname = (f.filename or rel.rsplit("/", 1)[-1]).lower()

        # --- Config files ---
        if fname == "pytest.ini":
            _record_cfg("pytest", f, "pytest_ini")
            continue
        if fname in {"tox.ini", "setup.cfg"}:
            if "[pytest]" in f.content or "[tool:pytest]" in f.content:
                _record_cfg("pytest", f, "ini_config")
            if "[coverage:" in f.content:
                coverage_tools.add("coverage.py")
                config_files.add(rel)
            continue
        if fname == ".coveragerc":
            coverage_tools.add("coverage.py")
            if len(config_files) < MAX_CONFIG_FILES:
                config_files.add(rel)
            continue
        if fname == "pyproject.toml":
            try:
                tdata = tomllib.loads(f.content)
            except tomllib.TOMLDecodeError:
                parse_errors += 1
                if len(error_files) < 20:
                    error_files.append(rel)
                continue
            tool_raw = tdata.get("tool")
            tool_tbl: dict[str, Any] = tool_raw if isinstance(tool_raw, dict) else {}
            if isinstance(tool_tbl.get("pytest"), dict):
                _record_cfg("pytest", f, "pyproject_toml")
            if isinstance(tool_tbl.get("coverage"), dict):
                coverage_tools.add("coverage.py")
                if len(config_files) < MAX_CONFIG_FILES:
                    config_files.add(rel)
            continue
        if fname == "package.json":
            try:
                pdata = json.loads(f.content)
            except (json.JSONDecodeError, ValueError, TypeError):
                continue
            if isinstance(pdata, dict):
                # Inspect script keys/runner tokens ONLY — never retain raw script bodies!
                scripts = pdata.get("scripts")
                if isinstance(scripts, dict):
                    for sname, sval in scripts.items():
                        if not isinstance(sval, str):
                            continue
                        if sname.lower().startswith(("test", "e2e")):
                            low_v = sval.lower()
                            for token, fid in (
                                ("vitest", "vitest"),
                                ("jest", "jest"),
                                ("mocha", "mocha"),
                                ("jasmine", "jasmine"),
                                ("playwright", "playwright"),
                                ("cypress", "cypress"),
                                ("node --test", "node_test"),
                            ):
                                if token in low_v:
                                    _record_cfg(fid, f, "package_json_script")
                if isinstance(pdata.get("jest"), dict):
                    _record_cfg("jest", f, "package_json_jest")
            continue
        if re.match(r"^(?:jest|vitest|playwright|cypress)\.config\.[cm]?[jt]s$", fname):
            fw = fname.split(".", 1)[0]
            _record_cfg(fw, f, "config_file")
            continue
        if fname.startswith(".mocharc"):
            _record_cfg("mocha", f, "config_file")
            continue

        # --- Python AST ---
        if ext == ".py":
            is_py_test = _is_python_test_file(rel)
            if is_py_test:
                test_files_seen.add(rel)
                test_dirs.add(_dir_of(rel))
            try:
                tree = ast.parse(f.content, filename=rel)
            except (SyntaxError, ValueError, TypeError):
                if is_py_test:
                    parse_errors += 1
                    if len(error_files) < 20:
                        error_files.append(rel)
                continue

            detected_py_fws: list[str] = []
            imported_source_mods: list[tuple[str, str]] = []
            for node in ast.walk(tree):
                ln = normalize_line_number(getattr(node, "lineno", None))
                if isinstance(node, ast.Import):
                    for al in node.names:
                        top = al.name.split(".", 1)[0]
                        if top in {"pytest", "unittest", "nose2", "doctest", "hypothesis"}:
                            _record_imp(top, f, ln, al.name)
                            if top not in detected_py_fws:
                                detected_py_fws.append(top)
                        elif is_py_test and al.name in py_mod_index:
                            imported_source_mods.append((al.name, py_mod_index[al.name]))
                elif isinstance(node, ast.ImportFrom) and (node.level or 0) == 0 and node.module:
                    top = node.module.split(".", 1)[0]
                    if top in {"pytest", "unittest", "nose2", "doctest", "hypothesis"}:
                        _record_imp(top, f, ln, node.module)
                        if top not in detected_py_fws:
                            detected_py_fws.append(top)
                    elif is_py_test:
                        if node.module in py_mod_index:
                            imported_source_mods.append((node.module, py_mod_index[node.module]))
                        else:
                            for al in node.names:
                                cand = f"{node.module}.{al.name}"
                                if cand in py_mod_index:
                                    imported_source_mods.append((cand, py_mod_index[cand]))

            if is_py_test or detected_py_fws:
                for node in ast.walk(tree):
                    ln = normalize_line_number(getattr(node, "lineno", None))
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        is_fixture = False
                        is_param = False
                        for dec in node.decorator_list:
                            dname = dotted_name(dec.func if isinstance(dec, ast.Call) else dec) or ""
                            if dname.endswith("fixture"):
                                is_fixture = True
                                if "pytest" in detected_py_fws:
                                    fixture_count += 1
                                    _record_active("pytest", f, ln, "python_ast_fixture", node.name)
                            elif "parametrize" in dname:
                                is_param = True
                                if "pytest" in detected_py_fws:
                                    param_test_count += 1
                                    _record_active("pytest", f, ln, "python_ast_parametrize", node.name)
                            elif "given" in dname and "hypothesis" in detected_py_fws:
                                _record_active("hypothesis", f, ln, "python_ast_property_test", node.name)
                        if not is_fixture and node.name.startswith("test_") and is_py_test:
                            test_func_count += 1
                            target_fw = "pytest" if "pytest" in detected_py_fws else (detected_py_fws[0] if detected_py_fws else "pytest")
                            if detected_py_fws or is_param:
                                _record_active(target_fw, f, ln, "python_ast_test_fn", node.name)
                    elif isinstance(node, ast.ClassDef):
                        base_names = [dotted_name(b) or "" for b in node.bases]
                        if any(bn.endswith("TestCase") for bn in base_names) and "unittest" in detected_py_fws:
                            test_class_count += 1
                            _record_active("unittest", f, ln, "python_ast_testcase", node.name)
                        elif is_py_test and node.name.startswith("Test"):
                            test_class_count += 1
                if is_py_test:
                    link_fw = detected_py_fws[0] if detected_py_fws else "python_test"
                    for mod_name, target_path in imported_source_mods:
                        _add_link(rel, target_path, link_fw, mod_name)
            continue

        # --- JS/TS comment-filtered static ---
        if ext in _JS_TS_EXTS:
            is_js_test = _is_js_test_file(rel)
            if is_js_test:
                test_files_seen.add(rel)
                test_dirs.add(_dir_of(rel))
            norm_ext = ".js" if ext in {".mjs", ".cjs"} else (".ts" if ext in {".mts", ".cts"} else ext)
            code = "\n".join(_filter_non_python_lines(norm_ext, f.content.splitlines()))
            js_fws: list[str] = []
            for pat in (_JS_IMP_RE, _JS_REQ_RE, _JS_SIDE_EFFECT_IMP_RE):
                for m in pat.finditer(code):
                    if pat is _JS_IMP_RE and m.group(1):
                        continue
                    if pat is _JS_IMP_RE:
                        pkg = m.group(4)
                    elif pat is _JS_REQ_RE:
                        pkg = m.group(3)
                    else:
                        pkg = m.group(2)
                    js_fid: str | None = None
                    if pkg in {"jest", "@jest/globals"}:
                        js_fid = "jest"
                    elif pkg == "vitest":
                        js_fid = "vitest"
                    elif pkg == "mocha":
                        js_fid = "mocha"
                    elif pkg == "jasmine":
                        js_fid = "jasmine"
                    elif pkg in {"@playwright/test", "playwright"}:
                        js_fid = "playwright"
                    elif pkg == "cypress":
                        js_fid = "cypress"
                    elif pkg.startswith("@testing-library/"):
                        js_fid = "testing_library"
                    elif pkg == "node:test":
                        js_fid = "node_test"
                    if js_fid:
                        _record_imp(js_fid, f, code.count("\n", 0, m.start()) + 1, pkg)
                        if js_fid not in js_fws:
                            js_fws.append(js_fid)
            if is_js_test or js_fws:
                t_hits = len(_JS_TEST_BLOCK_RE.findall(code))
                d_hits = len(_JS_DESCRIBE_RE.findall(code))
                p_hits = len(_JS_PARAM_RE.findall(code))
                if is_js_test:
                    test_func_count += t_hits
                    test_class_count += d_hits
                    param_test_count += p_hits
                if t_hits > 0 and js_fws:
                    _record_active(js_fws[0], f, 1, "js_ts_test_call", "test")
                elif is_js_test and re.search(r"\bcy\.(?:visit|get|intercept)\s*\(", code) and "cypress" in js_fws:
                    _record_active("cypress", f, 1, "js_ts_cypress_call", "cy")
            continue

        # --- Go ---
        if ext == ".go" and fname.endswith("_test.go"):
            test_files_seen.add(rel)
            test_dirs.add(_dir_of(rel))
            if '"testing"' in f.content:
                funcs = re.findall(r"^\s*func\s+(Test[A-Za-z0-9_]*)\s*\(", f.content, re.MULTILINE)
                test_func_count += len(funcs)
                if funcs:
                    _record_active("go_test", f, 1, "go_test_func", funcs[0])
                else:
                    _record_imp("go_test", f, 1, "testing")
            continue

        # --- Rust ---
        if ext == ".rs":
            t_attrs = len(re.findall(r"#\[(?:tokio::)?test\]", f.content))
            has_cfg_test = "#[cfg(test)]" in f.content
            if t_attrs or has_cfg_test:
                test_files_seen.add(rel)
                test_dirs.add(_dir_of(rel))
                test_func_count += t_attrs
                _record_active("rust_test", f, 1, "rust_test_attr", "#[test]")
            continue

        # --- Java / Kotlin ---
        if ext in {".java", ".kt"} and ("Test" in fname or "/test/" in f"/{rel.lower()}"):
            test_files_seen.add(rel)
            test_dirs.add(_dir_of(rel))
            if "org.junit.jupiter" in f.content:
                _record_active("junit5", f, 1, "java_junit5_import", "@Test")
            elif "org.junit." in f.content:
                _record_active("junit4", f, 1, "java_junit4_import", "@Test")
            elif "org.testng." in f.content:
                _record_active("testng", f, 1, "java_testng_import", "@Test")
            elif len(unsupported_test_files) < MAX_UNSUPPORTED_TESTS:
                unsupported_test_files.append(rel)
            continue

        # --- PHP / Ruby ---
        if ext == ".php" and ("test.php" in fname or "/tests/" in f"/{rel.lower()}"):
            test_files_seen.add(rel)
            test_dirs.add(_dir_of(rel))
            if "PHPUnit" in f.content:
                _record_active("phpunit", f, 1, "php_phpunit", "TestCase")
            continue
        if ext == ".rb" and (fname.endswith("_spec.rb") or fname.endswith("_test.rb") or "/spec/" in f"/{rel.lower()}"):
            test_files_seen.add(rel)
            test_dirs.add(_dir_of(rel))
            if "RSpec" in f.content or fname.endswith("_spec.rb"):
                _record_active("rspec", f, 1, "ruby_rspec", "RSpec")
            elif "Minitest" in f.content:
                _record_active("minitest", f, 1, "ruby_minitest", "Minitest")
            continue

    # Manifest declarations (distinguishing ecosystem cleanly).
    for dep in deps:
        norm = dep.normalized_name or normalize_package_name(dep.name, dep.ecosystem)
        raw_l = dep.name.strip().lower()
        if norm in {"pytest-cov", "coverage"} and dep.ecosystem in {"python", "unknown"}:
            coverage_tools.add(norm)
        for fid, _name, eco, dep_names in _FW_SPECS:
            if not dep_names:
                continue
            eco_ok = dep.ecosystem in {eco, "unknown"} or (eco == "maven" and dep.ecosystem == "gradle")
            if not eco_ok:
                continue
            if norm in dep_names or raw_l in dep_names or any(raw_l.endswith(f":{dn}") for dn in dep_names):
                obs = obs_map[fid]
                ln = normalize_line_number(dep.line_number)
                obs.add(
                    obs.config_evidence,
                    EvidenceItem(
                        source=format_evidence_source(dep.manifest_file, ln),
                        file_path=dep.manifest_file,
                        line_start=ln,
                        line_end=ln,
                        snippet=None,
                        status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                        confidence=0.9,
                        collector="testing_detector",
                        details={"framework": fid, "detection_method": "manifest_dependency", "ecosystem": dep.ecosystem, "normalized_name": norm, "runtime_verified": False},
                    ),
                    3,
                    f"manifest:{dep.manifest_file}:{norm}:{ln}",
                )

    matches: list[TechnologyMatch] = []
    detected_fw_ids: list[str] = []
    for obs in obs_map.values():
        if not (obs.active_evidence or obs.import_evidence or obs.config_evidence):
            continue
        detected_fw_ids.append(obs.fw_id)
        if obs.active_evidence:
            status = EvidenceStatus.SOURCE_CONFIRMED
            ev = obs.active_evidence[:6] + obs.import_evidence[:2] + obs.config_evidence[:2]
            note = f"Confirmed {obs.name} test constructs in source ({len(obs.test_files)} file(s)). Static only; tests were not executed."
        elif obs.import_evidence:
            status = EvidenceStatus.INFERRED
            ev = obs.import_evidence[:3] + obs.config_evidence[:2]
            note = f"{obs.name} imported without confirmed test function/class declarations."
        else:
            status = EvidenceStatus.CONFIGURATION_CONFIRMED
            ev = obs.config_evidence[:3]
            note = f"{obs.name} declared in manifest or test configuration only; no executed tests verified."

        ev[0] = ev[0].model_copy(
            update={
                "details": {
                    **ev[0].details,
                    "framework": obs.fw_id,
                    "test_file_count": len(obs.test_files),
                    "runtime_verified": False,
                }
            }
        )
        matches.append(
            TechnologyMatch(
                name=obs.name,
                category="testing_framework",
                status=status,
                evidence=ev,
                notes=note,
            )
        )

    if detected_fw_ids or test_files_seen or config_files or coverage_tools:
        if any(m.status == EvidenceStatus.SOURCE_CONFIRMED for m in matches) or (
            test_files_seen and (detected_fw_ids or test_func_count > 0 or parse_errors == 0)
        ):
            summary_status = EvidenceStatus.SOURCE_CONFIRMED
        elif parse_errors > 0 and not detected_fw_ids and not config_files and not coverage_tools:
            summary_status = EvidenceStatus.UNKNOWN
        else:
            summary_status = EvidenceStatus.CONFIGURATION_CONFIRMED
        first_src = sorted(test_files_seen)[0] if test_files_seen else (sorted(config_files)[0] if config_files else "test_structure")
        matches.append(
            TechnologyMatch(
                name="Test Structure & Coverage",
                category="test_structure",
                status=summary_status,
                evidence=[
                    EvidenceItem(
                        source=first_src,
                        file_path=first_src if first_src != "test_structure" else None,
                        snippet=None,
                        status=summary_status,
                        confidence=0.95 if summary_status == EvidenceStatus.SOURCE_CONFIRMED else 0.85,
                        collector="testing_detector",
                        details={
                            "frameworks": sorted(detected_fw_ids),
                            "test_file_count": len(test_files_seen),
                            "test_directory_count": len(test_dirs),
                            "test_function_count": test_func_count,
                            "test_class_count": test_class_count,
                            "fixture_count": fixture_count,
                            "parameterized_test_count": param_test_count,
                            "configuration_files": sorted(config_files)[:MAX_CONFIG_FILES],
                            "coverage_tools": sorted(coverage_tools),
                            "test_source_relationships": links,
                            "test_source_relationships_truncated": links_truncated,
                            "unsupported_test_files": unsupported_test_files,
                            "runtime_verified": False,
                        },
                    )
                ],
                notes=(
                    f"Test structure: {len(test_files_seen)} test file(s) across {len(test_dirs)} dir(s), "
                    f"{test_func_count} test function(s), {fixture_count} fixture(s). "
                    "Static inspection only; tests were not executed."
                ),
            )
        )

    return TestingAnalysisResult(
        matches=matches,
        diagnostics=TestingDiagnostics(
            test_parse_errors=parse_errors,
            test_error_files=tuple(error_files),
        ),
    )
