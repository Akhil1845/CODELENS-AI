"""Comprehensive Phase E tests for module graph, architecture analysis, and Mermaid renderers."""

from __future__ import annotations

from pathlib import Path

from intelligence.architecture import (
    GraphNodeKind,
    RelationshipProvenance,
    build_architecture_relationships,
    build_module_architecture_graph,
    render_architecture_diagrams,
    render_layered_architecture_mermaid,
    render_module_dependency_mermaid,
)
from intelligence.discovery.apis import analyze_apis_with_diagnostics
from intelligence.discovery.databases import analyze_databases_with_diagnostics
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency
from intelligence.service import IntelligenceService
from shared.enums import EvidenceStatus
from shared.schemas import IntelligenceReport, TechnologyMatch


def _sf(rel_path: str, content: str, *, language: str | None = None) -> ScannedFile:
    fname = rel_path.replace("\\", "/").rsplit("/", 1)[-1]
    ext = f".{fname.rsplit('.', 1)[-1].lower()}" if "." in fname else ""
    lang = language or (
        "python"
        if ext == ".py"
        else ("typescript" if ext in {".ts", ".tsx", ".mts", ".cts"} else "javascript")
    )
    return ScannedFile(
        relative_path=rel_path,
        absolute_path=Path(rel_path),
        filename=fname,
        extension=ext,
        language=lang,
        category="code",
        size_bytes=len(content.encode("utf-8")),
        line_count=max(1, len(content.splitlines())),
        content=content,
        is_readable=True,
        scan_status="scanned",
    )


def _dep(name: str, *, ecosystem: str = "python", manifest: str = "requirements.txt") -> DeclaredDependency:
    return DeclaredDependency(
        name=name,
        version=">=1.0",
        normalized_name=name.lower().replace("_", "-"),
        ecosystem=ecosystem,
        manifest_file=manifest,
        line_number=1,
        raw_declaration=name,
    )


def test_python_internal_relative_src_external_stdlib_and_unresolved() -> None:
    files = [
        _sf("src/myapp/__init__.py", ""),
        _sf("src/myapp/utils.py", "def helper():\n    return 1\n"),
        _sf("src/myapp/sub/__init__.py", ""),
        _sf(
            "src/myapp/sub/worker.py",
            """
import os
import json
import importlib
import httpx
import unknown_ext_pkg
import myapp.missing_mod
from typing import TYPE_CHECKING
from . import helper_none
from .. import utils
from ..utils import helper
from ...escape import bad
from myapp.utils import helper as h2

if TYPE_CHECKING:
    from myapp.sub.tc_missing import Missing

def load_dyn(name):
    importlib.import_module("myapp.utils")
    importlib.import_module(name)
""",
        ),
        _sf("src/myapp/orphan.py", "def alone():\n    return 42\n"),
    ]
    # Include manifest-only dep `pytest` to prove it is NOT turned into a source import edge.
    deps = [_dep("httpx"), _dep("pytest")]
    graph = build_module_architecture_graph(files=files, deps=deps)

    edges_by_key = {(e.source, e.relation, e.target): e for e in graph.edges}
    worker_id = "module:src/myapp/sub/worker.py"
    utils_id = "module:src/myapp/utils.py"

    # Direct internal import merges duplicate evidence (from ..utils, from .. import utils, from myapp.utils).
    imp_edge = edges_by_key[(worker_id, "imports", utils_id)]
    assert imp_edge.provenance == RelationshipProvenance.DIRECT
    assert imp_edge.verification_status == EvidenceStatus.SOURCE_CONFIRMED
    assert len(imp_edge.evidence) >= 2
    assert all(ref.snippet is None and ref.line_start is not None for ref in imp_edge.evidence)

    # Declared external dep vs undeclared external dep vs manifest-only dep.
    httpx_edge = edges_by_key[(worker_id, "depends_on_package", "ext_dep:python:httpx")]
    assert httpx_edge.provenance == RelationshipProvenance.DIRECT
    assert httpx_edge.verification_status == EvidenceStatus.SOURCE_CONFIRMED

    unk_edge = edges_by_key[(worker_id, "depends_on_package", "ext_dep:python:unknown_ext_pkg")]
    assert unk_edge.provenance == RelationshipProvenance.INFERRED
    assert unk_edge.verification_status == EvidenceStatus.INFERRED
    assert unk_edge.metadata["declared"] is False

    assert "ext_dep:python:pytest" not in {n.id for n in graph.nodes}
    assert graph.stats.stdlib_imports >= 3  # os, json, importlib, typing
    assert graph.stats.dynamic_imports == 2

    # Unresolved imports reported explicitly (never guessed).
    reasons = {(u["specifier"], u["reason"]) for u in graph.unresolved_imports}
    assert ("myapp.missing_mod", "missing_internal_target") in reasons
    assert ("...escape", "relative_escape") in reasons
    assert ("myapp.sub.tc_missing", "missing_internal_target") in reasons
    assert ("importlib.import_module", "dynamic_import") in reasons
    assert any(
        e.relation == "imports_unresolved"
        and e.provenance == RelationshipProvenance.UNRESOLVED
        and e.verification_status == EvidenceStatus.UNKNOWN
        for e in graph.edges
    )

    # Disconnected internal module excludes __init__.py.
    assert graph.disconnected_modules == ["src/myapp/orphan.py"]
    assert graph.runtime_verified is False


