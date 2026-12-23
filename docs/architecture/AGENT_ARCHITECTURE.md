# Multi-Agent Orchestration Architecture

`agent_engine/` implements one central LangGraph `StateGraph` (`CentralOrchestrator`) backed by a shared `AgentRegistry`.

```mermaid
flowchart TD
    Start(["START"]) --> Plan["plan (Topological Dependency Resolver)"]
    Plan -->|Default Analysis| Discovery["discovery_stage (project_analysis -> fan-out: technology, llm, agent, rag)"]
    Plan -->|Project Generation Only| Dependent["dependent_specialists"]
    Discovery --> Parallel["parallel_specialists (code_analysis, security, testing, devops)"]
    Parallel --> Dependent["dependent_specialists (debugging, code_review, refactoring, documentation, project_generation)"]
    Dependent --> Aggregate["aggregate (Evaluate AgentOutput Contracts & Summarize)"]
    Aggregate --> End(["END"])
```

## Common Agent Interface

Every agent inherits from `BaseAgent` (`shared/contracts/agent_interface.py`) and returns `AgentOutput`:

- `agent_id`
- `status` (`pending`, `running`, `completed`, `partially_completed`, `failed`, `cancelled`, `blocked`)
- `project_id`
- `findings`
- `evidence`
- `errors`
- `execution_time`
- `summary`
- `artifacts`
- `metadata`

## Model Router (`agent_engine/model_router/`)

- Supports **Ollama** locally (`http://localhost:11434`) without requiring cloud keys.
- Supports **OpenAI-compatible**, **Anthropic**, and **Google Gemini** adapters via environment variables.
- Tracks per-provider usage calls and reports unavailability honestly when credentials or local Ollama are absent.
