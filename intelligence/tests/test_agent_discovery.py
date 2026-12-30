"""Regression tests for Phase B2.1 AST-backed AI agent discovery."""

from __future__ import annotations

import json
from pathlib import Path

from intelligence.discovery.agents import detect_agents
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency
from intelligence.service import IntelligenceService
from shared.enums import EvidenceStatus


def _src_file(
    rel_path: str,
    content: str,
    *,
    ext: str = ".py",
    lang: str = "python",
    category: str = "code",
) -> ScannedFile:
    return ScannedFile(
        relative_path=rel_path,
        absolute_path=Path("/virtual") / rel_path,
        extension=ext,
        language=lang,
        line_count=content.count("\n") + (1 if content else 0),
        content=content,
        category=category,
    )


def _dep(name: str, *, line_number: int | None = 1) -> DeclaredDependency:
    return DeclaredDependency(
        name=name,
        version=">=0.2.0",
        manifest_file="requirements.txt",
        line_number=line_number,
        ecosystem="python",
        group="production",
    )


def test_langgraph_manifest_only_is_configuration_confirmed() -> None:
    matches = {m.name: m for m in detect_agents([], [_dep("langgraph")])}
    assert set(matches.keys()) == {"LangGraph Orchestrator"}
    lg = matches["LangGraph Orchestrator"]
    assert lg.status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert lg.category == "ai_agent_framework"
    assert lg.evidence[0].details["source_verification"] == "configuration_confirmed"
    assert lg.evidence[0].details["graphs"] == []


def test_langgraph_import_only_is_inferred() -> None:
    src = _src_file(
        "imports_only.py",
        "from langgraph.graph import StateGraph, START, END\n",
    )
    matches = {m.name: m for m in detect_agents([src], [_dep("langgraph")])}
    lg = matches["LangGraph Orchestrator"]
    assert lg.status == EvidenceStatus.INFERRED
    assert lg.evidence[0].details["source_verification"] == "inferred"
    assert lg.evidence[0].details["graphs"] == []


def test_langgraph_state_graph_schema_nodes_edges_and_compile_checkpointer() -> None:
    src = _src_file(
        "workflow.py",
        "from typing import Annotated, TypedDict\n"
        "from langgraph.checkpoint.memory import MemorySaver\n"
        "from langgraph.graph import END, START, StateGraph\n"
        "\n"
        "class AgentState(TypedDict):\n"
        "    messages: Annotated[list[str], lambda a, b: a + b]\n"
        "    step: str\n"
        "\n"
        "def plan(state):\n"
        "    return state\n"
        "\n"
        "def execute(state):\n"
        "    return state\n"
        "\n"
        "builder = StateGraph(AgentState)\n"
        "builder.add_node('plan', plan)\n"
        "builder.add_node('execute', execute)\n"
        "builder.add_edge(START, 'plan')\n"
        "builder.add_edge('plan', 'execute')\n"
        "builder.add_edge('execute', END)\n"
        "memory = MemorySaver()\n"
        "graph = builder.compile(checkpointer=memory, interrupt_before=['execute'])\n",
    )
    matches = {m.name: m for m in detect_agents([src], [])}
    lg = matches["LangGraph Orchestrator"]
    assert lg.status == EvidenceStatus.SOURCE_CONFIRMED
    details = lg.evidence[0].details
    assert details["framework"] == "langgraph"
    assert details["graph_name"] == "builder"
    assert details["graph_kind"] == "StateGraph"
    assert details["state_schema"] == "AgentState"
    assert details["compiled"] is True
    assert details["checkpointer"] == "MemorySaver"
    assert details["dynamic_constructs_count"] == 0
    assert details["source_verification"] == "source_confirmed"

    assert [(n["name"], n["callable"], n["line_start"]) for n in details["nodes"]] == [
        ("plan", "plan", 16),
        ("execute", "execute", 17),
    ]
    assert [(e["source"], e["target"], e["line_start"]) for e in details["edges"]] == [
        ("START", "plan", 18),
        ("plan", "execute", 19),
        ("execute", "END", 20),
    ]
    assert details["state_schemas"] == [
        {
            "name": "AgentState",
            "kind": "TypedDict",
            "fields": ["messages", "step"],
            "annotated_fields": ["messages"],
            "file_path": "workflow.py",
            "line_start": 5,
        }
    ]
    assert details["graphs"][0]["interrupt_before_present"] is True


def test_langgraph_message_graph_alias_and_sqlite_context_checkpointer() -> None:
    src = _src_file(
        "msg_graph.py",
        "from langgraph.graph import MessageGraph as MG, START as S, END as E\n"
        "from langgraph.checkpoint.sqlite import SqliteSaver\n"
        "from pydantic import BaseModel\n"
        "\n"
        "class ChatState(BaseModel):\n"
        "    text: str\n"
        "\n"
        "def echo(state):\n"
        "    return state\n"
        "\n"
        "with SqliteSaver.from_conn_string(':memory:') as saver:\n"
        "    g = MG(ChatState)\n"
        "    g.add_node('echo', echo)\n"
        "    g.add_edge(S, 'echo')\n"
        "    g.add_edge('echo', E)\n"
        "    app = g.compile(checkpointer=saver)\n",
    )
    lg = detect_agents([src], [])[0]
    assert lg.status == EvidenceStatus.SOURCE_CONFIRMED
    details = lg.evidence[0].details
    assert details["graph_kind"] == "MessageGraph"
    assert details["checkpointer"] == "SqliteSaver"
    assert details["compiled"] is True
    assert [(e["source"], e["target"]) for e in details["edges"]] == [
        ("START", "echo"),
        ("echo", "END"),
    ]
    assert details["state_schemas"][0]["kind"] == "BaseModel"
    assert details["state_schemas"][0]["fields"] == ["text"]


