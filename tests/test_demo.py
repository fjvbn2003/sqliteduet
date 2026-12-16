"""Check the exact first-run command and output in both READMEs."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class FirstRun(unittest.TestCase):
    def assert_clean_home(self, env):
        def directories(home):
            result = []
            for path in Path(home).rglob("*"):
                self.assertFalse(path.is_symlink(), path)
                self.assertTrue(path.is_dir(), path)
                result.append(path.relative_to(home))
            return sorted(result)

        observed = directories(env["HOME"])
        if observed:
            # Rosetta can create empty cache directories for any executable.
            # Compare with an empty Python process in a separate fresh home.
            with tempfile.TemporaryDirectory() as control:
                subprocess.run(
                    [sys.executable, "-B", "-S", "-c", "pass"],
                    env=dict(env, HOME=control, TMPDIR=control),
                    cwd=ROOT,
                    check=True,
                    timeout=10,
                )
                self.assertEqual(observed, directories(control))

    def test_no_account_or_existing_data_required(self):
        for lang in ("en", "ko"):
            with self.subTest(lang=lang), tempfile.TemporaryDirectory(prefix="first run ") as tmp:
                args = ["-B", "tests/demo.py"] + (["--lang", "ko"] if lang == "ko" else [])
                env = {
                    "HOME": tmp,
                    "TMPDIR": tmp,
                    "PATH": os.environ["PATH"],
                    "PYTHONUTF8": "1",
                    "PYTHONNOUSERSITE": "1",
                    "PYTHONDONTWRITEBYTECODE": "1",
                }
                # A source-build trial can select a specific SQLite shared
                # library. Keep the demo and its subprocesses on that build.
                if "LD_LIBRARY_PATH" in os.environ:
                    env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
                p = subprocess.run(
                    [sys.executable, *args],
                    cwd=ROOT,
                    env=env,
                    text=True,
                    encoding="utf-8",
                    capture_output=True,
                    timeout=45,
                )
                self.assertEqual(p.returncode, 0, p.stderr[-500:])
                self.assertEqual(p.stderr, "")
                self.assert_clean_home(env)
                path = ROOT / ("README.ko.md" if lang == "ko" else "README.md")
                text = path.read_text(encoding="utf-8")
                command = "```sh\npython3 " + " ".join(args) + "\n```"
                self.assertIn(command, text)
                self.assertTrue(p.stdout.endswith("\n"))
                self.assertGreaterEqual(len(p.stdout.splitlines()), 3)
                self.assertIn("```text\n" + p.stdout + "```", text.split(command, 1)[1][:800])

    def test_missing_dependency(self):
        for lang in ("en", "ko"):
            with self.subTest(lang=lang), tempfile.TemporaryDirectory() as tmp:
                args = ["-B", "-S", "tests/demo.py", "--lang", lang]
                env = {"HOME": tmp, "TMPDIR": tmp, "PATH": tmp, "PYTHONUTF8": "1"}
                # Simulate a Python build without the SQLite extension.
                args[2:3] = [
                    "-c",
                    "import runpy, sys; sys.modules['sqlite3'] = None; "
                    "runpy.run_path('tests/demo.py', run_name='__main__')",
                ]
                result = subprocess.run(
                    [sys.executable, *args],
                    cwd=ROOT,
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=10,
                )
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("SQLite 3.31+", result.stderr)
                self.assertIn("sqlite3.sqlite_version", result.stderr)
                self.assertIn("필요" if lang == "ko" else "requires", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assert_clean_home(env)
