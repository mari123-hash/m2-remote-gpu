"""Loopback-only canvas preview for packed RGBA8 readback.

The page polls /frame (12-byte header + RGBA8, ETag/304) for pixels
and /status (JSON) for session state: connected / waiting /
disconnected, present fps vs display (published readback) fps,
resolution, last-frame age and renderer readback counters. Polling
never stops, so a restarted receiver or a new client session is
picked up without reloading the tab; a stale frame is dimmed and
labelled instead of looking like a live frozen game.

Session lifecycle: attach(renderer) starts a session (called per
connection by the receiver). session_ended() marks disconnect;
until the receiver wires that call, the page still distinguishes
"no frames for N s" from a live stream via last-frame age.
"""

import json
import platform
import struct
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .readback import FrameRate


_PAGE = b"""<!doctype html>
<meta charset="utf-8">
<title>M2 Remote GPU</title>
<style>
body { background: #121418; color: #eee; text-align: center; font: 16px monospace }
canvas { width: 90vw; height: 80vh; object-fit: contain; image-rendering: pixelated }
canvas.stale { opacity: 0.35 }
#state.stale { color: #f0a35e }
</style>
<p id="status">Waiting for a frame</p>
<p id="state">connecting to presenter...</p>
<canvas></canvas>
<script>
const canvas = document.querySelector('canvas');
const context = canvas.getContext('2d');
const statusEl = document.querySelector('#status');
const stateEl = document.querySelector('#state');
let etag = null;
let epoch = null;
async function poll() {
  try {
    const headers = etag ? {'If-None-Match': etag} : {};
    const response = await fetch('/frame', {cache: 'no-store', headers});
    if (response.status === 304) return;
    if (!response.ok) return;
    const data = await response.arrayBuffer();
    const header = new DataView(data);
    const count = header.getUint32(0, true);
    const width = header.getUint32(4, true);
    const height = header.getUint32(8, true);
    if (!width || !height) {
      etag = response.headers.get('ETag');
      return;
    }
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    const pixels = new Uint8ClampedArray(data, 12);
    context.putImageData(new ImageData(pixels, width, height), 0, 0);
    statusEl.textContent = `Frame ${count}  ${width}x${height}`;
    etag = response.headers.get('ETag');
  } catch (error) {
    // Retry after a dropped connection; /status reports the outage.
  } finally {
    setTimeout(poll, 16);
  }
}
async function pollStatus() {
  try {
    const response = await fetch('/status', {cache: 'no-store'});
    if (!response.ok) throw new Error(response.status);
    const s = await response.json();
    if (epoch !== null && s.epoch !== epoch) etag = null;  // new session
    epoch = s.epoch;
    const age = s.last_frame_age_s === null ? null : s.last_frame_age_s.toFixed(1);
    let text;
    if (s.state === 'connected') {
      text = `connected (session ${s.epoch})  present ${s.present_fps.toFixed(1)} fps`
        + `  display ${s.display_fps.toFixed(1)} fps  ${s.width}x${s.height}`;
    } else if (s.state === 'stalled') {
      text = `connected but no frames for ${age}s (paused, hung or disconnected)`;
    } else if (s.state === 'disconnected') {
      text = `disconnected (session ${s.epoch} ended, last frame ${age}s ago)`
        + ' - waiting for reconnect';
    } else {
      text = 'waiting for a client connection...';
    }
    if (s.readbacks !== null) {
      text += `  readbacks ${s.readbacks} (skipped ${s.skipped_readbacks})`;
    }
    stateEl.textContent = text;
    const stale = s.state === 'disconnected' || s.state === 'stalled';
    canvas.classList.toggle('stale', stale);
    stateEl.classList.toggle('stale', stale);
  } catch (error) {
    stateEl.textContent = 'presenter unreachable - retrying (receiver stopped?)';
    canvas.classList.add('stale');
    stateEl.classList.add('stale');
  } finally {
    setTimeout(pollStatus, 500);
  }
}
poll();
pollStatus();
</script>
"""

# A connected session with no present for this long is shown as
# stalled rather than live. Games pause and menus idle, so this is a
# label, not an error.
STALL_AFTER_S = 2.0


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Avoid logging every poll.

    def do_GET(self):
        etag = None
        if self.path == "/":
            content_type = "text/html; charset=utf-8"
            parts = (self.server.presenter._page,)
        elif self.path == "/frame":
            content_type = "application/octet-stream"
            header, pixels, etag = self.server.presenter._snapshot
            parts = (header, pixels)
        elif self.path == "/status":
            content_type = "application/json"
            parts = (json.dumps(self.server.presenter.status()).encode(),)
        else:
            self.send_error(404)
            return
        try:
            unchanged = etag is not None and self.headers.get("If-None-Match") == etag
            self.send_response(304 if unchanged else 200)
            if etag is not None:
                self.send_header("ETag", etag)
            if not unchanged:
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(sum(map(len, parts))))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if not unchanged:
                for part in parts:
                    self.wfile.write(part)
        except (BrokenPipeError, ConnectionResetError):
            pass  # Tab closed during a poll.


