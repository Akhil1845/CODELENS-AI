"""Shared tool adapters allowing specialist agents to call domain modules safely."""

from __future__ import annotations

from agent_engine.mcp.registry import McpToolRegistry, get_mcp_registry
from agent_engine.model_router.router import ModelRouter, get_model_router
from code_engine.service import CodeEngineService, get_code_engine
from devops.service import DevOpsService, get_devops_service
from intelligence.service import IntelligenceService, get_intelligence_service
from knowledge_engine.service import KnowledgeService, get_knowledge_service
from security_qa.service import SecurityQAService, get_security_qa_service


class SharedAgentToolbox:
    """Single dependency container providing documented interfaces to all modules."""

    def __init__(
        self,
        *,
        intelligence: IntelligenceService | None = None,
        knowledge: KnowledgeService | None = None,
        code_engine: CodeEngineService | None = None,
        security_qa: SecurityQAService | None = None,
        devops: DevOpsService | None = None,
        model_router: ModelRouter | None = None,
        mcp: McpToolRegistry | None = None,
    ) -> None:
        self._intelligence = intelligence
        self._knowledge = knowledge
        self._code_engine = code_engine
        self._security_qa = security_qa
        self._devops = devops
        self._model_router = model_router
        self._mcp = mcp

    @property
    def intelligence(self) -> IntelligenceService:
        return self._intelligence if self._intelligence is not None else get_intelligence_service()

    @property
    def knowledge(self) -> KnowledgeService:
        return self._knowledge if self._knowledge is not None else get_knowledge_service()

    @property
    def code_engine(self) -> CodeEngineService:
        return self._code_engine if self._code_engine is not None else get_code_engine()

    @property
    def security_qa(self) -> SecurityQAService:
        return self._security_qa if self._security_qa is not None else get_security_qa_service()

    @property
    def devops(self) -> DevOpsService:
        return self._devops if self._devops is not None else get_devops_service()

    @property
    def model_router(self) -> ModelRouter:
        return self._model_router if self._model_router is not None else get_model_router()

    @property
    def mcp(self) -> McpToolRegistry:
        return self._mcp if self._mcp is not None else get_mcp_registry()


def get_shared_toolbox() -> SharedAgentToolbox:
    return SharedAgentToolbox()
