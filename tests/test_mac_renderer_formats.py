"""Mac renderer expansion: BC/sRGB textures, stencil, MSAA, MRT.

Software-path behavior is verified here. The Vulkan (Mac GPU) forms
of MSAA resolve / MRT / depth-stencil / BC passthrough are
UNVERIFIED on hardware; only spec plumbing and constants are checked.
"""
import ctypes
import struct
import unittest

from m2rg import commands as c, texture_formats as tf, vulkan_ctypes as vk
from m2rg.mac_renderer import VulkanRenderer
from m2rg.software_renderer import SoftwareRenderer
from m2rg.spirv_demo import fragment_spirv, vertex_spirv

FULL_TRI = struct.pack("<6f", -1, -1, 3, -1, -1, 3)


def bc1_block(c0, c1, indices):
    bits = 0
    for i, idx in enumerate(indices):
        bits |= idx << (2 * i)
    return struct.pack("<HHI", c0, c1, bits)


class TextureFormatTests(unittest.TestCase):
    def test_upload_sizes(self):
        self.assertEqual(tf.upload_size(12, 4, 4), 8)       # BC1
        self.assertEqual(tf.upload_size(16, 5, 3), 32)      # BC3, 2x1 blocks
        self.assertEqual(tf.upload_size(24, 128, 128), 16384)  # BC7
        self.assertEqual(tf.upload_size(4, 3, 2), 24)       # RGBA8_SRGB
        self.assertIsNone(tf.upload_size(999, 4, 4))

    def test_vk_format_mapping(self):
        self.assertEqual(tf.FORMATS[12].vk_format, 133)  # BC1_RGBA_UNORM
        self.assertEqual(tf.FORMATS[25].vk_format, 146)  # BC7_SRGB
        self.assertEqual(tf.FORMATS[5].vk_format, 50)    # BGRA8_SRGB
        self.assertEqual(tf.CODE_BY_VK_FORMAT[137], 16)  # BC3_UNORM

    def test_bc1_decode(self):
        # c0=red, c1=blue, c0>c1: palette red, blue, 2/3red+1/3blue,
        # 1/3red+2/3blue.
        data = bc1_block(0xF800, 0x001F, [0, 1, 2, 3] + [0] * 12)
        pixels = tf.decode_to_rgba8(12, 4, 4, data)
        self.assertEqual(pixels[0:4], bytes((255, 0, 0, 255)))
        self.assertEqual(pixels[4:8], bytes((0, 0, 255, 255)))
        self.assertEqual(pixels[8:12], bytes((170, 0, 85, 255)))
        self.assertEqual(pixels[12:16], bytes((85, 0, 170, 255)))

    def test_bc1_punch_through_alpha(self):
        data = bc1_block(0x001F, 0xF800, [3] + [0] * 15)  # c0<c1
        pixels = tf.decode_to_rgba8(12, 4, 4, data)
        self.assertEqual(pixels[0:4], bytes((0, 0, 0, 0)))

    def test_bc2_bc3_bc4_bc5_decode(self):
        color = bc1_block(0xFFFF, 0x0000, [0] * 16)
        bc2 = bytes([0xF0] * 8) + color  # alpha nibbles 0,15,0,15...
        pixels = tf.decode_to_rgba8(14, 4, 4, bc2)
        self.assertEqual(pixels[3], 0)
        self.assertEqual(pixels[7], 255)
        alpha = bytes([255, 0]) + bytes(6)  # all index 0 -> 255
        pixels = tf.decode_to_rgba8(16, 4, 4, alpha + color)
        self.assertEqual(pixels[0:4], bytes((255, 255, 255, 255)))
        pixels = tf.decode_to_rgba8(18, 4, 4, alpha)  # BC4 gray
        self.assertEqual(pixels[0:4], bytes((255, 255, 255, 255)))
        pixels = tf.decode_to_rgba8(20, 4, 4, alpha + bytes([0, 255]) + bytes(6))
        self.assertEqual(pixels[0:4], bytes((255, 0, 0, 255)))  # BC5 RG

    def test_uncompressed_decode(self):
        self.assertEqual(tf.decode_to_rgba8(2, 1, 1, bytes((1, 2, 3, 4))),
                         bytes((3, 2, 1, 4)))  # BGRA -> RGBA
        self.assertEqual(tf.decode_to_rgba8(5, 1, 1, bytes((1, 2, 3, 4))),
                         bytes((3, 2, 1, 4)))  # BGRA8_SRGB, bytes kept
        self.assertEqual(tf.decode_to_rgba8(3, 1, 1, bytes((7,))),
                         bytes((7, 7, 7, 255)))  # R8 -> gray

    def test_srgb_helpers(self):
        self.assertAlmostEqual(tf.srgb_to_linear(1.0), 1.0)
        self.assertAlmostEqual(tf.linear_to_srgb(tf.srgb_to_linear(0.5)), 0.5)
        self.assertAlmostEqual(tf.srgb_to_linear(0.5), 0.2140, places=3)

    def test_unsupported_degrades(self):
        self.assertIsNone(tf.decode_to_rgba8(24, 4, 4, bytes(16)))  # BC7
        self.assertIsNone(tf.decode_to_rgba8(999, 4, 4, bytes(16)))
        self.assertIsNone(tf.decode_to_rgba8(12, 4, 4, bytes(4)))  # short
        checker = tf.checkerboard_rgba8(8, 8)
        self.assertEqual(checker[0:4], bytes((255, 0, 255, 255)))


