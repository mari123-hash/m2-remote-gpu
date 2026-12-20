"""Coverage tests for the DXVK-initialization ICD expansion.

Properties/features pNext answers, format classification, surface
declaration, new entry points, and wire-opcode round trips. Windows
and DXVK on real hardware remain unverified; these are Linux ABI
checks against the same C source that cross-builds to the DLL.
"""
import ctypes as c
import struct
import unittest

try:
    from test_icd_device import DeviceFixture, info, U, H, P, ref, addr
except ImportError:  # package-style invocation
    from tests.test_icd_device import DeviceFixture, info, U, H, P, ref, addr


def node(stype, size):
    """A pNext node pre-filled with garbage so zero-fill is visible."""
    buf = (U * ((size + 3) // 4))(stype, 0, 0, 0, *([77] * ((size + 3) // 4 - 4)))
    return buf


def chain(*nodes):
    for prev, nxt in zip(nodes, nodes[1:]):
        P.from_buffer(prev, 8).value = addr(nxt)
    return nodes[0] if nodes else None


class CoverageTest(DeviceFixture):
    def test_properties2_chain(self):
        vk12 = node(52, 736)
        vk13 = node(54, 216)
        vk14 = node(56, 144)
        maint5 = node(1000470001, 40)
        maint6 = node(1000545001, 32)
        indexing = node(1000161002, 112)
        timeline = node(1000207001, 24)
        inline = node(1000138001, 40)
        subgroup = node(1000225000, 32)
        maint4 = node(1000413001, 24)
        barycentric = node(1000322000, 24)
        # Vulkan14 copy-layout pointer fields are caller-owned; a real
        # client initializes count/pointer before the query.
        for off in (92, 104):
            U.from_buffer(vk14, off).value = 0
        for off in (96, 112):
            P.from_buffer(vk14, off).value = None
        core = info(1000059001, "u" * 206,
                    next_node=chain(vk12, vk13, vk14, maint5, maint6,
                                    indexing, timeline, inline, subgroup,
                                    maint4, barycentric))
        self.void("GetPhysicalDeviceProperties2", self.gpu, ref(core))
        # driver identity is measured (MoltenVK 1.4.2, conformance 1.4.4)
        self.assertEqual(U.from_buffer(vk12, 16).value, 14)
        self.assertEqual(c.string_at(addr(vk12) + 20), b"MoltenVK")
        self.assertEqual(c.string_at(addr(vk12) + 276), b"1.4.2")
        self.assertEqual(bytes(bytearray(vk12)[532:536]), bytes([1, 4, 4, 0]))
        self.assertEqual(U.from_buffer(vk12, 604).value, 1 << 30)
        self.assertEqual(U.from_buffer(vk12, 636).value, 1024)  # UAB samplers, measured
        self.assertEqual(U.from_buffer(vk12, 648).value, 1_000_000)
        self.assertEqual(U.from_buffer(vk12, 684).value, 1_000_000)
        self.assertEqual(H.from_buffer(vk12, 720).value, 0xFFFFFFFFFFFFFFFF)
        self.assertEqual(U.from_buffer(vk12, 728).value, 7)
        # measured subgroup/inline/texel values from the profile
        self.assertEqual([U.from_buffer(vk13, o).value for o in (16, 20, 24, 28)],
                         [4, 32, 256, 0])
        self.assertEqual(U.from_buffer(vk13, 32).value, 4096)
        self.assertEqual(H.from_buffer(vk13, 176).value, 16)   # texel alignment bytes
        self.assertEqual(U.from_buffer(vk13, 184).value, 0)    # single-texel: false
        self.assertEqual(H.from_buffer(vk13, 208).value, 9534832640)
        # Vulkan14: push descriptors and copy-layout counts measured
        self.assertEqual(U.from_buffer(vk14, 28).value, 287)
        self.assertEqual(U.from_buffer(vk14, 92).value, 18)
        self.assertEqual(U.from_buffer(vk14, 104).value, 18)
        self.assertEqual([U.from_buffer(maint5, o).value
                          for o in (16, 20, 24, 28, 32, 36)],
                         [1, 0, 1, 1, 1, 1])
        self.assertEqual(list(barycentric)[4:], [0] * (len(barycentric) - 4))
        self.assertEqual(U.from_buffer(maint6, 16).value, 0)
        self.assertEqual(U.from_buffer(maint6, 20).value, 3)
        self.assertEqual(U.from_buffer(indexing, 16).value, 1 << 30)
        self.assertEqual(U.from_buffer(indexing, 48).value, 1024)
        self.assertEqual(U.from_buffer(indexing, 60).value, 1_000_000)
        self.assertEqual(U.from_buffer(indexing, 96).value, 1_000_000)
        self.assertEqual(H.from_buffer(timeline, 16).value, 0xFFFFFFFFFFFFFFFF)
        self.assertEqual([U.from_buffer(inline, o).value
                          for o in (16, 20, 24, 28, 32)],
                         [4096, 30, 30, 120, 120])
        self.assertEqual([U.from_buffer(subgroup, o).value
                          for o in (16, 20, 24, 28)], [4, 32, 256, 0])
        self.assertEqual(H.from_buffer(maint4, 16).value, 9534832640)

    def test_features2_extension_structs(self):
        cases = [
            (1000161001, 20, set(range(20))),     # descriptor indexing: all measured true
            (1000257000, 3, {0}),                  # buffer device address
            (1000138000, 2, {0, 1}),               # inline uniform block
            (1000225002, 2, {0, 1}),               # subgroup size control
            (1000207000, 1, {0}),                  # timeline semaphore
            (1000221000, 1, {0}),                  # scalar block layout
            (1000044003, 1, {0}),                  # dynamic rendering
            (1000314007, 1, {0}),                  # synchronization2
            (1000261000, 1, {0}),                  # host query reset
            (1000276000, 1, {0}),                  # shader demote
            (1000413000, 1, {0}),                  # maintenance4
            (1000203000, 1, {0}),                  # barycentric: measured true
        ]
        nodes = [node(stype, 16 + 4 * size) for stype, size, _ in cases]
        features = info(1000059000, "u" * 55, next_node=chain(*nodes))
        self.void("GetPhysicalDeviceFeatures2", self.gpu, ref(features))
        for (stype, size, enabled), buf in zip(cases, nodes):
            self.assertEqual(list(buf)[4:4 + size],
                             [i in enabled for i in range(size)], stype)

    def format_features(self, code):
        flags = info(1000360000, "hhh")
        fmt = info(1000059002, "uuu", next_node=flags)
        self.void("GetPhysicalDeviceFormatProperties2", self.gpu, code, ref(fmt))
        return fmt.field0, fmt.field1, fmt.field2

    def test_format_classification(self):
        sampled, storage, color, blend = 0x1, 0x2, 0x80, 0x100
        depth, filter_linear = 0x200, 0x1000
        _, optimal, _ = self.format_features(44)   # B8G8R8A8_UNORM
        self.assertEqual(optimal & (sampled | storage | color | blend | filter_linear),
                         sampled | storage | color | blend | filter_linear)
        # MoltenVK measuredly reports storage on sRGB formats.
        _, optimal, _ = self.format_features(50)   # B8G8R8A8_SRGB
        self.assertTrue(optimal & sampled)
        self.assertTrue(optimal & storage)
        _, optimal, _ = self.format_features(41)   # R8G8B8A8_UINT: no filter/blend
        self.assertTrue(optimal & (sampled | color))
        self.assertFalse(optimal & (blend | filter_linear))
        _, optimal, _ = self.format_features(126)  # D32_SFLOAT
        self.assertEqual(optimal & (sampled | depth | filter_linear),
                         sampled | depth | filter_linear)
        self.assertFalse(optimal & color)
        _, optimal, _ = self.format_features(127)  # S8_UINT: no filtering
        self.assertTrue(optimal & depth)
        self.assertFalse(optimal & filter_linear)
        _, optimal, buffer = self.format_features(145)  # BC7_UNORM_BLOCK
        self.assertEqual(optimal & (sampled | filter_linear),
                         sampled | filter_linear)
        self.assertFalse(optimal & (storage | color))
        self.assertEqual(buffer, 0)
        self.assertEqual(self.format_features(0), (0, 0, 0))
        for code in (147, 184):                    # ETC2/ASTC measured sampled
            _, optimal, _ = self.format_features(code)
            self.assertTrue(optimal & sampled)

    def test_image_format_properties(self):
        out = (U * 10)()  # VkImageFormatProperties, no header
        # storage usage on a depth format must fail honestly
        self.call("GetPhysicalDeviceImageFormatProperties", self.gpu, 126, 1, 0,
                  0x8, 0, ref(out), result=-11)
        self.call("GetPhysicalDeviceImageFormatProperties", self.gpu, 44, 1, 0,
                  0x1F, 0, ref(out))
        self.assertEqual((out[0], out[1]), (16384, 16384))
        self.call("GetPhysicalDeviceImageFormatProperties", self.gpu, 44, 0, 0,
                  0x4, 0, ref(out))
        self.assertEqual((out[0], out[1]), (16384, 1))

    def test_surface_declaration(self):
        surface = self.create("Win32SurfaceKHR", owner=self.instance)
        count = U()
        self.call("GetPhysicalDeviceSurfaceFormatsKHR", self.gpu, surface,
                  ref(count), None)
        self.assertEqual(count.value, 6)
        formats = (U * 12)()
        self.call("GetPhysicalDeviceSurfaceFormatsKHR", self.gpu, surface,
                  ref(count), formats)
        self.assertEqual(formats[0], 44)
        self.call("GetPhysicalDeviceSurfacePresentModesKHR", self.gpu, surface,
                  ref(count), None)
        self.assertEqual(count.value, 4)
        modes = (U * 4)()
        self.call("GetPhysicalDeviceSurfacePresentModesKHR", self.gpu, surface,
                  ref(count), modes)
        self.assertEqual(list(modes), [2, 3, 1, 0])
        caps = (U * 13)()
        self.call("GetPhysicalDeviceSurfaceCapabilitiesKHR", self.gpu, surface, caps)
        self.assertEqual(caps[12] & 0x1F, 0x1F)  # usage incl. storage

    def test_new_entry_points(self):
        count = U()
        self.call("EnumeratePhysicalDeviceGroups", self.instance, ref(count), None)
        self.assertEqual(count.value, 1)
        group = node(1000070000, 288)
        self.call("EnumeratePhysicalDeviceGroupsKHR", self.instance, ref(count),
                  group)
        self.assertEqual(U.from_buffer(group, 16).value, 1)
        self.assertEqual(P.from_buffer(group, 24).value,
                         P.from_buffer(group, 24).value)
        self.assertTrue(P.from_buffer(group, 24).value)
        self.call("GetPhysicalDeviceToolPropertiesEXT", self.gpu, ref(count), None)
        self.assertEqual(count.value, 0)
        for name in ("GetPhysicalDeviceExternalFenceProperties",
                     "GetPhysicalDeviceExternalBufferPropertiesKHR"):
            out = node(0, 32)
            self.void(name, self.gpu, None, out)
            self.assertEqual(list(out)[4:], [0] * (len(out) - 4))
        surface = self.create("Win32SurfaceKHR", owner=self.instance)
        rect = (U * 5)()
        count.value = 1
        self.call("GetPhysicalDevicePresentRectanglesKHR", self.gpu, surface,
                  ref(count), rect)
        self.assertEqual(list(rect), [0, 0, 1280, 1024, 0])
        # private data round trip
        slot = self.create("PrivateDataSlot")
        self.call("SetPrivateData", self.device, 0, H(1234), slot, H(5678))
        value = H()
        self.void("GetPrivateDataEXT", self.device, 0, H(1234), slot, ref(value))
        self.assertEqual(value.value, 5678)
        self.create("SamplerYcbcrConversion")
        pool = self.create("CommandPool")
        self.void("TrimCommandPoolKHR", self.device, pool, 0)
        caps = node(1000060000, 152)
        self.call("GetDeviceGroupPresentCapabilitiesKHR", self.device, caps)
        self.assertEqual(U.from_buffer(caps, 16).value, 1)
        self.assertEqual(U.from_buffer(caps, 16 + 128).value, 1)
        modes = U()
        self.call("GetDeviceGroupSurfacePresentModesKHR", self.device, surface,
                  ref(modes))
        self.assertEqual(modes.value, 1)

    def test_device_image_subresource_layout(self):
        # maintenance5 query DXVK uses for directly-mapped images:
        # 64x32 BGRA8, mip 1 -> offset 8192, rowPitch 128, size 2048
        ci = info(14, "u" * 13 + "pu", 0, 1, 44, 64, 32, 1, 2, 1, 1, 1, 4)
        sub = info(1000413002, "uuu", 1, 1, 0)
        query = info(1000413003, "pp", addr(ci), addr(sub))
        layout = info(1000413004, "hhhhh")
        self.void("GetDeviceImageSubresourceLayoutKHR", self.device,
                  ref(query), ref(layout))
        self.assertEqual([layout.field0, layout.field1, layout.field2],
                         [8192, 2048, 128])

    def test_swapchain_status_and_release(self):
        surface = self.create("Win32SurfaceKHR", owner=self.instance)
        swap = self.create("SwapchainKHR", info(
            1000001000, "uh" + "u" * 9 + "puuuuh",
            0, surface, 2, 44, 0, 1280, 1024, 1, 16))
        self.call("GetSwapchainStatusKHR", self.device, swap)
        binary, index = self.create("Semaphore", info(9, "u")), U()
        self.call("AcquireNextImageKHR", self.device, swap, H(0), binary, H(0),
                  ref(index))
        indices = (U * 1)(index.value)
        release = info(1000274000, "hup", swap, 1, addr(indices))
        self.call("ReleaseSwapchainImagesKHR", self.device, ref(release))
        # released image can be acquired again
        self.call("AcquireNextImageKHR", self.device, swap, H(0), binary, H(0),
                  ref(index))


class WireCoverageTest(unittest.TestCase):
    def test_new_opcodes_round_trip(self):
        from m2rg import vk_commands as v
        records = [
            v.ClearDepthStencilImage(1, 2, 0.5, 3, ((2, 0, 1, 0, 1),)),
            v.ClearAttachments(((1, 0, 0, 0, 0, 0),), ((0, 0, 8, 8, 0, 1),)),
            v.CopyImage(1, 2, 3, 4, (bytes(68),)),
            v.CopyImageToBuffer(1, 2, 3, (bytes(56),)),
            v.BlitImage(1, 2, 3, 4, (bytes(80),), 1),
            v.ResolveImage(1, 2, 3, 4, (bytes(68),)),
            v.DrawIndirect(9, 16, 2, 16),
            v.DrawIndexedIndirect(9, 16, 2, 20),
            v.DispatchIndirect(9, 0),
            v.PipelineBarrier2(0, 1, 2, 3),
            v.NextSubpass(0),
            v.DynamicState(44, (2, 0, 0, 0)),
            v.ResetQueryPool(7, 0, 2),
            v.WriteTimestamp(0x800, 7, 1),
            v.BeginQuery(7, 0, 1),
            v.EndQuery(7, 0),
            v.ExecuteCommands(2),
            v.PushDescriptorSet(0, 5, 0, 1),
            v.DispatchBase(1, 0, 0, 4, 1, 1),
            v.DrawIndirectCount(9, 0, 10, 4, 8, 16),
            v.DrawIndexedIndirectCount(9, 0, 10, 4, 8, 20),
            v.CopyBuffer2(1, 2, (bytes(40),)),
            v.CopyImage2(1, 2, 3, 4, (bytes(88),)),
            v.CopyImageToBuffer2(1, 2, 3, (bytes(72),)),
            v.BlitImage2(1, 2, 3, 4, (bytes(96),), 0),
            v.ResolveImage2(1, 2, 3, 4, (bytes(88),)),
            v.CopyQueryPoolResults(7, 0, 2, 9, 0, 8, 1),
            v.EventCommand(0, 11, 0x800),
        ]
        self.assertEqual(v.decode_submit(v.encode_submit(records)), records)

    def test_unknown_opcode_skipped_not_fatal(self):
        from m2rg import vk_commands as v
        payload = struct.pack("<II", 999, 4) + b"junk"
        payload += v.encode_submit([
            v.BeginRenderPass(0.0, 0.0, 0.0, 1.0, 0, 0, 64, 64),
            v.ClearAttachments(((1, 0, 0, 0, 0, 0),), ((0, 0, 8, 8, 0, 1),)),
            v.DynamicState(47, (1, 0, 0, 0)),
            v.EndRenderPass(),
        ])
        records = v.decode_submit(payload)
        self.assertIsInstance(records[0], v.UnknownRecord)
        batches = v.translate(records)
        self.assertEqual(len(batches), 1)

    def test_truncated_record_still_rejected(self):
        from m2rg import vk_commands as v
        from m2rg.protocol import ProtocolError
        with self.assertRaises(ProtocolError):
            v.decode_submit(struct.pack("<II", 999, 100) + b"short")


if __name__ == "__main__":
    unittest.main()
