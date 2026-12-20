"""ローダー探索、ABI、CLI と実ローダーの検証。"""
from contextlib import redirect_stderr, redirect_stdout
import ctypes as c
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import vk_loader_probe as probe


def write_manifest(path, library):
    data = {"file_format_version": "1.0.0",
            "ICD": {"library_path": str(library), "api_version": "1.4.357"}}
    path.write_text(json.dumps(data), encoding="utf-8")


class ProbeTest(unittest.TestCase):
    def test_windows(self):
        env = {"SystemRoot": r"C:\Windows", "WINDIR": r"D:\Win",
               "PATH": r'C:\bin;"D:\my bin"'}
        paths = probe.candidate_loader_paths("win32", env)
        self.assertEqual(paths[0], r"C:\Windows\System32\vulkan-1.dll")
        self.assertEqual(paths[1], r"D:\Win\System32\vulkan-1.dll")
        self.assertIn(r"C:\Windows\SysWOW64\vulkan-1.dll", paths)
        self.assertEqual(paths[-1], r"D:\my bin\vulkan-1.dll")
        self.assertEqual(probe.find_loader("win32", env, lambda p: p in paths[1:]), paths[1])
        self.assertIsNone(probe.find_loader("win32", env, lambda p: False))
        del env["SystemRoot"]
        self.assertEqual(probe.candidate_loader_paths("win32", env)[0], paths[1])

    def test_linux(self):
        paths = probe.candidate_loader_paths("linux", {})
        self.assertIn("/usr/lib/x86_64-linux-gnu/libvulkan.so.1", paths)

    def test_names(self):
        self.assertEqual(probe.format_version((1 << 22) | (4 << 12) | 357), "1.4.357")
        self.assertEqual([probe.device_type_name(i) for i in range(5)],
                         ["other", "integrated", "discrete", "virtual", "cpu"])
        self.assertEqual(probe.result_name(-9), "VK_ERROR_INCOMPATIBLE_DRIVER")
        self.assertEqual(probe.result_name(5), "VK_INCOMPLETE")

    @unittest.skipUnless(c.sizeof(c.c_void_p) == 8, "64bit ABI")
    def test_layout(self):
        self.assertEqual(c.sizeof(probe.VkApplicationInfo), 48)
        self.assertEqual(c.sizeof(probe.VkInstanceCreateInfo), 64)
        props = probe.VkPhysicalDeviceProperties
        self.assertEqual(c.sizeof(props), 824)
        self.assertEqual(props.deviceName.offset, 20)
        self.assertEqual(props.limits.offset, 296)
        self.assertEqual(props.sparseProperties.offset, 800)

    def test_retry(self):
        calls = []

        def enumerate_fn(instance, count, handles):
            calls.append(handles is None)
            c.cast(count, c.POINTER(c.c_uint32))[0] = 1
            if len(calls) == 2:
                return 5
            if handles is not None:
                handles[0] = 42
            return 0

        self.assertEqual(probe.physical_devices(enumerate_fn, None), [42])
        self.assertEqual(calls, [True, False, True, False])

    def cli(self, *args):
        out = io.StringIO()
        with patch.dict(os.environ), redirect_stdout(out), redirect_stderr(out):
            code = probe.main(list(args))
        return code, out.getvalue()

    def test_missing_loader(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "missing.dll")
            code, log = self.cli("--plain", "--loader", path)
            self.assertEqual(code, 2)
            for part in ("missing.dll", "https://vulkan.lunarg.com/sdk/home", "GPUドライバに同梱",
                         "Apache-2.0", "出所不明", "公式配布物", "手動コピーせず", "VulkanRT.exe"):
                self.assertIn(part, log)

    def test_missing_manifest_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "absent")
            code, log = self.cli("--icd-json", path, "--loader", path)
            self.assertEqual(code, 1)
            self.assertIn("zip", log)
            self.assertIn("tools/build_icd.py", log)

    @unittest.skipUnless(c.sizeof(c.c_void_p) == 8, "64bit ABI")
    def test_modes(self):
        keys = ("VK_DRIVER_FILES", "VK_ICD_FILENAMES")
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, dict.fromkeys(keys, "old")):
            path = Path(tmp).resolve() / "stub.json"
            write_manifest(path, r".\stub.dll")
            args = ("--icd-json", str(path), "--loader", __file__, "--loader-debug")

            def fake(loader):
                for key in keys:
                    self.assertEqual(os.environ.get(key), str(path))
                self.assertEqual(os.environ["VK_LOADER_DEBUG"], "all")
                return None, [dict(deviceName=name, apiVersion="1.0.0", driverVersion=0,
                                   vendorID=1, deviceID=2, deviceType="virtual")]

            with patch.object(probe, "enumerate_devices", fake):
                name = "other"
                code, log = self.cli(*args)
                self.assertEqual(code, 1)
                self.assertIn("警告 library_path", log)
                (path.parent / "stub.dll").touch()
                name = "Apple M2 (M2RG stub)"
                code, log = self.cli(*args)
                self.assertEqual(code, 0)
                self.assertIn("LOADER ENUMERATION PASSED", log)
                self.assertNotIn("警告 library_path", log)

            def plain(loader):
                for key in keys:
                    self.assertNotIn(key, os.environ)
                return None, []

            with patch.object(probe, "enumerate_devices", plain):
                code, log = self.cli("--plain", "--loader", __file__)
                self.assertEqual(code, 0)
                self.assertIn("使えるドライバなし", log)


class LoaderTest(unittest.TestCase):
    def run_probe(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "tools/vk_loader_probe.py"), *args],
                              cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding="utf-8", errors="replace", timeout=30,
                              env=dict(os.environ, PYTHONIOENCODING="utf-8"))

    def setUp(self):
        if c.sizeof(c.c_void_p) != 8 or not probe.find_loader():
            self.skipTest("64bit Python と Vulkan ローダーが必要です")

    def test_plain(self):
        result = self.run_probe("--plain")
        self.assertIn(result.returncode, (0, 1), result.stdout)
        self.assertRegex(result.stdout, "物理デバイス|vkCreateInstance 失敗|vkEnumeratePhysicalDevices 失敗")

    def test_stub(self):
        cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
        if not cc:
            self.skipTest("C コンパイラが必要です")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            lib = folder / ("stub.dll" if sys.platform == "win32" else "stub.so")
            flags = [] if sys.platform == "win32" else ["-fPIC"]
            subprocess.run([cc, "-std=c11", "-shared", *flags, str(ROOT / "icd/m2rg_icd.c"),
                            "-o", str(lib)], cwd=folder, check=True)
            manifest = folder / "stub.json"
            write_manifest(manifest, lib)
            result = self.run_probe("--icd-json", str(manifest))
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("Apple M2 (M2RG stub)", result.stdout)
            self.assertIn("LOADER ENUMERATION PASSED", result.stdout)


if __name__ == "__main__":
    unittest.main()
