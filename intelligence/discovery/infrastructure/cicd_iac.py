"""Safe static CI/CD, Terraform IaC, Kubernetes/Helm, and deployment config discovery.

Never executes CI pipelines, Terraform, Helm, or shell commands, and never
captures secret values, ``${{ secrets.* }}`` bindings, Kubernetes Secret data,
Terraform variable defaults, or raw shell script bodies.
"""

from __future__ import annotations

import json
import re
from typing import Any

import yaml

from intelligence.discovery.agents.scope import _SECRET_LIKE_LITERAL_RE
from intelligence.discovery.infrastructure.containers import _sanitize_image_ref
from intelligence.evidence.collector import sanitize_snippet
from intelligence.repository.scanner import ScannedFile
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch

_K8S_KINDS: frozenset[str] = frozenset(
    {
        "Deployment",
        "StatefulSet",
        "DaemonSet",
        "Service",
        "Ingress",
        "ConfigMap",
        "Secret",
        "Job",
        "CronJob",
        "HorizontalPodAutoscaler",
        "PersistentVolumeClaim",
        "NetworkPolicy",
    }
)
_DEPLOY_HINTS: tuple[str, ...] = ("deploy", "release", "publish", "push-image", "docker/build-push", "aws-actions", "cloud-run", "vercel", "netlify", "flyctl")

_TF_BLOCK_RE = re.compile(
    r"""^\s*(provider|resource|data|module|variable|output)\s+"([A-Za-z0-9_.\-]+)"(?:\s+"([A-Za-z0-9_.\-]+)")?\s*\{""",
    re.MULTILINE,
)
_TF_BACKEND_RE = re.compile(r"""^\s*backend\s+"([A-Za-z0-9_.\-]+)"\s*\{""", re.MULTILINE)
_TF_REQ_PROV_HDR_RE = re.compile(r"""\brequired_providers\s*\{""")
_TF_KV_RE = re.compile(r"""\b([A-Za-z_][A-Za-z0-9_\-]*)\s*=\s*\{([^}]*)\}""", re.DOTALL)
_JENKINS_STAGE_RE = re.compile(r"""\bstage\s*\(\s*['"]([^'"]+)['"]\s*\)""")
_JENKINS_AGENT_RE = re.compile(r"""\bagent\s+(any|none|\{)""")
_MAKE_TARGET_RE = re.compile(r"""^([A-Za-z0-9_.\-]+)\s*:(?!=)""", re.MULTILINE)


def _safe_label(raw: Any, max_len: int = 80) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned or "${{" in cleaned or _SECRET_LIKE_LITERAL_RE.search(cleaned):
        return None
    san = sanitize_snippet(cleaned, max_length=max_len)
    return san if (san and "REDACTED" not in san) else None


