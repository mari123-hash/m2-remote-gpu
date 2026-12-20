"""Phase 2.5: VulkanRenderer wiring, renderer switch, LAN triangle.

GPU execution itself is hardware-only; here a fake executor proves
the received-buffer -> spec -> pixels -> PNG path, RenderError
session survival, and the lan_triangle client/server over loopback
with the software renderer.
"""
from __future__ import annotations

import socket
import struct
import sys
import unittest
from pathlib import Path
from threading import Thread
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from m2rg import commands as c
from m2rg.browser_presenter import BrowserPresenter
from m2rg.client import FRAME, SETUP, VERTICES, Client
from m2rg.mac_renderer import VulkanRenderer
from m2rg.protocol import CHUNK, ProtocolError
from m2rg.renderers import make_renderer
from m2rg.server import NullRenderer, RenderError, serve
from m2rg.software_renderer import SoftwareRenderer
from m2rg.transport import MemoryTransport

import lan_triangle
import net_bench


def fake_pixels(spec):
    """Stand-in GPU: paint clear color, mark a known block."""
    w, h = spec["width"], spec["height"]
    clear = bytes(max(0, min(255, round(v * 255))) for v in spec["clear"])
    pixels = bytearray(clear * (w * h))
    for i in range(0, 100 * 4, 4):
        pixels[i:i + 4] = b"\xff\x00\x00\xff"
    return bytes(pixels)


class VulkanRendererTests(unittest.TestCase):
    def make(self, **kw):
        return VulkanRenderer(64, 64, executor=fake_pixels, **kw)

    def test_spec_uses_received_buffer(self):
        seen = {}

        def executor(spec):
            seen.update(spec)
            return fake_pixels(spec)

        r = VulkanRenderer(64, 64, executor=executor)
        r.upload(CHUNK.pack(1, 0) + VERTICES)
        self.assertFalse(r.execute(SETUP))
        self.assertTrue(r.execute(FRAME))
        self.assertEqual(seen["draws"][0]["vertex_data"], VERTICES)
        self.assertEqual(seen["draws"][0]["stride"], 8)
        self.assertEqual(seen["clear"], (0, 0, 0, 1))
        draw, = seen["draws"]
        self.assertEqual((draw["kind"], draw["vertex_count"], draw["first_vertex"]),
                         ("draw", 3, 0))
        self.assertEqual(r.executed_frames, 1)
        self.assertEqual(r.non_clear_pixels(), 100)
        self.assertTrue(r.png_bytes().startswith(b"\x89PNG"))

    def test_indexed_spec(self):
        seen = {}
        r = VulkanRenderer(64, 64,
                           executor=lambda s: seen.update(s)
                           or fake_pixels(s))
        indices = struct.pack("<3H", 0, 1, 2)
        r.upload(CHUNK.pack(1, 0) + VERTICES)
        r.upload(CHUNK.pack(2, 0) + indices)
        r.execute(SETUP + [c.CreateBuffer(4, len(indices)),
                           c.UploadBufferData(4, 2)])
        batch = [c.BeginRenderPass(0, 0, 0, 1), c.BindPipeline(3),
                 c.BindVertexBuffer(1), c.BindIndexBuffer(4, 2),
                 c.DrawIndexed(3, 0, 0), c.EndRenderPass(), c.Present()]
        self.assertTrue(r.execute(batch))
        draw = seen["draws"][0]
        self.assertEqual(draw["kind"], "indexed")
        self.assertEqual(draw["index_data"], indices)
        self.assertEqual(draw["index_size"], 2)

    def test_vk_result_raises_vulkan_error(self):
        from m2rg.vulkan_ctypes import Vulkan, VulkanError
        lib = Mock()
        lib.vkCreateGraphicsPipelines.return_value = -3
        with self.assertRaisesRegex(VulkanError, "vkCreateGraphicsPipelines failed: VkResult=-3"):
            Vulkan(lib).call("vkCreateGraphicsPipelines")

    def test_executor_failure_raises_render_error(self):
        def boom(spec):
            raise RuntimeError("gpu exploded")
        r = VulkanRenderer(64, 64, executor=boom)
        r.upload(CHUNK.pack(1, 0) + VERTICES)
        r.execute(SETUP)
        with self.assertRaisesRegex(RenderError, "gpu exploded"):
            r.execute(FRAME)


