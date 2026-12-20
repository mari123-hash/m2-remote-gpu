"""Null-descriptor substitution + DX12 command-path additions.

Software/translate level only: MoltenVK's real null-write behavior
and Windows/VKD3D hardware behavior remain UNVERIFIED (see
docs/dx12-command-path-audit.md).
"""
from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from m2rg import commands as c, vk_commands as v
from m2rg.mac_renderer import VulkanRenderer
from m2rg.server import NullRenderer
from m2rg.software_renderer import SoftwareRenderer

H = 2**60 + 3
SET = 99
# Full-screen triangle, pos2+uv2 (stride 16).
VERTS = struct.pack("<12f", -1, -1, 0, 1, 3, -1, 2, 1, -1, 3, 0, -1)
IDENTITY = struct.pack("<16f", 1, 0, 0, 0, 0, 1, 0, 0,
                       0, 0, 1, 0, 0, 0, 0, 1)


def textured_renderer(flags=c.PIPELINE_TEXTURED, size=16):
    r = SoftwareRenderer(size, size)
    r.pipelines[1] = c.CreateGraphicsPipeline(1, 2, 3, 16, flags)
    r.buffers[1] = VERTS
    return r


def frame(records, sets=None):
    return v.translate(
        [v.BeginRenderPass(0, 0, 0, 1, 0, 0, 16, 16)] + records
        + [v.EndRenderPass()], sets)


class NullDescriptorTranslateTests(unittest.TestCase):
    def test_null_entries_bind_dummies(self):
        # resource 0 (old sender) and dummy handles (ICD-substituted)
        # both bind the dummies; dynamic offset is clamped away.
        for resource in (0, None):
            entries = (
                c.DescriptorBinding(
                    0, 8, 0,
                    resource if resource is not None
                    else c.NULL_BUFFER_HANDLE, 512, 64),
                c.DescriptorBinding(
                    1, 1, 0,
                    resource if resource is not None
                    else c.NULL_TEXTURE_HANDLE, 0, 0, 13),
            )
            batches = frame(
                [v.BindDescriptorSets(0, H, 0, (SET,), (4096,)),
                 v.Draw(3, 1, 0, 0)], {SET: entries})
            self.assertIn(c.BindUniformBufferRange(
                c.NULL_BUFFER_HANDLE, 0, c.NULL_BUFFER_SIZE), batches[0])
            self.assertIn(c.BindTexture(c.NULL_TEXTURE_HANDLE), batches[0])

    def test_null_texture_draws_magenta(self):
        r = textured_renderer()
        entries = (c.DescriptorBinding(1, 1, 0, 0),)
        r.execute([c.DefineDescriptorSet(SET, entries)])
        batches = frame(
            [v.BindPipeline(1, 0), v.BindVertexBuffers(0, (1,), (0,)),
             v.BindDescriptorSets(0, H, 0, (SET,), ()),
             v.Draw(3, 1, 0, 0)], r.descriptor_sets)
        r.execute(batches[0])
        self.assertEqual(r.pixel(8, 8), (255, 0, 255, 255))
        self.assertGreater(r.non_clear_pixels(), 200)

    def test_unbound_texture_and_uniform_degrade(self):
        # No BindDescriptorSets at all: textured+uniform pipeline
        # degrades (magenta, zero MVP collapses) instead of raising.
        r = textured_renderer(c.PIPELINE_TEXTURED | c.PIPELINE_UNIFORM_MVP)
        batches = frame(
            [v.BindPipeline(1, 0), v.BindVertexBuffers(0, (1,), (0,)),
             v.Draw(3, 1, 0, 0)])
        r.execute(batches[0])  # must not raise
        self.assertTrue(any("magenta" in d for d in r.degraded))
        self.assertTrue(any("zero substitution" in d for d in r.degraded))

    def test_unbound_texture_only_draws_magenta(self):
        r = textured_renderer()
        r.execute([c.BeginRenderPass(0, 0, 0, 1), c.BindPipeline(1),
                   c.BindVertexBuffer(1), c.Draw(3),
                   c.EndRenderPass(), c.Present()])
        self.assertEqual(r.pixel(8, 8), (255, 0, 255, 255))
        self.assertTrue(any("magenta" in d for d in r.degraded))

    def test_null_uniform_zero_mvp_no_crash(self):
        r = textured_renderer(c.PIPELINE_TEXTURED | c.PIPELINE_UNIFORM_MVP)
        r.textures[9] = c.CreateTexture(9, 1, 1, 1, 1)
        r.texture_data[9] = bytes((0, 255, 0, 255))
        entries = (c.DescriptorBinding(0, 6, 0, c.NULL_BUFFER_HANDLE,
                                       0, c.NULL_BUFFER_SIZE),
                   c.DescriptorBinding(1, 1, 0, 9))
        r.execute([c.DefineDescriptorSet(SET, entries)])
        batches = frame(
            [v.BindPipeline(1, 0), v.BindVertexBuffers(0, (1,), (0,)),
             v.BindDescriptorSets(0, H, 0, (SET,), ()),
             v.Draw(3, 1, 0, 0)], r.descriptor_sets)
        r.execute(batches[0])
        # Zero matrix: every vertex collapses, nothing rasterizes.
        self.assertEqual(r.non_clear_pixels(), 0)

    def test_dummy_redefinition_idempotent(self):
        # ICD transfers the dummies once per connection; the receiver
        # auto-provisions them too. Both orders must validate.
        r = NullRenderer()
        r.execute([c.CreateTexture(c.NULL_TEXTURE_HANDLE, 1, 1, 1, 1),
                   c.CreateBuffer(c.NULL_BUFFER_HANDLE,
                                  c.NULL_BUFFER_SIZE)])
        r.execute([c.DefineDescriptorSet(SET, (
            c.DescriptorBinding(0, 6, 0, c.NULL_BUFFER_HANDLE, 9999, 64),
            c.DescriptorBinding(1, 1, 0, c.NULL_TEXTURE_HANDLE)))])
        self.assertEqual(
            r.texture_data[c.NULL_TEXTURE_HANDLE], c.NULL_TEXTURE_RGBA)
        self.assertEqual(r.buffers[c.NULL_BUFFER_HANDLE],
                         bytes(c.NULL_BUFFER_SIZE))