def _sanitize_action_ref(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned or "${{" in cleaned or _SECRET_LIKE_LITERAL_RE.search(cleaned):
        return None
    return cleaned[:100]


def parse_github_actions(file: ScannedFile) -> tuple[TechnologyMatch | None, bool]:
    rel_l = file.relative_path.replace("\\", "/").lower()
    if not (rel_l.startswith(".github/workflows/") and rel_l.endswith((".yml", ".yaml"))):
        return None, True
    try:
        data = yaml.safe_load(file.content)
    except (yaml.YAMLError, ValueError, TypeError):
        return None, False
    if not isinstance(data, dict):
        return None, False

    wf_name = _safe_label(data.get("name"))
    # PyYAML parses bare `on:` as boolean True.
    on_raw = data.get("on", data.get(True))
    triggers: list[str] = []
    has_branch_filter = False
    has_path_filter = False
    if isinstance(on_raw, str):
        triggers = [on_raw[:40]]
    elif isinstance(on_raw, list):
        triggers = sorted(str(t)[:40] for t in on_raw[:20])
    elif isinstance(on_raw, dict):
        triggers = sorted(str(k)[:40] for k in on_raw)[:20]
        for v in on_raw.values():
            if isinstance(v, dict):
                if "branches" in v or "branches-ignore" in v:
                    has_branch_filter = True
                if "paths" in v or "paths-ignore" in v:
                    has_path_filter = True

    jobs_raw = data.get("jobs")
    jobs_dict: dict[str, Any] = jobs_raw if isinstance(jobs_raw, dict) else {}
    job_ids: list[str] = []
    runners: set[str] = set()
    has_matrix = False
    total_steps = 0
    action_refs: set[str] = set()
    reusable_wfs: set[str] = set()
    has_services = False
    has_container = False
    has_artifact = False
    has_cache = False
    has_deploy = False

    for jid in sorted(str(k) for k in jobs_dict):
        jcfg = jobs_dict.get(jid)
        if not isinstance(jcfg, dict):
            continue
        job_ids.append(jid[:60])
        runs_on = jcfg.get("runs-on")
        if isinstance(runs_on, str):
            runners.add(runs_on[:50])
        elif isinstance(runs_on, list):
            for r in runs_on[:5]:
                runners.add(str(r)[:50])
        strat = jcfg.get("strategy")
        if isinstance(strat, dict) and "matrix" in strat:
            has_matrix = True
        if jcfg.get("services"):
            has_services = True
        if jcfg.get("container"):
            has_container = True
        job_uses = _sanitize_action_ref(jcfg.get("uses"))
        if job_uses and (".yml" in job_uses or ".yaml" in job_uses):
            reusable_wfs.add(job_uses)
        steps = jcfg.get("steps")
        if isinstance(steps, list):
            total_steps += len(steps)
            for step in steps[:60]:
                if not isinstance(step, dict):
                    continue
                uses_ref = _sanitize_action_ref(step.get("uses"))
                if uses_ref:
                    action_refs.add(uses_ref)
                    low_u = uses_ref.lower()
                    if "upload-artifact" in low_u or "download-artifact" in low_u:
                        has_artifact = True
                    if "actions/cache" in low_u:
                        has_cache = True
                    if any(h in low_u for h in _DEPLOY_HINTS):
                        has_deploy = True
        if any(h in jid.lower() for h in ("deploy", "release", "publish")):
            has_deploy = True

    details: dict[str, Any] = {
        "technology": "github_actions",
        "workflow_name": wf_name,
        "triggers": triggers,
        "has_branch_filter": has_branch_filter,
        "has_path_filter": has_path_filter,
        "job_count": len(job_ids),
        "jobs": job_ids[:30],
        "runners": sorted(runners)[:20],
        "has_matrix": has_matrix,
        "step_count": total_steps,
        "actions_used": sorted(action_refs)[:30],
        "reusable_workflows": sorted(reusable_wfs)[:15],
        "has_container": has_container,
        "has_services": has_services,
        "has_artifacts": has_artifact,
        "has_cache": has_cache,
        "has_deploy_indicator": has_deploy,
        "detection_method": "github_actions_yaml_parse",
        "runtime_verified": False,
    }
    return (
        TechnologyMatch(
            name="GitHub Actions Workflow",
            category="ci_cd",
            status=EvidenceStatus.CONFIGURATION_CONFIRMED,
            evidence=[
                EvidenceItem(
                    source=file.relative_path,
                    file_path=file.relative_path,
                    line_start=1,
                    line_end=min(file.line_count, 30) if file.line_count else None,
                    snippet=None,
                    status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                    confidence=0.98,
                    collector="infrastructure_detector",
                    details=details,
                )
            ],
            notes=(
                f"GitHub Actions workflow ({wf_name or file.filename}): "
                f"{len(job_ids)} job(s), {total_steps} step(s). "
                "Static configuration only; execution is not verified."
            ),
        ),
        True,
    )


def parse_other_cicd(file: ScannedFile) -> tuple[TechnologyMatch | None, bool]:
    rel_l = file.relative_path.replace("\\", "/").lower()
    fname = (file.filename or rel_l.rsplit("/", 1)[-1]).lower()

    if fname.startswith("jenkinsfile"):
        j_stages = _JENKINS_STAGE_RE.findall(file.content)[:30]
        agent_m = _JENKINS_AGENT_RE.search(file.content)
        stage_low = " ".join(j_stages).lower()
        return (
            TechnologyMatch(
                name="Jenkins Pipeline",
                category="ci_cd",
                status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                evidence=[
                    EvidenceItem(
                        source=file.relative_path,
                        file_path=file.relative_path,
                        line_start=1,
                        line_end=min(file.line_count, 30) if file.line_count else None,
                        snippet=None,
                        status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                        confidence=0.95,
                        collector="infrastructure_detector",
                        details={
                            "technology": "jenkins",
                            "stages": j_stages,
                            "stage_count": len(j_stages),
                            "agent_declared": agent_m is not None,
                            "has_build_stage": "build" in stage_low,
                            "has_test_stage": "test" in stage_low,
                            "has_deploy_stage": "deploy" in stage_low,
                            "runtime_verified": False,
                        },
                    )
                ],
                notes=f"Jenkinsfile: {len(j_stages)} stage(s). Static config only.",
            ),
            True,
        )

    ci_specs = {
        ".gitlab-ci.yml": ("GitLab CI", "gitlab_ci"),
        ".gitlab-ci.yaml": ("GitLab CI", "gitlab_ci"),
        "azure-pipelines.yml": ("Azure Pipelines", "azure_pipelines"),
        "azure-pipelines.yaml": ("Azure Pipelines", "azure_pipelines"),
        "bitbucket-pipelines.yml": ("Bitbucket Pipelines", "bitbucket_pipelines"),
        "bitbucket-pipelines.yaml": ("Bitbucket Pipelines", "bitbucket_pipelines"),
    }
    if fname in ci_specs or rel_l in {".circleci/config.yml", ".circleci/config.yaml"}:
        disp, tid = ci_specs.get(fname, ("CircleCI", "circleci"))
        try:
            data = yaml.safe_load(file.content)
        except (yaml.YAMLError, ValueError, TypeError):
            return None, False
        if not isinstance(data, dict):
            return None, False

        stages: list[str] = []
        jobs: list[str] = []
        if tid == "gitlab_ci":
            if isinstance(data.get("stages"), list):
                stages = [str(s)[:40] for s in data["stages"][:20]]
            reserved = {"stages", "variables", "image", "services", "before_script", "after_script", "cache", "include", "default", "workflow"}
            jobs = sorted(str(k)[:50] for k, v in data.items() if str(k) not in reserved and isinstance(v, dict) and not str(k).startswith("."))[:30]
        elif tid == "azure_pipelines":
            if isinstance(data.get("stages"), list):
                stages = [str(s.get("stage", ""))[:40] for s in data["stages"][:20] if isinstance(s, dict)]
            if isinstance(data.get("jobs"), list):
                jobs = [str(j.get("job", ""))[:50] for j in data["jobs"][:20] if isinstance(j, dict)]
        elif tid == "circleci":
            if isinstance(data.get("jobs"), dict):
                jobs = sorted(str(k)[:50] for k in data["jobs"])[:30]
            if isinstance(data.get("workflows"), dict):
                stages = sorted(str(k)[:40] for k in data["workflows"] if k != "version")[:20]
        elif tid == "bitbucket_pipelines":
            pipes = data.get("pipelines")
            if isinstance(pipes, dict):
                stages = sorted(str(k)[:40] for k in pipes)[:20]

        all_names = " ".join(stages + jobs).lower()
        return (
            TechnologyMatch(
                name=disp,
                category="ci_cd",
                status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                evidence=[
                    EvidenceItem(
                        source=file.relative_path,
                        file_path=file.relative_path,
                        line_start=1,
                        line_end=min(file.line_count, 30) if file.line_count else None,
                        snippet=None,
                        status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                        confidence=0.95,
                        collector="infrastructure_detector",
                        details={
                            "technology": tid,
                            "stages": stages,
                            "jobs": jobs,
                            "stage_count": len(stages),
                            "job_count": len(jobs),
                            "has_build_stage": "build" in all_names,
                            "has_test_stage": "test" in all_names,
                            "has_deploy_stage": "deploy" in all_names,
                            "has_cache": "cache" in data,
                            "has_artifacts": "artifacts" in file.content.lower(),
                            "runtime_verified": False,
                        },
                    )
                ],
                notes=f"{disp}: {len(stages)} stage(s), {len(jobs)} job(s). Static config only.",
            ),
            True,
        )
    return None, True


def _extract_braced_body(text: str, open_brace_idx: int) -> str:
    """Return the content inside balanced braces starting at ``open_brace_idx``."""
    depth = 0
    for idx in range(open_brace_idx, len(text)):
        ch = text[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[open_brace_idx + 1 : idx]
    return ""


def _strip_hcl_comments(text: str) -> str:
    """Strip ``#``, ``//``, and ``/* */`` comments outside double-quoted HCL strings."""
    out: list[str] = []
    i = 0
    n = len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            if end == -1:
                break
            out.extend("\n" for c in text[i + 2 : end] if c == "\n")
            i = end + 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def parse_terraform(file: ScannedFile) -> tuple[TechnologyMatch | None, bool]:
    if file.extension.lower() != ".tf":
        return None, True
    cleaned = _strip_hcl_comments(file.content)
    if cleaned.count("{") != cleaned.count("}"):
        return None, False
    providers: set[str] = set()
    req_providers: dict[str, dict[str, str | None]] = {}
    resource_types: set[str] = set()
    data_types: set[str] = set()
    modules: list[dict[str, str | None]] = []
    variables: list[str] = []
    outputs: list[str] = []
    backends: set[str] = set()
    resources_list: list[dict[str, str]] = []

    for bm in _TF_BACKEND_RE.finditer(cleaned):
        backends.add(bm.group(1)[:40])

    for rp_m in _TF_REQ_PROV_HDR_RE.finditer(cleaned):
        rp_body = _extract_braced_body(cleaned, rp_m.end() - 1)
        for kv_m in _TF_KV_RE.finditer(rp_body):
            pname = kv_m.group(1)[:50]
            body = kv_m.group(2)
            src_m = re.search(r'\bsource\s*=\s*"([^"]+)"', body)
            ver_m = re.search(r'\bversion\s*=\s*"([^"]+)"', body)
            req_providers[pname] = {
                "source": _safe_label(src_m.group(1), 80) if src_m else None,
                "version": _safe_label(ver_m.group(1), 40) if ver_m else None,
            }
            providers.add(pname)

    for m in _TF_BLOCK_RE.finditer(cleaned):
        bkind, first, second = m.group(1), m.group(2), m.group(3)
        if bkind == "provider":
            providers.add(first[:50])
        elif bkind == "resource":
            resource_types.add(first[:80])
            if len(resources_list) < 50:
                resources_list.append({"type": first[:80], "name": (second or "")[:80], "file_path": file.relative_path})
        elif bkind == "data":
            data_types.add(first[:80])
        elif bkind == "module":
            if len(modules) < 30:
                modules.append({"name": first[:60], "file_path": file.relative_path})
        elif bkind == "variable":
            if len(variables) < 50:
                variables.append(first[:60])
        elif bkind == "output":
            if len(outputs) < 50:
                outputs.append(first[:60])

    return (
        TechnologyMatch(
            name="Terraform IaC",
            category="iac",
            status=EvidenceStatus.CONFIGURATION_CONFIRMED,
            evidence=[
                EvidenceItem(
                    source=file.relative_path,
                    file_path=file.relative_path,
                    line_start=1,
                    line_end=min(file.line_count, 40) if file.line_count else None,
                    snippet=None,
                    status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                    confidence=0.96,
                    collector="infrastructure_detector",
                    details={
                        "technology": "terraform",
                        "providers": sorted(providers)[:25],
                        "required_providers": req_providers,
                        "resource_types": sorted(resource_types)[:40],
                        "resources": resources_list,
                        "data_source_types": sorted(data_types)[:30],
                        "modules": modules,
                        "variable_names": sorted(set(variables))[:50],
                        "output_names": sorted(set(outputs))[:50],
                        "backends": sorted(backends),
                        "runtime_verified": False,
                    },
                )
            ],
            notes=(
                f"Terraform: {len(providers)} provider(s), {len(resources_list)} resource(s), "
                f"{len(modules)} module(s). Static IaC only; state/plan is not executed."
            ),
        ),
        True,
    )


def parse_kubernetes_or_helm(file: ScannedFile) -> tuple[list[TechnologyMatch], bool]:
    ext = file.extension.lower()
    fname = (file.filename or file.relative_path.rsplit("/", 1)[-1]).lower()
    if ext not in {".yml", ".yaml"}:
        return [], True

    if fname in {"chart.yaml", "chart.yml"}:
        try:
            data = yaml.safe_load(file.content)
        except (yaml.YAMLError, ValueError, TypeError):
            return [], False
        if not isinstance(data, dict) or not data.get("name"):
            return [], False
        deps_raw = data.get("dependencies")
        deps = [
            {"name": _safe_label(d.get("name"), 60), "version": _safe_label(d.get("version"), 30)}
            for d in (deps_raw[:20] if isinstance(deps_raw, list) else [])
            if isinstance(d, dict)
        ]
        return (
            [
                TechnologyMatch(
                    name="Helm Chart",
                    category="helm",
                    version=_safe_label(data.get("version"), 30),
                    status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                    evidence=[
                        EvidenceItem(
                            source=file.relative_path,
                            file_path=file.relative_path,
                            line_start=1,
                            line_end=min(file.line_count, 30) if file.line_count else None,
                            snippet=None,
                            status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                            confidence=0.98,
                            collector="infrastructure_detector",
                            details={
                                "technology": "helm",
                                "chart_name": _safe_label(data.get("name"), 60),
                                "chart_version": _safe_label(data.get("version"), 30),
                                "app_version": _safe_label(data.get("appVersion"), 30),
                                "dependency_count": len(deps_raw) if isinstance(deps_raw, list) else 0,
                                "dependencies": deps,
                                "runtime_verified": False,
                            },
                        )
                    ],
                    notes=f"Helm chart '{_safe_label(data.get('name')) or 'unknown'}'. Static config only.",
                )
            ],
            True,
        )

    # Quick pre-filter so arbitrary config YAML files aren't falsely flagged.
    if "apiVersion:" not in file.content or "kind:" not in file.content:
        return [], True
    if "{{" in file.content:
        # Helm template containing Go-template directives: record presence safely without YAML parsing.
        kind_m = re.search(r"^\s*kind:\s*([A-Za-z0-9]+)", file.content, re.MULTILINE)
        kind_val = kind_m.group(1) if kind_m else None
        if kind_val in _K8S_KINDS:
            return (
                [
                    TechnologyMatch(
                        name="Kubernetes Manifest (Helm Template)",
                        category="kubernetes",
                        status=EvidenceStatus.INFERRED,
                        evidence=[
                            EvidenceItem(
                                source=file.relative_path,
                                file_path=file.relative_path,
                                line_start=1,
                                snippet=None,
                                status=EvidenceStatus.INFERRED,
                                confidence=0.75,
                                collector="infrastructure_detector",
                                details={
                                    "technology": "kubernetes",
                                    "is_helm_template": True,
                                    "resources": [{"kind": kind_val, "name": None, "secret_data_excluded": kind_val == "Secret"}],
                                    "runtime_verified": False,
                                },
                            )
                        ],
                        notes="Helm template Kubernetes manifest; templates are not rendered or executed.",
                    )
                ],
                True,
            )
        return [], True

    try:
        docs = [d for d in yaml.safe_load_all(file.content) if isinstance(d, dict)]
    except (yaml.YAMLError, ValueError, TypeError):
        return [], False

    resources: list[dict[str, Any]] = []
    images: set[str] = set()
    kinds: set[str] = set()

    for doc in docs:
        kind = doc.get("kind")
        if not isinstance(kind, str) or kind not in _K8S_KINDS:
            continue
        meta_raw = doc.get("metadata")
        meta: dict[str, Any] = meta_raw if isinstance(meta_raw, dict) else {}
        res_name = _safe_label(meta.get("name"), 80)
        ns = _safe_label(meta.get("namespace"), 60)
        kinds.add(kind)
        entry: dict[str, Any] = {"kind": kind, "name": res_name, "namespace": ns}

        # CRITICAL: Never inspect Secret data / stringData!
        if kind == "Secret":
            entry["secret_data_excluded"] = True
        else:
            spec_raw = doc.get("spec")
            spec: dict[str, Any] = spec_raw if isinstance(spec_raw, dict) else {}
            if kind in {"Deployment", "StatefulSet", "DaemonSet"}:
                replicas = spec.get("replicas")
                if isinstance(replicas, int):
                    entry["replicas"] = replicas
                sel = spec.get("selector")
                if isinstance(sel, dict) and isinstance(sel.get("matchLabels"), dict):
                    entry["selector_keys"] = sorted(str(k)[:40] for k in sel["matchLabels"])[:10]
                tmpl = spec.get("template")
                pod_spec: dict[str, Any] = (
                    tmpl["spec"]
                    if isinstance(tmpl, dict) and isinstance(tmpl.get("spec"), dict)
                    else {}
                )
                containers = pod_spec.get("containers")
                if isinstance(containers, list):
                    ports: list[int] = []
                    for c in containers[:10]:
                        if not isinstance(c, dict):
                            continue
                        img = c.get("image")
                        if isinstance(img, str):
                            images.add(_sanitize_image_ref(img))
                        raw_c_ports = c.get("ports")
                        c_ports: list[Any] = raw_c_ports if isinstance(raw_c_ports, list) else []
                        for p in c_ports[:10]:
                            if isinstance(p, dict) and isinstance(p.get("containerPort"), int):
                                ports.append(p["containerPort"])
                    if ports:
                        entry["ports"] = sorted(set(ports))
            elif kind == "Service":
                sel_s = spec.get("selector")
                if isinstance(sel_s, dict):
                    entry["selector_keys"] = sorted(str(k)[:40] for k in sel_s)[:10]
                raw_svc_ports = spec.get("ports")
                svc_ports_list: list[Any] = raw_svc_ports if isinstance(raw_svc_ports, list) else []
                svc_ports = [
                    p["port"]
                    for p in svc_ports_list[:10]
                    if isinstance(p, dict) and isinstance(p.get("port"), int)
                ]
                if svc_ports:
                    entry["ports"] = sorted(set(svc_ports))
        if len(resources) < 40:
            resources.append(entry)

    if not resources:
        return [], True

    return (
        [
            TechnologyMatch(
                name="Kubernetes Manifest",
                category="kubernetes",
                status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                evidence=[
                    EvidenceItem(
                        source=file.relative_path,
                        file_path=file.relative_path,
                        line_start=1,
                        line_end=min(file.line_count, 40) if file.line_count else None,
                        snippet=None,
                        status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                        confidence=0.97,
                        collector="infrastructure_detector",
                        details={
                            "technology": "kubernetes",
                            "kinds": sorted(kinds),
                            "resource_count": len(resources),
                            "resources": resources,
                            "container_images": sorted(images)[:20],
                            "runtime_verified": False,
                        },
                    )
                ],
                notes=f"Kubernetes manifest: {len(resources)} resource(s) ({', '.join(sorted(kinds))}). Static config only.",
            )
        ],
        True,
    )


def parse_other_deployment(file: ScannedFile) -> tuple[TechnologyMatch | None, bool]:
    fname = (file.filename or file.relative_path.rsplit("/", 1)[-1]).lower()
    mapping = {
        "vercel.json": ("Vercel Config", "deployment", "vercel"),
        "netlify.toml": ("Netlify Config", "deployment", "netlify"),
        "fly.toml": ("Fly.io Config", "deployment", "fly"),
        "render.yaml": ("Render Blueprint", "deployment", "render"),
        "render.yml": ("Render Blueprint", "deployment", "render"),
        "railway.json": ("Railway Config", "deployment", "railway"),
        "railway.toml": ("Railway Config", "deployment", "railway"),
        "serverless.yml": ("Serverless Framework", "deployment", "serverless"),
        "serverless.yaml": ("Serverless Framework", "deployment", "serverless"),
        "nginx.conf": ("Nginx Config", "reverse_proxy", "nginx"),
        "caddyfile": ("Caddyfile", "reverse_proxy", "caddy"),
        "alembic.ini": ("Alembic Migrations", "database_migration", "alembic"),
        "procfile": ("Procfile", "deployment", "procfile"),
    }
    if fname not in mapping and fname != "makefile" and not fname.startswith("makefile."):
        return None, True

    if fname == "makefile" or fname.startswith("makefile."):
        targets = _MAKE_TARGET_RE.findall(file.content)
        clean_targets = [t[:40] for t in targets if not t.startswith(".")][:30]
        return (
            TechnologyMatch(
                name="Makefile",
                category="build_automation",
                status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                evidence=[
                    EvidenceItem(
                        source=file.relative_path,
                        file_path=file.relative_path,
                        line_start=1,
                        snippet=None,
                        status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                        confidence=0.95,
                        collector="infrastructure_detector",
                        details={"technology": "makefile", "targets": clean_targets, "target_count": len(clean_targets), "runtime_verified": False},
                    )
                ],
                notes=f"Makefile: {len(clean_targets)} target(s).",
            ),
            True,
        )

    disp, cat, tid = mapping[fname]
    details: dict[str, Any] = {"technology": tid, "runtime_verified": False}
    if fname == "procfile":
        proc_types = [
            line.split(":", 1)[0].strip()[:30]
            for line in file.content.splitlines()
            if ":" in line and not line.lstrip().startswith("#")
        ]
        details["process_types"] = sorted(set(proc_types))[:20]
    elif fname.endswith(".json"):
        try:
            parsed = json.loads(file.content)
            if not isinstance(parsed, dict):
                return None, False
            details["top_level_keys"] = sorted(str(k)[:40] for k in parsed)[:20]
        except (json.JSONDecodeError, ValueError, TypeError):
            return None, False
    elif fname.endswith((".yml", ".yaml")):
        try:
            parsed_y = yaml.safe_load(file.content)
            if not isinstance(parsed_y, dict):
                return None, False
            details["top_level_keys"] = sorted(str(k)[:40] for k in parsed_y)[:20]
        except (yaml.YAMLError, ValueError, TypeError):
            return None, False

    return (
        TechnologyMatch(
            name=disp,
            category=cat,
            status=EvidenceStatus.CONFIGURATION_CONFIRMED,
            evidence=[
                EvidenceItem(
                    source=file.relative_path,
                    file_path=file.relative_path,
                    line_start=1,
                    line_end=min(file.line_count, 20) if file.line_count else None,
                    snippet=None,
                    status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                    confidence=0.95,
                    collector="infrastructure_detector",
                    details=details,
                )
            ],
        ),
        True,
    )
