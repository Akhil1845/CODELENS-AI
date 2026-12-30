"""Comprehensive Phase G tests for the JS/TS import analyzer plugin, config resolution,
module graph integration, Mermaid output, and Phase F cache compatibility.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from intelligence.architecture import (
    RelationshipProvenance,
    build_module_architecture_graph,
    render_architecture_diagrams,
)
from intelligence.cache import ANALYZER_VERSIONS, compute_repository_id
from intelligence.discovery.dependencies import (
    ImportOrigin,
    JavaScriptImportAnalyzer,
    PythonImportAnalyzer,
    UsageStatus,
    analyze_dependency_usage,
    analyze_jsts_file,
    build_jsts_config_index,
    create_import_analyzers,
    resolve_jsts_import,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency
from intelligence.service import IntelligenceService
from shared.enums import EvidenceStatus


def _sf(rel_path: str, content: str, *, language: str | None = None, category: str = "code") -> ScannedFile:
    fname = rel_path.replace("\\", "/").rsplit("/", 1)[-1]
    ext = f".{fname.rsplit('.', 1)[-1].lower()}" if "." in fname else ""
    lang = language or (
        "json"
        if ext == ".json"
        else ("python" if ext == ".py" else ("typescript" if ext in {".ts", ".tsx", ".mts", ".cts"} else "javascript"))
    )
    return ScannedFile(
        relative_path=rel_path,
        absolute_path=Path(rel_path),
        filename=fname,
        extension=ext,
        language=lang,
        category=category,
        size_bytes=len(content.encode("utf-8")),
        line_count=max(1, len(content.splitlines())),
        content=content,
        is_readable=True,
        scan_status="scanned",
    )


def _dep(name: str, *, ecosystem: str = "npm", manifest: str = "package.json") -> DeclaredDependency:
    return DeclaredDependency(
        name=name,
        version="^1.0.0",
        normalized_name=name.lower(),
        ecosystem=ecosystem,
        manifest_file=manifest,
        line_number=1,
        raw_declaration=name,
    )


def _normalize_report(d: dict[str, Any]) -> dict[str, Any]:
    copy_d = json.loads(json.dumps(d))
    copy_d.pop("generated_at", None)
    copy_d["findings"] = [f for f in copy_d.get("findings", []) if f.get("category") != "analysis_cache"]
    return copy_d


def test_jsts_all_import_forms_side_effects_reexports_cjs_dynamic_and_types() -> None:
    sample = _sf(
        "src/entry.ts",
        """
import './polyfills';
import React, { useState, type FC } from 'react';
import * as path from 'node:path';
import type { User } from './types';
import {
  alpha,
  beta as b,
} from './utils/math.js';
export { helper, type Config } from './helpers';
export * from './reexport';
export type * from './more-types';
const fs = require('fs');
const { get: httpGet } = require('axios');
require('dotenv/config');
const lazy = import('./lazy');
const dyn = import(dynamicPath);
// import fake from './commented-out';
const msg = "import notReal from './in-string'";
const url = 'https://example.com/a//b';

