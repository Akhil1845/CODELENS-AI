# Cross-Module Integration & Coordination Requests

This document records pending integration changes owned by other CodeLens AI teams so
`agent_engine/` (Member 4) respects [DEVELOPMENT_RULES.md](../docs/team/DEVELOPMENT_RULES.md)
Rules 2, 8, and 14.

## 1. Shared Contract Owners (`shared/`)

**Target file:** `shared/contracts/agent_interface.py`  
**Owner:** Shared contract maintainers (all affected module owners per `shared/README.md` and Rule 14)

### Request: Optional top-level `task_id` / `task` fields on `AgentOutput`
- **Current gap:** `AgentOutput` exposes `agent_id`, `status`, `project_id`, `findings`, `evidence`, `errors`, `execution_time`, `summary`, `artifacts`, `metadata`, and `created_at`, but no top-level `task_id` or `task` field. `task_id` is currently placed in `metadata["task_id"]`.
- **Proposed backward-compatible change (after owner sign-off):**
  - Add optional `task_id: str | None = None` and `task: str | None = None` fields to `AgentOutput`.
  - Keep `metadata["task_id"]` populated for backward compatibility.
- **Current `agent_engine/` workaround (no `shared/` edit):**
  - `CentralOrchestrator._run_single_agent()` guarantees `metadata["task_id"]`, `metadata["correlation_id"]`, and `metadata["owner_module"]` even for custom agents overriding `execute()`.
  - `agent_engine.integration.extract_agent_task_id()` checks top-level `task_id` first and falls back to `metadata["task_id"]`.

## 2. Backend & DB Owner (`backend/` — Member 2)

**Target files:** `backend/app/api/v1/endpoints/agents.py`, `backend/app/schemas/api.py`  
**Owner:** Member 2 (Backend & DB)

### Request A: Expose orchestration observability & approval fields
- `CentralOrchestrator.execute()` already returns these fields (and `agent_engine.integration.serialize_workflow_response()` produces a JSON-safe dict):
  - `approval_required: bool`
  - `approval_status: str`
  - `approval_gate: dict[str, Any]`
  - `execution_logs: list[dict[str, Any]]`
  - `evaluation_summary: dict[str, Any]`
  - `routing_reason: str`
  - `selected_agents: list[str]`
  - `started_at: str | None`, `completed_at: str | None`, `total_execution_time: float`
  - `interrupted: bool`, `interrupt_payload: Any`
- **Proposed change (after Member 2 review):** Extend `AgentRunResponse` with optional fields (defaulted for backward compatibility) and map them from `serialize_workflow_response(result)`.

### Request B: Persistent checkpointer & HTTP approval-resume endpoint
- `get_orchestrator()` remains stateless (`checkpointer=None`) by default.
- For single-process dev/testing, `agent_engine.checkpoints.factory.create_resumable_orchestrator()` wires an in-memory `MemorySaver`.
- **Decision needed from Member 2:** Confirm whether multi-worker HTTP resume is in scope; if yes, select a persistent LangGraph checkpointer backed by the central PostgreSQL/Redis infrastructure owned by `backend/` and expose e.g. `POST /api/v1/agents/{thread_id}/resume`.

## 3. Remote `Development` Sync Checklist

- Local `origin/Development` ref in this workspace is at `a5775e3` (`Initial commit`).
- A read-only dry-run indicated newer remote commits exist on `Development`, `main`, `Backend---Yesh`, `project-intelligence`, `feature/security-testing`, and `Frontend`.
- Before opening a PR targeting `Development`, fetch remote refs and verify compatibility with any changes to `shared/`, `intelligence/`, `backend/`, `knowledge_engine/`, `code_engine/`, `security_qa/`, or `devops/`.
