"""DevOps specialist agent delegating to devops/ (strictly non-destructive)."""

from __future__ import annotations

from pathlib import Path

from agent_engine.agents.base_specialist import missing_workspace_output, run_blocking
from agent_engine.tools.shared_tools import SharedAgentToolbox, get_shared_toolbox
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus


class DevOpsAgent(BaseAgent):
    def __init__(self, toolbox: SharedAgentToolbox | None = None) -> None:
        self._descriptor = AgentDescriptor(
            agent_id="devops",
            name="DevOps Inspection Agent",
            description="Inspects Git, Docker, CI/CD configs and prepares approval-gated deployment plans.",
            owner_module="devops",
            required_tools=["devops.inspect_repository", "devops.prepare_deployment_plan"],
            supports_parallel=True,
            depends_on=["project_analysis"],
        )
        self.toolbox = toolbox or get_shared_toolbox()

    @property
    def descriptor(self) -> AgentDescriptor:
        return self._descriptor

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        path = Path(agent_input.project_path or "")
        if not agent_input.project_path or not path.exists():
            return missing_workspace_output(self.descriptor.agent_id, agent_input)

        deploy_target = str(
            agent_input.parameters.get("deploy_provider")
            or agent_input.parameters.get("target_platform")
            or "docker"
        )
        repo_info = await run_blocking(
            self.toolbox.devops.inspect_repository, agent_input.project_id, path
        )
        plan = await run_blocking(
            self.toolbox.devops.prepare_deployment_plan, agent_input.project_id, deploy_target
        )
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            summary=(
                f"Dockerfiles: {len(repo_info['docker']['dockerfiles'])}, "
                f"CI workflows: {len(repo_info['ci_cd']['workflows'])}, "
                f"Deployment plan prepared ({deploy_target}, approval required)."
            ),
            artifacts={
                "repository_devops": repo_info,
                "deployment_proposal": plan.model_dump(mode="json"),
            },
            metadata={
                "deploy_provider": deploy_target,
                "requires_approval": plan.requires_approval,
            },
        )
