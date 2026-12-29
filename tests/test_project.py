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


def platform_offences(source, module):
    """What in `source`, the module `module`, breaks invariant 15: only Plataforma knows the adapters."""
    offences = ["names SteamOS"] if "steamos" in source.lower() else []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and node.attr in ("linux", "steamos", "Linux", "SteamOS"):
            # Whatever name the package goes by there.
            offences.append(f"uses .{node.attr}")
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = module.split(".")[: -node.level] if node.level else []
            prefix = ".".join(base + ([node.module] if node.module else []))
            names = [f"{prefix}.{alias.name}" for alias in node.names]
        else:
            continue
        for name in names:
            if re.match(r"gvsh\.platforms\.(linux|steamos|Linux|SteamOS)\b", name):
                offences.append(f"imports {name}")
    return offences


class PlatformBoundaryTest(unittest.TestCase):
    def test_adapters_stay_inside_platforms(self):
        files = [path for path in sorted(PACKAGE.rglob("*.py")) if PACKAGE / "platforms" not in path.parents]
        self.assertIn(PACKAGE / "cli.py", files)
        for path in files:
            module = ".".join(path.relative_to(PACKAGE.parent).with_suffix("").parts)
            offences = platform_offences(path.read_text(encoding="utf-8"), module)
            self.assertEqual(offences, [], str(path.relative_to(ROOT)))

    def test_offenders_are_caught(self):
        cases = [
            ("# Only on SteamOS\n", "names SteamOS"),
            ("import gvsh.platforms.linux\n", "imports gvsh.platforms.linux"),
            ("from gvsh.platforms.linux import MEMINFO\n", "imports gvsh.platforms.linux.MEMINFO"),
            ("from gvsh.platforms import linux\n", "imports gvsh.platforms.linux"),
            ("from gvsh.platforms import Linux\n", "imports gvsh.platforms.Linux"),
            ("from .platforms import linux\n", "imports gvsh.platforms.linux"),
            ("from .platforms.linux import Linux\n", "imports gvsh.platforms.linux.Linux"),
            ("import gvsh.platforms\ngvsh.platforms.linux.MEMINFO\n", "uses .linux"),
            ("from gvsh import platforms as p\np.Linux()\n", "uses .Linux"),
        ]
        for source, offence in cases:
            with self.subTest(source=source):
                self.assertIn(offence, platform_offences(source, "gvsh.other"))
        self.assertEqual(platform_offences("from gvsh.platforms import detect\n", "gvsh.other"), [])


class VersionAgreementTest(unittest.TestCase):
    def setUp(self):
        self.pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")

    def test_python_versions(self):
        # tomllib does not exist on 3.10.
        minimum = re.search(r'^requires-python\s*=\s*">=(\d+\.\d+)"', self.pyproject, re.MULTILINE)
        self.assertIsNotNone(minimum, "requires-python")
        versions = config("ciPython")
        self.assertEqual(minimum.group(1), min(versions, key=version_key), "requires-python against ciPython")

    def test_languages(self):
        self.assertEqual(sorted(config("languages.ui")), sorted(SUPPORTED))


if __name__ == "__main__":
    unittest.main()
