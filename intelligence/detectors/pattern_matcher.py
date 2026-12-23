"""Reusable pattern matching engine with strict evidence separation."""

from __future__ import annotations

import re
from dataclasses import dataclass

from intelligence.evidence.collector import make_line_evidence
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch


@dataclass(frozen=True)
class DetectionRule:
    """Declarative rule separating source confirmation from config confirmation."""

    name: str
    category: str
    source_patterns: tuple[re.Pattern[str], ...]
    dependency_names: tuple[str, ...] = ()
    extensions: tuple[str, ...] = ()
    notes: str | None = None


def evaluate_detection_rules(
    files: list[ScannedFile],
    deps: list[DeclaredDependency],
    rules: tuple[DetectionRule, ...],
    *,
    collector: str,
) -> list[TechnologyMatch]:
    """Evaluate rules across scanned files and manifest dependencies without guessing."""
    dep_index: dict[str, list[DeclaredDependency]] = {}
    for dep in deps:
        dep_index.setdefault(dep.name.lower(), []).append(dep)

    matches: list[TechnologyMatch] = []
    for rule in rules:
        source_ev: list[EvidenceItem] = []
        config_ev: list[EvidenceItem] = []

        for f in files:
            if rule.extensions and f.extension not in rule.extensions:
                continue
            for line_no, line in enumerate(f.content.splitlines(), start=1):
                if any(pat.search(line) for pat in rule.source_patterns):
                    source_ev.append(
                        make_line_evidence(
                            f,
                            line_number=line_no,
                            snippet=line,
                            collector=collector,
                            status=EvidenceStatus.SOURCE_CONFIRMED,
                        )
                    )
                    if len(source_ev) >= 5:
                        break
            if len(source_ev) >= 5:
                break

        for dep_name in rule.dependency_names:
            for dep in dep_index.get(dep_name.lower(), []):
                config_ev.append(
                    EvidenceItem(
                        source=f"{dep.manifest_file}:{dep.line_number}",
                        file_path=dep.manifest_file,
                        line_start=dep.line_number,
                        line_end=dep.line_number,
                        snippet=f"{dep.name} {dep.version or ''}".strip(),
                        status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                        confidence=0.9,
                        collector=collector,
                    )
                )

        if source_ev:
            matches.append(
                TechnologyMatch(
                    name=rule.name,
                    category=rule.category,
                    status=EvidenceStatus.SOURCE_CONFIRMED,
                    evidence=source_ev + config_ev[:2],
                    notes=rule.notes,
                )
            )
        elif config_ev:
            matches.append(
                TechnologyMatch(
                    name=rule.name,
                    category=rule.category,
                    status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                    evidence=config_ev[:3],
                    notes="Declared in dependency/configuration manifest; no active source usage confirmed.",
                )
            )
    return matches
