"""Optional dependencies and packaging import checks for dict_curation."""
import subprocess
import sys


def test_all_dict_curation_modules_import_without_optional_extras():
  code = """
import importlib, pkgutil, sys, dict_curation
count = 0
for info in pkgutil.walk_packages(dict_curation.__path__, dict_curation.__name__ + "."):
  mod = importlib.import_module(info.name)
  assert mod is not None
  count += 1
assert count > 0
for opt in ("icu", "aksharamukha", "pyglossary", "doc_curation"):
  assert opt not in sys.modules, f"Top-level import pulled in optional extra {opt}!"
"""
  res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
  assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