def test_ambiguous_provider_and_malformed_python_isolation() -> None:
    files = [
        _sf("app/ok.py", "import cv2\nimport os\n"),
        _sf("app/broken.py", "def bad(:\n    pass\n"),
    ]
    deps = [_dep("opencv-python"), _dep("opencv-python-headless")]
    graph = build_module_architecture_graph(files=files, deps=deps)

    assert graph.stats.python_parse_errors == 1
    assert graph.stats.error_files == ("app/broken.py",)
    assert graph.incomplete_analysis is True
    assert any(
        u["specifier"] == "cv2" and u["reason"] == "ambiguous_provider"
        for u in graph.unresolved_imports
    )


def test_jsts_relative_ts_esm_alias_builtin_and_comment_filtering() -> None:
    files = [
        _sf("src/index.ts", "import { greet } from './utils/greet.js';\nimport pkg from './lib';\n"),
        _sf("src/utils/greet.ts", "export function greet() { return 'hi'; }\n"),
        _sf("src/lib/index.ts", "export default {};\n"),
        _sf(
            "src/app.ts",
            """
// import { fake } from './missing-in-comment';
import fs from 'node:fs';
import axios from 'axios';
import { something } from '@/alias/mod';
import { gone } from './nonexistent';
import('./utils/greet');
import(dynamicVar);
export { greet } from './utils/greet';
""",
        ),
    ]
    deps = [_dep("axios", ecosystem="npm", manifest="package.json")]
    graph = build_module_architecture_graph(files=files, deps=deps)
    edge_keys = {(e.source, e.relation, e.target) for e in graph.edges}

    assert ("module:src/index.ts", "imports", "module:src/utils/greet.ts") in edge_keys
    assert ("module:src/index.ts", "imports", "module:src/lib/index.ts") in edge_keys
    assert ("module:src/app.ts", "imports", "module:src/utils/greet.ts") in edge_keys
    assert ("module:src/app.ts", "depends_on_package", "ext_dep:npm:axios") in edge_keys
    assert graph.stats.stdlib_imports == 1  # node:fs

    reasons = {(u["specifier"], u["reason"]) for u in graph.unresolved_imports}
    assert ("@/alias/mod", "unmapped_path_alias") in reasons
    assert ("./nonexistent", "missing_internal_target") in reasons
    assert ("import(...)", "dynamic_import") in reasons
    assert not any("missing-in-comment" in u["specifier"] for u in graph.unresolved_imports)


def test_cycles_type_checking_deep_chain_and_layer_rules() -> None:
    files = [
        _sf("pkg/a.py", "from pkg import b\n"),
        _sf("pkg/b.py", "from pkg import c\n"),
        _sf("pkg/c.py", "from pkg import a\n"),
        # TYPE_CHECKING-only cycle.
        _sf("tc/x.py", "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from tc import y\n"),
        _sf("tc/y.py", "from tc import x\n"),
        # Folder name alone MUST NOT assign a service layer!
        _sf("services/plain.py", "def add(a, b):\n    return a + b\n"),
    ]
    # Also test iterative SCC safety on a 40-node chain.
    for i in range(40):
        nxt = f"from chain import m{i + 1}\n" if i < 39 else ""
        files.append(_sf(f"chain/m{i}.py", nxt))

    graph_a = build_module_architecture_graph(files=files)
    graph_b = build_module_architecture_graph(files=list(reversed(files)))
    assert graph_a.to_metadata() == graph_b.to_metadata()

    assert len(graph_a.cycles) == 2
    abc = next(c for c in graph_a.cycles if "module:pkg/a.py" in c.nodes)
    assert abc.nodes == ("module:pkg/a.py", "module:pkg/b.py", "module:pkg/c.py", "module:pkg/a.py")
    assert abc.type_checking_only is False

    tc_cyc = next(c for c in graph_a.cycles if "module:tc/x.py" in c.nodes)
    assert tc_cyc.type_checking_only is True

    # Folder-name-only module stays unclassified.
    plain_node = next(n for n in graph_a.nodes if n.id == "module:services/plain.py")
    assert plain_node.layer is None
    assert plain_node.layer_basis == "unknown"

    # Deep chain produces bounded dependency chains of length >= 3.
    assert graph_a.dependency_chains
    assert all(len(ch) >= 3 for ch in graph_a.dependency_chains)


