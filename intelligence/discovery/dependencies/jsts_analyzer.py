"""Dedicated JavaScript/TypeScript import analyzer plugin (Phase G).

Implements ``LanguageImportAnalyzer`` using a zero-dependency, comment- and
string-aware static scanner (never invokes ``node``, ``npm``, ``npx``, or any
repository code). Outputs deterministic, bounded, snippet-free facts compatible
with both Phase E's module graph and Phase F's SHA-256 fact cache.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from intelligence.discovery.agents.scope import _SECRET_LIKE_LITERAL_RE
from intelligence.discovery.dependencies.jsts_config import (
    JS_TS_SOURCE_EXT_SET,
    JsTsConfigIndex,
    build_jsts_config_index,
    is_node_builtin,
    npm_package_root,
    resolve_jsts_import,
)
from intelligence.discovery.dependencies.usage_analyzer import (
    KNOWN_NPM_MCP_MODULES,
    KNOWN_NPM_PHASE_C_MODULES,
    KNOWN_NPM_PHASE_D_MODULES,
    ImportOrigin,
    SourceImport,
    UsageAnalysisWarning,
)
from intelligence.repository.scanner import ScannedFile

MAX_JSTS_FILE_BYTES = 512 * 1024
MAX_JSTS_IMPORTS_PER_FILE = 400
MAX_JSTS_BINDINGS_PER_STMT = 40
JSTS_CACHE_SCHEMA_VERSION = 2

_KNOWN_NPM_MAPPINGS: dict[str, tuple[str, ...]] = {
    **KNOWN_NPM_MCP_MODULES,
    **KNOWN_NPM_PHASE_C_MODULES,
    **KNOWN_NPM_PHASE_D_MODULES,
}

_IDENT_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
_ES_FROM_RE = re.compile(
    r"""\b(import|export)\s+(?:(type)\s+)?([^;'"`]+?)\s+from\s+(['"])([^'"\r\n]+)\4"""
)
_ES_SIDE_EFFECT_RE = re.compile(r"""\bimport\s+(['"])([^'"\r\n]+)\1""")
_CJS_ASSIGN_RE = re.compile(
    r"""\b(?:const|let|var)\s+(\{[^}]*\}|[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*require\s*\(\s*(['"])([^'"\r\n]+)\2\s*\)"""
)
_CJS_BARE_RE = re.compile(r"""\brequire\s*\(\s*(['"])([^'"\r\n]+)\1\s*\)""")
_DYNAMIC_IMPORT_RE = re.compile(r"""\bimport\s*\(\s*([^)]*?)\s*\)""")
_STRING_LIT_RE = re.compile(r"""^(['"`])([^'"`\r\n]+)\1$""")
_WORD_RE = re.compile(r"\b[A-Za-z_$][A-Za-z0-9_$]*\b")


def _scrub_specifier(raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned or _SECRET_LIKE_LITERAL_RE.search(cleaned):
        return "[REDACTED]"
    return cleaned[:160]


def _strip_comments_and_blank_strings(source: str) -> tuple[str, str, bool]:
    """Return ``(code_with_strings, code_without_strings, lex_ok)`` preserving newlines.

    Handles ``//``, ``/* ... */``, ``'...'``, ``"..."``, and `` `...` ``
    template literals with backslash escapes so URLs and comment-like strings
    never trigger false matches or broken offsets.
    """
    with_str: list[str] = []
    no_str: list[str] = []
    i = 0
    n = len(source)
    lex_ok = True

    while i < n:
        ch = source[i]
        # Line comment
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            i += 2
            while i < n and source[i] != "\n":
                with_str.append(" ")
                no_str.append(" ")
                i += 1
            continue
        # Block comment
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            end = source.find("*/", i + 2)
            if end == -1:
                lex_ok = False
                for c in source[i:]:
                    nl = "\n" if c == "\n" else " "
                    with_str.append(nl)
                    no_str.append(nl)
                break
            chunk = source[i : end + 2]
            for c in chunk:
                nl = "\n" if c == "\n" else " "
                with_str.append(nl)
                no_str.append(nl)
            i = end + 2
            continue
        # Quoted string or template literal
        if ch in {"'", '"', "`"}:
            quote = ch
            with_str.append(ch)
            no_str.append(" ")
            i += 1
            closed = False
            while i < n:
                sc = source[i]
                with_str.append(sc)
                no_str.append("\n" if sc == "\n" else " ")
                if sc == "\\" and i + 1 < n:
                    nxt = source[i + 1]
                    with_str.append(nxt)
                    no_str.append("\n" if nxt == "\n" else " ")
                    i += 2
                    continue
                if sc == quote:
                    closed = True
                    i += 1
                    break
                i += 1
            if not closed and quote != "`":
                lex_ok = False
            continue
        with_str.append(ch)
        no_str.append(ch)
        i += 1

    return "".join(with_str), "".join(no_str), lex_ok


@dataclass(frozen=True)
class JsTsImportBinding:
    """Single imported/re-exported identifier binding inside a JS/TS statement."""

    imported: str | None  # None for namespace/side-effect
    local: str | None
    type_only: bool = False
    ref_count: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "imported": self.imported,
            "local": self.local,
            "type_only": self.type_only,
            "ref_count": self.ref_count,
        }


@dataclass(frozen=True)
class JsTsImportEntry:
    """One parsed JS/TS import, re-export, require(), or dynamic import() record."""

    line_number: int
    kind: str  # import | export_from | require | dynamic_import | side_effect
    specifier: str
    is_type_only: bool = False
    is_dynamic: bool = False
    bindings: tuple[JsTsImportBinding, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "line_number": self.line_number,
            "kind": self.kind,
            "specifier": self.specifier,
            "is_type_only": self.is_type_only,
            "is_dynamic": self.is_dynamic,
            "bindings": [b.to_dict() for b in self.bindings],
        }


@dataclass(frozen=True)
class JsTsFileImportReport:
    """File-local JS/TS import extraction result safe for Phase F caching."""

    parse_error: bool = False
    entries: tuple[JsTsImportEntry, ...] = ()
    truncated: bool = False

    def to_cache_dict(self) -> dict[str, Any]:
        return {
            "kind": "jsts",
            "schema": JSTS_CACHE_SCHEMA_VERSION,
            "parse_error": self.parse_error,
            "truncated": self.truncated,
            "entries": [e.to_dict() for e in self.entries],
        }


def _parse_es_clause(clause: str, stmt_type_only: bool) -> tuple[list[JsTsImportBinding], bool]:
    """Parse default, namespace, and named specifiers from an ES import/export clause."""
    cleaned = clause.strip()
    if not cleaned:
        return [], stmt_type_only
    # Guard against spanning across statements or non-import declarations.
    if ";" in cleaned or "=" in cleaned or "(" in cleaned:
        return [], stmt_type_only
    if re.search(r"\b(?:function|class|const|let|var|return|new|if|for|while)\b", cleaned):
        return [], stmt_type_only

    bindings: list[JsTsImportBinding] = []
    remainder = cleaned

    # Extract `{ ... }` named block if present.
    brace_m = re.search(r"\{([^}]*)\}", remainder)
    if brace_m:
        inside = brace_m.group(1)
        remainder = (remainder[: brace_m.start()] + remainder[brace_m.end() :]).strip().strip(",")
        for part in inside.split(","):
            tok = part.strip()
            if not tok:
                continue
            item_type_only = stmt_type_only
            if tok.startswith("type "):
                item_type_only = True
                tok = tok[5:].strip()
            segs = re.split(r"\s+as\s+", tok, maxsplit=1)
            imp_name = segs[0].strip()
            loc_name = segs[1].strip() if len(segs) == 2 else imp_name
            if _IDENT_RE.match(imp_name) and _IDENT_RE.match(loc_name):
                bindings.append(
                    JsTsImportBinding(
                        imported=imp_name,
                        local=loc_name,
                        type_only=item_type_only,
                    )
                )

    # Extract `* as ns` or bare `*`.
    ns_m = re.search(r"\*\s+as\s+([A-Za-z_$][A-Za-z0-9_$]*)", remainder)
    if ns_m:
        bindings.append(
            JsTsImportBinding(imported="*", local=ns_m.group(1), type_only=stmt_type_only)
        )
        remainder = remainder.replace(ns_m.group(0), "").strip().strip(",")
    elif remainder == "*":
        bindings.append(JsTsImportBinding(imported="*", local=None, type_only=stmt_type_only))
        remainder = ""

    # Remaining token is default import identifier (e.g. `React`).
    default_tok = remainder.strip().strip(",")
    if default_tok and _IDENT_RE.match(default_tok):
        bindings.append(
            JsTsImportBinding(imported="default", local=default_tok, type_only=stmt_type_only)
        )

    all_type_only = stmt_type_only or (bool(bindings) and all(b.type_only for b in bindings))
    return bindings[:MAX_JSTS_BINDINGS_PER_STMT], all_type_only


def _parse_cjs_lhs(lhs: str) -> list[JsTsImportBinding]:
    cleaned = lhs.strip()
    bindings: list[JsTsImportBinding] = []
    if cleaned.startswith("{") and cleaned.endswith("}"):
        for part in cleaned[1:-1].split(","):
            tok = part.strip()
            if not tok:
                continue
            segs = [s.strip() for s in tok.split(":", 1)]
            imp_name = segs[0]
            loc_name = segs[1].split("=", 1)[0].strip() if len(segs) == 2 else imp_name.split("=", 1)[0].strip()
            if _IDENT_RE.match(imp_name) and _IDENT_RE.match(loc_name):
                bindings.append(JsTsImportBinding(imported=imp_name, local=loc_name))
    elif _IDENT_RE.match(cleaned):
        bindings.append(JsTsImportBinding(imported="default", local=cleaned))
    return bindings[:MAX_JSTS_BINDINGS_PER_STMT]


def analyze_jsts_file(file: ScannedFile) -> JsTsFileImportReport:
    """Parse all JS/TS import/re-export/require/dynamic-import forms in one file safely."""
    if not file.is_readable or file.scan_status != "scanned" or not isinstance(file.content, str):
        return JsTsFileImportReport(parse_error=False, entries=())

    encoded_len = len(file.content.encode("utf-8", errors="replace"))
    if encoded_len > MAX_JSTS_FILE_BYTES:
        return JsTsFileImportReport(parse_error=True, entries=(), truncated=True)

    code_with_str, code_no_str, lex_ok = _strip_comments_and_blank_strings(file.content)
    # Count identifier tokens outside strings/comments for reference counting.
    token_counts: dict[str, int] = {}
    for tok in _WORD_RE.findall(code_no_str):
        token_counts[tok] = token_counts.get(tok, 0) + 1

    entries: list[JsTsImportEntry] = []
    seen_spans: list[tuple[int, int]] = []
    seen_keys: set[tuple[int, str, str, bool, bool]] = set()
    truncated = False

    def _overlaps(start: int, end: int) -> bool:
        return any(start < e and end > s for s, e in seen_spans)

    def _add_entry(
        pos: int,
        end: int,
        kind: str,
        raw_spec: str,
        *,
        is_type_only: bool = False,
        is_dynamic: bool = False,
        bindings: list[JsTsImportBinding] | None = None,
    ) -> None:
        nonlocal truncated
        if len(entries) >= MAX_JSTS_IMPORTS_PER_FILE:
            truncated = True
            return
        ln = code_with_str.count("\n", 0, pos) + 1
        spec = _scrub_specifier(raw_spec)
        key = (ln, kind, spec, is_type_only, is_dynamic)
        if key in seen_keys:
            return
        seen_keys.add(key)
        seen_spans.append((pos, end))

        final_bindings: list[JsTsImportBinding] = []
        for b in bindings or []:
            ref_count: int | None
            if b.local is None or b.imported == "*" and kind == "export_from":
                ref_count = None
            elif kind == "export_from":
                ref_count = None
            else:
                # Subtract the declaration identifier itself conservatively.
                ref_count = max(0, token_counts.get(b.local, 0) - 1)
            final_bindings.append(
                JsTsImportBinding(
                    imported=b.imported,
                    local=b.local,
                    type_only=b.type_only,
                    ref_count=ref_count,
                )
            )
        entries.append(
            JsTsImportEntry(
                line_number=ln,
                kind=kind,
                specifier=spec,
                is_type_only=is_type_only,
                is_dynamic=is_dynamic,
                bindings=tuple(final_bindings),
            )
        )

    # 1. ES import/export ... from 'spec'
    for m in _ES_FROM_RE.finditer(code_with_str):
        if code_no_str[m.start()] != code_with_str[m.start()]:
            continue
        clause = m.group(3)
        if re.search(r"\b(?:import|export)\b", clause):
            continue
        if ";" in clause:
            continue
        kw = m.group(1)
        stmt_type_only = bool(m.group(2))
        bindings, all_type_only = _parse_es_clause(clause, stmt_type_only)
        if not bindings and "*" not in clause and "{" not in clause:
            continue
        kind = "export_from" if kw == "export" else "import"
        _add_entry(
            m.start(),
            m.end(),
            kind,
            m.group(5),
            is_type_only=all_type_only,
            bindings=bindings,
        )

    # 2. ES side-effect imports: import 'spec'
    for m in _ES_SIDE_EFFECT_RE.finditer(code_with_str):
        if code_no_str[m.start()] != code_with_str[m.start()] or _overlaps(m.start(), m.end()):
            continue
        _add_entry(m.start(), m.end(), "side_effect", m.group(2))

    # 3. Assigned CommonJS require(): const x = require('spec')
    for m in _CJS_ASSIGN_RE.finditer(code_with_str):
        if code_no_str[m.start()] != code_with_str[m.start()] or _overlaps(m.start(), m.end()):
            continue
        bindings = _parse_cjs_lhs(m.group(1))
        _add_entry(m.start(), m.end(), "require", m.group(3), bindings=bindings)

    # 4. Bare CommonJS require('spec')
    for m in _CJS_BARE_RE.finditer(code_with_str):
        if code_no_str[m.start()] != code_with_str[m.start()] or _overlaps(m.start(), m.end()):
            continue
        _add_entry(m.start(), m.end(), "require", m.group(2))

    # 5. Dynamic import(...)
    for m in _DYNAMIC_IMPORT_RE.finditer(code_with_str):
        if code_no_str[m.start()] != code_with_str[m.start()] or _overlaps(m.start(), m.end()):
            continue
        arg = m.group(1).strip()
        lit_m = _STRING_LIT_RE.match(arg)
        if lit_m:
            _add_entry(m.start(), m.end(), "dynamic_import", lit_m.group(2), is_dynamic=True)
        else:
            _add_entry(m.start(), m.end(), "dynamic_import", "import(...)", is_dynamic=True)

    entries.sort(key=lambda e: (e.line_number, e.kind, e.specifier, e.is_type_only, e.is_dynamic))
    return JsTsFileImportReport(
        parse_error=not lex_ok,
        entries=tuple(entries),
        truncated=truncated,
    )


def extract_jsts_import_facts(file: ScannedFile) -> dict[str, Any]:
    """Return versioned, JSON-safe, file-local JS/TS import facts for Phase F caching."""
    return analyze_jsts_file(file).to_cache_dict()


class JavaScriptImportAnalyzer:
    """``LanguageImportAnalyzer`` plugin for JavaScript and TypeScript (npm ecosystem)."""

    ecosystem = "npm"
    detection_method = "jsts_import_analyzer"

    def __init__(self, *, config_index: JsTsConfigIndex | None = None) -> None:
        self._config_index = config_index

    def supports_file(self, scanned_file: ScannedFile) -> bool:
        return scanned_file.extension.lower() in JS_TS_SOURCE_EXT_SET

    def discover_internal_roots(self, scanned_files: list[ScannedFile]) -> frozenset[str]:
        cfg = (
            self._config_index
            if self._config_index is not None
            else build_jsts_config_index(scanned_files)
        )
        roots: set[str] = set(cfg.workspace_packages.keys())
        for ts_cfg in cfg.tsconfigs.values():
            for pat in ts_cfg.paths:
                prefix = pat.split("*", 1)[0].rstrip("/")
                if prefix:
                    roots.add(prefix)
        return frozenset(roots)

    def analyze_file(
        self,
        scanned_file: ScannedFile,
        internal_roots: frozenset[str],
    ) -> tuple[list[SourceImport], list[UsageAnalysisWarning], bool]:
        if not scanned_file.is_readable or scanned_file.scan_status != "scanned":
            return [], [], True

        report = analyze_jsts_file(scanned_file)
        warnings: list[UsageAnalysisWarning] = []
        if report.parse_error:
            warnings.append(
                UsageAnalysisWarning(
                    file_path=scanned_file.relative_path,
                    line_number=None,
                    code="syntax_error",
                    message="Unable to complete lexical JS/TS import scan cleanly.",
                )
            )
        if report.truncated:
            warnings.append(
                UsageAnalysisWarning(
                    file_path=scanned_file.relative_path,
                    line_number=None,
                    code="truncated_imports",
                    message="JS/TS import extraction reached per-file limit.",
                )
            )

        out: list[SourceImport] = []
        for entry in report.entries:
            spec = entry.specifier
            if spec == "[REDACTED]" or (entry.is_dynamic and spec == "import(...)"):
                origin = ImportOrigin.UNKNOWN
                top = ""
            elif is_node_builtin(spec):
                origin = ImportOrigin.STDLIB
                top = spec
            elif spec.startswith(("./", "../")):
                origin = ImportOrigin.RELATIVE
                top = ""
            elif spec.startswith(("@/", "~/")) or spec.startswith("#"):
                origin = ImportOrigin.INTERNAL
                top = spec.split("/", 1)[0]
            else:
                pkg_root = npm_package_root(spec)
                if pkg_root in internal_roots or any(
                    spec.startswith(f"{r}/") or spec == r for r in internal_roots if r
                ):
                    origin = ImportOrigin.INTERNAL
                    top = pkg_root
                else:
                    origin = ImportOrigin.THIRD_PARTY
                    top = pkg_root

            if entry.bindings:
                for b in entry.bindings:
                    out.append(
                        SourceImport(
                            file_path=scanned_file.relative_path,
                            line_number=entry.line_number,
                            statement_type=entry.kind,
                            imported_module=spec,
                            top_level_module=top,
                            imported_symbol=b.imported,
                            bound_name=b.local,
                            alias=b.local if b.imported and b.local and b.imported != b.local else None,
                            reference_count=b.ref_count,
                            origin=origin,
                            level=0,
                            detection_method=self.detection_method,
                            confidence=0.75 if entry.is_dynamic else 0.9,
                        )
                    )
            else:
                out.append(
                    SourceImport(
                        file_path=scanned_file.relative_path,
                        line_number=entry.line_number,
                        statement_type=entry.kind,
                        imported_module=spec,
                        top_level_module=top,
                        imported_symbol=None,
                        bound_name=None,
                        alias=None,
                        reference_count=None,
                        origin=origin,
                        level=0,
                        detection_method=self.detection_method,
                        confidence=0.75 if entry.is_dynamic else 0.85,
                    )
                )

        return out, warnings, not report.parse_error

    def resolve_candidate_modules(
        self,
        normalized_name: str,
        *,
        package_module_map: Mapping[str, tuple[str, ...]] | None = None,
    ) -> tuple[tuple[str, ...], str, bool]:
        if package_module_map and normalized_name in package_module_map:
            cleaned = tuple(m.strip() for m in package_module_map[normalized_name] if m.strip())
            if cleaned:
                return cleaned, "caller_override", False
            return (), "mapping_unknown", True
        if normalized_name in _KNOWN_NPM_MAPPINGS:
            return _KNOWN_NPM_MAPPINGS[normalized_name], "known_mapping", False
        if normalized_name:
            # In npm, package name matches bare import specifier directly (e.g. react, @scope/pkg).
            return (normalized_name,), "npm_exact_name", False
        return (), "mapping_unknown", True

    def import_matches_module(self, imp: SourceImport, candidate_module: str) -> bool:
        mod = imp.imported_module.strip()
        cand = candidate_module.strip()
        if not mod or not cand:
            return False
        return mod == cand or mod.startswith(f"{cand}/")


@dataclass(frozen=True)
class JsTsResolutionContext:
    """Reusable convenience wrapper combining JS/TS file set and config index."""

    file_set: frozenset[str]
    config_index: JsTsConfigIndex
    extra: dict[str, Any] = field(default_factory=dict)

    def resolve(self, source_file: str, specifier: str) -> Any:
        return resolve_jsts_import(source_file, specifier, self.file_set, self.config_index)
