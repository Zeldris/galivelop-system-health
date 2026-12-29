"""Rules of the project: standard library only and one list of supported Python versions."""

import ast
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

from gvsh.texts import SUPPORTED

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "src" / "gvsh"


def config(key):
    """A value of the workflow configuration, read by its only reader."""
    done = subprocess.run(
        [sys.executable, "-B", str(ROOT / ".claude" / "gw" / "scripts" / "config.py"), "get", key, "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return json.loads(done.stdout)


def version_key(version):
    return tuple(int(part) for part in version.split("."))


class DependencyTest(unittest.TestCase):
    def test_only_standard_library(self):
        files = sorted(PACKAGE.rglob("*.py"))
        self.assertIn(PACKAGE / "cli.py", files)
        allowed = sys.stdlib_module_names | {"gvsh"}
        for path in files:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(path))):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    names = [node.module]
                else:
                    continue
                for name in names:
                    self.assertIn(name.split(".")[0], allowed, f"{path.relative_to(ROOT)} imports {name}")


class VersionAgreementTest(unittest.TestCase):
    def setUp(self):
        self.pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")

    def test_python_versions(self):
        # tomllib does not exist on 3.10.
        minimum = re.search(r'^requires-python\s*=\s*">=(\d+\.\d+)"', self.pyproject, re.MULTILINE)
        self.assertIsNotNone(minimum, "requires-python")
        versions = config("ciPython")
        self.assertEqual(minimum.group(1), min(versions, key=version_key), "requires-python against ciPython")
        classifiers = re.findall(r"Programming Language :: Python :: (\d+\.\d+)", self.pyproject)
        if classifiers:
            self.assertEqual(sorted(classifiers), sorted(versions), "classifiers against ciPython")

    def test_languages(self):
        self.assertEqual(sorted(config("languages.ui")), sorted(SUPPORTED))


if __name__ == "__main__":
    unittest.main()
