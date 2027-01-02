"""Framework discovery separating source usage from manifest configuration."""

from __future__ import annotations

import re

from intelligence.detectors.pattern_matcher import (
    JS_TS_EXTENSIONS,
    DetectionRule,
    evaluate_detection_rules,
)
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency
from shared.schemas import TechnologyMatch

_JS_TS_EXT_TUPLE = tuple(sorted(JS_TS_EXTENSIONS))
_JS_TS_SERVER_EXT_TUPLE = (".js", ".ts", ".mjs", ".cjs", ".mts", ".cts")

_FRAMEWORK_RULES: tuple[DetectionRule, ...] = (
    DetectionRule(
        name="FastAPI",
        category="framework",
        source_patterns=(re.compile(r"\bfrom\s+fastapi\b|\bimport\s+fastapi\b|\bFastAPI\("),),
        dependency_names=("fastapi",),
        extensions=(".py",),
    ),
    DetectionRule(
        name="Django",
        category="framework",
        source_patterns=(re.compile(r"\bfrom\s+django\b|\bimport\s+django\b"),),
        dependency_names=("django",),
        extensions=(".py",),
    ),
    DetectionRule(
        name="Flask",
        category="framework",
        source_patterns=(re.compile(r"\bfrom\s+flask\b|\bimport\s+flask\b|\bFlask\("),),
        dependency_names=("flask",),
        extensions=(".py",),
    ),
    DetectionRule(
        name="React",
        category="framework",
        source_patterns=(re.compile(r"from\s+['\"]react['\"]|require\(['\"]react['\"]\)"),),
        dependency_names=("react",),
        extensions=_JS_TS_EXT_TUPLE,
    ),
    DetectionRule(
        name="Next.js",
        category="framework",
        source_patterns=(re.compile(r"from\s+['\"]next/|next/navigation|next/router"),),
        dependency_names=("next",),
        extensions=_JS_TS_EXT_TUPLE,
    ),
    DetectionRule(
        name="Vite",
        category="framework",
        source_patterns=(re.compile(r"defineConfig\(|from\s+['\"]vite['\"]"),),
        dependency_names=("vite",),
        extensions=_JS_TS_SERVER_EXT_TUPLE,
    ),
    DetectionRule(
        name="Express",
        category="framework",
        source_patterns=(re.compile(r"require\(['\"]express['\"]\)|from\s+['\"]express['\"]"),),
        dependency_names=("express",),
        extensions=_JS_TS_SERVER_EXT_TUPLE,
    ),
)


def detect_frameworks(
    files: list[ScannedFile], deps: list[DeclaredDependency]
) -> list[TechnologyMatch]:
    return evaluate_detection_rules(
        files, deps, _FRAMEWORK_RULES, collector="framework_detector"
    )