def test_langgraph_conditional_edges_dynamic_maps_tool_node_and_types() -> None:
    src = _src_file(
        "cond_and_tools.py",
        "from langgraph.graph import END, START, StateGraph\n"
        "from langgraph.prebuilt import ToolNode, tools_condition\n"
        "from langgraph.types import Command, Send, interrupt\n"
        "\n"
        "def build(dynamic_name, dynamic_map):\n"
        "    g = StateGraph(dict)\n"
        "    tool_node = ToolNode([])\n"
        "    g.add_node('agent', lambda s: s)\n"
        "    g.add_node('tools', tool_node)\n"
        "    g.add_node(dynamic_name, lambda s: s)\n"
        "    g.add_edge(START, 'agent')\n"
        "    g.add_conditional_edges('agent', tools_condition, {'tools': 'tools', END: END})\n"
        "    g.add_conditional_edges('tools', lambda s: 'x', dynamic_map)\n"
        "    _ = Command(goto='agent')\n"
        "    _ = Send('agent', {})\n"
        "    _ = interrupt('confirm')\n"
        "    return g.compile()\n",
    )
    lg = detect_agents([src], [])[0]
    details = lg.evidence[0].details
    assert lg.status == EvidenceStatus.SOURCE_CONFIRMED
    assert details["dynamic_constructs_count"] == 2  # dynamic_name + dynamic_map
    assert details["nodes"][2]["is_dynamic"] is True
    assert details["nodes"][2]["name"] is None
    assert details["conditional_edges"][0]["uses_tools_condition"] is True
    assert details["conditional_edges"][0]["router"] == "tools_condition"
    assert details["conditional_edges"][0]["path_map"] == {"tools": "tools", "END": "END"}
    assert details["conditional_edges"][0]["path_map_unresolved"] is False
    assert details["conditional_edges"][1]["path_map_unresolved"] is True
    assert [t["name"] for t in details["tool_nodes"]] == ["ToolNode"]
    assert {p["name"] for p in details["type_primitives"]} == {"Command", "Send", "interrupt"}


def test_false_positives_rejected_for_regex_networkx_dom_and_fake_names() -> None:
    files = [
        _src_file(
            "regex_user.py",
            "import re\nPAT = re.compile(r'abc')\n",
        ),
        _src_file(
            "networkx_user.py",
            "import networkx as nx\n"
            "g = nx.Graph()\n"
            "g.add_node('a')\n"
            "g.add_edge('a', 'b')\n",
        ),
        _src_file(
            "dom_list.py",
            "class Tree:\n"
            "    def add_node(self, n):\n"
            "        return n\n"
            "t = Tree()\n"
            "t.add_node('root')\n",
        ),
        _src_file(
            "fake_stategraph.py",
            "class StateGraph:\n"
            "    def add_node(self, name, fn):\n"
            "        pass\n"
            "    def compile(self):\n"
            "        pass\n"
            "g = StateGraph()\n"
            "g.add_node('x', lambda: None)\n"
            "g.compile()\n",
        ),
        _src_file(
            "comments_and_docs.py",
            '"""from langgraph.graph import StateGraph; g = StateGraph(dict); g.compile()"""\n'
            "# from shared.contracts.agent_interface import BaseAgent\n"
            "# class Fake(BaseAgent): pass\n"
            "# from langchain.agents import AgentExecutor\n",
        ),
        _src_file(
            "unrelated_base_agent.py",
            "class BaseAgent:\n"
            "    pass\n"
            "class SupportSpecialist(BaseAgent):\n"
            "    pass\n",
        ),
    ]
    assert detect_agents(files, []) == []


def test_langchain_and_langgraph_create_react_agent_attribution() -> None:
    lg_only = _src_file(
        "lg_react.py",
        "from langgraph.prebuilt import create_react_agent\n"
        "agent = create_react_agent(model=None, tools=[])\n",
    )
    lc_only = _src_file(
        "lc_react.py",
        "from langchain.agents import AgentExecutor, create_react_agent, create_tool_calling_agent\n"
        "a1 = create_react_agent(None, [], None)\n"
        "a2 = create_tool_calling_agent(None, [], None)\n"
        "ex = AgentExecutor(agent=a1, tools=[])\n"
        "ex.invoke({'input': 'hi'})\n",
    )
    both_aliased = _src_file(
        "both_aliased.py",
        "from langgraph.prebuilt import create_react_agent as lg_react\n"
        "from langchain.agents import create_react_agent as lc_react\n"
        "g_agent = lg_react(model=None, tools=[])\n"
        "c_agent = lc_react(None, [], None)\n",
    )

    lg_matches = {m.name: m for m in detect_agents([lg_only], [])}
    assert set(lg_matches.keys()) == {"LangGraph Orchestrator"}
    assert lg_matches["LangGraph Orchestrator"].status == EvidenceStatus.SOURCE_CONFIRMED

    lc_matches = {m.name: m for m in detect_agents([lc_only], [])}
    assert set(lc_matches.keys()) == {"LangChain AgentExecutor"}
    lc_det = lc_matches["LangChain AgentExecutor"].evidence[0].details
    assert {c["symbol"] for c in lc_det["agent_calls"]} == {
        "create_react_agent",
        "create_tool_calling_agent",
        "AgentExecutor",
    }

    both_matches = {m.name: m for m in detect_agents([both_aliased], [])}
    assert set(both_matches.keys()) == {"LangGraph Orchestrator", "LangChain AgentExecutor"}
    assert len(both_matches["LangGraph Orchestrator"].evidence[0].details["prebuilt_agents"]) == 1
    assert len(both_matches["LangChain AgentExecutor"].evidence[0].details["agent_calls"]) == 1


def test_codelens_base_agent_verified_alias_multiple_inheritance_and_shadowing() -> None:
    valid = _src_file(
        "specialist.py",
        "from shared.contracts.agent_interface import BaseAgent as CLBase\n"
        "class Mixin:\n"
        "    pass\n"
        "class MySpecialist(Mixin, CLBase):\n"
        "    pass\n",
    )
    shadowed = _src_file(
        "shadowed.py",
        "from shared.contracts.agent_interface import BaseAgent\n"
        "class BaseAgent:\n"
        "    pass\n"
        "class NotASpecialist(BaseAgent):\n"
        "    pass\n",
    )

    valid_matches = {m.name: m for m in detect_agents([valid], [])}
    assert set(valid_matches.keys()) == {"CodeLens BaseAgent Specialist"}
    ba = valid_matches["CodeLens BaseAgent Specialist"]
    assert ba.status == EvidenceStatus.SOURCE_CONFIRMED
    assert ba.category == "ai_agent_implementation"
    assert ba.evidence[0].details["subclasses"] == [
        {"class_name": "MySpecialist", "file_path": "specialist.py", "line_start": 4}
    ]

    # Import exists but BaseAgent was shadowed locally before inheritance -> INFERRED only.
    shadowed_matches = {m.name: m for m in detect_agents([shadowed], [])}
    assert shadowed_matches["CodeLens BaseAgent Specialist"].status == EvidenceStatus.INFERRED
    assert shadowed_matches["CodeLens BaseAgent Specialist"].evidence[0].details["subclasses"] == []