class TransferTests(unittest.TestCase):
    def renderer(self):
        r = NullRenderer()
        r.buffers[10] = bytes(range(64))
        r.buffers[11] = bytes(64)
        r.textures[20] = c.CreateTexture(20, 2, 2, 1, 1)
        r.texture_data[20] = bytes((255, 0, 0, 255)) * 4
        r.textures[21] = c.CreateTexture(21, 2, 2, 1, 1)
        r.texture_data[21] = bytes(16)
        return r

    def run_records(self, r, records):
        for batch in v.translate(records, r.descriptor_sets):
            r.execute(batch)

    def test_copy_buffer_fill_update(self):
        r = self.renderer()
        self.run_records(r, [
            v.CopyBuffer(10, 11, ((4, 8, 16),)),
            v.FillBuffer(11, 32, 8, 0xAABBCCDD),
            v.UpdateBuffer(11, 0, b"xyz"),
            v.PipelineBarrier(1, 2, 0, 1, 0, 0),  # UAV barrier: no-op
            v.PipelineBarrier2(0, 0, 1, 1),
        ])
        self.assertEqual(r.buffers[11][:3], b"xyz")
        self.assertEqual(r.buffers[11][8:24], bytes(range(4, 20)))
        self.assertEqual(r.buffers[11][32:36],
                         (0xAABBCCDD).to_bytes(4, "little"))
        self.assertEqual(r.degraded, [])

    def test_copy_buffer2_regions(self):
        r = self.renderer()
        region = struct.pack("<IIQ", 0, 0, 0) + struct.pack(
            "<QQQ", 0, 16, 8)  # VkBufferCopy2, 40 bytes
        self.assertEqual(len(region), 40)
        self.run_records(r, [v.CopyBuffer2(10, 11, (region,))])
        self.assertEqual(r.buffers[11][16:24], bytes(range(8)))

    def test_clear_and_copy_image(self):
        r = self.renderer()
        self.run_records(r, [
            v.ClearColorImage(21, 7, 0, 1, 0, 1, ((1, 0, 1, 0, 1),)),
            v.CopyImage(20, 7, 21, 7,
                        (struct.pack("<4I3i4I3i3I", 1, 0, 0, 1, 0, 0, 0,
                                     1, 0, 0, 1, 0, 0, 0, 2, 2, 1),)),
            v.CopyImageToBuffer(21, 7, 11,
                                (struct.pack("<QII4I3i3I", 8, 0, 0,
                                             1, 0, 0, 1, 0, 0, 0,
                                             2, 2, 1),)),
        ])
        self.assertEqual(r.texture_data[21], bytes((255, 0, 0, 255)) * 4)
        self.assertEqual(r.buffers[11][8:24], bytes((255, 0, 0, 255)) * 4)
        self.assertEqual(r.degraded, [])

    def test_transfer_before_pass_ordering(self):
        # CopyResource into the vertex buffer, then draw from it in
        # the same submit: batches preserve order.
        r = textured_renderer()
        r.buffers[2] = VERTS
        r.buffers[1] = bytes(len(VERTS))
        r.textures[9] = c.CreateTexture(9, 1, 1, 1, 1)
        r.texture_data[9] = bytes((0, 255, 0, 255))
        batches = v.translate([
            v.CopyBuffer(2, 1, ((0, 0, len(VERTS)),)),
            v.BeginRenderPass(0, 0, 0, 1, 0, 0, 16, 16),
            v.BindPipeline(1, 0), v.BindVertexBuffers(0, (1,), (0,)),
            v.Draw(3, 1, 0, 0), v.EndRenderPass()])
        self.assertIsInstance(batches[0][0], c.CopyBufferData)
        for batch in batches:
            r.execute(batch)
        self.assertEqual(r.pixel(8, 8), (255, 0, 255, 255))  # unbound tex

    def test_missing_transfer_resource_degrades(self):
        r = self.renderer()
        self.run_records(r, [
            v.CopyBuffer(999, 11, ((0, 0, 8),)),
            v.ClearColorImage(999, 7, 1, 0, 0, 1, ((1, 0, 1, 0, 1),)),
            v.FillBuffer(999, 0, 8, 1),
        ])
        self.assertEqual(len(r.degraded), 3)

    def test_partial_copy_image_skipped(self):
        batches = v.translate([
            v.CopyImage(20, 7, 21, 7,
                        (struct.pack("<4I3i4I3i3I", 1, 0, 0, 1, 1, 0, 0,
                                     1, 0, 0, 1, 0, 0, 0, 1, 1, 1),))])
        self.assertEqual(batches, [])

    def test_command_codec_roundtrip(self):
        batch = [c.CopyBufferData(1, 2, ((0, 4, 8), (16, 20, 4))),
                 c.FillBufferData(2, 0, c.WHOLE_RANGE, 7),
                 c.WriteBufferData(2, 4, b"data"),
                 c.ClearTextureData(3, 1, 0, 0, 1),
                 c.CopyTextureData(3, 4, 2, 2),
                 c.CopyTextureToBufferData(3, 2, 8, 2, 2),
                 c.SetPushConstants(b"\x01\x02\x03\x04")]
        self.assertEqual(c.decode_batch(c.encode_batch(batch)), batch)


