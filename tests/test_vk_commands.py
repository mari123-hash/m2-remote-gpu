from __future__ import annotations

import unittest
from unittest.mock import patch
import struct
import sys
from pathlib import Path
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from m2rg import commands as c, vk_commands as v
from m2rg.client import Client
from m2rg.protocol import COUNTER, Capabilities, ProtocolError, Type
from m2rg.server import RenderError, serve
from m2rg.software_renderer import SoftwareRenderer
from m2rg.transport import MemoryTransport
from vk_submit_demo import setup, triangle

H = 2**60 + 3
COLOR = v.Attachment(H, 1, 2, H+1, 3, 1, 0, (.5, 1, 0, 1))
BEGIN = v.BeginRendering(0, 0, 256, 256, 1, 0, (COLOR,), COLOR, COLOR)
RECORDS = [
    triangle()[0], v.EndRenderPass(), v.BindPipeline(H, 0),
    v.BindVertexBuffers(0, (H, H+1), (4, 8)), v.BindIndexBuffer(H, 4, 1),
    v.Draw(3, 1, 2, 0), v.DrawIndexed(3, 1, 2, -1, 0),
    v.SetViewport(0, ((0, 0, 256, 256, 0, 1),)),
    v.SetScissor(1, ((-2, -3, 4, 5),)), v.PushConstants(H, 2, 4, b"abc"),
    v.BindDescriptorSets(0, H, 1, (H, H+1), (3, 4, 5)),
    v.PipelineBarrier(1, 2, 3, 4, 5, 6), BEGIN, v.EndRendering(),
    v.CopyBuffer(H, H+1, ((1, 2, 3),)), v.UpdateBuffer(H, 8, b"xyz"),
    v.FillBuffer(H, 4, 8, 1), v.Dispatch(1, 2, 3),
    v.ClearColorImage(H, 1, 1, 0, 0, 1, ((1, 2, 3, 4, 5),)),
    v.CopyBufferToImage(H, H+1, 7, ((16, 0, 0, 1, 0, 0, 1, 0, 0, 0, 2, 2, 1),)),
]


class WireTests(unittest.TestCase):
    def test_wire(self):

        assert Type.VK_SUBMIT == 12 and Capabilities().features == 127
        assert v.decode_submit(v.encode_submit(RECORDS)) == RECORDS
        sizes = [32, 0, 12, 40, 20, 16, 20, 32, 24, 23, 52, 24, 186, 0, 44, 27, 28, 12, 52, 80]
        for opcode, (record, size) in enumerate(zip(RECORDS, sizes), 1):
            packet = v.encode_submit([record])
            assert packet[:8] == struct.pack("<II", opcode, size)
            assert len(packet) == size + 8
            for cut in range(1, len(packet)):
                with self.assertRaises(ProtocolError):
                    v.decode_submit(packet[:cut])
            for body in (packet[8:-1], packet[8:] + b"x"):
                if len(body) != size:
                    with self.assertRaises(ProtocolError):
                        v.decode_submit(struct.pack("<II", opcode, len(body)) + body)


    def test_invalid(self):
        for packet in [
            struct.pack("<II", 21, 0), struct.pack("<IIII", 4, 8, 0, 0xffffffff),
            struct.pack("<IIQQQ", 16, 24, H, H, 2**64-1),
            struct.pack("<II7IBB", 13, 30, *([0]*7), 2, 0),
        ]:
            with self.assertRaises(ProtocolError):
                v.decode_submit(packet)

    def test_indexed(self):
        for kind, width in [(0, 2), (1, 4)]:
            self.assertEqual(v.translate([BEGIN, RECORDS[7], v.BindIndexBuffer(H, 0, kind),
                                          RECORDS[6], v.EndRendering()]), [[
                c.BeginRenderPass(*COLOR.clear), c.SetViewport(0, 0, 256, 256),
                c.BindIndexBuffer(H, width), c.DrawIndexed(3, 2, -1),
                c.EndRenderPass(), c.Present()]])


