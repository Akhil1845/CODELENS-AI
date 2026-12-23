"""LLM integration discovery separating installed SDK declarations from active client calls."""

from __future__ import annotations

import re

from intelligence.detectors.pattern_matcher import DetectionRule, evaluate_detection_rules
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency
from shared.schemas import TechnologyMatch

_LLM_RULES: tuple[DetectionRule, ...] = (
    DetectionRule(
        name="Ollama",
        category="llm_provider",
        source_patterns=(
            re.compile(r"\bChatOllama\(|/api/generate|/api/chat|/api/embeddings|11434"),
        ),
        dependency_names=("ollama", "langchain-ollama"),
        notes="Active Ollama API/client usage confirmed in source.",
    ),
    DetectionRule(
        name="OpenAI SDK / Compatible API",
        category="llm_provider",
        source_patterns=(
            re.compile(r"\b(?:Async)?OpenAI\(|\bChatOpenAI\(|\bchat\.completions\.create\("),
        ),
        dependency_names=("openai", "langchain-openai"),
        notes="Active OpenAI client invocation confirmed in source.",
    ),
    DetectionRule(
        name="Anthropic SDK",
        category="llm_provider",
        source_patterns=(
            re.compile(r"\b(?:Async)?Anthropic\(|\bChatAnthropic\(|\bmessages\.create\("),
        ),
        dependency_names=("anthropic", "langchain-anthropic"),
        notes="Active Anthropic client invocation confirmed in source.",
    ),
    DetectionRule(
        name="Google Gemini SDK",
        category="llm_provider",
        source_patterns=(
            re.compile(r"\bgenai\.Client\(|\bGenerativeModel\(|\bChatGoogleGenerativeAI\("),
        ),
        dependency_names=("google-genai", "google-generativeai", "langchain-google-genai"),
        notes="Active Gemini client invocation confirmed in source.",
    ),
)


def detect_llms(
    files: list[ScannedFile], deps: list[DeclaredDependency]
) -> list[TechnologyMatch]:
    return evaluate_detection_rules(files, deps, _LLM_RULES, collector="llm_detector")