def test_scope_isolation_branches_try_else_and_init_propagation() -> None:
    files = [
        _src_file(
            "isolated_funcs.py",
            "from langgraph.graph import StateGraph\n"
            "def first():\n"
            "    g = StateGraph(dict)\n"
            "    g.add_node('a', lambda s: s)\n"
            "def second():\n"
            "    g = StateGraph(dict)\n"
            "    g.add_node('b', lambda s: s)\n",
        ),
        _src_file(
            "branches_and_try.py",
            "from langgraph.graph import StateGraph\n"
            "def branch_ambig(flag: bool):\n"
            "    if flag:\n"
            "        g = StateGraph(dict)\n"
            "    else:\n"
            "        g = StateGraph(dict)\n"
            "    g.add_node('ambig_if', lambda s: s)\n"
            "def try_else_case():\n"
            "    try:\n"
            "        g = StateGraph(dict)\n"
            "    except ValueError:\n"
            "        g = make_other()\n"
            "    else:\n"
            "        g.add_node('in_try_else', lambda s: s)\n"
            "    g.add_node('after_try_ambig', lambda s: s)\n",
        ),
        _src_file(
            "init_self.py",
            "from langgraph.graph import StateGraph\n"
            "class CondGraph:\n"
            "    def __init__(self, flag: bool):\n"
            "        self.g = StateGraph(dict)\n"
            "        if flag:\n"
            "            self.g = make_unknown()\n"
            "    def build(self):\n"
            "        self.g.add_node('after_cond_init', lambda s: s)\n",
        ),
    ]
    lg = detect_agents(files, [])[0]
    details = lg.evidence[0].details
    assert lg.status == EvidenceStatus.SOURCE_CONFIRMED

    all_nodes = [
        n["name"]
        for g in details["graphs"]
        for n in g["nodes"]
    ]
    # Exact branch-local nodes captured.
    assert "a" in all_nodes
    assert "b" in all_nodes
    assert "in_try_else" in all_nodes
    # Ambiguous post-branch / post-try / conditionally invalidated __init__ ops NOT attached.
    assert "ambig_if" not in all_nodes
    assert "after_try_ambig" not in all_nodes
    assert "after_cond_init" not in all_nodes
    assert details["ambiguous_constructs_count"] >= 3


def test_syntax_error_isolation_and_secret_redaction() -> None:
    proj_fixture = "sk-proj-TESTPROJ_1234-567890ABCDEF"
    groq_fixture = "gsk_TESTGROQVAL1234567890ABCDEF"

    broken = _src_file(
        "broken.py",
        f"from langgraph.graph import StateGraph\ng = StateGraph('{proj_fixture}\n",
    )
    valid = _src_file(
        "clean.py",
        "from langgraph.graph import StateGraph\n"
        "g = StateGraph(dict)\n"
        f"g.add_node('{proj_fixture}', lambda s: s)  # api_key='{groq_fixture}'\n",
    )

    # Manifest + broken file only -> CONFIGURATION_CONFIRMED with unknown source_verification.
    broken_only = {m.name: m for m in detect_agents([broken], [_dep("langgraph")])}
    bo_lg = broken_only["LangGraph Orchestrator"]
    assert bo_lg.status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert bo_lg.evidence[0].details["source_parse_errors"] == 1
    assert bo_lg.evidence[0].details["source_verification"] == "unknown"
    assert proj_fixture not in json.dumps(bo_lg.model_dump(mode="json"))

    # Broken + valid -> valid graph still confirmed and secrets absent everywhere.
    mixed = {m.name: m for m in detect_agents([broken, valid], [])}
    m_lg = mixed["LangGraph Orchestrator"]
    assert m_lg.status == EvidenceStatus.SOURCE_CONFIRMED
    assert m_lg.evidence[0].details["source_parse_errors"] == 1
    assert m_lg.evidence[0].details["nodes"][0]["name"] is None
    assert m_lg.evidence[0].details["nodes"][0]["is_dynamic"] is True
    serialized = json.dumps(m_lg.model_dump(mode="json"))
    assert proj_fixture not in serialized
    assert groq_fixture not in serialized


def test_service_integration_and_synthetic_orchestrator_graph(tmp_path: Path) -> None:
    # Synthetic reproduction of agent_engine/orchestrator/graph.py (kept untouched).
    (tmp_path / "requirements.txt").write_text("langgraph>=0.2.45\n", encoding="utf-8")
    (tmp_path / "orchestrator.py").write_text(
        "from langgraph.graph import END, START, StateGraph\n"
        "from typing import Any, TypedDict\n"
        "\n"
        "class WorkflowState(TypedDict, total=False):\n"
        "    project_id: str\n"
        "    execution_plan: list[str]\n"
        "    agent_outputs: dict[str, dict[str, Any]]\n"
        "\n"
        "class CentralOrchestrator:\n"
        "    def __init__(self) -> None:\n"
        "        self._graph = self._build_graph()\n"
        "    def _build_graph(self):\n"
        "        builder = StateGraph(WorkflowState)\n"
        "        builder.add_node('plan', self._plan_node)\n"
        "        builder.add_node('discovery_stage', self._discovery_stage_node)\n"
        "        builder.add_node('parallel_specialists', self._parallel_specialists_node)\n"
        "        builder.add_node('dependent_specialists', self._dependent_specialists_node)\n"
        "        builder.add_node('aggregate', self._aggregate_node)\n"
        "        builder.add_edge(START, 'plan')\n"
        "        builder.add_conditional_edges(\n"
        "            'plan',\n"
        "            self._route_after_plan,\n"
        "            {\n"
        "                'discovery': 'discovery_stage',\n"
        "                'dependent_only': 'dependent_specialists',\n"
        "            },\n"
        "        )\n"
        "        builder.add_edge('discovery_stage', 'parallel_specialists')\n"
        "        builder.add_edge('parallel_specialists', 'dependent_specialists')\n"
        "        builder.add_edge('dependent_specialists', 'aggregate')\n"
        "        builder.add_edge('aggregate', END)\n"
        "        return builder.compile()\n"
        "    def _route_after_plan(self, state): return 'discovery'\n"
        "    def _plan_node(self, state): return {}\n"
        "    def _discovery_stage_node(self, state): return {}\n"
        "    def _parallel_specialists_node(self, state): return {}\n"
        "    def _dependent_specialists_node(self, state): return {}\n"
        "    def _aggregate_node(self, state): return {}\n",
        encoding="utf-8",
    )
    (tmp_path / "utils.py").write_text(
        "import re\nPATTERN = re.compile(r'foo')\n",
        encoding="utf-8",
    )

    report = IntelligenceService().analyze_project("proj_b21_agent", tmp_path)
    agents = {m.name: m for m in report.agents}
    assert set(agents.keys()) == {"LangGraph Orchestrator"}
    lg = agents["LangGraph Orchestrator"]
    assert lg.status == EvidenceStatus.SOURCE_CONFIRMED
    details = lg.evidence[0].details
    assert details["graph_name"] == "builder"
    assert details["graph_kind"] == "StateGraph"
    assert details["state_schema"] == "WorkflowState"
    assert details["compiled"] is True
    assert [n["name"] for n in details["nodes"]] == [
        "plan",
        "discovery_stage",
        "parallel_specialists",
        "dependent_specialists",
        "aggregate",
    ]
    assert len(details["edges"]) == 5
    assert details["conditional_edges"][0]["path_map"] == {
        "discovery": "discovery_stage",
        "dependent_only": "dependent_specialists",
    }
    assert details["conditional_edges"][0]["router"] == "self._route_after_plan"
    assert all(":None" not in ev.source for ev in lg.evidence)
    assert any(f.category == "agent" and "LangGraph Orchestrator" in f.title for f in report.findings)
    assert not any(f.id == "proj_b21_agent:intel:no_agent" for f in report.findings)


