"""Optional Tk readback preview. Run Tk on the main thread.

macOS defaults to put() at 1x pending hardware verification. M2RG_TK_SAFE=0
selects PPM with requested zoom. Set it to 1 for put() at 1x on any OS."""
from __future__ import annotations

import os
import sys
import time
from collections import deque

from .readback import FrameRate


def rgba_to_ppm(width: int, height: int, rgba: bytes) -> bytes:
    """P6 RGB, preserving row order and dropping alpha without blending."""
    if width <= 0 or height <= 0 or len(rgba) != width * height * 4:
        raise ValueError("expected positive dimensions and packed RGBA8")
    rgb = bytearray(width * height * 3)
    for channel in range(3):
        rgb[channel::3] = rgba[channel::4]
    return f"P6\n{width} {height}\n255\n".encode("ascii") + rgb


def _verify(image, width, height, pixels, scale=1):
    """Check corners and center, including the outer edge of zoomed blocks."""
    for x, y in ((0, 0), (width - 1, 0), (0, height - 1),
                 (width - 1, height - 1), (width // 2, height // 2)):
        offset = 4 * (y * width + x)
        expected = tuple(pixels[offset:offset + 3])
        actual = image.get(x * scale + scale - 1, y * scale + scale - 1)
        if isinstance(actual, str):  # Older Tkinter returns a Tcl list.
            actual = actual.split()
        if tuple(map(int, actual)) != expected:
            raise ValueError(f"RGB mismatch at ({x}, {y}): {actual} != {expected}")


class WindowPresenter:
    """Call on_present from serve's worker thread. Drop stale previews."""

    def __init__(self, zoom=1, tk=None, clock=time.monotonic):
        self._clock = clock
        self._connected = False
        self._title_dirty = False
        self._last_present = None
        self._present_rate = FrameRate(clock=clock)
        self._display_rate = FrameRate(clock=clock)
        if type(zoom) is not int or zoom < 1:
            raise ValueError("zoom must be a positive integer")
        if tk is None:
            import tkinter as tk

        # Aqua may paint white even when Tk's pixel storage reads back correctly.
        safe = os.environ.get("M2RG_TK_SAFE")
        self._use_put = safe == "1" or (safe != "0" and sys.platform == "darwin")
        self._zoom = 1 if self._use_put else zoom
        self._reported = False

        self._tk = tk
        self._pending = deque(maxlen=1)
        self.root = tk.Tk()
        self.root.configure(bg="black")
        self.root.title("M2 Remote GPU")
        self.label = tk.Label(self.root, bg="black")
        self.label.pack()

    def attach(self, renderer):
        """Keep the per-session PNG and verification callback intact.

        Called from the receiver thread: only flags are set here;
        Tk itself is touched solely from run()'s main thread.
        """
        self._connected = True
        self._title_dirty = True
        self._last_present = None
        self._present_rate.reset()
        self._display_rate.reset()
        try:
            renderer.wants_display = True
        except (AttributeError, TypeError):
            pass
        previous = getattr(renderer, "on_present", None)

        def present(frame):
            self.on_present(frame)
            if previous is not None:
                previous(frame)

        renderer.on_present = present

    def session_ended(self):
        """Mark disconnect; keep the last frame visible.

        Called from the receiver thread when serve() returns, so it
        must not touch Tk: _refresh() on the main thread applies the
        disconnected title on its next tick.
        """
        self._connected = False
        self._title_dirty = True

    detach = session_ended

    def on_present(self, renderer):
        self._last_present = self._clock()
        self._present_rate.mark(self._last_present)
        if getattr(renderer, "framebuffer_frame", renderer.frames) < getattr(renderer, "executed_frames", renderer.frames):
            return
        # Single producer. Snapshot mutable readback before the next draw.
        self._display_rate.mark()
        self._pending.append((renderer.frames, renderer.width, renderer.height,
                              bytes(renderer.framebuffer)))

    def _load(self, width, height, pixels):
        if not self._use_put:
            ppm = rgba_to_ppm(width, height, pixels)
            try:
                image = self._tk.PhotoImage(master=self.root, data=ppm, format="PPM")
                _verify(image, width, height, pixels)
                return image
            except Exception as exc:
                self._use_put = True
                self._reported = False
                print(f"Tk PPM failed: {exc}", file=sys.stderr)

        # Bypass the binary image decoder. Bound temporary Tcl data to one row.
        image = self._tk.PhotoImage(master=self.root, width=width, height=height)
        for y in range(height):
            start = y * width * 4
            row = " ".join("#" + pixels[i:i + 3].hex()
                           for i in range(start, start + width * 4, 4))
            image.put("{" + row + "}", to=(0, y))
        _verify(image, width, height, pixels)
        return image

    def _refresh(self):
        if not self._pending:
            if self._title_dirty:
                self._title_dirty = False
                self.root.title(
                    "M2 Remote GPU | connected - waiting for frame"
                    if self._connected else
                    "M2 Remote GPU | disconnected - waiting for reconnect")
            return
        self._title_dirty = False
        count, width, height, pixels = self._pending.popleft()
        source = self._load(width, height, pixels)
        image = source
        if self._zoom > 1:
            try:
                enlarged = source.zoom(self._zoom, self._zoom)
                _verify(enlarged, width, height, pixels, self._zoom)
                image = enlarged
            except Exception as exc:
                self._zoom = 1
                self._reported = False
                print(f"Tk zoom failed: {exc}", file=sys.stderr)

        self.label.configure(image=image)
        self._source, self._image = source, image
        state = "connected" if self._connected else "disconnected"
        self.root.title(
            f"M2 Remote GPU | frame {count} | {width}x{height} | {state} | "
            f"present {self._present_rate.fps():.1f} fps | "
            f"display {self._display_rate.fps():.1f} fps")
        if not self._reported:
            path = "put" if self._use_put else "PPM"
            print(f"TkVersion={self._tk.TkVersion} preview={path} zoom={self._zoom}x",
                  file=sys.stderr, flush=True)
            self._reported = True

    def run(self, finished=lambda: False):
        """Return on window close or worker exit, keeping Tk on this thread."""
        def tick():
            if finished():
                self.root.quit()
                return
            try:
                self._refresh()
            finally:
                self.root.after(16, tick)

        try:
            self.root.protocol("WM_DELETE_WINDOW", self.root.quit)
            self.root.after(0, tick)
            self.root.mainloop()
        finally:
            self.root.destroy()
