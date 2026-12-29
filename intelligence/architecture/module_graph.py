"""Typed internal module dependency and architecture graph builder (Phase E).

Reuses existing Phase A-D discoveries (``ScannedFile``, ``DeclaredDependency``,
``DependencyUsageReport``, ``ArchitectureGraph``, routes, clients, databases,
schemas, tests, infrastructure, and agents) to produce one deterministic,
evidence-backed ``TypedArchitectureGraph`` without executing repository code.

Design guarantees:
    - Resolves Python absolute, relative, ``src/``-layout, and package imports
      via stdlib ``ast.parse`` only.
    - Handles JS/TS static relative/bare/re-export/dynamic imports via
      comment-filtered patterns (documented limitation: not full JS/TS AST).
    - Distinguishes internal modules, stdlib/builtins, declared/undeclared
      external dependencies, and explicit unresolved imports (never guessed).
    - Deduplicates all nodes and edges with stable deterministic IDs.
    - Runs iterative Tarjan SCC cycle detection, bounded dependency chains,
      evidence-backed layer classification, potential layer-violation checks,
      and evidence-backed architecture pattern recognition.
    - Never retains raw source snippets, secrets, env values, or tokens.
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from intelligence.architecture.relationships import ArchitectureGraph
from intelligence.detectors.pattern_matcher import _filter_non_python_lines
from intelligence.discovery.agents.scope import _SECRET_LIKE_LITERAL_RE, dotted_name
from intelligence.discovery.apis.clients import ClientRecord
from intelligence.discovery.apis.routes import RouteRecord
from intelligence.discovery.databases.schema_extractor import SchemaExtractionResult
from intelligence.discovery.dependencies.usage_analyzer import (
    _STDLIB_MODULES,
    KNOWN_PACKAGE_TO_MODULES,
    DependencyUsageReport,
)
from intelligence.evidence.collector import (
    format_evidence_source,
    normalize_line_number,
    sanitize_snippet,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency, normalize_package_name
from shared.enums import EvidenceStatus
from shared.schemas import TechnologyMatch

MAX_GRAPH_NODES = 240
MAX_GRAPH_EDGES = 500
MAX_CYCLES = 30
MAX_CHAINS = 30
MAX_CHAIN_DEPTH = 8
MAX_UNRESOLVED_IMPORTS = 80
MAX_LAYER_VIOLATIONS = 50
MAX_EDGE_EVIDENCE = 5

_JS_TS_EXTS: tuple[str, ...] = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs")
_JS_TS_EXT_SET: frozenset[str] = frozenset(_JS_TS_EXTS)
_NODE_BUILTINS: frozenset[str] = frozenset(
    {
        "assert",
        "async_hooks",
        "buffer",
        "child_process",
        "cluster",
        "console",
        "crypto",
        "dgram",
        "dns",
        "events",
        "fs",
        "http",
        "http2",
        "https",
        "inspector",
        "module",
        "net",
        "os",
        "path",
        "perf_hooks",
        "process",
        "querystring",
        "readline",
        "repl",
        "stream",
        "string_decoder",
        "test",
        "timers",
        "tls",
        "tty",
        "url",
        "util",
        "v8",
        "vm",
        "worker_threads",
        "zlib",
    }
)

_JS_STATIC_IMPORT_RE = re.compile(
    r"""\b(?:import|export)\s+(?:(type)\s+)?(?:[^'";]+?\s+from\s+)?(['"])([^'"\s]+)\2"""
)
_JS_REQUIRE_RE = re.compile(r"""\brequire\s*\(\s*(['"])([^'"\s]+)\1\s*\)""")
_JS_DYNAMIC_IMPORT_RE = re.compile(r"""\bimport\s*\(\s*([^)]+?)\s*\)""")
_STRING_LIT_RE = re.compile(r"""^(['"])([^'"]+)\1$""")

_LAYER_ORDER: dict[str, int] = {
    "api": 0,
    "controller": 1,
    "service": 2,
    "repository": 3,
    "data": 4,
}


class GraphNodeKind(StrEnum):
    """Typed entity categories in the architecture graph."""

    PACKAGE = "package"
    MODULE = "module"
    TEST_MODULE = "test_module"
    ROUTE = "route"
    CONTROLLER = "controller"
    HANDLER = "handler"
    SERVICE = "service"
    REPOSITORY = "repository"
    MODEL = "model"
    DATABASE = "database"
    AUTH = "auth"
    EXTERNAL_API = "external_api"
    EXTERNAL_DEPENDENCY = "external_dependency"
    INFRASTRUCTURE = "infrastructure"
    UNRESOLVED = "unresolved"


class RelationshipProvenance(StrEnum):
    """How a graph edge was established from static evidence."""

    DIRECT = "direct"
    INFERRED = "inferred"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True)
class GraphEvidenceRef:
    """Bounded, snippet-free source reference attached to graph edges."""

    file_path: str
    line_start: int | None = None
    line_end: int | None = None
    source: str = ""
    snippet: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source or format_evidence_source(self.file_path, self.line_start),
            "file_path": self.file_path,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "snippet": None,
        }


@dataclass(frozen=True)
class GraphNode:
    """Typed node in the deterministic architecture graph."""

    id: str
    label: str
    kind: GraphNodeKind
    language: str | None = None
    file_path: str | None = None
    layer: str | None = None
    layer_basis: str = "unknown"  # evidence | convention_inferred | unknown
    verification_status: EvidenceStatus = EvidenceStatus.SOURCE_CONFIRMED
    confidence: float = 1.0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "kind": self.kind.value,
            "language": self.language,
            "file_path": self.file_path,
            "layer": self.layer,
            "layer_basis": self.layer_basis,
            "verification_status": self.verification_status.value,
            "confidence": round(self.confidence, 3),
            "metadata": dict(sorted(self.metadata.items())),
        }


@dataclass(frozen=True)
class GraphEdge:
    """Typed directed relationship between two graph nodes."""

    id: str
    source: str
    target: str
    relation: str
    provenance: RelationshipProvenance
    verification_status: EvidenceStatus
    confidence: float
    evidence: tuple[GraphEvidenceRef, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "target": self.target,
            "relation": self.relation,
            "provenance": self.provenance.value,
            "verification_status": self.verification_status.value,
            "confidence": round(self.confidence, 3),
            "evidence": [ref.to_dict() for ref in self.evidence],
            "metadata": dict(sorted(self.metadata.items())),
        }


@dataclass(frozen=True)
class CircularDependency:
    """Canonical representation of a detected dependency cycle."""

    cycle_id: str
    nodes: tuple[str, ...]
    kind: str  # module_cycle | component_cycle
    type_checking_only: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "cycle_id": self.cycle_id,
            "nodes": list(self.nodes),
            "kind": self.kind,
            "type_checking_only": self.type_checking_only,
        }


@dataclass(frozen=True)
class LayerViolation:
    """Potential architectural layer boundary violation supported by static evidence."""

    source: str
    target: str
    source_layer: str
    target_layer: str
    reason: str
    provenance: RelationshipProvenance
    confidence: float
    evidence: tuple[GraphEvidenceRef, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "source_layer": self.source_layer,
            "target_layer": self.target_layer,
            "reason": self.reason,
            "provenance": self.provenance.value,
            "confidence": round(self.confidence, 3),
            "evidence": [ref.to_dict() for ref in self.evidence],
        }


@dataclass(frozen=True)
class ArchitecturePattern:
    """Evidence-backed architectural pattern with explicit verification status."""

    pattern_id: str
    name: str
    verification_status: EvidenceStatus
    confidence: float
    evidence_summary: str
    supporting_nodes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "pattern_id": self.pattern_id,
            "name": self.name,
            "verification_status": self.verification_status.value,
            "confidence": round(self.confidence, 3),
            "evidence_summary": self.evidence_summary,
            "supporting_nodes": list(self.supporting_nodes),
        }


@dataclass(frozen=True)
class ModuleImportStats:
    """Aggregate import-resolution counts across analyzed source files."""

    internal_imports: int = 0
    external_imports: int = 0
    stdlib_imports: int = 0
    unresolved_imports: int = 0
    dynamic_imports: int = 0
    python_parse_errors: int = 0
    error_files: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "internal_imports": self.internal_imports,
            "external_imports": self.external_imports,
            "stdlib_imports": self.stdlib_imports,
            "unresolved_imports": self.unresolved_imports,
            "dynamic_imports": self.dynamic_imports,
            "python_parse_errors": self.python_parse_errors,
            "error_files": list(self.error_files),
        }


