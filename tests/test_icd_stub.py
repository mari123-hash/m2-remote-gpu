"""Direct ABI probe. No loader, SDK, GPU or network required."""
import ctypes as c
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.icd_manifest import build_manifest, load_manifest
from m2rg.vulkan_ctypes import (InstanceCreateInfo, DeviceCreateInfo,
                               DeviceQueueCreateInfo, QueueFamilyProperties)

U, P, ref = c.c_uint32, c.c_void_p, c.byref
Features = U * 55


class Extension(c.Structure):
    _fields_ = [("name", c.c_char * 256), ("version", U)]


class Robustness(c.Structure):
    _fields_ = [("type", U), ("next", P), ("buffer", U), ("image", U), ("null", U)]


class Features2(c.Structure):
    _fields_ = [("type", U), ("next", P), ("features", Features)]


class QueueInfo2(c.Structure):
    _fields_ = [("type", U), ("next", P), ("flags", U), ("family", U), ("index", U)]


class StubTest(unittest.TestCase):
    def test_manifest(self):
        path = r"C:\test dir\m2rg_icd.dll"
        self.assertEqual(build_manifest(load_manifest(), path), {
            "file_format_version": "1.0.0",
            "ICD": {"api_version": "1.4.357", "library_path": path}})
        for name in ("geometryShader", "shaderCullDistance", "robustBufferAccess2",
                     "nullDescriptor", "VK_EXT_depth_clip_enable"):
            data = load_manifest()
            if name.startswith("VK_"):
                data["declared"]["extensions"].append(name)
            else:
                for group in data["declared"]["features"].values():
                    if name in group:
                        group[name] = True
            with self.assertRaises(ValueError):
                build_manifest(data)

    def test_stub(self):
        cc = shutil.which("cc") or shutil.which("gcc")
        if not cc or c.sizeof(P) != 8:
            self.skipTest("requires a C compiler and 64-bit Python")
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / ("m2rg_icd.dll" if sys.platform == "win32" else "stub.so")
            flags = [] if sys.platform == "win32" else ["-fPIC"]
            subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-shared",
                            *flags, str(ROOT / "icd/m2rg_icd.c"), "-o", str(lib)], check=True)
            if sys.platform == "win32":
                # Unload the DLL before TemporaryDirectory removes it.
                subprocess.run([sys.executable, str(Path(__file__).resolve()), str(lib)],
                               cwd=ROOT, check=True)
            else:
                self.probe(lib)

    def probe(self, lib):
        dll = c.CDLL(str(lib))
        declared = load_manifest()["declared"]
        version = U(7)
        self.assertEqual(dll.vk_icdNegotiateLoaderICDInterfaceVersion(ref(version)), 0)
        self.assertEqual(version.value, 5)
        lookup = dll.vk_icdGetInstanceProcAddr
        lookup.argtypes, lookup.restype = [P, c.c_char_p], P
        instance = P()

        def proc(name, result, *args):
            address = lookup(instance, name.encode())
            self.assertTrue(address, name)
            return c.CFUNCTYPE(result, *args)(address)

        self.assertFalse(lookup(None, b"vkEnumeratePhysicalDevices"))
        self.assertEqual(proc("vkEnumerateInstanceVersion", U, P)(ref(version)), 0)
        self.assertEqual(version.value, (1 << 22) | (4 << 12) | 357)
        create = proc("vkCreateInstance", c.c_int, P, P, P)
        self.assertEqual(create(ref(InstanceCreateInfo(sType=1)), None, ref(instance)), 0)
        self.assertTrue(instance.value)
        try:
            count, gpu = U(), P()
            enum = proc("vkEnumeratePhysicalDevices", U, P, P, P)
            self.assertEqual(enum(instance, ref(count), None), 0)
            self.assertEqual(count.value, 1)
            self.assertEqual(enum(instance, ref(count), ref(gpu)), 0)
            self.assertTrue(gpu.value)
            props = (U * 206)()
            proc("vkGetPhysicalDeviceProperties", None, P, P)(gpu, props)
            self.assertEqual(props[0], version.value)
            for offset, field in [(4, "maxImageDimension2D"), (32, "maxPushConstantsSize"),
                                  (364, "maxFramebufferWidth"), (368, "maxFramebufferHeight"),
                                  (392, "maxColorAttachments")]:
                self.assertEqual(props[(296 + offset) // 4], declared["limits"][field])
            layers = proc("vkEnumerateDeviceLayerProperties", c.c_int, P, P, P)
            self.assertEqual(layers(gpu, ref(count), None), 0)
            self.assertEqual(count.value, 0)

            # Header is 16 bytes on both LP64 and LLP64.
            descriptor = (U * 28)(1000161002)
            wrapped = (U * 210)(1000059001)
            P.from_buffer(wrapped, 8).value = c.addressof(descriptor)
            proc("vkGetPhysicalDeviceProperties2", None, P, P)(gpu, wrapped)
            self.assertEqual(wrapped[4:], list(props))
            self.assertEqual(descriptor[4], declared["limits"]["maxUpdateAfterBindDescriptorsInAllPools"])
            self.assertEqual(descriptor[15],
                             declared["limits"]["maxPerStageDescriptorUpdateAfterBindSampledImages"])
            for offset, key in [(376, "framebufferColorSampleCounts"),
                                (380, "framebufferDepthSampleCounts")]:
                self.assertEqual(props[(296 + offset) // 4], sum(declared["msaa"][key]))

            for suffix, size, stype, args in [
                ("MemoryProperties", 520, 1000059006, ()),
                ("FormatProperties", 12, 1000059002, (37,)),
                ("ImageFormatProperties", 32, 1000059003, (37, 1, 0, 4, 0)),
            ]:
                image = suffix == "ImageFormatProperties"
                for v2 in (False, True):
                    name = "vkGetPhysicalDevice" + suffix + ("2" if v2 else "")
                    offset = 16 if v2 else 0
                    buf = (c.c_ubyte * (offset + size + 8))()
                    c.memset(buf, 0xff, c.sizeof(buf))
                    unknown = (U * 6)(0xffffffff, 0, 0, 0, 123)
                    if v2:
                        U.from_buffer(buf).value = stype
                        P.from_buffer(buf, 8).value = c.addressof(unknown)
                    header = buf[:offset]
                    inputs = args
                    types = [U] * len(args)
                    if image and v2:
                        inputs = ((U * 10)(1000059004, 0, 0, 0, *args),)
                        types = [P]
                    query = proc(name, c.c_int if image else None, P, *types, P)
                    self.assertEqual(query(gpu, *inputs, buf), 0 if image else None)
                    self.assertEqual(buf[:offset], header)
                    self.assertEqual(unknown[4], 123)
                    # Virtual heap and RGBA8 support now allow initialization.
                    words = (U * (size // 4)).from_buffer(buf, offset)
                    if image:
                        self.assertEqual(words[:3], [16384, 16384, 1])
                        self.assertEqual(words[5], 7)
                    elif suffix == "MemoryProperties":
                        self.assertEqual((words[0], words[1], words[65]), (3, 7, 1))
                    else:
                        self.assertEqual(words[1] & 0x81, 0x81)
                    self.assertEqual(buf[-8:], [255] * 8)

            # Measured: 4 families, queueCount 1 each.
            families = declared["queue_families"]["graphics_compute_transfer_count"]
            family2 = proc("vkGetPhysicalDeviceQueueFamilyProperties2", None, P, P, P)
            family2(gpu, ref(count), None)
            self.assertEqual(count.value, families)
            rows = ((U * 10) * families)()
            for row in rows:
                row[0] = 1000059005
            family2(gpu, ref(count), rows)
            for row in rows:
                self.assertEqual(row[:6], [1000059005, 0, 0, 0, 7, 1])
            count.value = 1
            queue = QueueFamilyProperties()
            proc("vkGetPhysicalDeviceQueueFamilyProperties", None, P, P, P)(
                gpu, ref(count), ref(queue))
            self.assertEqual((count.value, queue.queueFlags, queue.queueCount), (1, 7, 1))
            bits = Features()
            proc("vkGetPhysicalDeviceFeatures", None, P, P)(gpu, bits)
            self.assertEqual((bits[4], bits[38]), (0, 0))
            # Vulkan 1.0 ABI slots, independent of the stub header.
            slots = {
                0: "robustBufferAccess", 1: "fullDrawIndexUint32", 2: "imageCubeArray",
                3: "independentBlend", 4: "geometryShader", 5: "tessellationShader",
                6: "sampleRateShading", 7: "dualSrcBlend", 8: "logicOp",
                9: "multiDrawIndirect", 10: "drawIndirectFirstInstance", 11: "depthClamp",
                12: "depthBiasClamp", 13: "fillModeNonSolid", 14: "depthBounds",
                15: "wideLines", 16: "largePoints", 17: "alphaToOne",
                18: "multiViewport", 19: "samplerAnisotropy",
                20: "textureCompressionETC2", 21: "textureCompressionASTC_LDR",
                22: "textureCompressionBC", 23: "occlusionQueryPrecise",
                24: "pipelineStatisticsQuery",
                25: "vertexPipelineStoresAndAtomics", 26: "fragmentStoresAndAtomics",
                27: "shaderTessellationAndGeometryPointSize",
                28: "shaderImageGatherExtended",
                29: "shaderStorageImageExtendedFormats",
                30: "shaderStorageImageMultisample",
                31: "shaderStorageImageReadWithoutFormat",
                32: "shaderStorageImageWriteWithoutFormat",
                33: "shaderUniformBufferArrayDynamicIndexing",
                34: "shaderSampledImageArrayDynamicIndexing",
                35: "shaderStorageBufferArrayDynamicIndexing",
                36: "shaderStorageImageArrayDynamicIndexing",
                37: "shaderClipDistance", 38: "shaderCullDistance", 39: "shaderFloat64",
                40: "shaderInt64", 41: "shaderInt16", 42: "shaderResourceResidency",
                43: "shaderResourceMinLod", 44: "sparseBinding",
                45: "sparseResidencyBuffer", 46: "sparseResidencyImage2D",
                47: "sparseResidencyImage3D", 48: "sparseResidency2Samples",
                49: "sparseResidency4Samples", 50: "sparseResidency8Samples",
                51: "sparseResidency16Samples", 52: "sparseResidencyAliased",
                53: "variableMultisampleRate", 54: "inheritedQueries",
            }
            core = declared["features"]["VkPhysicalDeviceFeatures"]
            self.assertCountEqual(slots.values(), core.keys())
            self.assertEqual(list(bits), [core.get(slots.get(i), False) for i in range(55)])
            robust = Robustness(1000286000, None, 1, 0, 1)
            chain = Features2(1000059000, c.addressof(robust))
            proc("vkGetPhysicalDeviceFeatures2", None, P, P)(gpu, ref(chain))
            self.assertEqual(list(chain.features), list(bits))
            self.assertEqual((robust.buffer, robust.image, robust.null), (0, 1, 0))
            exts = proc("vkEnumerateDeviceExtensionProperties", U, P, P, P, P)
            self.assertEqual(exts(gpu, None, ref(count), ref(Extension())), 5)
            self.assertEqual(exts(gpu, None, ref(count), None), 0)
            table = (Extension * count.value)()
            self.assertEqual(exts(gpu, None, ref(count), table), 0)
            self.assertCountEqual([e.name.decode() for e in table], declared["extensions"])

            device = P()
            priority = c.c_float(1)
            q = DeviceQueueCreateInfo(sType=2, queueCount=1, pQueuePriorities=c.addressof(priority))
            info = DeviceCreateInfo(sType=3, queueCreateInfoCount=1, pQueueCreateInfos=c.addressof(q),
                                    pEnabledFeatures=c.addressof(bits))
            make = proc("vkCreateDevice", c.c_int, P, P, P, P)
            bits[4] = 1
            self.assertEqual(make(gpu, ref(info), None, ref(device)), -8)
            bits[4] = 0
            name = c.c_char_p(b"VK_EXT_depth_clip_enable")
            info.enabledExtensionCount, info.ppEnabledExtensionNames = 1, c.addressof(name)
            self.assertEqual(make(gpu, ref(info), None, ref(device)), -7)
            name.value = b"VK_EXT_robustness2"
            info.pNext = c.addressof(robust)
            robust.null = 1
            self.assertEqual(make(gpu, ref(info), None, ref(device)), -8)
            robust.null = 0
            requests = (DeviceQueueCreateInfo * 2)(q, q)
            info.queueCreateInfoCount, info.pQueueCreateInfos = 2, c.addressof(requests)
            self.assertEqual(make(gpu, ref(info), None, ref(device)), -3)
            requests[1].queueFamilyIndex = families
            self.assertEqual(make(gpu, ref(info), None, ref(device)), -3)
            requests[1].queueFamilyIndex = families - 1
            self.assertEqual(make(gpu, ref(info), None, ref(device)), 0)
            get = proc("vkGetDeviceProcAddr", P, P, c.c_char_p)
            self.assertTrue(get(device, b"vkQueueSubmit"))  # Immediate completion stub
            self.assertFalse(get(device, b"vkGetPhysicalDeviceProperties2"))

            def device_proc(name, result, *args):
                address = get(device, name.encode())
                self.assertTrue(address)
                self.assertEqual(address, lookup(instance, name.encode()))
                self.assertFalse(lookup(None, name.encode()))
                return c.CFUNCTYPE(result, *args)(address)

            fetch = device_proc("vkGetDeviceQueue", None, P, U, U, P)
            fetch2 = device_proc("vkGetDeviceQueue2", None, P, P, P)
            first, other = P(), P()
            fetch(device, 0, 0, ref(first))
            self.assertTrue(first.value)
            self.assertEqual(U.from_address(first.value).value, 0x01CDC0DE)
            qi = QueueInfo2(1000145003)
            fetch2(device, ref(qi), ref(other))
            self.assertEqual(first.value, other.value)
            self.assertEqual(device_proc("vkQueueWaitIdle", c.c_int, P)(first), 0)
            self.assertEqual(device_proc("vkDeviceWaitIdle", c.c_int, P)(device), 0)
            fetch(device, families - 1, 0, ref(other))
            self.assertTrue(other.value)
            self.assertNotEqual(first.value, other.value)
            qi.flags = 1
            fetch2(device, ref(qi), ref(other))
            self.assertIsNone(other.value)
            for family, index in [(1, 0), (families, 0), (0, 1)]:
                other.value = first.value
                fetch(device, family, index, ref(other))
                self.assertIsNone(other.value)
            destroy = get(device, b"vkDestroyDevice")
            self.assertTrue(destroy)
            c.CFUNCTYPE(None, P, P)(destroy)(device, None)
        finally:
            proc("vkDestroyInstance", None, P, P)(instance, None)


if __name__ == "__main__":
    StubTest().probe(Path(sys.argv[1]).resolve())
    print("ICD direct probe passed")