class PushConstantsTests(unittest.TestCase):
    def test_accumulates_and_reaches_mac_spec(self):
        specs = []
        r = VulkanRenderer(16, 16, executor=lambda spec, readback=True:
                           specs.append(spec) or bytes(16 * 16 * 4))
        r.pipelines[1] = c.CreateGraphicsPipeline(1, 2, 3, 16, 0)
        r.shaders[2] = r.shaders[3] = b"\x03\x02\x23\x07" + bytes(16)
        r.buffers[1] = VERTS
        batches = v.translate([
            v.PushConstants(H, 0x11, 0, b"\x01\x02\x03\x04"),
            v.BeginRenderPass(0, 0, 0, 1, 0, 0, 16, 16),
            v.BindPipeline(1, 0), v.BindVertexBuffers(0, (1,), (0,)),
            v.PushConstants(H, 0x11, 8, b"\x05\x06\x07\x08"),
            v.Draw(3, 1, 0, 0), v.EndRenderPass()])
        for batch in batches:
            r.execute(batch)
        self.assertEqual(specs[0]["draws"][0]["push_constants"],
                         b"\x01\x02\x03\x04\x00\x00\x00\x00"
                         b"\x05\x06\x07\x08")
        self.assertEqual(r.push_constants,
                         specs[0]["draws"][0]["push_constants"])

    def test_oversize_truncated(self):
        batches = frame([v.PushConstants(H, 0x11, 250, bytes(64)),
                         v.Draw(3, 1, 0, 0)])
        push = [cmd for cmd in batches[0]
                if isinstance(cmd, c.SetPushConstants)]
        self.assertEqual(len(push[-1].data), c.PUSH_CONSTANTS_SIZE)


