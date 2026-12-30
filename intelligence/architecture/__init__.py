"""Architecture package exposing Phase C/E graph, analysis, and Mermaid APIs."""

from intelligence.architecture.analyzer import summarize_architecture
from intelligence.architecture.mermaid import (
    render_architecture_diagrams,
    render_layered_architecture_mermaid,
    render_module_dependency_mermaid,
)
from intelligence.architecture.module_graph import (
    ArchitecturePattern,
    CircularDependency,
    GraphEdge,
    GraphEvidenceRef,
    GraphNode,
    GraphNodeKind,
    LayerViolation,
    ModuleImportStats,
    RelationshipProvenance,
    TypedArchitectureGraph,
    build_module_architecture_graph,
    extract_file_import_facts,
)
from intelligence.architecture.relationships import (
    ArchitectureEdge,
    ArchitectureGraph,
    ArchitectureNode,
    build_architecture_relationships,
)

__all__ = [
    "ArchitectureEdge",
    "ArchitectureGraph",
    "ArchitectureNode",
    "ArchitecturePattern",
    "CircularDependency",
    "GraphEdge",
    "GraphEvidenceRef",
    "GraphNode",
    "GraphNodeKind",
    "LayerViolation",
    "ModuleImportStats",
    "RelationshipProvenance",
    "TypedArchitectureGraph",
    "build_architecture_relationships",
    "build_module_architecture_graph",
    "extract_file_import_facts",
    "render_architecture_diagrams",
    "render_layered_architecture_mermaid",
    "render_module_dependency_mermaid",
    "summarize_architecture",
]
