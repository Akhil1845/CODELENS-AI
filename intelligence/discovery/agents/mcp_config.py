"""Safe static parser for project-local MCP JSON configuration files.

Supports only repository-local files already collected by the repository
scanner (never reads arbitrary filesystem paths or user-wide configs):
    - ``.mcp.json``
    - ``.cursor/mcp.json``
    - ``.vscode/mcp.json``
    - ``mcp.json`` (only when containing ``mcpServers`` or ``servers`` object)
    - ``mcp_config.json``
    - ``claude_desktop_config.json``

Secret-protection guarantees:
    - Never stores environment variable values, HTTP header values, raw URLs,
      query strings, URL userinfo, or raw command argument arrays.
    - Records safe metadata only (server name if non-secret, transport type,
      safe command executable basename, argument count, sanitized URL scheme/host,
      environment variable key names, header key names).
    - Always emits ``EvidenceStatus.CONFIGURATION_CONFIRMED`` with ``snippet=None``.
    - Never claims a configured server was started, connected, or runtime verified.
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlsplit

from intelligence.discovery.agents.mcp_types import (
    MAX_MCP_CONFIGURED_SERVERS,
    MAX_MCP_SET_ITEMS,
    MCPData,
    normalize_mcp_transport,
)
from intelligence.discovery.agents.scope import _SECRET_LIKE_LITERAL_RE
from intelligence.evidence.collector import make_line_evidence, sanitize_snippet
from intelligence.repository.scanner import ScannedFile
from shared.enums import EvidenceStatus

_DEDICATED_MCP_CONFIG_FILENAMES: frozenset[str] = frozenset(
    {
        ".mcp.json",
        "mcp_config.json",
        "claude_desktop_config.json",
    }
)
_DIR_SCOPED_MCP_CONFIG_SUFFIXES: tuple[str, ...] = (
    "/.cursor/mcp.json",
    "/.vscode/mcp.json",
)
_SAFE_EXEC_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")
_SAFE_KEY_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]{0,79}$")
_URL_FIELDS: tuple[str, ...] = ("url", "serverUrl", "httpUrl", "sseUrl")


def is_mcp_config_path(relative_path: str) -> bool:
    """Return True if ``relative_path`` matches a known project-local MCP config layout."""
    norm = relative_path.replace("\\", "/").lower()
    if norm.startswith("./"):
        norm = norm[2:]
    filename = norm.rsplit("/", 1)[-1]
    if filename in _DEDICATED_MCP_CONFIG_FILENAMES or filename == "mcp.json":
        return True
    wrapped = f"/{norm}"
    return any(wrapped.endswith(suffix) for suffix in _DIR_SCOPED_MCP_CONFIG_SUFFIXES)


def _is_dedicated_config_path(relative_path: str) -> bool:
    norm = relative_path.replace("\\", "/").lower()
    if norm.startswith("./"):
        norm = norm[2:]
    filename = norm.rsplit("/", 1)[-1]
    if filename in _DEDICATED_MCP_CONFIG_FILENAMES:
        return True
    wrapped = f"/{norm}"
    return any(wrapped.endswith(suffix) for suffix in _DIR_SCOPED_MCP_CONFIG_SUFFIXES)


def _safe_identifier(value: str, *, max_length: int = 80) -> str:
    cleaned = value.strip()
    if not cleaned:
        return "[unnamed]"
    if _SECRET_LIKE_LITERAL_RE.search(cleaned):
        return "[REDACTED_NAME]"
    sanitized = sanitize_snippet(cleaned, max_length=max_length)
    if not sanitized or "REDACTED" in sanitized:
        return "[REDACTED_NAME]"
    return sanitized


def _safe_exec_basename(command: Any) -> str | None:
    if not isinstance(command, str):
        return None
    stripped = command.strip()
    if not stripped or _SECRET_LIKE_LITERAL_RE.search(stripped):
        return None
    base = stripped.replace("\\", "/").rsplit("/", 1)[-1]
    if not _SAFE_EXEC_RE.fullmatch(base):
        return None
    return base


def _safe_url_origin(raw_url: str) -> tuple[str | None, str | None]:
    """Extract only ``(scheme, host)`` without userinfo, path, query, or fragment."""
    try:
        parts = urlsplit(raw_url.strip())
    except ValueError:
        return None, None
    scheme = parts.scheme.lower() if parts.scheme in {"http", "https", "ws", "wss"} else None
    host = parts.hostname.lower() if parts.hostname else None
    if host and (_SECRET_LIKE_LITERAL_RE.search(host) or len(host) > 120):
        host = "[REDACTED_HOST]"
    return scheme, host


def _extract_safe_key_names(mapping: Any) -> list[str]:
    if not isinstance(mapping, dict):
        return []
    keys: list[str] = []
    for raw_key in sorted(mapping):
        if not isinstance(raw_key, str):
            continue
        k = raw_key.strip()
        if not k or "=" in k or _SECRET_LIKE_LITERAL_RE.search(k):
            continue
        if _SAFE_KEY_NAME_RE.fullmatch(k):
            if len(keys) < MAX_MCP_SET_ITEMS:
                keys.append(k)
    return keys


def _find_json_key_line(content: str, server_name: str, section_key: str) -> int | None:
    """Best-effort 1-indexed line number for ``server_name`` inside ``section_key``."""
    section_pat = re.compile(rf'"{re.escape(section_key)}"\s*:')
    sec_match = section_pat.search(content)
    if sec_match is None:
        return None
    key_pat = re.compile(rf'"{re.escape(server_name)}"\s*:')
    key_match = key_pat.search(content, sec_match.end())
    if key_match is None:
        return None
    return content.count("\n", 0, key_match.start()) + 1


def _infer_config_transport(entry: dict[str, Any]) -> str | None:
    for field_name in ("type", "transport"):
        raw = entry.get(field_name)
        if isinstance(raw, str):
            norm = normalize_mcp_transport(raw)
            if norm is not None:
                return norm
    if isinstance(entry.get("command"), str) and entry["command"].strip():
        return "stdio"
    for url_field in _URL_FIELDS:
        raw_url = entry.get(url_field)
        if isinstance(raw_url, str) and raw_url.strip():
            if url_field == "sseUrl":
                return "sse"
            try:
                path_lower = urlsplit(raw_url.strip()).path.lower()
            except ValueError:
                path_lower = ""
            if path_lower.endswith("/sse") or "/sse/" in path_lower:
                return "sse"
            return "http"
    return None


def _parse_server_entry(
    file: ScannedFile,
    content: str,
    section_key: str,
    raw_name: str,
    entry: Any,
) -> tuple[dict[str, Any], int | None, str | None] | None:
    if not isinstance(entry, dict):
        return None
    safe_name = _safe_identifier(raw_name)
    line_no = _find_json_key_line(content, raw_name, section_key)
    transport = _infer_config_transport(entry)
    has_command = isinstance(entry.get("command"), str) and bool(entry["command"].strip())
    exec_name = _safe_exec_basename(entry.get("command"))
    args_val = entry.get("args")
    arg_count = len(args_val) if isinstance(args_val, list) else 0

    raw_url: str | None = None
    for url_field in _URL_FIELDS:
        candidate = entry.get(url_field)
        if isinstance(candidate, str) and candidate.strip():
            raw_url = candidate
            break
    url_scheme: str | None = None
    url_host: str | None = None
    if raw_url is not None:
        url_scheme, url_host = _safe_url_origin(raw_url)

    env_keys = _extract_safe_key_names(entry.get("env"))
    header_keys = _extract_safe_key_names(entry.get("headers"))
    env_file_ref_present = bool(entry.get("envFile"))
    disabled: bool | None = None
    if isinstance(entry.get("disabled"), bool):
        disabled = entry["disabled"]
    elif isinstance(entry.get("enabled"), bool):
        disabled = not entry["enabled"]

    record: dict[str, Any] = {
        "name": safe_name,
        "config_file": file.relative_path,
        "config_format": section_key,
        "line_start": line_no,
        "transport": transport,
        "has_command": has_command,
        "command_executable": exec_name,
        "arg_count": arg_count,
        "has_url": raw_url is not None,
        "url_scheme": url_scheme,
        "url_host": url_host,
        "env_keys": env_keys,
        "header_keys": header_keys,
        "env_file_ref_present": env_file_ref_present,
        "disabled": disabled,
    }
    return record, line_no, transport


def parse_mcp_config_file(
    file: ScannedFile,
    *,
    mcp: MCPData,
    add_config: Any,
) -> bool:
    """Safely parse one scanned project-local MCP JSON config file.

    Returns ``True`` if handled without parse errors (or not an MCP config file),
    ``False`` if a recognized MCP config file contained malformed JSON or invalid
    structure. Never copies raw JSON or exception messages into warnings/evidence.
    """
    if not file.is_readable or file.scan_status != "scanned":
        return True
    if not is_mcp_config_path(file.relative_path):
        return True
    dedicated = _is_dedicated_config_path(file.relative_path)

    if not isinstance(file.content, str):
        if dedicated:
            mcp.config_parse_errors += 1
            if len(mcp.config_error_files) < 20:
                mcp.config_error_files.append(file.relative_path)
            return False
        return True

    try:
        parsed = json.loads(file.content)
    except (json.JSONDecodeError, ValueError, TypeError):
        if dedicated:
            mcp.config_parse_errors += 1
            if len(mcp.config_error_files) < 20:
                mcp.config_error_files.append(file.relative_path)
            return False
        return True

    if not isinstance(parsed, dict):
        if dedicated:
            mcp.config_parse_errors += 1
            if len(mcp.config_error_files) < 20:
                mcp.config_error_files.append(file.relative_path)
            return False
        return True

    found_section = False
    valid_section = False
    for section_key in ("mcpServers", "servers"):
        if section_key not in parsed:
            continue
        found_section = True
        section_val = parsed[section_key]
        if not isinstance(section_val, dict):
            mcp.config_parse_errors += 1
            if len(mcp.config_error_files) < 20:
                mcp.config_error_files.append(file.relative_path)
            return False
        valid_section = True
        mcp.add_config_file(file.relative_path)
        mcp.detection_methods.add("mcp_config")

        for raw_name in sorted(section_val):
            if not isinstance(raw_name, str):
                continue
            parsed_entry = _parse_server_entry(
                file, file.content, section_key, raw_name, section_val[raw_name]
            )
            if parsed_entry is None:
                continue
            record, line_no, transport = parsed_entry
            dedup_key = (file.relative_path, section_key, record["name"])
            if dedup_key in mcp.configured_server_keys:
                continue
            mcp.configured_server_keys.add(dedup_key)
            if transport:
                mcp.add_transport(transport)
            if len(mcp.configured_servers) < MAX_MCP_CONFIGURED_SERVERS:
                mcp.configured_servers.append(record)
            else:
                mcp.configured_servers_truncated = True

            add_config(
                make_line_evidence(
                    file,
                    line_number=line_no,
                    snippet=None,
                    collector="agent_detector",
                    status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                    confidence=0.92,
                    details={
                        "framework": "mcp",
                        "detection_method": "mcp_config",
                        "evidence_kind": "mcp_config_server",
                        "role": "configuration",
                        "config_format": section_key,
                        "server_name": record["name"],
                        "transport": transport,
                        "has_command": record["has_command"],
                        "command_executable": record["command_executable"],
                        "arg_count": record["arg_count"],
                        "has_url": record["has_url"],
                        "url_scheme": record["url_scheme"],
                        "url_host": record["url_host"],
                        "env_keys": record["env_keys"],
                        "header_keys": record["header_keys"],
                        "env_file_ref_present": record["env_file_ref_present"],
                        "disabled": record["disabled"],
                        "runtime_verified": False,
                    },
                ),
                f"mcp_config:{section_key}:{record['name']}",
            )

    if dedicated and not found_section:
        # Dedicated filename exists with valid JSON object but no mcpServers/servers section.
        mcp.config_parse_errors += 1
        if len(mcp.config_error_files) < 20:
            mcp.config_error_files.append(file.relative_path)
        return False

    return True if (valid_section or not dedicated) else False
