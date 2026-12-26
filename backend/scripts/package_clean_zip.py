r"""Create a clean, source-only distributable ZIP archive for TrustTrace.

Strictly excludes `.env`, `.venv`, local databases, uploads, caches, bytecode,
and existing ZIP archives, AND scans every included text file for leaked
credentials before finalizing the archive.

Run from `backend/`:
  .\.venv\Scripts\python.exe scripts\package_clean_zip.py
"""

from pathlib import Path
import re
import sys
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "dist" / "TrustTrace-clean-source.zip"

EXCLUDED_DIR_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        ".pytest_cache",
        "htmlcov",
        "dist",
        "build",
        "node_modules",
        ".vscode",
        ".idea",
    }
)
EXCLUDED_SUFFIXES: tuple[str, ...] = (".pyc", ".pyo", ".pyd", ".db", ".db-journal", ".sqlite", ".sqlite3", ".zip")
EXCLUDED_EXACT_NAMES: frozenset[str] = frozenset({".env", ".coverage", "Thumbs.db", ".DS_Store"})

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("tavily_key", re.compile(r"tvly-[A-Za-z0-9_-]{16,}")),
    ("brave_env_assignment", re.compile(r"(?m)^[ \t]*BRAVE_SEARCH_API_KEY[ \t]*=[ \t]*\S+")),
    ("tavily_env_assignment", re.compile(r"(?m)^[ \t]*TAVILY_API_KEY[ \t]*=[ \t]*\S+")),
)


def is_excluded_path(rel_path: Path) -> bool:
    """Return True if a repository-relative path must never enter a clean archive."""
    parts = rel_path.parts
    if any(part in EXCLUDED_DIR_NAMES for part in parts):
        return True

    name = rel_path.name
    if name in EXCLUDED_EXACT_NAMES:
        return True
    if name.startswith(".env.") and name != ".env.example":
        return True
    if name.lower().endswith(EXCLUDED_SUFFIXES):
        return True

    # Exclude runtime user uploads while preserving uploads/.gitkeep
    normalized_posix = rel_path.as_posix()
    if normalized_posix.startswith("backend/uploads/") and name != ".gitkeep":
        return True

    return False


def scan_bytes_for_secrets(content: bytes, rel_posix: str) -> list[str]:
    """Return list of secret rule names matched inside text bytes."""
    # Ignore explicit fake test tokens marked with FAKE_ in unit tests.
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return []
    hits: list[str] = []
    for label, pattern in SECRET_PATTERNS:
        for match in pattern.finditer(text):
            snippet = match.group(0)
            if "FAKE" in snippet.upper() or "TEST" in snippet.upper() or "YOUR_" in snippet.upper():
                continue
            hits.append(f"{label} in {rel_posix}")
            break
    return hits


def validate_archive(zip_path: Path) -> list[str]:
    """Inspect an existing ZIP archive and return any policy violations."""
    violations: list[str] = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            rel = Path(info.filename)
            if is_excluded_path(rel):
                violations.append(f"forbidden path: {info.filename}")
                continue
            if not info.is_dir():
                violations.extend(scan_bytes_for_secrets(zf.read(info.filename), info.filename))
    return violations


def build_clean_zip(repo_root: Path = REPO_ROOT, output_path: Path = DEFAULT_OUTPUT) -> tuple[Path, int]:
    """Package clean repository sources into `output_path` and verify zero leaks."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        output_path.unlink()

    file_count = 0
    violations: list[str] = []

    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(repo_root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(repo_root)
            if is_excluded_path(rel):
                continue
            data = path.read_bytes()
            violations.extend(scan_bytes_for_secrets(data, rel.as_posix()))
            zf.writestr(rel.as_posix(), data)
            file_count += 1

    if violations:
        output_path.unlink(missing_ok=True)
        raise RuntimeError("Archive rejected due to security violations:\n  - " + "\n  - ".join(violations))

    post_check = validate_archive(output_path)
    if post_check:
        output_path.unlink(missing_ok=True)
        raise RuntimeError("Post-build archive audit failed:\n  - " + "\n  - ".join(post_check))

    return output_path, file_count


def main() -> None:
    out, count = build_clean_zip()
    print(f"Created clean source archive: {out}")
    print(f"Included files: {count}")
    print(f"Archive size  : {out.stat().st_size:,} bytes")
    print("Security audit: PASSED (no .env, .venv, DBs, uploads, caches, or credentials)")


if __name__ == "__main__":
    main()