class DescriptorTests(unittest.TestCase):
    SET = 99
    ENTRIES = (
        c.DescriptorBinding(0, 8, 0, 11, 64, 64),          # dynamic uniform
        c.DescriptorBinding(1, 1, 0, 12, 0, 0, 13),        # combined sampler
        c.DescriptorBinding(2, 7, 0, 14, 0, 128),          # storage: skipped
        c.DescriptorBinding(1, 1, 1, 15, 0, 0, 13),        # array elem: skipped
    )

    def frame(self, bind, sets=None):
        records = [triangle()[0], bind, v.Draw(3, 1, 0, 0), v.EndRenderPass()]
        return v.translate(records, sets)

    def test_define_roundtrip_and_strict_size(self):
        cmd = c.DefineDescriptorSet(self.SET, self.ENTRIES)
        batch = c.encode_batch([cmd, c.BindUniformBufferRange(11, 64, 64)])
        self.assertEqual(c.decode_batch(batch),
                         [cmd, c.BindUniformBufferRange(11, 64, 64)])
        for cut in (batch[:-1], batch[:5] + bytes([batch[4] + 1]) + batch[5:]):
            with self.assertRaises(ProtocolError):
                c.decode_batch(cut)

    def test_bind_descriptor_sets_conversion(self):
        bind = v.BindDescriptorSets(0, H, 0, (self.SET,), (256,))
        self.assertEqual(self.frame(bind, {self.SET: self.ENTRIES}), [[
            c.BeginRenderPass(0, 0, 0, 1),
            c.BindDescriptorSetsGeneric(0, 0, (self.SET,), (256,)),
            # Dynamic offset 256 adds to the descriptor offset 64.
            c.BindUniformBufferRange(11, 320, 64),
            c.BindTexture(12), c.Draw(3), c.EndRenderPass(), c.Present()]])

    def test_bind_before_pass_carries_state(self):
        records = [v.BindDescriptorSets(0, H, 0, (self.SET,), (0,))] + triangle()
        batches = v.translate(records, {self.SET: self.ENTRIES})
        self.assertIn(c.BindTexture(12), batches[0])
        self.assertIn(c.BindUniformBufferRange(11, 64, 64), batches[0])

    def test_define_validation(self):
        from m2rg.server import NullRenderer
        renderer = NullRenderer()
        with self.assertRaises(ProtocolError):  # texture not uploaded
            renderer.execute([c.DefineDescriptorSet(self.SET, self.ENTRIES)])
        renderer.buffers[11] = bytes(512)
        renderer.buffers[14] = bytes(128)
        renderer.texture_data[12] = bytes(16)
        renderer.texture_data[15] = bytes(16)
        renderer.execute([c.DefineDescriptorSet(self.SET, self.ENTRIES)])
        self.assertEqual(renderer.descriptor_sets[self.SET], self.ENTRIES)
        with self.assertRaises(ProtocolError):  # duplicate binding
            renderer.execute([c.DefineDescriptorSet(self.SET, (
                c.DescriptorBinding(0, 6, 0, 11, 0, 64),
                c.DescriptorBinding(0, 6, 0, 11, 0, 64)))])
        with self.assertRaises(ProtocolError):  # range past buffer end
            renderer.execute([c.DefineDescriptorSet(self.SET, (
                c.DescriptorBinding(0, 6, 0, 11, 480, 64),))])

    def test_unsupported_binds_skipped_with_log(self):
        cases = [
            v.BindDescriptorSets(0, H, 0, (self.SET,), (0,)),   # no definition
            v.BindDescriptorSets(0, H, 1, (self.SET,), (0,)),   # first != 0
            v.BindDescriptorSets(1, H, 0, (self.SET,), (0,)),   # compute
            v.CopyBufferToImage(1, 2, 7, ((0, 0, 0, 1, 0, 0, 1,
                                           0, 0, 0, 2, 2, 1),)),
        ]
        for record in cases:
            with self.subTest(record=record):
                with self.assertLogs("m2rg.vk_commands", "INFO") as logs:
                    batches = self.frame(record)
                self.assertIn("skipped", logs.output[-1])
                self.assertFalse(any(isinstance(cmd, (c.BindTexture,
                                                      c.BindUniformBufferRange))
                                     for cmd in batches[0]))


class SessionTests(unittest.TestCase):
    def setUp(self):
        a, b = MemoryTransport.pair()
        self.renderer = SoftwareRenderer()
        self.thread = Thread(target=serve, args=(b, self.renderer), daemon=True)
        self.thread.start()
        self.client = Client(a)
        setup(self.client)

    def tearDown(self):
        try:
            self.client.close()
        except BrokenPipeError:
            pass
        self.thread.join(2)
        self.assertFalse(self.thread.is_alive())

    def submit(self, records):
        return self.client._request(Type.VK_SUBMIT, v.encode_submit(records), Type.PRESENT)

    def test_loopback(self):
        self.client._send(Type.VK_SUBMIT, v.encode_submit([v.BindPipeline(4, 0)]))
        self.client.ping()
        self.assertEqual(self.renderer.frames, 0)
        records = [BEGIN, v.EndRendering(), v.Dispatch(1, 2, 3)] + triangle()
        self.assertEqual(self.submit(records), COUNTER.pack(2))
        self.assertEqual(self.renderer.non_clear_pixels(), 8192)
        # Dispatch without a transferred compute pipeline degrades
        # in the receiver instead of failing the submit.
        self.assertTrue(any("compute dispatch without" in d
                            for d in self.renderer.degraded))
        self.client.ping()

    def test_recover(self):
        with patch.object(self.renderer, "execute", side_effect=RenderError("GPU failed")):
            with self.assertRaisesRegex(ProtocolError, "GPU failed"):
                self.submit(triangle())
        self.assertEqual(self.submit(triangle()), COUNTER.pack(1))

    def test_fatal(self):
        with self.assertRaises(ProtocolError):
            self.client._request(Type.VK_SUBMIT, v.encode_submit(triangle()) + b"x",
                                 Type.PRESENT)
        self.thread.join(2)
        self.assertFalse(self.thread.is_alive())
        self.assertEqual(self.renderer.frames, 0)
