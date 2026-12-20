import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import build_icd


class BuildTest(unittest.TestCase):
    def test_commands(self):
        for platform, cc, flag, suffix in [
            ("win32", "cl.exe", "/LD", ".dll"),
            ("win32", "x86_64-w64-mingw32-gcc", "-shared", ".dll"),
            ("win32", "gcc", "-m64", ".dll"),
            ("darwin", "clang", "-dynamiclib", ".dylib"),
            ("linux", "cc", "-fPIC", ".so"),
        ]:
            with self.subTest(cc=cc), patch.object(shutil, "which", lambda name: name == cc):
                build, manifest, probe = [cmd for cmd, _ in build_icd.steps(platform, ROOT)]
                self.assertEqual(build[0], cc)
                self.assertIn(flag, build)
                lib = str(ROOT / ("m2rg_icd" + suffix))
                self.assertTrue(any(arg.endswith(lib) for arg in build))
                self.assertEqual(manifest[manifest.index("--library-path") + 1], lib)
                self.assertEqual(probe[-1], lib)

    def test_cross_windows_commands(self):
        build, manifest = [cmd for cmd, _ in build_icd.cross_steps(ROOT)]
        self.assertEqual(build[0], "clang")
        for flag in ("--target=x86_64-windows-gnu", "-DM2RG_FREESTANDING",
                     "-nostdlib", "-fuse-ld=lld"):
            self.assertIn(flag, build)
        self.assertTrue(any(arg.endswith(str(ROOT / "m2rg_icd.dll")) for arg in build))
        self.assertEqual(manifest[manifest.index("--library-path") + 1],
                         r".\m2rg_icd.dll")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "no output"
            log = io.StringIO()
            with patch.object(subprocess, "run") as run, contextlib.redirect_stdout(log):
                self.assertEqual(build_icd.main(
                    ["--cross-windows", "--dry-run", "--out-dir", str(out)]), 0)
                run.assert_not_called()
            self.assertFalse(out.exists())
            self.assertEqual(len(log.getvalue().splitlines()), 2)

    def test_dry_run_without_compiler(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(shutil, "which", return_value=None):
            out = Path(tmp) / "no output"
            log = io.StringIO()
            with patch.object(subprocess, "run") as run, contextlib.redirect_stdout(log):
                self.assertEqual(build_icd.main(["--dry-run", "--out-dir", str(out)]), 0)
                run.assert_not_called()
            self.assertFalse(out.exists())
            self.assertEqual(len(log.getvalue().splitlines()), 3)
            self.assertIn("test_icd_stub.py", log.getvalue())

    def test_failure_stops_pipeline(self):
        for index, hint in enumerate(["ください", "icd_capabilities.json", "アーキテクチャ"]):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as tmp:
                errors = io.StringIO()
                results = [None] * index + [subprocess.CalledProcessError(1, "cmd")]
                with patch.object(subprocess, "run", side_effect=results) as run:
                    with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(build_icd.main(["--out-dir", tmp]), 1)
                self.assertEqual(run.call_count, index + 1)
                self.assertIn(hint, errors.getvalue())

    @unittest.skipUnless(sys.maxsize > 2**32 and any(shutil.which(cc) for cc in (
        ("cl.exe", "x86_64-w64-mingw32-gcc", "gcc") if sys.platform == "win32"
        else ("cc", "clang", "gcc"))), "requires 64-bit Python and C compiler")
    def test_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "icd build"
            result = subprocess.run([sys.executable, str(ROOT / "tools/build_icd.py"),
                                     "--out-dir", str(out)], cwd=tmp, stdout=subprocess.PIPE,
                                    check=True)
            self.assertIn(b"ICD direct probe passed", result.stdout)
            manifest = json.loads((out / "m2rg_icd.json").read_text(encoding="utf-8"))
            lib = Path(manifest["ICD"]["library_path"])
            self.assertEqual(lib.parent, out.resolve())
            self.assertTrue(lib.is_file())