def test_layers_violations_patterns_and_test_exclusion() -> None:
    route_f = _sf(
        "app/routes.py",
        "from fastapi import FastAPI\n"
        "from app.services import OrderService\n"
        "from app.models import OrderModel\n"
        "app = FastAPI()\n"
        "@app.get('/orders')\n"
        "def list_orders():\n"
        "    return OrderService().list_orders(), OrderModel\n"
        "@app.post('/orders')\n"
        "def create_order():\n"
        "    return OrderService().list_orders()\n",
    )
    svc_f = _sf(
        "app/services.py",
        "import httpx\n"
        "from app.repos import OrderRepository\n"
        "class OrderService:\n"
        "    def list_orders(self):\n"
        "        httpx.get('https://partner.example.com/ok')\n"
        "        return OrderRepository().fetch()\n",
    )
    repo_f = _sf(
        "app/repos.py",
        "from app.models import OrderModel\n"
        "class OrderRepository:\n"
        "    def fetch(self):\n"
        "        return OrderModel\n",
    )
    model_f = _sf(
        "app/models.py",
        "from sqlalchemy import Column, Integer\n"
        "from sqlalchemy.orm import DeclarativeBase\n"
        "import psycopg\n"
        "from app.services import OrderService\n"  # Intentional upward violation: data -> service!
        "class Base(DeclarativeBase): pass\n"
        "class OrderModel(Base):\n"
        "    __tablename__ = 'orders'\n"
        "    id = Column(Integer, primary_key=True)\n"
        "conn = psycopg.connect()\n",
    )
    test_f = _sf(
        "tests/test_orders.py",
        "from app.models import OrderModel\nfrom app.routes import list_orders\ndef test_ok(): pass\n",
    )
    files = [route_f, svc_f, repo_f, model_f, test_f]
    api_res = analyze_apis_with_diagnostics(files, [])
    db_res = analyze_databases_with_diagnostics(files, [])
    arch_graph = build_architecture_relationships(
        files=files,
        routes=api_res.routes,
        clients=api_res.clients,
        databases=db_res.matches,
        schema=db_res.schema,
    )
    infra = [
        TechnologyMatch(name="Docker Image", category="container", status=EvidenceStatus.CONFIGURATION_CONFIRMED),
        TechnologyMatch(name="GitHub Actions", category="ci_cd", status=EvidenceStatus.CONFIGURATION_CONFIRMED),
    ]
    graph = build_module_architecture_graph(
        files=files,
        arch_graph=arch_graph,
        routes=api_res.routes,
        clients=api_res.clients,
        databases=db_res.matches,
        schema=db_res.schema,
        infrastructure=infra,
    )

    # Violations capture upward data -> service and direct api -> data bypass, never tests!
    viol_pairs = {(v.source_layer, v.target_layer) for v in graph.layer_violations}
    assert ("data", "service") in viol_pairs
    assert ("api", "data") in viol_pairs
    assert all("test_orders.py" not in v.source for v in graph.layer_violations)

    pat_by_id = {p.pattern_id: p for p in graph.patterns}
    assert pat_by_id["layered_architecture"].verification_status == EvidenceStatus.SOURCE_CONFIRMED
    assert pat_by_id["repository_pattern"].verification_status == EvidenceStatus.SOURCE_CONFIRMED
    assert pat_by_id["api_router_endpoints"].verification_status == EvidenceStatus.SOURCE_CONFIRMED
    assert pat_by_id["containerized_cicd"].verification_status == EvidenceStatus.CONFIGURATION_CONFIRMED


