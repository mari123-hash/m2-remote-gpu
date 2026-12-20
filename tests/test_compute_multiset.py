"""Compute dispatch + generic multi-descriptor-set path.

Covers commands.py opcodes 34-39, descriptor resolution, VK_SUBMIT
translation, receiver job recording/degradation, VulkanRenderer
writeback application with a fake compute executor, and an ICD
ctypes end-to-end submit into the software receiver. Real GPU
execution (MoltenVK/M2, Windows) is UNVERIFIED here.
"""
from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from m2rg import commands as c, vk_commands as v
from m2rg.mac_renderer import VulkanRenderer
from m2rg.protocol import ProtocolError
from m2rg.server import NullRenderer

SPIRV = struct.pack("<5I", 0x07230203, 0x00010000, 0, 1, 0)
LAYOUTS = (
    (c.DescriptorLayoutBinding(0, 7, 1, 0x20),),          # storage buffer
    (c.DescriptorLayoutBinding(0, 3, 1, 0x20),           # storage image
     c.DescriptorLayoutBinding(1, 9, 2, 0x20)),          # dynamic storage
)


class CommandCodecTests(unittest.TestCase):
    def test_roundtrip_new_opcodes(self):
        cmds = [
            c.CreateComputePipeline(10, 11, b"main", LAYOUTS, 0),
            c.DefinePipelineLayout(12, LAYOUTS),
            c.BindComputePipeline(10),
            c.BindDescriptorSetsGeneric(1, 2, (21, 22), (64, 128)),
            c.DispatchCompute(3, 4, 5, 1, 0, 0),
            c.DispatchIndirectCompute(30, 16),
        ]
        self.assertEqual(c.decode_batch(c.encode_batch(cmds)), cmds)

    def test_truncated_new_opcodes_raise(self):
        for cmd in (c.CreateComputePipeline(10, 11, b"main", LAYOUTS),
                    c.DefinePipelineLayout(12, LAYOUTS),
                    c.BindDescriptorSetsGeneric(1, 0, (21,), (64,))):
            batch = c.encode_batch([cmd])
            with self.assertRaises(ProtocolError):
                c.decode_batch(batch[:-1])


class ResolveTests(unittest.TestCase):
    def test_multi_set_dynamic_and_null(self):
        sets = {
            21: (c.DescriptorBinding(0, 7, 0, 100, 0, 256),),
            22: (c.DescriptorBinding(1, 9, 1, 101, 32, 64),
                 c.DescriptorBinding(0, 3, 0, 0),          # null image
                 c.DescriptorBinding(1, 9, 0, 102, 0, 64)),
        }
        resolved, missing = c.resolve_descriptor_sets(
            sets, 1, (21, 99, 22), (16, 32))
        self.assertEqual(missing, (2,))
        self.assertEqual(resolved[1][0].resource, 100)
        self.assertEqual(resolved[2], ())
        entries = resolved[3]
        self.assertEqual(entries[0].resource, c.NULL_TEXTURE_HANDLE)
        # Dynamic offsets consumed in binding/element order.
        self.assertEqual(
            [(e.element, e.dynamic_offset) for e in entries[1:]],
            [(0, 16), (1, 32)])


