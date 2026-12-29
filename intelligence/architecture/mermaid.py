"""Pure deterministic Mermaid diagram renderers for ``TypedArchitectureGraph``.

Separated cleanly from graph discovery and analysis so rendering never mutates
graph state, never accesses the filesystem, and always emits syntactically valid,
escaped, bounded, deterministic Mermaid output.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict

from intelligence.architecture.module_graph import (
    GraphEdge,
    GraphNode,
    GraphNodeKind,
    RelationshipProvenance,
    TypedArchitectureGraph,
)
from intelligence.discovery.agents.scope import _SECRET_LIKE_LITERAL_RE

_ALLOWED_DIRECTIONS: frozenset[str] = frozenset({"LR", "RL", "TB", "TD", "BT"})
_LAYER_DISPLAY_ORDER: tuple[str, ...] = (
    "api",
    "controller",
    "service",
    "repository",
    "data",
    "security",
    "integration",
    "testing",
    "infrastructure",
)
_LAYER_TITLES: dict[str, str] = {
    "api": "API / Routes",
    "controller": "Controllers / Handlers",
    "service": "Services",
    "repository": "Repositories",
    "data": "Data / Models / Databases",
    "security": "Auth & Security",
    "integration": "External Integrations",
    "testing": "Tests",
    "infrastructure": "Infrastructure",
}
_WS_RE = re.compile(r"\s+")


def _mermaid_id(node_id: str) -> str:
    """Produce a stable, collision-resistant Mermaid identifier avoiding keywords."""
    digest = hashlib.sha256(node_id.encode("utf-8")).hexdigest()[:10]
    return f"n_{digest}"


def _escape_mermaid_label(raw: str, *, max_length: int = 48) -> str:
    """Escape untrusted label text so quotes, HTML, directives, and brackets cannot break Mermaid."""
    if not raw or _SECRET_LIKE_LITERAL_RE.search(raw):
        return "[REDACTED]"
    text = _WS_RE.sub(" ", raw.replace("\r", " ").replace("\n", " ").replace("\t", " ")).strip()
    if len(text) > max_length:
        text = text[: max_length - 3].rstrip() + "..."
    # Neutralize Mermaid directive syntax and delimiter chars BEFORE HTML entity escaping
    # so entity semicolons (e.g. `&quot;`) are never corrupted.
    text = text.replace("%%", "% %")
    text = (
        text.replace("`", "'")
        .replace("[", "(")
        .replace("]", ")")
        .replace("{", "(")
        .replace("}", ")")
        .replace("|", "/")
        .replace(";", ",")
    )
    text = (
        text.replace("&", "&amp;")
        .replace('"', "&quot;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    return text or "unknown"


def _select_bounded_subgraph(
    nodes: list[GraphNode],
    edges: list[GraphEdge],
    *,
    max_nodes: int,
    max_edges: int,
) -> tuple[list[GraphNode], list[GraphEdge], bool]:
    """Deterministically keep the most-connected nodes (tie-broken by ID) and induced edges."""
    node_cap = max(1, max_nodes)
    edge_cap = max(1, max_edges)
    valid_ids = {n.id for n in nodes}
    eligible_edges = [e for e in edges if e.source in valid_ids and e.target in valid_ids]

    degree: dict[str, int] = defaultdict(int)
    for e in eligible_edges:
        degree[e.source] += 1
        degree[e.target] += 1

    ranked = sorted(nodes, key=lambda n: (-degree[n.id], n.id))
    selected_nodes = sorted(ranked[:node_cap], key=lambda n: n.id)
    selected_ids = {n.id for n in selected_nodes}

    induced_edges = sorted(
        (e for e in eligible_edges if e.source in selected_ids and e.target in selected_ids),
        key=lambda e: e.id,
    )
    selected_edges = induced_edges[:edge_cap]
    truncated = len(nodes) > len(selected_nodes) or len(induced_edges) > len(selected_edges)
    return selected_nodes, selected_edges, truncated


def _edge_arrow(edge: GraphEdge) -> str:
    safe_rel = _escape_mermaid_label(edge.relation, max_length=24)
    if edge.provenance == RelationshipProvenance.DIRECT:
        return f'-->|"{safe_rel}"|'
    if edge.provenance == RelationshipProvenance.UNRESOLVED:
        return f'-.->|"{safe_rel} (unresolved)"|'
    return f'-.->|"{safe_rel}"|'


def render_module_dependency_mermaid(
    graph: TypedArchitectureGraph,
    *,
    max_nodes: int = 40,
    max_edges: int = 80,
    include_external: bool = False,
    include_unresolved: bool = True,
    direction: str = "LR",
) -> str:
    """Render a deterministic Mermaid flowchart of internal module dependencies."""
    dir_code = direction.upper() if direction.upper() in _ALLOWED_DIRECTIONS else "LR"
    allowed_kinds = {GraphNodeKind.MODULE, GraphNodeKind.TEST_MODULE}
    if include_external:
        allowed_kinds.add(GraphNodeKind.EXTERNAL_DEPENDENCY)
    if include_unresolved:
        allowed_kinds.add(GraphNodeKind.UNRESOLVED)

    candidate_nodes = [n for n in graph.nodes if n.kind in allowed_kinds]
    allowed_rels = {"imports", "tests"}
    if include_external:
        allowed_rels.add("depends_on_package")
    if include_unresolved:
        allowed_rels.add("imports_unresolved")
    candidate_edges = [
        e
        for e in graph.edges
        if e.relation in allowed_rels
        and (include_unresolved or e.provenance != RelationshipProvenance.UNRESOLVED)
    ]

    if not candidate_nodes:
        return f'flowchart {dir_code}\n    empty["No module relationships discovered"]'

    selected_nodes, selected_edges, truncated = _select_bounded_subgraph(
        candidate_nodes,
        candidate_edges,
        max_nodes=max_nodes,
        max_edges=max_edges,
    )

    lines: list[str] = [f"flowchart {dir_code}"]
    if truncated:
        lines.append(
            f"    %% Truncated: showing {len(selected_nodes)} of {len(candidate_nodes)} nodes, "
            f"{len(selected_edges)} of {len(candidate_edges)} edges"
        )
    if graph.incomplete_analysis:
        lines.append("    %% Note: static analysis incomplete; runtime not verified")

    for node in selected_nodes:
        mid = _mermaid_id(node.id)
        lbl = _escape_mermaid_label(node.label)
        if node.kind == GraphNodeKind.EXTERNAL_DEPENDENCY:
            lines.append(f'    {mid}(["{lbl}"])')
        elif node.kind == GraphNodeKind.TEST_MODULE:
            lines.append(f'    {mid}{{"{lbl}"}}')
        else:
            lines.append(f'    {mid}["{lbl}"]')

    for edge in selected_edges:
        src = _mermaid_id(edge.source)
        dst = _mermaid_id(edge.target)
        lines.append(f"    {src} {_edge_arrow(edge)} {dst}")

    return "\n".join(lines)


def render_layered_architecture_mermaid(
    graph: TypedArchitectureGraph,
    *,
    max_nodes: int = 45,
    max_edges: int = 90,
    direction: str = "TB",
) -> str:
    """Render a deterministic Mermaid layered architecture diagram grouped by layer."""
    dir_code = direction.upper() if direction.upper() in _ALLOWED_DIRECTIONS else "TB"
    candidate_nodes = [
        n
        for n in graph.nodes
        if n.kind != GraphNodeKind.PACKAGE and n.layer and n.layer != "unclassified"
    ]
    # Keep architecture-level relationships (skip noisy package containment).
    candidate_edges = [
        e for e in graph.edges if e.relation not in {"contains", "defines"}
    ]

    if not candidate_nodes:
        return f'flowchart {dir_code}\n    empty["No layered architecture evidence discovered"]'

    selected_nodes, selected_edges, truncated = _select_bounded_subgraph(
        candidate_nodes,
        candidate_edges,
        max_nodes=max_nodes,
        max_edges=max_edges,
    )

    by_layer: dict[str, list[GraphNode]] = defaultdict(list)
    for n in selected_nodes:
        by_layer[n.layer or "unclassified"].append(n)

    ordered_layers = [lyr for lyr in _LAYER_DISPLAY_ORDER if lyr in by_layer]
    ordered_layers.extend(sorted(lyr for lyr in by_layer if lyr not in _LAYER_DISPLAY_ORDER))

    lines: list[str] = [f"flowchart {dir_code}"]
    if truncated:
        lines.append(
            f"    %% Truncated: showing {len(selected_nodes)} of {len(candidate_nodes)} nodes, "
            f"{len(selected_edges)} of {len(candidate_edges)} edges"
        )
    if graph.incomplete_analysis:
        lines.append("    %% Note: static analysis incomplete; runtime not verified")

    for lyr in ordered_layers:
        sg_id = _mermaid_id(f"layer:{lyr}")
        sg_title = _escape_mermaid_label(_LAYER_TITLES.get(lyr, lyr.title()))
        lines.append(f'    subgraph {sg_id}["{sg_title}"]')
        for node in sorted(by_layer[lyr], key=lambda item: item.id):
            mid = _mermaid_id(node.id)
            lbl = _escape_mermaid_label(node.label)
            if node.kind == GraphNodeKind.DATABASE:
                lines.append(f'        {mid}[("{lbl}")]')
            elif node.kind in {GraphNodeKind.EXTERNAL_API, GraphNodeKind.EXTERNAL_DEPENDENCY}:
                lines.append(f'        {mid}(["{lbl}"])')
            else:
                lines.append(f'        {mid}["{lbl}"]')
        lines.append("    end")

    for edge in selected_edges:
        src = _mermaid_id(edge.source)
        dst = _mermaid_id(edge.target)
        lines.append(f"    {src} {_edge_arrow(edge)} {dst}")

    return "\n".join(lines)


def render_architecture_diagrams(
    graph: TypedArchitectureGraph,
    *,
    max_module_nodes: int = 40,
    max_module_edges: int = 80,
    max_layer_nodes: int = 45,
    max_layer_edges: int = 90,
) -> dict[str, str]:
    """Render all standard Phase E Mermaid architecture views deterministically."""
    return {
        "layered_architecture": render_layered_architecture_mermaid(
            graph,
            max_nodes=max_layer_nodes,
            max_edges=max_layer_edges,
        ),
        "module_dependencies": render_module_dependency_mermaid(
            graph,
            max_nodes=max_module_nodes,
            max_edges=max_module_edges,
        ),
    }
