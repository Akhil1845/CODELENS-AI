"""Focused CrewAI and AutoGen (v0.2 and v0.4+) AST discovery helpers (Phase B2.2).

Designed to plug into the single-pass ``_PythonAgentAnalyzer`` in
``python_analyzer.py`` without duplicating AST parsing or lexical-scope logic.
Never executes uploaded repository code or captures prompts, task descriptions,
goals, backstories, or secret-bearing free text in metadata.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import Any

from intelligence.discovery.agents.scope import (
    ModuleBinding,
    SymbolBinding,
    VarBinding,
    dotted_name,
)
from intelligence.evidence.collector import make_line_evidence
from intelligence.repository.scanner import ScannedFile
from shared.enums import EvidenceStatus

MAX_TRACKED_CREW_BASES = 20
MAX_TRACKED_TEAMS = 30
MAX_TRACKED_SUBCLASSES = 30
MAX_PARTICIPANTS_PER_TEAM = 20
MAX_TRACKED_TYPES = 20

# Internal framework tags stored in ScopeStack bindings (all map to public match IDs).
CREWAI_FW = "crewai"
AUTOGEN_V04_AGENTCHAT_FW = "autogen_v0_4_agentchat"
AUTOGEN_V04_CORE_FW = "autogen_v0_4_core"
AUTOGEN_V04_EXT_FW = "autogen_v0_4_ext"
AUTOGEN_V02_FW = "autogen_v0_2"

AUTOGEN_INTERNAL_FWS: frozenset[str] = frozenset(
    {
        AUTOGEN_V04_AGENTCHAT_FW,
        AUTOGEN_V04_CORE_FW,
        AUTOGEN_V04_EXT_FW,
        AUTOGEN_V02_FW,
    }
)

# CrewAI verified symbols
_CREWAI_CORE_CLASSES: frozenset[str] = frozenset({"Agent", "Task", "Crew"})
_CREWAI_CORE_SYMBOLS: frozenset[str] = _CREWAI_CORE_CLASSES | frozenset({"Process"})
_CREWAI_PROCESS_VALUES: frozenset[str] = frozenset({"sequential", "hierarchical"})
_CREWAI_PROJECT_DECORATORS: frozenset[str] = frozenset(
    {"CrewBase", "agent", "task", "crew", "llm", "tool"}
)
_CREWAI_KICKOFF_METHODS: frozenset[str] = frozenset(
    {"kickoff", "kickoff_async", "kickoff_for_each", "kickoff_for_each_async"}
)
_CREWAI_SUBMODULES: frozenset[str] = frozenset({"agent", "task", "crew", "process", "project"})

# AutoGen v0.4+ AgentChat verified symbols
_AG_V04_AGENTS: frozenset[str] = frozenset(
    {
        "AssistantAgent",
        "BaseChatAgent",
        "UserProxyAgent",
        "CodeExecutorAgent",
        "SocietyOfMindAgent",
        "MessageFilterAgent",
    }
)
_AG_V04_TEAMS: frozenset[str] = frozenset(
    {
        "RoundRobinGroupChat",
        "SelectorGroupChat",
        "MagenticOneGroupChat",
        "Swarm",
    }
)
_AG_V04_CONDITIONS: frozenset[str] = frozenset(
    {
        "TextMentionTermination",
        "MaxMessageTermination",
        "TokenUsageTermination",
        "TimeoutTermination",
        "HandoffTermination",
        "StopMessageTermination",
        "SourceMatchTermination",
        "ExternalTermination",
        "FunctionalTermination",
        "TextMessageTermination",
    }
)
_AG_V04_TEAM_METHODS: frozenset[str] = frozenset({"run", "run_stream"})

# AutoGen v0.4+ Core verified symbols
_AG_V04_CORE_AGENT_CLASSES: frozenset[str] = frozenset({"RoutedAgent", "BaseAgent"})
_AG_V04_CORE_RUNTIME_CLASSES: frozenset[str] = frozenset(
    {"AgentRuntime", "SingleThreadedAgentRuntime"}
)
_AG_V04_CORE_DECORATORS: frozenset[str] = frozenset(
    {"message_handler", "default_subscription", "type_subscription"}
)
_AG_V04_CORE_SUBMODULES: frozenset[str] = frozenset(
    {"models", "model_context", "tools", "tool_agent", "code_executor", "memory", "components"}
)
_AG_V04_CORE_RUNTIME_METHODS: frozenset[str] = frozenset(
    {"register", "register_factory", "start", "stop", "send_message", "publish_message"}
)

# Legacy AutoGen v0.2 verified symbols
_AG_V02_AGENTS: frozenset[str] = frozenset({"AssistantAgent", "UserProxyAgent", "ConversableAgent"})
_AG_V02_TEAMS: frozenset[str] = frozenset({"GroupChat", "GroupChatManager"})
_AG_V02_SYMBOLS: frozenset[str] = _AG_V02_AGENTS | _AG_V02_TEAMS
_AG_V02_CHAT_METHODS: frozenset[str] = frozenset({"initiate_chat", "a_initiate_chat"})


def _is_termination_symbol(sym: str) -> bool:
    return sym in _AG_V04_CONDITIONS or (
        len(sym) > 11 and sym.endswith("Termination") and sym[0].isupper()
    )


def public_framework_id(internal_fw: str) -> str | None:
    """Map an internal CrewAI/AutoGen binding tag to its public accumulator key."""
    if internal_fw == CREWAI_FW:
        return "crewai"
    if internal_fw in AUTOGEN_INTERNAL_FWS:
        return "autogen"
    return None


def api_generation_for_internal(internal_fw: str) -> str | None:
    if internal_fw == AUTOGEN_V02_FW:
        return "v0_2"
    if internal_fw in {AUTOGEN_V04_AGENTCHAT_FW, AUTOGEN_V04_CORE_FW, AUTOGEN_V04_EXT_FW}:
        return "v0_4_plus"
    return None


@dataclass
class CrewBaseRecord:
    class_name: str
    file_path: str
    line_start: int | None
    decorated_agents: list[str] = field(default_factory=list)
    decorated_tasks: list[str] = field(default_factory=list)
    decorated_crews: list[str] = field(default_factory=list)
    decorated_llms: list[str] = field(default_factory=list)
    decorated_tools: list[str] = field(default_factory=list)
    decorated_truncated: bool = False


@dataclass
class CrewAIData:
    """Bounded CrewAI structural metadata (never stores prompts or descriptions)."""

    agent_count: int = 0
    task_count: int = 0
    crew_count: int = 0
    kickoff_count: int = 0
    crew_base_count: int = 0
    decorated_agent_count: int = 0
    decorated_task_count: int = 0
    decorated_crew_count: int = 0
    decorated_llm_count: int = 0
    decorated_tool_count: int = 0
    process_types: set[str] = field(default_factory=set)
    crew_bases: list[CrewBaseRecord] = field(default_factory=list)
    agent_types: set[str] = field(default_factory=set)
    crew_bases_truncated: bool = False
    related_packages: set[str] = field(default_factory=set)


@dataclass
class AutoGenData:
    """Bounded AutoGen v0.2 and v0.4+ structural metadata."""

    api_generations: set[str] = field(default_factory=set)
    agent_count: int = 0
    team_count: int = 0
    runtime_count: int = 0
    subclass_count: int = 0
    decorator_count: int = 0
    agent_types: set[str] = field(default_factory=set)
    team_types: set[str] = field(default_factory=set)
    termination_types: set[str] = field(default_factory=set)
    decorator_names: set[str] = field(default_factory=set)
    teams: list[dict[str, Any]] = field(default_factory=list)
    subclasses: list[dict[str, Any]] = field(default_factory=list)
    ext_imports: list[str] = field(default_factory=list)
    teams_truncated: bool = False
    subclasses_truncated: bool = False
    types_truncated: bool = False
    manifest_generations: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class ImportMatch:
    """Result of classifying an import for CrewAI or AutoGen."""

    internal_fw: str
    is_submodule: bool = False
    emit_evidence: bool = True
    confidence: float = 0.8
    evidence_kind: str = "import"


def match_crewai_autogen_import(
    module_name: str, symbol_name: str | None
) -> ImportMatch | None:
    """Match an import statement against verified CrewAI and AutoGen modules/symbols."""
    # --- CrewAI ---
    if module_name == "crewai":
        if symbol_name is None:
            return ImportMatch(internal_fw=CREWAI_FW, is_submodule=True)
        if symbol_name in _CREWAI_SUBMODULES:
            return ImportMatch(internal_fw=CREWAI_FW, is_submodule=True)
        if symbol_name in _CREWAI_CORE_SYMBOLS:
            return ImportMatch(internal_fw=CREWAI_FW)
        return None
    if module_name in {"crewai.agent", "crewai.task", "crewai.crew", "crewai.process"}:
        if symbol_name is None:
            return ImportMatch(internal_fw=CREWAI_FW, is_submodule=True)
        if symbol_name in _CREWAI_CORE_SYMBOLS:
            return ImportMatch(internal_fw=CREWAI_FW)
        return None
    if module_name == "crewai.project" or module_name.startswith("crewai.project."):
        if symbol_name is None:
            return ImportMatch(internal_fw=CREWAI_FW, is_submodule=True)
        if symbol_name in _CREWAI_PROJECT_DECORATORS:
            return ImportMatch(internal_fw=CREWAI_FW)
        return None

    # --- AutoGen v0.4+ AgentChat ---
    if module_name == "autogen_agentchat":
        if symbol_name is None:
            return ImportMatch(internal_fw=AUTOGEN_V04_AGENTCHAT_FW, is_submodule=True)
        if symbol_name in {"agents", "teams", "conditions", "messages"}:
            return ImportMatch(internal_fw=AUTOGEN_V04_AGENTCHAT_FW, is_submodule=True)
        return None
    if module_name == "autogen_agentchat.agents" or module_name.startswith(
        "autogen_agentchat.agents."
    ):
        if symbol_name is None:
            return ImportMatch(internal_fw=AUTOGEN_V04_AGENTCHAT_FW, is_submodule=True)
        if symbol_name in _AG_V04_AGENTS:
            return ImportMatch(internal_fw=AUTOGEN_V04_AGENTCHAT_FW)
        return None
    if module_name == "autogen_agentchat.teams" or module_name.startswith(
        "autogen_agentchat.teams."
    ):
        if symbol_name is None:
            return ImportMatch(internal_fw=AUTOGEN_V04_AGENTCHAT_FW, is_submodule=True)
        if symbol_name in _AG_V04_TEAMS:
            return ImportMatch(internal_fw=AUTOGEN_V04_AGENTCHAT_FW)
        return None
    if module_name == "autogen_agentchat.conditions" or module_name.startswith(
        "autogen_agentchat.conditions."
    ):
        if symbol_name is None:
            return ImportMatch(internal_fw=AUTOGEN_V04_AGENTCHAT_FW, is_submodule=True)
        if _is_termination_symbol(symbol_name):
            return ImportMatch(internal_fw=AUTOGEN_V04_AGENTCHAT_FW)
        return None
    if module_name == "autogen_agentchat.messages" or module_name.startswith(
        "autogen_agentchat.messages."
    ):
        return ImportMatch(
            internal_fw=AUTOGEN_V04_AGENTCHAT_FW,
            is_submodule=(symbol_name is None),
            confidence=0.7,
            evidence_kind="messages_import",
        )

    # --- AutoGen v0.4+ Core ---
    if module_name == "autogen_core" or module_name.startswith("autogen_core."):
        if symbol_name is None:
            return ImportMatch(internal_fw=AUTOGEN_V04_CORE_FW, is_submodule=True)
        if symbol_name in (
            _AG_V04_CORE_AGENT_CLASSES | _AG_V04_CORE_RUNTIME_CLASSES | _AG_V04_CORE_DECORATORS
        ):
            return ImportMatch(internal_fw=AUTOGEN_V04_CORE_FW)
        if module_name == "autogen_core" and symbol_name in _AG_V04_CORE_SUBMODULES:
            return ImportMatch(internal_fw=AUTOGEN_V04_CORE_FW, is_submodule=True)
        return None

    # --- AutoGen v0.4+ Ext (import/inferred only — never sole SOURCE_CONFIRMED proof) ---
    if module_name == "autogen_ext" or module_name.startswith("autogen_ext."):
        return ImportMatch(
            internal_fw=AUTOGEN_V04_EXT_FW,
            is_submodule=(symbol_name is None),
            confidence=0.65,
            evidence_kind="ext_import",
        )

    # --- Legacy AutoGen v0.2 ---
    # Do NOT emit import evidence for bare `import autogen` without a verified symbol/call.
    if module_name == "autogen":
        if symbol_name is None:
            return ImportMatch(
                internal_fw=AUTOGEN_V02_FW,
                is_submodule=True,
                emit_evidence=False,
            )
        if symbol_name == "agentchat":
            return ImportMatch(internal_fw=AUTOGEN_V02_FW, is_submodule=True)
        if symbol_name in _AG_V02_SYMBOLS:
            return ImportMatch(internal_fw=AUTOGEN_V02_FW)
        return None
    if module_name == "autogen.agentchat" or module_name.startswith("autogen.agentchat."):
        if symbol_name is None:
            return ImportMatch(internal_fw=AUTOGEN_V02_FW, is_submodule=True)
        if symbol_name in _AG_V02_SYMBOLS:
            return ImportMatch(internal_fw=AUTOGEN_V02_FW)
        return None

    return None


def classify_symbol_call(binding: SymbolBinding) -> tuple[str, str, str] | None:
    """Return ``(public_fw, kind, symbol)`` for a direct CrewAI/AutoGen call."""
    fw, sym, mod = binding.framework, binding.symbol, binding.module
    if fw == CREWAI_FW:
        if sym == "Agent":
            return "crewai", "crewai_agent_init", sym
        if sym == "Task":
            return "crewai", "crewai_task_init", sym
        if sym == "Crew":
            return "crewai", "crewai_crew_init", sym
        return None

    if fw == AUTOGEN_V04_AGENTCHAT_FW:
        if sym in _AG_V04_AGENTS and ("agents" in mod or mod == "autogen_agentchat"):
            return "autogen", "autogen_agent_init", sym
        if sym in _AG_V04_TEAMS and ("teams" in mod or mod == "autogen_agentchat"):
            return "autogen", "autogen_team_init", sym
        if _is_termination_symbol(sym) and ("conditions" in mod or mod == "autogen_agentchat"):
            return "autogen", "autogen_termination_init", sym
        return None

    if fw == AUTOGEN_V04_CORE_FW:
        if sym in _AG_V04_CORE_AGENT_CLASSES:
            return "autogen", "autogen_agent_init", sym
        if sym in _AG_V04_CORE_RUNTIME_CLASSES:
            return "autogen", "autogen_runtime_init", sym
        return None

    if fw == AUTOGEN_V02_FW:
        if sym in _AG_V02_AGENTS:
            return "autogen", "autogen_agent_init", sym
        if sym in _AG_V02_TEAMS:
            return "autogen", "autogen_team_init", sym
        return None

    # autogen_ext is deliberately never promoted to SOURCE_CONFIRMED call evidence.
    return None


def classify_module_attr_call(
    binding: ModuleBinding, rest: str
) -> tuple[str, str, str, str] | None:
    """Return ``(public_fw, internal_fw, kind, symbol)`` for ``alias.<rest>(...)``."""
    fw, mod = binding.framework, binding.module
    if fw == CREWAI_FW:
        tail = rest
        if mod == "crewai" and "." in rest:
            submod, after = rest.split(".", 1)
            if submod in _CREWAI_SUBMODULES:
                tail = after
        if tail == "Agent":
            return "crewai", CREWAI_FW, "crewai_agent_init", "Agent"
        if tail == "Task":
            return "crewai", CREWAI_FW, "crewai_task_init", "Task"
        if tail == "Crew":
            return "crewai", CREWAI_FW, "crewai_crew_init", "Crew"
        return None

    if fw == AUTOGEN_V04_AGENTCHAT_FW:
        parts = rest.split(".")
        sym = parts[-1]
        if mod == "autogen_agentchat" and len(parts) == 2:
            submod = parts[0]
            if submod == "agents" and sym in _AG_V04_AGENTS:
                return "autogen", fw, "autogen_agent_init", sym
            if submod == "teams" and sym in _AG_V04_TEAMS:
                return "autogen", fw, "autogen_team_init", sym
            if submod == "conditions" and _is_termination_symbol(sym):
                return "autogen", fw, "autogen_termination_init", sym
        elif mod.startswith("autogen_agentchat.agents") and sym in _AG_V04_AGENTS and len(parts) == 1:
            return "autogen", fw, "autogen_agent_init", sym
        elif mod.startswith("autogen_agentchat.teams") and sym in _AG_V04_TEAMS and len(parts) == 1:
            return "autogen", fw, "autogen_team_init", sym
        elif (
            mod.startswith("autogen_agentchat.conditions")
            and _is_termination_symbol(sym)
            and len(parts) == 1
        ):
            return "autogen", fw, "autogen_termination_init", sym
        return None

    if fw == AUTOGEN_V04_CORE_FW:
        sym = rest.rsplit(".", 1)[-1]
        if sym in _AG_V04_CORE_AGENT_CLASSES:
            return "autogen", fw, "autogen_agent_init", sym
        if sym in _AG_V04_CORE_RUNTIME_CLASSES:
            return "autogen", fw, "autogen_runtime_init", sym
        return None

    if fw == AUTOGEN_V02_FW:
        parts = rest.split(".")
        sym = parts[-1]
        if (len(parts) == 1 and (mod == "autogen" or mod.startswith("autogen.agentchat"))) or (
            mod == "autogen" and len(parts) == 2 and parts[0] == "agentchat"
        ):
            if sym in _AG_V02_AGENTS:
                return "autogen", fw, "autogen_agent_init", sym
            if sym in _AG_V02_TEAMS:
                return "autogen", fw, "autogen_team_init", sym
        return None

    return None


def resolve_crewai_process_attr(
    name: str,
    sym_aliases: dict[str, SymbolBinding],
    mod_aliases: dict[str, ModuleBinding],
) -> str | None:
    """Resolve verified ``Process.sequential`` or ``Process.hierarchical`` attribute access."""
    if "." not in name:
        return None
    head, tail = name.split(".", 1)
    if head in sym_aliases:
        sb = sym_aliases[head]
        if sb.framework == CREWAI_FW and sb.symbol == "Process" and tail in _CREWAI_PROCESS_VALUES:
            return tail
    for alias in sorted(mod_aliases, key=len, reverse=True):
        if name.startswith(f"{alias}."):
            mb = mod_aliases[alias]
            if mb.framework != CREWAI_FW:
                continue
            rest = name[len(alias) + 1 :]
            if rest.startswith("Process."):
                proc_val = rest.split(".", 1)[1]
                if proc_val in _CREWAI_PROCESS_VALUES:
                    return proc_val
            if mb.module == "crewai" and rest.startswith("process.Process."):
                proc_val = rest.split(".", 2)[2]
                if proc_val in _CREWAI_PROCESS_VALUES:
                    return proc_val
    return None


def resolve_decorator_binding(
    dec_node: ast.expr,
    sym_aliases: dict[str, SymbolBinding],
    mod_aliases: dict[str, ModuleBinding],
) -> tuple[str, str, str] | None:
    """Resolve a decorator node to ``(public_fw, internal_fw, symbol_name)`` if verified."""
    target = dec_node.func if isinstance(dec_node, ast.Call) else dec_node
    name = dotted_name(target)
    if not name:
        return None
    if name in sym_aliases:
        sb = sym_aliases[name]
        if sb.framework == CREWAI_FW and sb.symbol in _CREWAI_PROJECT_DECORATORS:
            return "crewai", CREWAI_FW, sb.symbol
        if sb.framework == AUTOGEN_V04_CORE_FW and sb.symbol in _AG_V04_CORE_DECORATORS:
            return "autogen", AUTOGEN_V04_CORE_FW, sb.symbol
        return None
    if "." in name:
        for alias in sorted(mod_aliases, key=len, reverse=True):
            if name.startswith(f"{alias}."):
                mb = mod_aliases[alias]
                rest = name[len(alias) + 1 :]
                if mb.framework == CREWAI_FW:
                    sym = rest.split(".", 1)[-1] if mb.module == "crewai" and rest.startswith("project.") else rest
                    if (mb.module.startswith("crewai.project") or rest.startswith("project.")) and sym in _CREWAI_PROJECT_DECORATORS:
                        return "crewai", CREWAI_FW, sym
                if mb.framework == AUTOGEN_V04_CORE_FW:
                    sym = rest.rsplit(".", 1)[-1]
                    if sym in _AG_V04_CORE_DECORATORS:
                        return "autogen", AUTOGEN_V04_CORE_FW, sym
    return None


def resolve_autogen_base_class(
    base_name: str,
    sym_aliases: dict[str, SymbolBinding],
    mod_aliases: dict[str, ModuleBinding],
) -> tuple[str, str] | None:
    """Resolve verified AutoGen base class to ``(internal_fw, base_symbol)``."""
    if base_name in sym_aliases:
        sb = sym_aliases[base_name]
        if sb.framework == AUTOGEN_V04_CORE_FW and sb.symbol in _AG_V04_CORE_AGENT_CLASSES:
            return sb.framework, sb.symbol
        if sb.framework == AUTOGEN_V04_AGENTCHAT_FW and sb.symbol in _AG_V04_AGENTS:
            return sb.framework, sb.symbol
        if sb.framework == AUTOGEN_V02_FW and sb.symbol in _AG_V02_AGENTS:
            return sb.framework, sb.symbol
        return None
    if "." in base_name:
        for alias in sorted(mod_aliases, key=len, reverse=True):
            if base_name.startswith(f"{alias}."):
                mb = mod_aliases[alias]
                rest = base_name[len(alias) + 1 :]
                sym = rest.rsplit(".", 1)[-1]
                if mb.framework == AUTOGEN_V04_CORE_FW and sym in _AG_V04_CORE_AGENT_CLASSES:
                    return mb.framework, sym
                if mb.framework == AUTOGEN_V04_AGENTCHAT_FW and sym in _AG_V04_AGENTS:
                    return mb.framework, sym
                if mb.framework == AUTOGEN_V02_FW and sym in _AG_V02_AGENTS:
                    return mb.framework, sym
    return None


def _add_bounded_type(target: set[str], value: str) -> bool:
    """Add ``value`` if under ``MAX_TRACKED_TYPES``; return ``True`` if truncated."""
    if value in target:
        return False
    if len(target) >= MAX_TRACKED_TYPES:
        return True
    target.add(value)
    return False


def record_crewai_autogen_call(
    *,
    file: ScannedFile,
    line_no: int | None,
    public_fw: str,
    internal_fw: str,
    kind: str,
    sym: str,
    callee: str,
    call: ast.Call,
    add_active: Any,
    crewai: CrewAIData,
    autogen: AutoGenData,
    var_bindings: dict[str, VarBinding],
    kw_bindings: dict[str, VarBinding | None],
    dynamic_inc: Any,
) -> VarBinding | None:
    """Record a verified CrewAI or AutoGen constructor call without capturing free text."""
    if public_fw == "crewai":
        if kind == "crewai_agent_init":
            crewai.agent_count += 1
            crewai.agent_types.add(sym)
            var_kind = "crewai_agent"
        elif kind == "crewai_task_init":
            crewai.task_count += 1
            var_kind = "crewai_task"
        elif kind == "crewai_crew_init":
            crewai.crew_count += 1
            var_kind = "crewai_crew"
        else:
            return None
        add_active(
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=None,
                collector="agent_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.95,
                details={
                    "framework": "crewai",
                    "detection_method": "python_ast_init",
                    "evidence_kind": kind,
                    "symbol": sym,
                    "callee": callee,
                },
            ),
            f"{kind}:{sym}",
        )
        return VarBinding(framework=CREWAI_FW, kind=var_kind, symbol=sym)

    # AutoGen
    gen = api_generation_for_internal(internal_fw)
    if gen:
        autogen.api_generations.add(gen)

    if kind == "autogen_agent_init":
        autogen.agent_count += 1
        if _add_bounded_type(autogen.agent_types, sym):
            autogen.types_truncated = True
        add_active(
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=None,
                collector="agent_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.95,
                details={
                    "framework": "autogen",
                    "api_generation": gen,
                    "detection_method": "python_ast_init",
                    "evidence_kind": kind,
                    "symbol": sym,
                    "callee": callee,
                },
            ),
            f"{kind}:{gen}:{sym}",
        )
        return VarBinding(framework=internal_fw, kind="autogen_agent", symbol=sym)

    if kind == "autogen_runtime_init":
        autogen.runtime_count += 1
        add_active(
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=None,
                collector="agent_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.95,
                details={
                    "framework": "autogen",
                    "api_generation": gen,
                    "detection_method": "python_ast_init",
                    "evidence_kind": kind,
                    "symbol": sym,
                    "callee": callee,
                },
            ),
            f"{kind}:{sym}",
        )
        return VarBinding(framework=internal_fw, kind="autogen_runtime", symbol=sym)

    if kind == "autogen_termination_init":
        if _add_bounded_type(autogen.termination_types, sym):
            autogen.types_truncated = True
        # Termination conditions alone do not establish a full agent/team implementation,
        # but when created from verified autogen_agentchat.conditions they are confirmed usage.
        add_active(
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=None,
                collector="agent_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.9,
                details={
                    "framework": "autogen",
                    "api_generation": gen,
                    "detection_method": "python_ast_init",
                    "evidence_kind": kind,
                    "symbol": sym,
                    "callee": callee,
                },
            ),
            f"{kind}:{sym}",
        )
        return VarBinding(
            framework=internal_fw,
            kind="autogen_termination",
            symbol=sym,
            symbols=(sym,),
        )

    if kind == "autogen_team_init":
        autogen.team_count += 1
        if _add_bounded_type(autogen.team_types, sym):
            autogen.types_truncated = True

        kw_nodes = {kw.arg: kw.value for kw in call.keywords if kw.arg}
        part_node = (
            kw_nodes.get("participants")
            if gen == "v0_4_plus"
            else kw_nodes.get("agents")
        )
        if part_node is None and call.args:
            part_node = call.args[0]

        participants: list[dict[str, str]] = []
        participants_dynamic = False
        if isinstance(part_node, (ast.List, ast.Tuple)):
            for elt in part_node.elts:
                ename = dotted_name(elt)
                ebind = var_bindings.get(ename) if ename else None
                if ename and ebind is not None and ebind.kind == "autogen_agent":
                    if len(participants) < MAX_PARTICIPANTS_PER_TEAM:
                        participants.append({"var": ename, "agent_type": ebind.symbol or ""})
                else:
                    participants_dynamic = True
        elif part_node is not None:
            participants_dynamic = True
        if participants_dynamic:
            dynamic_inc()

        term_types: list[str] = []
        term_node = kw_nodes.get("termination_condition")
        if term_node is not None:
            t_bind = kw_bindings.get("termination_condition")
            if t_bind is not None and t_bind.kind == "autogen_termination":
                bound_syms = t_bind.symbols or ((t_bind.symbol,) if t_bind.symbol else ())
                term_types.extend(bound_syms)
            for t_sym in term_types:
                if _add_bounded_type(autogen.termination_types, t_sym):
                    autogen.types_truncated = True

        sorted_term_types = sorted(set(term_types))
        team_entry: dict[str, Any] = {
            "team_type": sym,
            "api_generation": gen,
            "participants": participants,
            "participants_dynamic": participants_dynamic,
            "termination_types": sorted_term_types,
            "file_path": file.relative_path,
            "line_start": line_no,
        }
        if len(autogen.teams) < MAX_TRACKED_TEAMS:
            autogen.teams.append(team_entry)
        else:
            autogen.teams_truncated = True

        add_active(
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=None,
                collector="agent_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.96,
                details={
                    "framework": "autogen",
                    "api_generation": gen,
                    "detection_method": "python_ast_init",
                    "evidence_kind": kind,
                    "symbol": sym,
                    "callee": callee,
                    "participants": participants,
                    "termination_types": sorted_term_types,
                },
            ),
            f"{kind}:{gen}:{sym}",
        )
        return VarBinding(framework=internal_fw, kind="autogen_team", symbol=sym)

    return None


def record_tracked_method_call(
    *,
    file: ScannedFile,
    line_no: int | None,
    binding: VarBinding,
    method: str,
    callee: str,
    add_active: Any,
    crewai: CrewAIData,
    autogen: AutoGenData,
) -> bool:
    """Record verified method calls on tracked CrewAI/AutoGen instances."""
    if binding.framework == CREWAI_FW and binding.kind == "crewai_crew":
        if method in _CREWAI_KICKOFF_METHODS:
            crewai.kickoff_count += 1
            add_active(
                make_line_evidence(
                    file,
                    line_number=line_no,
                    snippet=None,
                    collector="agent_detector",
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    confidence=0.96,
                    details={
                        "framework": "crewai",
                        "detection_method": "python_ast_call",
                        "evidence_kind": "crewai_kickoff",
                        "callee": callee,
                    },
                ),
                f"crewai_kickoff:{method}",
            )
            return True
        return False

    gen = api_generation_for_internal(binding.framework)
    if binding.kind == "autogen_team" and method in _AG_V04_TEAM_METHODS and gen == "v0_4_plus":
        add_active(
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=None,
                collector="agent_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.96,
                details={
                    "framework": "autogen",
                    "api_generation": gen,
                    "detection_method": "python_ast_call",
                    "evidence_kind": "autogen_team_call",
                    "callee": callee,
                },
            ),
            f"autogen_team_call:{method}",
        )
        return True

    if binding.kind == "autogen_runtime" and method in _AG_V04_CORE_RUNTIME_METHODS:
        add_active(
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=None,
                collector="agent_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.96,
                details={
                    "framework": "autogen",
                    "api_generation": gen,
                    "detection_method": "python_ast_call",
                    "evidence_kind": "autogen_runtime_call",
                    "callee": callee,
                },
            ),
            f"autogen_runtime_call:{method}",
        )
        return True

    if binding.kind == "autogen_agent" and gen == "v0_2" and method in _AG_V02_CHAT_METHODS:
        add_active(
            make_line_evidence(
                file,
                line_number=line_no,
                snippet=None,
                collector="agent_detector",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=0.96,
                details={
                    "framework": "autogen",
                    "api_generation": gen,
                    "detection_method": "python_ast_call",
                    "evidence_kind": "autogen_chat_call",
                    "callee": callee,
                },
            ),
            f"autogen_chat_call:{method}",
        )
        return True

    return False


def build_crewai_summary_details(data: CrewAIData) -> dict[str, Any]:
    """Build bounded structured summary metadata for ``CrewAI``."""
    return {
        "agent_types": sorted(data.agent_types),
        "agent_count": data.agent_count,
        "task_count": data.task_count,
        "crew_count": data.crew_count,
        "kickoff_count": data.kickoff_count,
        "crew_base_count": data.crew_base_count,
        "decorated_agent_count": data.decorated_agent_count,
        "decorated_task_count": data.decorated_task_count,
        "decorated_crew_count": data.decorated_crew_count,
        "decorated_llm_count": data.decorated_llm_count,
        "decorated_tool_count": data.decorated_tool_count,
        "process_types": sorted(data.process_types),
        "crew_bases": [
            {
                "class_name": cb.class_name,
                "file_path": cb.file_path,
                "line_start": cb.line_start,
                "decorated_agents": cb.decorated_agents,
                "decorated_tasks": cb.decorated_tasks,
                "decorated_crews": cb.decorated_crews,
                "decorated_llms": cb.decorated_llms,
                "decorated_tools": cb.decorated_tools,
                "decorated_truncated": cb.decorated_truncated,
            }
            for cb in data.crew_bases
        ],
        "crew_bases_truncated": data.crew_bases_truncated,
        "related_packages": sorted(data.related_packages),
    }


def resolve_autogen_api_generation(data: AutoGenData) -> str | None:
    gens = data.api_generations | data.manifest_generations
    if gens == {"v0_4_plus"}:
        return "v0_4_plus"
    if gens == {"v0_2"}:
        return "v0_2"
    if len(gens) > 1:
        return "mixed"
    return None


def build_autogen_summary_details(data: AutoGenData) -> dict[str, Any]:
    """Build bounded structured summary metadata for ``AutoGen``."""
    all_gens = sorted(data.api_generations | data.manifest_generations)
    source_gens = sorted(data.api_generations)
    manifest_gens = sorted(data.manifest_generations)
    return {
        "api_generation": resolve_autogen_api_generation(data),
        "api_generations": all_gens,
        "source_api_generations": source_gens,
        "manifest_api_generations": manifest_gens,
        "api_generation_source_vs_manifest_mismatch": bool(
            data.api_generations
            and data.manifest_generations
            and data.api_generations != data.manifest_generations
        ),
        "agent_types": sorted(data.agent_types),
        "agent_count": data.agent_count,
        "team_types": sorted(data.team_types),
        "team_count": data.team_count,
        "runtime_count": data.runtime_count,
        "subclass_count": data.subclass_count,
        "decorator_count": data.decorator_count,
        "decorator_names": sorted(data.decorator_names),
        "termination_types": sorted(data.termination_types),
        "teams": data.teams,
        "subclasses": data.subclasses,
        "ext_imports": sorted(set(data.ext_imports))[:MAX_TRACKED_TYPES],
        "teams_truncated": data.teams_truncated,
        "subclasses_truncated": data.subclasses_truncated,
        "types_truncated": data.types_truncated,
    }
