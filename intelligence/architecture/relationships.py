"""Evidence-backed static application architecture relationship builder (Phase C).

Connects statically observed layers using real imports, calls, and references:
    ``route -> controller/handler -> service -> repository -> model -> database``
plus ``route -> auth`` and ``service/handler -> external_api`` links.

Every edge records its verification level (``"direct"``, ``"inferred"``, or
``"unresolved"``). Never fabricates execution flows from naming similarity
alone and never executes repository code.
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any

from intelligence.detectors.pattern_matcher import _filter_non_python_lines
from intelligence.discovery.agents.scope import dotted_name
from intelligence.discovery.apis.clients import ClientRecord
from intelligence.discovery.apis.routes import RouteRecord
from intelligence.discovery.databases.schema_extractor import SchemaExtractionResult
from intelligence.repository.scanner import ScannedFile
from shared.schemas import TechnologyMatch

MAX_ARCH_NODES = 120
MAX_ARCH_EDGES = 200
MAX_ARCH_FLOWS = 50

_JS_TS_EXTS: frozenset[str] = frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"})
_JS_IMPORT_RE = re.compile(
    r"""\bimport\s+(?:(type)\s+)?([A-Za-z0-9_${},\s*]+?)\s+from\s+(['"])([^'"\s]+)\3"""
)
_JS_CLASS_RE = re.compile(r"""\b(?:export\s+)?class\s+([A-Za-z_$][A-Za-z0-9_$]*)\b""")
_JS_FUNC_RE = re.compile(r"""\b(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\b""")


@dataclass(frozen=True)
class ArchitectureNode:
    node_id: str
    label: str
    layer: str  # route | controller | handler | service | repository | model | database | auth | external_api
    file_path: str | None = None


@dataclass(frozen=True)
class ArchitectureEdge:
    source: str
    target: str
    relation: str
    verification: str  # direct | inferred | unresolved
    file_path: str | None = None


@dataclass
class ArchitectureGraph:
    """Bounded static architecture relationship graph."""

    nodes: list[ArchitectureNode] = field(default_factory=list)
    edges: list[ArchitectureEdge] = field(default_factory=list)
    flows: list[list[str]] = field(default_factory=list)
    unresolved_count: int = 0
    nodes_truncated: bool = False
    edges_truncated: bool = False
    flows_truncated: bool = False

    def to_metadata(self) -> dict[str, Any]:
        return {
            "node_count": len(self.nodes),
            "edge_count": len(self.edges),
            "flow_count": len(self.flows),
            "unresolved_count": self.unresolved_count,
            "nodes": [
                {"id": n.node_id, "label": n.label, "layer": n.layer, "file_path": n.file_path}
                for n in self.nodes
            ],
            "edges": [
                {
                    "source": e.source,
                    "target": e.target,
                    "relation": e.relation,
                    "verification": e.verification,
                    "file_path": e.file_path,
                }
                for e in self.edges
            ],
            "flows": self.flows,
            "nodes_truncated": self.nodes_truncated,
            "edges_truncated": self.edges_truncated,
            "flows_truncated": self.flows_truncated,
            "runtime_verified": False,
        }


def _infer_layer_from_symbol(name: str, file_path: str) -> str | None:
    lower_n = name.lower()
    lower_f = file_path.lower().replace("\\", "/")
    if lower_n.endswith("controller") or "/controller" in lower_f:
        return "controller"
    if lower_n.endswith("service") or "/service" in lower_f:
        return "service"
    if lower_n.endswith(("repository", "repo")) or "/repositor" in lower_f or "/repo" in lower_f:
        return "repository"
    return None


def build_architecture_relationships(
    *,
    files: list[ScannedFile],
    routes: list[RouteRecord],
    clients: list[ClientRecord],
    databases: list[TechnologyMatch],
    schema: SchemaExtractionResult,
) -> ArchitectureGraph:
    """Construct bounded, evidence-backed static application architecture flows."""
    graph = ArchitectureGraph()
    node_ids: set[str] = set()
    edge_keys: set[tuple[str, str, str]] = set()
    adj: dict[str, list[str]] = defaultdict(list)

    def _add_node(node_id: str, label: str, layer: str, file_path: str | None) -> bool:
        if node_id in node_ids:
            return True
        if len(graph.nodes) >= MAX_ARCH_NODES:
            graph.nodes_truncated = True
            return False
        node_ids.add(node_id)
        graph.nodes.append(ArchitectureNode(node_id=node_id, label=label, layer=layer, file_path=file_path))
        return True

    def _add_edge(src: str, dst: str, relation: str, verification: str, file_path: str | None) -> None:
        if src == dst or src not in node_ids or dst not in node_ids:
            return
        key = (src, dst, relation)
        if key in edge_keys:
            return
        if len(graph.edges) >= MAX_ARCH_EDGES:
            graph.edges_truncated = True
            return
        edge_keys.add(key)
        graph.edges.append(ArchitectureEdge(source=src, target=dst, relation=relation, verification=verification, file_path=file_path))
        adj[src].append(dst)

    # 1. Seed model nodes & DB nodes from real schema/DB discoveries.
    # Key models by class/entity symbol only (never bare SQL table names) to prevent
    # unrelated method calls like dict.items() or obj.users() from creating fake edges.
    model_nodes_by_name: dict[str, str] = {}
    for ent in schema.entities:
        ent_name = str(ent.get("class_name") or ent.get("name") or "")
        if not ent_name:
            continue
        nid = f"model:{ent_name}"
        if _add_node(nid, ent_name, "model", ent.get("file_path")):
            model_nodes_by_name[ent_name] = nid

    db_nodes: list[str] = []
    for dbm in sorted(databases, key=lambda d: d.name):
        if dbm.category in {"database", "vector_database", "graph_database", "search_database", "analytics_database"}:
            nid = f"db:{dbm.name}"
            if _add_node(nid, dbm.name, "database", dbm.evidence[0].file_path if dbm.evidence else None):
                db_nodes.append(nid)

    # Connect ORM models to discovered DB technologies (inferred if multiple DBs exist, direct if single DB).
    if db_nodes and model_nodes_by_name:
        db_ver = "direct" if len(db_nodes) == 1 else "inferred"
        unique_model_ids = sorted(set(model_nodes_by_name.values()))
        for mid in unique_model_ids:
            for did in db_nodes[:3]:
                _add_edge(mid, did, "persisted_in", db_ver, None)

    # 2. Index defined classes/functions per file (symbol -> (node_id, file_path, layer)) and calls inside each.
    symbol_to_node: dict[str, str] = {}
    file_symbols: dict[str, dict[str, str]] = defaultdict(dict)
    file_trees: dict[str, ast.Module] = {}

    for f in files:
        if not f.is_readable or f.scan_status != "scanned" or not isinstance(f.content, str):
            continue
        ext = f.extension.lower()
        if ext == ".py":
            try:
                tree = ast.parse(f.content, filename=f.relative_path)
            except (SyntaxError, ValueError, TypeError):
                continue
            file_trees[f.relative_path] = tree
            for node in tree.body:
                if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    layer = _infer_layer_from_symbol(node.name, f.relative_path)
                    if layer:
                        nid = f"{layer}:{node.name}"
                        if _add_node(nid, node.name, layer, f.relative_path):
                            symbol_to_node[node.name] = nid
                            file_symbols[f.relative_path][node.name] = nid
        elif ext in _JS_TS_EXTS:
            norm_ext = ".js" if ext in {".mjs", ".cjs"} else (".ts" if ext in {".mts", ".cts"} else ext)
            code = "\n".join(_filter_non_python_lines(norm_ext, f.content.splitlines()))
            for pat in (_JS_CLASS_RE, _JS_FUNC_RE):
                for m in pat.finditer(code):
                    name = m.group(1)
                    layer = _infer_layer_from_symbol(name, f.relative_path)
                    if layer:
                        nid = f"{layer}:{name}"
                        if _add_node(nid, name, layer, f.relative_path):
                            symbol_to_node[name] = nid
                            file_symbols[f.relative_path][name] = nid

    # 3. Seed route nodes, controller/handler links, and auth links.
    route_node_ids: list[str] = []
    file_to_route_nodes: dict[str, list[str]] = defaultdict(list)
    for rec in routes:
        r_label = f"{rec.http_method} {rec.path_template}"
        rnid = f"route:{r_label}:{rec.file_path}:{rec.line_start or 0}"
        if not _add_node(rnid, r_label, "route", rec.file_path):
            continue
        route_node_ids.append(rnid)
        file_to_route_nodes[rec.file_path].append(rnid)

        if rec.handler_name and rec.handler_name not in {"anonymous", "default", "view", "handler"}:
            hnid = symbol_to_node.get(rec.handler_name) or f"handler:{rec.handler_name}"
            if hnid not in node_ids:
                _add_node(hnid, rec.handler_name, "handler", rec.file_path)
                symbol_to_node.setdefault(rec.handler_name, hnid)
                file_symbols[rec.file_path].setdefault(rec.handler_name, hnid)
            _add_edge(rnid, hnid, "handled_by", "direct", rec.file_path)

        if rec.router_or_controller and rec.router_or_controller in symbol_to_node:
            _add_edge(rnid, symbol_to_node[rec.router_or_controller], "routed_through", "direct", rec.file_path)

        for auth_ref in rec.auth_dependencies:
            anid = f"auth:{auth_ref}"
            if _add_node(anid, auth_ref, "auth", rec.file_path):
                _add_edge(rnid, anid, "protected_by", "direct", rec.file_path)

    # 4. Seed external API client nodes deterministically.
    file_to_client_nodes: dict[str, list[str]] = defaultdict(list)
    for cli in sorted(clients, key=lambda c: c.client_id):
        if cli.call_count <= 0:
            continue
        cnid = f"external_api:{cli.client_id}"
        if _add_node(cnid, cli.display_name, "external_api", None):
            for fp in sorted(cli.source_files):
                file_to_client_nodes[fp].append(cnid)

    # 5. Connect Python symbols via real AST references, imports, and calls.
    all_targets = {**model_nodes_by_name, **symbol_to_node}
    for rel_path, tree in file_trees.items():
        imported_names: dict[str, str] = {}
        for stmt in tree.body:
            if isinstance(stmt, ast.ImportFrom) and stmt.module:
                for al in stmt.names:
                    bound = al.asname or al.name
                    if al.name in all_targets:
                        imported_names[bound] = all_targets[al.name]
            elif isinstance(stmt, ast.Import):
                for al in stmt.names:
                    bound = al.asname or al.name
                    tail = al.name.rsplit(".", 1)[-1]
                    if tail in all_targets:
                        imported_names[bound] = all_targets[tail]

        # Inspect each function/class body for direct references & dynamic calls.
        for node in tree.body:
            if not isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            src_id = file_symbols.get(rel_path, {}).get(node.name)
            if not src_id:
                continue
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    callee = dotted_name(sub.func)
                    if callee and callee.rsplit(".", 1)[-1] in {"getattr", "import_module", "__import__"}:
                        graph.unresolved_count += 1
                    elif callee:
                        head = callee.split(".", 1)[0]
                        tail = callee.rsplit(".", 1)[-1]
                        local_syms = file_symbols.get(rel_path, {})
                        # Require real import binding or same-file definition; never guess globally.
                        dst_id = (
                            imported_names.get(head)
                            or imported_names.get(tail)
                            or local_syms.get(head)
                            or local_syms.get(tail)
                        )
                        if dst_id and dst_id != src_id:
                            _add_edge(src_id, dst_id, "calls_or_uses", "direct", rel_path)
                elif isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                    dst_id = imported_names.get(sub.id)
                    if dst_id and dst_id != src_id and dst_id.startswith("model:"):
                        _add_edge(src_id, dst_id, "references_model", "direct", rel_path)

            for cnid in file_to_client_nodes.get(rel_path, []):
                _add_edge(src_id, cnid, "calls_external_api", "inferred", rel_path)

        # Route -> external_api fallback if route file calls an external client directly.
        if not file_symbols.get(rel_path):
            for rnid in file_to_route_nodes.get(rel_path, []):
                for cnid in file_to_client_nodes.get(rel_path, []):
                    _add_edge(rnid, cnid, "calls_external_api", "inferred", rel_path)

    # 6. Connect JS/TS files via verified import names -> defined services/repos/models.
    for f in files:
        if not f.is_readable or f.scan_status != "scanned" or f.extension.lower() not in _JS_TS_EXTS:
            continue
        norm_ext = ".js" if f.extension.lower() in {".mjs", ".cjs"} else (".ts" if f.extension.lower() in {".mts", ".cts"} else f.extension.lower())
        code = "\n".join(_filter_non_python_lines(norm_ext, f.content.splitlines()))
        imported_ids: set[str] = set()
        for m in _JS_IMPORT_RE.finditer(code):
            if m.group(1):
                continue
            named = re.search(r"\{([^}]*)\}", m.group(2))
            if named:
                for raw in named.group(1).split(","):
                    orig = re.split(r"\s+as\s+", raw.strip(), maxsplit=1)[0].strip()
                    if orig in all_targets:
                        imported_ids.add(all_targets[orig])
        local_src_ids = list(file_symbols.get(f.relative_path, {}).values())
        for src_id in local_src_ids:
            for dst_id in imported_ids:
                if dst_id != src_id:
                    _add_edge(src_id, dst_id, "imports_or_uses", "inferred", f.relative_path)
            for cnid in file_to_client_nodes.get(f.relative_path, []):
                _add_edge(src_id, cnid, "calls_external_api", "inferred", f.relative_path)

    # 7. Reconstruct bounded end-to-end flows starting from route nodes (BFS depth <= 6).
    for start in route_node_ids:
        if len(graph.flows) >= MAX_ARCH_FLOWS:
            graph.flows_truncated = True
            break
        queue: deque[list[str]] = deque([[start]])
        while queue and len(graph.flows) < MAX_ARCH_FLOWS:
            path = queue.popleft()
            last = path[-1]
            nexts = [n for n in adj.get(last, []) if n not in path]
            if not nexts or len(path) >= 6:
                if len(path) >= 2:
                    graph.flows.append(path)
                continue
            for nxt in nexts[:4]:
                queue.append([*path, nxt])

    return graph
