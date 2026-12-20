import ctypes
import struct
import unittest
from collections import OrderedDict
from itertools import count
from threading import Thread
from unittest.mock import Mock, patch

from m2rg import commands as c, vulkan_ctypes as vk
from m2rg.client import Client
from m2rg.mac_renderer import VulkanRenderer
from m2rg.protocol import ProtocolError
from m2rg.server import NullRenderer, serve
from m2rg.software_renderer import SoftwareRenderer
from m2rg.spirv_demo import fragment_spirv, vertex_spirv
from m2rg.transport import MemoryTransport


class DepthTests(unittest.TestCase):
    def demo(self, renderer):
        a, b = MemoryTransport.pair()
        thread = Thread(target=serve, args=(b, renderer), daemon=True)
        thread.start()
        client = Client(a)
        self.addCleanup(thread.join, 2)
        self.addCleanup(client.close)
        client.setup_depth()
        return client

    def test_both_orders(self):
        renderer = SoftwareRenderer(64, 64)
        client = self.demo(renderer)
        frames = []
        for near_first in (False, True):
            client.draw_depth_one(near_first)
            self.assertEqual(renderer.pixel(12, 32), (64, 64, 255, 255))
            self.assertEqual(renderer.pixel(32, 32), (255, 64, 64, 255))
            self.assertEqual(renderer.pixel(50, 32), (255, 64, 64, 255))
            self.assertEqual(renderer.non_clear_pixels(), 48 * 32)
            frames.append(bytes(renderer.framebuffer))
        self.assertEqual(*frames)

    def test_capture(self):
        frames = []
        renderer = VulkanRenderer(8, 8, executor=lambda s: frames.append(s) or bytes(256))
        self.demo(renderer).draw_depth_one()
        far, near = frames[0]["draws"]
        self.assertEqual([far["texture"]["key"], near["texture"]["key"]], [32, 42])
        self.assertNotEqual(far["vertex_data"], near["vertex_data"])
        self.assertNotEqual(far["uniform_data"], near["uniform_data"])
        self.assertEqual(far["index_data"], near["index_data"])
        self.assertEqual(far["vert_spv"], vertex_spirv(depth=True))
        self.assertNotEqual(far["vert_spv"], vertex_spirv())
        self.assertEqual((near["flags"], near["stride"]), (7, 20))

    def test_pipeline_viewport_and_index_changes(self):
        frames = []
        r = VulkanRenderer(8, 8, executor=lambda s: frames.append(s) or bytes(256))
        r.buffers.update({1: bytes(36), 2: bytes(6), 3: bytes(12)})
        r.execute([c.CreateShaderModule(4, vertex_spirv(True)),
                   c.CreateShaderModule(5, fragment_spirv()),
                   c.CreateGraphicsPipeline(6, 4, 5, 12, c.PIPELINE_DEPTH),
                   c.CreatePipeline(7, 4, 8),
                   c.BeginRenderPass(0, 0, 0, 1), c.BindVertexBuffer(1),
                   c.BindPipeline(6), c.BindIndexBuffer(2, 2),
                   c.DrawIndexed(3, 0, 0), c.SetViewport(0, 0, 4, 4),
                   c.BindPipeline(7), c.BindIndexBuffer(3, 4),
                   c.DrawIndexed(3, 0, 0), c.EndRenderPass(), c.Present()])
        first, second = frames[0]["draws"]
        self.assertEqual((first["flags"], first["stride"], first["viewport"]),
                         (4, 12, None))
        self.assertEqual((second["flags"], second["stride"], second["viewport"]),
                         (0, 8, (0, 0, 4, 4)))
        self.assertNotIn("vert_spv", second)
        self.assertEqual(first["index_data"], bytes(6))
        self.assertEqual(second["index_data"], bytes(12))

    def test_validation(self):
        renderer = NullRenderer()
        renderer.execute([c.CreateShaderModule(1, vertex_spirv(True)),
                          c.CreateShaderModule(2, fragment_spirv())])
        for stride, flags in [(11, 4), (19, 5), (16, 7), (20, 16)]:
            with self.subTest(stride=stride, flags=flags), self.assertRaises(ProtocolError):
                renderer.execute([c.CreateGraphicsPipeline(3, 1, 2, stride, flags)])
        renderer.execute([c.CreateGraphicsPipeline(3, 1, 2, 12, 4),
                          c.CreateGraphicsPipeline(4, 1, 2, 24, 7)])

    def test_color_less_and_clear(self):
        r = SoftwareRenderer(16, 16)
        r.pipelines[1] = c.CreateGraphicsPipeline(1, 2, 3, 12, c.PIPELINE_DEPTH)
        for key, z in enumerate((.25, .75, .25, 1.0)):
            # Reverse the colors by swapping the first two vertices.
            x = 1 if key else -1
            r.buffers[key] = struct.pack("<9f", x, -1, z, -x, -1, z, 0, 1, z)

        def frame(*keys):
            batch = [c.BeginRenderPass(0, 0, 0, 1), c.BindPipeline(1)]
            for key in keys:
                batch.extend([c.BindVertexBuffer(key), c.Draw(3, 0)])
            r.execute(batch + [c.EndRenderPass(), c.Present()])
            return r.pixel(4, 13)

        near = frame(0)
        self.assertEqual(frame(0, 1, 2), near)
        self.assertNotEqual(frame(1), near)
        self.assertEqual(frame(3), (0, 0, 0, 255))