def test_state_schema_lexical_scoping_shadowing_and_isolation() -> None:
    files = [
        # 1. Function-local TypedDict import must not leak to module scope or sibling functions.
        _src_file(
            "local_leak.py",
            "from langgraph.graph import StateGraph\n"
            "def helper():\n"
            "    from typing import TypedDict\n"
            "    class LocalOnly(TypedDict):\n"
            "        x: int\n"
            "    return LocalOnly\n"
            "class TypedDict:\n"
            "    pass\n"
            "class NotTypingState(TypedDict):\n"
            "    y: str\n"
            "g_leak = StateGraph(NotTypingState)\n",
        ),
        # 2. Locally shadowed TypedDict and Annotated (class / reassignment / deletion).
        _src_file(
            "shadowed_schema.py",
            "from typing import Annotated, TypedDict\n"
            "from langgraph.graph import StateGraph\n"
            "class TypedDict:\n"
            "    pass\n"
            "class ShadowedClass(TypedDict):\n"
            "    a: int\n"
            "g_shadow_cls = StateGraph(ShadowedClass)\n"
            "def via_del():\n"
            "    from typing import TypedDict as TD\n"
            "    del TD\n"
            "    class AfterDel(TD):\n"
            "        b: int\n"
            "    return StateGraph(AfterDel)\n"
            "def via_rebind():\n"
            "    from typing import Annotated as Ann, TypedDict as TD2\n"
            "    Ann = object\n"
            "    class WithShadowedAnn(TD2):\n"
            "        items: Ann[list[str], lambda a, b: a + b]\n"
            "    return StateGraph(WithShadowedAnn)\n",
        ),
        # 3. Two functions defining different classes both named State must not collide.
        _src_file(
            "two_states.py",
            "from typing import TypedDict\n"
            "from pydantic import BaseModel\n"
            "from langgraph.graph import StateGraph\n"
            "def build_first():\n"
            "    class State(TypedDict):\n"
            "        alpha: int\n"
            "    return StateGraph(State)\n"
            "def build_second():\n"
            "    class State(BaseModel):\n"
            "        beta: str\n"
            "    return StateGraph(State)\n",
        ),
        # 4. Module-level schema resolves from functions (including forward refs) unless shadowed.
        _src_file(
            "module_schema.py",
            "from typing import TypedDict\n"
            "from langgraph.graph import StateGraph\n"
            "def build_forward():\n"
            "    return StateGraph(ModuleState)\n"
            "class ModuleState(TypedDict):\n"
            "    step: str\n"
            "def build_after():\n"
            "    return StateGraph(ModuleState)\n"
            "def build_param_shadow(ModuleState):\n"
            "    return StateGraph(ModuleState)\n"
            "def build_class_shadow():\n"
            "    class ModuleState:\n"
            "        pass\n"
            "    return StateGraph(ModuleState)\n",
        ),
    ]

    lg = detect_agents(files, [])[0]
    details = lg.evidence[0].details
    graphs_by_file_and_line = {
        (g["file_path"], g["line_start"]): g for g in details["graphs"]
    }

    # Case 1: NotTypingState is not treated as typing.TypedDict.
    leak_graph = graphs_by_file_and_line[("local_leak.py", 11)]
    assert leak_graph["schema_details"] is None

    # Case 2: Shadowed TypedDict class / deleted alias produce no schema;
    # shadowed Annotated yields empty annotated_fields while keeping TypedDict.
    assert graphs_by_file_and_line[("shadowed_schema.py", 7)]["schema_details"] is None
    assert graphs_by_file_and_line[("shadowed_schema.py", 13)]["schema_details"] is None
    ann_schema = graphs_by_file_and_line[("shadowed_schema.py", 19)]["schema_details"]
    assert ann_schema is not None
    assert ann_schema["kind"] == "TypedDict"
    assert ann_schema["fields"] == ["items"]
    assert ann_schema["annotated_fields"] == []

    # Case 3: Distinct State classes stay isolated per graph.
    g_first = graphs_by_file_and_line[("two_states.py", 7)]
    g_second = graphs_by_file_and_line[("two_states.py", 11)]
    assert g_first["schema_details"]["kind"] == "TypedDict"
    assert g_first["schema_details"]["fields"] == ["alpha"]
    assert g_second["schema_details"]["kind"] == "BaseModel"
    assert g_second["schema_details"]["fields"] == ["beta"]

    # Case 4: Unshadowed module schema resolves (forward & after), shadowed ones do not.
    assert graphs_by_file_and_line[("module_schema.py", 4)]["schema_details"]["fields"] == ["step"]
    assert graphs_by_file_and_line[("module_schema.py", 8)]["schema_details"]["fields"] == ["step"]
    assert graphs_by_file_and_line[("module_schema.py", 10)]["schema_details"] is None
    assert graphs_by_file_and_line[("module_schema.py", 14)]["schema_details"] is None


def test_compile_checkpointer_none_false_dynamic_and_static() -> None:
    def _compile_case(src_text: str) -> tuple[dict[str, object], dict[str, object]]:
        lg = detect_agents([_src_file("cp.py", src_text)], [])[0]
        det = lg.evidence[0].details
        return det, det["graphs"][0]

    base = (
        "from langgraph.graph import StateGraph\n"
        "from langgraph.checkpoint.memory import MemorySaver\n"
        "g = StateGraph(dict)\n"
        "g.add_node('a', lambda s: s)\n"
    )

    det_none, g_none = _compile_case(base + "app = g.compile(checkpointer=None)\n")
    assert g_none["checkpointer"] is None
    assert g_none["checkpointer_dynamic"] is False
    assert det_none["dynamic_constructs_count"] == 0

    det_false, g_false = _compile_case(base + "app = g.compile(checkpointer=False)\n")
    assert g_false["checkpointer"] is None
    assert g_false["checkpointer_dynamic"] is False
    assert det_false["dynamic_constructs_count"] == 0

    det_dyn, g_dyn = _compile_case(base + "app = g.compile(checkpointer=get_saver())\n")
    assert g_dyn["checkpointer"] is None
    assert g_dyn["checkpointer_dynamic"] is True
    assert det_dyn["dynamic_constructs_count"] == 1

    det_static, g_static = _compile_case(base + "app = g.compile(checkpointer=MemorySaver())\n")
    assert g_static["checkpointer"] == "MemorySaver"
    assert g_static["checkpointer_dynamic"] is False
    assert det_static["dynamic_constructs_count"] == 0


