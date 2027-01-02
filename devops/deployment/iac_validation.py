"""Bounded, offline checks for infrastructure configuration."""

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import yaml


def validate_terraform_syntax(content: str) -> dict[str, Any]:
    """Parse HCL offline with terraform fmt; never initialize or run providers."""
    if not content.strip() or len(content) > 100_000:
        return {"valid": False, "status": "invalid", "scope": "syntax"}
    terraform = shutil.which("terraform")
    if not terraform:
        return {"valid": None, "status": "unavailable", "scope": "syntax",
                "reason": "Terraform CLI is not installed."}
    try:
        with tempfile.TemporaryDirectory(prefix="codelens-tf-") as directory:
            source = Path(directory) / "input.tf"
            source.write_text(content, encoding="utf-8")
            result = subprocess.run(  # noqa: S603
                [terraform, "fmt", "-write=false", "-no-color", str(source)],
                cwd=directory, capture_output=True, timeout=10, check=False,
            )
    except (OSError, subprocess.TimeoutExpired):
        return {"valid": None, "status": "unavailable", "scope": "syntax",
                "reason": "Terraform syntax check could not be completed."}
    return {"valid": result.returncode == 0,
            "status": "valid" if result.returncode == 0 else "invalid",
            "scope": "syntax",
            "limitations": ["Provider schemas, variable values and deployment safety are not checked."]}


def validate_kubernetes_manifest(content: str) -> dict[str, Any]:
    """Check YAML structure only; this is not Kubernetes schema or admission validation."""
    errors: list[str] = []
    try:
        documents = list(yaml.safe_load_all(content))
    except yaml.YAMLError:
        return {"valid": False, "errors": ["Invalid YAML."], "scope": "structural"}
    resources = [doc for doc in documents if doc is not None]
    if not resources:
        errors.append("No Kubernetes resources found.")
    for index, resource in enumerate(resources, 1):
        if not isinstance(resource, dict):
            errors.append(f"Document {index} must be a mapping.")
            continue
        for field in ("apiVersion", "kind"):
            if not isinstance(resource.get(field), str) or not resource[field].strip():
                errors.append(f"Document {index} requires a nonempty {field}.")
        metadata = resource.get("metadata")
        if not isinstance(metadata, dict) or not isinstance(metadata.get("name"), str) or not metadata["name"].strip():
            errors.append(f"Document {index} requires metadata.name.")
    return {
        "valid": not errors,
        "errors": errors,
        "resource_count": len(resources),
        "scope": "structural",
        "limitations": ["Kubernetes schemas, admission policies and cluster compatibility are not checked."],
    }
