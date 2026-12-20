"""x64 ABI integration tests for the recording ICD, independent of SDK headers."""
import ctypes as c
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
U, H, P, ref, addr = c.c_uint32, c.c_uint64, c.c_void_p, c.byref, c.addressof


def info(stype, layout="", *values, next_node=None):
    """LP64/LLP64, with automatic C padding. u = uint32, h = uint64, p = pointer."""
    types = {"u": U, "h": H, "p": P}

    class Info(c.Structure):
        _fields_ = [("stype", U), ("next", P)] + [
            ("field%d" % i, types[k]) for i, k in enumerate(layout)]

    return Info(stype, addr(next_node) if next_node is not None else None, *values)


GLOBAL = """
vkCreateInstance vkEnumerateInstanceExtensionProperties vkEnumerateInstanceLayerProperties
vkEnumerateInstanceVersion vkGetInstanceProcAddr""".split()
INSTANCE = """
vkCreateDebugUtilsMessengerEXT vkCreateWin32SurfaceKHR vkDestroyDebugUtilsMessengerEXT
vkDestroyInstance vkDestroySurfaceKHR vkSubmitDebugUtilsMessageEXT
vkEnumeratePhysicalDeviceGroups vkEnumeratePhysicalDeviceGroupsKHR""".split()
PHYSICAL = """
vkCreateDevice vkEnumerateDeviceExtensionProperties vkEnumerateDeviceLayerProperties
vkEnumeratePhysicalDevices vkGetPhysicalDeviceExternalSemaphoreProperties
vkGetPhysicalDeviceExternalSemaphorePropertiesKHR vkGetPhysicalDeviceFeatures
vkGetPhysicalDeviceFeatures2 vkGetPhysicalDeviceFeatures2KHR vkGetPhysicalDeviceFormatProperties
vkGetPhysicalDeviceFormatProperties2 vkGetPhysicalDeviceFormatProperties2KHR
vkGetPhysicalDeviceImageFormatProperties vkGetPhysicalDeviceImageFormatProperties2
vkGetPhysicalDeviceImageFormatProperties2KHR vkGetPhysicalDeviceMemoryProperties
vkGetPhysicalDeviceMemoryProperties2 vkGetPhysicalDeviceMemoryProperties2KHR
vkGetPhysicalDeviceProperties vkGetPhysicalDeviceProperties2 vkGetPhysicalDeviceProperties2KHR
vkGetPhysicalDeviceQueueFamilyProperties vkGetPhysicalDeviceQueueFamilyProperties2
vkGetPhysicalDeviceQueueFamilyProperties2KHR vkGetPhysicalDeviceSparseImageFormatProperties
vkGetPhysicalDeviceSparseImageFormatProperties2 vkGetPhysicalDeviceSparseImageFormatProperties2KHR
vkGetPhysicalDeviceSurfaceCapabilities2KHR vkGetPhysicalDeviceSurfaceCapabilitiesKHR
vkGetPhysicalDeviceSurfaceFormats2KHR vkGetPhysicalDeviceSurfaceFormatsKHR
vkGetPhysicalDeviceSurfacePresentModesKHR vkGetPhysicalDeviceSurfaceSupportKHR
vkGetPhysicalDeviceWin32PresentationSupportKHR
vkGetPhysicalDeviceExternalBufferProperties vkGetPhysicalDeviceExternalBufferPropertiesKHR
vkGetPhysicalDeviceExternalFenceProperties vkGetPhysicalDeviceExternalFencePropertiesKHR
vkGetPhysicalDevicePresentRectanglesKHR vkGetPhysicalDeviceToolProperties
vkGetPhysicalDeviceToolPropertiesEXT
vkGetPhysicalDeviceCalibrateableTimeDomainsEXT
vkGetPhysicalDeviceCalibrateableTimeDomainsKHR
vkGetPhysicalDeviceMultisamplePropertiesEXT""".split()
DEVICE = """
vkAcquireNextImage2KHR vkAcquireNextImageKHR vkAllocateCommandBuffers vkAllocateDescriptorSets
vkAllocateMemory vkBeginCommandBuffer vkBindBufferMemory vkBindBufferMemory2 vkBindBufferMemory2KHR
vkBindImageMemory vkBindImageMemory2 vkBindImageMemory2KHR vkCmdBeginDebugUtilsLabelEXT
vkCmdBeginQuery vkCmdBeginRenderPass vkCmdBeginRenderPass2 vkCmdBeginRenderPass2KHR
vkCmdBeginRendering vkCmdBeginRenderingKHR vkCmdBindDescriptorSets vkCmdBindDescriptorSets2
vkCmdBindDescriptorSets2KHR vkCmdBindIndexBuffer vkCmdBindIndexBuffer2 vkCmdBindIndexBuffer2KHR
vkCmdBindPipeline vkCmdBindVertexBuffers vkCmdBindVertexBuffers2 vkCmdBindVertexBuffers2EXT
vkCmdBlitImage vkCmdBlitImage2 vkCmdBlitImage2KHR vkCmdClearAttachments vkCmdClearColorImage
vkCmdClearDepthStencilImage vkCmdCopyBuffer vkCmdCopyBuffer2 vkCmdCopyBuffer2KHR
vkCmdCopyBufferToImage vkCmdCopyBufferToImage2 vkCmdCopyBufferToImage2KHR vkCmdCopyImage
vkCmdCopyImage2 vkCmdCopyImage2KHR vkCmdCopyImageToBuffer vkCmdCopyImageToBuffer2
vkCmdCopyImageToBuffer2KHR vkCmdCopyQueryPoolResults vkCmdDispatch vkCmdDispatchIndirect vkCmdDraw
vkCmdDrawIndexed vkCmdDrawIndexedIndirect vkCmdDrawIndexedIndirectCount
vkCmdDrawIndexedIndirectCountKHR vkCmdDrawIndirect vkCmdDrawIndirectCount vkCmdDrawIndirectCountKHR
vkCmdEndDebugUtilsLabelEXT vkCmdEndQuery vkCmdEndRenderPass vkCmdEndRenderPass2
vkCmdEndRenderPass2KHR vkCmdEndRendering vkCmdEndRenderingKHR vkCmdExecuteCommands vkCmdFillBuffer
vkCmdInsertDebugUtilsLabelEXT vkCmdNextSubpass vkCmdNextSubpass2 vkCmdNextSubpass2KHR
vkCmdPipelineBarrier vkCmdPipelineBarrier2 vkCmdPipelineBarrier2KHR vkCmdPushConstants
vkCmdPushConstants2 vkCmdPushConstants2KHR vkCmdResetEvent vkCmdResetEvent2 vkCmdResetEvent2KHR
vkCmdResetQueryPool vkCmdResolveImage vkCmdResolveImage2 vkCmdResolveImage2KHR
vkCmdSetBlendConstants vkCmdSetCullMode vkCmdSetCullModeEXT vkCmdSetDepthBias
vkCmdSetDepthBiasEnable vkCmdSetDepthBiasEnableEXT vkCmdSetDepthBounds vkCmdSetDepthBoundsTestEnable
vkCmdSetDepthBoundsTestEnableEXT vkCmdSetDepthCompareOp vkCmdSetDepthCompareOpEXT
vkCmdSetDepthTestEnable vkCmdSetDepthTestEnableEXT vkCmdSetDepthWriteEnable
vkCmdSetDepthWriteEnableEXT vkCmdSetEvent vkCmdSetEvent2 vkCmdSetEvent2KHR vkCmdSetFrontFace
vkCmdSetFrontFaceEXT vkCmdSetLineWidth vkCmdSetPrimitiveRestartEnable
vkCmdSetPrimitiveRestartEnableEXT vkCmdSetPrimitiveTopology vkCmdSetPrimitiveTopologyEXT
vkCmdSetRasterizerDiscardEnable vkCmdSetRasterizerDiscardEnableEXT vkCmdSetScissor
vkCmdSetScissorWithCount vkCmdSetScissorWithCountEXT vkCmdSetStencilCompareMask vkCmdSetStencilOp
vkCmdSetStencilOpEXT vkCmdSetStencilReference vkCmdSetStencilTestEnable vkCmdSetStencilTestEnableEXT
vkCmdSetStencilWriteMask vkCmdSetViewport vkCmdSetViewportWithCount vkCmdSetViewportWithCountEXT
vkCmdUpdateBuffer vkCmdWaitEvents vkCmdWaitEvents2 vkCmdWaitEvents2KHR vkCmdWriteTimestamp
vkCmdWriteTimestamp2 vkCmdWriteTimestamp2KHR vkCreateBuffer vkCreateBufferView vkCreateCommandPool
vkCreateComputePipelines vkCreateDescriptorPool vkCreateDescriptorSetLayout
vkCreateDescriptorUpdateTemplate vkCreateDescriptorUpdateTemplateKHR vkCreateEvent vkCreateFence
vkCreateFramebuffer vkCreateGraphicsPipelines vkCreateImage vkCreateImageView vkCreatePipelineCache
vkCreatePipelineLayout vkCreateQueryPool vkCreateRenderPass vkCreateRenderPass2
vkCreateRenderPass2KHR vkCreateSampler vkCreateSemaphore vkCreateShaderModule vkCreateSwapchainKHR
vkDestroyBuffer vkDestroyBufferView vkDestroyCommandPool vkDestroyDescriptorPool
vkDestroyDescriptorSetLayout vkDestroyDescriptorUpdateTemplate vkDestroyDescriptorUpdateTemplateKHR
vkDestroyDevice vkDestroyEvent vkDestroyFence vkDestroyFramebuffer vkDestroyImage vkDestroyImageView
vkDestroyPipeline vkDestroyPipelineCache vkDestroyPipelineLayout vkDestroyQueryPool
vkDestroyRenderPass vkDestroySampler vkDestroySemaphore vkDestroyShaderModule vkDestroySwapchainKHR
vkDeviceWaitIdle vkEndCommandBuffer vkFlushMappedMemoryRanges vkFreeCommandBuffers
vkFreeDescriptorSets vkFreeMemory vkGetBufferDeviceAddress vkGetBufferDeviceAddressKHR
vkGetBufferMemoryRequirements vkGetBufferMemoryRequirements2 vkGetBufferMemoryRequirements2KHR
vkGetDescriptorSetLayoutSupport vkGetDescriptorSetLayoutSupportKHR
vkGetDeviceBufferMemoryRequirements vkGetDeviceBufferMemoryRequirementsKHR
vkGetDeviceImageMemoryRequirements vkGetDeviceImageMemoryRequirementsKHR vkGetDeviceMemoryCommitment
vkGetDeviceProcAddr vkGetDeviceQueue vkGetDeviceQueue2 vkGetEventStatus vkGetFenceStatus
vkGetImageMemoryRequirements vkGetImageMemoryRequirements2 vkGetImageMemoryRequirements2KHR
vkGetDeviceImageSubresourceLayout vkGetDeviceImageSubresourceLayoutKHR
vkGetImageSparseMemoryRequirements vkGetImageSparseMemoryRequirements2
vkGetImageSparseMemoryRequirements2KHR vkGetImageSubresourceLayout vkGetPipelineCacheData
vkGetQueryPoolResults vkGetRenderAreaGranularity vkGetSemaphoreCounterValue
vkGetSemaphoreCounterValueKHR vkGetSwapchainImagesKHR vkInvalidateMappedMemoryRanges vkMapMemory
vkMergePipelineCaches vkQueueBeginDebugUtilsLabelEXT vkQueueBindSparse vkQueueEndDebugUtilsLabelEXT
vkQueueInsertDebugUtilsLabelEXT vkQueuePresentKHR vkQueueSubmit vkQueueSubmit2 vkQueueSubmit2KHR
vkQueueWaitIdle vkResetCommandBuffer vkResetCommandPool vkResetDescriptorPool vkResetEvent
vkResetFences vkResetQueryPool vkResetQueryPoolEXT vkSetDebugUtilsObjectNameEXT
vkSetDebugUtilsObjectTagEXT vkSetEvent vkSignalSemaphore vkSignalSemaphoreKHR vkUnmapMemory
vkUpdateDescriptorSetWithTemplate vkUpdateDescriptorSetWithTemplateKHR vkUpdateDescriptorSets
vkWaitForFences vkWaitSemaphores vkWaitSemaphoresKHR
vkCmdDispatchBase vkCmdPushDescriptorSet2KHR vkCmdPushDescriptorSetKHR
vkCmdPushDescriptorSetWithTemplate2KHR vkCmdPushDescriptorSetWithTemplateKHR
vkCmdSetAlphaToCoverageEnableEXT vkCmdSetAlphaToOneEnableEXT vkCmdSetColorBlendEnableEXT
vkCmdSetColorBlendEquationEXT vkCmdSetColorWriteMaskEXT
vkCmdSetConservativeRasterizationModeEXT vkCmdSetDepthBias2EXT vkCmdSetDepthClampEnableEXT
vkCmdSetDepthClipEnableEXT vkCmdSetDeviceMask vkCmdSetDeviceMaskKHR
vkCmdSetExtraPrimitiveOverestimationSizeEXT vkCmdSetLineRasterizationModeEXT
vkCmdSetLineStippleEnableEXT vkCmdSetLogicOpEnableEXT vkCmdSetPolygonModeEXT
vkCmdSetRasterizationSamplesEXT vkCmdSetSampleLocationsEnableEXT vkCmdSetSampleMaskEXT
vkCmdSetTessellationDomainOriginEXT vkCreatePrivateDataSlot vkCreatePrivateDataSlotEXT
vkCreateSamplerYcbcrConversion vkCreateSamplerYcbcrConversionKHR vkDestroyPrivateDataSlot
vkDestroyPrivateDataSlotEXT vkDestroySamplerYcbcrConversion
vkDestroySamplerYcbcrConversionKHR vkGetBufferOpaqueCaptureAddress
vkGetBufferOpaqueCaptureAddressKHR vkGetDeviceGroupPresentCapabilitiesKHR
vkGetDeviceGroupSurfacePresentModesKHR vkGetDeviceMemoryOpaqueCaptureAddress
vkGetDeviceMemoryOpaqueCaptureAddressKHR vkGetPrivateData vkGetPrivateDataEXT
vkGetSwapchainStatusKHR vkReleaseSwapchainImagesEXT vkReleaseSwapchainImagesKHR
vkSetPrivateData vkSetPrivateDataEXT vkTrimCommandPool vkTrimCommandPoolKHR
vkGetBufferDeviceAddressEXT vkCmdDispatchBaseKHR vkCmdSetLineStippleEXT
vkCmdSetLineStippleKHR vkCmdSetPatchControlPointsEXT vkCmdSetLogicOpEXT
vkCmdSetRasterizationStreamEXT vkCmdSetProvokingVertexModeEXT
vkCmdSetDepthClipNegativeOneToOneEXT vkCmdSetViewportWScalingEnableNV
vkCmdSetViewportSwizzleNV vkCmdSetCoverageToColorEnableNV
vkCmdSetCoverageToColorLocationNV vkCmdSetCoverageModulationModeNV
vkCmdSetCoverageModulationTableEnableNV vkCmdSetCoverageModulationTableNV
vkCmdSetShadingRateImageEnableNV vkCmdSetRepresentativeFragmentTestEnableNV
vkCmdSetCoverageReductionModeNV vkCmdSetColorBlendAdvancedEXT
vkCmdSetSampleLocationsEXT vkCmdSetRenderingAttachmentLocationsKHR
vkCmdSetRenderingInputAttachmentIndicesKHR vkCmdSetDescriptorBufferOffsets2EXT
vkCmdBindDescriptorBufferEmbeddedSamplers2EXT vkDebugMarkerSetObjectTagEXT
vkDebugMarkerSetObjectNameEXT vkCmdDebugMarkerBeginEXT vkCmdDebugMarkerEndEXT
vkCmdDebugMarkerInsertEXT vkGetCalibratedTimestampsKHR vkGetCalibratedTimestampsEXT
vkWaitForPresentKHR vkWaitForPresent2KHR vkSetHdrMetadataEXT
vkGetRefreshCycleDurationGOOGLE vkGetPastPresentationTimingGOOGLE
vkCreateDeferredOperationKHR vkDestroyDeferredOperationKHR
vkGetDeferredOperationMaxConcurrencyKHR vkGetDeferredOperationResultKHR
vkDeferredOperationJoinKHR vkGetDeviceGroupPeerMemoryFeaturesKHR
vkGetDeviceImageSparseMemoryRequirements vkGetDeviceImageSparseMemoryRequirementsKHR
vkGetRenderingAreaGranularityKHR
vkGetImageSubresourceLayout2KHR vkGetImageSubresourceLayout2EXT
vkGetMemoryHostPointerPropertiesEXT vkCopyMemoryToImageEXT vkCopyImageToMemoryEXT
vkCopyImageToImageEXT vkTransitionImageLayoutEXT vkMapMemory2KHR
vkUnmapMemory2KHR""".split()