@dataclass
class TypedArchitectureGraph:
    """Complete deterministic, bounded Phase E architecture graph and analysis."""

    nodes: list[GraphNode] = field(default_factory=list)
    edges: list[GraphEdge] = field(default_factory=list)
    cycles: list[CircularDependency] = field(default_factory=list)
    dependency_chains: list[list[str]] = field(default_factory=list)
    layers: dict[str, list[str]] = field(default_factory=dict)
    layer_violations: list[LayerViolation] = field(default_factory=list)
    patterns: list[ArchitecturePattern] = field(default_factory=list)
    disconnected_modules: list[str] = field(default_factory=list)
    unresolved_imports: list[dict[str, Any]] = field(default_factory=list)
    unresolved_modules: list[str] = field(default_factory=list)
    stats: ModuleImportStats = field(default_factory=ModuleImportStats)
    nodes_truncated: bool = False
    edges_truncated: bool = False
    cycles_truncated: bool = False
    chains_truncated: bool = False
    violations_truncated: bool = False
    unresolved_truncated: bool = False
    incomplete_analysis: bool = False
    runtime_verified: bool = False

    def to_metadata(self) -> dict[str, Any]:
        """Serialize deterministically into JSON-safe metadata with zero raw snippets."""
        node_counts: dict[str, int] = defaultdict(int)
        for n in self.nodes:
            node_counts[n.kind.value] += 1
        prov_counts: dict[str, int] = defaultdict(int)
        for e in self.edges:
            prov_counts[e.provenance.value] += 1

        return {
            "node_count": len(self.nodes),
            "edge_count": len(self.edges),
            "node_counts_by_kind": dict(sorted(node_counts.items())),
            "edge_counts_by_provenance": dict(sorted(prov_counts.items())),
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
            "cycles": [c.to_dict() for c in self.cycles],
            "dependency_chains": [list(ch) for ch in self.dependency_chains],
            "layers": {k: list(v) for k, v in sorted(self.layers.items())},
            "layer_violations": [lv.to_dict() for lv in self.layer_violations],
            "patterns": [p.to_dict() for p in self.patterns],
            "disconnected_modules": list(self.disconnected_modules),
            "unresolved_imports": [dict(sorted(u.items())) for u in self.unresolved_imports],
            "unresolved_modules": list(self.unresolved_modules),
            "stats": self.stats.to_dict(),
            "nodes_truncated": self.nodes_truncated,
            "edges_truncated": self.edges_truncated,
            "cycles_truncated": self.cycles_truncated,
            "chains_truncated": self.chains_truncated,
            "violations_truncated": self.violations_truncated,
            "unresolved_truncated": self.unresolved_truncated,
            "incomplete_analysis": self.incomplete_analysis,
            "runtime_verified": False,
        }


def _norm_rel(path: str) -> str:
    cleaned = path.replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.lstrip("/")


def _safe_label(raw: str, max_len: int = 64) -> str:
    if not raw or _SECRET_LIKE_LITERAL_RE.search(raw):
        return "[REDACTED]"
    san = sanitize_snippet(raw, max_length=max_len)
    if not san:
        return "unknown"
    return san


def _is_test_path(rel_path: str) -> bool:
    norm = _norm_rel(rel_path).lower()
    fname = norm.rsplit("/", 1)[-1]
    parts = norm.split("/")
    if fname.endswith(".py"):
        return (
            fname.startswith("test_")
            or fname.endswith("_test.py")
            or fname == "conftest.py"
            or "tests" in parts
            or "test" in parts
        )
    if any(norm.endswith(ext) for ext in _JS_TS_EXTS):
        return (
            bool(re.search(r"(?:\.test|\.spec|_test|_spec)\.(?:[cm]?[jt]sx?)$", fname))
            or "/__tests__/" in f"/{norm}"
        )
    return False


def _make_ref(file_path: str, line_number: int | None) -> GraphEvidenceRef:
    ln = normalize_line_number(line_number)
    norm_fp = _norm_rel(file_path)
    return GraphEvidenceRef(
        file_path=norm_fp,
        line_start=ln,
        line_end=ln,
        source=format_evidence_source(norm_fp, ln),
        snippet=None,
    )


def _dir_of(rel_path: str) -> str:
    norm = _norm_rel(rel_path)
    return norm.rsplit("/", 1)[0] if "/" in norm else ""


def _resolve_relative_posix(base_dir: str, spec: str) -> str | None:
    parts = [p for p in base_dir.split("/") if p]
    for seg in spec.split("/"):
        if not seg or seg == ".":
            continue
        if seg == "..":
            if not parts:
                return None
            parts.pop()
        else:
            parts.append(seg)
    return "/".join(parts)


def _build_python_index(
    files: Sequence[ScannedFile],
) -> tuple[dict[str, str], frozenset[str], dict[str, str]]:
    """Build ``module_name -> rel_path``, internal roots, and ``rel_path -> module_name``."""
    mod_to_file: dict[str, str] = {}
    file_to_mod: dict[str, str] = {}
    roots: set[str] = set()

    for f in sorted(files, key=lambda item: _norm_rel(item.relative_path)):
        if f.extension.lower() != ".py":
            continue
        norm = _norm_rel(f.relative_path)
        if not norm:
            continue
        parts = norm.split("/")
        if len(parts) == 1:
            stem = parts[0][:-3] if parts[0].endswith(".py") else parts[0]
            if stem and not stem.startswith("__"):
                roots.add(stem)
        else:
            if parts[0] and not parts[0].startswith("__"):
                roots.add(parts[0])
            if parts[0] == "src" and len(parts) >= 2:
                nested = parts[1]
                stem_n = nested[:-3] if len(parts) == 2 and nested.endswith(".py") else nested
                if stem_n and not stem_n.startswith("__"):
                    roots.add(stem_n)

        if norm.endswith("/__init__.py"):
            mod = norm[:-12].replace("/", ".")
        elif norm == "__init__.py":
            mod = ""
        elif norm.endswith(".py"):
            mod = norm[:-3].replace("/", ".")
        else:
            continue

        if mod:
            mod_to_file.setdefault(mod, norm)
            file_to_mod[norm] = mod
            if mod.startswith("src."):
                alt = mod[4:]
                if alt:
                    mod_to_file.setdefault(alt, norm)
                    file_to_mod[norm] = alt
        else:
            file_to_mod[norm] = "__init__"

    return mod_to_file, frozenset(roots), file_to_mod


def _build_declared_python_map(
    deps: Sequence[DeclaredDependency],
) -> dict[str, list[str]]:
    """Map importable top-level Python module names -> sorted declared normalized packages."""
    mod_to_pkgs: dict[str, set[str]] = defaultdict(set)
    for dep in deps:
        if dep.ecosystem not in {"python", "unknown"} or dep.group == "unresolved":
            continue
        norm_pkg = dep.normalized_name or normalize_package_name(dep.name, dep.ecosystem)
        if not norm_pkg:
            continue
        mapped = KNOWN_PACKAGE_TO_MODULES.get(norm_pkg)
        if mapped:
            for mod_path in mapped:
                top = mod_path.split(".", 1)[0]
                if top:
                    mod_to_pkgs[top].add(norm_pkg)
        else:
            # Conservative exact-name normalization match (e.g. my_pkg -> my-pkg).
            guessed_top = norm_pkg.replace("-", "_")
            mod_to_pkgs[guessed_top].add(norm_pkg)
    return {k: sorted(v) for k, v in mod_to_pkgs.items()}


def _build_declared_npm_set(deps: Sequence[DeclaredDependency]) -> frozenset[str]:
    names: set[str] = set()
    for dep in deps:
        if dep.ecosystem in {"npm", "unknown"} and dep.group != "unresolved":
            norm = dep.normalized_name or normalize_package_name(dep.name, dep.ecosystem)
            if norm:
                names.add(norm)
    return frozenset(names)


def _npm_package_root(spec: str) -> str:
    if spec.startswith("@") and "/" in spec:
        parts = spec.split("/")
        return "/".join(parts[:2])
    return spec.split("/", 1)[0]


def _resolve_python_abs_target(
    module: str,
    symbol: str | None,
    mod_to_file: dict[str, str],
) -> str | None:
    if symbol:
        cand = f"{module}.{symbol}" if module else symbol
        if cand in mod_to_file:
            return mod_to_file[cand]
    if module in mod_to_file:
        return mod_to_file[module]
    return None


