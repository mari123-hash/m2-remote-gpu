from __future__ import annotations

import copy
import ctypes
import importlib.util
import struct
import unittest
import zlib
from pathlib import Path
from threading import Thread

from m2rg import commands as c, dxvk_requirements as req, icd_caps
from m2rg.client import Client, FRAME, SETUP, VERTICES
from m2rg.protocol import CHUNK
from m2rg.server import serve
from m2rg.software_renderer import SoftwareRenderer
from m2rg.transport import MemoryTransport

ROOT = Path(__file__).resolve().parents[1]


def synthetic_profile_from_manifest(manifest):
    """Build a Vulkan-Profiles-style dump that measures exactly what the
    manifest declares (the M2 verdict in machine form)."""
    return {"capabilities": {"device": {
        "features": copy.deepcopy(manifest["declared"]["features"]),
        "extensions": {name: {} for name in manifest["declared"]["extensions"]},
        "properties": {"VkPhysicalDeviceProperties": {
            "deviceName": "Apple M2",
            "limits": {"maxPushConstantsSize": 4096}}},
    }}, "profiles": {"VP": {"api-version": "1.4.357"}}}


class IcdManifestTests(unittest.TestCase):
    def setUp(self):
        self.manifest = icd_caps.load_manifest()

    def test_manifest_is_consistent(self):
        self.assertEqual(icd_caps.validate_manifest(self.manifest), [])

    def test_exactly_five_missing_and_all_relaxed(self):
        missing = req.KNOWN_MISSING_FEATURES | req.KNOWN_MISSING_EXTENSIONS
        self.assertEqual(len(missing), 5)
        relaxed = {r["item"] for r in self.manifest["dxvk_fork_relaxations"]}
        self.assertEqual(relaxed, missing)
        for struct, field, _ in req.REQUIRED_FEATURES:
            value = icd_caps.declared_feature(self.manifest, struct, field)
            self.assertEqual(value, field not in req.KNOWN_MISSING_FEATURES,
                             field)

    def test_inflating_a_missing_feature_fails(self):
        bad = copy.deepcopy(self.manifest)
        bad["declared"]["features"]["VkPhysicalDeviceFeatures"][
            "geometryShader"] = True
        self.assertTrue(any("geometryShader" in e
                            for e in icd_caps.validate_manifest(bad)))

    def test_declaring_missing_extension_fails(self):
        bad = copy.deepcopy(self.manifest)
        bad["declared"]["extensions"].append("VK_EXT_depth_clip_enable")
        self.assertTrue(any("depth_clip" in e
                            for e in icd_caps.validate_manifest(bad)))

    def test_dropping_a_required_feature_fails(self):
        bad = copy.deepcopy(self.manifest)
        bad["declared"]["features"]["VkPhysicalDeviceVulkan12Features"][
            "descriptorIndexing"] = False
        self.assertTrue(any("descriptorIndexing" in e
                            for e in icd_caps.validate_manifest(bad)))

    def test_cross_check_against_measured_profile(self):
        data = synthetic_profile_from_manifest(self.manifest)
        errors, infos = icd_caps.check_against_vulkaninfo(self.manifest, data)
        self.assertEqual(errors, [])
        self.assertEqual(infos, [])

    def test_cross_check_catches_overdeclaration(self):
        data = synthetic_profile_from_manifest(self.manifest)
        data["capabilities"]["device"]["features"][
            "VkPhysicalDeviceFeatures"]["tessellationShader"] = False
        errors, _ = icd_caps.check_against_vulkaninfo(self.manifest, data)
        self.assertTrue(any("tessellationShader" in e for e in errors))

    def test_cross_check_allows_conservative_declaration(self):
        data = synthetic_profile_from_manifest(self.manifest)
        data["capabilities"]["device"]["features"][
            "VkPhysicalDeviceFeatures"]["logicOp"] = True
        errors, infos = icd_caps.check_against_vulkaninfo(self.manifest, data)
        self.assertEqual(errors, [])
        self.assertTrue(any("logicOp" in i for i in infos))


def decode_png(data):
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, width, height = 8, b"", None, None
    while pos < len(data):
        (length,) = struct.unpack_from("!I", data, pos)
        tag = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        (crc,) = struct.unpack_from("!I", data, pos + 8 + length)
        assert crc == zlib.crc32(tag + chunk) & 0xFFFFFFFF
        if tag == b"IHDR":
            width, height, depth, color = struct.unpack_from("!IIBB", chunk)
            assert (depth, color) == (8, 6)
        elif tag == b"IDAT":
            idat += chunk
        pos += 12 + length
    raw = zlib.decompress(idat)
    stride = width * 4 + 1
    assert len(raw) == stride * height
    pixels = b"".join(raw[y * stride + 1:(y + 1) * stride]
                      for y in range(height))
    return width, height, pixels