class ServeRenderErrorTests(unittest.TestCase):
    def test_runtime_error_and_callback_survive(self):
        class FlakyRenderer(NullRenderer):
            def execute(self, batch):
                presented = super().execute(batch)
                if presented and self.frames == 1:
                    raise RuntimeError("pipeline failed")
                return presented

            def on_present(self, renderer):
                if self.frames == 2:
                    raise RuntimeError("callback failed")

        renderer = FlakyRenderer()
        local, remote = MemoryTransport.pair()
        thread = Thread(target=serve, args=(remote, renderer), daemon=True)
        with self.assertLogs("m2rg.server", level="ERROR") as logs:
            thread.start()
            client = Client(local)
            client.setup_triangle()
            with self.assertRaisesRegex(ProtocolError, "pipeline failed"):
                client.draw_one()
            self.assertEqual(renderer.frames, 1)
            client.frames = renderer.frames
            client.draw_one()
            client.draw_one()
            self.assertEqual(client.frames, 3)
            client.close()
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertIn("callback failed", logs.output[0])

    def test_error_reply_and_session_survives(self):
        calls = {"n": 0}

        def flaky(spec):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RenderError("first frame fails")
            return fake_pixels(spec)

        renderer = VulkanRenderer(64, 64, executor=flaky)
        local, remote = MemoryTransport.pair()
        thread = Thread(target=serve, args=(remote, renderer), daemon=True)
        thread.start()
        client = Client(local)
        client.setup_triangle()
        with self.assertRaises(ProtocolError) as ctx:
            client.draw_one()
        self.assertIn("first frame fails", str(ctx.exception))
        # Session still alive; frame counter advanced server-side, so
        # resync the client counter before the next ack check.
        client.frames = renderer.frames
        seconds = client.draw_one()
        self.assertGreaterEqual(seconds, 0)
        self.assertEqual(renderer.executed_frames, 1)
        client.close()
        thread.join(2)
        self.assertFalse(thread.is_alive())


class RendererSwitchTests(unittest.TestCase):
    def test_monitor_resolution(self):
        r = make_renderer("software", width=1280, height=1024)
        r.upload(CHUNK.pack(1, 0) + VERTICES)
        r.execute(SETUP)
        self.assertTrue(r.execute(FRAME))
        self.assertEqual(len(r.framebuffer), 1280 * 1024 * 4)
        self.assertEqual(r.non_clear_pixels(), 163840)
        self.assertNotEqual(r.pixel(640, 512), r.pixel(1279, 1023))
        self.assertEqual(struct.unpack_from(">II", r.png_bytes(), 16), (1280, 1024))

        with patch("m2rg.browser_presenter.ThreadingHTTPServer"):
            preview = BrowserPresenter(auto_open=False)
        preview.on_present(r)
        self.assertEqual(struct.unpack_from("<III", preview._latest), (r.frames, 1280, 1024))
        self.assertEqual(preview._latest[12:], r.framebuffer)

    def test_serve_resolution(self):
        argv = ["lan_triangle.py", "serve", "--width", "1280", "--height", "1024"]
        with patch.object(sys, "argv", argv), patch.object(lan_triangle, "run_server") as run:
            lan_triangle.main()
        self.assertEqual(run.call_args.kwargs, {"width": 1280, "height": 1024})

    @patch("builtins.print")
    @patch("socket.create_server")
    def test_receiver_logs(self, create, output):
        listener = create.return_value.__enter__.return_value
        listener.getsockname.return_value = ("0.0.0.0", 47610)
        with patch.object(lan_triangle, "_run_window"):
            lan_triangle.run_server(47610, "software", window="browser")
        banner = output.call_args.args[0]
        self.assertIn("==== M2RG RECEIVER 256x256", banner)
        self.assertIn("renderer=software port=47610 out=lan-triangle.png preview=browser", banner)
        self.assertIn("1280x1024にするなら Ctrl+C して --width 1280 --height 1024", banner)

        for tool in (lan_triangle, net_bench):
            output.reset_mock()
            listener.accept.side_effect = [(Mock(), ("localhost", 1234)), KeyboardInterrupt]
            with patch.object(tool, "serve"), self.assertRaises(KeyboardInterrupt):
                tool.run_server(47610, "software", width=1280, height=1024)
            banner = output.call_args_list[0].args[0]
            self.assertIn("M2RG RECEIVER 1280x1024", banner)
            self.assertIn("preview=off", banner)
            self.assertNotIn("WARNING", banner)
            self.assertIn("session resolution=1280x1024", output.call_args_list[1].args[0])

    @patch("builtins.print")
    def test_png_triangle_reference(self, output):
        renderer = make_renderer("software", width=1280, height=1024, out_png="test.png")
        frame = Mock(frames=1)
        frame.non_clear_pixels.return_value = 16304
        renderer.on_present(frame)
        message = output.call_args.args[0]
        self.assertIn("1280x1024", message)
        self.assertIn("non-clear pixels=16304", message)
        self.assertIn("expected 163840 for the triangle only", message)
        self.assertIn("depth/bench may differ", message)

    def test_dimension_defaults(self):
        r = make_renderer("software", size=128, width=320)
        self.assertEqual((r.width, r.height), (320, 128))
        r = make_renderer("vulkan", height=144)
        self.assertEqual((r.width, r.height), (256, 144))
        with self.assertRaises(ValueError):
            make_renderer("software", width=0)

    def test_factory_kinds(self):
        self.assertEqual(type(make_renderer("null")).__name__,
                         "NullRenderer")
        self.assertIsInstance(make_renderer("software"), SoftwareRenderer)
        self.assertIsInstance(make_renderer("vulkan"), VulkanRenderer)
        with self.assertRaises(ValueError):
            make_renderer("metal")