@unittest.skipUnless(shutil.which("cc") and sys.platform != "win32" and c.sizeof(P) == 8,
                     "requires POSIX cc and x64 ABI")
class DeviceFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        path = Path(tmp.name) / "device.so"
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-shared",
                        "-fPIC", str(ROOT / "icd/m2rg_icd.c"), "-o", str(path)], check=True)
        cls.lib = c.CDLL(str(path))

    def call(self, name, *args, result=0):
        fn = getattr(self.lib, "vk" + name)
        fn.argtypes = [U if isinstance(x, int) else H if isinstance(x, H) else P for x in args]
        fn.restype = None if result is None else c.c_int32
        self.assertEqual(fn(*args), result, name)

    def void(self, *args):
        self.call(*args, result=None)

    def create(self, name, ci=None, owner=None):
        owner = self.device if owner is None else owner
        handle = H()
        self.call("Create" + name, owner, ref(ci) if ci is not None else None, None, ref(handle))
        self.assertTrue(handle.value)
        self.addCleanup(self.void, "Destroy" + name.replace("Win32", ""), owner, handle, None)
        return handle

    def setUp(self):
        self.instance, self.gpu, self.device, self.queue = P(), P(), P(), P()
        count = U()
        self.call("EnumerateInstanceExtensionProperties", None, ref(count), None)
        self.assertEqual(count.value, 12)
        names = (c.c_char_p * 4)(b"VK_KHR_surface", b"VK_KHR_win32_surface",
                                 b"VK_KHR_get_surface_capabilities2", b"VK_EXT_debug_utils")
        ci = info(1, "upupup", 0, None, 0, None, 4, addr(names))
        self.call("CreateInstance", ref(ci), P(1), ref(self.instance))
        self.addCleanup(self.void, "DestroyInstance", self.instance, None)
        self.call("EnumeratePhysicalDevices", self.instance, ref(count), ref(self.gpu))
        nodes = []
        chain = None
        # Measured M2/MoltenVK feature bits (profile 2026-12-19).
        for stype, size, enabled in [
                (49, 12, {0, 1, 2, 3, 4, 7, 8, 10, 11}),
                (51, 47, set(range(47)) - {1, 5, 6, 30, 39, 40, 43}),
                (53, 15, set(range(15))),
                (55, 21, set(range(21)) - {5, 7, 8, 9, 10, 17}),
                (1000470000, 1, {0}), (1000545000, 1, {0}), (1000546000, 1, None),
                (1000286000, 3, {1}), (1000546001, 3, None), (999999, 4, None)]:
            node = (U * (5 + size))(stype, 0, 0, 0, *([77] * (size + 1)))
            P.from_buffer(node, 8).value = addr(chain) if chain is not None else None
            nodes.append((node, size, enabled))
            chain = node
        features = info(1000059000, "u" * 55, next_node=chain)
        self.void("GetPhysicalDeviceFeatures2", self.gpu, ref(features))
        for node, size, enabled in nodes:
            expected = [77] * size if enabled is None else [i in enabled for i in range(size)]
            self.assertEqual(node[4:], expected + [77], node[0])
        priorities = (c.c_float * 1)(1)
        queues = info(2, "uuup", 0, 0, 1, addr(priorities))
        exts = (c.c_char_p * 1)(b"VK_KHR_swapchain")
        device = info(3, "uupupupp", 0, 1, addr(queues), 0, None, 1, addr(exts), None,
                      next_node=features)
        nodes[1][0][5] = 1  # drawIndirectCount is absent
        self.call("CreateDevice", self.gpu, ref(device), None, ref(self.device), result=-8)
        nodes[1][0][5] = 0
        self.call("CreateDevice", self.gpu, ref(device), P(1), ref(self.device))
        self.addCleanup(self.void, "DestroyDevice", self.device, None)
        self.void("GetDeviceQueue", self.device, 0, 0, ref(self.queue))
        second = P()
        self.void("GetDeviceQueue2", self.device, ref(info(1000145003, "uuu", 0, 0, 0)), ref(second))
        self.assertEqual(second.value, self.queue.value)

    def command_buffer(self):
        pool = self.create("CommandPool", info(39, "uu", 2, 0))
        cb = P()
        self.call("AllocateCommandBuffers", self.device, ref(info(40, "huu", pool, 0, 1)), ref(cb))
        self.addCleanup(self.void, "FreeCommandBuffers", self.device, pool, 1, ref(cb))
        self.assertEqual(U.from_address(cb.value).value, 0x01CDC0DE)
        self.call("BeginCommandBuffer", cb, ref(info(42, "up")))
        return cb

    def descriptor_set_layout(self):
        """Set 0: binding 0 uniform buffer, binding 1 combined sampler."""
        class Binding(c.Structure):
            _fields_ = [("binding", U), ("type", U), ("count", U),
                        ("stage", U), ("samplers", P)]
        bindings = (Binding * 2)(Binding(0, 6, 1, 1, None),
                                 Binding(1, 1, 1, 16, None))
        return self.create("DescriptorSetLayout",
                           info(32, "uup", 0, 2, addr(bindings)))

    def pipeline_layout(self, set_layout):
        sets = (H * 1)(set_layout.value)
        return self.create("PipelineLayout",
                           info(30, "uupup", 0, 1, addr(sets), 0, None))

    def render_pass(self, depth=False):
        attachments = (U * 18)(0, 44, 1, 0, 0, 0, 0, 0, 2,
                               0, 126, 1, 0, 0, 0, 0, 0, 3)
        return self.create("RenderPass", info(
            38, "uupupup", 0, 2 if depth else 1, addr(attachments),
            0, None, 0, None))

    def shader_modules(self, spirvs):
        shaders = []
        for spv in spirvs:
            code = (U * (len(spv) // 4)).from_buffer_copy(spv)
            handle = H()
            self.call("CreateShaderModule", self.device,
                      ref(info(16, "uhp", 0, len(spv), addr(code))),
                      None, ref(handle))
            self.addCleanup(self.void, "DestroyShaderModule",
                            self.device, handle, None)
            shaders.append(handle)
        return shaders

    def graphics_pipeline(self, stride, layout, render_pass, shaders):
        stage = type(info(18, "uuhpp"))
        stages = (stage * 2)(stage(18, None, 0, 1, shaders[0]),
                              stage(18, None, 0, 16, shaders[1]))
        binding = (U * 3)(0, stride, 0)
        vertex = info(19, "uupup", 0, 1, addr(binding))
        fields = [0] * 13
        fields[8] = layout.value if layout else 0        # layout @104
        fields[9] = render_pass.value if render_pass else 0
        graphics = info(28, "uupp" + "h" * 13, 0, 2, addr(stages),
                        addr(vertex), *fields)
        pipeline = H()
        self.call("CreateGraphicsPipelines", self.device, H(0), 1,
                  ref(graphics), None, ref(pipeline))
        self.addCleanup(self.void, "DestroyPipeline",
                        self.device, pipeline, None)
        return pipeline


class DeviceTest(DeviceFixture):
    def test_proc_addresses(self):
        instance = self.lib.vk_icdGetInstanceProcAddr
        physical = self.lib.vk_icdGetPhysicalDeviceProcAddr
        device = self.lib.vkGetDeviceProcAddr
        for fn in (instance, physical, device, self.lib.vkGetInstanceProcAddr):
            fn.argtypes, fn.restype = [P, c.c_char_p], P
        for name in GLOBAL + INSTANCE + PHYSICAL + DEVICE:
            key = name.encode()
            ptr = c.cast(getattr(self.lib, name), P).value
            self.assertEqual(instance(self.instance, key), ptr, name)
            self.assertEqual(self.lib.vkGetInstanceProcAddr(self.instance, key), ptr, name)
            self.assertEqual(instance(None, key), ptr if name in GLOBAL else None, name)
            self.assertEqual(device(self.device, key), ptr if name in DEVICE else None, name)
            self.assertEqual(physical(self.instance, key), ptr if name in PHYSICAL else None, name)
        for key in (b"m2rg_icd_debug_command_count", b"m2rg_icd_debug_recorded_bytes", b"vkUnknown"):
            self.assertFalse(instance(self.instance, key))

    def test_initialization(self):
        d, q = self.device, self.queue
        self.create("DebugUtilsMessengerEXT", owner=self.instance)
        mem, ptr = H(), P()
        self.call("AllocateMemory", d, ref(info(5, "hu", 1 << 33, 0)), None, ref(mem))
        self.addCleanup(self.void, "FreeMemory", d, mem, None)
        offset = H(1 << 32)
        self.call("MapMemory", d, mem, offset, H(4096), 0, ref(ptr))
        c.memset(ptr, 42, 4096)
        self.call("MapMemory", d, mem, offset, H(1), 0, ref(P()), result=-5)
        region = info(6, "hhh", mem, offset, 4096)
        self.call("FlushMappedMemoryRanges", d, 1, ref(region))
        self.call("InvalidateMappedMemoryRanges", d, 1, ref(region))
        self.void("UnmapMemory", d, mem)
        self.call("MapMemory", d, mem, H(1 << 33), H(1), 0, ref(ptr), result=-5)
        self.call("MapMemory", d, mem, offset, H(4096), 0, ref(ptr))
        self.assertEqual(c.c_ubyte.from_address(ptr.value).value, 42)
        self.void("UnmapMemory", d, mem)
        buf = self.create("Buffer", info(12, "uhuuup", 0, 1024, 0x20))
        image = self.create("Image", info(14, "u" * 13 + "pu", 0, 1, 37, 64, 64, 1, 1, 1, 1, 0, 4))
        req = (H * 3)()
        self.void("GetImageMemoryRequirements", d, image, req)
        self.assertEqual(req[:2], [16384, 256])
        self.assertEqual(req[2] & 0xffffffff, 7)
        self.call("BindBufferMemory", d, buf, mem, H(0))
        status = c.c_int(-1)
        node = info(1000545002, "p", addr(status))
        bind = info(1000157001, "hhh", image, mem, 4096, next_node=node)
        self.call("BindImageMemory2KHR", d, 1, ref(bind))
        self.assertEqual(status.value, 0)
        self.create("BufferView", info(13, "uhuhh", 0, buf, 37, 0, 1024))
        view = self.create("ImageView", info(15, "uh" + "u" * 11, 0, image, 1, 37))
        self.create("Sampler")
        layout = self.create("DescriptorSetLayout")
        pool = self.create("DescriptorPool", info(33, "uuup", 1, 1))
        ds = H()
        self.call("AllocateDescriptorSets", d, ref(info(34, "hup", pool, 1, addr(layout))), ref(ds))
        self.addCleanup(self.call, "FreeDescriptorSets", d, pool, 1, ref(ds))
        write = info(35, "huuuuppp", ds, 0, 0, 1, 2)
        self.void("UpdateDescriptorSets", d, 1, ref(write), 0, None)
        code = (U * 5)(0x07230203, 0x10000, 0, 1, 0)
        self.create("ShaderModule", info(16, "uhp", 0, c.sizeof(code), addr(code)))
        self.create("PipelineLayout")
        cache = self.create("PipelineCache")
        pipeline = H()
        self.call("CreateGraphicsPipelines", d, cache, 1, ref(info(28, "u" * 40)), None, ref(pipeline))
        self.addCleanup(self.void, "DestroyPipeline", d, pipeline, None)
        cb = self.command_buffer()
        attachment = info(1000044001, "huuhuuu" + "u" * 4, view)
        rendering = info(1000044000, "u" * 8 + "ppp", 0, 0, 0, 64, 64, 1, 0, 1, addr(attachment))
        self.void("CmdBeginRenderingKHR", cb, ref(rendering))
        self.void("CmdBindPipeline", cb, 0, pipeline)
        self.void("CmdDraw", cb, 3, 1, 0, 0)
        self.void("CmdEndRendering", cb)
        self.call("EndCommandBuffer", cb)
        self.assertEqual(self.lib.m2rg_icd_debug_command_count(cb), 4)
        self.assertEqual(self.lib.m2rg_icd_debug_recorded_bytes(cb), 32 + 72 + 72 + 12 + 16)
        fence = self.create("Fence", info(8, "u"))
        self.call("WaitForFences", d, 1, ref(fence), 1, H(-1), result=2)
        sem_type = info(1000207002, "uh", 1, 2)
        timeline = self.create("Semaphore", info(9, "u", next_node=sem_type))
        value = H(4)
        values = info(1000207003, "upup", 0, None, 1, addr(value))
        submit = info(4, "uppupup", 0, None, None, 1, addr(cb), 1, addr(timeline), next_node=values)
        self.call("QueueSubmit", q, 1, ref(submit), fence)
        self.call("WaitForFences", d, 1, ref(fence), 1, H(0))
        self.call("ResetFences", d, 1, ref(fence))
        self.call("GetSemaphoreCounterValueKHR", d, timeline, ref(value))
        self.assertEqual(value.value, 4)
        signal = info(1000314005, "hhhu", timeline, 6, 1, 0)
        command = info(1000314006, "pu", cb, 1)
        submit2 = info(1000314004, "uupupup", 0, 0, None, 1, addr(command), 1, addr(signal))
        self.call("QueueSubmit2KHR", q, 1, ref(submit2), fence)
        self.call("GetFenceStatus", d, fence)
        self.call("GetSemaphoreCounterValue", d, timeline, ref(value))
        self.assertEqual(value.value, 6)
        self.call("WaitSemaphoresKHR", d, ref(info(1000207004, "uupp", 0, 1, addr(timeline), addr(value))), H(0))
        surface = self.create("Win32SurfaceKHR", owner=self.instance)
        caps = (U * 13)()
        self.call("GetPhysicalDeviceSurfaceCapabilitiesKHR", self.gpu, surface, caps)
        self.assertEqual(caps[2:4], [1280, 1024])
        swap = self.create("SwapchainKHR", info(1000001000, "uh" + "u" * 9 + "puuuuh",
                                               0, surface, 3, 44, 0, 1280, 1024, 1, 16))
        n, images = U(3), (H * 3)()
        self.call("GetSwapchainImagesKHR", d, swap, ref(n), images)
        self.assertEqual(len(set(images)), 3)
        binary, index = self.create("Semaphore", info(9, "u")), U()
        self.call("AcquireNextImageKHR", d, swap, H(0), binary, H(0), ref(index))
        present = info(1000001001, "upuppp", 1, addr(binary), 1, addr(swap), addr(index))
        self.call("QueuePresentKHR", q, ref(present))
        self.call("QueuePresentKHR", q, ref(present), result=2)

    def test_stale_and_capacity(self):
        d = self.device
        old = H()
        self.call("CreateFence", d, ref(info(8, "u")), None, ref(old))
        self.void("DestroyFence", d, old, None)
        new = self.create("Fence", info(8, "u", 1))
        self.assertNotEqual(old.value, new.value)
        self.call("GetFenceStatus", d, old, result=-3)
        self.void("DestroyFence", d, old, None)
        self.call("GetFenceStatus", d, new)
        pool = self.create("CommandPool")
        out = (P * 257)()
        self.call("AllocateCommandBuffers", d, ref(info(40, "huu", pool, 0, 257)), out, result=-2)
        self.assertFalse(any(out))
        cb = self.command_buffer()
        self.void("CmdUpdateBuffer", cb, H(0), H(0), H(65536), (U * 16384)())
        self.call("EndCommandBuffer", cb, result=-2)
        self.assertEqual(self.lib.m2rg_icd_debug_recorded_bytes(cb), 0)
        self.call("ResetCommandBuffer", cb, 0)
        self.call("BeginCommandBuffer", cb, None)
        self.call("EndCommandBuffer", cb)

    def test_aggregates_and_formats(self):
        props = info(52, "u" * 200)
        core = info(1000059001, "u" * 206, next_node=props)
        self.void("GetPhysicalDeviceProperties2", self.gpu, ref(core))
        self.assertEqual(U.from_buffer(props, 604).value, 1 << 30)
        self.assertEqual(U.from_buffer(props, 648).value, 1_000_000)
        flags = info(1000360000, "hhh")
        fmt = info(1000059002, "uuu", next_node=flags)
        for code, required in [(0, 0), (44, 0x81), (126, 0x201), (146, 0x1001)]:
            self.void("GetPhysicalDeviceFormatProperties2KHR", self.gpu, code, ref(fmt))
            self.assertEqual(flags.field1, fmt.field1)
            self.assertEqual(flags.field1 & required, required)
            if not code:
                self.assertEqual(flags.field1, 0)
        # Unknown instance extensions are accepted and ignored
        # (virtual-ICD leniency; DXVK must not die at createInstance).
        unknown = (c.c_char_p * 1)(b"VK_UNKNOWN")
        ci = info(1, "upupup", 0, None, 0, None, 1, addr(unknown))
        extra = P()
        self.call("CreateInstance", ref(ci), None, ref(extra))
        self.assertTrue(extra.value)
        self.void("DestroyInstance", extra, None)

    def test_memory_windows_and_requirements(self):
        d, mem, ptr = self.device, H(), P()
        self.call("AllocateMemory", d, ref(info(5, "hu", 1 << 34, 1)), None, ref(mem))
        self.addCleanup(self.void, "FreeMemory", d, mem, None)
        base = 1 << 33
        self.call("MapMemory", d, mem, H(base), H(4096), 0, ref(ptr))
        c.memset(ptr, 37, 4096)
        self.call("FlushMappedMemoryRanges", d, 1, ref(info(6, "hhh", mem, base - 1, 2)), result=-5)
        self.void("UnmapMemory", d, mem)
        self.call("MapMemory", d, mem, H(base - 256), H(8192), 0, ref(ptr))
        self.assertEqual(c.string_at(ptr, 512), bytes(256) + bytes([37]) * 256)
        self.void("UnmapMemory", d, mem)
        self.call("MapMemory", d, mem, H(base), H(-1), 0, ref(ptr), result=-1)
        ci = info(12, "uhuuup", 0, 257, 0x20)
        buf = self.create("Buffer", ci)
        req = info(1000146003, "hhu")
        self.void("GetDeviceBufferMemoryRequirementsKHR", d, ref(info(1000413002, "p", addr(ci))), ref(req))
        self.assertEqual((req.field0, req.field1, req.field2), (512, 256, 7))
        self.call("BindBufferMemory", d, buf, mem, H(128), result=-3)
        self.call("BindBufferMemory2", d, 1, ref(info(1000157000, "hhh", buf, mem, 0)))
        address = self.lib.vkGetBufferDeviceAddressKHR
        address.argtypes, address.restype = [P, P], H
        self.assertTrue(address(d, ref(info(1000244001, "h", buf))))

    def test_sync_and_query(self):
        d = self.device
        event = self.create("Event")
        self.call("GetEventStatus", d, event, result=4)
        self.call("SetEvent", d, event)
        self.call("GetEventStatus", d, event, result=3)
        self.call("ResetEvent", d, event)
        pool = self.create("QueryPool")
        self.void("ResetQueryPool", d, pool, 0, 2)
        data = (H * 2)(33, 44)
        self.call("GetQueryPoolResults", d, pool, 0, 2, H(16), data, H(8), 1)
        self.assertEqual(data[:], [0, 0])
        sem_type = info(1000207002, "uh", 1, 7)
        sem = self.create("Semaphore", info(9, "u", next_node=sem_type))
        value = H(9)
        wait = info(1000207004, "uupp", 0, 1, addr(sem), addr(value))
        self.call("WaitSemaphores", d, ref(wait), H(0), result=2)
        self.call("SignalSemaphoreKHR", d, ref(info(1000207005, "hh", sem, value)))
        self.call("WaitSemaphores", d, ref(wait), H(0))

    def test_sparse_core_name_alias(self):
        """V-1: VKD3D resolves the core name, not only the KHR name."""
        get = self.lib.vkGetDeviceProcAddr
        get.argtypes, get.restype = [P, c.c_char_p], P
        core = get(self.device, b"vkGetDeviceImageSparseMemoryRequirements")
        self.assertEqual(core, c.cast(
            self.lib.vkGetDeviceImageSparseMemoryRequirements, P).value)
        for name in ("GetDeviceImageSparseMemoryRequirements",
                     "GetDeviceImageSparseMemoryRequirementsKHR"):
            count = U(7)
            self.void(name, self.device, None, ref(count), None)
            self.assertEqual(count.value, 0, name)

    def test_object_pool_rollback(self):
        # Exceed the shared non-dispatchable pool in one call. Partial
        # allocations must roll back and the next allocation must work.
        out = (H * 8193)()
        self.call("CreateComputePipelines", self.device, H(0), len(out), None, None, out, result=-2)
        self.assertFalse(any(out))
        self.create("Fence", info(8, "u"))


class WireTest(DeviceFixture):
    def setUp(self):
        import os
        import socket
        import threading
        from m2rg.protocol import Type
        from unittest.mock import patch

        try:
            listener = socket.create_server(("127.0.0.1", 0))
        except PermissionError as exc:
            self.skipTest("loopback denied: %s" % exc)
        self.addCleanup(listener.close)
        listener.settimeout(5)
        self.replies = [Type.PRESENT, Type.PRESENT]
        self.frames = []
        self.errors = []
        thread = threading.Thread(target=self.serve, args=(listener,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 6)
        with patch.dict(os.environ, M2RG_MAC_HOST="127.0.0.1",
                        M2RG_MAC_PORT=str(listener.getsockname()[1])):
            super().setUp()

    def serve(self, listener):
        from struct import pack, unpack
        from zlib import crc32
        from m2rg.protocol import Message, Type

        try:
            with listener.accept()[0] as conn:
                conn.settimeout(5)
                with conn.makefile("rb") as stream:
                    sequence = 0
                    while True:
                        prefix = stream.read(18)
                        magic, version, kind, seq, length = unpack("!4sBBQI", prefix)
                        self.assertEqual((magic, version, seq), (b"M2RG", 1, sequence + 1))
                        sequence = seq
                        self.assertLessEqual(length, 1024)
                        check = stream.read(4)
                        data = stream.read(length)
                        self.assertEqual(check, pack("!I", crc32(prefix + data)))
                        if kind == 1:
                            self.assertEqual(data, pack("!BIQ", 1, 1 << 20, 127))
                            caps = pack("!BIQ", 1, 1024, 127)
                            conn.sendall(Message(Type.HELLO_ACK, seq, caps).encode())
                        elif kind == 9:
                            return
                        else:
                            self.frames.append((kind, data))
                            if kind == 12:
                                reply = self.replies.pop(0)
                                if reply is not None:
                                    body = pack("!Q", 7) if reply == Type.PRESENT else b"probe error"
                                    conn.sendall(Message(reply, seq, body).encode())
        except Exception as exc:
            self.errors.append(exc)

    def test_no_present_and_error(self):
        from struct import pack
        from m2rg.protocol import Type

        self.replies = [None, Type.ERROR, Type.PRESENT]
        cb = self.command_buffer()
        submit = info(4, "uppupup", 0, None, None, 1, addr(cb))
        self.void("CmdDispatch", cb, 1, 2, 3)
        self.call("EndCommandBuffer", cb)
        self.call("QueueSubmit", self.queue, 1, ref(submit), H(0))
        self.call("BeginCommandBuffer", cb, None)
        render = info(43, "hh" + "u" * 5 + "p")
        self.void("CmdBeginRenderPass", cb, ref(render), 0)
        self.void("CmdEndRenderPass", cb)
        self.call("EndCommandBuffer", cb)
        for _ in range(2):
            self.call("QueueSubmit", self.queue, 1, ref(submit), H(0))
        self.doCleanups()
        self.assertEqual(self.errors, [])
        render_wire = pack("<II4f6I", 1, 32, 0, 0, 0, 1, 0, 0, 0, 0, 2, 0)
        self.assertEqual(self.frames, [(12, pack("<5I", 18, 12, 1, 2, 3)),
                                      (12, render_wire), (12, render_wire)])

    def test_wire_submit(self):
        from struct import pack, unpack_from
        from m2rg import commands as cmd

        d = self.device
        mem, ptr = H(), P()
        self.call("AllocateMemory", d, ref(info(5, "hu", 4096, 0)), None, ref(mem))
        self.addCleanup(self.void, "FreeMemory", d, mem, None)
        self.call("MapMemory", d, mem, H(0), H(4096), 0, ref(ptr))
        self.addCleanup(self.void, "UnmapMemory", d, mem)
        buf = self.create("Buffer", info(12, "uhuuup", 0, 2051, 0xc0))
        self.call("BindBufferMemory", d, buf, mem, H(256))
        c.memset(ptr.value + 256, 42, 2051)

        code = (U * 5)(0x07230203, 1, 2, 3, 4)
        shaders = (H * 2)()
        for i in range(2):
            self.call("CreateShaderModule", d, ref(info(16, "uhp", 0, 20, addr(code))),
                      None, ref(shaders, i * 8))
        spirv = bytes(code)
        code[0] = 0
        stage = type(info(18, "uuhpp"))
        stages = (stage * 2)(stage(18, None, 0, 1, shaders[0]), stage(18, None, 0, 16, shaders[1]))
        binding = (U * 3)(0, 24, 0)
        vertex = info(19, "uupup", 0, 1, addr(binding))
        graphics = info(28, "uupp" + "h" * 13, 0, 2, addr(stages), addr(vertex))
        pipeline = H()
        self.call("CreateGraphicsPipelines", d, H(0), 1, ref(graphics), None, ref(pipeline))
        self.addCleanup(self.void, "DestroyPipeline", d, pipeline, None)
        for shader in shaders:
            self.void("DestroyShaderModule", d, H(shader), None)

        cb = self.command_buffer()
        self.void("CmdDispatch", cb, 99, 99, 99)
        self.call("ResetCommandBuffer", cb, 0)
        self.call("BeginCommandBuffer", cb, None)
        clear = (c.c_float * 4)(.25, .5, .75, 1)
        render = info(43, "hh" + "u" * 5 + "p", 0, 0, 1, 2, 640, 480, 1, addr(clear))
        self.void("CmdBeginRenderPass", cb, ref(render), 0)
        self.void("CmdBindPipeline", cb, 0, pipeline)
        self.void("CmdBindVertexBuffers", cb, 0, 1, ref(buf), ref(H(16)))
        self.void("CmdBindIndexBuffer", cb, buf, H(32), 1)
        viewport = (c.c_float * 6)(1, 2, 640, 480, 0, 1)
        rect = (U * 4)(3, 4, 100, 200)
        self.void("CmdSetViewport", cb, 0, 1, viewport)
        self.void("CmdSetScissor", cb, 0, 1, rect)
        self.void("CmdPushConstants", cb, H(9), 1, 4, 4, rect)
        self.void("CmdBindDescriptorSets", cb, 0, H(9), 2, 1, ref(H(11)), 2, rect)
        self.void("CmdDraw", cb, 3, 2, 1, 0)
        self.void("CmdDrawIndexed", cb, 3, 1, 2, -1, 0)
        self.void("CmdEndRenderPass", cb)
        self.call("EndCommandBuffer", cb)
        other = self.command_buffer()
        self.void("CmdPipelineBarrier", other, 1, 2, 3, 1, (U * 6)(), 0, None, 0, None)
        attachment = info(1000044001, "huuhuuu" + "u" * 4, 1, 2, 3, 4, 5, 6, 7, *rect)
        rendering = info(1000044000, "u" * 8 + "ppp", 0, 1, 2, 3, 4, 5, 6, 1,
                         addr(attachment), addr(attachment), None)
        self.void("CmdBeginRendering", other, ref(rendering))
        self.void("CmdEndRendering", other)
        region = (H * 3)(1, 2, 3)
        self.void("CmdCopyBuffer", other, buf, buf, 1, region)
        self.void("CmdUpdateBuffer", other, buf, H(4), H(16), rect)
        self.void("CmdFillBuffer", other, buf, H(8), H(32), 77)
        self.void("CmdDispatch", other, 4, 5, 6)
        ranges = (U * 5)(1, 2, 3, 4, 5)
        self.void("CmdClearColorImage", other, H(10), 3, clear, 1, ranges)
        self.call("EndCommandBuffer", other)
        buffers = (P * 2)(cb, other)
        submit = info(4, "uppupup", 0, None, None, 2, addr(buffers))
        self.call("QueueSubmit", self.queue, 1, ref(submit), H(0))
        c.memset(ptr.value + 256, 43, 2051)
        command = info(1000314006, "pu", cb, 1)
        submit2 = info(1000314004, "uupupup", 0, 0, None, 1, addr(command))
        self.call("QueueSubmit2", self.queue, 1, ref(submit2), H(0))
        self.doCleanups()
        self.assertEqual(self.errors, [])

        def record(op, fmt="", *args):
            data = pack("<" + fmt, *args)
            return pack("<II", op, len(data)) + data

        b = buf.value
        first = b"".join([
            record(1, "4f4I", *clear, 1, 2, 640, 480), record(3, "QI", pipeline.value, 0),
            record(4, "IIQQ", 0, 1, b, 16), record(5, "QQI", b, 32, 1),
            record(8, "II6f", 0, 1, *viewport), record(9, "6I", 0, 1, *rect),
            record(10, "Q4I", 9, 1, 4, 4, 3), record(11, "IQIIQ3I", 0, 9, 2, 1, 11, 2, 3, 4),
            record(6, "4I", 3, 2, 1, 0), record(7, "3IiI", 3, 1, 2, -1, 0), record(2)])
        att = pack("<QIIQ7I", 1, 2, 3, 4, 5, 6, 7, *rect)
        second = b"".join([
            record(12, "6I", 1, 2, 3, 1, 0, 0),
            record(13, "7I52sBB52s", 1, 2, 3, 4, 5, 6, 1, att, 1, 0, att),
            record(14), record(15, "QQI3Q", b, b, 1, *region),
            record(16, "3Q4I", b, 4, 16, *rect), record(17, "3QI", b, 8, 32, 77),
            record(18, "3I", 4, 5, 6), record(19, "QI4f6I", 10, 3, *clear, 1, *ranges)])
        batches, uploads, submits = [], {}, []
        for kind, payload in self.frames:
            if kind == 5:
                batches.extend(cmd.decode_batch(payload))
            elif kind == 6:
                key, offset = unpack_from("!QQ", payload)
                data = uploads.setdefault(key, bytearray())
                self.assertEqual(len(data), offset)
                data.extend(payload[16:])
            else:
                self.assertEqual(kind, 12)
                submits.append((batches, payload))
                batches = []
        key1, key2 = uploads
        self.assertEqual(uploads[key1], b"*" * 2051)
        self.assertEqual(uploads[key2], b"+" * 2051)
        self.assertEqual(submits, [
            ([cmd.CreateShaderModule(h, spirv) for h in shaders] + [
                cmd.DefinePipelineLayout(pipeline.value, ()),
                cmd.CreateGraphicsPipeline(pipeline.value, *shaders, 24, 0),
                cmd.CreateBuffer(b, 2051), cmd.UploadBufferData(b, key1)], first + second),
            ([cmd.UpdateBufferData(b, key2, 0)], first)])


    def test_inline_spirv_graphics_and_compute(self):
        """D-1: DXVK chains VkShaderModuleCreateInfo (sType 16) in the
        stage pNext with module=VK_NULL_HANDLE. The ICD must retain
        and transfer that SPIR-V for graphics and compute pipelines,
        searching the whole chain, and share identical inline code
        instead of consuming another shader-pool entry per pipeline."""
        from m2rg import commands as cmd
        d = self.device
        keep = []
        stage_type = type(info(18, "uuhpp"))

        def inline_stage(stage_bit, words):
            code = (U * len(words))(*words)
            # Nodes before and after the module info: chain search
            # must not assume it is the first pNext entry.
            module_info = info(16, "uhp", 0, c.sizeof(code), addr(code),
                               next_node=info(999998, "u"))
            chain = info(999999, "u", next_node=module_info)
            stage = stage_type(18, addr(chain), 0, stage_bit, 0)
            keep.extend([code, module_info, chain, stage])
            return stage, bytes(code)

        def graphics_pipeline(vs_words, fs_words):
            vs, vs_spirv = inline_stage(1, vs_words)
            fs, fs_spirv = inline_stage(16, fs_words)
            stages = (stage_type * 2)(vs, fs)
            binding = (U * 3)(0, 8, 0)
            vertex = info(19, "uupup", 0, 1, addr(binding))
            graphics = info(28, "uupp" + "h" * 13, 0, 2, addr(stages),
                            addr(vertex))
            keep.extend([stages, binding, vertex, graphics])
            pipeline = H()
            self.call("CreateGraphicsPipelines", d, H(0), 1,
                      ref(graphics), None, ref(pipeline))
            self.addCleanup(self.void, "DestroyPipeline", d, pipeline, None)
            return pipeline, vs_spirv, fs_spirv

        vs_words = (0x07230203, 1, 2, 3, 4)
        fs_words = (0x07230203, 5, 6, 7, 8)
        pipeline, vs_spirv, fs_spirv = graphics_pipeline(vs_words, fs_words)

        cs_stage, cs_spirv = inline_stage(0x20, (0x07230203, 9, 10, 11, 12))

        class ComputeInfo(c.Structure):
            _fields_ = [("stype", U), ("next", P), ("flags", U),
                        ("pad", U), ("stage_stype", U), ("stage_next", P),
                        ("stage_flags", U), ("stage", U), ("module", H),
                        ("name", c.c_char_p), ("spec", P),
                        ("layout", H), ("base", H),
                        ("base_index", c.c_int32)]

        compute = ComputeInfo(29, None, 0, 0, 18, cs_stage.next, 0, 0x20, 0,
                              b"main", None, 0, 0, -1)
        keep.append(compute)
        compute_pipeline = H()
        self.call("CreateComputePipelines", d, H(0), 1, ref(compute), None,
                  ref(compute_pipeline))
        self.addCleanup(self.void, "DestroyPipeline", d,
                        compute_pipeline, None)

        # The ICD must have copied the code: clobber the sources.
        for item in keep:
            if isinstance(item, c.Array) and item._type_ is U and len(item) == 5:
                item[0] = 0

        def draw_cb(pipe):
            cb = self.command_buffer()
            clear = (c.c_float * 4)(0, 0, 0, 1)
            render = info(43, "hh" + "u" * 5 + "p", 0, 0, 0, 0, 64, 64,
                          1, addr(clear))
            self.void("CmdBeginRenderPass", cb, ref(render), 0)
            self.void("CmdBindPipeline", cb, 0, pipe)
            self.void("CmdDraw", cb, 3, 1, 0, 0)
            self.void("CmdEndRenderPass", cb)
            self.call("EndCommandBuffer", cb)
            return cb

        dispatch_cb = self.command_buffer()
        self.void("CmdBindPipeline", dispatch_cb, 1, compute_pipeline)
        self.void("CmdDispatch", dispatch_cb, 1, 1, 1)
        self.call("EndCommandBuffer", dispatch_cb)
        buffers = (P * 2)(draw_cb(pipeline).value, dispatch_cb.value)
        submit = info(4, "uppupup", 0, None, None, 2, addr(buffers))
        self.call("QueueSubmit", self.queue, 1, ref(submit), H(0))

        # Same inline shaders again: shared copy, no re-transfer.
        pipeline2, _, _ = graphics_pipeline(vs_words, fs_words)
        buffers2 = (P * 1)(draw_cb(pipeline2).value)
        submit2 = info(4, "uppupup", 0, None, None, 1, addr(buffers2))
        self.call("QueueSubmit", self.queue, 1, ref(submit2), H(0))

        self.doCleanups()
        self.assertEqual(self.errors, [])
        sent = [command for kind, payload in self.frames if kind == 5
                for command in cmd.decode_batch(payload)]
        shaders = {command.handle: command.spirv for command in sent
                   if isinstance(command, cmd.CreateShaderModule)}
        self.assertEqual(sorted(shaders.values()),
                         sorted([vs_spirv, fs_spirv, cs_spirv]))
        graphics = [command for command in sent
                    if isinstance(command, cmd.CreateGraphicsPipeline)]
        self.assertEqual(len(graphics), 2)
        for command in graphics:
            self.assertEqual(shaders[command.vertex_shader], vs_spirv)
            self.assertEqual(shaders[command.fragment_shader], fs_spirv)
        self.assertEqual(
            (graphics[0].vertex_shader, graphics[0].fragment_shader),
            (graphics[1].vertex_shader, graphics[1].fragment_shader))
        compute_sent = [command for command in sent
                        if isinstance(command, cmd.CreateComputePipeline)]
        self.assertEqual(len(compute_sent), 1)
        self.assertEqual(shaders[compute_sent[0].shader], cs_spirv)

    def test_pipeline_flags_derivation(self):
        """Layout binding0 uniform + binding1 sampler and a depth
        attachment derive TEXTURED|UNIFORM_MVP|DEPTH at stride 20;
        at stride 16 DEPTH is dropped (vertex cannot carry pos3+uv2)."""
        from m2rg import commands as cmd
        code = (U * 5)(0x07230203, 1, 2, 3, 4)
        shaders = self.shader_modules([bytes(code), bytes(code)])
        layout = self.pipeline_layout(self.descriptor_set_layout())
        render_pass = self.render_pass(depth=True)
        for stride in (20, 16):
            pipeline = self.graphics_pipeline(stride, layout, render_pass,
                                              shaders)
            cb = self.command_buffer()
            clear = (c.c_float * 4)(0, 0, 0, 1)
            render = info(43, "hh" + "u" * 5 + "p", 0, 0, 0, 0, 256, 256,
                          1, addr(clear))
            self.void("CmdBeginRenderPass", cb, ref(render), 0)
            self.void("CmdBindPipeline", cb, 0, pipeline)
            self.void("CmdDraw", cb, 3, 1, 0, 0)
            self.void("CmdEndRenderPass", cb)
            self.call("EndCommandBuffer", cb)
            buffers = (P * 1)(cb.value)
            submit = info(4, "uppupup", 0, None, None, 1, addr(buffers))
            self.call("QueueSubmit", self.queue, 1, ref(submit), H(0))
        self.doCleanups()
        self.assertEqual(self.errors, [])
        flags = [command.flags for kind, payload in self.frames if kind == 5
                 for command in cmd.decode_batch(payload)
                 if isinstance(command, cmd.CreateGraphicsPipeline)]
        self.assertEqual(flags, [7, 3])


class EndToEndTest(DeviceFixture):
    """ICD record+submit -> real receiver (software) -> presented pixels."""

    def setUp(self):
        import os
        import socket
        import threading
        from unittest.mock import patch
        sys.path.insert(0, str(ROOT / "src"))
        from m2rg.server import serve
        from m2rg.software_renderer import SoftwareRenderer
        from m2rg.transport import TcpTransport
        try:
            listener = socket.create_server(("127.0.0.1", 0))
        except PermissionError as exc:
            self.skipTest("loopback denied: %s" % exc)
        self.renderer = SoftwareRenderer()
        self.addCleanup(listener.close)

        def run():
            conn, _ = listener.accept()
            serve(TcpTransport(conn), self.renderer)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        with patch.dict(os.environ, M2RG_MAC_HOST="127.0.0.1",
                        M2RG_MAC_PORT=str(listener.getsockname()[1])):
            super().setUp()

    def test_submit_triangle(self):
        sys.path.insert(0, str(ROOT / "src"))
        from m2rg.client import VERTICES
        from m2rg.spirv_demo import triangle_spirv
        d = self.device
        mem, ptr = H(), P()
        self.call("AllocateMemory", d, ref(info(5, "hu", 4096, 0)), None, ref(mem))
        self.addCleanup(self.void, "FreeMemory", d, mem, None)
        self.call("MapMemory", d, mem, H(0), H(4096), 0, ref(ptr))
        self.addCleanup(self.void, "UnmapMemory", d, mem)
        buf = self.create("Buffer", info(12, "uhuuup", 0, len(VERTICES), 0xc0))
        self.call("BindBufferMemory", d, buf, mem, H(0))
        c.memmove(ptr.value, VERTICES, len(VERTICES))
        shaders = []
        for spv in triangle_spirv():
            code = (U * (len(spv) // 4)).from_buffer_copy(spv)
            handle = H()
            self.call("CreateShaderModule", d,
                      ref(info(16, "uhp", 0, len(spv), addr(code))), None, ref(handle))
            shaders.append(handle)
        stage = type(info(18, "uuhpp"))
        stages = (stage * 2)(stage(18, None, 0, 1, shaders[0]),
                              stage(18, None, 0, 16, shaders[1]))
        binding = (U * 3)(0, 8, 0)
        vertex = info(19, "uupup", 0, 1, addr(binding))
        graphics = info(28, "uupp" + "h" * 13, 0, 2, addr(stages), addr(vertex))
        pipeline = H()
        self.call("CreateGraphicsPipelines", d, H(0), 1, ref(graphics), None, ref(pipeline))
        cb = self.command_buffer()
        clear = (c.c_float * 4)(0, 0, 0, 1)
        render = info(43, "hh" + "u" * 5 + "p", 0, 0, 0, 0, 256, 256, 1, addr(clear))
        self.void("CmdBeginRenderPass", cb, ref(render), 0)
        self.void("CmdBindPipeline", cb, 0, pipeline)
        self.void("CmdBindVertexBuffers", cb, 0, 1, ref(buf), ref(H(0)))
        self.void("CmdDraw", cb, 3, 1, 0, 0)
        self.void("CmdEndRenderPass", cb)
        self.call("EndCommandBuffer", cb)
        submit = info(4, "uppupup", 0, None, None, 1, addr(cb))
        self.call("QueueSubmit", self.queue, 1, ref(submit), H(0))
        self.assertEqual(self.renderer.frames, 1)
        self.assertEqual(self.renderer.non_clear_pixels(), 8192)

    def test_submit_textured_descriptor(self):
        """Descriptor set (uniform at offset 64 + combined sampler over
        a staging-copy texture) -> software receiver -> textured pixels."""
        from struct import pack, pack_into
        from m2rg.spirv_demo import fragment_spirv, vertex_spirv
        d = self.device
        mem, ptr = H(), P()
        self.call("AllocateMemory", d, ref(info(5, "hu", 4096, 0)), None, ref(mem))
        self.addCleanup(self.void, "FreeMemory", d, mem, None)
        self.call("MapMemory", d, mem, H(0), H(4096), 0, ref(ptr))
        self.addCleanup(self.void, "UnmapMemory", d, mem)

        def buffer(size, offset, data):
            handle = self.create("Buffer", info(12, "uhuuup", 0, size, 0xc0))
            self.call("BindBufferMemory", d, handle, mem, H(offset))
            c.memmove(ptr.value + offset, data, len(data))
            return handle

        vertices = pack("<12f", -1, -1, 0, 0, 3, -1, 2, 0, -1, 3, 0, 2)
        vertex_buf = buffer(len(vertices), 0, vertices)
        # A translation that would move the triangle off-screen sits at
        # offset 0; the identity the descriptor points at is at 64.
        shifted = pack("<16f", 1, 0, 0, 0, 0, 1, 0, 0,
                       0, 0, 1, 0, 4, 4, 0, 1)
        identity = pack("<16f", 1, 0, 0, 0, 0, 1, 0, 0,
                        0, 0, 1, 0, 0, 0, 0, 1)
        uniform_buf = buffer(128, 256, shifted + identity)
        pixels = bytes((255, 0, 0, 255, 0, 255, 0, 255,
                        0, 0, 255, 255, 255, 255, 255, 255))
        staging = buffer(len(pixels), 512, pixels)
        image = self.create("Image", info(
            14, "u" * 13 + "pu", 0, 1, 37, 2, 2, 1, 1, 1, 1, 0, 6, 0, 0,
            None, 0))
        self.call("BindImageMemory", d, image, mem, H(768))
        view = self.create("ImageView", info(
            15, "uh" + "u" * 11, 0, image, 1, 37, 0, 0, 0, 0, 1, 0, 1, 0, 1))
        sampler = self.create("Sampler")

        set_layout = self.descriptor_set_layout()
        sizes = (U * 4)(6, 1, 1, 1)
        pool = self.create("DescriptorPool",
                           info(33, "uuup", 0, 1, 2, addr(sizes)))
        ds = H()
        self.call("AllocateDescriptorSets", d,
                  ref(info(34, "hup", pool, 1, addr(set_layout))), ref(ds))
        self.addCleanup(self.call, "FreeDescriptorSets", d, pool, 1, ref(ds))
        buffer_info = (H * 3)(uniform_buf.value, 64, 64)
        image_info = (H * 3)(sampler.value, view.value, 5)
        write = type(info(35, "huuuuppp"))
        writes = (write * 2)(
            write(35, None, ds.value, 0, 0, 1, 6, None, addr(buffer_info), None),
            write(35, None, ds.value, 1, 0, 1, 1, addr(image_info), None, None))
        self.void("UpdateDescriptorSets", d, 2, ref(writes), 0, None)

        shaders = self.shader_modules([vertex_spirv(), fragment_spirv()])
        layout = self.pipeline_layout(set_layout)
        pipeline = self.graphics_pipeline(16, layout, self.render_pass(),
                                          shaders)

        # Upload the texture through a staging copy in its own submit.
        copy_cb = self.command_buffer()
        region = bytearray(56)
        pack_into("<Q6I3i3I", region, 0, 0, 0, 0, 1, 0, 0, 1,
                  0, 0, 0, 2, 2, 1)
        region_buf = (c.c_ubyte * 56).from_buffer(region)
        self.void("CmdCopyBufferToImage", copy_cb, staging, image, 7, 1,
                  ref(region_buf))
        self.call("EndCommandBuffer", copy_cb)
        buffers = (P * 1)(copy_cb.value)
        submit = info(4, "uppupup", 0, None, None, 1, addr(buffers))
        self.call("QueueSubmit", self.queue, 1, ref(submit), H(0))
        self.assertEqual(self.renderer.frames, 0)

        cb = self.command_buffer()
        clear = (c.c_float * 4)(0, 0, 0, 1)
        render = info(43, "hh" + "u" * 5 + "p", 0, 0, 0, 0, 256, 256, 1,
                      addr(clear))
        self.void("CmdBeginRenderPass", cb, ref(render), 0)
        self.void("CmdBindPipeline", cb, 0, pipeline)
        self.void("CmdBindVertexBuffers", cb, 0, 1, ref(vertex_buf), ref(H(0)))
        self.void("CmdBindDescriptorSets", cb, 0, layout, 0, 1, ref(ds), 0, None)
        self.void("CmdDraw", cb, 3, 1, 0, 0)
        self.void("CmdEndRenderPass", cb)
        self.call("EndCommandBuffer", cb)
        buffers = (P * 1)(cb.value)
        submit = info(4, "uppupup", 0, None, None, 1, addr(buffers))
        for frame in (1, 2):  # second submit reuses the defined set
            self.call("QueueSubmit", self.queue, 1, ref(submit), H(0))
            self.assertEqual(self.renderer.frames, frame)
            self.assertEqual(self.renderer.pixel(10, 245), (255, 0, 0, 255))
            self.assertEqual(self.renderer.pixel(245, 245), (0, 255, 0, 255))
            self.assertEqual(self.renderer.pixel(10, 10), (0, 0, 255, 255))
        # Updating the set redefines it on the next submit: pointing the
        # uniform at offset 0 (the shifted matrix) moves the triangle
        # off-screen, leaving the clear color.
        buffer_info = (H * 3)(uniform_buf.value, 0, 64)
        write = type(info(35, "huuuuppp"))
        writes = (write * 1)(
            write(35, None, ds.value, 0, 0, 1, 6, None, addr(buffer_info), None))
        self.void("UpdateDescriptorSets", d, 1, ref(writes), 0, None)
        self.call("QueueSubmit", self.queue, 1, ref(submit), H(0))
        self.assertEqual(self.renderer.frames, 3)
        self.assertEqual(self.renderer.pixel(10, 245), (0, 0, 0, 255))

    def test_submit_null_descriptor_writes(self):
        """Null descriptor writes (DXVK/VKD3D unbound slots) are
        substituted with dummies by the ICD: binding 1 written with
        pImageInfo=NULL and with imageView=VK_NULL_HANDLE draws
        magenta; binding 0 written with buffer=VK_NULL_HANDLE reads
        a zero uniform (collapsed, clear color) without failing.
        MoltenVK/Windows hardware behavior remains UNVERIFIED."""
        from struct import pack
        from m2rg.spirv_demo import fragment_spirv, vertex_spirv
        d = self.device
        mem, ptr = H(), P()
        self.call("AllocateMemory", d, ref(info(5, "hu", 4096, 0)), None,
                  ref(mem))
        self.addCleanup(self.void, "FreeMemory", d, mem, None)
        self.call("MapMemory", d, mem, H(0), H(4096), 0, ref(ptr))
        self.addCleanup(self.void, "UnmapMemory", d, mem)

        def buffer(size, offset, data):
            handle = self.create("Buffer",
                                 info(12, "uhuuup", 0, size, 0xc0))
            self.call("BindBufferMemory", d, handle, mem, H(offset))
            c.memmove(ptr.value + offset, data, len(data))
            return handle

        vertices = pack("<12f", -1, -1, 0, 0, 3, -1, 2, 0, -1, 3, 0, 2)
        vertex_buf = buffer(len(vertices), 0, vertices)
        identity = pack("<16f", 1, 0, 0, 0, 0, 1, 0, 0,
                        0, 0, 1, 0, 0, 0, 0, 1)
        uniform_buf = buffer(64, 256, identity)

        set_layout = self.descriptor_set_layout()
        sizes = (U * 4)(6, 1, 1, 1)
        pool = self.create("DescriptorPool",
                           info(33, "uuup", 0, 1, 2, addr(sizes)))
        ds = H()
        self.call("AllocateDescriptorSets", d,
                  ref(info(34, "hup", pool, 1, addr(set_layout))), ref(ds))
        self.addCleanup(self.void, "FreeDescriptorSets", d, pool, 1, ref(ds))

        write = type(info(35, "huuuuppp"))
        buffer_info = (H * 3)(uniform_buf.value, 0, 64)
        # Binding 1: pImageInfo = NULL (heap-init style null write).
        writes = (write * 2)(
            write(35, None, ds.value, 0, 0, 1, 6, None,
                  addr(buffer_info), None),
            write(35, None, ds.value, 1, 0, 1, 1, None, None, None))
        self.void("UpdateDescriptorSets", d, 2, ref(writes), 0, None)

        shaders = self.shader_modules([vertex_spirv(), fragment_spirv()])
        layout = self.pipeline_layout(set_layout)
        pipeline = self.graphics_pipeline(16, layout, self.render_pass(),
                                          shaders)
        cb = self.command_buffer()
        clear = (c.c_float * 4)(0, 0, 0, 1)
        render = info(43, "hh" + "u" * 5 + "p", 0, 0, 0, 0, 256, 256, 1,
                      addr(clear))
        self.void("CmdBeginRenderPass", cb, ref(render), 0)
        self.void("CmdBindPipeline", cb, 0, pipeline)
        self.void("CmdBindVertexBuffers", cb, 0, 1, ref(vertex_buf),
                  ref(H(0)))
        self.void("CmdBindDescriptorSets", cb, 0, layout, 0, 1, ref(ds),
                  0, None)
        self.void("CmdDraw", cb, 3, 1, 0, 0)
        self.void("CmdEndRenderPass", cb)
        self.call("EndCommandBuffer", cb)
        submit = info(4, "uppupup", 0, None, None, 1, addr(cb))
        self.call("QueueSubmit", self.queue, 1, ref(submit), H(0))
        self.assertEqual(self.renderer.frames, 1)
        self.assertEqual(self.renderer.pixel(128, 128), (255, 0, 255, 255))

        # Binding 1 via imageView=VK_NULL_HANDLE, binding 0 via
        # buffer=VK_NULL_HANDLE: zero uniform collapses the draw.
        image_info = (H * 3)(0, 0, 0)
        null_buffer_info = (H * 3)(0, 0, 64)
        writes = (write * 2)(
            write(35, None, ds.value, 0, 0, 1, 6, None,
                  addr(null_buffer_info), None),
            write(35, None, ds.value, 1, 0, 1, 1, addr(image_info),
                  None, None))
        self.void("UpdateDescriptorSets", d, 2, ref(writes), 0, None)
        self.call("QueueSubmit", self.queue, 1, ref(submit), H(0))
        self.assertEqual(self.renderer.frames, 2)
        self.assertEqual(self.renderer.pixel(128, 128), (0, 0, 0, 255))
