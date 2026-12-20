#!/usr/bin/env python3
"""Phase 2.5 LAN triangle: Windows client -> LAN -> Mac receiver -> GPU.

Mac side (receiver, real Vulkan by default):
  python3 tools/lan_triangle.py serve [--renderer vulkan|software|null]
                                      [--port 47610] [--size 256] [--width W] [--height H]
                                      [--out lan-triangle.png] [--window | --window-tk]
Windows side (sender, standard library only):
  py tools\\lan_triangle.py client <Mac-IP> [--port 47610] [--frames 1]

The client uploads the triangle vertex buffer, sends setup + frame
batches, and waits for the Present ack, which the receiver sends only
after GPU completion (fence wait). The Mac writes the PNG and prints
non-clear pixels (8192 expected at 256x256).

STATUS: VERIFIED on hardware 2026-12-19 (Windows -> LAN -> Mac
VulkanRenderer). Triangle ack: frame 1 213.82 ms, frame 2 10.05 ms,
frames 3-10 1.14-1.26 ms. Mac frame timings total ~0.4 ms.
Phase 3 --phase3 (texture + client SPIR-V + rotating MVP) VERIFIED
on hardware 2026-12-19 after SPIR-V opcode fixes: ack frame 1
312.64 ms, frames 2-10 0.99-1.61 ms, Mac non-clear pixels=41936,
steady frame timings ~0.5 ms total.
Mac M2 system Tk stayed white on 2026-12-19 even after the put() fix,
despite ~1.1 ms acks and a correct PNG. --window now defaults to a local
browser preview, still unverified on hardware. Stop with Ctrl+C. Closing
the browser tab leaves the receiver running. --window-tk selects legacy
Tk and supports closing the window to stop after current GPU work.
M2RG_TK_SAFE=0 restores PPM with zoom. M2RG_TK_SAFE=1 forces put() at 1x
on any OS. --depth unverified.
No security settings are touched; if a firewall prompt appears,
allow only this Python process on the private network.
"""
from __future__ import annotations

import argparse
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from m2rg.client import Client
from m2rg.protocol import ProtocolError
from m2rg.renderers import KINDS, log_session, make_renderer, receiver_banner, resolve_size
from m2rg.server import serve
from m2rg.transport import TcpTransport

DEFAULT_PORT = 47610


def run_server(port, renderer_kind="vulkan", size=256,
               out_png="lan-triangle.png", window=False, *, width=None, height=None):
    width, height = resolve_size(size, width, height)
    with socket.create_server(("0.0.0.0", port)) as listener:
        receiver_banner(renderer_kind, listener.getsockname()[1], width, height, out_png, window)
        if window:
            _run_window(listener, renderer_kind, width, out_png, window, height=height)
            return
        while True:
            conn, addr = listener.accept()
            _session(conn, addr, renderer_kind, width, height, out_png)


def _session(conn, addr, renderer_kind, width, height, out_png, presenter=None):
    log_session(addr, renderer_kind, width, height)
    renderer = make_renderer(renderer_kind, width=width, height=height,
                             out_png=out_png)
    if presenter is not None:
        presenter.attach(renderer)
    try:
        serve(TcpTransport(conn), renderer)
        print(f"session ended: frames={renderer.frames}",
              flush=True)
    except Exception as exc:  # keep serving after a bad client
        print(f"session ended: {exc!r}", flush=True)
    finally:
        if presenter is not None:
            # Immediate disconnected state instead of waiting for the
            # presenter's stalled-frame timeout. Must not break the
            # accept loop if a presenter misbehaves.
            try:
                presenter.session_ended()
            except Exception as exc:
                print(f"presenter session_ended failed: {exc!r}", flush=True)
        conn.close()