def _resolve_python_relative_base(rel_path: str, level: int) -> str | None:
    """Resolve package dotted name for a relative import ``level >= 1``."""
    norm = _norm_rel(rel_path)
    is_src_layout = norm.startswith("src/")
    effective = norm[4:] if is_src_layout else norm
    parts = effective.split("/")
    pkg_parts = parts[:-1]  # Directory containing the module (or package itself for __init__.py).
    up = level - 1
    if up >= len(pkg_parts):
        return None
    if up > 0:
        pkg_parts = pkg_parts[: len(pkg_parts) - up]
    return ".".join(pkg_parts)


def _is_type_checking_guard(test: ast.expr) -> bool:
    name = dotted_name(test)
    return name in {"TYPE_CHECKING", "typing.TYPE_CHECKING", "typing_extensions.TYPE_CHECKING"}


def _collect_python_imports(
    tree: ast.Module,
) -> tuple[list[tuple[ast.stmt, bool]], list[tuple[int | None, str | None, str]]]:
    """Return ``(import_stmt, in_type_checking)`` list and dynamic import call records."""
    imports: list[tuple[ast.stmt, bool]] = []
    dynamic_calls: list[tuple[int | None, str | None, str]] = []

    def _visit(stmts: Sequence[ast.stmt], *, in_tc: bool) -> None:
        for stmt in stmts:
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                imports.append((stmt, in_tc))
            elif isinstance(stmt, ast.If):
                child_tc = in_tc or _is_type_checking_guard(stmt.test)
                _visit(stmt.body, in_tc=child_tc)
                _visit(stmt.orelse, in_tc=in_tc)
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                _visit(stmt.body, in_tc=in_tc)
            elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith)):
                _visit(stmt.body, in_tc=in_tc)
                orelse = getattr(stmt, "orelse", ())
                if orelse:
                    _visit(orelse, in_tc=in_tc)
            elif isinstance(stmt, ast.Try):
                _visit(stmt.body, in_tc=in_tc)
                for h in stmt.handlers:
                    _visit(h.body, in_tc=in_tc)
                _visit(stmt.orelse, in_tc=in_tc)
                _visit(stmt.finalbody, in_tc=in_tc)
            elif hasattr(ast, "Match") and isinstance(stmt, ast.Match):
                for case in stmt.cases:
                    _visit(case.body, in_tc=in_tc)

    _visit(tree.body, in_tc=False)

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            callee = dotted_name(node.func)
            if callee in {"importlib.import_module", "import_module", "__import__"}:
                ln = normalize_line_number(getattr(node, "lineno", None))
                lit: str | None = None
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    candidate = node.args[0].value.strip()
                    if candidate and not _SECRET_LIKE_LITERAL_RE.search(candidate) and len(candidate) <= 100:
                        lit = candidate
                dynamic_calls.append((ln, lit, callee))

    return imports, dynamic_calls


def _resolve_jsts_relative(
    base_dir: str,
    spec: str,
    all_file_set: frozenset[str],
) -> str | None:
    joined = _resolve_relative_posix(base_dir, spec)
    if joined is None:
        return None
    candidates: list[str] = [joined]
    if joined.endswith((".js", ".jsx", ".mjs", ".cjs")):
        stem = joined.rsplit(".", 1)[0]
        for ts_ext in (".ts", ".tsx", ".mts", ".cts"):
            candidates.append(f"{stem}{ts_ext}")
    for ext in _JS_TS_EXTS:
        candidates.append(f"{joined}{ext}")
    for ext in _JS_TS_EXTS:
        candidates.append(f"{joined}/index{ext}")
    for cand in candidates:
        if cand in all_file_set:
            return cand
    return None


def _tarjan_sccs(adj: dict[str, list[str]]) -> list[list[str]]:
    """Iterative Tarjan SCC algorithm returning sorted SCCs of size >= 2."""
    all_nodes = sorted(set(adj.keys()) | {dst for dsts in adj.values() for dst in dsts})
    index_counter = 0
    indices: dict[str, int] = {}
    lowlinks: dict[str, int] = {}
    on_stack: set[str] = set()
    tarjan_stack: list[str] = []
    sccs: list[list[str]] = []

    for root in all_nodes:
        if root in indices:
            continue
        call_stack: list[tuple[str, int]] = [(root, 0)]
        indices[root] = index_counter
        lowlinks[root] = index_counter
        index_counter += 1
        tarjan_stack.append(root)
        on_stack.add(root)

        while call_stack:
            v, next_idx = call_stack[-1]
            nbrs = adj.get(v, [])
            if next_idx < len(nbrs):
                call_stack[-1] = (v, next_idx + 1)
                w = nbrs[next_idx]
                if w not in indices:
                    indices[w] = index_counter
                    lowlinks[w] = index_counter
                    index_counter += 1
                    tarjan_stack.append(w)
                    on_stack.add(w)
                    call_stack.append((w, 0))
                elif w in on_stack:
                    lowlinks[v] = min(lowlinks[v], indices[w])
            else:
                call_stack.pop()
                if call_stack:
                    parent = call_stack[-1][0]
                    lowlinks[parent] = min(lowlinks[parent], lowlinks[v])
                if lowlinks[v] == indices[v]:
                    comp: list[str] = []
                    while True:
                        member = tarjan_stack.pop()
                        on_stack.remove(member)
                        comp.append(member)
                        if member == v:
                            break
                    if len(comp) >= 2:
                        sccs.append(sorted(comp))

    sccs.sort()
    return sccs


def _extract_canonical_cycle(scc: list[str], adj: dict[str, list[str]]) -> tuple[str, ...]:
    """Return a deterministic shortest simple cycle starting at the min node in ``scc``."""
    scc_set = set(scc)
    start = scc[0]
    queue: deque[list[str]] = deque([[start]])
    visited_states: set[str] = set()
    while queue:
        path = queue.popleft()
        cur = path[-1]
        for nxt in adj.get(cur, []):
            if nxt not in scc_set:
                continue
            if nxt == start and len(path) >= 2:
                return tuple([*path, start])
            if nxt not in path and nxt not in visited_states and len(path) < 12:
                visited_states.add(nxt)
                queue.append([*path, nxt])
    return tuple([*scc[:12], scc[0]])


def _detect_cycles(
    edges: Sequence[GraphEdge],
    *,
    allowed_relations: frozenset[str],
    kind: str,
) -> tuple[list[CircularDependency], bool]:
    adj_sets: dict[str, set[str]] = defaultdict(set)
    edge_lookup: dict[tuple[str, str], GraphEdge] = {}
    for e in edges:
        if e.relation not in allowed_relations or e.source == e.target:
            continue
        adj_sets[e.source].add(e.target)
        edge_lookup.setdefault((e.source, e.target), e)

    adj = {k: sorted(v) for k, v in sorted(adj_sets.items())}
    sccs = _tarjan_sccs(adj)
    cycles: list[CircularDependency] = []
    seen_ids: set[str] = set()
    truncated = False

    for scc in sccs:
        if len(cycles) >= MAX_CYCLES:
            truncated = True
            break
        ring = _extract_canonical_cycle(scc, adj)
        body = ring[:-1]
        min_idx = min(range(len(body)), key=lambda i: body[i])
        rotated = body[min_idx:] + body[:min_idx] + (body[min_idx],)
        cycle_id = f"{kind}:" + "->".join(rotated)
        if cycle_id in seen_ids:
            continue
        seen_ids.add(cycle_id)
        tc_only = False
        if kind == "module_cycle":
            pairs = list(zip(rotated, rotated[1:], strict=False))
            tc_flags = [
                bool(edge_lookup[pair].metadata.get("type_checking_only"))
                for pair in pairs
                if pair in edge_lookup
            ]
            tc_only = any(tc_flags)
        cycles.append(
            CircularDependency(
                cycle_id=cycle_id,
                nodes=rotated,
                kind=kind,
                type_checking_only=tc_only,
            )
        )

    cycles.sort(key=lambda c: c.cycle_id)
    return cycles, truncated


def _compute_dependency_chains(
    edges: Sequence[GraphEdge],
    nodes_by_id: dict[str, GraphNode],
) -> tuple[list[list[str]], bool]:
    """Compute bounded deterministic import chains of length >= 3 from root modules."""
    adj_sets: dict[str, set[str]] = defaultdict(set)
    indeg: dict[str, int] = defaultdict(int)
    mod_ids: set[str] = set()

    for nid, n in nodes_by_id.items():
        if n.kind == GraphNodeKind.MODULE:
            mod_ids.add(nid)
    for e in edges:
        if e.relation != "imports" or e.source not in mod_ids or e.target not in mod_ids:
            continue
        if e.source == e.target:
            continue
        if e.target not in adj_sets[e.source]:
            adj_sets[e.source].add(e.target)
            indeg[e.target] += 1

    adj = {k: sorted(v) for k, v in sorted(adj_sets.items())}
    roots = sorted(nid for nid in adj if indeg[nid] == 0)
    if not roots:
        roots = sorted(adj.keys())[:10]

    chains: list[list[str]] = []
    truncated = False
    for root in roots:
        if len(chains) >= MAX_CHAINS:
            truncated = True
            break
        queue: deque[list[str]] = deque([[root]])
        while queue:
            path = queue.popleft()
            last = path[-1]
            nexts = [nxt for nxt in adj.get(last, []) if nxt not in path]
            if not nexts or len(path) >= MAX_CHAIN_DEPTH:
                if len(path) >= 3:
                    chains.append(path)
                    if len(chains) >= MAX_CHAINS:
                        truncated = True
                        break
                continue
            for nxt in nexts[:4]:
                queue.append([*path, nxt])

    chains.sort()
    return chains, truncated