class LanTriangleLoopbackTests(unittest.TestCase):
    def test_client_errors_exit_cleanly(self):
        for failure in (ProtocolError("pipeline failed"), EOFError(), OSError("offline")):
            with self.subTest(failure=failure), patch.object(
                    sys, "argv", ["lan_triangle.py", "client", "localhost"]), patch.object(
                    Client, "connect", side_effect=failure):
                with self.assertRaises(SystemExit) as ctx:
                    lan_triangle.main()
                self.assertEqual(ctx.exception.code,
                                 "error: " + (str(failure) or type(failure).__name__))

    def test_client_software_renderer_in_memory(self):
        local, remote = MemoryTransport.pair()
        renderer = make_renderer("software", size=128)
        thread = Thread(target=serve, args=(remote, renderer), daemon=True)
        thread.start()
        with patch.object(Client, "connect", return_value=Client(local)):
            times = lan_triangle.run_client("localhost", 47610, frames=2)
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(times), 2)
        self.assertEqual(renderer.frames, 2)
        self.assertEqual(renderer.non_clear_pixels(), 128 * 128 // 8)

    def test_client_server_software_renderer(self):
        try:
            listener = socket.create_server(("127.0.0.1", 0))
        except PermissionError as exc:
            self.skipTest(f"loopback sockets denied: {exc}")
        port = listener.getsockname()[1]
        renderer = make_renderer("software", size=128)
        result = {}

        def server():
            conn, _ = listener.accept()
            from m2rg.transport import TcpTransport
            serve(TcpTransport(conn), renderer)
            conn.close()
            result["frames"] = renderer.frames

        thread = Thread(target=server, daemon=True)
        thread.start()
        times = lan_triangle.run_client("127.0.0.1", port, frames=2)
        thread.join(5)
        listener.close()
        self.assertEqual(len(times), 2)
        self.assertEqual(result.get("frames"), 2)
        self.assertEqual(renderer.non_clear_pixels(), 128 * 128 // 8)


if __name__ == "__main__":
    unittest.main()


class PersistentContextTests(unittest.TestCase):
    def test_render_frame_uses_given_context(self):
        from m2rg.vulkan_ctypes import render_frame

        class FakeContext:
            def __init__(self):
                self.calls = 0

            def render(self, spec):
                self.calls += 1
                return b"\x00" * (spec["width"] * spec["height"] * 4)

        ctx = FakeContext()
        spec = {"width": 4, "height": 4}
        self.assertEqual(len(render_frame(spec, context=ctx)), 64)
        self.assertEqual(len(render_frame(spec, context=ctx)), 64)
        self.assertEqual(ctx.calls, 2)

    def test_destroy_signatures_registered(self):
        from m2rg import vulkan_ctypes as vc
        for name in ("vkDestroyBuffer", "vkFreeMemory", "vkDestroyFence",
                     "vkResetCommandBuffer", "vkResetFences",
                     "vkDestroyPipeline", "vkDestroyCommandPool"):
            self.assertIn(name, vc._SIGNATURES)

    def test_png_saved_first_frame_and_on_close(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "out.png")
            r = VulkanRenderer(64, 64, out_png=path,
                               executor=fake_pixels)
            r.upload(CHUNK.pack(1, 0) + VERTICES)
            r.execute(SETUP)
            r.execute(FRAME)
            self.assertTrue(Path(path).exists())
            first = Path(path).read_bytes()
            r.execute(FRAME)
            # second frame does not rewrite PNG in ack path
            self.assertEqual(Path(path).read_bytes(), first)
            r.close()
