"""Pydantic models for multi-model evaluation benchmark definitions and reports."""

from __future__ import annotations

from pydantic import BaseModel, Field

from agent_engine.metering.usage import TokenUsage


class BenchmarkCase(BaseModel):
    """Single deterministic evaluation prompt and transparent grading rules."""

    id: str = Field(min_length=1)
    category: str = "general"
    prompt: str = Field(min_length=1)
    system_prompt: str | None = None
    expected_substrings: list[str] = Field(default_factory=list)
    expected_regex: list[str] = Field(default_factory=list)
    forbidden_substrings: list[str] = Field(default_factory=list)
    max_chars: int | None = Field(default=None, gt=0)
    task_type: str | None = None


class CaseScore(BaseModel):
    """Deterministic grading outcome for a single model response."""

    case_id: str
    passed: bool
    score: float = Field(ge=0.0, le=1.0)
    checks_passed: int = Field(ge=0)
    checks_total: int = Field(ge=0)
    reasons: list[str] = Field(default_factory=list)


class ModelTarget(BaseModel):
    """Provider/model pair evaluated during a benchmark run."""

    provider: str = Field(min_length=1)
    model: str | None = None


class CaseRunResult(BaseModel):
    """Observed outcome for one ``(model, case)`` execution."""

    provider: str
    model: str
    case_id: str
    category: str
    available: bool
    latency_ms: float = 0.0
    usage: TokenUsage = Field(default_factory=TokenUsage)
    cost_usd: float | None = None
    score: CaseScore | None = None
    output_preview: str = ""
    error: str | None = None
    error_type: str | None = None


class ModelBenchmarkSummary(BaseModel):
    """Aggregate metrics for a single evaluated model target."""

    provider: str
    model: str
    cases_run: int = 0
    cases_available: int = 0
    cases_passed: int = 0
    pass_rate: float = 0.0
    avg_score: float = 0.0
    avg_latency_ms: float = 0.0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    unpriced_calls: int = 0


class BenchmarkReport(BaseModel):
    """Complete multi-model evaluation report."""

    suite_name: str
    started_at: str
    completed_at: str
    models: list[ModelTarget]
    results: list[CaseRunResult]
    summaries: list[ModelBenchmarkSummary]
