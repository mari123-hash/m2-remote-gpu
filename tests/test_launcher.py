import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools import make_zip

TOOLS = Path(__file__).resolve().parents[1] / "tools"


class LauncherTests(unittest.TestCase):
    def test_windows(self):
        script = (TOOLS / "START-Windows.bat").read_text(encoding="ascii")
        for token in ("VK_ICD_FILENAMES", "VK_DRIVER_FILES", "192.168.1.10",
                      "SteamLibrary", "libraryfolders.vdf", "SteamPath", "reg query",
                      "AssettoCorsa.exe", ".m2rg-orig", "move /y", "m2rg-log.txt",
                      "tasklist", "acs.exe", "timeout /t 5", "Wait(2000)",
                      "Get-Content", "-Tail 400", "m2rg_launch.log", "steam_appid.txt",
                      "244210", "vk_loader_probe.py", "m2rg_probe.log",
                      "ConvertTo-Json", "library_path"):
            self.assertIn(token, script)
        self.assertNotIn("usage:", script.lower())
        self.assertNotIn('if "%~1"==""', script.lower())

    def test_mac(self):
        path = TOOLS / "START-Mac.command"
        self.assertTrue(path.stat().st_mode & 0o111)
        script = path.read_text()
        self.assertTrue(script.startswith("#!/bin/bash\n"))
        self.assertIn("python3 tools/lan_triangle.py serve --renderer vulkan "
                      "--width 1280 --height 1024 --window", script)
        for token in ("VERSION.txt", "connect_ex", "47610", "m2rg-mac-log.txt"):
            self.assertIn(token, script)


class DistributionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "repo"
        self.out = Path(tmp.name) / "out.zip"
        self.args = ["--root", str(self.root), "--out", str(self.out),
                     "--version", "test123", "--require-artifacts"]
        for name in (*make_zip.REQUIRED, "tools/START-Windows.bat",
                     "tools/START-Mac.command", "tools/lan_triangle.py",
                     "src/m2rg/server.py", "docs/real-hardware-checklist.md",
                     "README.md", "PROGRESS.md", ".gitignore"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name)
        for directory in make_zip.INCLUDE_DIRS:
            (self.root / directory).mkdir(exist_ok=True)

    def test_archive(self):
        self.assertEqual(make_zip.main(self.args), 0)
        prefix = "m2-remote-gpu/"
        with zipfile.ZipFile(self.out) as zf:
            self.assertFalse(any(n.startswith(prefix * 2) for n in zf.namelist()))
            self.assertIn(b"test123", zf.read(prefix + "VERSION.txt"))
            manifest = json.loads(zf.read(prefix + "MANIFEST.json"))
            self.assertEqual(manifest["version"], "test123")
            self.assertEqual(sum(manifest["required_artifacts"].values()), 8)
            self.assertEqual(manifest["launchers"], {"START-Mac.command": True,
                                                     "START-Windows.bat": True})
            for name in manifest["launchers"]:
                self.assertEqual(zf.read(prefix + name), zf.read(prefix + "tools/" + name))
            self.assertTrue(zf.getinfo(prefix + "START-Mac.command").external_attr >> 16 & 0o111)
            files = {item["path"]: item for item in manifest["files"]}
            self.assertEqual({prefix + path for path in files},
                             set(zf.namelist()) - {prefix + "MANIFEST.json"})
            for name, item in files.items():
                data = zf.read(prefix + name)
                self.assertEqual(item["size"], len(data))
                self.assertEqual(item["sha256"], hashlib.sha256(data).hexdigest())

    def test_strict_missing_file(self):
        for name in ("dxvk-fork/artifacts/dxgi.dll", "tools/START-Mac.command"):
            with self.subTest(name=name):
                path = self.root / name
                path.unlink()
                self.assertEqual(make_zip.main(self.args), 1)
                self.assertFalse(self.out.exists())
                path.write_text(name)

    def test_default_name(self):
        self.assertEqual(make_zip.default_output("test123").name,
                         "m2-remote-gpu-test123.zip")