def test_mermaid_escaping_truncation_empty_and_determinism() -> None:
    empty_graph = build_module_architecture_graph(files=[])
    assert "No module relationships discovered" in render_module_dependency_mermaid(empty_graph)
    assert "No layered architecture evidence discovered" in render_layered_architecture_mermaid(empty_graph)

    # Special chars, directive injection, reserved keyword, and fake credential-like filename.
    key_sentinel = "sk-proj-FAKEKEYVALUE1234567890"
    unusual_files = [
        _sf('src/end [1]; "quoted".py', "import src.subgraph\n"),
        _sf("src/subgraph.py", 'def fn(): pass\n'),
        _sf(f"src/%%{{init:{{}}}}%%/{key_sentinel}.py", "def s(): pass\n"),
        _sf("src/missing_ref.py", "from src import does_not_exist\n"),
    ]
    g = build_module_architecture_graph(files=unusual_files, incomplete_analysis=True)
    d1 = render_architecture_diagrams(g)
    d2 = render_architecture_diagrams(g)
    assert d1 == d2

    mod_diag = d1["module_dependencies"]
    assert mod_diag.startswith("flowchart LR\n")
    assert "%% Note: static analysis incomplete" in mod_diag
    assert "%%{init:" not in mod_diag
    assert key_sentinel not in mod_diag
    assert "[REDACTED]" in mod_diag
    assert "&quot;" in mod_diag
    assert "&quot," not in mod_diag
    assert "(unresolved)" in mod_diag

    # Toggling include_unresolved=False hides unresolved edges.
    no_unres = render_module_dependency_mermaid(g, include_unresolved=False, direction="INVALID")
    assert no_unres.startswith("flowchart LR\n")
    assert "(unresolved)" not in no_unres

    # Large graph truncation produces bounded diagram with comment.
    big_files = [_sf(f"big/m{i:02d}.py", f"from big import m{(i + 1) % 25:02d}\n") for i in range(25)]
    big_g = build_module_architecture_graph(files=big_files)
    big_diag = render_module_dependency_mermaid(big_g, max_nodes=8, max_edges=10)
    assert "%% Truncated: showing 8 of 25 nodes" in big_diag
    assert big_diag.count('-->|"imports"|') <= 10


def test_full_service_phase_e_integration_round_trip_and_privacy(tmp_path: Path) -> None:
    cred_sentinel = "PHASE_E_CRED_VAL_998877"
    (tmp_path / "requirements.txt").write_text("fastapi>=0.115\npytest>=8.0\n", encoding="utf-8")
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "app" / "main.py").write_text(
        "from fastapi import FastAPI\n"
        "from app.service import ItemService\n"
        "app = FastAPI()\n"
        "@app.get('/items')\n"
        "def items():\n"
        "    return ItemService().get_all()\n",
        encoding="utf-8",
    )
    (tmp_path / "app" / "service.py").write_text(
        f"API_KEY = '{cred_sentinel}'\n"
        "from app.repo import ItemRepository\n"
        "class ItemService:\n"
        "    def get_all(self):\n"
        "        return ItemRepository().fetch()\n",
        encoding="utf-8",
    )
    (tmp_path / "app" / "repo.py").write_text(
        "class ItemRepository:\n"
        "    def fetch(self):\n"
        "        return []\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_items.py").write_text(
        "import pytest\nfrom app.service import ItemService\ndef test_items():\n    assert ItemService().get_all() == []\n",
        encoding="utf-8",
    )
    (tmp_path / "app" / "broken_mod.py").write_text("def broken(:\n    pass\n", encoding="utf-8")

    r1 = IntelligenceService().analyze_project("proj-phase-e", tmp_path)
    r2 = IntelligenceService().analyze_project("proj-phase-e", tmp_path)

    mg1 = next(f for f in r1.findings if f.id == "proj-phase-e:intel:module_architecture_graph")
    mg2 = next(f for f in r2.findings if f.id == "proj-phase-e:intel:module_architecture_graph")
    assert mg1.category == "architecture_graph"
    assert mg1.evidence_status == EvidenceStatus.SOURCE_CONFIRMED
    assert mg1.metadata == mg2.metadata
    assert mg1.metadata["incomplete_analysis"] is True
    assert mg1.metadata["runtime_verified"] is False
    assert "module_dependencies" in mg1.metadata["mermaid_diagrams"]
    assert "layered_architecture" in mg1.metadata["mermaid_diagrams"]
    assert any(
        e["source"] == "module:tests/test_items.py"
        and e["target"] == "module:app/service.py"
        and e["relation"] == "tests"
        for e in mg1.metadata["edges"]
    )
    assert any(f.category == "architecture_relationship" for f in r1.findings)
    assert any(f.category == "architecture_pattern" for f in r1.findings)
    assert "Architecture patterns:" in r1.architecture_summary

    raw_json = r1.model_dump_json()
    round_tripped = IntelligenceReport.model_validate_json(raw_json)
    assert any(f.category == "architecture_graph" for f in round_tripped.findings)
    assert cred_sentinel not in raw_json


def test_build_module_graph_preserves_unknown_unresolved_kind() -> None:
    files = [_sf("only_mod.py", "from missing_pkg import x\n")]
    deps = [_dep("something-else")]
    graph = build_module_architecture_graph(files=files, deps=deps)
    # `missing_pkg` is neither stdlib nor internal -> external undeclared (inferred).
    ext_nodes = [n for n in graph.nodes if n.kind == GraphNodeKind.EXTERNAL_DEPENDENCY]
    assert len(ext_nodes) == 1
    assert ext_nodes[0].metadata["declared"] is False
