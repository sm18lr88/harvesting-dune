"""The Jenkins release build: the running app reads its version from pyproject.toml, so a release tag must
match it; nothing is attached to a release before the tests pass; latest.json goes up after the zip it names."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
POWERSHELL = shutil.which("powershell.exe")


def _stages() -> dict[str, str]:
    text = (ROOT / "Jenkinsfile").read_text(encoding="utf8")
    parts = re.split(r"\n\s*stage\('([^']+)'\)", text)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def _version(tmp_path: Path, tag: str, build_number: str = "") -> subprocess.CompletedProcess:
    (tmp_path / "ci").mkdir(exist_ok=True)
    shutil.copy(ROOT / "ci" / "release-version.ps1", tmp_path / "ci")
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "harvesting-dune"\nversion = "0.1.0"\n', encoding="ascii")
    return subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                           f"$env:BUILD_NUMBER = '{build_number}'; & '{tmp_path / 'ci' / 'release-version.ps1'}' -Tag '{tag}'"],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)


@pytest.mark.skipif(POWERSHELL is None, reason="needs Windows PowerShell")
def test_a_release_tag_that_differs_from_the_pyproject_version_stops_the_release(tmp_path):
    assert _version(tmp_path, "v0.2.0").returncode != 0


@pytest.mark.skipif(POWERSHELL is None, reason="needs Windows PowerShell")
def test_a_release_tag_that_matches_names_the_build_and_master_builds_are_dev(tmp_path):
    result = _version(tmp_path, "v0.1.0")
    assert result.returncode == 0 and result.stdout.strip() == "0.1.0", result.stdout + result.stderr
    assert _version(tmp_path, "", "7").stdout.strip() == "0.1.0-dev.7"


def test_the_version_is_checked_and_the_tests_run_before_anything_is_attached():
    names = list(_stages())
    uploaders = [n for n, body in _stages().items() if "gh release upload" in body]
    assert uploaders == ["Attach to the release"]
    assert names.index("Version") < names.index("Tests") < names.index(uploaders[0])
    assert "release-version.ps1 -Tag $env:RELEASE_TAG" in _stages()["Version"]


def test_the_update_manifest_is_attached_after_the_zip_it_names():
    attach = _stages()["Attach to the release"]
    assert attach.index("dist\\\\*.exe") < attach.index(".zip") < attach.index("dist\\\\latest.json")


def test_release_install_tests_check_the_key_with_a_local_guild_server():
    stages = _stages()
    assert "uv sync --locked" in stages["Tests"]
    assert "test-installer.ps1 -LocalGuildPython" in stages["Installer"]
    assert "build-zip.ps1 -Version $env:VERSION" in stages["ZIP"] and "-LocalGuildPython" in stages["ZIP"]


def test_lint_covers_the_server_too():
    assert "ruff check src tests server --select F,E9,B" in _stages()["Lint"]
