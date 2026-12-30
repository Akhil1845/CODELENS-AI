"""Reusable Python AST scope, import-binding, and safe-literal helpers for agent discovery."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Any

from intelligence.evidence.collector import sanitize_snippet

# Reject credential-like literals from extracted identifiers, node names, and metadata.
_SECRET_LIKE_LITERAL_RE = re.compile(
    r"(?:REDACTED|(?<![A-Za-z0-9])sk-(?:proj|svcacct|ant)-[A-Za-z0-9_-]{12,}|"
    r"(?<![A-Za-z0-9])sk-[A-Za-z0-9]{12,}|"
    r"gsk_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z\-_]{16,}|"
    r"gh[pousr]_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|://)"
)


@dataclass(frozen=True)
class ModuleBinding:
    """Verified import alias binding to a framework module path."""

    framework: str
    module: str


@dataclass(frozen=True)
class SymbolBinding:
    """Verified import alias binding to a framework symbol."""

    framework: str
    symbol: str
    module: str


@dataclass(frozen=True)
class VarBinding:
    """Tracked runtime variable binding created by a verified framework construct."""

    framework: str
    kind: str
    obj_id: str | None = None
    symbol: str | None = None
    # Composed termination-condition class names (e.g., A() | B() or A() & B()).
    symbols: tuple[str, ...] = ()


def dotted_name(node: ast.expr) -> str | None:
    """Return dotted identifier string for ``Name``/``Attribute`` chains."""
    parts: list[str] = []
    cur: ast.expr = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        parts.reverse()
        return ".".join(parts)
    return None


def safe_static_string(node: ast.expr, *, max_length: int = 120) -> str | None:
    """Return a sanitized string literal, or ``None`` for dynamic or secret-like values."""
    if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
        return None
    cleaned = node.value.strip()
    if not cleaned or len(cleaned) > max_length:
        return None
    if _SECRET_LIKE_LITERAL_RE.search(cleaned):
        return None
    sanitized = sanitize_snippet(cleaned, max_length=max_length)
    if not sanitized or "REDACTED" in sanitized:
        return None
    return sanitized


def extract_static_string_list(
    node: ast.expr,
    *,
    max_items: int = 25,
    max_length: int = 120,
) -> tuple[list[str], int]:
    """Extract static string elements from list/tuple/set literals, counting dynamic items."""
    if not isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return [], 1
    values: list[str] = []
    dynamic_count = 0
    for elt in node.elts:
        val = safe_static_string(elt, max_length=max_length)
        if val is None:
            dynamic_count += 1
            continue
        if len(values) < max_items:
            values.append(val)
    return values, dynamic_count


def extract_static_str_dict(
    node: ast.expr,
    *,
    max_items: int = 25,
    max_length: int = 120,
) -> tuple[dict[str, str], int]:
    """Extract static ``{str: str}`` entries from a dict literal, counting dynamic entries."""
    if not isinstance(node, ast.Dict):
        return {}, 1
    mapping: dict[str, str] = {}
    dynamic_count = 0
    for key_node, val_node in zip(node.keys, node.values, strict=False):
        if key_node is None:
            dynamic_count += 1
            continue
        k = safe_static_string(key_node, max_length=max_length)
        v = safe_static_string(val_node, max_length=max_length)
        if k is None or v is None:
            dynamic_count += 1
            continue
        if len(mapping) < max_items:
            mapping[k] = v
    return mapping, dynamic_count


def collect_docstring_node_ids(tree: ast.Module) -> set[int]:
    """Identify AST node IDs belonging to module, class, and function docstrings."""
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if not node.body:
                continue
            first = node.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                ids.add(id(first.value))
    return ids


@dataclass
class LexicalScope:
    """Bindings visible within one Python lexical scope (module, class, or function)."""

    module_aliases: dict[str, ModuleBinding | None] = field(default_factory=dict)
    symbol_aliases: dict[str, SymbolBinding | None] = field(default_factory=dict)
    var_bindings: dict[str, VarBinding | None] = field(default_factory=dict)
    # Class-level self.<attr> bindings propagated from __init__ after merge,
    # or per-method local overrides.
    self_attrs: dict[str, VarBinding | None] = field(default_factory=dict)
    # Lexically scoped state-schema class definitions (None = shadowed/ambiguous/deleted).
    schema_defs: dict[str, dict[str, Any] | None] = field(default_factory=dict)
    is_class: bool = False
    is_init_method: bool = False

    def copy(self) -> LexicalScope:
        return LexicalScope(
            module_aliases=dict(self.module_aliases),
            symbol_aliases=dict(self.symbol_aliases),
            var_bindings=dict(self.var_bindings),
            self_attrs=dict(self.self_attrs),
            schema_defs=dict(self.schema_defs),
            is_class=self.is_class,
            is_init_method=self.is_init_method,
        )


def merge_branch_scopes(
    base: LexicalScope,
    branches: list[LexicalScope],
    *,
    exhaustive: bool,
) -> None:
    """Conservatively merge bindings modified across control-flow branches.

    Conflicting or partially assigned bindings become ``None`` (ambiguous) so
    no framework construct is attributed to a guessed branch.
    """
    all_branches = branches if exhaustive else [*branches, base]

    def _merge_dict(attr: str) -> None:
        base_map: dict[str, object] = getattr(base, attr)
        keys: set[str] = set()
        for br in branches:
            br_map: dict[str, object] = getattr(br, attr)
            for key, val in br_map.items():
                if key not in base_map or base_map[key] != val:
                    keys.add(key)
        for key in keys:
            sentinel = object()
            vals = [getattr(br, attr).get(key, sentinel) for br in all_branches]
            first = vals[0]
            if first is not sentinel and all(v == first for v in vals[1:]):
                base_map[key] = first
            else:
                base_map[key] = None

    _merge_dict("module_aliases")
    _merge_dict("symbol_aliases")
    _merge_dict("var_bindings")
    _merge_dict("self_attrs")
    _merge_dict("schema_defs")


class ScopeStack:
    """Manages lexical scopes, shadowing, conservative invalidation, and lookups."""

    def __init__(self) -> None:
        self.scopes: list[LexicalScope] = [LexicalScope()]

    @property
    def current(self) -> LexicalScope:
        return self.scopes[-1]

    @current.setter
    def current(self, scope: LexicalScope) -> None:
        self.scopes[-1] = scope

    def push(self, scope: LexicalScope) -> None:
        self.scopes.append(scope)

    def pop(self) -> LexicalScope:
        return self.scopes.pop()

    def lookup_module_aliases(self) -> dict[str, ModuleBinding]:
        merged: dict[str, ModuleBinding | None] = {}
        for scope in self.scopes:
            merged.update(scope.module_aliases)
        return {k: v for k, v in merged.items() if v is not None}

    def lookup_symbol_aliases(self) -> dict[str, SymbolBinding]:
        merged: dict[str, SymbolBinding | None] = {}
        for scope in self.scopes:
            merged.update(scope.symbol_aliases)
        return {k: v for k, v in merged.items() if v is not None}

    def lookup_var_bindings(self) -> dict[str, VarBinding]:
        merged: dict[str, VarBinding | None] = {}
        for scope in self.scopes:
            if scope.is_class:
                for attr, val in scope.self_attrs.items():
                    merged[f"self.{attr}"] = val
                continue
            merged.update(scope.var_bindings)
            for attr, val in scope.self_attrs.items():
                merged[f"self.{attr}"] = val
        return {k: v for k, v in merged.items() if v is not None}

    def lookup_raw_var_binding(self, name: str) -> tuple[bool, VarBinding | None]:
        """Return ``(was_declared_or_invalidated, binding)`` for ambiguity detection."""
        if name.startswith("self."):
            attr = name[5:]
            if "." in attr:
                return False, None
            found = False
            val: VarBinding | None = None
            for scope in self.scopes:
                if attr in scope.self_attrs:
                    found = True
                    val = scope.self_attrs[attr]
            return found, val
        found = False
        val = None
        for scope in self.scopes:
            if scope.is_class:
                continue
            if name in scope.var_bindings:
                found = True
                val = scope.var_bindings[name]
        return found, val

    def lookup_schema_defs(self) -> dict[str, dict[str, Any]]:
        merged: dict[str, dict[str, Any] | None] = {}
        for scope in self.scopes:
            if scope.is_class:
                continue
            merged.update(scope.schema_defs)
        return {k: v for k, v in merged.items() if v is not None}

    def lookup_raw_schema_def(self, name: str) -> tuple[bool, dict[str, Any] | None]:
        """Return ``(was_declared_or_shadowed, schema_dict)`` for lexical resolution."""
        found = False
        val: dict[str, Any] | None = None
        for scope in self.scopes:
            if scope.is_class:
                continue
            if name in scope.schema_defs:
                found = True
                val = scope.schema_defs[name]
        return found, val

    def bind_schema_def(self, name: str, schema: dict[str, Any]) -> None:
        self.current.schema_defs[name] = schema

    def bind_var(self, target_name: str, value: VarBinding | None) -> None:
        """Bind a variable or ``self.<attr>`` in the active scope only.

        Does not eagerly mutate an enclosing class scope from ``__init__``;
        call ``propagate_init_self_attrs()`` once ``__init__`` finishes.
        """
        cur = self.current
        if target_name.startswith("self."):
            attr = target_name[5:]
            if "." not in attr:
                cur.self_attrs[attr] = value
            return
        cur.var_bindings[target_name] = value
        if target_name in self.lookup_symbol_aliases():
            cur.symbol_aliases[target_name] = None
        if target_name in self.lookup_module_aliases():
            cur.module_aliases[target_name] = None
        if "." not in target_name:
            cur.schema_defs[target_name] = None

    def invalidate_target(self, target: ast.expr) -> None:
        """Invalidate variable/attribute/alias bindings for unknown assignments or deletions."""
        if isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self.invalidate_target(elt)
            return
        name = dotted_name(target)
        if not name:
            return
        cur = self.current
        if name.startswith("self."):
            attr = name[5:]
            if "." not in attr:
                cur.self_attrs[attr] = None
            return
        cur.var_bindings[name] = None
        if name in self.lookup_symbol_aliases():
            cur.symbol_aliases[name] = None
        if name in self.lookup_module_aliases():
            cur.module_aliases[name] = None
        if "." not in name:
            cur.schema_defs[name] = None

    def shadow_name(self, name: str, *, clear_schema: bool = True) -> None:
        """Shadow an imported alias, variable, or schema when a class/function takes its name."""
        cur = self.current
        if name in self.lookup_symbol_aliases():
            cur.symbol_aliases[name] = None
        if name in self.lookup_module_aliases():
            cur.module_aliases[name] = None
        if name in self.lookup_var_bindings():
            cur.var_bindings[name] = None
        if clear_schema:
            cur.schema_defs[name] = None

    def shadow_parameters(self, args: ast.arguments) -> None:
        cur = self.current
        all_args = [*args.posonlyargs, *args.args, *args.kwonlyargs]
        if args.vararg is not None:
            all_args.append(args.vararg)
        if args.kwarg is not None:
            all_args.append(args.kwarg)
        for arg in all_args:
            cur.var_bindings[arg.arg] = None
            cur.symbol_aliases[arg.arg] = None
            cur.module_aliases[arg.arg] = None
            cur.schema_defs[arg.arg] = None

    def propagate_init_self_attrs(self) -> None:
        """Propagate final merged ``self.<attr>`` bindings (including ``None``) to class scope."""
        if len(self.scopes) < 2 or not self.scopes[-2].is_class:
            return
        final_scope = self.scopes[-1]
        class_scope = self.scopes[-2]
        for attr, val in final_scope.self_attrs.items():
            class_scope.self_attrs[attr] = val

    def handle_global(self, names: list[str]) -> None:
        """Conservatively invalidate global bindings rather than tracking cross-call mutations."""
        cur = self.current
        global_scope = self.scopes[0]
        for name in names:
            cur.var_bindings[name] = None
            global_scope.var_bindings[name] = None
            cur.schema_defs[name] = None
            global_scope.schema_defs[name] = None

    def handle_nonlocal(self, names: list[str]) -> None:
        """Conservatively invalidate enclosing non-class bindings declared ``nonlocal``."""
        cur = self.current
        for name in names:
            cur.var_bindings[name] = None
            cur.schema_defs[name] = None
            for outer in reversed(self.scopes[:-1]):
                if outer.is_class:
                    continue
                if name in outer.var_bindings or name in outer.schema_defs:
                    outer.var_bindings[name] = None
                    outer.schema_defs[name] = None
                    break