class BrowserPresenter:
    def __init__(self, port=47611, auto_open=True, *, resolution=None,
                 clock=time.monotonic):
        self._page = _PAGE
        if resolution is not None:
            width, height = resolution
            self._page = _PAGE.replace(b"Waiting for a frame",
                                       f"Waiting for a frame  {width}x{height}".encode())
        self._clock = clock
        self._epoch = 0
        self._connected = False
        self._renderer = None
        self._session_started = None
        self._last_present = None
        self._last_publish = None
        self._present_rate = FrameRate(clock=clock)
        self._display_rate = FrameRate(clock=clock)
        self._auto_open = auto_open
        self._snapshot = (struct.pack("<III", 0, 0, 0), b"", '"0:0:0x0"')
        self._server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
        self._server.presenter = self
        self.url = f"http://127.0.0.1:{self._server.server_port}/"

    @property
    def _latest(self):
        header, pixels, _ = self._snapshot
        return header + pixels

    @_latest.setter
    def _latest(self, data):
        self._publish(*struct.unpack_from("<III", data), data[12:])

    def attach(self, renderer):
        """Start a session for a newly connected client."""
        self._epoch += 1
        self._connected = True
        self._renderer = renderer
        self._session_started = self._clock()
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
        """Mark the client disconnected; keep the last frame visible.

        The receiver should call this when serve() returns. Without
        it, status() still reports 'stalled' once frames stop.
        """
        self._connected = False
        self._renderer = None

    # Alias matching attach() naming for callers that prefer pairs.
    detach = session_ended

    def on_present(self, renderer):
        # Count every present, including readback-throttled ones whose
        # pixels are stale: present fps is the game rate, display fps
        # (published snapshots) is what the tab actually shows.
        self._last_present = self._clock()
        self._present_rate.mark(self._last_present)
        if getattr(renderer, "framebuffer_frame", renderer.frames) < getattr(renderer, "executed_frames", renderer.frames):
            return
        self._publish(renderer.frames, renderer.width, renderer.height, renderer.framebuffer)

    def _publish(self, frames, width, height, framebuffer):
        # Slow readers retain the entire snapshot, including its matching ETag.
        header = struct.pack("<III", frames, width, height)
        etag = f'"{self._epoch}:{frames}:{width}x{height}"'
        self._snapshot = (header, bytes(framebuffer), etag)
        self._last_publish = self._clock()
        self._display_rate.mark(self._last_publish)

    def status(self):
        """JSON-able session state for /status and log collection."""
        now = self._clock()
        header, _, _ = self._snapshot
        frames, width, height = struct.unpack("<III", header)
        age = None if self._last_present is None else now - self._last_present
        if self._epoch == 0:
            state = "waiting"
        elif not self._connected:
            state = "disconnected"
        elif age is not None and age > STALL_AFTER_S:
            state = "stalled"
        else:
            state = "connected"
        renderer = self._renderer
        degraded = getattr(renderer, "degraded", None)
        return {
            "state": state,
            "epoch": self._epoch,
            "connected": self._connected,
            "frames": frames,
            "width": width,
            "height": height,
            "present_fps": round(self._present_rate.fps(now), 2),
            "display_fps": round(self._display_rate.fps(now), 2),
            "last_frame_age_s": None if age is None else round(age, 3),
            "session_age_s": (None if self._session_started is None
                              else round(now - self._session_started, 3)),
            "executed_frames": getattr(renderer, "executed_frames", None),
            "readbacks": getattr(renderer, "readbacks", None),
            "skipped_readbacks": getattr(renderer, "skipped_readbacks", None),
            "degraded": None if degraded is None else len(degraded),
        }

    def _open(self):
        try:
            webbrowser.open(self.url)
        except Exception:
            pass  # The printed URL also works on systems without a browser.

    def run(self, finished=lambda: False):
        """Serve until the receiver exits or Ctrl+C interrupts the caller."""
        with self._server as server:
            print(f"presenter=browser url={self.url} python={platform.python_version()} "
                  f"platform={platform.platform()}", flush=True)
            if self._auto_open:
                threading.Thread(target=self._open, daemon=True).start()
            server.timeout = 0.05
            while not finished():
                server.handle_request()
