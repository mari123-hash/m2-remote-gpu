"""Display readback scheduling, preview delivery and final snapshots."""
import ctypes
import sys
import unittest
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from m2rg import commands as c, vulkan_ctypes as vk
from m2rg.browser_presenter import BrowserPresenter
from m2rg.client import FRAME, SETUP, VERTICES
from m2rg.mac_renderer import VulkanRenderer
from m2rg.protocol import CHUNK
from m2rg.readback import ReadbackThrottle
from m2rg.renderers import make_renderer
from m2rg.server import RenderError
from m2rg.window_presenter import WindowPresenter


RED = [c.BeginRenderPass(1, 0, 0, 1)] + FRAME[1:]


def setup_triangle(renderer):
    renderer.upload(CHUNK.pack(1, 0) + VERTICES)
    renderer.execute(SETUP)
    return renderer


def paint(spec):
    return bytes(round(v * 255) for v in spec["clear"]) * (spec["width"] * spec["height"])


class ThrottleTests(unittest.TestCase):
    def test_interval(self):
        clock = Mock(return_value=0)
        throttle = ReadbackThrottle(clock=clock)
        self.assertTrue(throttle.due())
        throttle.mark()
        self.assertFalse(throttle.due())
        clock.return_value = 1 / 60
        self.assertTrue(throttle.due())

    def test_limits(self):
        for hz, expected in ((0, False), (None, True)):
            throttle = ReadbackThrottle(hz)
            self.assertTrue(throttle.due(0))
            throttle.mark(0)
            self.assertEqual(throttle.due(100), expected)
        with self.assertRaises(ValueError):
            ReadbackThrottle(-1)


class RendererTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.clock = Mock(return_value=0)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "frame.png"

    def render(self, spec, readback):
        self.calls.append((spec, readback))
        if readback:
            return paint(spec)

    def make(self, executor=None):
        return setup_triangle(VulkanRenderer(8, 8, executor=executor or self.render,
                                             clock=self.clock, out_png=self.path))

    def test_display(self):
        r = self.make()
        r.wants_display = True
        r.execute(FRAME)
        first = r.framebuffer
        r.execute(RED)
        self.assertIs(r.framebuffer, first)
        self.assertEqual((r.frames, r.framebuffer_frame, r.readbacks, r.skipped_readbacks),
                         (2, 1, 1, 1))
        self.clock.return_value = 0.02
        r.execute(RED)
        self.assertEqual([flag for _, flag in self.calls], [True, False, True])
        self.assertEqual((r.framebuffer_frame, r.readbacks), (3, 2))
        self.assertNotEqual(first, r.framebuffer)
        self.assertFalse(r.flush_readback())

    def test_headless_final(self):
        r = self.make()
        r.execute(FRAME)
        first = self.path.read_bytes()
        for i in range(1, 10):
            self.clock.return_value = i
            r.execute(RED)
        self.assertEqual((r.readbacks, r.skipped_readbacks), (1, 9))
        self.assertEqual(self.path.read_bytes(), first)
        seen = []
        r.on_present = lambda frame: seen.append(frame.framebuffer_frame)
        r.close()
        r.close()
        self.assertEqual(seen, [10])
        self.assertEqual((r.executed_frames, r.readbacks), (10, 2))
        self.assertIs(self.calls[-1][0], self.calls[-2][0])
        self.assertTrue(self.calls[-1][1])
        self.assertNotEqual(first, self.path.read_bytes())
        self.assertEqual(self.path.read_bytes(), r.png_bytes())

    def test_legacy(self):
        def legacy(spec):
            self.calls.append(spec)
            return bytearray(paint(spec))

        r = self.make(legacy)
        r.execute(FRAME)
        first = r.framebuffer
        r.execute(RED)
        self.assertIsInstance(first, bytes)
        self.assertIs(first, r.framebuffer)
        self.assertEqual((len(self.calls), r.framebuffer_frame), (2, 1))

    def test_failed_execution_preserves_last_success(self):
        def executor(spec, **kwargs):
            if len(self.calls) == 2:
                self.calls.append(None)
                raise RuntimeError("failed")
            return self.render(spec, **kwargs)

        r = self.make(executor)
        r.execute(FRAME)
        r.execute(RED)
        r.wants_display = True
        self.clock.return_value = 1
        with self.assertRaises(RenderError):
            r.execute(FRAME)
        # Failed present stays in ack numbering; executed count does not move.
        self.assertEqual((r.frames, r.executed_frames, r.readbacks, r.skipped_readbacks),
                         (3, 2, 1, 1))
        self.assertTrue(r.flush_readback())
        self.assertIs(self.calls[-1][0], self.calls[1][0])

    def test_failed_flush(self):
        def executor(spec, readback):
            if readback and self.calls:
                raise RuntimeError("flush failed")
            return self.render(spec, readback)

        r = self.make(executor)
        r.execute(FRAME)
        first = self.path.read_bytes()
        r.execute(RED)
        self.path.unlink()
        with patch("sys.stderr") as log:
            r.close()
        self.assertIn("flush failed", str(log.write.call_args_list))
        self.assertEqual(first, self.path.read_bytes())
        self.assertEqual(r.framebuffer_frame, 1)

    def test_software(self):
        r = setup_triangle(make_renderer("software", size=8, out_png=self.path))
        r.execute(FRAME)
        r.on_present(r)
        first = self.path.read_bytes()
        self.assertEqual(r.framebuffer_frame, 1)
        r.execute(RED)
        r.on_present(r)
        self.assertEqual(r.framebuffer_frame, 2)
        self.assertEqual(self.path.read_bytes(), first)
        r.close()
        self.assertNotEqual(self.path.read_bytes(), first)
        self.assertEqual(self.path.read_bytes(), r.png_bytes())
        single = setup_triangle(make_renderer("software", size=8, out_png=self.path))
        single.execute(FRAME)
        self.path.unlink()
        single.close()
        self.assertEqual(self.path.read_bytes(), single.png_bytes())


