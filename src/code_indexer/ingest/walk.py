from __future__ import annotations

from pathlib import Path

import pathspec

DEFAULT_EXTENSIONS = {
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".rs",
    ".go",
    ".java",
    ".kt",
    ".cs",
    ".rb",
    ".php",
    ".c",
    ".h",
    ".cpp",
    ".hpp",
    ".cc",
    ".swift",
    ".scala",
    ".sql",
    ".vue",
    ".svelte",
    ".md",
}


def load_gitignore_spec(repo_root: Path) -> pathspec.PathSpec | None:
    gi = repo_root / ".gitignore"
    if not gi.is_file():
        return None
    lines = gi.read_text(encoding="utf-8", errors="replace").splitlines()
    return pathspec.PathSpec.from_lines("gitwildmatch", lines)


def is_ignored(
    repo_root: Path,
    path: Path,
    gitignore: pathspec.PathSpec | None,
    extra_globs: list[str],
) -> bool:
    try:
        rel = path.relative_to(repo_root)
    except ValueError:
        return True
    rel_posix = rel.as_posix()
    if rel_posix.startswith(".git/"):
        return True
    if rel_posix.startswith(".code-indexer/") or "/.code-indexer/" in rel_posix:
        return True
    if gitignore and gitignore.match_file(rel_posix):
        return True
    if extra_globs:
        extra = pathspec.PathSpec.from_lines("gitwildmatch", extra_globs)
        if extra.match_file(rel_posix):
            return True
    return False


def iter_source_files(
    repo_root: Path,
    extra_ignore_globs: list[str] | None = None,
    extensions: set[str] | None = None,
    max_file_bytes: int = 2_000_000,
) -> list[Path]:
    gitignore = load_gitignore_spec(repo_root)
    extra = list(extra_ignore_globs or [])
    ext = extensions or DEFAULT_EXTENSIONS
    out: list[Path] = []
    for p in repo_root.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in ext and p.suffix == "":
            continue
        if p.suffix.lower() not in ext:
            continue
        if is_ignored(repo_root, p, gitignore, extra):
            continue
        try:
            if p.stat().st_size > max_file_bytes:
                continue
        except OSError:
            continue
        out.append(p)
    out.sort()
    return out


def language_for_path(path: Path) -> str:
    s = path.suffix.lower()
    if s == ".py":
        return "python"
    if s in (".js", ".jsx"):
        return "javascript"
    if s == ".tsx":
        return "tsx"
    if s == ".ts":
        return "typescript"
    if s == ".rs":
        return "rust"
    if s == ".go":
        return "go"
    if s == ".md":
        return "markdown"
    return s.lstrip(".") or "unknown"
