#!/usr/bin/env python3
"""LAN benchmark over the real protocol (iperf3 alternative / complement).

Mac side (receiver):   python3 tools/net_bench.py serve [--port 47610]
Windows side (sender): python3 tools/net_bench.py client <Mac-IP> [--port 47610]

Measures ping RTT (8B/1KiB/64KiB), bulk upload throughput, and
triangle-frame command rate through the actual framing/negotiation
path. This is NOT raw link speed: Python + protocol overhead included.
Compare with iperf3 for the raw GbE ceiling (~900 Mbit/s expected).

STATUS: loopback-tested on Linux VM only. Real LAN unverified.
No security settings are touched; if a firewall prompt appears,
allow only this Python process on the private network.
"""
from __future__ import annotations

import argparse
import json
import math
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from m2rg.client import Client
from m2rg.renderers import KINDS, log_session, make_renderer, receiver_banner, resolve_size
from m2rg.server import serve
from m2rg.transport import TcpTransport

DEFAULT_PORT = 47610


def run_server(port: int, renderer_kind: str = "null", *, width=None, height=None) -> None:
    width, height = resolve_size(256, width, height)
    with socket.create_server(("0.0.0.0", port)) as listener:
        receiver_banner(renderer_kind, listener.getsockname()[1], width, height)
        while True:
            conn, addr = listener.accept()
            log_session(addr, renderer_kind, width, height)
            try:
                serve(TcpTransport(conn), make_renderer(renderer_kind, width=width, height=height))
            except Exception as exc:  # keep serving after a bad client
                print(f"session ended: {exc!r}", flush=True)
            finally:
                conn.close()


def run_client(host: str, port: int, samples: int, mib: int, frames: int) -> dict:
    client = Client.connect(host, port)
    try:
        latency = {}
        for size in (8, 1024, 65536):
            if size > client.caps.max_payload:
                continue
            client.ping(size)
            times = sorted(client.ping(size) for _ in range(samples))
            latency[size] = {
                f"p{p}": round(times[math.ceil(p * len(times) / 100) - 1], 2)
                for p in (50, 95, 99)
            }
        bulk = client.upload(99, bytes(mib << 20))
        client.setup_triangle()
        rate = client.draw_frames(frames)
        client.close()
    finally:
        client.link.close()
    return {
        "host": host, "port": port, "samples": samples, "mib": mib,
        "frames": frames, "rtt_us": latency,
        "upload_mib_s": round(bulk, 2),
        "upload_mbit_s": round(bulk * 8.388608, 1),
        "frames_s": round(rate, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    p_serve = sub.add_parser("serve", help="run receiver (Mac side)")
    p_serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_serve.add_argument("--renderer", choices=KINDS, default="null",
                         help="receiver renderer (default null: bench)")
    p_serve.add_argument("--width", type=int)
    p_serve.add_argument("--height", type=int)
    p_client = sub.add_parser("client", help="run benchmark (Windows side)")
    p_client.add_argument("host", help="Mac IP address on the LAN")
    p_client.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_client.add_argument("--samples", type=int, default=200)
    p_client.add_argument("--mib", type=int, default=64)
    p_client.add_argument("--frames", type=int, default=1000)
    args = parser.parse_args()
    if args.mode == "serve":
        if any(n is not None and n <= 0 for n in (args.width, args.height)):
            parser.error("--width and --height must be positive")
        run_server(args.port, args.renderer, width=args.width, height=args.height)
    else:
        result = run_client(args.host, args.port, args.samples,
                            args.mib, args.frames)
        for size, stats in result["rtt_us"].items():
            print(f"{size} B RTT (us) {stats}", file=sys.stderr)
        print(f"upload {result['upload_mib_s']} MiB/s "
              f"({result['upload_mbit_s']} Mbit/s), "
              f"triangle {result['frames_s']} frames/s", file=sys.stderr)
        print(json.dumps(result))


if __name__ == "__main__":
    main()