def test_graph_aliasing_chaining_compile_invalidation_and_keyword_args() -> None:
    src = _src_file(
        "patterns.py",
        "from langgraph.graph import END, START, StateGraph\n"
        "def fn(s): return s\n"
        "def router(s): return 'ok'\n"
        "# Aliasing + keyword forms + partial dynamic path_map\n"
        "graph = StateGraph(dict)\n"
        "alias = graph\n"
        "alias.add_node(node='via_alias', action=fn)\n"
        "alias.add_edge(start_key=START, end_key='via_alias')\n"
        "alias.add_conditional_edges('via_alias', router, {'ok': END, dyn_key: 'via_alias'})\n"
        "# Chained builder calls\n"
        "app = StateGraph(dict).add_node('chained', fn).add_edge(START, 'chained').add_edge('chained', END).compile()\n"
        "# Reassigning builder to compiled runnable invalidates builder binding\n"
        "g2 = StateGraph(dict)\n"
        "g2.add_node('before_compile', fn)\n"
        "g2 = g2.compile()\n"
        "g2.add_node('after_compile', fn)\n",
    )
    lg = detect_agents([src], [])[0]
    det = lg.evidence[0].details
    assert len(det["graphs"]) == 3

    g_alias, g_chain, g_reassigned = det["graphs"]
    assert g_alias["graph_name"] == "graph"
    assert [n["name"] for n in g_alias["nodes"]] == ["via_alias"]
    assert [(e["source"], e["target"]) for e in g_alias["edges"]] == [("START", "via_alias")]
    assert g_alias["conditional_edges"][0]["path_map"] == {"ok": "END"}
    assert g_alias["conditional_edges"][0]["path_map_unresolved"] is True

    assert [n["name"] for n in g_chain["nodes"]] == ["chained"]
    assert [(e["source"], e["target"]) for e in g_chain["edges"]] == [
        ("START", "chained"),
        ("chained", "END"),
    ]
    assert g_chain["compiled"] is True

    assert g_reassigned["compiled"] is True
    assert [n["name"] for n in g_reassigned["nodes"]] == ["before_compile"]


def test_codelens_base_agent_module_alias() -> None:
    src = _src_file(
        "aliased_mod.py",
        "import shared.contracts.agent_interface as iface\n"
        "class S(iface.BaseAgent):\n"
        "    pass\n",
    )
    matches = {m.name: m for m in detect_agents([src], [])}
    assert set(matches.keys()) == {"CodeLens BaseAgent Specialist"}
    ba = matches["CodeLens BaseAgent Specialist"]
    assert ba.status == EvidenceStatus.SOURCE_CONFIRMED
    assert ba.evidence[0].details["subclasses"] == [
        {"class_name": "S", "file_path": "aliased_mod.py", "line_start": 2}
    ]


# ---------------------------------------------------------------------------
# Phase B2.2 — CrewAI & AutoGen discovery tests
# ---------------------------------------------------------------------------


def test_crewai_construction_aliases_process_decorators_and_no_prompt_leak() -> None:
    desc_sentinel = "CONFIDENTIAL_TASK_DESCRIPTION_999"
    goal_sentinel = "CONFIDENTIAL_AGENT_GOAL_888"
    backstory_sentinel = "CONFIDENTIAL_BACKSTORY_777"
    src = _src_file(
        "crew_app.py",
        "from crewai import Agent as CrewAgent, Crew as C, Process as Proc, Task as T\n"
        "from crewai.project import CrewBase, agent, crew, llm, task, tool\n"
        "\n"
        "@CrewBase\n"
        "class ResearchCrew:\n"
        "    @llm\n"
        "    def primary_llm(self):\n"
        "        return None\n"
        "    @tool\n"
        "    def search_tool(self):\n"
        "        return None\n"
        "    @agent\n"
        "    def researcher(self):\n"
        f"        return CrewAgent(role='Analyst', goal='{goal_sentinel}', backstory='{backstory_sentinel}')\n"
        "    @task\n"
        "    def research_task(self):\n"
        f"        return T(description='{desc_sentinel}', expected_output='report')\n"
        "    @crew\n"
        "    def assemble(self):\n"
        "        return C(agents=[], tasks=[], process=Proc.hierarchical)\n"
        "\n"
        "def run():\n"
        "    c = C(agents=[], tasks=[], process=Proc.sequential)\n"
        "    alias = c\n"
        "    alias.kickoff()\n"
        "    C(agents=[], tasks=[], process=Proc.sequential).kickoff_async()\n",
    )

    matches = {m.name: m for m in detect_agents([src], [_dep("crewai"), _dep("crewai-tools")])}
    assert set(matches.keys()) == {"CrewAI"}
    crew_match = matches["CrewAI"]
    assert crew_match.status == EvidenceStatus.SOURCE_CONFIRMED
    assert crew_match.category == "ai_agent_framework"
    det = crew_match.evidence[0].details
    assert det["framework"] == "crewai"
    assert det["agent_types"] == ["Agent"]
    assert det["agent_count"] == 1
    assert det["task_count"] == 1
    assert det["crew_count"] == 3
    assert det["kickoff_count"] == 2
    assert det["crew_base_count"] == 1
    assert det["decorated_agent_count"] == 1
    assert det["decorated_task_count"] == 1
    assert det["decorated_crew_count"] == 1
    assert det["decorated_llm_count"] == 1
    assert det["decorated_tool_count"] == 1
    assert det["process_types"] == ["hierarchical", "sequential"]
    assert det["related_packages"] == ["crewai-tools"]
    assert det["crew_bases"] == [
        {
            "class_name": "ResearchCrew",
            "file_path": "crew_app.py",
            "line_start": 4,
            "decorated_agents": ["researcher"],
            "decorated_tasks": ["research_task"],
            "decorated_crews": ["assemble"],
            "decorated_llms": ["primary_llm"],
            "decorated_tools": ["search_tool"],
            "decorated_truncated": False,
        }
    ]
    # Full serialized TechnologyMatch (including snippets and details) must exclude free text.
    serialized_crew = json.dumps(crew_match.model_dump(mode="json"))
    assert desc_sentinel not in serialized_crew
    assert goal_sentinel not in serialized_crew
    assert backstory_sentinel not in serialized_crew
    assert all(ev.snippet is None for ev in crew_match.evidence if ev.collector == "agent_detector" and ev.details.get("evidence_kind") != "manifest")


