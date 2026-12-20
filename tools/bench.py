"""In-process benchmark with one receiver thread."""
from __future__ import annotations

import argparse
import json
import math
import socket
import sys
from threading import Thread

from m2rg.client import Client
from m2rg.server import serve
from m2rg.transport import MemoryTransport, TcpTransport


def positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected positive integer")
    return number


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transport", choices=("tcp", "memory"), default="tcp")
    parser.add_argument("--samples", type=positive, default=200)
    parser.add_argument("--frames", type=positive, default=500)
    parser.add_argument("--mib", type=positive, default=8)
    parser.add_argument("--sizes", nargs="+", type=positive, default=[8, 1024, 65536])
    args = parser.parse_args()
    if args.transport == "memory":
        local, remote = MemoryTransport.pair()
    else:
        with socket.create_server(("127.0.0.1", 0)) as listener:
            local = TcpTransport(socket.create_connection(listener.getsockname()))
            remote = TcpTransport(listener.accept()[0])
    thread = Thread(target=serve, args=(remote,))
    thread.start()
    try:
        client = Client(local)
        latency = {}
        for size in args.sizes:
            if not 8 <= size <= client.caps.max_payload:
                parser.error(f"ping sizes must be 8..{client.caps.max_payload}")
            client.ping(size)
            times = sorted(client.ping(size) for _ in range(args.samples))
            latency[size] = {
                f"p{p}": round(times[math.ceil(p * len(times) / 100) - 1], 2)
                for p in (50, 95, 99)
            }
        bulk = client.upload(99, bytes(args.mib << 20))
        client.setup_triangle()
        rate = client.draw_frames(args.frames)
        client.close()
    finally:
        local.close()
        thread.join()
    for size, stats in latency.items():
        print(f"{size} B RTT (us) {stats}", file=sys.stderr)
    print(f"{args.transport}  {bulk:.2f} MiB/s  {rate:.2f} frames/s", file=sys.stderr)
    print(json.dumps(dict(vars(args), rtt_us=latency, upload_mib_s=round(bulk, 2),
                          frames_s=round(rate, 2))))


if __name__ == "__main__":
    main()
