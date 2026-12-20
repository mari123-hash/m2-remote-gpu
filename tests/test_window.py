"""Headless preview and receiver lifecycle tests."""
import os
import sys
import unittest
from pathlib import Path
from threading import Event, current_thread, main_thread
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from m2rg.window_presenter import WindowPresenter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import lan_triangle


class WindowTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, M2RG_TK_SAFE="0")
        env.start()
        self.addCleanup(env.stop)
        self.tk = Mock(TkVersion=8.5)
        self.image = self.tk.PhotoImage.return_value
        self.image.get.return_value = (97, 98, 99)
        self.image.zoom.return_value.get.return_value = "97 98 99"
        self.window = WindowPresenter(zoom=2, tk=self.tk)
        self.frame = SimpleNamespace(frames=1, width=1, height=1,
                                     framebuffer=bytearray(b"abcX"))

    def test_latest_snapshot_only_and_resize(self):
        self.window.on_present(self.frame)
        self.frame.frames = 2
        self.frame.framebuffer[:] = b"defY"
        self.window.on_present(self.frame)
        self.frame.framebuffer[:] = b"ghiZ"
        self.image.get.return_value = (100, 101, 102)
        self.image.zoom.return_value.get.return_value = "100 101 102"
        self.tk.PhotoImage.assert_not_called()
        self.window._refresh()
        self.window._refresh()
        self.tk.PhotoImage.assert_called_once_with(
            master=self.window.root, data=b"P6\n1 1\n255\ndef", format="PPM")
        image = self.tk.PhotoImage.return_value
        image.zoom.assert_called_once_with(2, 2)
        self.window.label.configure.assert_called_once_with(image=image.zoom.return_value)
        title = self.window.root.title.call_args[0][0]
        self.assertTrue(title.startswith("M2 Remote GPU | frame 2 | 1x1 | "), title)
        self.assertIn("present ", title)
        self.assertIn("display ", title)

        self.assertIs(self.window._source, image)
        self.assertIs(self.window._image, image.zoom.return_value)
        self.image.get.side_effect = lambda x, y: tuple(b"ghijkl"[3*x:3*x+3])
        image.zoom.return_value.get.side_effect = lambda x, y: image.get(x//2, y//2)
        self.frame.width = 2
        self.frame.framebuffer.extend(b"jklZ")
        self.window.on_present(self.frame)
        self.window._refresh()
        self.assertEqual(self.tk.PhotoImage.call_args.kwargs["data"],
                         b"P6\n2 1\n255\nghijkl")
        title = self.window.root.title.call_args[0][0]
        self.assertTrue(title.startswith("M2 Remote GPU | frame 2 | 2x1 | "), title)

    def test_white_ppm_switches_to_put_once(self):
        bad = Mock()
        bad.get.return_value = (255, 255, 255)
        self.tk.PhotoImage.side_effect = [bad, self.image, self.image]
        with patch("sys.stderr") as log:
            for _ in range(2):
                self.window.on_present(self.frame)
                self.window._refresh()
        self.assertEqual(self.tk.PhotoImage.call_count, 3)
        self.tk.PhotoImage.assert_called_with(master=self.window.root, width=1, height=1)
        self.image.put.assert_called_with("{#616263}", to=(0, 0))
        self.assertIs(self.window._source, self.image)
        self.assertIs(self.window._image, self.image.zoom.return_value)
        self.assertEqual(str(log.write.call_args_list).count("TkVersion=8.5 preview=put zoom=2x"), 1)

    def test_zoom_mismatch_keeps_source_at_native_size(self):
        self.image.zoom.return_value.get.return_value = (255, 255, 255)
        for _ in range(2):
            self.window.on_present(self.frame)
            self.window._refresh()
        self.image.zoom.assert_called_once_with(2, 2)
        self.window.label.configure.assert_called_with(image=self.image)
        self.assertIs(self.window._source, self.window._image)
        self.tk.Label.assert_called_once_with(self.window.root, bg="black")

    def test_decoder_and_zoom_exceptions(self):
        self.tk.PhotoImage.side_effect = [RuntimeError("PPM"), self.image]
        self.image.zoom.side_effect = RuntimeError("zoom")
        self.window.on_present(self.frame)
        self.window._refresh()
        self.image.put.assert_called_once()
        self.assertIs(self.window._image, self.image)

    def test_platform_defaults_and_safe_overrides(self):
        for platform, value, safe in (("darwin", None, True), ("darwin", "0", False),
                                      ("linux", None, False), ("linux", "1", True)):
            with self.subTest(platform=platform, value=value), patch.dict(os.environ), \
                    patch.object(sys, "platform", platform):
                if value is None:
                    os.environ.pop("M2RG_TK_SAFE", None)
                else:
                    os.environ["M2RG_TK_SAFE"] = value
                self.tk.reset_mock()
                window = WindowPresenter(zoom=2, tk=self.tk)
                window.root.configure.assert_called_once_with(bg="black")
                window.on_present(self.frame)
                window._refresh()
                if safe:
                    self.tk.PhotoImage.assert_called_once_with(master=window.root, width=1, height=1)
                    self.image.put.assert_called_once_with("{#616263}", to=(0, 0))
                    self.image.zoom.assert_not_called()
                else:
                    self.assertEqual(self.tk.PhotoImage.call_args.kwargs["format"], "PPM")
                    self.image.put.assert_not_called()
                    self.image.zoom.assert_called_once_with(2, 2)

    @unittest.skipUnless(os.environ.get("M2RG_TEST_TK") == "1", "optional real Tk")
    def test_real_tk_pixels(self):
        window = WindowPresenter(zoom=2)
        self.addCleanup(window.root.destroy)
        pixels = bytes(range(36))
        frame = SimpleNamespace(frames=1, width=3, height=3, framebuffer=pixels)
        for use_put in (False, True):
            window._use_put = use_put
            window.on_present(frame)
            window._refresh()
            window.root.update()
            self.assertEqual(window._use_put, use_put)
            self.assertEqual(window._zoom, 2)
            for y in range(6):
                for x in range(6):
                    i = 4 * (y // 2 * 3 + x // 2)
                    self.assertEqual(window._image.get(x, y), tuple(pixels[i:i + 3]))

    def test_callbacks_run_even_for_dropped_frames(self):
        save = self.frame.on_present = Mock()
        self.window.attach(self.frame)
        for count in (1, 2):
            self.frame.frames = count
            self.frame.on_present(self.frame)
        self.assertEqual(save.call_count, 2)
        save.assert_called_with(self.frame)
        self.window._refresh()
        self.tk.PhotoImage.assert_called_once()

    def test_session_ended_title_applied_on_refresh(self):
        # session_ended runs on the receiver thread and must not
        # touch Tk; _refresh (main thread) applies the title.
        self.window.attach(self.frame)
        self.window._refresh()
        self.assertIn("connected - waiting for frame",
                      self.window.root.title.call_args[0][0])
        self.window.root.title.reset_mock()
        self.window.session_ended()
        self.window.root.title.assert_not_called()
        self.window._refresh()
        self.assertIn("disconnected - waiting for reconnect",
                      self.window.root.title.call_args[0][0])

    def test_session_calls_presenter_session_ended(self):
        for serve_side_effect in (None, RuntimeError("bad client")):
            with self.subTest(serve_side_effect=serve_side_effect):
                presenter = Mock()
                conn = Mock()
                renderer = SimpleNamespace(frames=3)
                with patch.object(lan_triangle, "make_renderer",
                                  return_value=renderer), \
                     patch.object(lan_triangle, "serve",
                                  side_effect=serve_side_effect), \
                     patch("builtins.print"):
                    lan_triangle._session(conn, ("host", 1), "software",
                                          1, 1, None, presenter)
                presenter.attach.assert_called_once_with(renderer)
                presenter.session_ended.assert_called_once_with()
                conn.close.assert_called_once_with()

    def test_session_survives_presenter_session_ended_failure(self):
        presenter = Mock()
        presenter.session_ended.side_effect = RuntimeError("presenter gone")
        conn = Mock()
        with patch.object(lan_triangle, "make_renderer",
                          return_value=SimpleNamespace(frames=0)), \
             patch.object(lan_triangle, "serve"), \
             patch("builtins.print"):
            lan_triangle._session(conn, ("host", 1), "software",
                                  1, 1, None, presenter)
        conn.close.assert_called_once_with()

    def test_close_interrupts_second_session(self):
        listener = Mock()
        first, second = MagicMock(), MagicMock()
        listener.accept.side_effect = [(first, ("host", 1)), (second, ("host", 2))]
        waiting, stopped = Event(), Event()
        second.shutdown.side_effect = lambda how: stopped.set()
        threads = []

        def serve(link, renderer):
            threads.append(current_thread())
            renderer.on_present(renderer)
            if len(threads) == 2:
                waiting.set()
                stopped.wait(3)

        def mainloop():
            self.assertIs(current_thread(), main_thread())
            self.assertTrue(waiting.wait(2))
            self.window.root.protocol.call_args.args[1]()

        self.window.root.mainloop.side_effect = mainloop
        other = SimpleNamespace(frames=1, width=1, height=1, framebuffer=b"xyzX")
        with patch("m2rg.window_presenter.WindowPresenter", return_value=self.window), \
             patch.object(lan_triangle, "make_renderer", side_effect=[self.frame, other]), \
             patch.object(lan_triangle, "serve", serve), patch("builtins.print"):
            lan_triangle._run_window(listener, "software", 1, None, "tk")
        self.assertTrue(stopped.is_set())
        self.assertIs(threads[0], threads[1])
        self.assertIsNot(threads[0], main_thread())
        self.window.root.quit.assert_called_once()
        self.window.root.destroy.assert_called_once()