export const App: FC = () => {
  const [n] = useState(alpha + b);
  return React.createElement('div', null, n, path.sep, fs, httpGet, lazy, dyn, msg, url);
};
""",
    )
    report = analyze_jsts_file(sample)
    assert report.parse_error is False

    by_spec_kind = {(e.kind, e.specifier): e for e in report.entries}
    assert ("side_effect", "./polyfills") in by_spec_kind
    assert ("import", "react") in by_spec_kind
    assert ("import", "node:path") in by_spec_kind
    assert ("import", "./types") in by_spec_kind
    assert by_spec_kind[("import", "./types")].is_type_only is True
    assert by_spec_kind[("import", "react")].is_type_only is False
    assert ("import", "./utils/math.js") in by_spec_kind
    assert ("export_from", "./helpers") in by_spec_kind
    assert ("export_from", "./reexport") in by_spec_kind
    assert by_spec_kind[("export_from", "./more-types")].is_type_only is True
    assert ("require", "fs") in by_spec_kind
    assert ("require", "axios") in by_spec_kind
    assert ("require", "dotenv/config") in by_spec_kind
    assert by_spec_kind[("dynamic_import", "./lazy")].is_dynamic is True
    assert by_spec_kind[("dynamic_import", "import(...)")].is_dynamic is True

    # Comments and string literals must NEVER produce fake imports.
    all_specs = {e.specifier for e in report.entries}
    assert "./commented-out" not in all_specs
    assert "./in-string" not in all_specs


def test_jsts_plugin_protocol_dependency_usage_and_python_isolation() -> None:
    files = [
        _sf(
            "web/app.ts",
            "import React, { useState } from 'react';\n"
            "import 'reflect-metadata';\n"
            "import { unusedHelper } from 'lodash';\n"
            "import fs from 'node:fs';\n"
            "import { pkgFn } from '@acme/shared';\n"
            "console.log(React, useState, fs, pkgFn);\n",
        ),
        _sf("web/broken.js", "/* unterminated block comment\nimport x from 'axios';\n"),
        _sf("api/main.py", "import requests\nrequests.get('https://example.com')\n"),
        _sf("api/bad.py", "def broken(:\n    pass\n"),
    ]
    deps = [
        _dep("react"),
        _dep("reflect-metadata"),
        _dep("lodash"),
        _dep("express"),
        _dep("@acme/shared"),
        _dep("requests", ecosystem="python", manifest="requirements.txt"),
    ]

    # Default analyze_dependency_usage() stays backward-compatible (Python-only).
    default_rep = analyze_dependency_usage(files, deps)
    default_by_pkg = {r.normalized_name: r for r in default_rep.dependencies}
    assert default_by_pkg["react"].status == UsageStatus.DECLARED

    # Passing JS/TS plugin enables full npm dependency usage analysis without affecting Python.
    analyzers = create_import_analyzers(include_jsts=True)
    assert any(isinstance(a, JavaScriptImportAnalyzer) for a in analyzers)
    assert any(isinstance(a, PythonImportAnalyzer) for a in analyzers)

    rep = analyze_dependency_usage(
        [f for f in files if f.relative_path != "web/broken.js"],
        deps,
        analyzers=analyzers,
    )
    by_pkg = {r.normalized_name: r for r in rep.dependencies}
    assert by_pkg["react"].status == UsageStatus.REFERENCED
    assert by_pkg["reflect-metadata"].status == UsageStatus.IMPORTED
    assert by_pkg["lodash"].status == UsageStatus.IMPORTED_NOT_REFERENCED
    assert by_pkg["express"].status == UsageStatus.NOT_OBSERVED
    assert by_pkg["@acme/shared"].status == UsageStatus.REFERENCED
    assert by_pkg["requests"].status == UsageStatus.REFERENCED

    # Broken JS file turns unmatched npm dep UNKNOWN without contaminating Python.
    rep_err = analyze_dependency_usage(files, deps, analyzers=analyzers)
    err_by_pkg = {r.normalized_name: r for r in rep_err.dependencies}
    assert err_by_pkg["express"].status == UsageStatus.UNKNOWN
    assert err_by_pkg["requests"].status == UsageStatus.REFERENCED


def test_tsconfig_jsconfig_extends_package_exports_imports_and_workspaces() -> None:
    files = [
        _sf(
            "tsconfig.base.json",
            """
            {
              // Base TypeScript config with comments and trailing comma
              "compilerOptions": {
                "baseUrl": ".",
                "paths": {
                  "@/*": ["src/*"],
                },
              },
            }
            """,
            category="config",
        ),
        _sf(
            "tsconfig.json",
            json.dumps(
                {
                    "extends": "./tsconfig.base.json",
                    "compilerOptions": {"paths": {"@ui/*": ["packages/ui/src/*"]}},
                }
            ),
            category="config",
        ),
        _sf("jsconfig.json", "{ malformed jsonc", category="config"),
        _sf(
            "package.json",
            json.dumps(
                {
                    "name": "root-app",
                    "workspaces": ["packages/*"],
                    "imports": {"#utils/*": "./src/utils/*.ts"},
                }
            ),
            category="manifest",
        ),
        _sf(
            "packages/ui/package.json",
            json.dumps(
                {
                    "name": "@acme/ui",
                    "exports": {
                        ".": {"types": "./src/index.d.ts", "import": "./src/index.ts"},
                        "./button": "./src/button.tsx",
                    },
                }
            ),
            category="manifest",
        ),
        _sf("src/utils/fmt.ts", "export const fmt = (x: string) => x;\n"),
        _sf("src/app.ts", "export const app = 1;\n"),
        _sf("packages/ui/src/index.ts", "export const ui = 1;\n"),
        _sf("packages/ui/src/button.tsx", "export const Button = () => null;\n"),
    ]
    file_set = frozenset(f.relative_path for f in files if f.category == "code")
    cfg = build_jsts_config_index(files)
    assert "jsconfig.json" in cfg.config_errors
    assert cfg.workspace_packages["@acme/ui"] == "packages/ui"

    assert resolve_jsts_import("src/app.ts", "@/utils/fmt", file_set, cfg).target_file == "src/utils/fmt.ts"
    assert resolve_jsts_import("src/app.ts", "@ui/button", file_set, cfg).target_file == "packages/ui/src/button.tsx"
    assert resolve_jsts_import("src/app.ts", "#utils/fmt", file_set, cfg).target_file == "src/utils/fmt.ts"
    assert resolve_jsts_import("src/app.ts", "@acme/ui", file_set, cfg).target_file == "packages/ui/src/index.ts"
    assert resolve_jsts_import("src/app.ts", "@acme/ui/button", file_set, cfg).target_file == "packages/ui/src/button.tsx"
    assert resolve_jsts_import("src/app.ts", "/src/utils/fmt", file_set, cfg).target_file == "src/utils/fmt.ts"
    assert resolve_jsts_import("src/app.ts", "/etc/passwd", file_set, cfg).category == "unresolved"
    assert resolve_jsts_import("src/app.ts", "../../escape", file_set, cfg).reason == "relative_escape"
    assert resolve_jsts_import("src/app.ts", "~/unmapped/x", file_set, cfg).reason == "unmapped_path_alias"
    assert resolve_jsts_import("src/app.ts", "node:crypto", file_set, cfg).category == "stdlib"
    assert resolve_jsts_import("src/app.ts", "axios", file_set, cfg).category == "external"

    # Internal root discovery matches workspace package name cleanly.
    analyzer = JavaScriptImportAnalyzer(config_index=cfg)
    assert "@acme/ui" in analyzer.discover_internal_roots(files)
    src_imports, _warns, ok = analyzer.analyze_file(
        _sf("src/app.ts", "import { Button } from '@acme/ui/button';\nimport x from 'node:fs';\n"),
        analyzer.discover_internal_roots(files),
    )
    assert ok is True
    by_mod = {imp.imported_module: imp for imp in src_imports}
    assert by_mod["@acme/ui/button"].origin == ImportOrigin.INTERNAL
    assert by_mod["node:fs"].origin == ImportOrigin.STDLIB


def test_module_graph_cycles_type_only_duplicates_mermaid_and_secret_scrub() -> None:
    key_sentinel = "sk-proj-FAKEJSTSKEY1234567890"
    files = [
        _sf(
            "tsconfig.json",
            json.dumps({"compilerOptions": {"baseUrl": ".", "paths": {"@/*": ["src/*"]}}}),
            category="config",
        ),
        _sf("package.json", json.dumps({"dependencies": {"axios": "^1.7.0"}}), category="manifest"),
        _sf(
            "src/a.ts",
            "import { b } from '@/b';\nimport { b as b2 } from './b';\nimport axios from 'axios';\n"
            f"const x = import('{key_sentinel}');\n",
        ),
        _sf("src/b.ts", "import { a } from './a';\n"),
        # Type-only cycle must be flagged type_checking_only=True!
        _sf("src/t1.ts", "import type { T2 } from './t2';\n"),
        _sf("src/t2.ts", "import type { T1 } from './t1';\n"),
    ]
    deps = [_dep("axios")]
    g1 = build_module_architecture_graph(files=files, deps=deps)
    g2 = build_module_architecture_graph(files=list(reversed(files)), deps=deps)
    assert g1.to_metadata() == g2.to_metadata()

    # Duplicate imports merge evidence onto ONE edge.
    ab_edges = [
        e for e in g1.edges if e.source == "module:src/a.ts" and e.target == "module:src/b.ts"
    ]
    assert len(ab_edges) == 1
    assert len(ab_edges[0].evidence) == 2

    # Cycles detected accurately, distinguishing type-only vs runtime cycles.
    ab_cyc = next(c for c in g1.cycles if "module:src/a.ts" in c.nodes)
    assert ab_cyc.type_checking_only is False
    t_cyc = next(c for c in g1.cycles if "module:src/t1.ts" in c.nodes)
    assert t_cyc.type_checking_only is True

    # Secret dynamic literal scrubbed in graph and Mermaid.
    diagrams = render_architecture_diagrams(g1)
    assert key_sentinel not in json.dumps(g1.to_metadata())
    assert key_sentinel not in diagrams["module_dependencies"]
    assert diagrams["module_dependencies"].startswith("flowchart LR\n")
    assert any(
        e.provenance == RelationshipProvenance.DIRECT and e.target == "ext_dep:npm:axios"
        for e in g1.edges
    )


def test_phase_f_cache_rejects_legacy_v1_jsts_facts_and_preserves_equivalence(tmp_path: Path) -> None:
    repo = tmp_path / "js_repo"
    cache_dir = tmp_path / "cache"
    (repo / "src").mkdir(parents=True)
    (repo / "package.json").write_text(
        json.dumps({"name": "demo-web", "dependencies": {"react": "^18.2.0"}}),
        encoding="utf-8",
    )
    (repo / "tsconfig.json").write_text(
        json.dumps({"compilerOptions": {"baseUrl": ".", "paths": {"@/*": ["src/*"]}}}),
        encoding="utf-8",
    )
    (repo / "src" / "util.ts").write_text("export const util = 1;\n", encoding="utf-8")
    (repo / "src" / "index.ts").write_text(
        "import { util } from '@/util';\nimport React from 'react';\nexport { util, React };\n",
        encoding="utf-8",
    )

    svc = IntelligenceService(cache_dir=cache_dir, enable_cache=True)
    r_cold = svc.analyze_project("proj_g", repo)
    r_warm = svc.analyze_project("proj_g", repo)
    r_full = svc.analyze_project("proj_g", repo, use_cache=False)

    assert ANALYZER_VERSIONS["module_imports"] == "2.0.0"
    assert _normalize_report(r_cold.model_dump(mode="json")) == _normalize_report(r_warm.model_dump(mode="json"))
    assert _normalize_report(r_warm.model_dump(mode="json")) == _normalize_report(r_full.model_dump(mode="json"))

    mg = next(f for f in r_warm.findings if f.category == "architecture_graph")
    assert any(
        e["source"] == "module:src/index.ts" and e["target"] == "module:src/util.ts"
        for e in mg.metadata["edges"]
    )

    # Inject incompatible legacy v1 `module_imports` fact into cache and verify invalidation!
    repo_key = compute_repository_id("proj_g", repo)
    cache_file = cache_dir / repo_key / "facts.v1.json"
    raw = json.loads(cache_file.read_text(encoding="utf-8"))
    raw["files"]["src/index.ts"]["facts"]["module_imports"] = {
        "version": "1.0.0",
        "data": {"kind": "jsts", "parse_error": False, "static_specs": [], "dynamic_specs": []},
    }
    cache_file.write_text(json.dumps(raw), encoding="utf-8")

    r_inv = svc.analyze_project("proj_g", repo)
    c_inv = next(f for f in r_inv.findings if f.category == "analysis_cache")
    assert c_inv.metadata["invalidated_entries"] >= 1
    assert c_inv.evidence_status == EvidenceStatus.CONFIGURATION_CONFIRMED
    mg_inv = next(f for f in r_inv.findings if f.category == "architecture_graph")
    assert any(
        e["source"] == "module:src/index.ts" and e["target"] == "module:src/util.ts"
        for e in mg_inv.metadata["edges"]
    )

    # Changing tsconfig.json refreshes cross-file resolution even when src/index.ts is unchanged!
    (repo / "tsconfig.json").write_text(json.dumps({"compilerOptions": {}}), encoding="utf-8")
    r_cfg = svc.analyze_project("proj_g", repo)
    mg_cfg = next(f for f in r_cfg.findings if f.category == "architecture_graph")
    assert any(
        u["specifier"] == "@/util" and u["reason"] == "unmapped_path_alias"
        for u in mg_cfg.metadata["unresolved_imports"]
    )