def test_crewai_manifest_import_confidence_and_crewai_tools_not_standalone() -> None:
    # crewai-tools alone must NOT create a standalone CrewAI match.
    assert detect_agents([], [_dep("crewai-tools")]) == []

    # Manifest-only crewai -> CONFIGURATION_CONFIRMED.
    manifest_matches = {m.name: m for m in detect_agents([], [_dep("crewai")])}
    assert set(manifest_matches.keys()) == {"CrewAI"}
    assert manifest_matches["CrewAI"].status == EvidenceStatus.CONFIGURATION_CONFIRMED

    # Import-only crewai -> INFERRED.
    imp_src = _src_file("crew_imp.py", "from crewai import Agent, Task, Crew\n")
    imp_matches = {m.name: m for m in detect_agents([imp_src], [_dep("crewai")])}
    assert imp_matches["CrewAI"].status == EvidenceStatus.INFERRED
    assert imp_matches["CrewAI"].evidence[0].details["agent_count"] == 0


def test_autogen_v04_agentchat_teams_and_core_subclasses_decorators() -> None:
    stop_sentinel = "STOP_PHRASE_SECRET_456"
    agentchat_src = _src_file(
        "ag_chat.py",
        "from autogen_agentchat.agents import (\n"
        "    AssistantAgent,\n"
        "    UserProxyAgent,\n"
        "    CodeExecutorAgent,\n"
        ")\n"
        "from autogen_agentchat.teams import RoundRobinGroupChat, SelectorGroupChat\n"
        "from autogen_agentchat.conditions import MaxMessageTermination, TextMentionTermination\n"
        "\n"
        "a1 = AssistantAgent('assistant', model_client=None)\n"
        "u1 = UserProxyAgent('user')\n"
        f"term = TextMentionTermination('{stop_sentinel}') | MaxMessageTermination(10)\n"
        "team1 = RoundRobinGroupChat([a1, u1], termination_condition=term)\n"
        "team2 = SelectorGroupChat([a1, u1], model_client=None)\n"
        "team1.run()\n",
    )
    core_src = _src_file(
        "ag_core.py",
        "from autogen_core import (\n"
        "    BaseAgent as AGBase,\n"
        "    RoutedAgent,\n"
        "    SingleThreadedAgentRuntime,\n"
        "    default_subscription,\n"
        "    message_handler,\n"
        "    type_subscription,\n"
        ")\n"
        "\n"
        "@default_subscription\n"
        "class Worker(RoutedAgent):\n"
        "    @message_handler\n"
        "    async def handle(self, message, ctx):\n"
        "        return None\n"
        "\n"
        "@type_subscription(topic_type='jobs')\n"
        "class OtherWorker(AGBase):\n"
        "    pass\n"
        "\n"
        "rt = SingleThreadedAgentRuntime()\n"
        "rt.start()\n",
    )

    matches = {m.name: m for m in detect_agents([agentchat_src, core_src], [])}
    # Crucial: autogen_core.BaseAgent must NOT trigger CodeLens BaseAgent Specialist!
    assert set(matches.keys()) == {"AutoGen"}
    ag = matches["AutoGen"]
    assert ag.status == EvidenceStatus.SOURCE_CONFIRMED
    assert ag.category == "ai_agent_framework"
    det = ag.evidence[0].details
    assert det["framework"] == "autogen"
    assert det["api_generation"] == "v0_4_plus"
    assert det["api_generations"] == ["v0_4_plus"]
    assert det["agent_count"] == 2
    assert det["team_count"] == 2
    assert det["runtime_count"] == 1
    assert det["subclass_count"] == 2
    assert det["decorator_count"] == 3
    assert set(det["decorator_names"]) == {
        "default_subscription",
        "message_handler",
        "type_subscription",
    }
    assert set(det["team_types"]) == {"RoundRobinGroupChat", "SelectorGroupChat"}
    assert set(det["termination_types"]) == {"MaxMessageTermination", "TextMentionTermination"}
    assert {s["class_name"] for s in det["subclasses"]} == {"Worker", "OtherWorker"}
    assert det["teams"][0]["participants"] == [
        {"var": "a1", "agent_type": "AssistantAgent"},
        {"var": "u1", "agent_type": "UserProxyAgent"},
    ]
    assert det["teams"][0]["termination_types"] == [
        "MaxMessageTermination",
        "TextMentionTermination",
    ]
    assert stop_sentinel not in json.dumps(ag.model_dump(mode="json"))


def test_autogen_v02_legacy_mixed_generations_and_module_aliases() -> None:
    v02_src = _src_file(
        "legacy_ag.py",
        "import autogen\n"
        "from autogen.agentchat import GroupChat, GroupChatManager\n"
        "assistant = autogen.AssistantAgent('a')\n"
        "user = autogen.UserProxyAgent('u')\n"
        "assistant.initiate_chat(user, message='hi')\n"
        "gc = GroupChat(agents=[assistant, user])\n"
        "mgr = GroupChatManager(groupchat=gc)\n",
    )
    v04_src = _src_file(
        "modern_ag.py",
        "import autogen_agentchat.agents as ag_agents\n"
        "bot = ag_agents.AssistantAgent('bot', model_client=None)\n",
    )

    # Legacy-only -> api_generation == v0_2.
    v02_only = {m.name: m for m in detect_agents([v02_src], [])}
    assert set(v02_only.keys()) == {"AutoGen"}
    det_v02 = v02_only["AutoGen"].evidence[0].details
    assert det_v02["api_generation"] == "v0_2"
    assert det_v02["team_count"] == 2
    assert set(det_v02["team_types"]) == {"GroupChat", "GroupChatManager"}

    # Both v0.2 and v0.4+ -> single AutoGen match with api_generation == mixed.
    mixed = {m.name: m for m in detect_agents([v02_src, v04_src], [])}
    assert set(mixed.keys()) == {"AutoGen"}
    det_mixed = mixed["AutoGen"].evidence[0].details
    assert det_mixed["api_generation"] == "mixed"
    assert det_mixed["api_generations"] == ["v0_2", "v0_4_plus"]
    assert det_mixed["agent_count"] == 3


