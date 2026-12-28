# Multi-Agent Engine (`agent_engine/`)

**Owner:** Member 4 — Multi-Agent Engine

## Responsibilities
- Central LangGraph `StateGraph` orchestrator (`orchestrator/`, `workflows/`, `state/`)
- Shared `BaseAgent` registry with capability lookup, task routing, and dependency ordering (`registry/`)
- Local Ollama & optional cloud LLM adapters (`providers/`, `model_router/`)
- Human approval checkpoints and LangGraph `interrupt()` pause/resume (`checkpoints/`)
- Output contract evaluation, workflow telemetry, and structured execution logging (`evaluation/`, `observability.py`)
- Specialist agent wrappers delegating to domain modules (`agents/`, `tools/`) with dependency injection via `SharedAgentToolbox`

## Boundaries
- Orchestrates specialist modules via documented contracts; must never duplicate AST parsing, RAG indexing, security scanning, or DevOps execution logic inside agents.

## Configuration

All LLM credentials and provider defaults are read strictly from environment variables via `backend/app/core/config.py` (see `.env.example`):

| Variable | Purpose | Default |
|---|---|---|
| `DEFAULT_LLM_PROVIDER` | Default provider (`ollama`, `openai`, `anthropic`, `gemini`, `groq`, `huggingface`) | `ollama` |
| `OLLAMA_BASE_URL` | Local Ollama endpoint | `http://localhost:11434` |
| `OLLAMA_MODEL` | Default Ollama model | `llama3.2` |
| `OPENAI_API_KEY` | Optional OpenAI-compatible API key | *(empty)* |
| `OPENAI_BASE_URL` | OpenAI-compatible base URL | `https://api.openai.com/v1` |
| `OPENAI_MODEL` | Default OpenAI model | `gpt-4o-mini` |
| `ANTHROPIC_API_KEY` | Optional Anthropic API key | *(empty)* |
| `ANTHROPIC_MODEL` | Default Anthropic model | `claude-3-5-sonnet-latest` |
| `GEMINI_API_KEY` | Optional Google Gemini API key | *(empty)* |
| `GEMINI_MODEL` | Default Gemini model | `gemini-2.0-flash` |
| `GROQ_API_KEY` / `GROQ_BASE_URL` / `GROQ_MODEL` | Groq (OpenAI-compatible) | *(empty)* / `https://api.groq.com/openai/v1` / `llama-3.1-8b-instant` |
| `HUGGINGFACE_API_KEY` / `HUGGINGFACE_BASE_URL` / `HUGGINGFACE_MODEL` | Hugging Face Inference Providers router | *(empty)* / `https://router.huggingface.co/v1` / `meta-llama/Llama-3.1-8B-Instruct` |
| `LLM_ROUTE_SIMPLE` / `LLM_ROUTE_CODE` / `LLM_ROUTE_REASONING` | Complexity routes as `provider:model` (e.g. `ollama:llama3.2:3b`) | *(empty — use default provider)* |
| `LLM_OFFLINE_ONLY` | Only allow Ollama; cloud requests fail with `offline_only` | `false` |
| `AGENT_MAX_RETRIES` / `AGENT_RETRY_BACKOFF_SECONDS` / `AGENT_DEFAULT_TIMEOUT_SECONDS` | Defaults for `get_orchestrator()` | `0` / `0.0` / *(none)* |
| `AGENT_MEMORY_MAX_RUNS` | Past runs remembered per project | `20` |

Agent-engine variables are read by `agent_engine/settings.py`. Task types map to `simple` / `code` / `reasoning` complexity in `model_router/profiles.py`; an explicit `provider`/`model` always wins over a complexity route.

Cloud adapters never claim reachability without probing, and `ModelRouter` reports `not_configured`, `unknown_provider`, `model_unavailable`, `timeout`, `http_error`, or `unreachable` explicitly.

## Named Workflows

`agent_engine.workflows.definitions.NAMED_WORKFLOWS` defines reusable workflow presets resolved via `resolve_workflow_agents(name)`:

- `full_analysis` — default 12-agent analysis pipeline
- `project_analysis` — deterministic static inventory only
- `architecture_review` — project, tech, LLM, agent discovery + AST code analysis
- `code_review` — AST review + RAG citations + refactoring opportunities
- `debugging` — traceback parsing / AST syntax errors
- `security_audit` — project analysis + security scanners
- `testing` — sandboxed test runner + pytest drafts
- `rag_assistant` — project analysis + RAG indexing/discovery
- `documentation` — verified analysis + RAG + optional LLM synthesis
- `project_generation` — LLM-backed blueprint generation
- `deployment_readiness` — DevOps inspection + security + testing
- `code_generation` — analysis + RAG + LLM-proposed patches (unified diffs, never applied)
- `bug_fix` — analysis → RAG → AST → debugging → review → proposed patch → tests on the unmodified workspace

