"""Deterministic intent classification mapping a natural-language request to a named workflow."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

# Ordered: the first rule whose patterns match wins. Patterns are lower-case regexes.
_INTENT_RULES: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    # (workflow, any-of patterns, additionally-required any-of patterns)
    (
        "bug_fix",
        (r"\bfix\w*", r"\bresolve\b", r"\brepair\b"),
        (
            r"\bbugs?\b",
            r"\berrors?\b",
            r"\bissues?\b",
            r"\bcrash\w*",
            r"\bexceptions?\b",
            r"\bfail\w*",
            r"\bbroken\b",
        ),
    ),
    (
        "code_generation",
        (
            r"\bimplement\w*",
            r"\bwrite (?:a |the )?(?:code|function|class)",
            r"\badd (?:a |an )?(?:function|method|class|endpoint)",
            r"\bcreate (?:a |an )?(?:function|class|module|endpoint)",
            r"\bgenerate (?:the )?code\b",
        ),
        (),
    ),
    (
        "security_audit",
        (r"\bsecurity\b", r"\bvulnerab\w*", r"\bsecrets?\b", r"\bowasp\b", r"\bcve\b"),
        (),
    ),
    (
        "debugging",
        (r"\btraceback\b", r"\bstack ?trace\b", r"\bdebug\w*", r"\bexceptions?\b", r"\bcrash\w*"),
        (),
    ),
    ("testing", (r"\btests?\b", r"\btesting\b", r"\bpytest\b", r"\bcoverage\b"), ()),
    ("code_review", (r"\breview\w*", r"\bcode quality\b", r"\brefactor\w*", r"\bduplicat\w*"), ()),
    ("documentation", (r"\bdocument\w*", r"\breadme\b", r"\bdocs\b"), ()),
    (
        "deployment_readiness",
        (r"\bdeploy\w*", r"\bdocker\w*", r"\bci/?cd\b", r"\bpipelines?\b"),
        (),
    ),
    (
        "project_generation",
        (r"\bnew project\b", r"\bscaffold\w*", r"\bbootstrap\b", r"\bblueprint\b"),
        (),
    ),
    (
        "architecture_review",
        (r"\barchitecture\b", r"\bstructure\b", r"\btech(?:nology)? stack\b", r"\bframeworks?\b"),
        (),
    ),
    (
        "rag_assistant",
        (r"\bwhere (?:is|are)\b", r"\bhow does\b", r"\bexplain\b", r"\bwhat does\b"),
        (),
    ),
)


class IntentMatch(BaseModel):
    workflow_name: str | None = None
    matched_terms: list[str] = Field(default_factory=list)


def classify_intent(instruction: str) -> IntentMatch:
    """Return the first workflow whose rule matches, or an empty match."""
    text = (instruction or "").lower()
    for workflow, patterns, required in _INTENT_RULES:
        hits = [m.group(0) for p in patterns if (m := re.search(p, text))]
        if not hits:
            continue
        if required:
            req_hits = [m.group(0) for p in required if (m := re.search(p, text))]
            if not req_hits:
                continue
            hits += req_hits
        return IntentMatch(workflow_name=workflow, matched_terms=hits)
    return IntentMatch()