def _arch_layer_to_canonical(arch_layer: str) -> str:
    mapping = {
        "route": "api",
        "handler": "controller",
        "controller": "controller",
        "service": "service",
        "repository": "repository",
        "model": "data",
        "database": "data",
        "auth": "security",
        "external_api": "integration",
    }
    return mapping.get(arch_layer, "unclassified")


def _arch_node_kind(arch_layer: str) -> GraphNodeKind:
    mapping = {
        "route": GraphNodeKind.ROUTE,
        "controller": GraphNodeKind.CONTROLLER,
        "handler": GraphNodeKind.HANDLER,
        "service": GraphNodeKind.SERVICE,
        "repository": GraphNodeKind.REPOSITORY,
        "model": GraphNodeKind.MODEL,
        "database": GraphNodeKind.DATABASE,
        "auth": GraphNodeKind.AUTH,
        "external_api": GraphNodeKind.EXTERNAL_API,
    }
    return mapping.get(arch_layer, GraphNodeKind.MODULE)


def _detect_layer_violations(
    edges: Sequence[GraphEdge],
    nodes_by_id: dict[str, GraphNode],
) -> tuple[list[LayerViolation], bool]:
    """Identify potential layer violations strictly between evidence-backed non-test layers."""
    has_middle_layer = any(
        n.layer in {"service", "repository"} and n.layer_basis != "unknown"
        for n in nodes_by_id.values()
    )
    violations: list[LayerViolation] = []
    seen: set[tuple[str, str, str, str]] = set()
    truncated = False

    for e in edges:
        if e.relation not in {"imports", "calls_or_uses", "imports_or_uses", "references_model"}:
            continue
        if e.metadata.get("type_checking_only"):
            continue
        src = nodes_by_id.get(e.source)
        dst = nodes_by_id.get(e.target)
        if not src or not dst:
            continue
        if src.kind == GraphNodeKind.TEST_MODULE or dst.kind == GraphNodeKind.TEST_MODULE:
            continue
        if not src.layer or not dst.layer or src.layer == dst.layer:
            continue
        if src.layer not in _LAYER_ORDER or dst.layer not in _LAYER_ORDER:
            continue
        if src.layer_basis == "unknown" or dst.layer_basis == "unknown":
            continue

        src_rank = _LAYER_ORDER[src.layer]
        dst_rank = _LAYER_ORDER[dst.layer]
        reason: str | None = None
        if src_rank > dst_rank:
            reason = f"Lower layer '{src.layer}' depends on higher layer '{dst.layer}'."
        elif (
            src.layer in {"api", "controller"}
            and dst.layer == "data"
            and has_middle_layer
            and e.provenance == RelationshipProvenance.DIRECT
        ):
            reason = (
                f"Layer '{src.layer}' accesses '{dst.layer}' directly while "
                "intermediate service/repository layers exist."
            )

        if not reason:
            continue
        key = (e.source, e.target, src.layer, dst.layer)
        if key in seen:
            continue
        if len(violations) >= MAX_LAYER_VIOLATIONS:
            truncated = True
            break
        seen.add(key)
        conf = 0.85 if (src.layer_basis == "evidence" and dst.layer_basis == "evidence") else 0.7
        violations.append(
            LayerViolation(
                source=e.source,
                target=e.target,
                source_layer=src.layer,
                target_layer=dst.layer,
                reason=reason,
                provenance=e.provenance,
                confidence=conf,
                evidence=e.evidence,
            )
        )

    violations.sort(key=lambda v: (v.source, v.target, v.source_layer, v.target_layer))
    return violations, truncated


def _detect_architecture_patterns(
    *,
    nodes_by_id: dict[str, GraphNode],
    edges: Sequence[GraphEdge],
    arch_graph: ArchitectureGraph | None,
    cycles: Sequence[CircularDependency],
    infrastructure: Sequence[TechnologyMatch],
    agents: Sequence[TechnologyMatch],
) -> list[ArchitecturePattern]:
    patterns: list[ArchitecturePattern] = []

    present_app_layers = sorted(
        {
            n.layer
            for n in nodes_by_id.values()
            if n.layer in _LAYER_ORDER and n.layer_basis != "unknown"
        },
        key=lambda lyr: _LAYER_ORDER[lyr],
    )
    direct_flows = [
        flow
        for flow in (arch_graph.flows if arch_graph is not None else [])
        if len(
            {
                nodes_by_id[nid].layer
                for nid in flow
                if nid in nodes_by_id and nodes_by_id[nid].layer in _LAYER_ORDER
            }
        )
        >= 3
    ]
    if direct_flows:
        patterns.append(
            ArchitecturePattern(
                pattern_id="layered_architecture",
                name="Layered Architecture",
                verification_status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.9,
                evidence_summary=(
                    f"Observed {len(direct_flows)} traced flow(s) spanning 3+ layers "
                    f"({', '.join(present_app_layers)}). Static evidence only."
                ),
                supporting_nodes=tuple(sorted(direct_flows[0][:6])),
            )
        )
    elif len(present_app_layers) >= 3:
        patterns.append(
            ArchitecturePattern(
                pattern_id="layered_architecture",
                name="Layered Architecture",
                verification_status=EvidenceStatus.INFERRED,
                confidence=0.7,
                evidence_summary=(
                    f"Observed 3+ distinct layers ({', '.join(present_app_layers)}) "
                    "without a single continuous traced flow across all 3."
                ),
                supporting_nodes=tuple(present_app_layers),
            )
        )

    repo_nodes = sorted(nid for nid, n in nodes_by_id.items() if n.kind == GraphNodeKind.REPOSITORY)
    if repo_nodes:
        incoming_direct = {
            e.target for e in edges if e.target in repo_nodes and e.provenance == RelationshipProvenance.DIRECT
        }
        outgoing_data = {
            e.source
            for e in edges
            if e.source in repo_nodes
            and e.target in nodes_by_id
            and nodes_by_id[e.target].kind in {GraphNodeKind.MODEL, GraphNodeKind.DATABASE}
        }
        if incoming_direct & outgoing_data:
            patterns.append(
                ArchitecturePattern(
                    pattern_id="repository_pattern",
                    name="Repository Pattern",
                    verification_status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.9,
                    evidence_summary="Repository component(s) sit directly between callers and model/database entities.",
                    supporting_nodes=tuple(sorted(incoming_direct & outgoing_data)[:8]),
                )
            )
        else:
            patterns.append(
                ArchitecturePattern(
                    pattern_id="repository_pattern",
                    name="Repository Pattern",
                    verification_status=EvidenceStatus.INFERRED,
                    confidence=0.65,
                    evidence_summary="Repository symbol(s) detected without complete caller-to-data edges.",
                    supporting_nodes=tuple(repo_nodes[:8]),
                )
            )

    route_nodes = sorted(nid for nid, n in nodes_by_id.items() if n.kind == GraphNodeKind.ROUTE)
    if len(route_nodes) >= 2:
        patterns.append(
            ArchitecturePattern(
                pattern_id="api_router_endpoints",
                name="Route/Handler API Architecture",
                verification_status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.92,
                evidence_summary=f"Extracted {len(route_nodes)} static route endpoint node(s) with handler links.",
                supporting_nodes=tuple(route_nodes[:8]),
            )
        )

    ext_api_nodes = sorted(nid for nid, n in nodes_by_id.items() if n.kind == GraphNodeKind.EXTERNAL_API)
    if ext_api_nodes:
        svc_adapters = sorted(
            e.source
            for e in edges
            if e.relation == "calls_external_api"
            and e.source in nodes_by_id
            and nodes_by_id[e.source].kind in {GraphNodeKind.SERVICE, GraphNodeKind.MODULE}
        )
        patterns.append(
            ArchitecturePattern(
                pattern_id="external_service_integration",
                name="External Service Integration",
                verification_status=(
                    EvidenceStatus.SOURCE_CONFIRMED if svc_adapters else EvidenceStatus.INFERRED
                ),
                confidence=0.88 if svc_adapters else 0.72,
                evidence_summary=(
                    f"Detected {len(ext_api_nodes)} outbound external API client node(s) "
                    "from static call sites."
                ),
                supporting_nodes=tuple(ext_api_nodes[:8]),
            )
        )

    pkg_nodes = sorted(nid for nid, n in nodes_by_id.items() if n.kind == GraphNodeKind.PACKAGE)
    cross_pkg_edges = 0
    for e in edges:
        if e.relation != "imports":
            continue
        sn = nodes_by_id.get(e.source)
        dn = nodes_by_id.get(e.target)
        if sn and dn and sn.file_path and dn.file_path:
            if _dir_of(sn.file_path) != _dir_of(dn.file_path):
                cross_pkg_edges += 1
    if len(pkg_nodes) >= 2 and cross_pkg_edges > 0 and not cycles:
        patterns.append(
            ArchitecturePattern(
                pattern_id="acyclic_modular_structure",
                name="Acyclic Modular Dependencies",
                verification_status=EvidenceStatus.INFERRED,
                confidence=0.72,
                evidence_summary=(
                    f"Observed {cross_pkg_edges} cross-package static import(s) across "
                    f"{len(pkg_nodes)} package(s) with no detected import cycles."
                ),
                supporting_nodes=tuple(pkg_nodes[:8]),
            )
        )

    source_agents = [a.name for a in agents if a.status == EvidenceStatus.SOURCE_CONFIRMED]
    if source_agents:
        patterns.append(
            ArchitecturePattern(
                pattern_id="agent_orchestration",
                name="AI Agent / MCP Orchestration",
                verification_status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.95,
                evidence_summary=(
                    f"Source-confirmed agent/MCP orchestration: {', '.join(sorted(source_agents))}."
                ),
                supporting_nodes=tuple(sorted(source_agents)[:8]),
            )
        )

    infra_cats = {m.category for m in infrastructure if m.status == EvidenceStatus.CONFIGURATION_CONFIRMED}
    if infra_cats & {"container", "orchestration", "kubernetes", "helm"} and "ci_cd" in infra_cats:
        patterns.append(
            ArchitecturePattern(
                pattern_id="containerized_cicd",
                name="Containerized CI/CD Configuration",
                verification_status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                confidence=0.9,
                evidence_summary="Both container/orchestration and CI/CD configurations exist (runtime not verified).",
                supporting_nodes=tuple(sorted(infra_cats)[:8]),
            )
        )

    patterns.sort(key=lambda p: p.pattern_id)
    return patterns