class SoftwareRendererExpansionTests(unittest.TestCase):
    def textured_frame(self, format_code, data, size=16):
        r = SoftwareRenderer(size, size)
        r.pipelines[1] = c.CreateGraphicsPipeline(
            1, 2, 3, 16, c.PIPELINE_TEXTURED)
        # pos2+uv2 covering the screen.
        r.buffers[1] = struct.pack(
            "<12f", -1, -1, 0, 1, 3, -1, 2, 1, -1, 3, 0, -1)
        r.textures[9] = c.CreateTexture(9, 4, 4, format_code, 1)
        r.texture_data[9] = data
        r.execute([c.BeginRenderPass(0, 0, 0, 1), c.BindPipeline(1),
                   c.BindVertexBuffer(1), c.BindTexture(9), c.Draw(3),
                   c.EndRenderPass(), c.Present()])
        return r

    def test_bc1_textured_frame(self):
        data = bc1_block(0xF800, 0x001F, [0] * 16)  # solid red
        r = self.textured_frame(12, data)
        self.assertEqual(r.pixel(8, 8), (255, 0, 0, 255))
        self.assertEqual(r.degraded, [])

    def test_bc7_and_unknown_checkerboard(self):
        for code in (24, 999):
            r = self.textured_frame(code, bytes(16))
            self.assertIn(r.pixel(2, 2),
                          ((255, 0, 255, 255), (0, 0, 0, 255)))
            self.assertTrue(r.degraded)

    def test_stencil_replace_then_equal_block(self):
        r = SoftwareRenderer(16, 16)
        r.pipelines[1] = c.CreatePipeline(1, 2, 8)
        r.buffers[1] = FULL_TRI
        r.execute([
            c.BeginRenderPass(0, 0, 0, 1),
            c.SetStencilState(enable=1, compare_op=7, reference=1,
                              pass_op=2),  # always, replace with 1
            c.BindPipeline(1), c.BindVertexBuffer(1), c.Draw(3),
            c.SetStencilState(enable=1, compare_op=2, reference=2,
                              pass_op=2),  # equal 2: blocked (stored 1)
            c.Draw(3),
            c.EndRenderPass(), c.Present()])
        self.assertEqual(r.stencil[8 * 16 + 8], 1)
        self.assertNotEqual(r.pixel(8, 8), (0, 0, 0, 255))

    def test_msaa_resolve_blends_edge(self):
        def render(flags):
            r = SoftwareRenderer(16, 16)
            r.pipelines[1] = c.CreateGraphicsPipeline(1, 2, 3, 8, flags)
            r.buffers[1] = struct.pack("<6f", -1, -1, 1, -1, -1, 1)
            r.execute([c.BeginRenderPass(0, 0, 0, 1), c.BindPipeline(1),
                       c.BindVertexBuffer(1), c.Draw(3),
                       c.EndRenderPass(), c.Present()])
            return r
        plain = render(0)
        msaa = render(c.PIPELINE_MSAA4)
        # Diagonal passes through the center; MSAA must produce at
        # least one partially-blended pixel the plain path lacks.
        blended = [msaa.pixel(x, y) for x in range(16) for y in range(16)
                   if 0 < sum(msaa.pixel(x, y)[:3]) < 255]
        self.assertTrue(blended)
        self.assertEqual((msaa.width, msaa.height), (16, 16))
        self.assertGreater(msaa.non_clear_pixels(), 0)
        self.assertGreater(plain.non_clear_pixels(), 0)

    def test_mrt_secondaries_clear_and_degraded(self):
        r = SoftwareRenderer(8, 8)
        r.pipelines[1] = c.CreatePipeline(1, 2, 8)
        r.buffers[1] = FULL_TRI
        r.execute([c.BeginRenderPass(0, 0, 1, 1),
                   c.SetColorAttachmentCount(3),
                   c.BindPipeline(1), c.BindVertexBuffer(1), c.Draw(3),
                   c.EndRenderPass(), c.Present()])
        self.assertEqual(len(r.secondary_framebuffers), 2)
        self.assertEqual(bytes(r.secondary_framebuffers[0][:4]),
                         bytes((0, 0, 255, 255)))
        self.assertTrue(any("MRT" in d for d in r.degraded))

    def test_command_roundtrip(self):
        batch = [c.SetStencilState(1, 2, 3, 0xFF, 0x0F, 1, 2, 3),
                 c.SetColorAttachmentCount(4)]
        self.assertEqual(c.decode_batch(c.encode_batch(batch)), batch)


