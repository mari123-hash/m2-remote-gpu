import json
import struct
import unittest
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.request import urlopen

from m2rg.browser_presenter import BrowserPresenter


class BrowserPresenterTests(unittest.TestCase):
    def setUp(self):
        try:
            self.presenter = BrowserPresenter(port=0, auto_open=False)
        except PermissionError as exc:
            self.skipTest(f"loopback sockets denied: {exc}")
        self.finished = Event()
        self.thread = Thread(target=self.presenter.run, args=(self.finished.is_set,))
        self.thread.start()
        self.addCleanup(self.stop)
        self.frame = SimpleNamespace(frames=1, width=2, height=1,
                                     framebuffer=bytearray(b"abcdefgh"))

    def stop(self):
        self.finished.set()
        self.thread.join(3)
        self.assertFalse(self.thread.is_alive())

    def get(self, path):
        with urlopen(self.presenter.url + path, timeout=3) as response:
            return response.read()

    def test_page(self):
        self.assertTrue(self.presenter.url.startswith("http://127.0.0.1:"))
        self.assertIn(b"<canvas", self.get(""))

    def test_snapshot(self):
        self.assertEqual(self.get("frame"), bytes(12))
        self.presenter.on_present(self.frame)
        self.frame.framebuffer[:] = bytes(8)
        self.assertEqual(self.get("frame"), struct.pack("<III", 1, 2, 1) + b"abcdefgh")

    def test_latest_only(self):
        self.presenter.on_present(self.frame)
        self.frame.frames = 257
        self.frame.framebuffer[:] = b"12345678"
        self.presenter.on_present(self.frame)
        expected = struct.pack("<III", 257, 2, 1) + b"12345678"
        self.assertEqual(self.get("frame"), expected)
        self.assertEqual(self.get("frame"), expected)

    def test_attach(self):
        previous = self.frame.on_present = Mock()
        self.presenter.attach(self.frame)
        self.frame.on_present(self.frame)
        previous.assert_called_once_with(self.frame)
        self.assertEqual(self.get("frame")[12:], b"abcdefgh")

    def test_status_lifecycle(self):
        status = json.loads(self.get("status"))
        self.assertEqual(status["state"], "waiting")
        self.assertEqual(status["epoch"], 0)

        frame = SimpleNamespace(frames=1, executed_frames=1, framebuffer_frame=1,
                                width=2, height=1, framebuffer=b"abcdefgh",
                                readbacks=1, skipped_readbacks=0, degraded=[])
        self.presenter.attach(frame)
        frame.on_present(frame)
        status = json.loads(self.get("status"))
        self.assertEqual(status["state"], "connected")
        self.assertEqual((status["epoch"], status["frames"]), (1, 1))
        self.assertEqual((status["width"], status["height"]), (2, 1))
        self.assertEqual(status["readbacks"], 1)

        self.presenter.session_ended()
        status = json.loads(self.get("status"))
        self.assertEqual(status["state"], "disconnected")
        self.assertFalse(status["connected"])
        # Last frame stays available (dimmed by the page) after disconnect.
        self.assertEqual(self.get("frame")[12:], b"abcdefgh")

        # Reconnect: new epoch, frame counter may restart.
        frame2 = SimpleNamespace(frames=1, executed_frames=1, framebuffer_frame=1,
                                 width=2, height=1, framebuffer=b"12345678")
        self.presenter.attach(frame2)
        frame2.on_present(frame2)
        status = json.loads(self.get("status"))
        self.assertEqual((status["state"], status["epoch"]), ("connected", 2))
        self.assertEqual(self.get("frame")[12:], b"12345678")

    def test_finished_closes_listener(self):
        self.get("")
        self.stop()
        with self.assertRaises(OSError):
            self.get("")


class StatusClockTests(unittest.TestCase):
    def test_fps_and_stall(self):
        now = [100.0]
        try:
            presenter = BrowserPresenter(port=0, auto_open=False,
                                         clock=lambda: now[0])
        except PermissionError as exc:
            self.skipTest(f"loopback sockets denied: {exc}")
        self.addCleanup(presenter._server.server_close)
        frame = SimpleNamespace(frames=0, executed_frames=0, framebuffer_frame=0,
                                width=1, height=1, framebuffer=b"abcd")
        presenter.attach(frame)
        # 11 presents at 10 fps, but only every other readback is fresh:
        # present fps must read ~10, display fps ~5.
        for i in range(11):
            now[0] = 100.0 + i * 0.1
            frame.frames = frame.executed_frames = i + 1
            if i % 2 == 0:
                frame.framebuffer_frame = i + 1
            frame.on_present(frame)
        status = presenter.status()
        self.assertEqual(status["state"], "connected")
        self.assertAlmostEqual(status["present_fps"], 10.0, places=1)
        self.assertAlmostEqual(status["display_fps"], 5.0, places=1)
        # Frames stop: stalled label and fps decays to 0, not frozen live.
        now[0] += 3.0
        status = presenter.status()
        self.assertEqual(status["state"], "stalled")
        self.assertEqual(status["present_fps"], 0.0)
        self.assertAlmostEqual(status["last_frame_age_s"], 3.0, places=2)


class LifecycleTests(unittest.TestCase):
    @patch("m2rg.browser_presenter.ThreadingHTTPServer")
    def test_resolution_status(self, server):
        page = BrowserPresenter(resolution=(1280, 1024))._page
        self.assertIn(b"Waiting for a frame  1280x1024", page)
        self.assertIn(b"Frame ${count}  ${width}x${height}", page)

    @patch("m2rg.browser_presenter.ThreadingHTTPServer")
    def test_interrupt_propagates_and_closes_listener(self, server):
        presenter = BrowserPresenter(port=0, auto_open=False)
        with self.assertRaises(KeyboardInterrupt):
            presenter.run(Mock(side_effect=KeyboardInterrupt))
        server.return_value.__exit__.assert_called_once()

    @patch("m2rg.browser_presenter.ThreadingHTTPServer")
    def test_browser_launch_failure(self, server):
        presenter = BrowserPresenter()
        server.assert_called_once_with(("127.0.0.1", 47611), unittest.mock.ANY)
        with patch("webbrowser.open", side_effect=OSError) as launch:
            presenter._open()
        launch.assert_called_once_with(presenter.url)