def _run_window(listener, renderer_kind, width, out_png, choice="browser", *, height=None):
    if height is None:
        height = width
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    listener.settimeout(0.2)
    if choice == "tk":
        from m2rg.window_presenter import WindowPresenter
        presenter = WindowPresenter(zoom=2 if max(width, height) <= 256 else 1)
    else:
        from m2rg.browser_presenter import BrowserPresenter
        presenter = BrowserPresenter(resolution=(width, height))
    stopping = Event()
    active = None

    def receive():
        nonlocal active
        while not stopping.is_set():
            try:
                conn, addr = listener.accept()
            except socket.timeout:
                continue
            # Publish before checking stop so shutdown cannot miss a new client.
            active = conn
            try:
                with conn:
                    if not stopping.is_set():
                        _session(conn, addr, renderer_kind, width, height, out_png, presenter)
            finally:
                active = None

    with ThreadPoolExecutor(max_workers=1) as pool:
        worker = pool.submit(receive)
        try:
            presenter.run(worker.done)
        finally:
            stopping.set()
            conn = active
            if conn is not None:
                try:
                    conn.shutdown(socket.SHUT_RDWR)  # wake blocked recv/send
                except OSError:
                    pass  # session already closed
        worker.result()


def run_client(host, port, frames=1, phase3=False, depth=False):
    client = Client.connect(host, port)
    try:
        print(f"connected to {host}:{port}", flush=True)
        if depth:
            client.setup_depth()
            print("setup sent (depth: overlapping textured quads)",
                  flush=True)
        elif phase3:
            client.setup_phase3()
            print("setup sent (texture + SPIR-V + MVP pipeline)",
                  flush=True)
        else:
            client.setup_triangle()
            print("setup sent (vertex buffer + pipeline)", flush=True)
        times = []
        for i in range(frames):
            if depth:
                # Alternate draw order: depth, not order, must win.
                seconds = client.draw_depth_one(near_first=bool(i % 2))
            elif phase3:
                seconds = client.draw_phase3_one()
            else:
                seconds = client.draw_one()
            times.append(seconds)
            print(f"frame {client.frames} ack in {seconds * 1000:.2f} ms",
                  flush=True)
        client.close()
    finally:
        client.link.close()
    if times:
        print(f"done: {len(times)} frame(s), ack round-trip "
              f"min {min(times) * 1000:.2f} ms / "
              f"max {max(times) * 1000:.2f} ms")
    return times


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    p_serve = sub.add_parser("serve", help="run receiver (Mac side)")
    p_serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_serve.add_argument("--renderer", choices=KINDS, default="vulkan")
    p_serve.add_argument("--size", type=int, default=256,
                         help="default for both dimensions (256)")
    p_serve.add_argument("--width", type=int, help="override --size for width")
    p_serve.add_argument("--height", type=int, help="override --size for height")
    p_serve.add_argument("--out", default="lan-triangle.png")
    preview = p_serve.add_mutually_exclusive_group()
    preview.add_argument("--window", action="store_const", const="browser",
                         help="show local browser preview (Ctrl+C to stop)")
    preview.add_argument("--window-tk", dest="window", action="store_const",
                         const="tk", help="show legacy Tk preview")
    p_client = sub.add_parser("client", help="send triangle (Windows side)")
    p_client.add_argument("host", help="Mac IP address on the LAN")
    p_client.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_client.add_argument("--frames", type=int, default=1)
    p_client.add_argument("--phase3", action="store_true",
                          help="textured quad + SPIR-V + rotating MVP")
    p_client.add_argument("--depth", action="store_true",
                          help="depth test demo (order alternates)")
    args = parser.parse_args()
    if args.mode == "serve":
        if any(n is not None and n <= 0 for n in (args.size, args.width, args.height)):
            parser.error("--size, --width and --height must be positive")
        if args.window and args.renderer == "null":
            parser.error("--window and --window-tk require --renderer vulkan or software")
        try:
            run_server(args.port, args.renderer, args.size, args.out, args.window,
                       width=args.width, height=args.height)
        except KeyboardInterrupt:
            return
    else:
        try:
            run_client(args.host, args.port, args.frames, args.phase3,
                       args.depth)
        except (ProtocolError, EOFError, OSError) as exc:
            detail = " ".join(str(exc).splitlines()) or type(exc).__name__
            sys.exit(f"error: {detail}")


if __name__ == "__main__":
    main()
