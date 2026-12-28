"""Build from the sdist and check a clean wheel without touching the user's MCP installation."""

import os
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]


def verify_files(archive, expected, actual, *, exact=False):
    missing = expected.keys() - actual.keys()
    extra = actual.keys() - expected.keys() if exact else set()
    changed = {
        key for key in expected.keys() & actual.keys() if expected[key].read_bytes() != actual[key]
    }
    if missing or extra or changed:
        raise ValueError(
            f"{archive.name} missing={sorted(missing)} extra={sorted(extra)} changed={sorted(changed)}"
        )


def check_archives(sdist, wheel):
    src = ROOT / "src"
    skill = ROOT / "skills" / "pob2-gear"
    package = {
        file.relative_to(src).as_posix(): file
        for file in (src / "pob2_mcp").rglob("*")
        if file.suffix in {".py", ".lua"}
    }
    package.update(
        {
            f"pob2_mcp/gear_guide/{file.relative_to(skill).as_posix()}": file
            for file in skill.rglob("*.md")
        }
    )
    files = set(package.values())
    for pattern in (
        "README.md",
        "CHANGELOG.md",
        "CONTRIBUTING.md",
        "MANIFEST.in",
        "pyproject.toml",
        "docs/**/*.md",
        "tests/**/*.py",
        "tests/**/*.lua",
        "tools/check_package.py",
    ):
        files.update(ROOT.glob(pattern))
    with tarfile.open(sdist) as archive:
        actual = {
            str(
                PurePosixPath(entry.name).relative_to(sdist.name.removesuffix(".tar.gz"))
            ): archive.extractfile(entry).read()
            for entry in archive
            if entry.isfile()
        }
        verify_files(sdist, {p.relative_to(ROOT).as_posix(): p for p in files}, actual)

    with zipfile.ZipFile(wheel) as archive:
        actual = {
            name: archive.read(name)
            for name in archive.namelist()
            if ".dist-info/" not in name and not name.endswith("/")
        }
        verify_files(wheel, package, actual, exact=True)


def main():
    with tempfile.TemporaryDirectory(prefix="pob2-mcp check ") as tmp:
        folder = Path(tmp)
        # uv builds the wheel from the source distribution when both formats are requested.
        subprocess.run(
            ["uv", "build", "--python", sys.executable, "--out-dir", folder], cwd=ROOT, check=True
        )
        (sdist,) = folder.glob("*.tar.gz")
        (wheel,) = folder.glob("*.whl")
        check_archives(sdist, wheel)
        venv = folder / "venv"
        python = venv / "Scripts" / "python.exe"
        subprocess.run(["uv", "venv", "--python", sys.executable, venv], cwd=ROOT, check=True)
        subprocess.run(["uv", "pip", "install", "--python", python, wheel], cwd=ROOT, check=True)
        subprocess.run(["uv", "pip", "check", "--python", python], cwd=ROOT, check=True)
        subprocess.run(
            [
                python,
                "-I",
                "-B",
                "-m",
                "unittest",
                "discover",
                "-s",
                "tests",
                "-p",
                "test_onboarding.py",
                "-v",
            ],
            cwd=ROOT,
            env={**os.environ, "POB2_WHEEL_PYTHON": str(python)},
            check=True,
        )


if __name__ == "__main__":
    main()