def test_autogen_manifest_import_and_ext_only_confidence() -> None:
    # Bare `autogen` package name must NOT produce a match.
    assert detect_agents([], [_dep("autogen")]) == []

    # Legacy pyautogen manifest-only -> CONFIGURATION_CONFIRMED (v0_2).
    v02_m = {m.name: m for m in detect_agents([], [_dep("pyautogen")])}
    assert v02_m["AutoGen"].status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert v02_m["AutoGen"].evidence[0].details["api_generation"] == "v0_2"

    # Modern autogen-agentchat manifest-only -> CONFIGURATION_CONFIRMED (v0_4_plus).
    v04_m = {m.name: m for m in detect_agents([], [_dep("autogen-agentchat")])}
    assert v04_m["AutoGen"].status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert v04_m["AutoGen"].evidence[0].details["api_generation"] == "v0_4_plus"

    # autogen_ext model-client import AND instantiation must NOT become SOURCE_CONFIRMED.
    ext_src = _src_file(
        "ext_only.py",
        "from autogen_ext.models.openai import OpenAIChatCompletionClient\n"
        "client = OpenAIChatCompletionClient(model='gpt-4o')\n",
    )
    ext_m = {m.name: m for m in detect_agents([ext_src], [_dep("autogen-ext")])}
    assert ext_m["AutoGen"].status == EvidenceStatus.INFERRED
    assert ext_m["AutoGen"].evidence[0].details["ext_imports"] == ["autogen_ext.models.openai"]