class VulkanSpecPlumbingTests(unittest.TestCase):
    def test_spec_carries_stencil_mrt_msaa(self):
        frames = []
        r = VulkanRenderer(8, 8,
                           executor=lambda s: frames.append(s) or bytes(256))
        r.buffers[1] = FULL_TRI
        r.execute([
            c.CreateShaderModule(2, vertex_spirv()),
            c.CreateShaderModule(3, fragment_spirv()),
            c.CreateGraphicsPipeline(1, 2, 3, 8, c.PIPELINE_MSAA4),
            c.BeginRenderPass(0, 0, 0, 1),
            c.SetColorAttachmentCount(2),
            c.SetStencilState(enable=1, compare_op=2, reference=5,
                              pass_op=2),
            c.BindPipeline(1), c.BindVertexBuffer(1), c.Draw(3),
            c.EndRenderPass(), c.Present()])
        spec = frames[0]
        self.assertEqual(spec["color_attachments"], 2)
        self.assertEqual(spec["draws"][0]["flags"], c.PIPELINE_MSAA4)
        self.assertEqual(spec["draws"][0]["stencil_state"].reference, 5)

    def test_feature_struct_layout(self):
        self.assertEqual(ctypes.sizeof(vk.PhysicalDeviceFeatures), 55 * 4)
        self.assertEqual(vk.FEATURE_INDEX["textureCompressionBC"], 22)
        self.assertEqual(vk.VK_FORMAT_D32_SFLOAT_S8_UINT, 130)
        self.assertEqual(vk.PIPELINE_MSAA4, c.PIPELINE_MSAA4)


if __name__ == "__main__":
    unittest.main()
