"""Renderer factory for the receiver server (Phase 2.5 switch)."""
from __future__ import annotations

from .mac_renderer import VulkanRenderer
from .server import NullRenderer
from .software_renderer import SoftwareRenderer

KINDS = ("null", "software", "vulkan")


def resolve_size(size, width=None, height=None):
    """Each explicit dimension overrides the square default."""
    width = size if width is None else width
    height = size if height is None else height
    if width <= 0 or height <= 0:
        raise ValueError("width and height must be positive")
    return width, height


def receiver_banner(kind, port, width, height, out_png=None, preview=None):
    resolution = "N/A (no framebuffer)" if kind == "null" else f"{width}x{height}"
    if kind == "null":
        out_png = None
    if preview is True:
        preview = "browser"
    lines = [
        "=" * 64,
        f"==== M2RG RECEIVER {resolution} ====",
        f"renderer={kind} port={port} out={out_png or 'off'} preview={preview or 'off'}",
        "Listening on 0.0.0.0 (Ctrl+C to stop)",
    ]
    if kind != "null" and (width, height) == (256, 256):
        lines.append("WARNING: 1280x1024にするなら Ctrl+C して --width 1280 --height 1024")
    lines.append("=" * 64)
    print("\n".join(lines), flush=True)


def log_session(addr, kind, width, height):
    resolution = "N/A (no framebuffer)" if kind == "null" else f"{width}x{height}"
    print(f"connection from {addr[0]}:{addr[1]} session resolution={resolution}", flush=True)


def make_renderer(kind="null", size=256, out_png=None, *, width=None, height=None,
                  readback_hz=60.0):
    """Build a fresh renderer. One per connection: resource handles
    are client-assigned, so state must not leak across sessions."""
    if kind == "null":
        return NullRenderer()
    width, height = resolve_size(size, width, height)
    if kind == "software":
        renderer = SoftwareRenderer(width, height, out_png=out_png)
    elif kind == "vulkan":
        renderer = VulkanRenderer(width, height, out_png=out_png, readback_hz=readback_hz)
    else:
        raise ValueError(f"unknown renderer {kind!r} (choose from {KINDS})")
    if out_png:
        def _save(r, path=out_png, already_saved=(kind == "vulkan")):
            if r.frames != 1:
                return
            if not already_saved:
                r.save_png(path)
            print(f"[m2rg] frame 1: wrote {path} ({width}x{height}), "
                  f"non-clear pixels={r.non_clear_pixels()} "
                  f"(expected {width * height // 8} for the triangle only, "
                  "depth/bench may differ)",
                  flush=True)
        renderer.on_present = _save
    return renderer
