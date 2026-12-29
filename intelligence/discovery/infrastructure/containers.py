"""Safe static Dockerfile, Containerfile, and Docker Compose discovery (Phase D).

Extracts structural metadata only:
    - Never executes Docker commands or pulls images.
    - Never retains ARG/ENV values, passwords, tokens, raw command arrays,
      or credential-bearing registry/service URLs.
    - Always emits ``CONFIGURATION_CONFIRMED`` with ``snippet=None`` and
      ``runtime_verified: False``.
"""

from __future__ import annotations

import re
from typing import Any

import yaml

from intelligence.discovery.agents.scope import _SECRET_LIKE_LITERAL_RE
from intelligence.evidence.collector import sanitize_snippet
from intelligence.repository.scanner import ScannedFile
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch

_COMPOSE_RE = re.compile(r"^(?:docker-)?compose[A-Za-z0-9_.\-]*\.ya?ml$")
_FROM_RE = re.compile(
    r"^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+[Aa][Ss]\s+([A-Za-z0-9_.\-]+))?",
    re.IGNORECASE,
)
_EXPOSE_RE = re.compile(r"^\s*EXPOSE\s+(.+)$", re.IGNORECASE)
_WORKDIR_RE = re.compile(r"^\s*WORKDIR\s+(\S+)", re.IGNORECASE)
_COPY_FROM_RE = re.compile(r"^\s*COPY\s+.*--from=([A-Za-z0-9_.\-]+)", re.IGNORECASE)
_ROLE_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("database", ("postgres", "mysql", "mariadb", "mongo", "sqlite", "mssql", "oracle", "cockroach", "chroma", "qdrant", "milvus", "neo4j", "pgvector", "elastic", "opensearch")),
    ("cache", ("redis", "valkey", "memcached", "dragonfly")),
    ("message_broker", ("rabbitmq", "kafka", "nats", "pulsar", "activemq", "redpanda")),
)


def _sanitize_image_ref(raw: str) -> str:
    cleaned = raw.strip()
    if "@" in cleaned and "sha256:" not in cleaned.lower():
        # Strip any accidental registry userinfo before '@'.
        cleaned = cleaned.split("@", 1)[1]
    if _SECRET_LIKE_LITERAL_RE.search(cleaned):
        return "[REDACTED_IMAGE]"
    san = sanitize_snippet(cleaned, max_length=100)
    return san if (san and "REDACTED" not in san) else "[REDACTED_IMAGE]"


def _image_family(image_ref: str) -> str:
    if image_ref.startswith("[REDACTED"):
        return "unknown"
    no_digest = image_ref.split("@", 1)[0]
    name = no_digest.split(":", 1)[0].rsplit("/", 1)[-1].lower()
    return name[:40] or "unknown"


def _sanitize_port(raw: Any) -> str | None:
    if isinstance(raw, int):
        return str(raw)
    if isinstance(raw, str):
        # Retain only host:container/proto numeric patterns (strip IPv4/IPv6 bind host, no tokens).
        m = re.match(
            r"^(?:\d{1,3}(?:\.\d{1,3}){3}:|\[[0-9A-Fa-f:]+\]:)?(\d{1,5}(?::\d{1,5})?(?:/(?:tcp|udp))?)$",
            raw.strip(),
        )
        if m:
            return m.group(1)
    if isinstance(raw, dict):
        target = raw.get("target")
        pub = raw.get("published")
        if isinstance(target, (int, str)) and str(target).isdigit():
            return f"{pub}:{target}" if isinstance(pub, (int, str)) and str(pub).isdigit() else str(target)
    return None


def _classify_compose_role(service_name: str, image_ref: str | None) -> str:
    haystack = f"{service_name} {image_ref or ''}".lower()
    for role, tokens in _ROLE_HINTS:
        if any(tok in haystack for tok in tokens):
            return role
    if any(tok in haystack for tok in ("worker", "celery", "scheduler", "beat")):
        return "worker"
    if any(tok in haystack for tok in ("web", "frontend", "api", "backend", "app", "nginx", "proxy")):
        return "web"
    return "service"


def _is_dockerfile(filename: str) -> bool:
    low = filename.lower()
    return low in {"dockerfile", "containerfile"} or low.startswith(("dockerfile.", "containerfile."))


def _is_compose_file(filename: str) -> bool:
    return bool(_COMPOSE_RE.match(filename.lower()))


