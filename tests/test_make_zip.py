import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "make_zip", Path(__file__).resolve().parents[1] / "tools" / "make_zip.py")
make_zip = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_zip)


class MakeZipTests(unittest.TestCase):
    def build_root(self, root: Path):
        files = {
            "README.md": "x", "PROGRESS.md": "x", ".gitignore": "x",
            "src/m2rg/server.py": "x",
            "tools/lan_triangle.py": "x",
            "docs/real-hardware-checklist.md": "x",
            "build-icd/m2rg_icd.dll": "dll",
            "dxvk/d3d11.dll": "dll",
            "dxvk-fork/artifacts/d3d11.dll": "dll",
            "dxvk-fork/dxvk-3.2.1/src/big.cpp": "source must not ship",
            "dxvk-fork/build64/build.ninja": "build must not ship",
            "vkd3d-fork/artifacts/d3d12.dll": "dll",
            "vkd3d-fork/src/big.c": "source must not ship",
            "src/m2rg/__pycache__/x.pyc": "cache must not ship",
        }
        for rel, text in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def test_collect_and_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            self.build_root(root)
            out = Path(tmp) / "out.zip"
            self.assertEqual(
                make_zip.main(["--root", str(root), "--out", str(out)]), 0)
            names = zipfile.ZipFile(out).namelist()
            self.assertIn("m2-remote-gpu/dxvk-fork/artifacts/d3d11.dll", names)
            self.assertIn("m2-remote-gpu/vkd3d-fork/artifacts/d3d12.dll", names)
            self.assertIn("m2-remote-gpu/build-icd/m2rg_icd.dll", names)
            self.assertFalse(any("big.cpp" in n or "big.c" in n
                                 or "build.ninja" in n or "__pycache__" in n
                                 for n in names))

    def test_missing_artifacts_warn_and_require_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            self.build_root(root)
            import shutil
            shutil.rmtree(root / "vkd3d-fork")
            out = Path(tmp) / "out.zip"
            self.assertEqual(
                make_zip.main(["--root", str(root), "--out", str(out)]), 0)
            self.assertEqual(
                make_zip.main(["--root", str(root), "--out", str(out),
                               "--require-artifacts"]), 1)


if __name__ == "__main__":
    unittest.main()
