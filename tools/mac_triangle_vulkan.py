#!/usr/bin/env python3
"""Mac triangle PoC: fixed triangle executed by real Vulkan
(MoltenVK -> Metal -> M2 GPU), offscreen render -> PNG readback.

STATUS: VERIFIED ON HARDWARE 2026-12-19 (Apple M2, non-black
pixels=8192, exact software-reference match). The ctypes wrapper now
lives in src/m2rg/vulkan_ctypes.py and is shared with the receiver
VulkanRenderer (Phase 2.5 LAN triangle: tools/lan_triangle.py).

Requirements on the Mac (all free, no security settings touched):
  brew install molten-vk vulkan-loader glslang
Usage:
  python3 tools/mac_triangle_vulkan.py --check        # probe only
  python3 tools/mac_triangle_vulkan.py [out.png] [--size N]
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from m2rg.png import encode_png
from m2rg.vulkan_ctypes import *  # noqa: F401,F403  (re-export for tests)
from m2rg.vulkan_ctypes import _SIGNATURES  # noqa: F401  (layout tests)
from m2rg.vulkan_ctypes import (VulkanError, find_glslang, find_vulkan_lib,
                                load_shaders, render_frame)

VERTICES = struct.pack("<6f", 0, .5, -.5, -.5, .5, -.5)  # client.py VERTICES


def run(size, out_path, vert_spv, frag_spv):
    spec = {"width": size, "height": size, "clear": (0.0, 0.0, 0.0, 1.0),
            "vertex_data": VERTICES, "stride": 8, "viewport": None,
            "draws": [{"kind": "draw", "vertex_count": 3,
                       "first_vertex": 0}]}
    try:
        pixels = render_frame(spec, vert_spv, frag_spv)
    except VulkanError as exc:
        print(str(exc))
        return 2
    with open(out_path, "wb") as f:
        f.write(encode_png(size, size, pixels))
    non_black = sum(1 for i in range(0, len(pixels), 4)
                    if pixels[i:i + 3] != b"\0\0\0")
    print(f"wrote {out_path}: {size}x{size}, non-black pixels="
          f"{non_black} (software renderer reference: {size * size // 8})")
    print("Compare with tools/triangle_png.py output: red top, "
          "green bottom-left, blue bottom-right.")
    return 0


def main(argv):
    out, size, check_only = "triangle-mac.png", 256, False
    vert_spv = frag_spv = None
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg == "--check":
            check_only = True
        elif arg == "--size":
            size = int(args.pop(0))
        elif arg == "--vert-spv":
            vert_spv = Path(args.pop(0)).read_bytes()
        elif arg == "--frag-spv":
            frag_spv = Path(args.pop(0)).read_bytes()
        else:
            out = arg
    lib, lib_path = find_vulkan_lib()
    glslang = find_glslang()
    print(f"libvulkan: {lib_path or 'NOT FOUND'}")
    print(f"glslangValidator: {glslang or 'NOT FOUND'}")
    if check_only:
        print("check only; no GPU work attempted.")
        return 0 if lib else 2
    try:
        vert_spv, frag_spv = load_shaders(vert_spv, frag_spv)
    except VulkanError as exc:
        print(str(exc))
        return 2
    return run(size, out, vert_spv, frag_spv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