def parse_dockerfile(file: ScannedFile) -> TechnologyMatch | None:
    """Parse one Dockerfile / Containerfile safely into structured stage metadata."""
    filename = file.filename or file.relative_path.rsplit("/", 1)[-1]
    if not _is_dockerfile(filename):
        return None

    stages: list[dict[str, Any]] = []
    stage_aliases: set[str] = set()
    base_images: list[str] = []
    image_families: set[str] = set()
    exposed_ports: list[str] = []
    workdirs: list[str] = []
    copy_from_refs: list[str] = []
    has_healthcheck = False
    instruction_counts: dict[str, int] = {}

    for raw_line in file.content.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        keyword = stripped.split(None, 1)[0].upper()
        instruction_counts[keyword] = instruction_counts.get(keyword, 0) + 1
        if keyword == "FROM":
            m = _FROM_RE.match(stripped)
            if m:
                raw_img = m.group(1)
                alias = m.group(2)
                img = raw_img if raw_img in stage_aliases else _sanitize_image_ref(raw_img)
                if raw_img not in stage_aliases:
                    base_images.append(img)
                    image_families.add(_image_family(img))
                if alias:
                    stage_aliases.add(alias)
                if len(stages) < 20:
                    stages.append(
                        {
                            "base_image": img,
                            "alias": alias,
                            "derives_from_stage": raw_img in stage_aliases and raw_img != alias,
                        }
                    )
        elif keyword == "EXPOSE":
            em = _EXPOSE_RE.match(stripped)
            if em:
                for tok in em.group(1).split():
                    port = _sanitize_port(tok)
                    if port and len(exposed_ports) < 20:
                        exposed_ports.append(port)
        elif keyword == "WORKDIR":
            wm = _WORKDIR_RE.match(stripped)
            if wm and "$" not in wm.group(1) and not _SECRET_LIKE_LITERAL_RE.search(wm.group(1)):
                if len(workdirs) < 10:
                    workdirs.append(wm.group(1)[:80])
        elif keyword == "COPY":
            cm = _COPY_FROM_RE.match(stripped)
            if cm and len(copy_from_refs) < 20:
                copy_from_refs.append(cm.group(1))
        elif keyword == "HEALTHCHECK":
            has_healthcheck = True

    is_multistage = len(stages) > 1
    if is_multistage:
        for idx, stage in enumerate(stages):
            stage["role"] = "runtime" if idx == len(stages) - 1 else "build"
    elif stages:
        stages[0]["role"] = "runtime"

    # Preserve exact display name "Docker Image" for existing scanner tests.
    display_name = "Containerfile Image" if filename.lower().startswith("containerfile") else "Docker Image"
    details: dict[str, Any] = {
        "technology": "container_image",
        "file_kind": "containerfile" if filename.lower().startswith("containerfile") else "dockerfile",
        "is_multistage": is_multistage,
        "stage_count": len(stages),
        "stages": stages,
        "stage_aliases": sorted(stage_aliases)[:20],
        "base_images": base_images[:20],
        "image_families": sorted(image_families)[:20],
        "exposed_ports": exposed_ports,
        "workdirs": workdirs,
        "copy_from_stages": copy_from_refs,
        "has_healthcheck": has_healthcheck,
        "has_cmd_or_entrypoint": bool(instruction_counts.get("CMD") or instruction_counts.get("ENTRYPOINT")),
        "run_step_count": instruction_counts.get("RUN", 0),
        "env_instruction_count": instruction_counts.get("ENV", 0),
        "arg_instruction_count": instruction_counts.get("ARG", 0),
        "detection_method": "dockerfile_static_parse",
        "runtime_verified": False,
    }
    return TechnologyMatch(
        name=display_name,
        category="container",
        status=EvidenceStatus.CONFIGURATION_CONFIRMED,
        evidence=[
            EvidenceItem(
                source=file.relative_path,
                file_path=file.relative_path,
                line_start=1,
                line_end=min(file.line_count, 40) if file.line_count else None,
                snippet=None,
                status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                confidence=0.98,
                collector="infrastructure_detector",
                details=details,
            )
        ],
        notes=(
            f"{display_name}: {len(stages)} stage(s)"
            + (" (multi-stage)" if is_multistage else "")
            + (f", exposed port(s): {', '.join(exposed_ports)}." if exposed_ports else ".")
            + " Static configuration only; image build/runtime is not verified."
        ),
    )


