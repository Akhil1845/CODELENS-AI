"""Infrastructure, Docker, CI/CD, and migration discovery."""

from __future__ import annotations

from intelligence.repository.scanner import ScannedFile
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch


def detect_infrastructure(files: list[ScannedFile]) -> list[TechnologyMatch]:
    matches: list[TechnologyMatch] = []
    for f in files:
        lower = f.relative_path.lower()
        name = lower.rsplit("/", 1)[-1]
        kind: tuple[str, str] | None = None
        if name == "dockerfile" or name.startswith("dockerfile."):
            kind = ("Docker Image", "container")
        elif name in {"docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"}:
            kind = ("Docker Compose", "orchestration")
        elif lower.startswith(".github/workflows/") and (lower.endswith(".yml") or lower.endswith(".yaml")):
            kind = ("GitHub Actions Workflow", "ci_cd")
        elif name == "alembic.ini":
            kind = ("Alembic Migrations", "database_migration")
        elif name == "vercel.json":
            kind = ("Vercel Config", "deployment")

        if kind:
            matches.append(
                TechnologyMatch(
                    name=kind[0],
                    category=kind[1],
                    status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                    evidence=[
                        EvidenceItem(
                            source=f.relative_path,
                            file_path=f.relative_path,
                            line_start=1,
                            line_end=min(f.line_count, 20),
                            status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                            confidence=1.0,
                            collector="infrastructure_detector",
                        )
                    ],
                )
            )
    return matches
