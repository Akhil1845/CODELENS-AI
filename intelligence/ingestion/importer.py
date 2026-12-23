"""Safe repository cloning and ingestion helpers."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

from git import Repo

from shared.exceptions import SecurityBoundaryError, ValidationError


class RepositoryIngestionService:
    """Clones remote Git repositories safely using GitPython without executing repository hooks."""

    ALLOWED_SCHEMES = {"https", "http"}

    def validate_repo_url(self, repo_url: str) -> str:
        parsed = urlparse(repo_url.strip())
        if parsed.scheme not in self.ALLOWED_SCHEMES or not parsed.netloc:
            raise ValidationError(
                f"Invalid repository URL '{repo_url}'. Only http(s) repository URLs are permitted."
            )
        if any(ch in repo_url for ch in (";", "|", "`", "$(")):
            raise SecurityBoundaryError("Repository URL contains forbidden shell metacharacters.")
        return repo_url.strip()

    def clone_github_repo(
        self, repo_url: str, target_dir: Path, *, branch: str | None = None
    ) -> dict[str, str | None]:
        clean_url = self.validate_repo_url(repo_url)
        target_dir.mkdir(parents=True, exist_ok=True)
        kwargs: dict[str, object] = {
            "depth": 1,
            "multi_options": ["--config", "core.symlinks=false"],
        }
        if branch:
            kwargs["branch"] = branch

        repo = Repo.clone_from(clean_url, str(target_dir), **kwargs)
        commit_sha = repo.head.commit.hexsha if repo.head.is_valid() else None
        active_branch = None
        if not repo.head.is_detached:
            active_branch = repo.active_branch.name
        repo.close()
        return {
            "cloned_from": clean_url,
            "branch": active_branch or branch,
            "commit_sha": commit_sha,
        }
