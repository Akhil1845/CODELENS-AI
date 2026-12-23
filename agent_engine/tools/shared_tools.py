"""Shared tool adapters allowing specialist agents to call domain modules safely."""

from __future__ import annotations

from agent_engine.model_router.router import ModelRouter, get_model_router
from code_engine.service import CodeEngineService, get_code_engine
from devops.service import DevOpsService, get_devops_service
from intelligence.service import IntelligenceService, get_intelligence_service
from knowledge_engine.service import KnowledgeService, get_knowledge_service
from security_qa.service import SecurityQAService, get_security_qa_service


class SharedAgentToolbox:
    """Single dependency container providing documented interfaces to all modules."""

    @property
    def intelligence(self) -> IntelligenceService:
        return get_intelligence_service()

    @property
    def knowledge(self) -> KnowledgeService:
        return get_knowledge_service()

    @property
    def code_engine(self) -> CodeEngineService:
        return get_code_engine()

    @property
    def security_qa(self) -> SecurityQAService:
        return get_security_qa_service()

    @property
    def devops(self) -> DevOpsService:
        return get_devops_service()

    @property
    def model_router(self) -> ModelRouter:
        return get_model_router()


def get_shared_toolbox() -> SharedAgentToolbox:
    return SharedAgentToolbox()