def test_crewai_and_autogen_false_positive_protection() -> None:
    files = [
        _src_file(
            "fake_crewai.py",
            "class Agent: pass\n"
            "class Task: pass\n"
            "class Crew: pass\n"
            "class Process:\n"
            "    sequential = 'seq'\n"
            "def CrewBase(cls): return cls\n"
            "def agent(fn): return fn\n"
            "@CrewBase\n"
            "class Fake:\n"
            "    @agent\n"
            "    def run(self): return Agent()\n"
            "c = Crew(process=Process.sequential)\n"
            "t = Task()\n",
        ),
        _src_file(
            "fake_autogen.py",
            "import autogen\n"
            "autogen.generate_schema()\n"
            "from autogen import unrelated_helper\n"
            "unrelated_helper()\n"
            "class AssistantAgent: pass\n"
            "def message_handler(fn): return fn\n"
            "@message_handler\n"
            "def handle(): return AssistantAgent()\n",
        ),
        _src_file(
            "shadowed_aliases.py",
            "from crewai import Agent\n"
            "from autogen_agentchat.agents import AssistantAgent\n"
            "def f(Agent, AssistantAgent):\n"
            "    return Agent(), AssistantAgent()\n"
            "class Agent: pass\n"
            "AssistantAgent = object\n"
            "x = Agent()\n"
            "y = AssistantAgent()\n",
        ),
        _src_file(
            "comments_and_strings.py",
            '"""from crewai import Crew; Crew(); from autogen_agentchat.agents import AssistantAgent"""\n'
            "# from crewai import Agent\n"
            "MSG = 'RoundRobinGroupChat([a1])'\n",
        ),
        _src_file(
            "other_frameworks_only.py",
            "from langgraph.graph import StateGraph\n"
            "from langchain.agents import AgentExecutor\n"
            "g = StateGraph(dict)\n"
            "ex = AgentExecutor(agent=None, tools=[])\n",
        ),
        _src_file(
            "broken_syntax.py",
            "from crewai import Crew\n"
            "from autogen_agentchat.agents import AssistantAgent\n"
            "c = Crew(agents=[\n",
        ),
    ]

    matches = {m.name: m for m in detect_agents(files, [])}
    # Only LangGraph & LangChain confirmed; shadowed imports stay INFERRED at most (never SOURCE_CONFIRMED).
    assert matches["LangGraph Orchestrator"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert matches["LangChain AgentExecutor"].status == EvidenceStatus.SOURCE_CONFIRMED
    assert matches["CrewAI"].status == EvidenceStatus.INFERRED
    assert matches["CrewAI"].evidence[0].details["source_parse_errors"] == 1
    assert matches["CrewAI"].evidence[0].details["source_verification"] == "unknown"
    assert matches["AutoGen"].status == EvidenceStatus.INFERRED
    assert matches["AutoGen"].evidence[0].details["source_parse_errors"] == 1
    assert matches["AutoGen"].evidence[0].details["source_verification"] == "unknown"

    # Without shadowed imports, fake classes and unrelated `import autogen` return empty.
    assert detect_agents(files[:2] + files[3:4], []) == []


def test_service_integration_distinct_matches_langgraph_crewai_autogen(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text(
        "langgraph>=0.2.45\ncrewai>=0.80.0\nautogen-agentchat>=0.4.0\n",
        encoding="utf-8",
    )
    (tmp_path / "graph.py").write_text(
        "from langgraph.graph import END, START, StateGraph\n"
        "g = StateGraph(dict)\n"
        "g.add_node('step', lambda s: s)\n"
        "g.add_edge(START, 'step')\n"
        "g.add_edge('step', END)\n"
        "app = g.compile()\n",
        encoding="utf-8",
    )
    (tmp_path / "crew.py").write_text(
        "from crewai import Agent, Crew, Process, Task\n"
        "a = Agent(role='r', goal='g', backstory='b')\n"
        "t = Task(description='d', expected_output='e')\n"
        "c = Crew(agents=[a], tasks=[t], process=Process.sequential)\n",
        encoding="utf-8",
    )
    (tmp_path / "ag.py").write_text(
        "from autogen_agentchat.agents import AssistantAgent\n"
        "from autogen_agentchat.teams import RoundRobinGroupChat\n"
        "bot = AssistantAgent('bot', model_client=None)\n"
        "team = RoundRobinGroupChat([bot])\n",
        encoding="utf-8",
    )

    report = IntelligenceService().analyze_project("proj_b22_multi", tmp_path)
    agents = {m.name: m for m in report.agents}
    assert set(agents.keys()) == {"LangGraph Orchestrator", "CrewAI", "AutoGen"}
    for match in agents.values():
        assert match.status == EvidenceStatus.SOURCE_CONFIRMED
        assert all(":None" not in ev.source for ev in match.evidence)
    assert not any(f.id == "proj_b22_multi:intel:no_agent" for f in report.findings)


def test_crewai_and_autogen_full_serialized_snippet_and_secret_non_leakage() -> None:
    role_sentinel = "CONFIDENTIAL_ROLE_ALPHA_111"
    goal_sentinel = "CONFIDENTIAL_GOAL_BETA_222"
    backstory_sentinel = "CONFIDENTIAL_BACKSTORY_GAMMA_333"
    desc_sentinel = "CONFIDENTIAL_DESC_DELTA_444"
    expected_sentinel = "CONFIDENTIAL_EXPECTED_EPSILON_555"
    stop_sentinel = "CONFIDENTIAL_STOP_PHRASE_ZETA_666"
    proj_fixture = "sk-proj-TESTPROJ_1234-567890ABCDEF"
    groq_fixture = "gsk_TESTGROQVAL1234567890ABCDEF"
    config_fixture = "samplevalue98765"

    files = [
        _src_file(
            "crew_single_and_multi.py",
            "from crewai import Agent, Crew, Process, Task\n"
            f"a1 = Agent(role='{role_sentinel}', goal='{goal_sentinel}', backstory='{backstory_sentinel}', api_key='{proj_fixture}')\n"
            "t1 = Task(\n"
            f"    description='{desc_sentinel}',\n"
            f"    expected_output='{expected_sentinel}',\n"
            f"    config='password={config_fixture}',\n"
            ")\n"
            f"c1 = Crew(agents=[a1], tasks=[t1], process=Process.sequential)  # {groq_fixture}\n",
        ),
        _src_file(
            "autogen_sensitive.py",
            "from autogen_agentchat.agents import AssistantAgent\n"
            "from autogen_agentchat.conditions import TextMentionTermination\n"
            "from autogen_agentchat.teams import RoundRobinGroupChat\n"
            f"bot = AssistantAgent('bot', system_message='{goal_sentinel}', api_key='{groq_fixture}')\n"
            f"term = TextMentionTermination('{stop_sentinel}')\n"
            f"team = RoundRobinGroupChat([bot], termination_condition=term)  # password={config_fixture}\n",
        ),
    ]

    matches = {m.name: m for m in detect_agents(files, [])}
    assert set(matches.keys()) == {"CrewAI", "AutoGen"}
    forbidden = (
        role_sentinel,
        goal_sentinel,
        backstory_sentinel,
        desc_sentinel,
        expected_sentinel,
        stop_sentinel,
        proj_fixture,
        groq_fixture,
        config_fixture,
    )
    for match in matches.values():
        assert match.status == EvidenceStatus.SOURCE_CONFIRMED
        assert all(ev.snippet is None for ev in match.evidence)
        assert all(ev.file_path is not None and ev.line_start is not None for ev in match.evidence)
        serialized = json.dumps(match.model_dump(mode="json"))
        for sentinel in forbidden:
            assert sentinel not in serialized


def test_autogen_termination_composition_operators_invalidation_and_multi_team() -> None:
    files = [
        _src_file(
            "term_inline.py",
            "from autogen_agentchat.agents import AssistantAgent\n"
            "from autogen_agentchat.conditions import MaxMessageTermination, TextMentionTermination\n"
            "from autogen_agentchat.teams import RoundRobinGroupChat\n"
            "a = AssistantAgent('a', model_client=None)\n"
            "t = RoundRobinGroupChat(\n"
            "    [a],\n"
            "    termination_condition=TextMentionTermination('STOP') | MaxMessageTermination(5),\n"
            ")\n",
        ),
        _src_file(
            "term_var_and_amp.py",
            "from autogen_agentchat.agents import AssistantAgent\n"
            "from autogen_agentchat.conditions import (\n"
            "    MaxMessageTermination,\n"
            "    StopMessageTermination,\n"
            "    TextMentionTermination,\n"
            "    TokenUsageTermination,\n"
            ")\n"
            "from autogen_agentchat.teams import RoundRobinGroupChat, SelectorGroupChat\n"
            "a = AssistantAgent('a', model_client=None)\n"
            "term_or = TextMentionTermination('STOP') | MaxMessageTermination(10)\n"
            "team_or = RoundRobinGroupChat([a], termination_condition=term_or)\n"
            "term_and = TokenUsageTermination(100) & StopMessageTermination()\n"
            "team_and = SelectorGroupChat([a], model_client=None, termination_condition=term_and)\n"
            "del term_or\n"
            "team_after_del = RoundRobinGroupChat([a], termination_condition=term_or)\n"
            "term_and = object()\n"
            "team_after_rebind = RoundRobinGroupChat([a], termination_condition=term_and)\n",
        ),
        _src_file(
            "term_non_autogen.py",
            "from autogen_agentchat.agents import AssistantAgent\n"
            "from autogen_agentchat.teams import RoundRobinGroupChat\n"
            "a = AssistantAgent('a', model_client=None)\n"
            "flags = {'x': 1} | {'y': 2}\n"
            "team_plain = RoundRobinGroupChat([a], termination_condition=flags)\n",
        ),
        _src_file(
            "term_branch_ambig.py",
            "from autogen_agentchat.agents import AssistantAgent\n"
            "from autogen_agentchat.conditions import MaxMessageTermination, TextMentionTermination\n"
            "from autogen_agentchat.teams import RoundRobinGroupChat\n"
            "def build(flag: bool):\n"
            "    a = AssistantAgent('a', model_client=None)\n"
            "    if flag:\n"
            "        term = TextMentionTermination('S') | MaxMessageTermination(3)\n"
            "    else:\n"
            "        term = MaxMessageTermination(9)\n"
            "    return RoundRobinGroupChat([a], termination_condition=term)\n",
        ),
    ]

    # Inline check individually.
    inline_det = detect_agents([files[0]], [])[0].evidence[0].details
    assert inline_det["teams"][0]["termination_types"] == [
        "MaxMessageTermination",
        "TextMentionTermination",
    ]

    # Variable-held |, &, deletion, reassignment, and multi-team isolation.
    var_det = detect_agents([files[1]], [])[0].evidence[0].details
    assert var_det["teams"][0]["termination_types"] == [
        "MaxMessageTermination",
        "TextMentionTermination",
    ]
    assert var_det["teams"][1]["termination_types"] == [
        "StopMessageTermination",
        "TokenUsageTermination",
    ]
    assert var_det["teams"][2]["termination_types"] == []
    assert var_det["teams"][3]["termination_types"] == []
    assert var_det["termination_types"] == [
        "MaxMessageTermination",
        "StopMessageTermination",
        "TextMentionTermination",
        "TokenUsageTermination",
    ]

    # Non-AutoGen `|` creates no termination metadata.
    non_ag_det = detect_agents([files[2]], [])[0].evidence[0].details
    assert non_ag_det["teams"][0]["termination_types"] == []
    assert non_ag_det["termination_types"] == []

    # Conflicting branch bindings do not guess a termination composition.
    branch_det = detect_agents([files[3]], [])[0].evidence[0].details
    assert branch_det["teams"][0]["termination_types"] == []
