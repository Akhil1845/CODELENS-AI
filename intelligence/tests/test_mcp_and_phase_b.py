"""Comprehensive tests for MCP discovery, Phase B fixes, dependency mappings,
incomplete-analysis UNKNOWN reporting, privacy, and 6-framework integration.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from intelligence.discovery.agents import detect_agents, detect_agents_with_diagnostics
from intelligence.discovery.dependencies.usage_analyzer import (
    KNOWN_NPM_MCP_MODULES,
    KNOWN_PACKAGE_TO_MODULES,
    UsageStatus,
    analyze_dependency_usage,
)
from intelligence.repository.scanner import ScannedFile, scan_repository
from intelligence.scanners.manifest_parser import DeclaredDependency
from intelligence.service import IntelligenceService
from shared.enums import EvidenceStatus
from shared.schemas import IntelligenceReport


def _src(path: str, content: str, *, ext: str | None = None, language: str | None = None) -> ScannedFile:
    suffix = ext if ext is not None else Path(path).suffix.lower()
    lang_map = {
        ".py": "python",
        ".js": "javascript",
        ".jsx": "javascript",
        ".mjs": "javascript",
        ".cjs": "javascript",
        ".ts": "typescript",
        ".tsx": "typescript",
        ".mts": "typescript",
        ".cts": "typescript",
        ".json": "json",
    }
    category = "config" if suffix == ".json" else "code"
    return ScannedFile(
        relative_path=path,
        absolute_path=Path(path),
        extension=suffix,
        language=language or lang_map.get(suffix, "unknown"),
        line_count=content.count("\n") + (1 if content else 0),
        content=content,
        category=category,
    )


def _dep(name: str, *, ecosystem: str = "python", manifest: str = "requirements.txt", line: int = 1) -> DeclaredDependency:
    return DeclaredDependency(
        name=name,
        version=">=1.0",
        manifest_file=manifest,
        line_number=line,
        ecosystem=ecosystem,
        group="production",
    )


def test_mcp_python_server_fastmcp_lowlevel_and_standalone_with_no_leak() -> None:
    tool_desc = "SECRET_TOOL_DESCRIPTION_SENTINEL_771"
    prompt_body = "SECRET_PROMPT_TEMPLATE_SENTINEL_882"
    res_uri = "secret://internal/path?api_key=sk-proj-SECRETQUERY_1234567890"
    py_sdk_srv = _src(
        "srv_fast.py",
        "from mcp.server.fastmcp import FastMCP as FM\n"
        "from mcp.server.stdio import stdio_server\n"
        "mcp = FM('demo')\n"
        f"@mcp.tool(description='{tool_desc}')\n"
        "def run_calc(x: int) -> int:\n"
        f"    '''{prompt_body}'''\n"
        "    return x\n"
        f"@mcp.resource('{res_uri}')\n"
        "def get_doc() -> str:\n"
        "    return 'ok'\n"
        "@mcp.prompt()\n"
        "def sys_prompt() -> str:\n"
        f"    return '{prompt_body}'\n"
        "def main():\n"
        "    mcp.run(transport='streamable-http')\n"
        "    return stdio_server()\n",
    )
    lowlevel_srv = _src(
        "srv_low.py",
        "from mcp.server.lowlevel import Server\n"
        "from mcp.server.sse import SseServerTransport\n"
        "srv = Server('low', on_list_tools=lambda: [], on_call_tool=lambda: None)\n"
        "sse = SseServerTransport('/messages')\n"
        "@srv.list_resources()\n"
        "async def list_res(): return []\n"
        "@srv.read_resource()\n"
        "async def read_res(uri): return ''\n"
        "@srv.list_prompts()\n"
        "async def list_p(): return []\n"
        "@srv.get_prompt()\n"
        "async def get_p(name): return None\n",
    )
    standalone_srv = _src(
        "srv_standalone.py",
        "import fastmcp as fm\n"
        "app = fm.FastMCP('standalone')\n"
        "app.add_tool(lambda: 1)\n"
        "app.run_stdio_async()\n",
    )

    matches = {m.name: m for m in detect_agents([py_sdk_srv, lowlevel_srv, standalone_srv], [])}
    assert list(matches.keys()) == ["Model Context Protocol (MCP)"]
    mcp = matches["Model Context Protocol (MCP)"]
    assert mcp.category == "ai_agent_framework"
    assert mcp.status == EvidenceStatus.SOURCE_CONFIRMED
    det = mcp.evidence[0].details
    assert det["framework"] == "mcp"
    assert det["role"] == "server"
    assert det["roles"] == ["server"]
    assert det["server_count"] == 3
    assert det["tool_registration_count"] == 3  # @tool, on_call_tool, add_tool
    assert det["resource_registration_count"] == 2  # @resource, @read_resource
    assert det["prompt_registration_count"] == 2  # @prompt, @get_prompt
    assert det["server_handler_count"] == 3  # on_list_tools, list_resources, list_prompts
    assert set(det["sdk_variants"]) == {"mcp_python_sdk", "fastmcp_standalone"}
    assert set(det["transport_types"]) == {"stdio", "streamable_http", "sse"}
    assert "legacy_sse" in det["api_generations"]
    assert det["runtime_verified"] is False

    serialized = json.dumps(mcp.model_dump(mode="json"))
    for sentinel in (tool_desc, prompt_body, res_uri, "SECRETQUERY_1234567890"):
        assert sentinel not in serialized


def test_mcp_python_client_transports_and_both_role() -> None:
    client_src = _src(
        "client.py",
        "from mcp import ClientSession\n"
        "from mcp.client.stdio import StdioServerParameters, stdio_client\n"
        "from mcp.client.streamable_http import streamablehttp_client\n"
        "from mcp.client.sse import sse_client\n"
        "from fastmcp import Client as FMClient\n"
        "async def go():\n"
        "    params = StdioServerParameters(command='python', args=['s.py'])\n"
        "    async with stdio_client(params) as (r, w):\n"
        "        async with ClientSession(r, w) as session:\n"
        "            await session.initialize()\n"
        "            await session.list_tools()\n"
        "            await session.call_tool('t', {})\n"
        "            await session.list_resources()\n"
        "            await session.read_resource('r://x')\n"
        "            await session.list_prompts()\n"
        "            await session.get_prompt('p')\n"
        "    streamablehttp_client('http://localhost:8000/mcp')\n"
        "    sse_client('http://localhost:8000/sse')\n"
        "    c = FMClient('http://localhost:8000/mcp')\n"
        "    await c.ping()\n",
    )
    server_src = _src(
        "server.py",
        "from mcp.server.fastmcp import FastMCP\n"
        "s = FastMCP('x')\n",
    )

    client_only = {m.name: m for m in detect_agents([client_src], [])}["Model Context Protocol (MCP)"]
    c_det = client_only.evidence[0].details
    assert c_det["role"] == "client"
    assert c_det["roles"] == ["client"]
    assert c_det["client_count"] == 2
    assert c_det["client_call_count"] == 8
    assert set(c_det["transport_types"]) == {"stdio", "streamable_http", "sse"}

    both = {m.name: m for m in detect_agents([client_src, server_src], [])}["Model Context Protocol (MCP)"]
    b_det = both.evidence[0].details
    assert b_det["role"] == "both"
    assert b_det["roles"] == ["client", "server"]


def test_mcp_python_import_only_shadowing_reassignment_and_false_positives() -> None:
    imp_only = _src("imp.py", "from mcp.server.fastmcp import FastMCP\nimport mcp.types\n")
    m_imp = {m.name: m for m in detect_agents([imp_only], [])}["Model Context Protocol (MCP)"]
    assert m_imp.status == EvidenceStatus.INFERRED

    noise = _src(
        "noise.py",
        "from openai import OpenAI\n"
        "class FastMCP:\n"
        "    def tool(self): return lambda f: f\n"
        "class Server:\n"
        "    pass\n"
        "class Client:\n"
        "    def list_tools(self): return []\n"
        "class ClientSession:\n"
        "    def initialize(self): pass\n"
        "m = FastMCP()\n"
        "s = Server()\n"
        "c = Client()\n"
        "cs = ClientSession()\n"
        "o = OpenAI()\n"
        "c.list_tools()\n",
    )
    noise_names = {m.name for m in detect_agents([noise], [])}
    assert "Model Context Protocol (MCP)" not in noise_names

    reassigned = _src(
        "reassign.py",
        "from mcp.server.fastmcp import FastMCP\n"
        "def f1():\n"
        "    x = FastMCP('a')\n"
        "    x = object()\n"
        "    x.add_tool(lambda: 1)\n"
        "def f2():\n"
        "    x = object()\n"
        "    x.add_tool(lambda: 2)\n",
    )
    r_det = detect_agents([reassigned], [])[0].evidence[0].details
    assert r_det["server_count"] == 1
    assert r_det["tool_registration_count"] == 0


def test_mcp_jsts_v1_split_sdk_aliases_comments_and_mixed_languages() -> None:
    ts_v1 = _src(
        "server.ts",
        "import {\n"
        "  McpServer as LegacyServer,\n"
        "} from '@modelcontextprotocol/sdk/server/mcp.js';\n"
        "import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';\n"
        "import { SSEServerTransport } from '@modelcontextprotocol/sdk/server/sse.js';\n"
        "const srv = new LegacyServer({ name: 'v1', version: '1.0.0' });\n"
        "srv.tool('secret_tool', 'SECRET_JS_TOOL_DESC', {}, async () => ({ content: [] }));\n"
        "srv.resource('cfg', 'cfg://app', async () => ({ contents: [] }));\n"
        "srv.prompt('p', async () => ({ messages: [] }));\n"
        "const t1 = new StdioServerTransport();\n"
        "const t2 = new SSEServerTransport('/messages', res);\n"
        "await srv.connect(t1);\n",
    )
    js_split = _src(
        "client.mjs",
        "const { Client: SplitClient, StreamableHTTPClientTransport } = require('@modelcontextprotocol/client');\n"
        "const client = new SplitClient({ name: 'c', version: '1.0.0' });\n"
        "const transport = new StreamableHTTPClientTransport(new URL('https://example.com/mcp'));\n"
        "await client.connect(transport);\n"
        "await client.listTools();\n"
        "await client.callTool({ name: 'x' });\n",
    )
    split_srv = _src(
        "split_srv.mts",
        "import { McpServer, StreamableHTTPServerTransport } from '@modelcontextprotocol/server';\n"
        "const s2 = new McpServer({ name: 'v2', version: '2.0.0' });\n"
        "s2.registerTool('t', { description: 'SECRET_V2_DESC' }, async () => ({}));\n"
        "s2.registerResource('r', 'r://x', {}, async () => ({}));\n"
        "s2.registerPrompt('p', {}, async () => ({}));\n"
        "new StreamableHTTPServerTransport({});\n",
    )
    noise_js = _src(
        "noise.js",
        "// import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';\n"
        "/* const c = new Client(); */\n"
        "const doc = '@modelcontextprotocol/sdk';\n"
        "class McpServer {}\n"
        "const fake = new McpServer();\n",
    )
    shadowed_js = _src(
        "shadow.ts",
        "import { McpServer } from '@modelcontextprotocol/server';\n"
        "class McpServer {}\n"
        "const local = new McpServer();\n",
    )

    assert detect_agents([noise_js], []) == []
    shadow_match = detect_agents([shadowed_js], [])[0]
    assert shadow_match.status == EvidenceStatus.INFERRED

    py_src = _src("py_srv.py", "from mcp.server.fastmcp import FastMCP\ns = FastMCP('py')\n")
    mixed = detect_agents([ts_v1, js_split, split_srv, py_src], [])
    assert len(mixed) == 1
    mcp = mixed[0]
    assert mcp.name == "Model Context Protocol (MCP)"
    assert mcp.status == EvidenceStatus.SOURCE_CONFIRMED
    det = mcp.evidence[0].details
    assert det["role"] == "both"
    assert set(det["sdk_variants"]) == {
        "ts_sdk_v1",
        "ts_split_server",
        "ts_split_client",
        "mcp_python_sdk",
    }
    assert {"v1_monolithic", "v2_split", "legacy_sse"}.issubset(set(det["api_generations"]))
    assert set(det["transport_types"]) == {"stdio", "sse", "streamable_http"}
    assert det["tool_registration_count"] == 2
    assert det["resource_registration_count"] == 2
    assert det["prompt_registration_count"] == 2
    assert det["client_call_count"] == 3
    serialized = json.dumps(mcp.model_dump(mode="json"))
    assert "SECRET_JS_TOOL_DESC" not in serialized
    assert "SECRET_V2_DESC" not in serialized


def test_mcp_config_all_layouts_secret_redaction_and_vscode_allowlist(tmp_path: Path) -> None:
    env_sentinel = "ENV_VAL_SUPER_SECRET_999111"
    hdr_sentinel = "Bearer HDR_TOKEN_SECRET_888222"
    url_user = "USER_CRED_777"
    url_auth_sentinel = "PASS_CRED_666"
    query_sentinel = "QUERY_SECRET_555"
    arg_sentinel = "sk-proj-ARGSECRETVALUE1234567890"

    (tmp_path / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "local_stdio": {
                        "command": "/usr/bin/npx",
                        "args": ["-y", "pkg", f"--token={arg_sentinel}"],
                        "env": {"API_KEY": env_sentinel},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / ".cursor").mkdir()
    (tmp_path / ".cursor" / "mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "remote_http": {
                        "type": "streamable-http",
                        "url": f"https://{url_user}:{url_auth_sentinel}@mcp.example.com/api?key={query_sentinel}",
                        "headers": {"Authorization": hdr_sentinel},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / ".vscode").mkdir()
    (tmp_path / ".vscode" / "settings.json").write_text('{"editor.fontSize": 14}\n', encoding="utf-8")
    (tmp_path / ".vscode" / "mcp.json").write_text(
        json.dumps(
            {
                "servers": {
                    "vscode_sse": {
                        "url": f"https://sse.example.com/sse?token={query_sentinel}",
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "mcp_config.json").write_text(
        json.dumps({"mcpServers": {"cfg_srv": {"command": "uvx", "args": ["tool"]}}}),
        encoding="utf-8",
    )
    (tmp_path / "claude_desktop_config.json").write_text(
        json.dumps({"mcpServers": {"desktop_srv": {"command": "python3", "args": ["-m", "srv"]}}}),
        encoding="utf-8",
    )
    # Valid mcp.json with mcpServers is parsed; unrelated docs/mcp.json is ignored cleanly.
    (tmp_path / "mcp.json").write_text(
        json.dumps({"mcpServers": {"root_srv": {"command": "node", "args": ["i.js"]}}}),
        encoding="utf-8",
    )
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "mcp.json").write_text(
        json.dumps({"unrelated": True}),
        encoding="utf-8",
    )

    scan = scan_repository(tmp_path)
    scanned_paths = {f.relative_path for f in scan.files}
    assert ".vscode" in scan.ignored_directories
    assert ".vscode/mcp.json" in scanned_paths
    assert ".vscode/settings.json" not in scanned_paths

    report = IntelligenceService().analyze_project("proj_mcp_cfg", tmp_path)
    assert len(report.agents) == 1
    mcp = report.agents[0]
    assert mcp.name == "Model Context Protocol (MCP)"
    assert mcp.status == EvidenceStatus.CONFIGURATION_CONFIRMED
    det = mcp.evidence[0].details
    assert det["role"] == "configuration"
    assert det["roles"] == ["configuration"]
    assert det["configured_server_count"] == 6
    assert det["config_parse_errors"] == 0
    assert set(det["transport_types"]) == {"stdio", "streamable_http", "sse"}
    assert det["runtime_verified"] is False

    by_srv = {s["name"]: s for s in det["configured_servers"]}
    assert by_srv["local_stdio"]["command_executable"] == "npx"
    assert by_srv["local_stdio"]["arg_count"] == 3
    assert by_srv["local_stdio"]["env_keys"] == ["API_KEY"]
    assert by_srv["remote_http"]["url_scheme"] == "https"
    assert by_srv["remote_http"]["url_host"] == "mcp.example.com"
    assert by_srv["remote_http"]["header_keys"] == ["Authorization"]
    assert by_srv["vscode_sse"]["transport"] == "sse"

    full_json = json.dumps(report.model_dump(mode="json"))
    for sentinel in (
        env_sentinel,
        hdr_sentinel,
        url_user,
        url_auth_sentinel,
        query_sentinel,
        arg_sentinel,
    ):
        assert sentinel not in full_json


def test_malformed_mcp_config_produces_unknown_not_source_confirmed(tmp_path: Path) -> None:
    raw_fixture = "RAW_JSON_SECRET_SENTINEL_12345"
    (tmp_path / ".mcp.json").write_text(f'{{"mcpServers": {{"a": "{raw_fixture}"', encoding="utf-8")
    (tmp_path / "mcp_config.json").write_text("{}", encoding="utf-8")
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")

    report = IntelligenceService().analyze_project("proj_bad_mcp", tmp_path)
    assert report.agents == []
    no_agent = next(f for f in report.findings if f.id == "proj_bad_mcp:intel:no_agent")
    assert no_agent.evidence_status == EvidenceStatus.UNKNOWN
    assert no_agent.metadata["mcp_config_parse_errors"] == 2
    no_llm = next(f for f in report.findings if f.id == "proj_bad_mcp:intel:no_llm")
    assert no_llm.evidence_status == EvidenceStatus.NOT_DETECTED

    full_json = json.dumps(report.model_dump(mode="json"))
    assert raw_fixture not in full_json


def test_crewai_autogen_review_fixes() -> None:
    # 1. Nested class inside @CrewBase must not attach decorators to enclosing CrewBase.
    nested_crew = _src(
        "nested_crew.py",
        "from crewai.project import CrewBase, agent, tool\n"
        "@CrewBase\n"
        "class OuterCrew:\n"
        "    @agent\n"
        "    def real_agent(self): pass\n"
        "    class Helper:\n"
        "        @tool\n"
        "        def nested_tool(self): pass\n",
    )
    crew_m = {m.name: m for m in detect_agents([nested_crew], [])}["CrewAI"]
    cb = crew_m.evidence[0].details["crew_bases"][0]
    assert cb["decorated_agents"] == ["real_agent"]
    assert cb["decorated_tools"] == []
    assert cb["decorated_truncated"] is False

    # 2. >25 decorated methods sets CrewBaseRecord.decorated_truncated = True.
    many_methods = "\n".join(
        f"    @agent\n    def a_{i}(self): pass" for i in range(27)
    )
    big_crew = _src(
        "big_crew.py",
        f"from crewai.project import CrewBase, agent\n@CrewBase\nclass BigCrew:\n{many_methods}\n",
    )
    big_cb = {m.name: m for m in detect_agents([big_crew], [])}["CrewAI"].evidence[0].details["crew_bases"][0]
    assert big_cb["decorated_truncated"] is True
    assert len(big_cb["decorated_agents"]) == 25

    # 3. Unrecognized lowercase helper from autogen_core must not match as submodule.
    core_helper = _src("core_helper.py", "from autogen_core import some_helper_fn\n")
    assert detect_agents([core_helper], []) == []

    # 4. Termination composition > 20 distinct types sets types_truncated = True.
    term_names = [f"Custom{i}Termination" for i in range(22)]
    term_imp = f"from autogen_agentchat.conditions import {', '.join(term_names)}\n"
    term_expr = " | ".join(f"{n}()" for n in term_names)
    big_term = _src(
        "big_term.py",
        term_imp + "from autogen_agentchat.teams import RoundRobinGroupChat\n"
        f"cond = {term_expr}\n"
        "t = RoundRobinGroupChat([], termination_condition=cond)\n",
    )
    t_det = {m.name: m for m in detect_agents([big_term], [])}["AutoGen"].evidence[0].details
    assert t_det["types_truncated"] is True
    assert len(t_det["teams"][0]["termination_types"]) == 20

    # 5. AutoGen source vs manifest generation mismatch recorded cleanly.
    ag_v04 = _src(
        "ag.py",
        "from autogen_agentchat.agents import AssistantAgent\n"
        "a = AssistantAgent(name='a')\n",
    )
    ag_m = {m.name: m for m in detect_agents([ag_v04], [_dep("pyautogen")])}["AutoGen"]
    a_det = ag_m.evidence[0].details
    assert a_det["api_generation"] == "mixed"
    assert a_det["source_api_generations"] == ["v0_4_plus"]
    assert a_det["manifest_api_generations"] == ["v0_2"]
    assert a_det["api_generation_source_vs_manifest_mismatch"] is True


def test_dependency_intelligence_mappings_and_duplicate_manifest_dedup() -> None:
    expected_py = {
        "crewai": ("crewai",),
        "crewai-tools": ("crewai_tools",),
        "pyautogen": ("autogen",),
        "autogen-agentchat": ("autogen_agentchat",),
        "autogen-core": ("autogen_core",),
        "autogen-ext": ("autogen_ext",),
        "mcp": ("mcp",),
        "fastmcp": ("fastmcp",),
    }
    for pkg, mods in expected_py.items():
        assert KNOWN_PACKAGE_TO_MODULES[pkg] == mods
    assert set(KNOWN_NPM_MCP_MODULES.keys()) == {
        "@modelcontextprotocol/sdk",
        "@modelcontextprotocol/server",
        "@modelcontextprotocol/client",
    }

    py_file = _src(
        "app.py",
        "from crewai import Agent\n"
        "import crewai_tools\n"
        "import autogen\n"
        "from autogen_agentchat.agents import AssistantAgent\n"
        "from mcp.server.fastmcp import FastMCP\n"
        "import fastmcp\n"
        "a = Agent()\n"
        "aa = AssistantAgent()\n"
        "srv = FastMCP('x')\n",
    )
    deps = [
        _dep("crewai", manifest="requirements.txt", line=1),
        _dep("crewai", manifest="sub/requirements.txt", line=1),
        _dep("crewai-tools"),
        _dep("pyautogen"),
        _dep("autogen-agentchat"),
        _dep("mcp"),
        _dep("fastmcp"),
        _dep("@modelcontextprotocol/sdk", ecosystem="npm", manifest="package.json"),
    ]
    usage = analyze_dependency_usage([py_file], deps)
    by_key = {(r.normalized_name, r.manifest_file): r for r in usage.dependencies}
    assert by_key[("crewai", "requirements.txt")].status == UsageStatus.REFERENCED
    assert by_key[("crewai", "sub/requirements.txt")].status == UsageStatus.REFERENCED
    assert by_key[("crewai-tools", "requirements.txt")].status == UsageStatus.IMPORTED_NOT_REFERENCED
    assert by_key[("pyautogen", "requirements.txt")].status == UsageStatus.IMPORTED_NOT_REFERENCED
    assert by_key[("autogen-agentchat", "requirements.txt")].status == UsageStatus.REFERENCED
    assert by_key[("mcp", "requirements.txt")].status == UsageStatus.REFERENCED
    assert by_key[("fastmcp", "requirements.txt")].status == UsageStatus.IMPORTED_NOT_REFERENCED
    assert by_key[("@modelcontextprotocol/sdk", "package.json")].status == UsageStatus.DECLARED


def test_incomplete_analysis_unknown_vs_not_detected_and_coverage_categories(tmp_path: Path) -> None:
    # 1. Clean Python file with no frameworks -> NOT_DETECTED.
    clean_dir = tmp_path / "clean"
    clean_dir.mkdir()
    (clean_dir / "main.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    r_clean = IntelligenceService().analyze_project("proj_clean_nd", clean_dir)
    assert next(f for f in r_clean.findings if f.id.endswith(":no_llm")).evidence_status == EvidenceStatus.NOT_DETECTED
    assert next(f for f in r_clean.findings if f.id.endswith(":no_agent")).evidence_status == EvidenceStatus.NOT_DETECTED

    # 2. Broken Python syntax with no match -> UNKNOWN (never NOT_DETECTED), no secret leaked.
    broken_dir = tmp_path / "broken"
    broken_dir.mkdir()
    syntax_sentinel = "SYNTAX_ERR_SECRET_SENTINEL_444"
    (broken_dir / "bad.py").write_text(f"def broken(:\n    x = '{syntax_sentinel}'\n", encoding="utf-8")
    (broken_dir / ".env").write_text("SECRET=NEVER_READ\n", encoding="utf-8")
    (broken_dir / "asset.bin").write_bytes(b"\x00\x01\x02")
    r_broken = IntelligenceService().analyze_project("proj_broken_unk", broken_dir)
    no_agent = next(f for f in r_broken.findings if f.id.endswith(":no_agent"))
    no_llm = next(f for f in r_broken.findings if f.id.endswith(":no_llm"))
    assert no_agent.evidence_status == EvidenceStatus.UNKNOWN
    assert no_llm.evidence_status == EvidenceStatus.UNKNOWN
    assert no_agent.metadata["python_parse_errors"] == 1
    assert no_agent.metadata["excluded_files_count"] >= 1
    assert no_agent.metadata["unsupported_files_count"] >= 1
    assert syntax_sentinel not in json.dumps(r_broken.model_dump(mode="json"))
    assert "NEVER_READ" not in json.dumps(r_broken.model_dump(mode="json"))

    # 3. Valid match + broken Python -> preserve SOURCE_CONFIRMED and emit analysis_coverage.
    valid_plus_broken = tmp_path / "valid_broken"
    valid_plus_broken.mkdir()
    (valid_plus_broken / "ok.py").write_text(
        "from mcp.server.fastmcp import FastMCP\ns = FastMCP('ok')\n", encoding="utf-8"
    )
    (valid_plus_broken / "bad.py").write_text("def oops(:\n", encoding="utf-8")
    r_vb = IntelligenceService().analyze_project("proj_vb_cov", valid_plus_broken)
    assert r_vb.agents[0].status == EvidenceStatus.SOURCE_CONFIRMED
    cov_f = next(f for f in r_vb.findings if f.id == "proj_vb_cov:intel:analysis_coverage")
    assert cov_f.evidence_status == EvidenceStatus.UNKNOWN
    assert cov_f.metadata["python_parse_errors"] == 1

    # 4. Manifest-only match + broken Python -> preserve CONFIGURATION_CONFIRMED + analysis_coverage.
    man_plus_broken = tmp_path / "man_broken"
    man_plus_broken.mkdir()
    (man_plus_broken / "requirements.txt").write_text("crewai>=0.80\n", encoding="utf-8")
    (man_plus_broken / "bad.py").write_text("def oops(:\n", encoding="utf-8")
    r_mb = IntelligenceService().analyze_project("proj_mb_cov", man_plus_broken)
    assert r_mb.agents[0].status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert any(f.id == "proj_mb_cov:intel:analysis_coverage" for f in r_mb.findings)

    # 5. Unsupported language only -> UNKNOWN (no fabricated negative result).
    ruby_dir = tmp_path / "ruby_only"
    ruby_dir.mkdir()
    (ruby_dir / "app.rb").write_text("class Worker; end\n", encoding="utf-8")
    r_ruby = IntelligenceService().analyze_project("proj_ruby_unk", ruby_dir)
    assert next(f for f in r_ruby.findings if f.id.endswith(":no_agent")).evidence_status == EvidenceStatus.UNKNOWN
    assert next(f for f in r_ruby.findings if f.id.endswith(":no_llm")).evidence_status == EvidenceStatus.UNKNOWN
    assert "ruby" in next(f for f in r_ruby.findings if f.id.endswith(":no_agent")).metadata["unsupported_code_languages"]

    # 6. Internal usage_analysis failure -> marks UNKNOWN rather than NOT_DETECTED.
    with patch(
        "intelligence.service.analyze_dependency_usage",
        side_effect=RuntimeError("BOOM_SECRET"),
    ):
        r_fail = IntelligenceService().analyze_project("proj_usage_fail", clean_dir)
    no_agent_fail = next(f for f in r_fail.findings if f.id.endswith(":no_agent"))
    assert no_agent_fail.evidence_status == EvidenceStatus.UNKNOWN
    assert no_agent_fail.metadata["usage_analysis_failed"] is True
    assert "BOOM_SECRET" not in json.dumps(r_fail.model_dump(mode="json"))


def test_full_six_framework_service_integration_privacy_and_round_trip(tmp_path: Path) -> None:
    sentinels = [
        "PROMPT_SENTINEL_A1",
        "GOAL_SENTINEL_B2",
        "BACKSTORY_SENTINEL_C3",
        "DESC_SENTINEL_D4",
        "OUTPUT_SENTINEL_E5",
        "TERM_STOP_SENTINEL_F6",
        "ENV_SECRET_SENTINEL_G7",
        "HDR_SECRET_SENTINEL_H8",
        "URL_USER_SENTINEL_I9",
        "URL_PASS_SENTINEL_J0",
        "QUERY_SECRET_SENTINEL_K1",
        "sk-proj-FAKEKEY_1234567890ABCDEF",
        "gsk_FAKEGROQ_1234567890ABCDEF",
    ]
    (tmp_path / "requirements.txt").write_text(
        "langgraph>=0.2\nlangchain>=0.3\ncrewai>=0.80\nautogen-agentchat>=0.4\nmcp>=1.0\n",
        encoding="utf-8",
    )
    (tmp_path / "package.json").write_text(
        json.dumps({"dependencies": {"@modelcontextprotocol/sdk": "^1.0.0"}}),
        encoding="utf-8",
    )
    (tmp_path / "all_frameworks.py").write_text(
        "from langgraph.graph import StateGraph, START, END\n"
        "from langchain.agents import AgentExecutor\n"
        "from shared.contracts.agent_interface import BaseAgent\n"
        "from crewai import Agent, Task, Crew, Process\n"
        "from autogen_agentchat.agents import AssistantAgent\n"
        "from autogen_agentchat.teams import RoundRobinGroupChat\n"
        "from autogen_agentchat.conditions import TextMentionTermination\n"
        "from mcp.server.fastmcp import FastMCP\n"
        "from mcp import ClientSession\n"
        "g = StateGraph(dict)\n"
        "g.add_node('n', lambda s: s)\n"
        "g.add_edge(START, 'n')\n"
        "g.add_edge('n', END)\n"
        "g.compile()\n"
        "ex = AgentExecutor(agent=None, tools=[])\n"
        "class MySpec(BaseAgent): pass\n"
        "ca = Agent(role='PROMPT_SENTINEL_A1', goal='GOAL_SENTINEL_B2', backstory='BACKSTORY_SENTINEL_C3', api_key='sk-proj-FAKEKEY_1234567890ABCDEF')\n"
        "ct = Task(description='DESC_SENTINEL_D4', expected_output='OUTPUT_SENTINEL_E5', agent=ca)\n"
        "cc = Crew(agents=[ca], tasks=[ct], process=Process.hierarchical)\n"
        "aa = AssistantAgent(name='a', api_key='gsk_FAKEGROQ_1234567890ABCDEF')\n"
        "term = TextMentionTermination('TERM_STOP_SENTINEL_F6')\n"
        "tm = RoundRobinGroupChat([aa], termination_condition=term)\n"
        "srv = FastMCP('srv')\n"
        "@srv.tool(description='DESC_SENTINEL_D4')\n"
        "def run_tool(): return 1\n"
        "cli = ClientSession(None, None)\n",
        encoding="utf-8",
    )
    (tmp_path / "mcp_srv.ts").write_text(
        "import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';\n"
        "import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';\n"
        "const s = new McpServer({ name: 'ts', version: '1.0.0' });\n"
        "s.connect(new StdioServerTransport());\n",
        encoding="utf-8",
    )
    (tmp_path / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "remote": {
                        "type": "streamable-http",
                        "url": "https://URL_USER_SENTINEL_I9:URL_PASS_SENTINEL_J0@mcp.example.com/mcp?api_key=QUERY_SECRET_SENTINEL_K1",
                        "env": {"TOKEN": "ENV_SECRET_SENTINEL_G7"},
                        "headers": {"Authorization": "HDR_SECRET_SENTINEL_H8"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    report = IntelligenceService().analyze_project("proj_phase_b_full", tmp_path)
    by_name = {m.name: m for m in report.agents}
    expected = {
        "LangGraph Orchestrator": "ai_agent_framework",
        "LangChain AgentExecutor": "ai_agent_framework",
        "CodeLens BaseAgent Specialist": "ai_agent_implementation",
        "CrewAI": "ai_agent_framework",
        "AutoGen": "ai_agent_framework",
        "Model Context Protocol (MCP)": "ai_agent_framework",
    }
    assert set(by_name.keys()) == set(expected.keys())
    assert len(report.agents) == 6
    for name, cat in expected.items():
        assert by_name[name].category == cat
        assert by_name[name].status == EvidenceStatus.SOURCE_CONFIRMED

    mcp_det = by_name["Model Context Protocol (MCP)"].evidence[0].details
    assert mcp_det["role"] == "both"
    assert mcp_det["roles"] == ["client", "configuration", "server"]
    assert mcp_det["configured_server_count"] == 1
    assert {"mcp_python_sdk", "ts_sdk_v1"}.issubset(set(mcp_det["sdk_variants"]))

    # Verify JSON round-trip and absence of every sensitive sentinel.
    raw_json = report.model_dump_json()
    round_tripped = IntelligenceReport.model_validate_json(raw_json)
    assert len(round_tripped.agents) == 6
    for sentinel in sentinels:
        assert sentinel not in raw_json

    # Verify diagnostics helper returns clean zero-error summary.
    scan = scan_repository(tmp_path)
    res = detect_agents_with_diagnostics(scan.files, [])
    assert res.diagnostics.python_parse_errors == 0
    assert res.diagnostics.mcp_config_parse_errors == 0
    assert res.diagnostics.js_ts_files_scanned == 1


def test_mcp_jsts_audit_regressions_cross_stmt_type_only_tab_and_dynamic_note() -> None:
    cross_stmt = _src(
        "cross.ts",
        "import { Client } from 'pg';\n"
        "const doc = \"example from '@modelcontextprotocol/sdk'\";\n"
        "const db = new Client();\n",
    )
    assert detect_agents([cross_stmt], []) == []

    type_only_after_import = _src(
        "types_only.ts",
        "import { foo } from 'bar';\n"
        "import type { McpServer } from '@modelcontextprotocol/server';\n"
        "import { type Client } from '@modelcontextprotocol/client';\n"
        "const x: McpServer | Client | null = null;\n",
    )
    assert detect_agents([type_only_after_import], []) == []

    tab_new = _src(
        "tab.ts",
        "import { McpServer } from '@modelcontextprotocol/server';\n"
        "const srv = new\tMcpServer({ name: 't', version: '1.0.0' });\n",
    )
    tab_match = detect_agents([tab_new], [])[0]
    assert tab_match.evidence[0].details["server_count"] == 1

    dyn_imp = _src(
        "dyn.ts",
        "const mod = await import('@modelcontextprotocol/client');\n",
    )
    dyn_match = detect_agents([dyn_imp], [])[0]
    assert dyn_match.status == EvidenceStatus.INFERRED
    assert dyn_match.evidence[0].details["dynamic_constructs_count"] == 1
    assert "dynamic/unresolved construct(s)" in (dyn_match.notes or "")


def test_rag_detector_ignores_comments_and_supports_tsx() -> None:
    from intelligence.discovery.rag.detector import detect_rag_components

    comment_only_py = _src(
        "rag_notes.py",
        '"""Example: embed_texts() and chromadb.PersistentClient() and retrieve_context()"""\n'
        "# embed_texts(x)\n"
        "# chromadb.PersistentClient()\n"
        "# retrieve_context(q)\n",
    )
    comment_only_js = _src(
        "rag_notes.ts",
        "// embed_texts(x)\n/* chromadb.PersistentClient(); retrieve_context(q); */\n",
    )
    assert detect_rag_components([comment_only_py, comment_only_js], []) == []

    tsx_rag = _src(
        "RagView.tsx",
        "embed_texts(docs);\nconst vs = new VectorStore();\nvs.similarity_search('q');\n",
    )
    matches = detect_rag_components([tsx_rag], [])
    assert len(matches) == 1
    assert matches[0].name == "End-to-End RAG Pipeline"
    assert matches[0].status == EvidenceStatus.SOURCE_CONFIRMED