def parse_compose_file(file: ScannedFile) -> tuple[TechnologyMatch | None, bool]:
    """Parse one Docker Compose YAML file safely. Returns ``(match, ok)``."""
    filename = file.filename or file.relative_path.rsplit("/", 1)[-1]
    if not _is_compose_file(filename):
        return None, True

    try:
        data = yaml.safe_load(file.content)
    except (yaml.YAMLError, ValueError, TypeError):
        return None, False

    if not isinstance(data, dict):
        return None, False

    raw_services = data.get("services")
    services_dict: dict[str, Any] = raw_services if isinstance(raw_services, dict) else {}
    networks_raw = data.get("networks")
    volumes_raw = data.get("volumes")
    networks = sorted(str(k)[:60] for k in networks_raw)[:30] if isinstance(networks_raw, dict) else []
    volumes = sorted(str(k)[:60] for k in volumes_raw)[:30] if isinstance(volumes_raw, dict) else []

    services: list[dict[str, Any]] = []
    topology_edges: list[dict[str, str]] = []
    services_truncated = False

    for svc_name in sorted(str(k) for k in services_dict):
        svc_cfg = services_dict.get(svc_name)
        if not isinstance(svc_cfg, dict):
            continue
        safe_name = svc_name[:60]
        raw_img = svc_cfg.get("image")
        san_img = _sanitize_image_ref(raw_img) if isinstance(raw_img, str) else None
        has_build = "build" in svc_cfg
        ports: list[str] = []
        raw_ports = svc_cfg.get("ports")
        if isinstance(raw_ports, list):
            for p in raw_ports[:20]:
                sp = _sanitize_port(p)
                if sp:
                    ports.append(sp)

        deps: list[str] = []
        raw_deps = svc_cfg.get("depends_on")
        if isinstance(raw_deps, list):
            deps = sorted(str(d)[:60] for d in raw_deps[:20])
        elif isinstance(raw_deps, dict):
            deps = sorted(str(k)[:60] for k in raw_deps)[:20]
        for dep in deps:
            if len(topology_edges) < 100:
                topology_edges.append({"source": safe_name, "target": dep, "relation": "depends_on"})

        profiles_raw = svc_cfg.get("profiles")
        profiles = (
            sorted(str(pr)[:40] for pr in profiles_raw[:15])
            if isinstance(profiles_raw, list)
            else []
        )
        svc_networks_raw = svc_cfg.get("networks")
        svc_networks: list[str] = []
        if isinstance(svc_networks_raw, list):
            svc_networks = sorted(str(n)[:60] for n in svc_networks_raw[:15])
        elif isinstance(svc_networks_raw, dict):
            svc_networks = sorted(str(k)[:60] for k in svc_networks_raw)[:15]

        role = _classify_compose_role(safe_name, san_img)
        env_raw = svc_cfg.get("environment")
        env_key_count = len(env_raw) if isinstance(env_raw, (dict, list)) else 0
        if len(services) < 50:
            services.append(
                {
                    "name": safe_name,
                    "role": role,
                    "image": san_img,
                    "has_build": has_build,
                    "ports": ports,
                    "depends_on": deps,
                    "profiles": profiles,
                    "networks": svc_networks,
                    "has_healthcheck": isinstance(svc_cfg.get("healthcheck"), dict),
                    "environment_entry_count": env_key_count,
                }
            )
        else:
            services_truncated = True

    details: dict[str, Any] = {
        "technology": "docker_compose",
        "service_count": len(services_dict),
        "services": services,
        "services_truncated": services_truncated,
        "topology_edges": topology_edges,
        "networks": networks,
        "volumes": volumes,
        "data_services": sorted(
            s["name"] for s in services if s["role"] in {"database", "cache", "message_broker"}
        ),
        "detection_method": "docker_compose_yaml_parse",
        "runtime_verified": False,
    }
    return (
        TechnologyMatch(
            name="Docker Compose",
            category="orchestration",
            status=EvidenceStatus.CONFIGURATION_CONFIRMED,
            evidence=[
                EvidenceItem(
                    source=file.relative_path,
                    file_path=file.relative_path,
                    line_start=1,
                    line_end=min(file.line_count, 40) if file.line_count else None,
                    snippet=None,
                    status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                    confidence=0.98,
                    collector="infrastructure_detector",
                    details=details,
                )
            ],
            notes=(
                f"Docker Compose: {len(services_dict)} service(s), "
                f"{len(topology_edges)} depends_on edge(s). "
                "Static configuration only; services are not verified as running."
            ),
        ),
        True,
    )