class PresenterTests(unittest.TestCase):
    def setUp(self):
        self.previous = Mock()
        self.frame = SimpleNamespace(frames=1, executed_frames=1, framebuffer_frame=0,
                                     width=1, height=1, framebuffer=b"abcd",
                                     on_present=self.previous)

    def test_window(self):
        window = WindowPresenter(tk=Mock())
        window.attach(self.frame)
        self.assertTrue(self.frame.wants_display)
        self.frame.on_present(self.frame)
        self.previous.assert_called_once_with(self.frame)
        self.assertFalse(window._pending)

    def test_browser(self):
        try:
            preview = BrowserPresenter(port=0, auto_open=False)
        except PermissionError as exc:
            self.skipTest(f"loopback sockets denied: {exc}")
        done = Event()
        thread = Thread(target=preview.run, args=(done.is_set,))
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(done.set)
        conn = HTTPConnection("127.0.0.1", preview._server.server_port, timeout=3)
        self.addCleanup(conn.close)

        def get(tag=None):
            conn.request("GET", "/frame", headers={"If-None-Match": tag} if tag else {})
            response = conn.getresponse()
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return response.status, response.getheader("ETag"), response.read()

        frame = self.frame
        preview.attach(frame)
        self.assertTrue(frame.wants_display)
        frame.on_present(frame)
        self.previous.assert_called_once_with(frame)
        self.assertEqual(preview._latest, bytes(12))
        frame.frames = 2  # an earlier present failed on the GPU
        frame.framebuffer_frame = 1
        frame.on_present(frame)
        self.assertIs(preview._snapshot[1], frame.framebuffer)
        status, tag, body = get()
        self.assertEqual((status, tag, body), (200, '"1:2:1x1"', preview._latest))
        self.assertEqual(get(tag), (304, tag, b""))
        frame.frames = 3
        frame.executed_frames = frame.framebuffer_frame = 2
        frame.on_present(frame)
        self.assertEqual(get(tag), (200, '"1:3:1x1"', preview._latest))
        other = SimpleNamespace(frames=2, width=1, height=1, framebuffer=b"efgh")
        preview.attach(other)
        other.on_present(other)
        self.assertEqual(get('"1:3:1x1"'), (200, '"2:2:1x1"', preview._latest))


class ContextTests(unittest.TestCase):
    def test_render_frame(self):
        ctx = Mock()
        spec = {}
        vk.render_frame(spec, context=ctx)
        vk.render_frame(spec, context=ctx, readback=False)
        self.assertEqual(ctx.render.call_args_list, [call(spec), call(spec, readback=False)])

    def test_record(self):
        calls = []
        pixels = ctypes.create_string_buffer(b"abcd")

        def record(name, *args):
            calls.append(name)
            if name == "vkMapMemory":
                args[-1]._obj.value = ctypes.addressof(pixels)

        ctx = Mock(_closed=False, device=vk.VP(1), cmd=vk.VP(2), fence=vk.U64(3),
                   frames_rendered=0)
        ctx.vk.call = ctx.vk.void = record
        ctx._target.return_value = dict(render_pass=1, framebuffer=2, image=3,
                                        readback=4, readback_mem=5)
        ctx._pipeline.return_value = (1, 2)
        # Stub vertex upload so only readback can map memory in this test.
        ctx._make_buffer.return_value = (vk.U64(6), vk.U64(7))
        draw = dict(kind="draw", vertex_count=3, first_vertex=0,
                    vertex_data=VERTICES, stride=8)
        spec = dict(width=1, height=1, clear=(0, 0, 0, 1), draws=[draw])
        self.assertIsNone(vk.VulkanContext.render(ctx, spec, readback=False))
        self.assertEqual(ctx.last_timings["readback_s"], 0.0)
        self.assertIn("vkQueueSubmit", calls)
        self.assertIn("vkWaitForFences", calls)
        self.assertNotIn("vkCmdCopyImageToBuffer", calls)
        self.assertNotIn("vkMapMemory", calls)
        self.assertEqual(vk.VulkanContext.render(ctx, spec), b"abcd")
        self.assertIn("vkCmdCopyImageToBuffer", calls)
        self.assertIn("vkMapMemory", calls)
