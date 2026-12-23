# Project Intelligence Module (`intelligence/`)

**Owner:** Member 3 — Project Intelligence

## Responsibilities
- Repository ingestion from GitHub URLs (`ingestion/`)
- Static file & manifest scanning (`repository/`, `scanners/`)
- Evidence-backed discovery of languages, frameworks, dependencies, databases, APIs, LLMs, AI agents, RAG pipelines, and infrastructure (`discovery/`)
- Architecture summary & intelligence report generation (`architecture/`, `reports/`)

## Evidence Discipline
- Every detection attaches verifiable `EvidenceItem` records (file path, line span, snippet).
- Dependency declarations (`requirements.txt`, `package.json`) yield `configuration_confirmed`.
- Active source imports/calls/routes yield `source_confirmed`.
- Never infer an AI agent merely from a class name containing `Agent`, and never infer an active LLM or RAG system merely from an installed package name.