class IndirectAndInstancingTests(unittest.TestCase):
    def test_draw_indirect_and_count_expand(self):
        r = textured_renderer()
        # VkDrawIndirectCommand: vertexCount, instanceCount,
        # firstVertex, firstInstance.
        r.buffers[5] = struct.pack("<IIII", 3, 2, 0, 0)
        r.buffers[6] = struct.pack("<I", 1)
        batches = frame([
            v.BindPipeline(1, 0), v.BindVertexBuffers(0, (1,), (0,)),
            v.DrawIndirect(5, 0, 1, 16)])
        r.execute(batches[0])
        self.assertEqual(r.pixel(8, 8), (255, 0, 255, 255))
        # Count variant clamps to max_count; count=0 draws nothing.
        r.buffers[6] = struct.pack("<I", 0)
        batches = frame([
            v.BindPipeline(1, 0), v.BindVertexBuffers(0, (1,), (0,)),
            v.DrawIndirectCount(5, 0, 6, 0, 4, 16)])
        r.execute(batches[0])
        self.assertEqual(r.non_clear_pixels(), 0)

    def test_vertex_offset_and_instancing_translate(self):
        batches = frame([
            v.BindVertexBuffers(0, (7,), (48,)),
            v.BindIndexBuffer(8, 12, 1),
            v.Draw(3, 4, 2, 1),
            v.DrawIndexed(6, 2, 0, -1, 3)])
        self.assertIn(c.BindVertexBuffer(7, 48), batches[0])
        self.assertIn(c.BindIndexBuffer(8, 4, 12), batches[0])
        self.assertIn(c.Draw(3, 2, 4, 1), batches[0])
        self.assertIn(c.DrawIndexed(6, 0, -1, 2, 3), batches[0])
        # Codec roundtrip with the widened fields.
        self.assertEqual(c.decode_batch(c.encode_batch(batches[0])),
                         batches[0])


class ComputeAuditTests(unittest.TestCase):
    def test_dispatch_translates_to_compute_batch(self):
        # Formerly skipped explicitly; now a compute batch the
        # receiver executes (GPU) or degrades (software/no pipeline).
        batches = v.translate([v.BindPipeline(H, 1), v.Dispatch(4, 1, 1)])
        self.assertEqual(batches, [[c.BindComputePipeline(H),
                                    c.DispatchCompute(4, 1, 1)]])


if __name__ == "__main__":
    unittest.main()