def extract_file_import_facts(file: ScannedFile) -> dict[str, Any]:
    """Extract strictly file-local, JSON-safe raw static import facts (zero resolution).

    Safe for SHA-256 per-file caching: never resolves targets against other
    files, never stores raw source lines, and scrubs credential-like dynamic
    import literals before returning.
    """
    if not file.is_readable or file.scan_status != "scanned" or not isinstance(file.content, str):
        return {"kind": "none", "parse_error": False}

    norm = _norm_rel(file.relative_path)
    ext = file.extension.lower()
    if ext == ".py":
        try:
            tree = ast.parse(file.content, filename=norm)
        except (SyntaxError, ValueError, TypeError):
            return {"kind": "python", "parse_error": True, "imports": [], "from_imports": [], "dynamic_calls": []}
        import_stmts, dyn_calls = _collect_python_imports(tree)
        imports_out: list[list[Any]] = []
        from_imports_out: list[list[Any]] = []
        for stmt, in_tc in import_stmts:
            ln = normalize_line_number(getattr(stmt, "lineno", None))
            if isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    imports_out.append([ln, alias.name, in_tc])
            elif isinstance(stmt, ast.ImportFrom):
                from_imports_out.append(
                    [ln, stmt.level or 0, stmt.module, [alias.name for alias in stmt.names], in_tc]
                )
        dyn_out: list[list[Any]] = [[d_ln, lit_mod, callee] for d_ln, lit_mod, callee in dyn_calls]
        return {
            "kind": "python",
            "parse_error": False,
            "imports": imports_out,
            "from_imports": from_imports_out,
            "dynamic_calls": dyn_out,
        }

    if ext in _JS_TS_EXT_SET:
        norm_ext = ".js" if ext in {".mjs", ".cjs"} else (".ts" if ext in {".mts", ".cts"} else ext)
        code = "\n".join(_filter_non_python_lines(norm_ext, file.content.splitlines()))
        static_specs: list[list[Any]] = []
        for m in _JS_STATIC_IMPORT_RE.finditer(code):
            if m.group(1):
                continue
            static_specs.append([code.count("\n", 0, m.start()) + 1, m.group(3)])
        for m in _JS_REQUIRE_RE.finditer(code):
            static_specs.append([code.count("\n", 0, m.start()) + 1, m.group(2)])
        dynamic_specs: list[list[Any]] = []
        for dm in _JS_DYNAMIC_IMPORT_RE.finditer(code):
            ln_d = code.count("\n", 0, dm.start()) + 1
            arg = dm.group(1).strip()
            lit_m = _STRING_LIT_RE.match(arg)
            safe_lit: str | None = None
            if lit_m:
                cand = lit_m.group(2).strip()
                if cand and not _SECRET_LIKE_LITERAL_RE.search(cand) and len(cand) <= 100:
                    safe_lit = cand
            dynamic_specs.append([ln_d, safe_lit])
        return {
            "kind": "jsts",
            "parse_error": False,
            "static_specs": static_specs,
            "dynamic_specs": dynamic_specs,
        }

    return {"kind": "none", "parse_error": False}


