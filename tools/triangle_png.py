#!/usr/bin/env python3
"""End-to-end triangle PoC: client commands -> transport -> renderer -> PNG.

Runs the real protocol path (HELLO, upload, setup batch, frame batch,
PRESENT ack) against the CPU SoftwareRenderer and writes a PNG.
This proves the command/render/image pipeline. It is NOT GPU execution;
the Mac/MoltenVK equivalent is tools/mac_triangle_vulkan.py (unverified
on hardware until run on the M2).

Usage: PYTHONPATH=src python3 tools/triangle_png.py [out.png] [--size N]
"""
from __future__ import annotations

import sys
from pathlib import Path
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from m2rg.client import Client
from m2rg.server import serve
from m2rg.software_renderer import SoftwareRenderer
from m2rg.transport import MemoryTransport


def main(argv):
    out = "triangle.png"
    size = 256
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg == "--size":
            size = int(args.pop(0))
        else:
            out = arg
    renderer = SoftwareRenderer(size, size)
    local, remote = MemoryTransport.pair()
    thread = Thread(target=serve, args=(remote, renderer), daemon=True)
    thread.start()
    client = Client(local)
    client.setup_triangle()
    client.draw_frames(1)
    client.close()
    thread.join(2)
    renderer.save_png(out)
    print(f"wrote {out}: {size}x{size}, frames={renderer.frames}, "
          f"non-clear pixels={renderer.non_clear_pixels()}, "
          f"center pixel={renderer.pixel(size // 2, size // 2)}, "
          f"corner pixel={renderer.pixel(0, 0)}")
    print("NOTE: CPU software rasterizer output, not GPU execution.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
