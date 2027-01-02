"""Project Generation specialist agent scaffolding new apps strictly via ModelRouter."""

from __future__ import annotations

from agent_engine.agents.base_specialist import extract_llm_options
from agent_engine.tools.shared_tools import SharedAgentToolbox, get_shared_toolbox
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus


class ProjectGenerationAgent(BaseAgent):
    def __init__(self, toolbox: SharedAgentToolbox | None = None) -> None:
        self._descriptor = AgentDescriptor(
            agent_id="project_generation",
            name="Project Generation Agent",
            description="Generates project blueprint specifications using configured LLM provider.",
            owner_module="agent_engine",
            required_tools=["model_router.generate"],
        )
        self.toolbox = toolbox or get_shared_toolbox()

    @property
    def descriptor(self) -> AgentDescriptor:
        return self._descriptor

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        llm_opts = extract_llm_options(agent_input)
        llm_res = await self.toolbox.model_router.generate(
            f"Produce a structured modular software blueprint for:\n{agent_input.instruction}",
            system_prompt="Respond with a concise architecture specification and file tree.",
            task_type=self.descriptor.agent_id,
            **llm_opts,
        )
        if not llm_res.get("available"):
            return AgentOutput(
                agent_id=self.descriptor.agent_id,
                status=AgentStatus.BLOCKED,
                project_id=agent_input.project_id,
                errors=[str(llm_res.get("error") or "No LLM provider available.")],
                summary="Project generation blocked: configure Ollama or a cloud LLM API key.",
                metadata={
                    "llm_provider": llm_res.get("provider"),
                    "llm_model": llm_res.get("model"),
                    "llm_error_type": llm_res.get("error_type"),
                },
            )
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            summary=f"Generated blueprint using {llm_res.get('provider')}:{llm_res.get('model')}.",
            artifacts={
                "blueprint": llm_res["text"],
                "provider": llm_res.get("provider"),
                "model": llm_res.get("model"),
            },
            metadata={
                "llm_provider": llm_res.get("provider"),
                "llm_model": llm_res.get("model"),
            },
        )
