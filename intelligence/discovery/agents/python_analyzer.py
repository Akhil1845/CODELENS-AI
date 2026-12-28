"""Single-pass Python AST analyzer for Phase B2.1 AI agent discovery.

Covers:
    - LangGraph (``langgraph.graph``, ``langgraph.prebuilt``,
      ``langgraph.checkpoint.*``, ``langgraph.types``)
    - LangChain AgentExecutor (``langchain.agents`` and submodules)
    - CodeLens BaseAgent Specialist (``shared.contracts.agent_interface.BaseAgent``)

Never executes uploaded repository code or dynamically imports scanned modules.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Any

from intelligence.discovery.agents.scope import (
    LexicalScope,
    ModuleBinding,
    ScopeStack,
    SymbolBinding,
    VarBinding,
    collect_docstring_node_ids,
    dotted_name,
    extract_static_string_list,
    merge_branch_scopes,
    safe_static_string,
)
from intelligence.evidence.collector import make_line_evidence, normalize_line_number
from intelligence.repository.scanner import ScannedFile
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem

MAX_ACTIVE_EVIDENCE = 12
MAX_IMPORT_EVIDENCE = 3
MAX_CONFIG_EVIDENCE = 3
MAX_GRAPHS = 20
MAX_NODES_PER_GRAPH = 50
MAX_EDGES_PER_GRAPH = 50
MAX_COND_EDGES_PER_GRAPH = 30
MAX_STATE_SCHEMAS = 20
MAX_ITEMS_LIST = 25

_LANGGRAPH_GRAPH_SYMBOLS: frozenset[str] = frozenset({"StateGraph", "MessageGraph", "START", "END"})
_LANGGRAPH_PREBUILT_SYMBOLS: frozenset[str] = frozenset(
    {"ToolNode", "tools_condition", "create_react_agent"}
)
_LANGGRAPH_TYPE_SYMBOLS: frozenset[str] = frozenset({"Command", "Send", "interrupt"})
_LANGGRAPH_CHECKPOINTER_SYMBOLS: frozenset[str] = frozenset(
    {
        "MemorySaver",
        "InMemorySaver",
        "SqliteSaver",
        "AsyncSqliteSaver",
        "PostgresSaver",
        "AsyncPostgresSaver",
        "BaseCheckpointSaver",
    }
)
_LANGGRAPH_SUBMODULES: frozenset[str] = frozenset({"graph", "prebuilt", "checkpoint", "types"})

_LANGCHAIN_AGENT_SYMBOLS: frozenset[str] = frozenset(
    {
        "AgentExecutor",
        "create_tool_calling_agent",
        "create_react_agent",
        "create_structured_chat_agent",
        "create_openai_tools_agent",
        "create_openai_functions_agent",
    }
)
_LANGCHAIN_EXECUTOR_METHODS: frozenset[str] = frozenset({"invoke", "ainvoke", "stream", "astream"})

_TYPING_MODULES: frozenset[str] = frozenset({"typing", "typing_extensions"})
_SCHEMA_TYPING_FW = "schema_typing"
_SCHEMA_PYDANTIC_FW = "schema_pydantic"


@dataclass
class GraphRecord:
    """Extracted static representation of a LangGraph ``StateGraph`` or ``MessageGraph``."""

    record_id: str
    graph_name: str | None
    graph_kind: str
    state_schema: str | None
    file_path: str
    line_start: int | None
    nodes: list[dict[str, Any]] = field(default_factory=list)
    edges: list[dict[str, Any]] = field(default_factory=list)
    conditional_edges: list[dict[str, Any]] = field(default_factory=list)
    checkpointer: str | None = None
    checkpointer_dynamic: bool = False
    compiled: bool = False
    compile_line: int | None = None
    interrupt_before_present: bool = False
    interrupt_after_present: bool = False
    schema_details: dict[str, Any] | None = None
    schema_shadowed_or_ambiguous: bool = False


@dataclass
class FrameworkAccumulator:
    """Bounded evidence and structured metadata collected for one agent framework."""

    active_evidence: list[EvidenceItem] = field(default_factory=list)
    import_evidence: list[EvidenceItem] = field(default_factory=list)
    config_evidence: list[EvidenceItem] = field(default_factory=list)
    graphs: list[GraphRecord] = field(default_factory=list)
    tool_nodes: list[dict[str, Any]] = field(default_factory=list)
    prebuilt_agents: list[dict[str, Any]] = field(default_factory=list)
    type_primitives: list[dict[str, Any]] = field(default_factory=list)
    state_schemas: list[dict[str, Any]] = field(default_factory=list)
    langchain_calls: list[dict[str, Any]] = field(default_factory=list)
    base_agent_subclasses: list[dict[str, Any]] = field(default_factory=list)
    dynamic_constructs_count: int = 0
    ambiguous_constructs_count: int = 0
    seen_ev_keys: set[tuple[str | None, int | None, str]] = field(default_factory=set)
    seen_dep_keys: set[tuple[str, str, str, int | None, str]] = field(default_factory=set)

    def _add(
        self,
        bucket: list[EvidenceItem],
        item: EvidenceItem,
        limit: int,
        kind: str,
    ) -> None:
        key = (item.file_path, item.line_start, kind)
        if key in self.seen_ev_keys or len(bucket) >= limit:
            return
        self.seen_ev_keys.add(key)
        bucket.append(item)

    def add_active(self, item: EvidenceItem, kind: str) -> None:
        self._add(self.active_evidence, item, MAX_ACTIVE_EVIDENCE, kind)

    def add_import(self, item: EvidenceItem) -> None:
        self._add(self.import_evidence, item, MAX_IMPORT_EVIDENCE, "import")

    def add_config(self, item: EvidenceItem, kind: str) -> None:
        self._add(self.config_evidence, item, MAX_CONFIG_EVIDENCE, kind)


def _match_import_module(module_name: str, symbol_name: str | None) -> str | None:
    """Return canonical framework ID if an imported module (and optional symbol) matches."""
    # LangGraph
    if module_name == "langgraph":
        if symbol_name is None or symbol_name in _LANGGRAPH_SUBMODULES:
            return "langgraph"
        return None
    if module_name == "langgraph.graph" or module_name.startswith("langgraph.graph."):
        if symbol_name is None or symbol_name in _LANGGRAPH_GRAPH_SYMBOLS:
            return "langgraph"
        return None
    if module_name == "langgraph.prebuilt" or module_name.startswith("langgraph.prebuilt."):
        if symbol_name is None or symbol_name in _LANGGRAPH_PREBUILT_SYMBOLS:
            return "langgraph"
        return None
    if module_name == "langgraph.checkpoint" or module_name.startswith("langgraph.checkpoint."):
        if symbol_name is None or _is_checkpointer_symbol(symbol_name):
            return "langgraph"
        return None
    if module_name == "langgraph.types" or module_name.startswith("langgraph.types."):
        if symbol_name is None or symbol_name in _LANGGRAPH_TYPE_SYMBOLS:
            return "langgraph"
        return None

    # LangChain AgentExecutor family
    if module_name in {
        "langchain.agents",
        "langchain.agents.agent",
        "langchain.agents.tool_calling_agent.base",
        "langchain.agents.react.agent",
    } or module_name.startswith("langchain.agents."):
        if symbol_name is None or symbol_name in _LANGCHAIN_AGENT_SYMBOLS:
            return "langchain"
        return None

    # CodeLens authoritative BaseAgent
    if module_name == "shared.contracts.agent_interface":
        if symbol_name is None or symbol_name == "BaseAgent":
            return "codelens_base_agent"
        return None

    return None


def _is_checkpointer_symbol(symbol: str) -> bool:
    return symbol in _LANGGRAPH_CHECKPOINTER_SYMBOLS or (
        len(symbol) > 5 and symbol.endswith("Saver") and symbol[0].isupper()
    )


def _classify_symbol(binding: SymbolBinding) -> str | None:
    """Return call kind for a verified imported symbol."""
    fw, sym, mod = binding.framework, binding.symbol, binding.module
    if fw == "langgraph":
        if mod.startswith("langgraph.graph") and sym in {"StateGraph", "MessageGraph"}:
            return "graph_init"
        if mod.startswith("langgraph.prebuilt"):
            if sym == "ToolNode":
                return "tool_node_init"
            if sym == "create_react_agent":
                return "prebuilt_react_agent"
        if mod.startswith("langgraph.checkpoint") and _is_checkpointer_symbol(sym):
            return "checkpointer_init"
        if mod.startswith("langgraph.types") and sym in _LANGGRAPH_TYPE_SYMBOLS:
            return "type_primitive"
    elif fw == "langchain" and sym in _LANGCHAIN_AGENT_SYMBOLS:
        return "langchain_executor_init" if sym == "AgentExecutor" else "langchain_agent_factory"
    return None


def _classify_module_attr(binding: ModuleBinding, rest: str) -> tuple[str, str] | None:
    """Classify ``alias.<rest>`` call target into ``(kind, symbol_name)``."""
    fw, mod = binding.framework, binding.module
    if fw == "langgraph":
        full_tail = rest
        # Support "import langgraph" + "langgraph.graph.StateGraph"
        if mod == "langgraph" and "." in rest:
            submod, tail = rest.split(".", 1)
            if submod in _LANGGRAPH_SUBMODULES:
                mod = f"langgraph.{submod}"
                full_tail = tail
        if mod.startswith("langgraph.graph") and full_tail in {"StateGraph", "MessageGraph"}:
            return "graph_init", full_tail
        if mod.startswith("langgraph.prebuilt"):
            if full_tail == "ToolNode":
                return "tool_node_init", full_tail
            if full_tail == "create_react_agent":
                return "prebuilt_react_agent", full_tail
        if mod.startswith("langgraph.checkpoint") or ".checkpoint." in mod:
            # Handle SqliteSaver.from_conn_string(...) and checkpoint.memory.MemorySaver(...)
            parts = full_tail.split(".")
            if len(parts) == 1 and _is_checkpointer_symbol(parts[0]):
                return "checkpointer_init", parts[0]
            if len(parts) == 2 and _is_checkpointer_symbol(parts[0]) and parts[1] == "from_conn_string":
                return "checkpointer_init", parts[0]
            if len(parts) >= 2 and _is_checkpointer_symbol(parts[-1]):
                return "checkpointer_init", parts[-1]
            if len(parts) >= 3 and _is_checkpointer_symbol(parts[-2]) and parts[-1] == "from_conn_string":
                return "checkpointer_init", parts[-2]
        if mod.startswith("langgraph.types") and full_tail in _LANGGRAPH_TYPE_SYMBOLS:
            return "type_primitive", full_tail
    elif fw == "langchain":
        if rest in _LANGCHAIN_AGENT_SYMBOLS:
            return (
                ("langchain_executor_init", rest)
                if rest == "AgentExecutor"
                else ("langchain_agent_factory", rest)
            )
        if rest == "AgentExecutor.from_agent_and_tools":
            return "langchain_executor_init", "AgentExecutor"
    return None


def _is_annotated_expr(
    expr: ast.expr,
    sym_aliases: dict[str, SymbolBinding],
    mod_aliases: dict[str, ModuleBinding],
) -> bool:
    if isinstance(expr, ast.Subscript):
        name = dotted_name(expr.value)
        if name is None:
            return False
        sym = sym_aliases.get(name)
        if sym is not None and sym.framework == _SCHEMA_TYPING_FW and sym.symbol == "Annotated":
            return True
        if "." in name:
            for alias in sorted(mod_aliases, key=len, reverse=True):
                if name.startswith(f"{alias}."):
                    mb = mod_aliases[alias]
                    rest = name[len(alias) + 1 :]
                    return mb.framework == _SCHEMA_TYPING_FW and rest == "Annotated"
    return False


class _PythonAgentAnalyzer:
    """Single-pass, lexically scoped AST analyzer for Phase B2.1 agent frameworks."""

    def __init__(
        self,
        file: ScannedFile,
        raw_lines: list[str],
        accumulators: dict[str, FrameworkAccumulator],
        docstring_node_ids: set[int],
    ) -> None:
        self.file = file
        self.raw_lines = raw_lines
        self.accumulators = accumulators
        self.docstring_node_ids = docstring_node_ids
        self.scope_stack = ScopeStack()
        self.graphs_by_id: dict[str, GraphRecord] = {}
        self._graph_seq = 0

    def _line_text(self, line_no: int | None) -> str | None:
        if line_no and line_no <= len(self.raw_lines):
            return self.raw_lines[line_no - 1]
        return None

    def _new_graph_record(
        self,
        *,
        kind: str,
        state_schema: str | None,
        line_no: int | None,
    ) -> GraphRecord:
        self._graph_seq += 1
        rec_id = f"{self.file.relative_path}:graph:{self._graph_seq}"
        rec = GraphRecord(
            record_id=rec_id,
            graph_name=None,
            graph_kind=kind,
            state_schema=state_schema,
            file_path=self.file.relative_path,
            line_start=line_no,
        )
        self.graphs_by_id[rec_id] = rec
        acc = self.accumulators["langgraph"]
        if len(acc.graphs) < MAX_GRAPHS:
            acc.graphs.append(rec)
        return rec

    def _match_schema_import(
        self, module_name: str, sym: str | None
    ) -> tuple[str, str] | None:
        if module_name in _TYPING_MODULES:
            if sym is None:
                return _SCHEMA_TYPING_FW, "module"
            if sym in {"TypedDict", "Annotated"}:
                return _SCHEMA_TYPING_FW, "symbol"
        elif module_name == "pydantic":
            if sym is None:
                return _SCHEMA_PYDANTIC_FW, "module"
            if sym == "BaseModel":
                return _SCHEMA_PYDANTIC_FW, "symbol"
        return None

    def _record_import_evidence(
        self,
        fw: str,
        line_no: int | None,
        mod_name: str,
        sym: str | None = None,
    ) -> None:
        details: dict[str, Any] = {
            "framework": fw,
            "detection_method": "python_ast_import",
            "evidence_kind": "import",
            "imported_module": mod_name,
        }
        if sym is not None:
            details["imported_symbol"] = sym
        self.accumulators[fw].add_import(
            make_line_evidence(
                self.file,
                line_number=line_no,
                snippet=self._line_text(line_no),
                collector="agent_detector",
                status=EvidenceStatus.INFERRED,
                confidence=0.8,
                details=details,
            )
        )

    def _handle_import(self, node: ast.Import) -> None:
        cur = self.scope_stack.current
        line_no = normalize_line_number(node.lineno)
        for alias_node in node.names:
            mod_name = alias_node.name
            bound = alias_node.asname if alias_node.asname else mod_name
            schema_match = self._match_schema_import(mod_name, None)
            if schema_match is not None:
                schema_fw, _kind = schema_match
                cur.module_aliases[bound] = ModuleBinding(framework=schema_fw, module=mod_name)
                if bound in self.scope_stack.lookup_symbol_aliases():
                    cur.symbol_aliases[bound] = None
                cur.schema_defs[bound] = None
                continue
            fw = _match_import_module(mod_name, None)
            if fw is None:
                if bound in self.scope_stack.lookup_module_aliases():
                    cur.module_aliases[bound] = None
                if bound in self.scope_stack.lookup_symbol_aliases():
                    cur.symbol_aliases[bound] = None
                cur.schema_defs[bound] = None
                continue
            cur.module_aliases[bound] = ModuleBinding(framework=fw, module=mod_name)
            cur.schema_defs[bound] = None
            self._record_import_evidence(fw, line_no, mod_name)

    def _handle_import_from(self, node: ast.ImportFrom) -> None:
        if (node.level or 0) > 0 or not node.module:
            return
        cur = self.scope_stack.current
        mod_name = node.module
        line_no = normalize_line_number(node.lineno)
        for alias_node in node.names:
            sym = alias_node.name
            if sym == "*":
                fw = _match_import_module(mod_name, None)
                if fw is not None:
                    self._record_import_evidence(fw, line_no, mod_name, "*")
                continue

            bound = alias_node.asname if alias_node.asname else sym
            schema_match = self._match_schema_import(mod_name, sym)
            if schema_match is not None:
                schema_fw, _kind = schema_match
                cur.symbol_aliases[bound] = SymbolBinding(
                    framework=schema_fw, symbol=sym, module=mod_name
                )
                if bound in self.scope_stack.lookup_module_aliases():
                    cur.module_aliases[bound] = None
                cur.schema_defs[bound] = None
                continue

            full_target = f"{mod_name}.{sym}"
            sub_fw = _match_import_module(full_target, None)
            if sub_fw is not None and (
                full_target
                in {
                    "langgraph.graph",
                    "langgraph.prebuilt",
                    "langgraph.checkpoint",
                    "langgraph.types",
                    "langchain.agents",
                }
                or (
                    full_target.startswith("langgraph.checkpoint.")
                    and not _is_checkpointer_symbol(sym)
                    and sym[:1].islower()
                )
            ):
                cur.module_aliases[bound] = ModuleBinding(framework=sub_fw, module=full_target)
                cur.schema_defs[bound] = None
                self._record_import_evidence(sub_fw, line_no, full_target)
                continue

            fw = _match_import_module(mod_name, sym)
            if fw is None:
                if bound in self.scope_stack.lookup_symbol_aliases():
                    cur.symbol_aliases[bound] = None
                if bound in self.scope_stack.lookup_module_aliases():
                    cur.module_aliases[bound] = None
                cur.schema_defs[bound] = None
                continue
            cur.symbol_aliases[bound] = SymbolBinding(framework=fw, symbol=sym, module=mod_name)
            cur.schema_defs[bound] = None
            self._record_import_evidence(fw, line_no, mod_name, sym)

    def _is_verified_langgraph_endpoint_symbol(self, node: ast.expr) -> str | None:
        name = dotted_name(node)
        if not name:
            return None
        sym_aliases = self.scope_stack.lookup_symbol_aliases()
        if name in sym_aliases:
            b = sym_aliases[name]
            if b.framework == "langgraph" and b.symbol in {"START", "END"}:
                return b.symbol
        if "." in name:
            mod_aliases = self.scope_stack.lookup_module_aliases()
            for alias in sorted(mod_aliases, key=len, reverse=True):
                if name.startswith(f"{alias}."):
                    mb = mod_aliases[alias]
                    rest = name[len(alias) + 1 :]
                    if mb.framework == "langgraph" and rest in {"START", "END"}:
                        return rest
                    if mb.framework == "langgraph" and mb.module == "langgraph" and rest in {
                        "graph.START",
                        "graph.END",
                    }:
                        return rest.rsplit(".", 1)[-1]
        return None

    def _is_tools_condition_symbol(self, node: ast.expr) -> bool:
        name = dotted_name(node)
        if not name:
            return False
        sym_aliases = self.scope_stack.lookup_symbol_aliases()
        if name in sym_aliases:
            b = sym_aliases[name]
            return b.framework == "langgraph" and b.symbol == "tools_condition"
        if "." in name:
            mod_aliases = self.scope_stack.lookup_module_aliases()
            for alias in sorted(mod_aliases, key=len, reverse=True):
                if name.startswith(f"{alias}."):
                    mb = mod_aliases[alias]
                    rest = name[len(alias) + 1 :]
                    return (
                        mb.framework == "langgraph"
                        and (
                            (mb.module.startswith("langgraph.prebuilt") and rest == "tools_condition")
                            or (mb.module == "langgraph" and rest == "prebuilt.tools_condition")
                        )
                    )
        return False

    def _resolve_endpoint(self, node: ast.expr) -> tuple[str | None, bool]:
        """Resolve a LangGraph edge endpoint to ``START``/``END``, literal, or dynamic."""
        sym = self._is_verified_langgraph_endpoint_symbol(node)
        if sym is not None:
            return sym, False
        static_val = safe_static_string(node)
        if static_val is not None:
            return static_val, False
        return None, True

    def _extract_path_map(
        self, node: ast.expr
    ) -> tuple[dict[str, str], list[str], bool]:
        """Extract static conditional-edge ``path_map`` entries without fabricating values."""
        if isinstance(node, ast.Dict):
            mapping: dict[str, str] = {}
            unresolved = False
            for k_node, v_node in zip(node.keys, node.values, strict=False):
                if k_node is None:
                    unresolved = True
                    continue
                k_sym = self._is_verified_langgraph_endpoint_symbol(k_node)
                k = k_sym if k_sym is not None else safe_static_string(k_node)
                v_sym = self._is_verified_langgraph_endpoint_symbol(v_node)
                v = v_sym if v_sym is not None else safe_static_string(v_node)
                if k is None or v is None:
                    unresolved = True
                    continue
                if len(mapping) < MAX_ITEMS_LIST:
                    mapping[k] = v
            return mapping, [], unresolved
        if isinstance(node, (ast.List, ast.Tuple)):
            targets: list[str] = []
            unresolved = False
            for elt in node.elts:
                t_sym = self._is_verified_langgraph_endpoint_symbol(elt)
                t = t_sym if t_sym is not None else safe_static_string(elt)
                if t is None:
                    unresolved = True
                    continue
                if len(targets) < MAX_ITEMS_LIST:
                    targets.append(t)
            return {}, targets, unresolved
        return {}, [], True

    def _resolve_call_classification(
        self, callee: str
    ) -> tuple[str, str, str] | None:
        """Resolve direct/module/classmethod call to ``(framework, kind, symbol)``."""
        sym_aliases = self.scope_stack.lookup_symbol_aliases()
        if callee in sym_aliases:
            b = sym_aliases[callee]
            kind = _classify_symbol(b)
            if kind is not None:
                return b.framework, kind, b.symbol

        if "." in callee:
            head, tail = callee.split(".", 1)
            if head in sym_aliases:
                b = sym_aliases[head]
                if (
                    b.framework == "langgraph"
                    and _is_checkpointer_symbol(b.symbol)
                    and tail == "from_conn_string"
                ):
                    return "langgraph", "checkpointer_init", b.symbol
                if (
                    b.framework == "langchain"
                    and b.symbol == "AgentExecutor"
                    and tail == "from_agent_and_tools"
                ):
                    return "langchain", "langchain_executor_init", "AgentExecutor"

        mod_aliases = self.scope_stack.lookup_module_aliases()
        for alias in sorted(mod_aliases, key=len, reverse=True):
            if callee.startswith(f"{alias}."):
                mb = mod_aliases[alias]
                rest = callee[len(alias) + 1 :]
                classified = _classify_module_attr(mb, rest)
                if classified is not None:
                    kind, sym = classified
                    return mb.framework, kind, sym
        return None

    def _record_graph_op_evidence(
        self,
        *,
        line_no: int | None,
        op: str,
        details: dict[str, Any],
        confidence: float = 0.96,
    ) -> None:
        self.accumulators["langgraph"].add_active(
            make_line_evidence(
                self.file,
                line_number=line_no,
                snippet=self._line_text(line_no),
                collector="agent_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=confidence,
                details={
                    "framework": "langgraph",
                    "detection_method": "python_ast_call",
                    "evidence_kind": op,
                    **details,
                },
            ),
            f"{op}:{details.get('graph_id', '')}",
        )

    def _handle_graph_method_call(
        self,
        call: ast.Call,
        binding: VarBinding,
        method: str,
        arg_bindings: list[VarBinding | None],
        kw_bindings: dict[str, VarBinding | None],
    ) -> VarBinding | None:
        rec = self.graphs_by_id.get(binding.obj_id) if binding.obj_id else None
        if rec is None:
            return None
        line_no = normalize_line_number(call.lineno)
        acc = self.accumulators["langgraph"]
        kw_nodes: dict[str, ast.expr] = {kw.arg: kw.value for kw in call.keywords if kw.arg}

        if method == "add_node":
            node_name: str | None = None
            callable_name: str | None = None
            is_dynamic = False

            if "node" in kw_nodes:
                node_name = safe_static_string(kw_nodes["node"])
                if node_name is None:
                    is_dynamic = True
                action_node = kw_nodes.get("action")
                if action_node is not None:
                    callable_name = dotted_name(action_node)
            elif len(call.args) >= 2:
                node_name = safe_static_string(call.args[0])
                if node_name is None:
                    is_dynamic = True
                callable_name = dotted_name(call.args[1])
            elif len(call.args) == 1:
                single = call.args[0]
                static_single = safe_static_string(single)
                if static_single is not None:
                    node_name = static_single
                else:
                    callable_name = dotted_name(single)
                    if callable_name is None:
                        is_dynamic = True
                action_node = kw_nodes.get("action")
                if action_node is not None and callable_name is None:
                    callable_name = dotted_name(action_node)
            else:
                is_dynamic = True

            if is_dynamic:
                acc.dynamic_constructs_count += 1
            entry: dict[str, Any] = {
                "name": node_name,
                "callable": callable_name,
                "is_dynamic": is_dynamic,
                "file_path": self.file.relative_path,
                "line_start": line_no,
            }
            if len(rec.nodes) < MAX_NODES_PER_GRAPH:
                rec.nodes.append(entry)
            self._record_graph_op_evidence(
                line_no=line_no,
                op="add_node",
                details={
                    "graph_id": rec.record_id,
                    "graph_name": rec.graph_name,
                    "node_name": node_name,
                    "callable": callable_name,
                    "is_dynamic": is_dynamic,
                },
            )
            return binding

        if method == "add_edge":
            src_node = call.args[0] if len(call.args) >= 1 else kw_nodes.get("start_key")
            dst_node = call.args[1] if len(call.args) >= 2 else kw_nodes.get("end_key")
            src, src_dyn = self._resolve_endpoint(src_node) if src_node is not None else (None, True)
            dst, dst_dyn = self._resolve_endpoint(dst_node) if dst_node is not None else (None, True)
            is_dynamic = src_dyn or dst_dyn
            if is_dynamic:
                acc.dynamic_constructs_count += 1
            edge_entry: dict[str, Any] = {
                "source": src,
                "target": dst,
                "is_dynamic": is_dynamic,
                "file_path": self.file.relative_path,
                "line_start": line_no,
            }
            if len(rec.edges) < MAX_EDGES_PER_GRAPH:
                rec.edges.append(edge_entry)
            self._record_graph_op_evidence(
                line_no=line_no,
                op="add_edge",
                details={
                    "graph_id": rec.record_id,
                    "graph_name": rec.graph_name,
                    "source": src,
                    "target": dst,
                    "is_dynamic": is_dynamic,
                },
            )
            return binding

        if method == "add_conditional_edges":
            src_node = call.args[0] if len(call.args) >= 1 else kw_nodes.get("source")
            router_node = call.args[1] if len(call.args) >= 2 else kw_nodes.get("path")
            map_node = call.args[2] if len(call.args) >= 3 else kw_nodes.get("path_map")

            src, src_dyn = self._resolve_endpoint(src_node) if src_node is not None else (None, True)
            router = dotted_name(router_node) if router_node is not None else None
            uses_tools_cond = (
                self._is_tools_condition_symbol(router_node) if router_node is not None else False
            )
            path_map: dict[str, str] = {}
            path_targets: list[str] = []
            map_unresolved = False
            if map_node is not None:
                path_map, path_targets, map_unresolved = self._extract_path_map(map_node)

            is_dynamic = src_dyn or map_unresolved or (router is None)
            if src_dyn or map_unresolved:
                acc.dynamic_constructs_count += 1
            cond_entry: dict[str, Any] = {
                "source": src,
                "router": router,
                "path_map": path_map,
                "path_targets": path_targets,
                "path_map_unresolved": map_unresolved,
                "uses_tools_condition": uses_tools_cond,
                "is_dynamic": is_dynamic,
                "file_path": self.file.relative_path,
                "line_start": line_no,
            }
            if len(rec.conditional_edges) < MAX_COND_EDGES_PER_GRAPH:
                rec.conditional_edges.append(cond_entry)
            self._record_graph_op_evidence(
                line_no=line_no,
                op="add_conditional_edges",
                details={
                    "graph_id": rec.record_id,
                    "graph_name": rec.graph_name,
                    "source": src,
                    "router": router,
                    "path_map": path_map,
                    "path_targets": path_targets,
                    "path_map_unresolved": map_unresolved,
                    "uses_tools_condition": uses_tools_cond,
                },
            )
            return binding

        if method == "compile":
            rec.compiled = True
            rec.compile_line = line_no
            cp_node = kw_nodes.get("checkpointer")
            if cp_node is not None and not (
                isinstance(cp_node, ast.Constant)
                and (cp_node.value is None or cp_node.value is False)
            ):
                cp_binding = kw_bindings.get("checkpointer")
                if cp_binding is not None and cp_binding.kind == "langgraph_checkpointer":
                    rec.checkpointer = cp_binding.symbol
                else:
                    rec.checkpointer_dynamic = True
                    acc.dynamic_constructs_count += 1
            if "interrupt_before" in kw_nodes:
                vals, dyn = extract_static_string_list(kw_nodes["interrupt_before"])
                rec.interrupt_before_present = bool(vals) or dyn > 0
            if "interrupt_after" in kw_nodes:
                vals, dyn = extract_static_string_list(kw_nodes["interrupt_after"])
                rec.interrupt_after_present = bool(vals) or dyn > 0
            self._record_graph_op_evidence(
                line_no=line_no,
                op="compile",
                details={
                    "graph_id": rec.record_id,
                    "graph_name": rec.graph_name,
                    "compiled": True,
                    "checkpointer": rec.checkpointer,
                    "checkpointer_dynamic": rec.checkpointer_dynamic,
                },
                confidence=0.98,
            )
            # Compiled runnable is no longer a StateGraph builder.
            return None

        _ = arg_bindings
        return None

    def _visit_call(self, call: ast.Call) -> VarBinding | None:
        arg_bindings = [self._eval_expr(arg) for arg in call.args]
        kw_bindings: dict[str, VarBinding | None] = {}
        for kw in call.keywords:
            res = self._eval_expr(kw.value)
            if kw.arg:
                kw_bindings[kw.arg] = res

        callee = dotted_name(call.func)
        line_no = normalize_line_number(call.lineno)

        # 1. Verified direct symbol / module-qualified / classmethod call.
        if callee is not None:
            classified = self._resolve_call_classification(callee)
            if classified is not None:
                fw, kind, sym = classified
                return self._record_classified_call(fw, kind, sym, callee, call, line_no)

        # 2. Method call on a tracked variable, self.<attr>, or chained call.
        if isinstance(call.func, ast.Attribute):
            receiver_binding: VarBinding | None = None
            if callee is not None:
                receiver_name = dotted_name(call.func.value)
                if receiver_name is not None:
                    receiver_binding = self.scope_stack.lookup_var_bindings().get(receiver_name)
                    if receiver_binding is None:
                        was_seen, raw_val = self.scope_stack.lookup_raw_var_binding(receiver_name)
                        if was_seen and raw_val is None and call.func.attr in {
                            "add_node",
                            "add_edge",
                            "add_conditional_edges",
                            "compile",
                        }:
                            self.accumulators["langgraph"].ambiguous_constructs_count += 1
                else:
                    receiver_binding = self._eval_expr(call.func.value)
            else:
                receiver_binding = self._eval_expr(call.func.value)

            if receiver_binding is not None:
                if (
                    receiver_binding.framework == "langgraph"
                    and receiver_binding.kind == "langgraph_graph"
                ):
                    return self._handle_graph_method_call(
                        call, receiver_binding, call.func.attr, arg_bindings, kw_bindings
                    )
                if (
                    receiver_binding.framework == "langchain"
                    and receiver_binding.kind == "langchain_executor"
                    and call.func.attr in _LANGCHAIN_EXECUTOR_METHODS
                ):
                    self.accumulators["langchain"].add_active(
                        make_line_evidence(
                            self.file,
                            line_number=line_no,
                            snippet=self._line_text(line_no),
                            collector="agent_detector",
                            status=EvidenceStatus.SOURCE_CONFIRMED,
                            confidence=0.96,
                            details={
                                "framework": "langchain",
                                "detection_method": "python_ast_call",
                                "evidence_kind": "executor_call",
                                "callee": callee or call.func.attr,
                            },
                        ),
                        "executor_call",
                    )
        else:
            self._eval_expr(call.func)
        return None

    def _record_classified_call(
        self,
        fw: str,
        kind: str,
        sym: str,
        callee: str,
        call: ast.Call,
        line_no: int | None,
    ) -> VarBinding | None:
        acc = self.accumulators[fw]
        if kind == "graph_init":
            state_schema: str | None = None
            if call.args:
                state_schema = dotted_name(call.args[0])
            else:
                for kw in call.keywords:
                    if kw.arg == "state_schema":
                        state_schema = dotted_name(kw.value)
            rec = self._new_graph_record(kind=sym, state_schema=state_schema, line_no=line_no)
            if state_schema and "." not in state_schema:
                found_schema, raw_schema = self.scope_stack.lookup_raw_schema_def(state_schema)
                if found_schema:
                    if raw_schema is not None:
                        rec.schema_details = raw_schema
                    else:
                        # Local shadowing, deletion, reassignment, or conflicting branch binding.
                        rec.schema_shadowed_or_ambiguous = True
            acc.add_active(
                make_line_evidence(
                    self.file,
                    line_number=line_no,
                    snippet=self._line_text(line_no),
                    collector="agent_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.96,
                    details={
                        "framework": "langgraph",
                        "detection_method": "python_ast_init",
                        "evidence_kind": "graph_init",
                        "graph_id": rec.record_id,
                        "graph_kind": sym,
                        "state_schema": state_schema,
                        "callee": callee,
                    },
                ),
                f"graph_init:{rec.record_id}",
            )
            return VarBinding(framework="langgraph", kind="langgraph_graph", obj_id=rec.record_id)

        if kind == "checkpointer_init":
            acc.add_active(
                make_line_evidence(
                    self.file,
                    line_number=line_no,
                    snippet=self._line_text(line_no),
                    collector="agent_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.94,
                    details={
                        "framework": "langgraph",
                        "detection_method": "python_ast_init",
                        "evidence_kind": "checkpointer_init",
                        "checkpointer": sym,
                        "callee": callee,
                    },
                ),
                f"checkpointer:{sym}",
            )
            return VarBinding(framework="langgraph", kind="langgraph_checkpointer", symbol=sym)

        if kind == "tool_node_init":
            if len(acc.tool_nodes) < MAX_ITEMS_LIST:
                acc.tool_nodes.append(
                    {"name": sym, "file_path": self.file.relative_path, "line_start": line_no}
                )
            acc.add_active(
                make_line_evidence(
                    self.file,
                    line_number=line_no,
                    snippet=self._line_text(line_no),
                    collector="agent_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.95,
                    details={
                        "framework": "langgraph",
                        "detection_method": "python_ast_init",
                        "evidence_kind": "tool_node_init",
                        "callee": callee,
                    },
                ),
                "tool_node_init",
            )
            return VarBinding(framework="langgraph", kind="langgraph_tool_node", symbol=sym)

        if kind == "prebuilt_react_agent":
            if len(acc.prebuilt_agents) < MAX_ITEMS_LIST:
                acc.prebuilt_agents.append(
                    {"name": sym, "file_path": self.file.relative_path, "line_start": line_no}
                )
            acc.add_active(
                make_line_evidence(
                    self.file,
                    line_number=line_no,
                    snippet=self._line_text(line_no),
                    collector="agent_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.96,
                    details={
                        "framework": "langgraph",
                        "detection_method": "python_ast_call",
                        "evidence_kind": "prebuilt_react_agent",
                        "callee": callee,
                    },
                ),
                "prebuilt_react_agent",
            )
            return VarBinding(framework="langgraph", kind="langgraph_agent", symbol=sym)

        if kind == "type_primitive":
            if len(acc.type_primitives) < MAX_ITEMS_LIST:
                acc.type_primitives.append(
                    {"name": sym, "file_path": self.file.relative_path, "line_start": line_no}
                )
            acc.add_active(
                make_line_evidence(
                    self.file,
                    line_number=line_no,
                    snippet=self._line_text(line_no),
                    collector="agent_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.93,
                    details={
                        "framework": "langgraph",
                        "detection_method": "python_ast_call",
                        "evidence_kind": "type_primitive",
                        "primitive": sym,
                        "callee": callee,
                    },
                ),
                f"type_primitive:{sym}",
            )
            return None

        if kind in {"langchain_executor_init", "langchain_agent_factory"}:
            if len(acc.langchain_calls) < MAX_ITEMS_LIST:
                acc.langchain_calls.append(
                    {"symbol": sym, "file_path": self.file.relative_path, "line_start": line_no}
                )
            acc.add_active(
                make_line_evidence(
                    self.file,
                    line_number=line_no,
                    snippet=self._line_text(line_no),
                    collector="agent_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.95,
                    details={
                        "framework": "langchain",
                        "detection_method": (
                            "python_ast_init" if kind == "langchain_executor_init" else "python_ast_call"
                        ),
                        "evidence_kind": kind,
                        "symbol": sym,
                        "callee": callee,
                    },
                ),
                f"{kind}:{sym}",
            )
            var_kind = (
                "langchain_executor" if kind == "langchain_executor_init" else "langchain_agent"
            )
            return VarBinding(framework="langchain", kind=var_kind, symbol=sym)

        return None

    def _eval_expr(self, node: ast.AST) -> VarBinding | None:
        if isinstance(node, ast.Call):
            return self._visit_call(node)
        if isinstance(node, (ast.Name, ast.Attribute)):
            name = dotted_name(node)
            if name is not None:
                return self.scope_stack.lookup_var_bindings().get(name)
            return None
        if isinstance(node, ast.Constant) and id(node) in self.docstring_node_ids:
            return None
        for child in ast.iter_child_nodes(node):
            self._eval_expr(child)
        return None

    def _assign_binding(self, target_name: str, binding: VarBinding | None) -> None:
        self.scope_stack.bind_var(target_name, binding)
        if binding is not None and binding.kind == "langgraph_graph" and binding.obj_id:
            rec = self.graphs_by_id.get(binding.obj_id)
            if rec is not None and rec.graph_name is None:
                rec.graph_name = target_name

    def _inspect_class_bases(self, stmt: ast.ClassDef) -> bool:
        sym_aliases = self.scope_stack.lookup_symbol_aliases()
        mod_aliases = self.scope_stack.lookup_module_aliases()
        line_no = normalize_line_number(stmt.lineno)

        is_typed_dict = False
        is_base_model = False
        is_codelens_base_agent = False

        for base in stmt.bases:
            base_name = dotted_name(base)
            if not base_name:
                continue
            if base_name in sym_aliases:
                sb = sym_aliases[base_name]
                if sb.framework == _SCHEMA_TYPING_FW and sb.symbol == "TypedDict":
                    is_typed_dict = True
                elif sb.framework == _SCHEMA_PYDANTIC_FW and sb.symbol == "BaseModel":
                    is_base_model = True
                elif sb.framework == "codelens_base_agent" and sb.symbol == "BaseAgent":
                    is_codelens_base_agent = True
            elif "." in base_name:
                for alias in sorted(mod_aliases, key=len, reverse=True):
                    if base_name.startswith(f"{alias}."):
                        mb = mod_aliases[alias]
                        rest = base_name[len(alias) + 1 :]
                        if mb.framework == _SCHEMA_TYPING_FW and rest == "TypedDict":
                            is_typed_dict = True
                        elif mb.framework == _SCHEMA_PYDANTIC_FW and rest == "BaseModel":
                            is_base_model = True
                        elif mb.framework == "codelens_base_agent" and rest == "BaseAgent":
                            is_codelens_base_agent = True
                        break

        if is_codelens_base_agent:
            acc = self.accumulators["codelens_base_agent"]
            if len(acc.base_agent_subclasses) < MAX_ITEMS_LIST:
                acc.base_agent_subclasses.append(
                    {
                        "class_name": stmt.name,
                        "file_path": self.file.relative_path,
                        "line_start": line_no,
                    }
                )
            acc.add_active(
                make_line_evidence(
                    self.file,
                    line_number=line_no,
                    snippet=self._line_text(line_no),
                    collector="agent_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.97,
                    details={
                        "framework": "codelens_base_agent",
                        "detection_method": "python_ast_subclass",
                        "evidence_kind": "base_agent_subclass",
                        "class_name": stmt.name,
                    },
                ),
                f"subclass:{stmt.name}",
            )

        if is_typed_dict or is_base_model:
            fields: list[str] = []
            annotated_fields: list[str] = []
            for body_stmt in stmt.body:
                if isinstance(body_stmt, ast.AnnAssign) and isinstance(body_stmt.target, ast.Name):
                    fname = body_stmt.target.id
                    if len(fields) < MAX_ITEMS_LIST:
                        fields.append(fname)
                    if (
                        _is_annotated_expr(body_stmt.annotation, sym_aliases, mod_aliases)
                        and len(annotated_fields) < MAX_ITEMS_LIST
                    ):
                        annotated_fields.append(fname)
            schema_entry: dict[str, Any] = {
                "name": stmt.name,
                "kind": "TypedDict" if is_typed_dict else "BaseModel",
                "fields": fields,
                "annotated_fields": annotated_fields,
                "file_path": self.file.relative_path,
                "line_start": line_no,
            }
            self.scope_stack.shadow_name(stmt.name, clear_schema=False)
            self.scope_stack.bind_schema_def(stmt.name, schema_entry)
            return True
        return False

    def _visit_body(self, stmts: list[ast.stmt]) -> None:
        for stmt in stmts:
            self._visit_stmt(stmt)

    def _visit_stmt(self, stmt: ast.stmt) -> None:
        if isinstance(stmt, ast.Import):
            self._handle_import(stmt)
        elif isinstance(stmt, ast.ImportFrom):
            self._handle_import_from(stmt)
        elif isinstance(stmt, ast.Assign):
            binding = self._eval_expr(stmt.value)
            for target in stmt.targets:
                t_name = dotted_name(target)
                if t_name and binding is not None:
                    self._assign_binding(t_name, binding)
                else:
                    self.scope_stack.invalidate_target(target)
        elif isinstance(stmt, ast.AnnAssign):
            if stmt.value is not None:
                binding = self._eval_expr(stmt.value)
                t_name = dotted_name(stmt.target)
                if t_name and binding is not None:
                    self._assign_binding(t_name, binding)
                else:
                    self.scope_stack.invalidate_target(stmt.target)
        elif isinstance(stmt, ast.AugAssign):
            self._eval_expr(stmt.value)
            self.scope_stack.invalidate_target(stmt.target)
        elif isinstance(stmt, ast.Delete):
            for target in stmt.targets:
                self.scope_stack.invalidate_target(target)
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                binding = self._eval_expr(item.context_expr)
                if item.optional_vars is not None:
                    t_name = dotted_name(item.optional_vars)
                    if t_name and binding is not None:
                        self._assign_binding(t_name, binding)
                    else:
                        self.scope_stack.invalidate_target(item.optional_vars)
            self._visit_body(stmt.body)
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in stmt.decorator_list:
                self._eval_expr(dec)
            for default in stmt.args.defaults:
                self._eval_expr(default)
            for kw_default in stmt.args.kw_defaults:
                if kw_default is not None:
                    self._eval_expr(kw_default)
            fn_scope = LexicalScope(
                is_init_method=(stmt.name == "__init__" and self.scope_stack.current.is_class)
            )
            self.scope_stack.shadow_name(stmt.name)
            self.scope_stack.push(fn_scope)
            try:
                self.scope_stack.shadow_parameters(stmt.args)
                self._visit_body(stmt.body)
                if fn_scope.is_init_method:
                    self.scope_stack.propagate_init_self_attrs()
            finally:
                self.scope_stack.pop()
        elif isinstance(stmt, ast.ClassDef):
            for dec in stmt.decorator_list:
                self._eval_expr(dec)
            for base in stmt.bases:
                self._eval_expr(base)
            for kw in stmt.keywords:
                self._eval_expr(kw.value)
            is_schema = self._inspect_class_bases(stmt)
            if not is_schema:
                self.scope_stack.shadow_name(stmt.name)
            self.scope_stack.push(LexicalScope(is_class=True))
            try:
                self._visit_body(stmt.body)
            finally:
                self.scope_stack.pop()
        elif isinstance(stmt, ast.If):
            self._eval_expr(stmt.test)
            saved = self.scope_stack.current.copy()
            self.scope_stack.current = saved.copy()
            self._visit_body(stmt.body)
            branches = [self.scope_stack.current]
            if stmt.orelse:
                self.scope_stack.current = saved.copy()
                self._visit_body(stmt.orelse)
                branches.append(self.scope_stack.current)
            self.scope_stack.current = saved
            merge_branch_scopes(saved, branches, exhaustive=bool(stmt.orelse))
        elif isinstance(stmt, (ast.For, ast.AsyncFor)):
            self._eval_expr(stmt.iter)
            saved = self.scope_stack.current.copy()
            self.scope_stack.current = saved.copy()
            self.scope_stack.invalidate_target(stmt.target)
            self._visit_body(stmt.body)
            branches = [self.scope_stack.current]
            if stmt.orelse:
                self.scope_stack.current = saved.copy()
                self._visit_body(stmt.orelse)
                branches.append(self.scope_stack.current)
            self.scope_stack.current = saved
            merge_branch_scopes(saved, branches, exhaustive=False)
        elif isinstance(stmt, ast.While):
            self._eval_expr(stmt.test)
            saved = self.scope_stack.current.copy()
            self.scope_stack.current = saved.copy()
            self._visit_body(stmt.body)
            branches = [self.scope_stack.current]
            if stmt.orelse:
                self.scope_stack.current = saved.copy()
                self._visit_body(stmt.orelse)
                branches.append(self.scope_stack.current)
            self.scope_stack.current = saved
            merge_branch_scopes(saved, branches, exhaustive=False)
        elif isinstance(stmt, ast.Try):
            saved = self.scope_stack.current.copy()
            self.scope_stack.current = saved.copy()
            self._visit_body(stmt.body)
            try_scope = self.scope_stack.current
            branches = [try_scope]
            for handler in stmt.handlers:
                h_scope = saved.copy()
                self.scope_stack.current = h_scope
                if handler.name:
                    h_scope.var_bindings[handler.name] = None
                self._visit_body(handler.body)
                branches.append(self.scope_stack.current)
            if stmt.orelse:
                # Python executes `else` only when the `try` body completed without raising.
                self.scope_stack.current = try_scope
                self._visit_body(stmt.orelse)
                branches[0] = self.scope_stack.current
            self.scope_stack.current = saved
            merge_branch_scopes(saved, branches, exhaustive=bool(stmt.handlers))
            if stmt.finalbody:
                self._visit_body(stmt.finalbody)
        elif isinstance(stmt, ast.Global):
            self.scope_stack.handle_global(list(stmt.names))
        elif isinstance(stmt, ast.Nonlocal):
            self.scope_stack.handle_nonlocal(list(stmt.names))
        elif isinstance(stmt, ast.Expr):
            self._eval_expr(stmt.value)
        elif isinstance(stmt, ast.Return) and stmt.value is not None:
            self._eval_expr(stmt.value)
        elif isinstance(stmt, ast.Raise):
            if stmt.exc is not None:
                self._eval_expr(stmt.exc)
            if stmt.cause is not None:
                self._eval_expr(stmt.cause)
        elif isinstance(stmt, ast.Assert):
            self._eval_expr(stmt.test)
            if stmt.msg is not None:
                self._eval_expr(stmt.msg)
        else:
            for child in ast.iter_child_nodes(stmt):
                if isinstance(child, ast.stmt):
                    self._visit_stmt(child)
                elif isinstance(child, ast.expr):
                    self._eval_expr(child)

    def finalize_file(self) -> None:
        """Resolve deferred module-level schemas and collect unique referenced graph schemas."""
        lg_acc = self.accumulators["langgraph"]
        module_schemas = self.scope_stack.scopes[0].schema_defs
        seen_schema_keys: set[tuple[str | None, int | None, str | None]] = set()
        for rec in self.graphs_by_id.values():
            if (
                rec.schema_details is None
                and not rec.schema_shadowed_or_ambiguous
                and rec.state_schema
                and "." not in rec.state_schema
            ):
                # Support valid forward references to unambiguous top-level module schemas only.
                mod_schema = module_schemas.get(rec.state_schema)
                if mod_schema is not None:
                    rec.schema_details = mod_schema
            if rec.schema_details is not None:
                key = (
                    rec.schema_details.get("file_path"),
                    rec.schema_details.get("line_start"),
                    rec.schema_details.get("name"),
                )
                if key not in seen_schema_keys and len(lg_acc.state_schemas) < MAX_STATE_SCHEMAS:
                    seen_schema_keys.add(key)
                    lg_acc.state_schemas.append(rec.schema_details)


def analyze_python_agent_file(
    file: ScannedFile,
    accumulators: dict[str, FrameworkAccumulator],
) -> bool:
    """Parse and analyze one Python file in a single AST pass. Returns ``False`` on parse error."""
    if not isinstance(file.content, str):
        return False
    try:
        tree = ast.parse(file.content, filename=file.relative_path)
    except (SyntaxError, ValueError, TypeError):
        return False

    raw_lines = file.content.splitlines()
    docstring_node_ids = collect_docstring_node_ids(tree)
    analyzer = _PythonAgentAnalyzer(file, raw_lines, accumulators, docstring_node_ids)
    analyzer._visit_body(tree.body)
    analyzer.finalize_file()
    return True
