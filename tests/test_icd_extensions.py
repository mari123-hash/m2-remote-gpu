"""Extension declaration tests (lane-ext, 2026-12-20).

The virtual ICD declares 127 of the 129 device extensions measured on
the M2/MoltenVK profile at their measured specVersions; the two
Metal-handle extensions are excluded because Metal handles cannot
exist on the Windows client. Feature/property answers are the
measured profile values. Windows / DXVK / VKD3D on real hardware
remain unverified; these are Linux ABI checks against the same C
source that cross-builds to the DLL.
"""
import ctypes as c
import json
import unittest
from pathlib import Path

try:
    from test_icd_device import DeviceFixture, info, U, H, P, ref, addr, ROOT
except ImportError:  # package-style invocation
    from tests.test_icd_device import DeviceFixture, info, U, H, P, ref, addr, ROOT


class ExtensionProps(c.Structure):
    _fields_ = [("name", c.c_char * 256), ("spec", U)]


def node(stype, size):
    buf = (U * ((size + 3) // 4))(stype, 0, 0, 0, *([77] * ((size + 3) // 4 - 4)))
    return buf


def chain(*nodes):
    for prev, nxt in zip(nodes, nodes[1:]):
        P.from_buffer(prev, 8).value = addr(nxt)
    return nodes[0] if nodes else None


class ExtensionTest(DeviceFixture):
    def manifest(self):
        return json.loads((ROOT / "icd/icd_capabilities.json").read_text())

    def test_enumeration_matches_manifest(self):
        declared = self.manifest()["declared"]
        count = U()
        self.call("EnumerateDeviceExtensionProperties", self.gpu, None,
                  ref(count), None)
        self.assertEqual(count.value, 127)
        table = (ExtensionProps * count.value)()
        self.call("EnumerateDeviceExtensionProperties", self.gpu, None,
                  ref(count), table)
        got = {e.name.decode(): e.spec for e in table}
        self.assertEqual(got, declared["extension_spec_versions"])
        # Spot-check measured specVersions VKD3D/DXVK care about.
        self.assertEqual(got["VK_KHR_push_descriptor"], 2)
        self.assertEqual(got["VK_KHR_swapchain"], 70)
        self.assertEqual(got["VK_KHR_vertex_attribute_divisor"], 1)
        self.assertEqual(got["VK_EXT_vertex_attribute_divisor"], 3)
        self.assertEqual(got["VK_KHR_maintenance5"], 1)
        self.assertEqual(got["VK_EXT_robustness2"], 1)
        # Metal-handle extensions stay undeclared on purpose.
        self.assertNotIn("VK_EXT_external_memory_metal", got)
        self.assertNotIn("VK_EXT_metal_objects", got)
        self.assertNotIn("VK_KHR_portability_subset", got)
        # Measured-absent extensions VKD3D wants stay absent (no inflation).
        for name in ("VK_EXT_transform_feedback", "VK_EXT_custom_border_color",
                     "VK_EXT_depth_clip_enable", "VK_EXT_descriptor_buffer",
                     "VK_EXT_descriptor_heap", "VK_EXT_mesh_shader",
                     "VK_EXT_dynamic_rendering_unused_attachments"):
            self.assertNotIn(name, got)

    def test_create_device_all_extensions(self):
        declared = self.manifest()["declared"]["extensions"]
        names = (c.c_char_p * len(declared))(
            *[n.encode() for n in declared])
        priority = c.c_float(1)
        queues = info(2, "uuup", 0, 0, 1, addr(priority))
        # Feature chain a VKD3D-style client would enable: push
        # descriptor, vertex divisor, descriptor indexing, robustness2
        # with the honest measured bits (robustImageAccess2 only).
        push = node(55, 16 + 4 * 21)         # Vulkan14: pushDescriptor etc.
        for i in range(21):
            U.from_buffer(push, 16 + 4 * i).value = 0
        U.from_buffer(push, 16 + 4 * 20).value = 1  # pushDescriptor
        U.from_buffer(push, 16 + 4 * 15).value = 1  # maintenance5
        U.from_buffer(push, 16 + 4 * 16).value = 1  # maintenance6
        divisor = node(1000190002, 24)       # vertex attribute divisor EXT
        U.from_buffer(divisor, 16).value = 1
        U.from_buffer(divisor, 20).value = 1
        robust = node(1000286000, 32)
        U.from_buffer(robust, 16).value = 0  # robustBufferAccess2: measured false
        U.from_buffer(robust, 20).value = 1
        U.from_buffer(robust, 24).value = 0  # nullDescriptor: measured false
        device = info(3, "uupupupp", 0, 1, addr(queues), 0, None,
                      len(declared), addr(names), None,
                      next_node=chain(push, divisor, robust))
        out = P()
        self.call("CreateDevice", self.gpu, ref(device), None, ref(out))
        self.void("DestroyDevice", out, None)
        # Enabling a measured-false feature must fail honestly.
        U.from_buffer(robust, 24).value = 1  # nullDescriptor
        self.call("CreateDevice", self.gpu, ref(device), None, ref(out),
                  result=-8)
        U.from_buffer(robust, 24).value = 0
        # Enabling an excluded extension must fail as not present.
        names[0] = b"VK_EXT_metal_objects"
        self.call("CreateDevice", self.gpu, ref(device), None, ref(out),
                  result=-7)

    def test_measured_property_structs(self):
        divisor = node(1000525000, 24)       # vertex divisor properties KHR
        push = node(1000080000, 24)          # push descriptor properties
        texel = node(1000281001, 48)         # texel buffer alignment
        robust = node(1000286001, 32)        # robustness2 properties EXT
        core = info(1000059001, "u" * 206,
                    next_node=chain(divisor, push, texel, robust))
        self.void("GetPhysicalDeviceProperties2", self.gpu, ref(core))
        self.assertEqual(U.from_buffer(divisor, 16).value, 1073741824)
        self.assertEqual(U.from_buffer(divisor, 20).value, 1)
        self.assertEqual(U.from_buffer(push, 16).value, 287)
        self.assertEqual(H.from_buffer(texel, 16).value, 16)
        self.assertEqual(U.from_buffer(texel, 24).value, 0)  # single-texel false
        self.assertEqual(H.from_buffer(robust, 16).value, 1)
        self.assertEqual(H.from_buffer(robust, 24).value, 1)

    def test_new_entry_points_behave(self):
        # Calibrated timestamps: two virtual domains, monotonic values.
        count = U()
        self.call("GetPhysicalDeviceCalibrateableTimeDomainsKHR", self.gpu,
                  ref(count), None)
        self.assertEqual(count.value, 2)
        domains = (U * 2)()
        self.call("GetPhysicalDeviceCalibrateableTimeDomainsEXT", self.gpu,
                  ref(count), domains)
        self.assertEqual(list(domains), [1, 4])
        infos = (U * 12)()  # two VkCalibratedTimestampInfoKHR (24 bytes)
        stamps = (H * 2)()
        deviation = H()
        self.call("GetCalibratedTimestampsKHR", self.device, 2, infos,
                  stamps, ref(deviation))
        self.assertTrue(stamps[0])
        self.assertEqual(stamps[0], stamps[1])
        # Deferred operation: immediately complete virtual object.
        op = H()
        self.call("CreateDeferredOperationKHR", self.device, None, ref(op))
        self.assertTrue(op.value)
        fn = self.lib.vkGetDeferredOperationMaxConcurrencyKHR
        fn.argtypes, fn.restype = [P, H], U
        self.assertEqual(fn(self.device, op), 1)
        self.call("DeferredOperationJoinKHR", self.device, op)
        self.void("DestroyDeferredOperationKHR", self.device, op, None)
        # Host image copy fails honestly until transported.
        self.call("CopyMemoryToImageEXT", self.device, None, result=-1)
        self.call("TransitionImageLayoutEXT", self.device, 0, None, result=-1)
        # External memory host property query.
        props = node(1000178001, 24)
        self.call("GetMemoryHostPointerPropertiesEXT", self.device, 0x80,
                  None, props)
        self.assertEqual(U.from_buffer(props, 16).value, 3)
        self.call("GetMemoryHostPointerPropertiesEXT", self.device, 0x1,
                  None, props, result=-129)

    def test_present_fence_and_wait(self):
        surface = self.create("Win32SurfaceKHR", owner=self.instance)
        # VkSwapchainCreateInfoKHR: surface, minImageCount, format,
        # colorSpace, extent, arrayLayers, usage, sharingMode, ...
        ci = info(1000001000, "uh" + "u" * 9 + "puuuuh",
                  0, surface, 2, 44, 0, 1280, 1024, 1, 16)
        swapchain = self.create("SwapchainKHR", ci)
        index = U()
        self.call("AcquireNextImageKHR", self.device, swapchain, H(-1),
                  H(0), H(0), ref(index))
        fence = self.create("Fence", info(8, "u", 0))
        fences = (H * 1)(fence.value)
        fence_info = info(1000275001, "up", 1, addr(fences))
        chains = (H * 1)(swapchain.value)
        indices = (U * 1)(index.value)
        present = info(1000001001, "upuppp", 0, None, 1, addr(chains),
                       addr(indices), None, next_node=fence_info)
        self.call("QueuePresentKHR", self.queue, ref(present))
        # swapchain_maintenance1 present fence must be signaled.
        self.call("GetFenceStatus", self.device, fence)
        # Present wait succeeds synchronously; bad handle fails.
        self.call("WaitForPresentKHR", self.device, swapchain, H(1), H(0))
        self.call("WaitForPresentKHR", self.device, H(0), H(1), H(0),
                  result=-3)


if __name__ == "__main__":
    unittest.main()
