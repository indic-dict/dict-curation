#!/usr/bin/env python3
"""Verify dict_curation packaging and tests in a clean CI-like venv."""
from __future__ import annotations

import argparse
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

WHEEL_VERIFY_SCRIPT = """
import importlib, pathlib, pkgutil, sys, dict_curation
pkg_dir = pathlib.Path(dict_curation.__file__).resolve().parent
assert "site-packages" in str(pkg_dir), f"Expected site-packages, got {pkg_dir}"
count = 0
for info in pkgutil.walk_packages(dict_curation.__path__, dict_curation.__name__ + "."):
    importlib.import_module(info.name)
    count += 1
for opt in ("icu", "aksharamukha", "pyglossary", "doc_curation"):
    assert opt not in sys.modules, f"Top-level import pulled in optional extra {opt}!"
print(f"Verified bare wheel install ({count} modules) at {pkg_dir}")
"""


def _run(cmd: list[str], cwd: pathlib.Path = REPO_ROOT, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=str(cwd), env=env, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-full-pytest", action="store_true",
                        help="Only verify lint, wheel build, bare imports, and bare pytest subset.")
    args = parser.parse_args()

    ruff = shutil.which("ruff")
    if ruff:
        _run([ruff, "check", "--select", "E9,F63,F7,F82", "dict_curation", "tests"])

    clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    with tempfile.TemporaryDirectory(prefix="dict_curation_ci_") as tmp_dir:
        work_dir = pathlib.Path(tmp_dir)
        wheel_dir = work_dir / "wheels"
        wheel_dir.mkdir(exist_ok=True)
        venv_dir = work_dir / "venv"

        _run([sys.executable, "-m", "maturin", "build", "--release", "--out", str(wheel_dir)], env=clean_env)
        wheel_path = next(wheel_dir.glob("dict_curation-*.whl"))

        _run([sys.executable, "-m", "venv", str(venv_dir)], env=clean_env)
        vpy = str(venv_dir / "bin" / "python")
        _run([vpy, "-m", "pip", "install", "--upgrade", "pip"], env=clean_env)
        _run([vpy, "-m", "pip", "install", str(wheel_path), "pytest"], env=clean_env)
        _run([vpy, "-c", WHEEL_VERIFY_SCRIPT], cwd=pathlib.Path("/tmp"), env=clean_env)
        _run([
            vpy, "-m", "pytest",
            "tests/babylon_test.py",
            "tests/stardict_tools_test.py",
            "tests/cstt_bharatavani_test.py",
            "tests/optional_deps_test.py",
        ], env=clean_env)

        if not args.skip_full_pytest:
            _run([vpy, "-m", "pip", "install", "doc_curation", "md-curation>=0.2.2", "vidyut", "regex"], env=clean_env)
            _run([vpy, "-m", "pytest"], env=clean_env)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
