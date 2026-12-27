"""Programming language discovery aligned with the repository scanner catalog."""

from __future__ import annotations

from collections import defaultdict

from intelligence.repository.scanner import DEFAULT_EXTENSION_CLASSIFICATIONS, ScannedFile
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch

# Infrastructure extensions that are still programming/IaC languages (excludes
# manifests, configs, docs, templates, and special files like Dockerfile).
_INFRA_LANGUAGE_EXTENSIONS: frozenset[str] = frozenset({".tf"})


def _resolve_source_language(file: ScannedFile) -> str | None:
    """Return language name for scannable source files using scanner classification."""
    if not file.is_readable or file.scan_status != "scanned":
        return None
    if file.is_special_file:
        return None

    ext = file.extension.lower()
    category = file.category
    language = file.language.strip().lower()

    # Support legacy/minimal 6-arg ScannedFile instances whose category defaults to "other".
    if category == "other" and ext in DEFAULT_EXTENSION_CLASSIFICATIONS:
        default_lang, default_cat = DEFAULT_EXTENSION_CLASSIFICATIONS[ext]
        category = default_cat
        if not language or language in {"unknown", "other"}:
            language = default_lang

    if not language or language in {"unknown", "other"}:
        return None
    if category == "code":
        return language
    if category == "infrastructure" and ext in _INFRA_LANGUAGE_EXTENSIONS:
        return language
    return None


def detect_languages(files: list[ScannedFile]) -> list[TechnologyMatch]:
    """Detect programming languages backed by scanned source files."""
    by_lang: dict[str, list[ScannedFile]] = defaultdict(list)
    for f in files:
        lang = _resolve_source_language(f)
        if lang:
            by_lang[lang].append(f)

    results: list[TechnologyMatch] = []
    for lang, lang_files in sorted(by_lang.items()):
        total_lines = sum(item.line_count for item in lang_files)
        evidence = [
            EvidenceItem(
                source=item.relative_path,
                file_path=item.relative_path,
                line_start=1 if item.line_count >= 1 else None,
                line_end=item.line_count if item.line_count >= 1 else None,
                status=EvidenceStatus.SOURCE_CONFIRMED,
                confidence=1.0,
                collector="language_detector",
                details={
                    "line_count": item.line_count,
                    "extension": item.extension,
                    "category": item.category,
                },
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