class SoftwareRendererTests(unittest.TestCase):
    def render_triangle(self, size=256):
        renderer = SoftwareRenderer(size, size)
        renderer.upload(CHUNK.pack(1, 0) + VERTICES)
        renderer.execute(SETUP)
        self.assertTrue(renderer.execute(FRAME))
        return renderer

    def test_triangle_pixels(self):
        r = self.render_triangle()
        # Triangle covers exactly 1/8 of the frame by construction.
        self.assertEqual(r.non_clear_pixels(), 256 * 256 // 8)
        self.assertEqual(r.pixel(0, 0), (0, 0, 0, 255))       # clear
        top = r.pixel(128, 70)                                  # near red
        self.assertGreater(top[0], 150)
        self.assertGreater(top[0], top[1])
        self.assertGreater(top[0], top[2])
        bottom_left = r.pixel(70, 185)                          # near green
        self.assertGreater(bottom_left[1], bottom_left[0])
        self.assertGreater(bottom_left[1], bottom_left[2])
        bottom_right = r.pixel(185, 185)                        # near blue
        self.assertGreater(bottom_right[2], bottom_right[0])
        self.assertGreater(bottom_right[2], bottom_right[1])

    def test_png_round_trip(self):
        r = self.render_triangle(64)
        width, height, pixels = decode_png(r.png_bytes())
        self.assertEqual((width, height), (64, 64))
        self.assertEqual(pixels, bytes(r.framebuffer))

    def test_full_protocol_path_to_png(self):
        renderer = SoftwareRenderer(128, 128)
        local, remote = MemoryTransport.pair()
        thread = Thread(target=serve, args=(remote, renderer), daemon=True)
        thread.start()
        client = Client(local)
        client.setup_triangle()
        client.draw_frames(2)
        client.close()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(renderer.frames, 2)
        self.assertEqual(renderer.non_clear_pixels(), 128 * 128 // 8)
        decode_png(renderer.png_bytes())

    def test_indexed_draw_and_viewport(self):
        renderer = SoftwareRenderer(128, 128)
        renderer.upload(CHUNK.pack(1, 0) + VERTICES)
        indices = struct.pack("<3H", 0, 1, 2)
        renderer.upload(CHUNK.pack(2, 0) + indices)
        renderer.execute(SETUP + [c.CreateBuffer(4, len(indices)),
                                  c.UploadBufferData(4, 2)])
        batch = [c.BeginRenderPass(0, 0, 0.25, 1), c.BindPipeline(3),
                 c.BindVertexBuffer(1), c.SetViewport(0, 0, 64, 64),
                 c.BindIndexBuffer(4, 2), c.DrawIndexed(3, 0, 0),
                 c.EndRenderPass(), c.Present()]
        self.assertTrue(renderer.execute(batch))
        self.assertEqual(renderer.pixel(120, 120), (0, 0, 64, 255))
        self.assertGreater(renderer.non_clear_pixels(), 0)
        # Drawn only inside the 64x64 viewport (plus clear elsewhere).
        self.assertEqual(renderer.non_clear_pixels(), 64 * 64 // 8)


class MacScriptLayoutTests(unittest.TestCase):
    """The Mac Vulkan script is unverified on hardware; at least lock its
    ctypes struct layouts to the known 64-bit Vulkan ABI sizes."""

    def test_struct_sizes_match_vulkan_abi(self):
        spec = importlib.util.spec_from_file_location(
            "mac_triangle_vulkan", ROOT / "tools" / "mac_triangle_vulkan.py")
        mac = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mac)
        expected = {
            "ApplicationInfo": 48, "InstanceCreateInfo": 64,
            "DeviceQueueCreateInfo": 40, "DeviceCreateInfo": 72,
            "BufferCreateInfo": 56, "ImageCreateInfo": 88,
            "ImageViewCreateInfo": 80, "ShaderModuleCreateInfo": 40,
            "PipelineShaderStageCreateInfo": 48,
            "PipelineVertexInputState": 48, "PipelineInputAssemblyState": 32,
            "PipelineViewportState": 48, "PipelineRasterizationState": 64,
            "PipelineMultisampleState": 48, "PipelineColorBlendState": 56,
            "PipelineLayoutCreateInfo": 48, "GraphicsPipelineCreateInfo": 144,
            "AttachmentDescription": 36, "SubpassDescription": 72,
            "SubpassDependency": 28, "RenderPassCreateInfo": 64,
            "FramebufferCreateInfo": 64, "CommandPoolCreateInfo": 24,
            "CommandBufferAllocateInfo": 32, "RenderPassBeginInfo": 64,
            "BufferImageCopy": 56, "SubmitInfo": 72,
            # 528, not 520: heaps array is 8-aligned at offset 272 in C;
            # ctypes without explicit pad gave 520 (driver overrun).
            "PhysicalDeviceMemoryProperties": 528, "MemoryRequirements": 24,
            "ExtensionProperties": 260, "QueueFamilyProperties": 24,
            "ColorBlendAttachment": 32, "Viewport": 24, "Rect2D": 16,
        }
        for name, size in expected.items():
            self.assertEqual(ctypes.sizeof(getattr(mac, name)), size, name)
        self.assertEqual(
            mac.PhysicalDeviceMemoryProperties.memoryHeaps.offset, 272)
        # Every Vulkan entry point used must have an explicit signature:
        # without argtypes ctypes truncates 64-bit handles passed as
        # Python ints to 32 bits (2026-12-19 M2 segfault).
        for name in ("vkCreateInstance", "vkEnumeratePhysicalDevices",
                     "vkGetPhysicalDeviceProperties", "vkCreateDevice",
                     "vkQueueSubmit", "vkWaitForFences"):
            self.assertIn(name, mac._SIGNATURES)


if __name__ == "__main__":
    unittest.main()