class TranslateTests(unittest.TestCase):
    SETS = {21: (c.DescriptorBinding(0, 7, 0, 100, 0, 256),),
            22: (c.DescriptorBinding(0, 3, 0, 101),)}

    def test_compute_submit_order(self):
        records = [
            v.BindPipeline(50, 1),
            v.BindDescriptorSets(1, 60, 1, (21, 22), ()),
            v.PushConstants(60, 0x20, 0, b"\x01\x02\x03\x04"),
            v.Dispatch(2, 3, 1),
            v.DispatchIndirect(70, 12),
            v.DispatchBase(1, 0, 0, 4, 1, 1),
        ]
        batches = v.translate(records, self.SETS)
        self.assertEqual(batches, [[
            c.BindComputePipeline(50),
            c.BindDescriptorSetsGeneric(1, 1, (21, 22), ()),
            c.SetPushConstants(b"\x01\x02\x03\x04"),
            c.DispatchCompute(2, 3, 1),
            c.DispatchIndirectCompute(70, 12),
            c.DispatchCompute(4, 1, 1, 1, 0, 0),
        ]])

    def test_dispatch_inside_pass_skipped_with_log(self):
        records = [v.BeginRenderPass(0, 0, 0, 1, 0, 0, 4, 4), v.Dispatch(1, 1, 1),
                   v.EndRenderPass()]
        with self.assertLogs("m2rg.vk_commands", "INFO") as logs:
            batches = v.translate(records, self.SETS)
        self.assertTrue(any("inside render pass" in line
                            for line in logs.output))
        self.assertFalse(any(isinstance(cmd, c.DispatchCompute)
                             for cmd in batches[0]))

    def test_graphics_multi_set_generic_plus_legacy(self):
        sets = {21: (c.DescriptorBinding(0, 6, 0, 100, 0, 64),
                     c.DescriptorBinding(1, 1, 0, 101)),
                22: (c.DescriptorBinding(0, 2, 0, 102),)}
        records = [v.BeginRenderPass(0, 0, 0, 1, 0, 0, 4, 4),
                   v.BindDescriptorSets(0, 60, 0, (21, 22), ()),
                   v.EndRenderPass()]
        batch = v.translate(records, sets)[0]
        self.assertIn(c.BindDescriptorSetsGeneric(0, 0, (21, 22), ()), batch)
        self.assertIn(c.BindUniformBufferRange(100, 0, 64), batch)
        self.assertIn(c.BindTexture(101), batch)

    def test_graphics_first_set_nonzero(self):
        records = [v.BeginRenderPass(0, 0, 0, 1, 0, 0, 4, 4),
                   v.BindDescriptorSets(0, 60, 2, (22,), ()),
                   v.EndRenderPass()]
        batch = v.translate(records, self.SETS)[0]
        self.assertIn(c.BindDescriptorSetsGeneric(0, 2, (22,), ()), batch)


def receiver_with_compute():
    r = NullRenderer()
    r.execute([c.CreateShaderModule(11, SPIRV),
               c.CreateComputePipeline(10, 11, b"main", LAYOUTS)])
    r.buffers[100] = bytes(256)
    r.buffers[101] = bytes(128)
    r.textures[102] = c.CreateTexture(102, 2, 2, 1, 1)
    r.texture_data[102] = bytes(16)
    r.execute([c.DefineDescriptorSet(
                   21, (c.DescriptorBinding(0, 7, 0, 100, 0, 256),)),
               c.DefineDescriptorSet(
                   22, (c.DescriptorBinding(0, 3, 0, 102),
                        c.DescriptorBinding(1, 9, 0, 101, 0, 128)))])
    return r


class ReceiverTests(unittest.TestCase):
    def test_dispatch_records_job_and_degrades_without_gpu(self):
        r = receiver_with_compute()
        r.execute([c.BindComputePipeline(10),
                   c.BindDescriptorSetsGeneric(1, 0, (21, 22), (64,)),
                   c.SetPushConstants(b"\x09\x00\x00\x00"),
                   c.DispatchCompute(2, 1, 1)])
        self.assertEqual(r.compute_dispatches, 1)
        job = r.compute_jobs[0]
        self.assertEqual(job["groups"], (2, 1, 1))
        self.assertEqual(job["push_constants"], b"\x09\x00\x00\x00")
        self.assertEqual(sorted(job["sets"]), [0, 1])
        self.assertEqual(job["sets"][1][1][7], 64)  # dynamic offset
        self.assertIn(100, job["buffers"])
        self.assertIn(102, job["textures"])
        self.assertTrue(any("not executed" in d for d in r.degraded))

    def test_missing_pipeline_and_indirect_degrade_not_raise(self):
        r = NullRenderer()
        r.execute([c.DispatchCompute(1, 1, 1),
                   c.BindComputePipeline(999),
                   c.DispatchIndirectCompute(123, 0)])
        self.assertEqual(r.compute_dispatches, 0)
        self.assertTrue(any("without a transferred" in d
                            for d in r.degraded))

    def test_specialization_pipeline_skipped(self):
        r = NullRenderer()
        r.execute([c.CreateShaderModule(11, SPIRV),
                   c.CreateComputePipeline(
                       10, 11, b"main", (),
                       c.COMPUTE_PIPELINE_SPECIALIZATION),
                   c.BindComputePipeline(10),
                   c.DispatchCompute(1, 1, 1)])
        self.assertEqual(r.compute_dispatches, 0)
        self.assertTrue(any("specialization" in d for d in r.degraded))

    def test_undefined_set_degrades(self):
        r = receiver_with_compute()
        r.execute([c.BindComputePipeline(10),
                   c.BindDescriptorSetsGeneric(1, 3, (777,), ()),
                   c.DispatchCompute(1, 1, 1)])
        self.assertEqual(r.compute_dispatches, 1)
        self.assertTrue(any("never defined" in d for d in r.degraded))


