# Multi-Agent Orchestration Architecture

`agent_engine/` implements one central LangGraph `StateGraph` (`CentralOrchestrator`) backed by a shared `AgentRegistry` with capability metadata, task routing, configurable retries/timeouts, human approval checkpoints, and structured observability.

```mermaid
flowchart TD
    Start(["START"]) --> Plan["plan (Task Routing + Topological Dependency Resolver)"]
    Plan --> Approval["approval_gate (Stateless Block or LangGraph interrupt)"]
    Approval -->|Blocked / Rejected| Aggregate["aggregate (Evaluate AgentOutput Contracts & Summarize)"]
    Approval -->|Approved: Discovery| Discovery["discovery_stage (project_analysis -> fan-out: technology, llm, agent, rag)"]
    Approval -->|"Approved: Send() per agent"| Branch["run_specialist × N (one LangGraph branch per independent specialist)"]
    Approval -->|Approved: Dependent Only| Dependent["dependent_specialists (layered topological execution)"]
    Discovery -->|"Send() per parallel target"| Branch
    Discovery -->|Dependent Only| Dependent
    Discovery -->|No Remaining| Aggregate
    Branch --> Join["join_specialists (merge branch_results in plan order)"]
    Join -->|Dependent Targets| Dependent
    Join -->|No Remaining| Aggregate
    Dependent --> Aggregate
    Aggregate --> End(["END"])
```

## Common Agent Interface

Every agent inherits from `BaseAgent` (`shared/contracts/agent_interface.py`) and returns `AgentOutput`:

- `agent_id`
- `task_id`
- `status` (`pending`, `running`, `completed`, `partially_completed`, `failed`, `cancelled`, `blocked`)
- `project_id`
- `findings`
- `evidence`
- `errors`
- `execution_time`
- `summary`
- `artifacts`
- `metadata` (enriched by orchestrator with `attempts`, `max_retries`, `timeout_seconds`, `timed_out`)

## Specialist Coverage

The default registry registers 15 specialist agents covering CodeLens AI's core capabilities:

- **Project Analysis**: `project_analysis` (deterministic without an LLM)
- **Architecture Understanding**: `project_analysis`, `technology_detection`, `llm_discovery`, `agent_discovery`, `code_analysis`
- **Code Review**: `code_review`, `refactoring`
- **Debugging**: `debugging`
- **Security**: `security`
- **Testing**: `testing`
- **RAG Assistant**: `rag_discovery`
- **Documentation**: `documentation`
- **Project Generation**: `project_generation`
- **Deployment Assistant**: `devops`
- **Code Generation**: `code_generation` (LLM-proposed unified diffs; never applied without approval)

## Shared Workflow State (`WorkflowState`)

Nodes communicate strictly through typed `WorkflowState` (`agent_engine/state/workflow_state.py`), including:

- Project & task context: `project_id`, `project_path`, `task_id`, `instruction`, `parameters`
- Routing & planning: `requested_agents`, `selected_agents`, `execution_plan`, `routing_reason`
- Execution controls: `model_provider`, `model_name`, `retry_config`
- Approval state: `approval_required`, `approval_status`, `approval_gate`
- Results & observability: `agent_outputs`, `intelligence_report`, `rag_indexed`, `errors`, `execution_logs`, `evaluation_summary`, `summary`, `status`, `started_at`, `completed_at`, `total_execution_time`, `pending_actions`, `fix_verification`, `memory_context`

## Retries, Timeouts & Failure Isolation

- `get_orchestrator()` reads defaults from `AGENT_MAX_RETRIES`, `AGENT_RETRY_BACKOFF_SECONDS`, `AGENT_DEFAULT_TIMEOUT_SECONDS`.
- Blocking domain-module calls run via `run_blocking()` (`asyncio.to_thread`) so timeouts and parallelism hold.
- Configurable at orchestrator initialization (`max_retries`, `retry_backoff_seconds`, `default_timeout_seconds`) or per `execute()` call.
- Every attempt is wrapped in `asyncio.wait_for(...)`; timeouts produce explicit `FAILED` outputs with `metadata["timed_out"] = True`.
- Unhandled exceptions inside custom `BaseAgent.execute()` overrides are captured per agent so sibling parallel agents complete safely.
- `BLOCKED` and `CANCELLED` statuses are never retried.
- Only actually executed agents are included in `agent_outputs`.

## Human Approval Gate (`agent_engine/checkpoints/approval.py`)

- Triggers on `SENSITIVE_ACTION_TYPES` (`production_deploy`, `destructive_git`, `apply_code_patch`, `github_push`), `environment="production"`, `deploy_execute=True` with `devops`, or explicit `require_approval=True`.
- Without a checkpointer, blocks before executing specialists and returns `status="blocked"`, `approval_required=True`, `approval_status="pending"`.
- With a LangGraph checkpointer (e.g., `MemorySaver`), pauses via `interrupt()` and resumes via `CentralOrchestrator.resume_approval(...)` or `POST /api/v1/agents/approvals/{thread_id}`. `get_orchestrator()` uses an in-memory checkpointer.

## Model Router (`agent_engine/model_router/`)

- Supports **Ollama** locally (`http://localhost:11434`) without requiring cloud keys.
- Supports **OpenAI-compatible**, **Anthropic**, **Google Gemini**, **Groq** and **Hugging Face** adapters via environment variables (`backend/app/core/config.py`, `agent_engine/settings.py`).
- Complexity routes (`LLM_ROUTE_SIMPLE`/`CODE`/`REASONING`) and `LLM_OFFLINE_ONLY` (Ollama only) are configurable.
- Supports task/agent-level model routing via `agent_model_routes` and dynamic adapter registration.
- LLM-backed agents (`documentation`, `project_generation`) forward `provider`, `model`, `temperature`, `allow_fallback`, `timeout_seconds`, and `task_type` from workflow state/parameters.
- Tracks `usage_calls`, `error_counts`, `last_errors`, and per-attempt latency.
- Preserves the **preferred provider's** `error_type` when fallback providers also fail, alongside per-provider `attempts`.
- Classifies failures explicitly (`not_configured`, `unknown_provider`, `unreachable`, `timeout`, `model_unavailable`, `http_error`, `invalid_response`, `unexpected_error`) and never fabricates LLM results.

## Integration Helpers & Pending Coordination

- `agent_engine/integration.py` provides `WorkflowResponseEnvelope`, `serialize_workflow_response()`, and `extract_agent_task_id()` for API adapters without coupling `agent_engine/` to `backend/` or altering `shared/`.
- `agent_engine/checkpoints/factory.py` provides opt-in `create_memory_checkpointer()` and `create_resumable_orchestrator()` helpers while keeping `get_orchestrator()` stateless by default.
- Pending cross-module contract/API requests are documented in `agent_engine/INTEGRATION_REQUESTS.md`.

## Named Workflows & Specialist Error Propagation

- Reusable presets in `agent_engine/workflows/definitions.py` (`NAMED_WORKFLOWS`, `resolve_workflow_agents`) can be invoked directly via `CentralOrchestrator.execute(..., workflow_name=...)`.
- All 14 specialist agents support `SharedAgentToolbox` dependency injection, block cleanly when required workspaces are missing (never falling back to CWD), attach evidence from verified findings only, and propagate upstream or scanner errors honestly.