def build_module_architecture_graph(
    *,
    files: Sequence[ScannedFile],
    deps: Sequence[DeclaredDependency] = (),
    usage_report: DependencyUsageReport | None = None,
    arch_graph: ArchitectureGraph | None = None,
    routes: Sequence[RouteRecord] = (),
    clients: Sequence[ClientRecord] = (),
    databases: Sequence[TechnologyMatch] = (),
    schema: SchemaExtractionResult | None = None,
    test_matches: Sequence[TechnologyMatch] = (),
    infrastructure: Sequence[TechnologyMatch] = (),
    agents: Sequence[TechnologyMatch] = (),
    incomplete_analysis: bool = False,
    import_facts_by_file: Mapping[str, dict[str, Any]] | None = None,
) -> TypedArchitectureGraph:
    """Build one unified, deterministic, evidence-backed typed architecture graph."""
    nodes_by_id: dict[str, GraphNode] = {}
    edges_by_key: dict[tuple[str, str, str], GraphEdge] = {}
    nodes_truncated = False
    edges_truncated = False

    def _upsert_node(node: GraphNode) -> bool:
        nonlocal nodes_truncated
        if node.id in nodes_by_id:
            existing = nodes_by_id[node.id]
            # Upgrade layer strictly from evidence when previously unknown/inferred.
            if (
                existing.layer_basis == "unknown"
                and node.layer_basis != "unknown"
                and node.layer is not None
            ) or (
                existing.layer_basis == "convention_inferred"
                and node.layer_basis == "evidence"
                and node.layer is not None
            ):
                nodes_by_id[node.id] = GraphNode(
                    id=existing.id,
                    label=existing.label,
                    kind=existing.kind,
                    language=existing.language or node.language,
                    file_path=existing.file_path or node.file_path,
                    layer=node.layer,
                    layer_basis=node.layer_basis,
                    verification_status=existing.verification_status,
                    confidence=max(existing.confidence, node.confidence),
                    metadata={**existing.metadata, **node.metadata},
                )
            return True
        if len(nodes_by_id) >= MAX_GRAPH_NODES:
            nodes_truncated = True
            return False
        nodes_by_id[node.id] = node
        return True

    def _add_edge(
        source: str,
        target: str,
        relation: str,
        provenance: RelationshipProvenance,
        verification_status: EvidenceStatus,
        confidence: float,
        evidence_ref: GraphEvidenceRef | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        nonlocal edges_truncated
        if source == target or source not in nodes_by_id or target not in nodes_by_id:
            return
        key = (source, relation, target)
        meta = dict(metadata) if metadata else {}
        if key in edges_by_key:
            prev = edges_by_key[key]
            # Merge evidence references deterministically without inflating duplicates.
            merged_ev = list(prev.evidence)
            if evidence_ref is not None:
                ref_keys = {(r.file_path, r.line_start, r.source) for r in merged_ev}
                if (evidence_ref.file_path, evidence_ref.line_start, evidence_ref.source) not in ref_keys:
                    if len(merged_ev) < MAX_EDGE_EVIDENCE:
                        merged_ev.append(evidence_ref)
                        merged_ev.sort(key=lambda r: (r.file_path, r.line_start or 0, r.source))
            # Direct provenance beats inferred; non-type-checking beats type-checking-only.
            rank = {
                RelationshipProvenance.DIRECT: 0,
                RelationshipProvenance.INFERRED: 1,
                RelationshipProvenance.UNRESOLVED: 2,
            }
            best_prov = prev.provenance if rank[prev.provenance] <= rank[provenance] else provenance
            best_status = (
                prev.verification_status
                if rank[prev.provenance] <= rank[provenance]
                else verification_status
            )
            merged_meta = dict(prev.metadata)
            if "type_checking_only" in merged_meta or "type_checking_only" in meta:
                merged_meta["type_checking_only"] = bool(
                    merged_meta.get("type_checking_only", False)
                    and meta.get("type_checking_only", False)
                )
            for mk, mv in meta.items():
                if mk != "type_checking_only" and mk not in merged_meta:
                    merged_meta[mk] = mv
            edges_by_key[key] = GraphEdge(
                id=prev.id,
                source=source,
                target=target,
                relation=relation,
                provenance=best_prov,
                verification_status=best_status,
                confidence=max(prev.confidence, confidence),
                evidence=tuple(merged_ev),
                metadata=merged_meta,
            )
            return

        if len(edges_by_key) >= MAX_GRAPH_EDGES:
            edges_truncated = True
            return
        ev_tuple = (evidence_ref,) if evidence_ref is not None else ()
        edges_by_key[key] = GraphEdge(
            id=f"{source}|{relation}|{target}",
            source=source,
            target=target,
            relation=relation,
            provenance=provenance,
            verification_status=verification_status,
            confidence=confidence,
            evidence=ev_tuple,
            metadata=meta,
        )

    # Precompute evidence-backed file layer hints from Phase C/D outputs.
    route_files = {_norm_rel(r.file_path) for r in routes}
    client_files = {_norm_rel(fp) for c in clients if c.call_count > 0 for fp in c.source_files}
    schema_files = {
        _norm_rel(str(ent["file_path"]))
        for ent in (schema.entities if schema is not None else [])
        if ent.get("file_path")
    }

    sorted_files = sorted(files, key=lambda item: _norm_rel(item.relative_path))
    all_code_files: set[str] = set()
    readable_code_files: list[ScannedFile] = []
    for f in sorted_files:
        norm = _norm_rel(f.relative_path)
        ext = f.extension.lower()
        if f.is_readable and f.scan_status == "scanned" and isinstance(f.content, str):
            if ext == ".py" or ext in _JS_TS_EXT_SET:
                all_code_files.add(norm)
                readable_code_files.append(f)

    all_file_set = frozenset(all_code_files)
    py_mod_to_file, py_internal_roots, _py_file_to_mod = _build_python_index(readable_code_files)
    declared_py_map = _build_declared_python_map(deps)
    declared_npm = _build_declared_npm_set(deps)

    # 1. Seed package and module/test_module nodes deterministically.
    for f in readable_code_files:
        norm = _norm_rel(f.relative_path)
        pkg_dir = _dir_of(norm)
        if pkg_dir:
            _upsert_node(
                GraphNode(
                    id=f"package:{pkg_dir}",
                    label=_safe_label(pkg_dir),
                    kind=GraphNodeKind.PACKAGE,
                    file_path=pkg_dir,
                    verification_status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=1.0,
                )
            )
        is_test = _is_test_path(norm)
        layer: str | None = None
        layer_basis = "unknown"
        if is_test:
            layer = "testing"
            layer_basis = "evidence"
        elif norm in route_files:
            layer = "api"
            layer_basis = "evidence"
        elif norm in schema_files:
            layer = "data"
            layer_basis = "evidence"
        elif norm in client_files:
            layer = "integration"
            layer_basis = "evidence"

        node_id = f"module:{norm}"
        _upsert_node(
            GraphNode(
                id=node_id,
                label=_safe_label(norm),
                kind=GraphNodeKind.TEST_MODULE if is_test else GraphNodeKind.MODULE,
                language=f.language,
                file_path=norm,
                layer=layer,
                layer_basis=layer_basis,
                verification_status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=1.0,
            )
        )
        if pkg_dir:
            _add_edge(
                f"package:{pkg_dir}",
                node_id,
                "contains",
                RelationshipProvenance.DIRECT,
                EvidenceStatus.SOURCE_CONFIRMED,
                1.0,
                _make_ref(norm, None),
            )

    # 2. Extract internal, external, stdlib, and unresolved imports.
    internal_imports = 0
    external_imports = 0
    stdlib_imports = 0
    dynamic_imports = 0
    unresolved_records: list[dict[str, Any]] = []
    unresolved_truncated = False
    unresolved_modules: set[str] = set()
    parse_errors = 0
    error_files: list[str] = []

    def _record_unresolved(
        src_file: str,
        line_no: int | None,
        specifier: str,
        reason: str,
        language: str,
    ) -> None:
        nonlocal unresolved_truncated
        safe_spec = _safe_label(specifier, 80)
        entry = {
            "source_file": src_file,
            "line_start": normalize_line_number(line_no),
            "specifier": safe_spec,
            "reason": reason,
            "language": language,
        }
        unresolved_modules.add(src_file)
        if len(unresolved_records) >= MAX_UNRESOLVED_IMPORTS:
            unresolved_truncated = True
            return
        if entry not in unresolved_records:
            unresolved_records.append(entry)
        unres_nid = f"unresolved:{language}:{safe_spec}"
        if _upsert_node(
            GraphNode(
                id=unres_nid,
                label=safe_spec,
                kind=GraphNodeKind.UNRESOLVED,
                language=language,
                verification_status=EvidenceStatus.UNKNOWN,
                confidence=0.0,
                metadata={"reason": reason},
            )
        ):
            _add_edge(
                f"module:{src_file}",
                unres_nid,
                "imports_unresolved",
                RelationshipProvenance.UNRESOLVED,
                EvidenceStatus.UNKNOWN,
                0.0,
                _make_ref(src_file, line_no),
                {"reason": reason},
            )

    def _ensure_ext_dep(ecosystem: str, pkg_name: str, *, declared: bool) -> str:
        norm_pkg = _safe_label(pkg_name, 64)
        nid = f"ext_dep:{ecosystem}:{norm_pkg}"
        _upsert_node(
            GraphNode(
                id=nid,
                label=norm_pkg,
                kind=GraphNodeKind.EXTERNAL_DEPENDENCY,
                layer="integration",
                layer_basis="evidence",
                verification_status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.95 if declared else 0.85,
                metadata={"ecosystem": ecosystem, "declared": declared},
            )
        )
        return nid

    for f in readable_code_files:
        norm = _norm_rel(f.relative_path)
        src_nid = f"module:{norm}"
        ext = f.extension.lower()
        cached_facts = (
            import_facts_by_file.get(norm) if import_facts_by_file is not None else None
        )
        file_facts: dict[str, Any] = (
            cached_facts if cached_facts is not None else extract_file_import_facts(f)
        )

        if ext == ".py":
            if bool(file_facts.get("parse_error")):
                parse_errors += 1
                error_files.append(norm)
                continue

            for raw_imp in file_facts.get("imports", []):
                ln_raw, mod, in_tc = raw_imp[0], str(raw_imp[1]), bool(raw_imp[2])
                ln = normalize_line_number(ln_raw)
                ev_ref = _make_ref(norm, ln)
                meta_tc = {"type_checking_only": True} if in_tc else {}
                top = mod.split(".", 1)[0]
                target_file = _resolve_python_abs_target(mod, None, py_mod_to_file)
                if target_file is not None:
                    internal_imports += 1
                    _add_edge(
                        src_nid,
                        f"module:{target_file}",
                        "imports",
                        RelationshipProvenance.DIRECT,
                        EvidenceStatus.SOURCE_CONFIRMED,
                        0.98,
                        ev_ref,
                        meta_tc,
                    )
                elif top in py_internal_roots:
                    _record_unresolved(norm, ln, mod, "missing_internal_target", "python")
                elif top in _STDLIB_MODULES:
                    stdlib_imports += 1
                else:
                    providers = declared_py_map.get(top, [])
                    if len(providers) == 1:
                        external_imports += 1
                        ext_nid = _ensure_ext_dep("python", providers[0], declared=True)
                        _add_edge(
                            src_nid,
                            ext_nid,
                            "depends_on_package",
                            RelationshipProvenance.DIRECT,
                            EvidenceStatus.SOURCE_CONFIRMED,
                            0.95,
                            ev_ref,
                            meta_tc,
                        )
                    elif len(providers) > 1:
                        _record_unresolved(norm, ln, mod, "ambiguous_provider", "python")
                    else:
                        external_imports += 1
                        ext_nid = _ensure_ext_dep("python", top, declared=False)
                        _add_edge(
                            src_nid,
                            ext_nid,
                            "depends_on_package",
                            RelationshipProvenance.INFERRED,
                            EvidenceStatus.INFERRED,
                            0.75,
                            ev_ref,
                            {**meta_tc, "declared": False},
                        )

            for raw_from in file_facts.get("from_imports", []):
                ln_raw, level_raw, mod_opt, alias_names, in_tc = (
                    raw_from[0],
                    int(raw_from[1]),
                    raw_from[2],
                    [str(a) for a in raw_from[3]],
                    bool(raw_from[4]),
                )
                ln = normalize_line_number(ln_raw)
                ev_ref = _make_ref(norm, ln)
                meta_tc = {"type_checking_only": True} if in_tc else {}
                from_mod = str(mod_opt) if isinstance(mod_opt, str) else ""
                if level_raw > 0:
                    base_pkg = _resolve_python_relative_base(norm, level_raw)
                    if base_pkg is None:
                        spec_lbl = "." * level_raw + from_mod
                        _record_unresolved(norm, ln, spec_lbl, "relative_escape", "python")
                        continue
                    full_mod = (
                        f"{base_pkg}.{from_mod}"
                        if base_pkg and from_mod
                        else (from_mod or base_pkg)
                    )
                    for alias_name in alias_names:
                        sym = None if alias_name == "*" else alias_name
                        target_file = _resolve_python_abs_target(full_mod, sym, py_mod_to_file)
                        if target_file is not None:
                            internal_imports += 1
                            _add_edge(
                                src_nid,
                                f"module:{target_file}",
                                "imports",
                                RelationshipProvenance.DIRECT,
                                EvidenceStatus.SOURCE_CONFIRMED,
                                0.98,
                                ev_ref,
                                meta_tc,
                            )
                        else:
                            spec_lbl = f"{'.' * level_raw}{from_mod}:{alias_name}"
                            _record_unresolved(
                                norm, ln, spec_lbl, "missing_internal_target", "python"
                            )
                elif from_mod:
                    top = from_mod.split(".", 1)[0]
                    matched_any = False
                    for alias_name in alias_names:
                        sym = None if alias_name == "*" else alias_name
                        target_file = _resolve_python_abs_target(from_mod, sym, py_mod_to_file)
                        if target_file is not None:
                            matched_any = True
                            internal_imports += 1
                            _add_edge(
                                src_nid,
                                f"module:{target_file}",
                                "imports",
                                RelationshipProvenance.DIRECT,
                                EvidenceStatus.SOURCE_CONFIRMED,
                                0.98,
                                ev_ref,
                                meta_tc,
                            )
                    if matched_any:
                        continue
                    if top in py_internal_roots:
                        _record_unresolved(norm, ln, from_mod, "missing_internal_target", "python")
                    elif top in _STDLIB_MODULES:
                        stdlib_imports += 1
                    else:
                        providers = declared_py_map.get(top, [])
                        if len(providers) == 1:
                            external_imports += 1
                            ext_nid = _ensure_ext_dep("python", providers[0], declared=True)
                            _add_edge(
                                src_nid,
                                ext_nid,
                                "depends_on_package",
                                RelationshipProvenance.DIRECT,
                                EvidenceStatus.SOURCE_CONFIRMED,
                                0.95,
                                ev_ref,
                                meta_tc,
                            )
                        elif len(providers) > 1:
                            _record_unresolved(norm, ln, from_mod, "ambiguous_provider", "python")
                        else:
                            external_imports += 1
                            ext_nid = _ensure_ext_dep("python", top, declared=False)
                            _add_edge(
                                src_nid,
                                ext_nid,
                                "depends_on_package",
                                RelationshipProvenance.INFERRED,
                                EvidenceStatus.INFERRED,
                                0.75,
                                ev_ref,
                                {**meta_tc, "declared": False},
                            )

            for raw_dyn in file_facts.get("dynamic_calls", []):
                d_ln = normalize_line_number(raw_dyn[0])
                lit_mod = str(raw_dyn[1]) if isinstance(raw_dyn[1], str) else None
                callee = str(raw_dyn[2])
                dynamic_imports += 1
                if lit_mod:
                    target_file = _resolve_python_abs_target(lit_mod, None, py_mod_to_file)
                    if target_file is not None:
                        _add_edge(
                            src_nid,
                            f"module:{target_file}",
                            "imports",
                            RelationshipProvenance.INFERRED,
                            EvidenceStatus.INFERRED,
                            0.75,
                            _make_ref(norm, d_ln),
                            {"dynamic_import": True},
                        )
                        continue
                _record_unresolved(
                    norm,
                    d_ln,
                    lit_mod or callee,
                    "dynamic_import",
                    "python",
                )

        elif ext in _JS_TS_EXT_SET:
            base_dir = _dir_of(norm)
            for raw_spec in file_facts.get("static_specs", []):
                ln_js = normalize_line_number(raw_spec[0])
                spec = str(raw_spec[1])
                ev_ref = _make_ref(norm, ln_js)
                if spec.startswith(("./", "../")):
                    target_js = _resolve_jsts_relative(base_dir, spec, all_file_set)
                    if target_js is not None:
                        internal_imports += 1
                        _add_edge(
                            src_nid,
                            f"module:{target_js}",
                            "imports",
                            RelationshipProvenance.DIRECT,
                            EvidenceStatus.SOURCE_CONFIRMED,
                            0.9,
                            ev_ref,
                        )
                    else:
                        _record_unresolved(norm, ln_js, spec, "missing_internal_target", f.language)
                elif spec.startswith(("@/", "~/")):
                    _record_unresolved(norm, ln_js, spec, "unmapped_path_alias", f.language)
                elif spec.startswith("node:") or spec in _NODE_BUILTINS:
                    stdlib_imports += 1
                else:
                    pkg_root = _npm_package_root(spec)
                    external_imports += 1
                    is_decl = pkg_root.lower() in declared_npm
                    ext_nid = _ensure_ext_dep("npm", pkg_root, declared=is_decl)
                    _add_edge(
                        src_nid,
                        ext_nid,
                        "depends_on_package",
                        RelationshipProvenance.DIRECT if is_decl else RelationshipProvenance.INFERRED,
                        EvidenceStatus.SOURCE_CONFIRMED if is_decl else EvidenceStatus.INFERRED,
                        0.88 if is_decl else 0.7,
                        ev_ref,
                        {"declared": is_decl},
                    )

            for raw_dspec in file_facts.get("dynamic_specs", []):
                dynamic_imports += 1
                ln_d = normalize_line_number(raw_dspec[0])
                safe_lit = str(raw_dspec[1]) if isinstance(raw_dspec[1], str) else None
                if safe_lit and safe_lit.startswith(("./", "../")):
                    target_d = _resolve_jsts_relative(base_dir, safe_lit, all_file_set)
                    if target_d is not None:
                        _add_edge(
                            src_nid,
                            f"module:{target_d}",
                            "imports",
                            RelationshipProvenance.INFERRED,
                            EvidenceStatus.INFERRED,
                            0.72,
                            _make_ref(norm, ln_d),
                            {"dynamic_import": True},
                        )
                        continue
                _record_unresolved(
                    norm,
                    ln_d,
                    safe_lit or "import(...)",
                    "dynamic_import",
                    f.language,
                )

    # 3. Merge Phase C typed component graph (route -> controller/handler -> service -> repo -> model -> db).
    if arch_graph is not None:
        for an in sorted(arch_graph.nodes, key=lambda n: n.node_id):
            kind = _arch_node_kind(an.layer)
            canon_layer = _arch_layer_to_canonical(an.layer)
            basis = (
                "convention_inferred"
                if an.layer in {"controller", "service", "repository"}
                else "evidence"
            )
            status = (
                EvidenceStatus.INFERRED
                if basis == "convention_inferred"
                else EvidenceStatus.SOURCE_CONFIRMED
            )
            fp = _norm_rel(an.file_path) if an.file_path else None
            _upsert_node(
                GraphNode(
                    id=an.node_id,
                    label=_safe_label(an.label),
                    kind=kind,
                    file_path=fp,
                    layer=canon_layer,
                    layer_basis=basis,
                    verification_status=status,
                    confidence=0.75 if basis == "convention_inferred" else 0.95,
                )
            )
            if fp and f"module:{fp}" in nodes_by_id:
                _add_edge(
                    f"module:{fp}",
                    an.node_id,
                    "defines",
                    RelationshipProvenance.DIRECT,
                    EvidenceStatus.SOURCE_CONFIRMED,
                    0.95,
                    _make_ref(fp, None),
                )
                # Propagate component layer hint to its defining module node.
                # App architecture layers (controller/service/repository) supersede
                # generic `integration` when a service/controller also makes outbound calls.
                if canon_layer != "unclassified":
                    mod_n = nodes_by_id[f"module:{fp}"]
                    if mod_n.kind != GraphNodeKind.TEST_MODULE and (
                        mod_n.layer_basis == "unknown"
                        or (mod_n.layer_basis == "convention_inferred" and basis == "evidence")
                        or (
                            mod_n.layer == "integration"
                            and canon_layer in {"controller", "service", "repository"}
                        )
                    ):
                        nodes_by_id[f"module:{fp}"] = GraphNode(
                            id=mod_n.id,
                            label=mod_n.label,
                            kind=mod_n.kind,
                            language=mod_n.language,
                            file_path=mod_n.file_path,
                            layer=canon_layer,
                            layer_basis=basis,
                            verification_status=mod_n.verification_status,
                            confidence=mod_n.confidence,
                            metadata=mod_n.metadata,
                        )

        for ae in sorted(arch_graph.edges, key=lambda e: (e.source, e.relation, e.target)):
            prov = (
                RelationshipProvenance.DIRECT
                if ae.verification == "direct"
                else (
                    RelationshipProvenance.UNRESOLVED
                    if ae.verification == "unresolved"
                    else RelationshipProvenance.INFERRED
                )
            )
            status = (
                EvidenceStatus.SOURCE_CONFIRMED
                if prov == RelationshipProvenance.DIRECT
                else (
                    EvidenceStatus.UNKNOWN
                    if prov == RelationshipProvenance.UNRESOLVED
                    else EvidenceStatus.INFERRED
                )
            )
            ae_ev_ref: GraphEvidenceRef | None = _make_ref(ae.file_path, None) if ae.file_path else None
            _add_edge(
                ae.source,
                ae.target,
                ae.relation,
                prov,
                status,
                0.95 if prov == RelationshipProvenance.DIRECT else 0.72,
                ae_ev_ref,
            )

    # 4. Seed database matches not already present (honoring CONFIGURATION_CONFIRMED vs SOURCE_CONFIRMED).
    for dbm in sorted(databases, key=lambda d: d.name):
        if dbm.category not in {
            "database",
            "vector_database",
            "graph_database",
            "search_database",
            "analytics_database",
        }:
            continue
        db_nid = f"db:{dbm.name}"
        fp = _norm_rel(dbm.evidence[0].file_path) if dbm.evidence and dbm.evidence[0].file_path else None
        _upsert_node(
            GraphNode(
                id=db_nid,
                label=_safe_label(dbm.name),
                kind=GraphNodeKind.DATABASE,
                file_path=fp,
                layer="data",
                layer_basis="evidence",
                verification_status=dbm.status,
                confidence=0.9 if dbm.status == EvidenceStatus.SOURCE_CONFIRMED else 0.75,
                metadata={"category": dbm.category},
            )
        )

    # 5. Link direct test -> source relationships discovered in Phase D.
    for tm in test_matches:
        if tm.category != "test_structure" or not tm.evidence:
            continue
        links = tm.evidence[0].details.get("test_source_relationships")
        if not isinstance(links, list):
            continue
        for lk in links:
            if not isinstance(lk, dict):
                continue
            tf = _norm_rel(str(lk.get("test_file") or ""))
            sf = _norm_rel(str(lk.get("source_file") or ""))
            if tf and sf and f"module:{tf}" in nodes_by_id and f"module:{sf}" in nodes_by_id:
                _add_edge(
                    f"module:{tf}",
                    f"module:{sf}",
                    "tests",
                    RelationshipProvenance.DIRECT,
                    EvidenceStatus.SOURCE_CONFIRMED,
                    0.95,
                    _make_ref(tf, None),
                )

    # 6. Add bounded infrastructure config nodes (never secrets/env values).
    for inf in sorted(infrastructure, key=lambda m: (m.category, m.name))[:20]:
        fp = _norm_rel(inf.evidence[0].file_path) if inf.evidence and inf.evidence[0].file_path else None
        inf_nid = f"infra:{inf.category}:{_safe_label(inf.name, 40)}"
        _upsert_node(
            GraphNode(
                id=inf_nid,
                label=_safe_label(inf.name, 48),
                kind=GraphNodeKind.INFRASTRUCTURE,
                file_path=fp,
                layer="infrastructure",
                layer_basis="evidence",
                verification_status=inf.status,
                confidence=0.9,
                metadata={"category": inf.category},
            )
        )

    # Note any undeclared usage warnings surfaced by usage_report cleanly in stats only (never double-counted).
    _ = usage_report

    # Finalize sorted nodes & edges.
    nodes = sorted(nodes_by_id.values(), key=lambda n: n.id)
    edges = sorted(edges_by_key.values(), key=lambda e: e.id)

    # Compute cycles (module import cycles + component call cycles).
    mod_cycles, mod_cyc_trunc = _detect_cycles(
        edges,
        allowed_relations=frozenset({"imports"}),
        kind="module_cycle",
    )
    comp_cycles, comp_cyc_trunc = _detect_cycles(
        edges,
        allowed_relations=frozenset({"calls_or_uses", "imports_or_uses"}),
        kind="component_cycle",
    )
    all_cycles = sorted([*mod_cycles, *comp_cycles], key=lambda c: c.cycle_id)[:MAX_CYCLES]
    cycles_truncated = mod_cyc_trunc or comp_cyc_trunc or (len(mod_cycles) + len(comp_cycles) > MAX_CYCLES)

    chains, chains_truncated = _compute_dependency_chains(edges, nodes_by_id)

    # Build deterministic layer map (excluding unclassified).
    layers_map: dict[str, list[str]] = defaultdict(list)
    for n in nodes:
        if n.layer and n.layer != "unclassified":
            layers_map[n.layer].append(n.id)
    layers = {k: sorted(v) for k, v in sorted(layers_map.items())}

    violations, violations_truncated = _detect_layer_violations(edges, nodes_by_id)
    patterns = _detect_architecture_patterns(
        nodes_by_id=nodes_by_id,
        edges=edges,
        arch_graph=arch_graph,
        cycles=all_cycles,
        infrastructure=infrastructure,
        agents=agents,
    )

    # Disconnected internal code modules (no incoming/outgoing internal `imports` edges).
    connected_mods: set[str] = set()
    for e in edges:
        if e.relation == "imports":
            connected_mods.add(e.source)
            connected_mods.add(e.target)
    disconnected = sorted(
        n.file_path
        for n in nodes
        if n.kind == GraphNodeKind.MODULE
        and n.file_path is not None
        and not n.file_path.endswith("__init__.py")
        and n.id not in connected_mods
    )

    unresolved_records.sort(
        key=lambda r: (r["source_file"], r["line_start"] or 0, r["specifier"], r["reason"])
    )
    error_files_sorted = tuple(sorted(set(error_files)))
    effective_incomplete = incomplete_analysis or parse_errors > 0 or bool(
        arch_graph is not None and arch_graph.unresolved_count > 0
    )

    return TypedArchitectureGraph(
        nodes=nodes,
        edges=edges,
        cycles=all_cycles,
        dependency_chains=chains,
        layers=layers,
        layer_violations=violations,
        patterns=patterns,
        disconnected_modules=disconnected,
        unresolved_imports=unresolved_records,
        unresolved_modules=sorted(unresolved_modules),
        stats=ModuleImportStats(
            internal_imports=internal_imports,
            external_imports=external_imports,
            stdlib_imports=stdlib_imports,
            unresolved_imports=len(unresolved_records),
            dynamic_imports=dynamic_imports,
            python_parse_errors=parse_errors,
            error_files=error_files_sorted,
        ),
        nodes_truncated=nodes_truncated,
        edges_truncated=edges_truncated,
        cycles_truncated=cycles_truncated,
        chains_truncated=chains_truncated,
        violations_truncated=violations_truncated,
        unresolved_truncated=unresolved_truncated,
        incomplete_analysis=effective_incomplete,
        runtime_verified=False,
    )