class VulkanTests(unittest.TestCase):
    def test_abi(self):
        self.assertEqual(ctypes.sizeof(vk.ClearValue), 16)
        self.assertEqual(ctypes.sizeof(vk.StencilOpState), 28)
        self.assertEqual(ctypes.sizeof(vk.PipelineDepthStencilState), 104)
        self.assertEqual(vk.PipelineDepthStencilState.front.offset, 40)
        self.assertEqual(vk.PipelineDepthStencilState.maxDepthBounds.offset, 100)

    def test_lru_and_versions(self):
        ctx = vk.VulkanContext.__new__(vk.VulkanContext)
        ctx._textures = OrderedDict()
        ctx._image = Mock(side_effect=lambda *args: {})
        ctx._make_buffer = Mock(return_value=(1, 2))
        ctx._destroy_image = Mock()

        def texture(key, value):
            entry, staging = ctx._texture(dict(key=key, data=bytes([value]*4),
                                               width=1, height=1, format_code=1))
            entry["uploaded"] = True
            return staging

        with patch.object(vk, "TEXTURE_CACHE_LIMIT", 2):
            texture(1, 1)
            texture(2, 1)
            self.assertIsNone(texture(1, 1))
            self.assertIsNotNone(texture(1, 2))
            ctx._destroy_image.assert_not_called()
            ctx._trim_textures()
            self.assertEqual([k[0] for k in ctx._textures], [1, 1])
            ctx.evict_texture(1)
            self.assertFalse(ctx._textures)
            self.assertEqual(ctx._destroy_image.call_count, 3)

    def test_record_mixed_frame(self):
        # Exercise real ctypes construction and command recording with fake handles.
        calls = []
        handles = count(1)
        pixels = ctypes.create_string_buffer(256)

        def record(name, *args):
            calls.append(name)
            if name.startswith(("vkCreate", "vkAllocate")):
                args[-1]._obj.value = next(handles)
            elif name == "vkMapMemory":
                args[-1]._obj.value = ctypes.addressof(pixels)

        with patch.object(vk, "load_shaders", return_value=(b"vert", b"frag")), \
                patch.object(vk, "find_vulkan_lib", return_value=(Mock(), "")), \
                patch.object(vk.VulkanContext, "_create_instance"), \
                patch.object(vk.VulkanContext, "_create_device"), \
                patch.object(vk.VulkanContext, "_create_pool_cmd_fence"):
            ctx = vk.VulkanContext()
        ctx.vk.call = ctx.vk.void = record
        ctx._memory_type = lambda *args: 0
        ctx.device = vk.VP(1)
        self.addCleanup(ctx.close)
        draw = dict(kind="indexed", index_data=bytes(6), index_count=3,
                    first_index=0, index_size=2, vertex_offset=0,
                    vertex_data=bytes(60), stride=20, flags=7,
                    vert_spv=vertex_spirv(True), frag_spv=fragment_spirv(),
                    texture=dict(key=1, width=1, height=1, format_code=1, data=bytes(4)),
                    uniform_data=bytes(64))
        plain = dict(kind="draw", vertex_count=3, first_vertex=0,
                     vertex_data=bytes(24), stride=8, viewport=(0, 0, 4, 4))
        spec = dict(width=8, height=8, clear=(0, 0, 0, 1), draws=[draw]*17 + [plain])
        ctx.render(spec)
        self.assertGreaterEqual(ctx._descriptor_capacity, 17)
        self.assertEqual(calls.count("vkCmdCopyBufferToImage"), 1)
        self.assertEqual(calls.count("vkCmdBindDescriptorSets"), 17)
        self.assertEqual(calls.count("vkCmdBindIndexBuffer"), 17)
        self.assertEqual(calls.count("vkCmdBindVertexBuffers"), 18)
        self.assertEqual(calls.count("vkCreateGraphicsPipelines"), 2)
        ctx.render(spec)
        self.assertEqual(calls.count("vkResetDescriptorPool"), 1)
        self.assertEqual(calls.count("vkCmdCopyBufferToImage"), 1)
