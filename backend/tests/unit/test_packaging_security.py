"""Unit tests ensuring clean ZIP packaging rejects .env, .venv, caches, and secrets."""

from pathlib import Path
import zipfile

import pytest

from scripts.package_clean_zip import build_clean_zip, is_excluded_path, validate_archive


def test_excluded_paths_policy() -> None:
    assert is_excluded_path(Path("backend/.env")) is True
    assert is_excluded_path(Path("backend/.env.local")) is True
    assert is_excluded_path(Path("backend/.env.example")) is False
    assert is_excluded_path(Path("backend/.venv/Scripts/python.exe")) is True
    assert is_excluded_path(Path("backend/trusttrace.db")) is True
    assert is_excluded_path(Path("backend/uploads/secret.pdf")) is True
    assert is_excluded_path(Path("backend/uploads/.gitkeep")) is False
    assert is_excluded_path(Path("backend/__pycache__/main.cpython-312.pyc")) is True
    assert is_excluded_path(Path("backend/.pytest_cache/README.md")) is True
    assert is_excluded_path(Path("backend/app/main.py")) is False


def test_build_clean_zip_excludes_sensitive_files(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "backend" / "app").mkdir(parents=True)
    (repo / "backend" / ".venv").mkdir(parents=True)
    (repo / "backend" / "uploads").mkdir(parents=True)
    (repo / "backend" / "__pycache__").mkdir(parents=True)

    (repo / "backend" / "app" / "main.py").write_text("print('ok')\n", encoding="utf-8")
    (repo / "backend" / ".env.example").write_text("TAVILY_API_KEY=\n", encoding="utf-8")
    (repo / "backend" / ".env").write_text("TAVILY_API_KEY=" + "tvly-" + "FAKE_TEST_VALUE_1234567890\n", encoding="utf-8")
    (repo / "backend" / ".venv" / "python.exe").write_bytes(b"MZ")
    (repo / "backend" / "trusttrace.db").write_bytes(b"SQLite")
    (repo / "backend" / "uploads" / ".gitkeep").write_text("", encoding="utf-8")
    (repo / "backend" / "uploads" / "user.pdf").write_bytes(b"%PDF")
    (repo / "backend" / "__pycache__" / "a.pyc").write_bytes(b"pyc")

    out = tmp_path / "out.zip"
    zip_path, count = build_clean_zip(repo_root=repo, output_path=out)
    assert count == 3
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
    assert names == {
        "backend/app/main.py",
        "backend/.env.example",
        "backend/uploads/.gitkeep",
    }
    assert validate_archive(zip_path) == []


def test_build_clean_zip_rejects_leaked_credential_in_source(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "backend").mkdir(parents=True)
    (repo / "backend" / "leak.py").write_text(
        'API_KEY = "' + "tvly-" + "AbCdEfGhIjKlMnOpQrStUvWxYz12345" + '"\n',
        encoding="utf-8",
    )
    out = tmp_path / "out.zip"
    with pytest.raises(RuntimeError, match="tavily_key"):
        build_clean_zip(repo_root=repo, output_path=out)
    assert not out.exists()


def test_validate_archive_rejects_env_entry(tmp_path: Path) -> None:
    bad_zip = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("backend/.env", "TAVILY_API_KEY=" + "tvly-" + "AbCdEfGhIjKlMnOpQrStUvWxYz12345" + "\n")
    violations = validate_archive(bad_zip)
    assert any("forbidden path: backend/.env" in v for v in violations)
