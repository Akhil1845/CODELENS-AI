"""Safe static JS/TS project configuration and import-target resolver (Phase G).

Inspects ``tsconfig.json``, ``jsconfig.json``, and ``package.json`` strictly
with ``json.loads`` (plus comment/trailing-comma stripping for JSONC).
Never executes package scripts, npm/node binaries, or repository code, and
never resolves paths outside the repository root.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from intelligence.repository.scanner import ScannedFile

JS_TS_EXTENSIONS: tuple[str, ...] = (
    ".ts",
    ".tsx",
    ".d.ts",
    ".js",
    ".jsx",
    ".mts",
    ".cts",
    ".mjs",
    ".cjs",
)
JS_TS_SOURCE_EXT_SET: frozenset[str] = frozenset(
    {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"}
)
NODE_BUILTINS: frozenset[str] = frozenset(
    {
        "assert",
        "async_hooks",
        "buffer",
        "child_process",
        "cluster",
        "console",
        "constants",
        "crypto",
        "dgram",
        "diagnostics_channel",
        "dns",
        "domain",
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
        "punycode",
        "querystring",
        "readline",
        "repl",
        "stream",
        "string_decoder",
        "sys",
        "test",
        "timers",
        "tls",
        "tty",
        "url",
        "util",
        "v8",
        "vm",
        "wasi",
        "worker_threads",
        "zlib",
    }
)
_MAX_CONFIG_BYTES = 256 * 1024
_MAX_EXTENDS_DEPTH = 5
_TS_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")


def _norm_rel(path: str) -> str:
    cleaned = path.replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.lstrip("/")


def _dir_of(rel_path: str) -> str:
    norm = _norm_rel(rel_path)
    return norm.rsplit("/", 1)[0] if "/" in norm else ""


def _resolve_posix(base_dir: str, rel_spec: str) -> str | None:
    """Resolve ``rel_spec`` against ``base_dir`` inside repository root; None on escape."""
    if "\x00" in rel_spec:
        return None
    parts = [p for p in base_dir.split("/") if p]
    for seg in rel_spec.replace("\\", "/").split("/"):
        if not seg or seg == ".":
            continue
        if seg == "..":
            if not parts:
                return None
            parts.pop()
        else:
            parts.append(seg)
    return "/".join(parts)


def _strip_jsonc(raw: str) -> str:
    """Strip ``//`` and ``/* */`` comments and trailing commas outside JSON strings."""
    out: list[str] = []
    i = 0
    n = len(raw)
    in_str = False
    while i < n:
        ch = raw[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(raw[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and raw[i + 1] == "/":
            i += 2
            while i < n and raw[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and raw[i + 1] == "*":
            end = raw.find("*/", i + 2)
            if end == -1:
                break
            out.extend("\n" for c in raw[i + 2 : end] if c == "\n")
            i = end + 2
            continue
        out.append(ch)
        i += 1
    return _TS_TRAILING_COMMA_RE.sub(r"\1", "".join(out))


def _load_jsonc_object(content: str) -> dict[str, Any] | None:
    if len(content.encode("utf-8", errors="replace")) > _MAX_CONFIG_BYTES:
        return None
    try:
        parsed = json.loads(_strip_jsonc(content))
    except (json.JSONDecodeError, ValueError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _pick_export_target(val: Any) -> list[str]:
    """Extract candidate target paths safely from a package.json ``exports``/``imports`` node."""
    targets: list[str] = []
    if isinstance(val, str):
        if val.startswith("./") and len(val) <= 200:
            targets.append(val)
        return targets
    if isinstance(val, list):
        for item in val[:8]:
            targets.extend(_pick_export_target(item))
        return targets
    if isinstance(val, dict):
        # Prefer ESM/TS/default resolution order deterministically.
        for key in ("import", "types", "module", "require", "default", "node", "browser"):
            if key in val:
                targets.extend(_pick_export_target(val[key]))
        return targets
    return targets


@dataclass(frozen=True)
class TsConfigPaths:
    """Merged ``baseUrl`` and ``paths`` mappings for one tsconfig/jsconfig directory."""

    config_dir: str
    base_url: str | None = None
    paths: dict[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class PackageConfigInfo:
    """Safe, script-free metadata parsed from one ``package.json``."""

    package_dir: str
    name: str | None = None
    main: str | None = None
    module: str | None = None
    types: str | None = None
    exports_map: dict[str, tuple[str, ...]] = field(default_factory=dict)
    imports_map: dict[str, tuple[str, ...]] = field(default_factory=dict)
    workspaces: tuple[str, ...] = ()


@dataclass(frozen=True)
class JsTsConfigIndex:
    """Repository-wide immutable index of JS/TS configs and workspace packages."""

    tsconfigs: dict[str, TsConfigPaths] = field(default_factory=dict)
    packages: dict[str, PackageConfigInfo] = field(default_factory=dict)
    workspace_packages: dict[str, str] = field(default_factory=dict)  # pkg_name -> pkg_dir
    config_errors: tuple[str, ...] = ()


@dataclass(frozen=True)
class ResolvedJsTsTarget:
    """Outcome of resolving one JS/TS import specifier against repository state."""

    category: str  # internal | external | stdlib | unresolved
    target_file: str | None = None
    package_name: str | None = None
    reason: str | None = None


def npm_package_root(spec: str) -> str:
    """Extract normalized package root from bare npm specifier (handles ``@scope/pkg``)."""
    cleaned = spec.strip()
    if cleaned.startswith("@") and "/" in cleaned:
        return "/".join(cleaned.split("/")[:2])
    return cleaned.split("/", 1)[0]


def is_node_builtin(spec: str) -> bool:
    """Return True for ``node:*`` or standard Node.js built-in module specifiers."""
    if spec.startswith("node:"):
        return True
    root = spec.split("/", 1)[0]
    return root in NODE_BUILTINS


def _resolve_tsconfig_entry(
    rel_path: str,
    raw_map: dict[str, dict[str, Any]],
    depth: int = 0,
    seen: frozenset[str] = frozenset(),
) -> TsConfigPaths:
    cfg_dir = _dir_of(rel_path)
    if depth > _MAX_EXTENDS_DEPTH or rel_path in seen:
        return TsConfigPaths(config_dir=cfg_dir)
    data = raw_map.get(rel_path, {})
    merged_base: str | None = None
    merged_paths: dict[str, tuple[str, ...]] = {}

    extends_val = data.get("extends")
    extends_list: list[str] = (
        [extends_val]
        if isinstance(extends_val, str)
        else ([e for e in extends_val[:4] if isinstance(e, str)] if isinstance(extends_val, list) else [])
    )
    for ext_ref in extends_list:
        if not ext_ref.startswith(("./", "../")):
            continue
        resolved = _resolve_posix(cfg_dir, ext_ref)
        if resolved is None:
            continue
        for cand in (resolved, f"{resolved}.json", f"{resolved}/tsconfig.json"):
            if cand in raw_map:
                parent = _resolve_tsconfig_entry(cand, raw_map, depth + 1, seen | {rel_path})
                if parent.base_url is not None:
                    merged_base = parent.base_url
                merged_paths.update(parent.paths)
                break

    comp = data.get("compilerOptions")
    if isinstance(comp, dict):
        raw_base = comp.get("baseUrl")
        if isinstance(raw_base, str) and raw_base.strip():
            resolved_base = _resolve_posix(cfg_dir, raw_base.strip())
            if resolved_base is not None:
                merged_base = resolved_base
        raw_paths = comp.get("paths")
        if isinstance(raw_paths, dict):
            base_for_paths = merged_base if merged_base is not None else cfg_dir
            for pat, targets in raw_paths.items():
                if not isinstance(pat, str) or not isinstance(targets, list):
                    continue
                resolved_targets: list[str] = []
                for t in targets[:8]:
                    if not isinstance(t, str) or not t.strip():
                        continue
                    t_clean = t.strip()
                    if t_clean.startswith("/"):
                        continue
                    if "*" in t_clean:
                        # Keep wildcard pattern relative to base_for_paths when safe.
                        prefix, suffix = t_clean.split("*", 1)
                        res_prefix = _resolve_posix(base_for_paths, prefix) if prefix else base_for_paths
                        if res_prefix is not None:
                            joined = f"{res_prefix}/*{suffix}" if res_prefix else f"*{suffix}"
                            resolved_targets.append(joined)
                    else:
                        res_t = _resolve_posix(base_for_paths, t_clean)
                        if res_t is not None:
                            resolved_targets.append(res_t)
                if resolved_targets:
                    merged_paths[pat] = tuple(resolved_targets)

    return TsConfigPaths(config_dir=cfg_dir, base_url=merged_base, paths=merged_paths)


def build_jsts_config_index(files: Sequence[ScannedFile]) -> JsTsConfigIndex:
    """Parse all ``tsconfig*.json``, ``jsconfig*.json``, and ``package.json`` files safely."""
    raw_tsconfigs: dict[str, dict[str, Any]] = {}
    packages: dict[str, PackageConfigInfo] = {}
    errors: list[str] = []

    for f in sorted(files, key=lambda item: _norm_rel(item.relative_path)):
        if not f.is_readable or f.scan_status != "scanned" or not isinstance(f.content, str):
            continue
        norm = _norm_rel(f.relative_path)
        fname = norm.rsplit("/", 1)[-1].lower()
        is_ts_cfg = (
            fname in {"tsconfig.json", "jsconfig.json"}
            or (fname.startswith("tsconfig.") and fname.endswith(".json"))
        )
        if is_ts_cfg:
            parsed = _load_jsonc_object(f.content)
            if parsed is None:
                errors.append(norm)
            else:
                raw_tsconfigs[norm] = parsed
            continue

        if fname == "package.json":
            parsed_pkg = _load_jsonc_object(f.content)
            if parsed_pkg is None:
                errors.append(norm)
                continue
            pkg_dir = _dir_of(norm)
            pkg_name = (
                parsed_pkg["name"].strip()
                if isinstance(parsed_pkg.get("name"), str) and parsed_pkg["name"].strip()
                else None
            )
            exports_map: dict[str, tuple[str, ...]] = {}
            raw_exports = parsed_pkg.get("exports")
            if isinstance(raw_exports, str):
                picked = _pick_export_target(raw_exports)
                if picked:
                    exports_map["."] = tuple(picked)
            elif isinstance(raw_exports, dict):
                if any(isinstance(k, str) and k.startswith(".") for k in raw_exports):
                    for k, v in raw_exports.items():
                        if isinstance(k, str) and k.startswith("."):
                            picked = _pick_export_target(v)
                            if picked:
                                exports_map[k] = tuple(picked)
                else:
                    picked = _pick_export_target(raw_exports)
                    if picked:
                        exports_map["."] = tuple(picked)

            imports_map: dict[str, tuple[str, ...]] = {}
            raw_imports = parsed_pkg.get("imports")
            if isinstance(raw_imports, dict):
                for k, v in raw_imports.items():
                    if isinstance(k, str) and k.startswith("#"):
                        picked = _pick_export_target(v)
                        if picked:
                            imports_map[k] = tuple(picked)

            ws_raw = parsed_pkg.get("workspaces")
            ws_list: list[str] = []
            if isinstance(ws_raw, list):
                ws_list = [str(w).strip() for w in ws_raw[:30] if isinstance(w, str) and w.strip()]
            elif isinstance(ws_raw, dict) and isinstance(ws_raw.get("packages"), list):
                ws_list = [
                    str(w).strip() for w in ws_raw["packages"][:30] if isinstance(w, str) and w.strip()
                ]

            packages[pkg_dir] = PackageConfigInfo(
                package_dir=pkg_dir,
                name=pkg_name,
                main=parsed_pkg["main"].strip() if isinstance(parsed_pkg.get("main"), str) else None,
                module=parsed_pkg["module"].strip() if isinstance(parsed_pkg.get("module"), str) else None,
                types=(
                    parsed_pkg["types"].strip()
                    if isinstance(parsed_pkg.get("types"), str)
                    else (
                        parsed_pkg["typings"].strip()
                        if isinstance(parsed_pkg.get("typings"), str)
                        else None
                    )
                ),
                exports_map=exports_map,
                imports_map=imports_map,
                workspaces=tuple(ws_list),
            )

    # Prefer tsconfig.json / jsconfig.json per directory over secondary tsconfig.*.json files.
    tsconfigs: dict[str, TsConfigPaths] = {}
    for rel_path in sorted(raw_tsconfigs.keys()):
        fname = rel_path.rsplit("/", 1)[-1].lower()
        cfg_dir = _dir_of(rel_path)
        if cfg_dir in tsconfigs and fname not in {"tsconfig.json", "jsconfig.json"}:
            continue
        tsconfigs[cfg_dir] = _resolve_tsconfig_entry(rel_path, raw_tsconfigs)

    workspace_packages: dict[str, str] = {}
    for pkg_dir, info in sorted(packages.items()):
        if info.name and (pkg_dir != "" or len(packages) == 1):
            workspace_packages.setdefault(info.name, pkg_dir)

    return JsTsConfigIndex(
        tsconfigs=tsconfigs,
        packages=packages,
        workspace_packages=workspace_packages,
        config_errors=tuple(sorted(set(errors))[:20]),
    )


def _match_file_candidate(path_no_escape: str, file_set: frozenset[str]) -> str | None:
    """Match an exact repo-relative path, TS ESM rewrite, extension, or index file."""
    candidates: list[str] = [path_no_escape]
    if path_no_escape.endswith((".js", ".jsx", ".mjs", ".cjs")):
        stem = path_no_escape.rsplit(".", 1)[0]
        for ts_ext in (".ts", ".tsx", ".d.ts", ".mts", ".cts"):
            candidates.append(f"{stem}{ts_ext}")
    for ext in JS_TS_EXTENSIONS:
        candidates.append(f"{path_no_escape}{ext}")
    for ext in JS_TS_EXTENSIONS:
        candidates.append(f"{path_no_escape}/index{ext}")
    for cand in candidates:
        if cand in file_set:
            return cand
    return None


def _nearest_dir_entry(start_dir: str, mapping: dict[str, Any]) -> Any | None:
    cur = start_dir
    while True:
        if cur in mapping:
            return mapping[cur]
        if not cur:
            return None
        cur = cur.rsplit("/", 1)[0] if "/" in cur else ""


def _match_wildcard_map(
    spec: str,
    patterns: dict[str, tuple[str, ...]],
) -> list[str]:
    if spec in patterns:
        return list(patterns[spec])
    best_targets: list[str] = []
    best_prefix_len = -1
    for pat, targets in sorted(patterns.items()):
        if pat.count("*") != 1:
            continue
        prefix, suffix = pat.split("*", 1)
        if spec.startswith(prefix) and spec.endswith(suffix) and len(spec) >= len(prefix) + len(suffix):
            if len(prefix) > best_prefix_len:
                best_prefix_len = len(prefix)
                mid = spec[len(prefix) : len(spec) - len(suffix) if suffix else len(spec)]
                best_targets = [t.replace("*", mid, 1) if "*" in t else t for t in targets]
    return best_targets


def _resolve_package_entry(
    pkg_info: PackageConfigInfo,
    subpath: str,
    file_set: frozenset[str],
) -> str | None:
    pkg_dir = pkg_info.package_dir
    export_key = "." if not subpath else f"./{subpath}"
    for target in _match_wildcard_map(export_key, pkg_info.exports_map):
        resolved = _resolve_posix(pkg_dir, target)
        if resolved is not None:
            hit = _match_file_candidate(resolved, file_set)
            if hit is not None:
                return hit
    if not subpath:
        for entry in (pkg_info.module, pkg_info.main, pkg_info.types, "src/index", "index"):
            if not entry:
                continue
            resolved = _resolve_posix(pkg_dir, entry)
            if resolved is not None:
                hit = _match_file_candidate(resolved, file_set)
                if hit is not None:
                    return hit
    elif pkg_dir:
        resolved = _resolve_posix(pkg_dir, subpath)
        if resolved is not None:
            return _match_file_candidate(resolved, file_set)
    return None


def resolve_jsts_import(
    source_file: str,
    specifier: str,
    file_set: frozenset[str],
    config_index: JsTsConfigIndex | None = None,
) -> ResolvedJsTsTarget:
    """Resolve one JS/TS import specifier conservatively without guessing targets."""
    spec = specifier.strip()
    if not spec:
        return ResolvedJsTsTarget(category="unresolved", reason="empty_specifier")
    if is_node_builtin(spec):
        return ResolvedJsTsTarget(category="stdlib", package_name=spec)

    base_dir = _dir_of(_norm_rel(source_file))

    # 1. Relative imports (./, ../)
    if spec.startswith(("./", "../")):
        joined = _resolve_posix(base_dir, spec)
        if joined is None:
            return ResolvedJsTsTarget(category="unresolved", reason="relative_escape")
        hit = _match_file_candidate(joined, file_set)
        if hit is not None:
            return ResolvedJsTsTarget(category="internal", target_file=hit)
        return ResolvedJsTsTarget(category="unresolved", reason="missing_internal_target")

    # 2. Root-relative repository imports (must match an actual file in repo; never OS root)
    if spec.startswith("/"):
        trimmed = spec.lstrip("/")
        if ".." in trimmed.split("/"):
            return ResolvedJsTsTarget(category="unresolved", reason="relative_escape")
        hit = _match_file_candidate(trimmed, file_set)
        if hit is not None:
            return ResolvedJsTsTarget(category="internal", target_file=hit)
        return ResolvedJsTsTarget(category="unresolved", reason="missing_internal_target")

    cfg = config_index if config_index is not None else JsTsConfigIndex()

    # 3. Node.js package.json subpath imports (#...)
    if spec.startswith("#"):
        pkg_info = _nearest_dir_entry(base_dir, cfg.packages)
        if isinstance(pkg_info, PackageConfigInfo) and pkg_info.imports_map:
            for target in _match_wildcard_map(spec, pkg_info.imports_map):
                resolved = _resolve_posix(pkg_info.package_dir, target)
                if resolved is not None:
                    hit = _match_file_candidate(resolved, file_set)
                    if hit is not None:
                        return ResolvedJsTsTarget(category="internal", target_file=hit)
        return ResolvedJsTsTarget(category="unresolved", reason="unresolved_subpath_import")

    # 4. tsconfig.json / jsconfig.json paths & baseUrl
    ts_cfg = _nearest_dir_entry(base_dir, cfg.tsconfigs)
    if isinstance(ts_cfg, TsConfigPaths):
        matched_paths = _match_wildcard_map(spec, ts_cfg.paths)
        if matched_paths:
            for cand in matched_paths:
                # `cand` is already normalized relative to repo root.
                hit = _match_file_candidate(cand, file_set)
                if hit is not None:
                    return ResolvedJsTsTarget(category="internal", target_file=hit)
            return ResolvedJsTsTarget(category="unresolved", reason="missing_internal_target")
        if ts_cfg.base_url is not None:
            joined_base = _resolve_posix(ts_cfg.base_url, spec)
            if joined_base is not None:
                hit = _match_file_candidate(joined_base, file_set)
                if hit is not None:
                    return ResolvedJsTsTarget(category="internal", target_file=hit)

    # 5. Unmapped alias prefixes (@/ or ~/) must stay unresolved rather than treated as npm deps.
    if spec.startswith(("@/", "~/")):
        return ResolvedJsTsTarget(category="unresolved", reason="unmapped_path_alias")

    # 6. Internal workspace package resolution via package.json exports/main/module/types.
    pkg_root = npm_package_root(spec)
    if pkg_root in cfg.workspace_packages:
        ws_dir = cfg.workspace_packages[pkg_root]
        ws_info = cfg.packages.get(ws_dir)
        subpath = spec[len(pkg_root) :].lstrip("/")
        if ws_info is not None:
            hit = _resolve_package_entry(ws_info, subpath, file_set)
            if hit is not None:
                return ResolvedJsTsTarget(category="internal", target_file=hit)
        return ResolvedJsTsTarget(category="unresolved", reason="missing_internal_target")

    # 7. External npm package
    return ResolvedJsTsTarget(category="external", package_name=pkg_root)
