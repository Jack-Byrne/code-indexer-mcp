from __future__ import annotations

import subprocess
from pathlib import Path


def _run_git(repo: Path, *args: str) -> str:
    r = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    if r.returncode != 0:
        return ""
    return r.stdout.strip()


def git_head(repo: Path) -> str | None:
    out = _run_git(repo, "rev-parse", "HEAD")
    return out or None


def is_git_repo(repo: Path) -> bool:
    return (repo / ".git").exists()


def git_changed_files(repo: Path, old_commit: str | None, new_commit: str | None) -> list[str]:
    """List paths changed between commits (relative). If old is None, all tracked files at new."""
    if new_commit is None:
        new_commit = git_head(repo)
    if not new_commit:
        return []
    if old_commit is None:
        out = _run_git(repo, "ls-tree", "-r", "--name-only", new_commit)
        return [line.strip() for line in out.splitlines() if line.strip()]
    out = _run_git(repo, "diff", "--name-only", f"{old_commit}..{new_commit}")
    return [line.strip() for line in out.splitlines() if line.strip()]
