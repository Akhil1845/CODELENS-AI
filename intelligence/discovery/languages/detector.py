"""Programming language discovery from verified repository files."""

from __future__ import annotations

from collections import defaultdict

from intelligence.repository.scanner import ScannedFile
from shared.constants import SUPPORTED_CODE_EXTENSIONS
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch


def detect_languages(files: list[ScannedFile]) -> list[TechnologyMatch]:
    """Detect programming languages backed by actual source files."""
    by_lang: dict[str, list[ScannedFile]] = defaultdict(list)
    for f in files:
        lang = SUPPORTED_CODE_EXTENSIONS.get(f.extension)
        if lang:
            by_lang[lang].append(f)

    results: list[TechnologyMatch] = []
    for lang, lang_files in sorted(by_lang.items()):
        total_lines = sum(item.line_count for item in lang_files)
        evidence = [
            EvidenceItem(
                source=item.relative_path,
                file_path=item.relative_path,
                line_start=1,
                line_end=item.line_count,
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=1.0,
                collector="language_detector",
                details={"line_count": item.line_count},
            )
            for item in lang_files[:5]
        ]
        results.append(
            TechnologyMatch(
                name=lang,
                category="language",
                status=EvidenceStatus.SOURCE_CONFIRMED,
                evidence=evidence,
                notes=f"{len(lang_files)} file(s), {total_lines} lines.",
            )
        )
    return results