class VulkanRendererComputeTests(unittest.TestCase):
    def make(self, compute_executor):
        r = VulkanRenderer(
            width=4, height=4,
            executor=lambda spec, readback=True: bytes(4 * 4 * 4),
            compute_executor=compute_executor)
        r.execute([c.CreateShaderModule(11, SPIRV),
                   c.CreateComputePipeline(10, 11, b"main", LAYOUTS)])
        r.buffers[100] = bytes(256)
        r.textures[102] = c.CreateTexture(102, 2, 2, 1, 1)
        r.texture_data[102] = bytes(16)
        r.execute([c.DefineDescriptorSet(
                       21, (c.DescriptorBinding(0, 7, 0, 100, 0, 256),)),
                   c.DefineDescriptorSet(
                       22, (c.DescriptorBinding(0, 3, 0, 102),))])
        return r

    def test_writebacks_applied(self):
        seen = {}

        def fake(job):
            seen.update(job)
            return {"buffers": {100: b"\x07" * 256},
                    "textures": {102: b"\x08" * 16},
                    "degraded": ["dummy substituted"]}
        r = self.make(fake)
        r.execute([c.BindComputePipeline(10),
                   c.BindDescriptorSetsGeneric(1, 0, (21, 22), ()),
                   c.DispatchCompute(1, 1, 1)])
        self.assertEqual(r.buffers[100], b"\x07" * 256)
        self.assertEqual(r.texture_data[102], b"\x08" * 16)
        self.assertEqual(seen["groups"], (1, 1, 1))
        self.assertTrue(any("dummy substituted" in d for d in r.degraded))

    def test_gpu_failure_degrades_not_raise(self):
        def boom(job):
            raise RuntimeError("MoltenVK exploded")
        r = self.make(boom)
        r.execute([c.BindComputePipeline(10),
                   c.BindDescriptorSetsGeneric(1, 0, (21, 22), ()),
                   c.DispatchCompute(1, 1, 1)])
        self.assertEqual(r.buffers[100], bytes(256))
        self.assertTrue(any("MoltenVK exploded" in d for d in r.degraded))


