# Multi-Agent Engine (`agent_engine/`)

**Owner:** Member 4 — Multi-Agent Engine

## Responsibilities
- Central LangGraph `StateGraph` orchestrator (`orchestrator/`, `workflows/`, `state/`)
- Shared `BaseAgent` registry with capability lookup, task routing, and dependency ordering (`registry/`)
- Local Ollama & optional cloud LLM adapters (`providers/`, `model_router/`)
- Human approval checkpoints and LangGraph `interrupt()` pause/resume (`checkpoints/`)
- Output contract evaluation, workflow telemetry, and structured execution logging (`evaluation/`, `observability.py`)
- Specialist agent wrappers delegating to domain modules (`agents/`, `tools/`)

## Boundaries
- Orchestrates specialist modules via documented contracts; must never duplicate AST parsing, RAG indexing, security scanning, or DevOps execution logic inside agents.

## Configuration

All LLM credentials and provider defaults are read strictly from environment variables via `backend/app/core/config.py` (see `.env.example`):

| Variable | Purpose | Default |
|---|---|---|
| `DEFAULT_LLM_PROVIDER` | Default provider (`ollama`, `openai`, `anthropic`, `gemini`) | `ollama` |
| `OLLAMA_BASE_URL` | Local Ollama endpoint | `http://localhost:11434` |
| `OLLAMA_MODEL` | Default Ollama model | `llama3.2` |
| `OPENAI_API_KEY` | Optional OpenAI-compatible API key | *(empty)* |
| `OPENAI_BASE_URL` | OpenAI-compatible base URL | `https://api.openai.com/v1` |
| `OPENAI_MODEL` | Default OpenAI model | `gpt-4o-mini` |
| `ANTHROPIC_API_KEY` | Optional Anthropic API key | *(empty)* |
| `ANTHROPIC_MODEL` | Default Anthropic model | `claude-3-5-sonnet-latest` |
| `GEMINI_API_KEY` | Optional Google Gemini API key | *(empty)* |
| `GEMINI_MODEL` | Default Gemini model | `gemini-2.0-flash` |

Cloud adapters never claim reachability without probing, and `ModelRouter` reports `not_configured`, `unknown_provider`, `model_unavailable`, `timeout`, `http_error`, or `unreachable` explicitly.

## Registering a Custom Agent

```python
from agent_engine import AgentRegistry, CentralOrchestrator
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus

class MyAgent(BaseAgent):
    @property
    def descriptor(self) -> AgentDescriptor:
        return AgentDescriptor(
            agent_id="my_custom_agent",
            name="My Custom Agent",
            description="Performs a focused specialist check.",
            owner_module="agent_engine",
            supports_parallel=True,
            depends_on=["project_analysis"],
        )

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            summary="Completed custom check.",
        )

registry = AgentRegistry()
registry.register(MyAgent(), capabilities=["custom_check"])
orchestrator = CentralOrchestrator(registry=registry, max_retries=1, default_timeout_seconds=30.0)
```

Custom registered agents execute automatically in valid topological order without modifying the orchestrator graph.

## Running Workflows

```python
result = await orchestrator.execute(
    project_id="proj_123",
    project_path="/path/to/repo",
    instruction="Run security scan and review docker deployment",
    requested_agents=None,  # or explicit list like ["project_analysis", "security"]
    parameters={"auto_route": True},  # optional keyword/capability routing
    max_retries=1,
    retry_backoff_seconds=0.2,
    default_timeout_seconds=30.0,
)
```

### Human Approval Gate
Sensitive actions (`action_type` in `SENSITIVE_ACTION_TYPES`, `environment="production"`, `deploy_execute=True` with `devops`, or `require_approval=True`) are blocked before executing specialist agents unless explicitly approved (`approval_granted=True` or `approval_decision={"approved": True}`). When a LangGraph `checkpointer` (e.g. `MemorySaver`) is passed to `CentralOrchestrator`, execution pauses via `interrupt()` and resumes via `orchestrator.resume_approval(thread_id=..., approved=True, actor=...)`.

### Statuses & Outputs
- Per-agent `AgentOutput.status` and workflow `status`: `pending`, `running`, `completed`, `partially_completed`, `failed`, `cancelled`, `blocked`.
- `agent_outputs` contains only agents that actually executed, each enriched with `evaluation` (`contract_valid`, `finding_count`, `evidence_count`, `error_count`, `issues`, `warnings`).
- `evaluation_summary` aggregates status counts, retries, timeouts, findings, evidence, errors, and total execution time.
- `execution_logs` records structured JSON `ExecutionEvent` entries emitted to logger `codelens.agent_engine`.

## Testing

```bash
pytest agent_engine/tests
```
