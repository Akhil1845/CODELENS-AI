"""Read-only Git repository inspection using GitPython."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from git import InvalidGitRepositoryError, Repo


def inspect_local_git_repo(project_path: Path) -> dict[str, Any]:
    """Inspect local git metadata safely without modifying branches or working tree."""
    try:
        repo = Repo(str(project_path), search_parent_directories=False)
    except (InvalidGitRepositoryError, Exception) as exc:
        return {
            "is_git_repo": False,
            "reason": f"Not a standalone Git repository: {exc}",
        }

    try:
        branch = "DETACHED" if repo.head.is_detached else repo.active_branch.name
        commits = []
        if repo.head.is_valid():
            for c in list(repo.iter_commits(max_count=5)):
                commits.append(
                    {
                        "sha": c.hexsha[:12],
                        "summary": c.summary,
                        "author": str(c.author),
                        "committed_date": c.committed_datetime.isoformat(),
                    }
                )
        remotes = {r.name: list(r.urls) for r in repo.remotes}
        return {
            "is_git_repo": True,
            "branch": branch,
            "is_dirty": repo.is_dirty(untracked_files=True),
            "remotes": remotes,
            "recent_commits": commits,
        }
    finally:
        repo.close()
