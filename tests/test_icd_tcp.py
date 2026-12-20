"""ICD -> Mac TCP HELLO probe tests (docs/icd-tcp.md).

Builds the ICD as a shared library, then runs vkCreateInstance in a
subprocess (so stderr and the environment are isolated) against:
  * a real m2rg server session on loopback (HELLO_ACK expected),
  * a closed port (instance creation must still succeed),
  * no M2RG_MAC_HOST at all (no connection attempt, no log line),
  * an invalid host/port (logged, instance creation still succeeds).
Run directly with ``probe <library>`` for the subprocess half.
"""
import ctypes as c
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))


def probe(lib):
    """Create and destroy one instance; print markers for the parent."""
    dll = c.CDLL(str(lib))
    create = dll.vkCreateInstance
    create.argtypes = [c.c_void_p, c.c_void_p, c.POINTER(c.c_void_p)]
    create.restype = c.c_int
    destroy = dll.vkDestroyInstance
    destroy.argtypes = [c.c_void_p, c.c_void_p]
    destroy.restype = None
    # VkInstanceCreateInfo: sType=1, everything else zero (64 bytes is
    # comfortably larger than the real struct on LP64/LLP64).
    info = (c.c_ubyte * 64)()
    c.c_uint32.from_buffer(info).value = 1
    instance = c.c_void_p()
    result = create(info, None, c.byref(instance))
    print(f"vkCreateInstance={result} instance={'set' if instance.value else 'null'}",
          flush=True)
    if instance.value:
        destroy(instance, None)
    print("probe done", flush=True)
    return 0 if result == 0 and instance.value else 1


class IcdTcpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
        if not cls.cc or c.sizeof(c.c_void_p) != 8:
            raise unittest.SkipTest("requires a C compiler and 64-bit Python")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.lib = Path(cls.tmp.name) / ("m2rg_icd.dll" if sys.platform == "win32"
                                        else "m2rg_icd.so")
        flags = [] if sys.platform == "win32" else ["-fPIC"]
        subprocess.run([cls.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-shared",
                        *flags, str(ROOT / "icd/m2rg_icd.c"), "-o", str(cls.lib)],
                       check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_probe(self, env_extra):
        env = {k: v for k, v in os.environ.items()
               if k not in ("M2RG_MAC_HOST", "M2RG_MAC_PORT")}
        env.update(env_extra)
        return subprocess.run([sys.executable, str(Path(__file__).resolve()),
                               "probe", str(self.lib)],
                              env=env, capture_output=True, text=True, timeout=30)

    def loopback_listener(self):
        # Match the transport tests in sandboxes without AF_INET permission.
        try:
            return socket.create_server(("127.0.0.1", 0))
        except PermissionError as exc:
            self.skipTest(f"loopback sockets denied: {exc}")

    def test_hello_ack_against_real_server(self):
        from m2rg.protocol import Capabilities
        from m2rg.server import serve
        from m2rg.transport import TcpTransport

        listener = self.loopback_listener()
        port = listener.getsockname()[1]
        errors = []

        def serve_one():
            try:
                conn, _ = listener.accept()
                serve(TcpTransport(conn))
            except Exception as exc:  # surfaced in the test body
                errors.append(exc)

        thread = threading.Thread(target=serve_one, daemon=True)
        thread.start()
        try:
            result = self.run_probe({"M2RG_MAC_HOST": "127.0.0.1",
                                     "M2RG_MAC_PORT": str(port)})
        finally:
            listener.close()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("vkCreateInstance=0", result.stdout)
        self.assertIn("[m2rg-icd] HELLO_ACK host=127.0.0.1:%d" % port, result.stderr)
        self.assertIn("max_payload=1048576", result.stderr)
        self.assertIn("features=%#x" % (Capabilities().features & 127), result.stderr)
        # Destroy sent SHUTDOWN, so the server session ends cleanly.
        thread.join(timeout=10)
        self.assertFalse(thread.is_alive(), "server session did not end")
        self.assertEqual(errors, [])

    def test_unreachable_mac_still_creates_instance(self):
        sock = self.loopback_listener()
        port = sock.getsockname()[1]
        sock.close()  # now a closed port: connect is refused
        result = self.run_probe({"M2RG_MAC_HOST": "127.0.0.1",
                                 "M2RG_MAC_PORT": str(port)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("vkCreateInstance=0", result.stdout)
        self.assertIn("stage=connect", result.stderr)
        self.assertIn("continuing without Mac connection", result.stderr)

    def test_unset_env_never_connects_or_logs(self):
        result = self.run_probe({})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("vkCreateInstance=0", result.stdout)
        self.assertNotIn("[m2rg-icd]", result.stderr)

    def test_invalid_env_still_creates_instance(self):
        for env, stage in [
            ({"M2RG_MAC_HOST": "mac.local"}, "stage=env-host-ipv4"),
            ({"M2RG_MAC_HOST": "127.0.0.1", "M2RG_MAC_PORT": "99999"},
             "stage=env-port"),
            ({"M2RG_MAC_HOST": "127.0.0.1", "M2RG_MAC_PORT": "abc"},
             "stage=env-port"),
        ]:
            with self.subTest(env=env):
                result = self.run_probe(env)
                self.assertEqual(result.returncode, 0,
                                 result.stdout + result.stderr)
                self.assertIn(stage, result.stderr)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "probe":
        sys.exit(probe(Path(sys.argv[2]).resolve()))
    unittest.main()
