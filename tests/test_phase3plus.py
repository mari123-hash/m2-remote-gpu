"""Phase 3+ tests without Tk, Vulkan or a network listener."""
from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import bench3d
import dxvk_gap_report
from m2rg.client import Client
from m2rg.icd_caps import load_manifest
from m2rg.server import serve
from m2rg.software_renderer import SoftwareRenderer
from m2rg.transport import MemoryTransport
from m2rg.window_presenter import rgba_to_ppm


class Phase3PlusTests(unittest.TestCase):
    def test_scene(self):
        for count in (1, 5):
            vertices, indices = bench3d.cube_scene(count)
            self.assertEqual(len(vertices), 24 * 16 * count)
            self.assertEqual(len(indices), 36 * 2 * count)
            used = {i for i, in struct.iter_unpack("<H", indices)}
            self.assertEqual(used, set(range(24 * count)))
        for invalid in (0, bench3d.MAX_CUBES + 1):
            with self.assertRaises(ValueError):
                bench3d.cube_scene(invalid)

    def test_software_frames(self):
        renderer = SoftwareRenderer(64, 64)
        images = []
        renderer.on_present = lambda r: images.append(bytes(r.framebuffer))
        local, remote = MemoryTransport.pair()
        worker = Thread(target=serve, args=(remote, renderer), daemon=True)
        worker.start()
        client = Client(local)
        try:
            report = bench3d.run(client, frames=3, cubes=4)
        finally:
            client.close()
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(renderer.last_draw.index_count, 144)
        self.assertEqual(len(set(images)), 3)
        colors = set(struct.iter_unpack("4B", images[0]))
        self.assertIn((255, 64, 64, 255), colors)
        self.assertIn((64, 64, 255, 255), colors)
        for field in ("min=", "p50=", "p95=", "max=", "fps=", "bytes/frame"):
            self.assertIn(field, report)

    def test_ppm(self):
        self.assertEqual(rgba_to_ppm(1, 2, bytes([0, 10, 255, 0, 4, 5, 6, 255])),
                         b"P6\n1 2\n255\n\x00\x0a\xff\x04\x05\x06")
        for args in ((0, 1, b""), (1, 1, b"abc"), (1, 1, b"abcde")):
            with self.assertRaises(ValueError):
                rgba_to_ppm(*args)

    def test_gaps(self):
        manifest = load_manifest()
        lines = dxvk_gap_report.gap_report(manifest).splitlines()
        self.assertEqual(len(lines[2:]), 5)
        self.assertEqual({row.split()[1] for row in lines[2:]}, {
            "geometryShader", "shaderCullDistance", "robustBufferAccess2",
            "nullDescriptor", "VK_EXT_depth_clip_enable"})
        manifest["declared"]["features"]["VkPhysicalDeviceFeatures"]["geometryShader"] = True
        with self.assertRaises(ValueError):
            dxvk_gap_report.gap_report(manifest)
