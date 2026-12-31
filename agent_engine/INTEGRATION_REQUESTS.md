# Cross-Module Integration & Coordination Status

This document tracks cross-module integration status between `agent_engine/` (Member 4)
and other CodeLens AI modules under [DEVELOPMENT_RULES.md](../docs/team/DEVELOPMENT_RULES.md).

## 1. Shared Contract (`shared/contracts/agent_interface.py`)

- **Completed on `Vishwatej-AIagents`:** `AgentOutput.task_id` and `AgentDescriptor.run_after`
  are now part of `shared/contracts/agent_interface.py`.
- **Remaining:** Confirm sign-off with other module owners before merging to `Development`,
  and decide whether a top-level `task` (instruction text) field is also wanted.

## 2. Backend API (`backend/app/api/v1/endpoints/agents.py`, `backend/app/schemas/api.py`)

- **Completed on `Vishwatej-AIagents`:** `/agents/run`, `/agents/run/stream` (SSE), and
  `/agents/approvals/{thread_id}` expose `task_id`, `thread_id`, `routing_reason`,
  `awaiting_approval`, `approval_gate`, `pending_actions`, `fix_verification`, `progress`,
  and `evaluation_summary`.
- **Remaining (Member 2 — Backend & DB):**
  1. **Security (critical):** Enforce authentication/RBAC/project ownership on `/agents/*`
     (especially `/agents/approvals/{thread_id}`) — align with `origin/Development` SEC-001/002/003.
  2. **SSE cleanup:** Await cancelled `getter` future, cancel detached workflow task on client
     disconnect, and avoid opening a second DB session via raw `db_dependency()` generator call.
  3. **Durable approvals:** Replace `MemorySaver()` with a PostgreSQL/Redis-backed LangGraph
     checkpointer if workflows must survive restarts or run across multiple workers.
  4. **Config consolidation:** Decide whether to move `agent_engine/settings.py` fields into
     `backend/app/core/config.py` to satisfy Rule 7 strictly.

## 3. Frontend (`frontend/src/modules/agents/AgentWorkflowPanel.tsx`, `frontend/src/services/api.ts`)

- **Remaining (Member 1 — Frontend):**
  1. Remove `"agent_timed_out"` from `FINISHED_EVENTS` so retrying agents do not briefly show as
     finished/100%.
  2. Guard `JSON.parse()` in `parseSseMessages()` and handle `\r\n` SSE line endings.
  3. Align browser auth token handling with `origin/Development` HttpOnly cookies + CSRF (SEC-003).

## 4. Branch Sync

- `origin/Development` (`1b5307a`) has newer security commits (`SEC-001/002/003`) not yet on
  `Vishwatej-AIagents`. Reconcile via PR/merge into `Development` with team review — never push
  directly to `main`.