With `parameters={"auto_route": True}`, `orchestrator/intent.py` classifies the instruction into one of these workflows (`routing_reason="intent:<name>"`) and falls back to capability keyword routing when no intent matches.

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
    workflow_name="security_audit",  # or requested_agents=[...] or parameters={"auto_route": True}
    provider="ollama",               # optional LLM provider override forwarded to LLM agents
    model="llama3.2",                # optional LLM model override forwarded to LLM agents
    max_retries=1,
    retry_backoff_seconds=0.2,
    default_timeout_seconds=30.0,
    on_event=lambda event: print(event["event"]),  # optional live progress stream
)
```

`max_retries`, `retry_backoff_seconds` and `timeout_seconds` may also be passed in `parameters`. Results include `progress` (derived from recorded agent events), `pending_actions` and `fix_verification`. Pass `memory=AgentMemory(...)` to give specialists a bounded summary of earlier runs for the same project via `AgentInput.context["memory"]`.

### Backend API
- `POST /api/v1/agents/run` — accepts `agents`, `workflow_name`, `auto_route`, `provider`, `model`, `max_retries`, `timeout_seconds`, `parameters`. Paused runs return `awaiting_approval=true` and a `thread_id`.
- `POST /api/v1/agents/run/stream` — same body; returns server-sent events: one `progress` event per recorded execution event, then a final `result` (or `error`). The frontend **AI Agents** tab in each project workspace uses it to show live per-agent status, approval buttons and unapplied proposals.
- `POST /api/v1/agents/approvals/{thread_id}` — body `{"approved": true|false, "actor": "...", "reason": "..."}` resumes the paused workflow; unknown threads return 404.
- `GET /api/v1/agents/registry`, `GET /api/v1/agents/models` — registered agents and provider availability.

### Proposed Code Changes
`code_generation` returns `artifacts["proposed_changes"]` as unified diffs with `applied=false` and `requires_approval=true`. Nothing is written to the workspace. The workflow result lists them in `pending_actions`, and `fix_verification.status` stays `not_verified` because any tests ran against unmodified code.

### Specialist Reliability Guarantees
- Intelligence subset agents (`project_analysis`, `technology_detection`, `llm_discovery`, `agent_discovery`, `rag_discovery`) block with explicit errors when `project_path` is missing instead of scanning the current working directory.
- `rag_discovery` and `code_analysis` report `partially_completed` or `failed` when indexing/AST errors occur.
- `code_review`, `debugging`, and `refactoring` surface upstream `code_analysis` / `rag_discovery` failures honestly.
- `security` and `testing` return `blocked` with explicit error details when scanners or sandbox runners are blocked.
- `documentation` and `project_generation` forward `provider`, `model`, `temperature`, `allow_fallback`, `timeout_seconds`, and `task_type` to `ModelRouter`, wrapping project content via `wrap_untrusted_content` and reporting `llm_error_type` when synthesis is unavailable.
- `devops` reads `deploy_provider` / `target_platform` separately from LLM `provider` and sets `metadata["requires_approval"]`.

### Human Approval Gate
Sensitive actions (`action_type` in `SENSITIVE_ACTION_TYPES`, `environment="production"`, `deploy_execute=True` with `devops`, or `require_approval=True`) are blocked before executing specialist agents unless explicitly approved (`approval_granted=True` or `approval_decision={"approved": True}`). When a LangGraph `checkpointer` (e.g. `MemorySaver`) is passed to `CentralOrchestrator`, execution pauses via `interrupt()` (result `status="blocked"`, `awaiting_approval=true`, `thread_id`) and resumes via `orchestrator.resume_approval(thread_id=..., approved=True, actor=...)`.

### Statuses & Outputs
- Per-agent `AgentOutput.status` and workflow `status`: `pending`, `running`, `completed`, `partially_completed`, `failed`, `cancelled`, `blocked`.
- `agent_outputs` contains only agents that actually executed, each enriched with `evaluation` (`contract_valid`, `finding_count`, `evidence_count`, `error_count`, `issues`, `warnings`) and guaranteed `metadata["task_id"]`, `metadata["correlation_id"]`, and `metadata["owner_module"]`.
- `evaluation_summary` aggregates status counts, retries, timeouts, findings, evidence, errors, and **wall-clock** `total_execution_time`.
- `rag_indexed` is set `True` when `rag_discovery` completes or finishes `partially_completed` with `indexing_summary.indexed_files > 0`.
- Read-only `devops` runs keep workflow `approval_required=False`, `approval_status="approved"`, and `approval_gate.requires_approval=False`, while the DevOps proposal artifact/metadata still marks `requires_approval=True` before any deployment executes.
- `execution_logs` records structured JSON `ExecutionEvent` entries emitted to logger `codelens.agent_engine`.

### Backend Integration & Resumable Workflows
- Use `agent_engine.integration.serialize_workflow_response(result)` for a JSON-safe response envelope (including `interrupted` / `interrupt_payload`).
- Use `agent_engine.checkpoints.factory.create_resumable_orchestrator()` for opt-in in-memory `interrupt()` / `resume_approval()` flows.
- See [INTEGRATION_REQUESTS.md](INTEGRATION_REQUESTS.md) for pending `shared/` and `backend/` coordination items.

### Parallel Execution
Independent specialists are dispatched with LangGraph `Send()` to a `run_specialist` node, so each runs as its own graph branch in the same superstep. Their outputs land in the `branch_results` reducer and `join_specialists` merges them (in plan order) before dependent specialists run.

## Testing

```bash
pytest agent_engine/tests
# Optional live check against a running Ollama model (skipped by default):
OLLAMA_LIVE_MODEL=qwen2.5:0.5b pytest agent_engine/tests/test_live_ollama.py
```