class IcdComputeEndToEndTests(unittest.TestCase):
    """ICD (ctypes) -> TCP -> software receiver compute submit."""

    def test_compute_submit_multi_set(self):
        import ctypes as ct
        import os
        import socket
        import threading
        from unittest.mock import patch
        from test_icd_device import DeviceFixture, info, U, H, P, ref, addr
        from m2rg.server import serve
        from m2rg.software_renderer import SoftwareRenderer
        from m2rg.transport import TcpTransport

        try:
            listener = socket.create_server(("127.0.0.1", 0))
        except PermissionError as exc:
            self.skipTest("loopback denied: %s" % exc)
        self.addCleanup(listener.close)
        renderer = SoftwareRenderer()
        thread = threading.Thread(
            target=lambda: serve(TcpTransport(listener.accept()[0]),
                                 renderer), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)

        import subprocess
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        so = Path(tmp.name) / "device.so"
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-shared", "-fPIC", str(ROOT / "icd/m2rg_icd.c"),
                        "-o", str(so)], check=True)
        fx = DeviceFixture("run")
        fx.lib = ct.CDLL(str(so))
        with patch.dict(os.environ, M2RG_MAC_HOST="127.0.0.1",
                        M2RG_MAC_PORT=str(listener.getsockname()[1])):
            fx.setUp()
        self.addCleanup(fx.doCleanups)
        d = fx.device
        mem, ptr = H(), P()
        fx.call("AllocateMemory", d, ref(info(5, "hu", 4096, 0)), None,
                ref(mem))
        fx.addCleanup(fx.void, "FreeMemory", d, mem, None)
        fx.call("MapMemory", d, mem, H(0), H(4096), 0, ref(ptr))
        fx.addCleanup(fx.void, "UnmapMemory", d, mem)
        ct.memset(ptr.value, 0x2A, 256)
        storage = fx.create("Buffer", info(12, "uhuuup", 0, 256, 0x20))
        fx.call("BindBufferMemory", d, storage, mem, H(0))
        image = fx.create("Image", info(
            14, "u" * 13 + "pu", 0, 1, 37, 2, 2, 1, 1, 1, 1, 0, 0xC, 0, 0,
            None, 0))
        fx.call("BindImageMemory", d, image, mem, H(512))
        view = fx.create("ImageView", info(
            15, "uh" + "u" * 11, 0, image, 1, 37, 0, 0, 0, 0, 1, 0, 1, 0, 1))

        class Binding(ct.Structure):
            _fields_ = [("binding", U), ("type", U), ("count", U),
                        ("stage", U), ("samplers", P)]

        def set_layout(binding_type):
            bindings = (Binding * 1)(Binding(0, binding_type, 1, 0x20, None))
            return fx.create("DescriptorSetLayout",
                             info(32, "uup", 0, 1, addr(bindings)))

        layout0, layout1 = set_layout(7), set_layout(3)
        sets_arr = (H * 2)(layout0.value, layout1.value)
        pipe_layout = fx.create(
            "PipelineLayout", info(30, "uupup", 0, 2, addr(sets_arr), 0, None))
        sizes = (U * 4)(7, 1, 3, 1)
        pool = fx.create("DescriptorPool",
                         info(33, "uuup", 0, 2, 2, addr(sizes)))
        layouts_arr = (H * 2)(layout0.value, layout1.value)
        ds = (H * 2)()
        fx.call("AllocateDescriptorSets", d,
                ref(info(34, "hup", pool, 2, addr(layouts_arr))), ref(ds))
        buffer_info = (H * 3)(storage.value, 0, 256)
        image_info = (H * 3)(0, view.value, 7)
        write = type(info(35, "huuuuppp"))
        writes = (write * 2)(
            write(35, None, ds[0], 0, 0, 1, 7, None, addr(buffer_info), None),
            write(35, None, ds[1], 0, 0, 1, 3, addr(image_info), None, None))
        fx.void("UpdateDescriptorSets", d, 2, ref(writes), 0, None)

        code = (U * 5)(0x07230203, 1, 2, 3, 4)
        shader = H()
        fx.call("CreateShaderModule", d,
                ref(info(16, "uhp", 0, 20, addr(code))), None, ref(shader))
        fx.addCleanup(fx.void, "DestroyShaderModule", d, shader, None)

        class ComputeInfo(ct.Structure):
            _fields_ = [("stype", U), ("next", P), ("flags", U),
                        ("pad", U), ("stage_stype", U), ("stage_next", P),
                        ("stage_flags", U), ("stage", U), ("module", H),
                        ("name", ct.c_char_p), ("spec", P),
                        ("layout", H), ("base", H),
                        ("base_index", ct.c_int32)]

        compute = ComputeInfo(29, None, 0, 0, 18, None, 0, 0x20, shader.value,
                              b"main", None, pipe_layout.value, 0, -1)
        pipeline = H()
        fx.call("CreateComputePipelines", d, H(0), 1, ref(compute), None,
                ref(pipeline))
        fx.addCleanup(fx.void, "DestroyPipeline", d, pipeline, None)

        cb = fx.command_buffer()
        fx.void("CmdBindPipeline", cb, 1, pipeline)
        fx.void("CmdBindDescriptorSets", cb, 1, pipe_layout, 0, 2, ref(ds),
                0, None)
        push = (U * 1)(9)
        fx.void("CmdPushConstants", cb, pipe_layout, 0x20, 0, 4, push)
        fx.void("CmdDispatch", cb, 2, 3, 1)
        fx.call("EndCommandBuffer", cb)
        submit = info(4, "uppupup", 0, None, None, 1, addr(cb))
        fx.call("QueueSubmit", fx.queue, 1, ref(submit), H(0))
        # No present in this submit, so no ack to wait on: poll.
        import time
        for _ in range(200):
            if renderer.compute_dispatches:
                break
            time.sleep(0.01)
        self.assertEqual(renderer.compute_dispatches, 1, renderer.degraded)
        job = renderer.compute_jobs[0]
        self.assertEqual(job["groups"], (2, 3, 1))
        self.assertEqual(job["push_constants"], struct.pack("<I", 9))
        self.assertEqual(sorted(job["sets"]), [0, 1])
        self.assertEqual(job["layouts"],
                         (((0, 7, 1, 0x20),), ((0, 3, 1, 0x20),)))
        self.assertIn(storage.value, job["buffers"])
        self.assertIn(image.value, job["textures"])
        self.assertTrue(any("not executed" in d for d in renderer.degraded))

        # GPU-written storage buffer must not be clobbered by the
        # stale host mapping on the next submit.
        renderer.buffers[storage.value] = b"\x07" * 256
        fx.call("QueueSubmit", fx.queue, 1, ref(submit), H(0))
        for _ in range(200):
            if renderer.compute_dispatches >= 2:
                break
            time.sleep(0.01)
        self.assertEqual(renderer.compute_dispatches, 2)
        self.assertEqual(renderer.buffers[storage.value], b"\x07" * 256)


if __name__ == "__main__":
    unittest.main()
