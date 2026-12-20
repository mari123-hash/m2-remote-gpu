"""ctypes Vulkan wrapper shared by the Mac triangle tool and the
receiver-side VulkanRenderer (Phase 2.5).

Extracted from tools/mac_triangle_vulkan.py after the 2026-12-19 M2
hardware success (non-black pixels=8192). Every entry point has an
explicit signature: without argtypes ctypes truncates 64-bit handles
passed as Python ints to 32 bits and segfaults on arm64.
Readback is optional. Throttled operation is UNVERIFIED on hardware.
"""
from __future__ import annotations

from collections import Counter, OrderedDict
from contextlib import ExitStack
import hashlib
import ctypes
import glob
import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

from . import texture_formats

VERT_GLSL = """#version 450
layout(location = 0) in vec2 pos;
layout(location = 0) out vec3 color;
void main() {
    vec3 colors[3] = vec3[](vec3(1,0,0), vec3(0,1,0), vec3(0,0,1));
    color = colors[gl_VertexIndex % 3];
    gl_Position = vec4(pos.x, -pos.y, 0.0, 1.0);  // protocol NDC is y-up
}
"""
FRAG_GLSL = """#version 450
layout(location = 0) in vec3 color;
layout(location = 0) out vec4 outColor;
void main() { outColor = vec4(color, 1.0); }
"""
# Phase 3 fallback pair (used only when the client did not supply
# SPIR-V; matches spirv_demo.py conventions incl. y negation).
VERT_GLSL_TEXTURED = """#version 450
layout(set = 0, binding = 0) uniform MVP { mat4 mvp; };
layout(location = 0) in vec2 pos;
layout(location = 1) in vec2 uv;
layout(location = 0) out vec2 v_uv;
void main() {
    v_uv = uv;
    gl_Position = mvp * vec4(pos.x, -pos.y, 0.0, 1.0);
}
"""
FRAG_GLSL_TEXTURED = """#version 450
layout(set = 0, binding = 1) uniform sampler2D tex;
layout(location = 0) in vec2 v_uv;
layout(location = 0) out vec4 outColor;
void main() { outColor = texture(tex, v_uv); }
"""

# --- Vulkan constants (values from vulkan_core.h) -----------------------
VK_SUCCESS = 0
VK_QUEUE_GRAPHICS_BIT = 0x1
VK_FORMAT_R8G8B8A8_UNORM = 37
VK_FORMAT_R32G32_SFLOAT = 103
VK_IMAGE_TYPE_2D = 1
VK_IMAGE_VIEW_TYPE_2D = 1
VK_IMAGE_TILING_OPTIMAL = 0
VK_IMAGE_LAYOUT_UNDEFINED = 0
VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL = 2
VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL = 6
VK_IMAGE_USAGE_TRANSFER_SRC_BIT = 0x1
VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT = 0x10
VK_IMAGE_ASPECT_COLOR_BIT = 0x1
VK_SHARING_MODE_EXCLUSIVE = 0
VK_SAMPLE_COUNT_1_BIT = 1
VK_ATTACHMENT_LOAD_OP_CLEAR = 1
VK_ATTACHMENT_STORE_OP_STORE = 0
VK_ATTACHMENT_LOAD_OP_DONT_CARE = 2
VK_ATTACHMENT_STORE_OP_DONT_CARE = 1
VK_PIPELINE_BIND_POINT_GRAPHICS = 0
VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST = 3
VK_POLYGON_MODE_FILL = 0
VK_CULL_MODE_NONE = 0
VK_FRONT_FACE_COUNTER_CLOCKWISE = 0
VK_SHADER_STAGE_VERTEX_BIT = 0x1
VK_SHADER_STAGE_FRAGMENT_BIT = 0x10
VK_BUFFER_USAGE_TRANSFER_DST_BIT = 0x2
VK_BUFFER_USAGE_VERTEX_BUFFER_BIT = 0x80
VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT = 0x2
VK_MEMORY_PROPERTY_HOST_COHERENT_BIT = 0x4
VK_COMMAND_BUFFER_LEVEL_PRIMARY = 0
VK_SUBPASS_CONTENTS_INLINE = 0
VK_SUBPASS_EXTERNAL = 0xFFFFFFFF
VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT = 0x400
VK_PIPELINE_STAGE_TRANSFER_BIT = 0x1000
VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT = 0x100
VK_ACCESS_TRANSFER_READ_BIT = 0x800
VK_INSTANCE_CREATE_ENUMERATE_PORTABILITY_BIT_KHR = 0x1
VK_API_VERSION_1_0 = 1 << 22
VK_FORMAT_B8G8R8A8_UNORM = 44
VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL = 5
VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL = 7
VK_IMAGE_USAGE_TRANSFER_DST_BIT = 0x2
VK_IMAGE_USAGE_SAMPLED_BIT = 0x4
VK_BUFFER_USAGE_TRANSFER_SRC_BIT = 0x1
VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT = 0x10
VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER = 1
VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER = 6
VK_FILTER_NEAREST = 0
VK_SAMPLER_MIPMAP_MODE_NEAREST = 0
VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE = 2
VK_BORDER_COLOR_FLOAT_TRANSPARENT_BLACK = 0
VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT = 0x1
VK_PIPELINE_STAGE_VERTEX_SHADER_BIT = 0x8
VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT = 0x80
VK_ACCESS_UNIFORM_READ_BIT = 0x8
VK_ACCESS_SHADER_READ_BIT = 0x20
VK_ACCESS_TRANSFER_WRITE_BIT = 0x1000
PIPELINE_TEXTURED = 1
PIPELINE_UNIFORM_MVP = 2
PIPELINE_DEPTH = 4
PIPELINE_MSAA4 = 8
DESCRIPTOR_FLAGS = PIPELINE_TEXTURED | PIPELINE_UNIFORM_MVP
# DX12 root constants / Vulkan push constants. Every graphics
# pipeline layout declares this range (a superset range is valid
# whether or not the shader statically uses it); values arrive per
# draw as spec["push_constants"]. UNVERIFIED on Mac hardware.
VK_SHADER_STAGE_ALL_GRAPHICS = 0x1F
PUSH_CONSTANTS_SIZE = 256
VK_FORMAT_R32G32B32_SFLOAT = 106
VK_FORMAT_D32_SFLOAT = 126
VK_FORMAT_D32_SFLOAT_S8_UINT = 130
VK_SAMPLE_COUNT_4_BIT = 4
VK_IMAGE_ASPECT_STENCIL_BIT = 0x4
VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT = 0x20
VK_IMAGE_ASPECT_DEPTH_BIT = 2
VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL = 3
VK_COMPARE_OP_LESS = 1
TEXTURE_CACHE_LIMIT = 64

ST = {  # VkStructureType
    "application": 0, "instance": 1, "device_queue": 2, "device": 3,
    "submit": 4, "memory_allocate": 5, "fence": 8, "buffer": 12,
    "image": 14, "image_view": 15, "shader_module": 16,
    "pipeline_shader_stage": 18, "pipeline_vertex_input": 19,
    "pipeline_input_assembly": 20, "pipeline_viewport": 22,
    "pipeline_rasterization": 23, "pipeline_multisample": 24,
    "pipeline_depth_stencil": 25, "pipeline_color_blend": 26, "graphics_pipeline": 28,
    "pipeline_layout": 30, "framebuffer": 37, "render_pass": 38,
    "command_pool": 39, "command_buffer_allocate": 40,
    "command_buffer_begin": 42, "render_pass_begin": 43,
    "sampler": 31, "descriptor_set_layout": 32, "descriptor_pool": 33,
    "descriptor_set_allocate": 34, "write_descriptor_set": 35,
    "image_memory_barrier": 45, "memory_barrier": 46,
    "buffer_view": 13, "compute_pipeline": 29,
}

U32, U64, F32, VP = ctypes.c_uint32, ctypes.c_uint64, ctypes.c_float, ctypes.c_void_p


def struct_type(name, fields):
    return type(name, (ctypes.Structure,), {"_fields_": fields})


Extent3D = struct_type("Extent3D", [("w", U32), ("h", U32), ("d", U32)])
Offset2D = struct_type("Offset2D", [("x", ctypes.c_int32), ("y", ctypes.c_int32)])
Extent2D = struct_type("Extent2D", [("w", U32), ("h", U32)])
Rect2D = struct_type("Rect2D", [("offset", Offset2D), ("extent", Extent2D)])
Viewport = struct_type("Viewport", [("x", F32), ("y", F32), ("w", F32),
                                    ("h", F32), ("min_d", F32), ("max_d", F32)])
ApplicationInfo = struct_type("ApplicationInfo", [
    ("sType", U32), ("pNext", VP), ("pApplicationName", ctypes.c_char_p),
    ("applicationVersion", U32), ("pEngineName", ctypes.c_char_p),
    ("engineVersion", U32), ("apiVersion", U32)])
InstanceCreateInfo = struct_type("InstanceCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("pApplicationInfo", VP),
    ("enabledLayerCount", U32), ("ppEnabledLayerNames", VP),
    ("enabledExtensionCount", U32), ("ppEnabledExtensionNames", VP)])
DeviceQueueCreateInfo = struct_type("DeviceQueueCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("queueFamilyIndex", U32),
    ("queueCount", U32), ("pQueuePriorities", VP)])
DeviceCreateInfo = struct_type("DeviceCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("queueCreateInfoCount", U32),
    ("pQueueCreateInfos", VP), ("enabledLayerCount", U32),
    ("ppEnabledLayerNames", VP), ("enabledExtensionCount", U32),
    ("ppEnabledExtensionNames", VP), ("pEnabledFeatures", VP)])
QueueFamilyProperties = struct_type("QueueFamilyProperties", [
    ("queueFlags", U32), ("queueCount", U32), ("timestampValidBits", U32),
    ("minImageTransferGranularity", Extent3D)])
MemoryType = struct_type("MemoryType", [("propertyFlags", U32), ("heapIndex", U32)])
MemoryHeap = struct_type("MemoryHeap", [("size", U64), ("flags", U32)])
# NB: explicit _pad -- ctypes does not align the MemoryHeap array to
# 8 bytes here, giving sizeof 520 vs the C layout's 528 (heaps at
# offset 272); the driver would write 8 bytes past the allocation.
PhysicalDeviceMemoryProperties = struct_type("PhysicalDeviceMemoryProperties", [
    ("memoryTypeCount", U32), ("memoryTypes", MemoryType * 32),
    ("memoryHeapCount", U32), ("_pad", U32), ("memoryHeaps", MemoryHeap * 16)])
MemoryRequirements = struct_type("MemoryRequirements", [
    ("size", U64), ("alignment", U64), ("memoryTypeBits", U32)])
MemoryAllocateInfo = struct_type("MemoryAllocateInfo", [
    ("sType", U32), ("pNext", VP), ("allocationSize", U64),
    ("memoryTypeIndex", U32)])
BufferCreateInfo = struct_type("BufferCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("size", U64),
    ("usage", U32), ("sharingMode", U32), ("queueFamilyIndexCount", U32),
    ("pQueueFamilyIndices", VP)])
ImageCreateInfo = struct_type("ImageCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("imageType", U32),
    ("format", U32), ("extent", Extent3D), ("mipLevels", U32),
    ("arrayLayers", U32), ("samples", U32), ("tiling", U32), ("usage", U32),
    ("sharingMode", U32), ("queueFamilyIndexCount", U32),
    ("pQueueFamilyIndices", VP), ("initialLayout", U32)])
ImageSubresourceRange = struct_type("ImageSubresourceRange", [
    ("aspectMask", U32), ("baseMipLevel", U32), ("levelCount", U32),
    ("baseArrayLayer", U32), ("layerCount", U32)])
ImageViewCreateInfo = struct_type("ImageViewCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("image", U64),
    ("viewType", U32), ("format", U32),
    ("components", U32 * 4), ("subresourceRange", ImageSubresourceRange)])
ShaderModuleCreateInfo = struct_type("ShaderModuleCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("codeSize", ctypes.c_size_t),
    ("pCode", VP)])
PipelineShaderStageCreateInfo = struct_type("PipelineShaderStageCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("stage", U32),
    ("module", U64), ("pName", ctypes.c_char_p), ("pSpecializationInfo", VP)])
ComputePipelineCreateInfo = struct_type("ComputePipelineCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32),
    ("stage", PipelineShaderStageCreateInfo), ("layout", U64),
    ("basePipelineHandle", U64), ("basePipelineIndex", ctypes.c_int32)])
BufferViewCreateInfo = struct_type("BufferViewCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("buffer", U64),
    ("format", U32), ("offset", U64), ("range", U64)])
MemoryBarrier = struct_type("MemoryBarrier", [
    ("sType", U32), ("pNext", VP), ("srcAccessMask", U32),
    ("dstAccessMask", U32)])
VertexInputBinding = struct_type("VertexInputBinding", [
    ("binding", U32), ("stride", U32), ("inputRate", U32)])
VertexInputAttribute = struct_type("VertexInputAttribute", [
    ("location", U32), ("binding", U32), ("format", U32), ("offset", U32)])
PipelineVertexInputState = struct_type("PipelineVertexInputState", [
    ("sType", U32), ("pNext", VP), ("flags", U32),
    ("vertexBindingDescriptionCount", U32), ("pVertexBindingDescriptions", VP),
    ("vertexAttributeDescriptionCount", U32),
    ("pVertexAttributeDescriptions", VP)])
PipelineInputAssemblyState = struct_type("PipelineInputAssemblyState", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("topology", U32),
    ("primitiveRestartEnable", U32)])
PipelineViewportState = struct_type("PipelineViewportState", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("viewportCount", U32),
    ("pViewports", VP), ("scissorCount", U32), ("pScissors", VP)])
PipelineRasterizationState = struct_type("PipelineRasterizationState", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("depthClampEnable", U32),
    ("rasterizerDiscardEnable", U32), ("polygonMode", U32), ("cullMode", U32),
    ("frontFace", U32), ("depthBiasEnable", U32), ("depthBiasConstantFactor", F32),
    ("depthBiasClamp", F32), ("depthBiasSlopeFactor", F32), ("lineWidth", F32)])
PipelineMultisampleState = struct_type("PipelineMultisampleState", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("rasterizationSamples", U32),
    ("sampleShadingEnable", U32), ("minSampleShading", F32),
    ("pSampleMask", VP), ("alphaToCoverageEnable", U32),
    ("alphaToOneEnable", U32)])
StencilOpState = struct_type("StencilOpState", [
    ("failOp", U32), ("passOp", U32), ("depthFailOp", U32),
    ("compareOp", U32), ("compareMask", U32), ("writeMask", U32),
    ("reference", U32)])
PipelineDepthStencilState = struct_type("PipelineDepthStencilState", [
    ("sType", U32), ("pNext", VP), ("flags", U32),
    ("depthTestEnable", U32), ("depthWriteEnable", U32),
    ("depthCompareOp", U32), ("depthBoundsTestEnable", U32),
    ("stencilTestEnable", U32), ("front", StencilOpState),
    ("back", StencilOpState), ("minDepthBounds", F32), ("maxDepthBounds", F32)])
ColorBlendAttachment = struct_type("ColorBlendAttachment", [
    ("blendEnable", U32), ("srcColorBlendFactor", U32),
    ("dstColorBlendFactor", U32), ("colorBlendOp", U32),
    ("srcAlphaBlendFactor", U32), ("dstAlphaBlendFactor", U32),
    ("alphaBlendOp", U32), ("colorWriteMask", U32)])
PipelineColorBlendState = struct_type("PipelineColorBlendState", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("logicOpEnable", U32),
    ("logicOp", U32), ("attachmentCount", U32), ("pAttachments", VP),
    ("blendConstants", F32 * 4)])
PushConstantRange = struct_type("PushConstantRange", [
    ("stageFlags", U32), ("offset", U32), ("size", U32)])
PipelineLayoutCreateInfo = struct_type("PipelineLayoutCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("setLayoutCount", U32),
    ("pSetLayouts", VP), ("pushConstantRangeCount", U32),
    ("pPushConstantRanges", VP)])
GraphicsPipelineCreateInfo = struct_type("GraphicsPipelineCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("stageCount", U32),
    ("pStages", VP), ("pVertexInputState", VP), ("pInputAssemblyState", VP),
    ("pTessellationState", VP), ("pViewportState", VP),
    ("pRasterizationState", VP), ("pMultisampleState", VP),
    ("pDepthStencilState", VP), ("pColorBlendState", VP),
    ("pDynamicState", VP), ("layout", U64), ("renderPass", U64),
    ("subpass", U32), ("basePipelineHandle", U64), ("basePipelineIndex", ctypes.c_int32)])
AttachmentDescription = struct_type("AttachmentDescription", [
    ("flags", U32), ("format", U32), ("samples", U32), ("loadOp", U32),
    ("storeOp", U32), ("stencilLoadOp", U32), ("stencilStoreOp", U32),
    ("initialLayout", U32), ("finalLayout", U32)])
AttachmentReference = struct_type("AttachmentReference", [
    ("attachment", U32), ("layout", U32)])
SubpassDescription = struct_type("SubpassDescription", [
    ("flags", U32), ("pipelineBindPoint", U32), ("inputAttachmentCount", U32),
    ("pInputAttachments", VP), ("colorAttachmentCount", U32),
    ("pColorAttachments", VP), ("pResolveAttachments", VP),
    ("pDepthStencilAttachment", VP), ("preserveAttachmentCount", U32),
    ("pPreserveAttachments", VP)])
SubpassDependency = struct_type("SubpassDependency", [
    ("srcSubpass", U32), ("dstSubpass", U32), ("srcStageMask", U32),
    ("dstStageMask", U32), ("srcAccessMask", U32), ("dstAccessMask", U32),
    ("dependencyFlags", U32)])
RenderPassCreateInfo = struct_type("RenderPassCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("attachmentCount", U32),
    ("pAttachments", VP), ("subpassCount", U32), ("pSubpasses", VP),
    ("dependencyCount", U32), ("pDependencies", VP)])
FramebufferCreateInfo = struct_type("FramebufferCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("renderPass", U64),
    ("attachmentCount", U32), ("pAttachments", VP), ("width", U32),
    ("height", U32), ("layers", U32)])
CommandPoolCreateInfo = struct_type("CommandPoolCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("queueFamilyIndex", U32)])
CommandBufferAllocateInfo = struct_type("CommandBufferAllocateInfo", [
    ("sType", U32), ("pNext", VP), ("commandPool", U64), ("level", U32),
    ("commandBufferCount", U32)])
CommandBufferBeginInfo = struct_type("CommandBufferBeginInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("pInheritanceInfo", VP)])
ClearValue = struct_type("ClearValue", [("color", F32 * 4)])
RenderPassBeginInfo = struct_type("RenderPassBeginInfo", [
    ("sType", U32), ("pNext", VP), ("renderPass", U64), ("framebuffer", U64),
    ("renderArea", Rect2D), ("clearValueCount", U32), ("pClearValues", VP)])
BufferImageCopy = struct_type("BufferImageCopy", [
    ("bufferOffset", U64), ("bufferRowLength", U32), ("bufferImageHeight", U32),
    ("imageSubresource", U32 * 4), ("imageOffset", ctypes.c_int32 * 3),
    ("imageExtent", Extent3D)])
SubmitInfo = struct_type("SubmitInfo", [
    ("sType", U32), ("pNext", VP), ("waitSemaphoreCount", U32),
    ("pWaitSemaphores", VP), ("pWaitDstStageMask", VP),
    ("commandBufferCount", U32), ("pCommandBuffers", VP),
    ("signalSemaphoreCount", U32), ("pSignalSemaphores", VP)])
FenceCreateInfo = struct_type("FenceCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32)])
SamplerCreateInfo = struct_type("SamplerCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("magFilter", U32),
    ("minFilter", U32), ("mipmapMode", U32), ("addressModeU", U32),
    ("addressModeV", U32), ("addressModeW", U32), ("mipLodBias", F32),
    ("anisotropyEnable", U32), ("maxAnisotropy", F32),
    ("compareEnable", U32), ("compareOp", U32), ("minLod", F32),
    ("maxLod", F32), ("borderColor", U32),
    ("unnormalizedCoordinates", U32)])
DescriptorSetLayoutBinding = struct_type("DescriptorSetLayoutBinding", [
    ("binding", U32), ("descriptorType", U32), ("descriptorCount", U32),
    ("stageFlags", U32), ("pImmutableSamplers", VP)])
DescriptorSetLayoutCreateInfo = struct_type(
    "DescriptorSetLayoutCreateInfo", [
        ("sType", U32), ("pNext", VP), ("flags", U32),
        ("bindingCount", U32), ("pBindings", VP)])
DescriptorPoolSize = struct_type("DescriptorPoolSize", [
    ("type", U32), ("descriptorCount", U32)])
DescriptorPoolCreateInfo = struct_type("DescriptorPoolCreateInfo", [
    ("sType", U32), ("pNext", VP), ("flags", U32), ("maxSets", U32),
    ("poolSizeCount", U32), ("pPoolSizes", VP)])
DescriptorSetAllocateInfo = struct_type("DescriptorSetAllocateInfo", [
    ("sType", U32), ("pNext", VP), ("descriptorPool", U64),
    ("descriptorSetCount", U32), ("pSetLayouts", VP)])
DescriptorBufferInfo = struct_type("DescriptorBufferInfo", [
    ("buffer", U64), ("offset", U64), ("range", U64)])
DescriptorImageInfo = struct_type("DescriptorImageInfo", [
    ("sampler", U64), ("imageView", U64), ("imageLayout", U32)])
WriteDescriptorSet = struct_type("WriteDescriptorSet", [
    ("sType", U32), ("pNext", VP), ("dstSet", U64), ("dstBinding", U32),
    ("dstArrayElement", U32), ("descriptorCount", U32),
    ("descriptorType", U32), ("pImageInfo", VP), ("pBufferInfo", VP),
    ("pTexelBufferView", VP)])
ImageMemoryBarrier = struct_type("ImageMemoryBarrier", [
    ("sType", U32), ("pNext", VP), ("srcAccessMask", U32),
    ("dstAccessMask", U32), ("oldLayout", U32), ("newLayout", U32),
    ("srcQueueFamilyIndex", U32), ("dstQueueFamilyIndex", U32),
    ("image", U64), ("subresourceRange", ImageSubresourceRange)])
ExtensionProperties = struct_type("ExtensionProperties", [
    ("extensionName", ctypes.c_char * 256), ("specVersion", U32)])
# VkPhysicalDeviceFeatures: 55 VkBool32 in vulkan_core.h order. Only
# the indices we enable are named in FEATURE_INDEX below.
PhysicalDeviceFeatures = struct_type(
    "PhysicalDeviceFeatures", [(f"f{i}", U32) for i in range(55)])
FEATURE_INDEX = {"geometryShader": 4, "tessellationShader": 5,
                 "textureCompressionBC": 22, "shaderCullDistance": 38,
                 "robustBufferAccess": 0, "vertexPipelineStoresAndAtomics": 25,
                 "fragmentStoresAndAtomics": 26, "shaderStorageImageExtendedFormats": 29,
                 "shaderStorageImageReadWithoutFormat": 31,
                 "shaderStorageImageWriteWithoutFormat": 32,
                 "shaderUniformBufferArrayDynamicIndexing": 33,
                 "shaderSampledImageArrayDynamicIndexing": 34,
                 "shaderStorageBufferArrayDynamicIndexing": 35,
                 "shaderStorageImageArrayDynamicIndexing": 36}


def find_vulkan_lib():
    candidates = []
    if os.environ.get("M2RG_VULKAN_LIB"):
        candidates.append(os.environ["M2RG_VULKAN_LIB"])
    sdk = os.environ.get("VULKAN_SDK")
    if sdk:
        candidates += [f"{sdk}/lib/libvulkan.1.dylib",
                       f"{sdk}/lib/libMoltenVK.dylib"]
    candidates += sorted(glob.glob(
        os.path.expanduser("~/VulkanSDK/*/macOS/lib/libvulkan.1.dylib")),
        reverse=True)
    candidates += ["/opt/homebrew/lib/libvulkan.1.dylib",
                   "/opt/homebrew/lib/libMoltenVK.dylib",
                   "/usr/local/lib/libvulkan.1.dylib",
                   "/usr/local/lib/libMoltenVK.dylib",
                   "libvulkan.1.dylib", "libvulkan.so.1"]
    for path in candidates:
        try:
            return ctypes.CDLL(path), path
        except OSError:
            continue
    return None, None


def find_glslang():
    found = shutil.which("glslangValidator")
    if found:
        return found
    for path in ("/opt/homebrew/bin/glslangValidator",
                 "/usr/local/bin/glslangValidator"):
        if os.path.exists(path):
            return path
    sdk = os.environ.get("VULKAN_SDK")
    if sdk and os.path.exists(f"{sdk}/bin/glslangValidator"):
        return f"{sdk}/bin/glslangValidator"
    for path in sorted(glob.glob(os.path.expanduser(
            "~/VulkanSDK/*/macOS/bin/glslangValidator")), reverse=True):
        return path
    return None


def compile_shader(glslang, source, stage):
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"shader.{stage}"
        out = Path(tmp) / "shader.spv"
        src.write_text(source)
        subprocess.run([glslang, "-V", str(src), "-o", str(out)],
                       check=True, capture_output=True, text=True)
        return out.read_bytes()


VERBOSE = os.environ.get("M2RG_VK_VERBOSE") == "1"


def log(msg):
    # Per-call logging was ~50 flushed prints/frame; on the M2 run it
    # is a prime suspect for the ~9ms gap between Mac frame time
    # (~0.7ms) and ack round-trip (~10ms). Opt in for debugging.
    if VERBOSE:
        print(f"[m2rg] {msg}", flush=True)


# Explicit signatures for every entry point used. WITHOUT argtypes,
# ctypes converts Python ints to 32-bit c_int, silently truncating
# 64-bit handles/pointers (e.g. VkPhysicalDevice read out of an array
# as a Python int) -> segfault on arm64. This was the 2026-12-19
# first-run crash. Never call a Vulkan function without argtypes set.
_P = VP
_SIGNATURES = {
    "vkCreateComputePipelines": ([_P, U64, U32, _P, _P, _P], ctypes.c_int),
    "vkCmdDispatch": ([_P, U32, U32, U32], None),
    "vkCmdDispatchIndirect": ([_P, U64, U64], None),
    "vkCreateBufferView": ([_P, _P, _P, _P], ctypes.c_int),
    "vkDestroyBufferView": ([_P, U64, _P], None),
    "vkGetPhysicalDeviceFormatProperties": ([_P, U32, _P], None),
    "vkCreateInstance": ([_P, _P, _P], ctypes.c_int),
    "vkDestroyInstance": ([_P, _P], None),
    "vkEnumerateInstanceExtensionProperties": ([_P, _P, _P], ctypes.c_int),
    "vkEnumeratePhysicalDevices": ([_P, _P, _P], ctypes.c_int),
    "vkGetPhysicalDeviceProperties": ([_P, _P], None),
    "vkGetPhysicalDeviceFeatures": ([_P, _P], None),
    "vkGetPhysicalDeviceQueueFamilyProperties": ([_P, _P, _P], None),
    "vkEnumerateDeviceExtensionProperties": ([_P, _P, _P, _P], ctypes.c_int),
    "vkCreateDevice": ([_P, _P, _P, _P], ctypes.c_int),
    "vkDestroyDevice": ([_P, _P], None),
    "vkDeviceWaitIdle": ([_P], ctypes.c_int),
    "vkGetDeviceQueue": ([_P, U32, U32, _P], None),
    "vkGetPhysicalDeviceMemoryProperties": ([_P, _P], None),
    "vkAllocateMemory": ([_P, _P, _P, _P], ctypes.c_int),
    "vkCreateBuffer": ([_P, _P, _P, _P], ctypes.c_int),
    "vkGetBufferMemoryRequirements": ([_P, U64, _P], None),
    "vkBindBufferMemory": ([_P, U64, U64, U64], ctypes.c_int),
    "vkMapMemory": ([_P, U64, U64, U64, U32, _P], ctypes.c_int),
    "vkUnmapMemory": ([_P, U64], None),
    "vkCreateImage": ([_P, _P, _P, _P], ctypes.c_int),
    "vkGetImageMemoryRequirements": ([_P, U64, _P], None),
    "vkBindImageMemory": ([_P, U64, U64, U64], ctypes.c_int),
    "vkCreateImageView": ([_P, _P, _P, _P], ctypes.c_int),
    "vkCreateRenderPass": ([_P, _P, _P, _P], ctypes.c_int),
    "vkCreateFramebuffer": ([_P, _P, _P, _P], ctypes.c_int),
    "vkCreateShaderModule": ([_P, _P, _P, _P], ctypes.c_int),
    "vkCreatePipelineLayout": ([_P, _P, _P, _P], ctypes.c_int),
    "vkCreateGraphicsPipelines": ([_P, U64, U32, _P, _P, _P], ctypes.c_int),
    "vkCreateCommandPool": ([_P, _P, _P, _P], ctypes.c_int),
    "vkAllocateCommandBuffers": ([_P, _P, _P], ctypes.c_int),
    "vkBeginCommandBuffer": ([_P, _P], ctypes.c_int),
    "vkCmdBeginRenderPass": ([_P, _P, U32], None),
    "vkCmdBindPipeline": ([_P, U32, U64], None),
    "vkCmdBindVertexBuffers": ([_P, U32, U32, _P, _P], None),
    "vkCmdDraw": ([_P, U32, U32, U32, U32], None),
    "vkCmdEndRenderPass": ([_P], None),
    "vkCmdCopyImageToBuffer": ([_P, U64, U32, U64, U32, _P], None),
    "vkEndCommandBuffer": ([_P], ctypes.c_int),
    "vkCreateFence": ([_P, _P, _P, _P], ctypes.c_int),
    "vkQueueSubmit": ([_P, U32, _P, U64], ctypes.c_int),
    "vkWaitForFences": ([_P, U32, _P, U32, U64], ctypes.c_int),
}


class VulkanError(RuntimeError):
    pass


class Vulkan:
    def __init__(self, lib):
        self.lib = lib
        for name, (argtypes, restype) in _SIGNATURES.items():
            fn = getattr(lib, name)
            fn.argtypes = argtypes
            fn.restype = restype

    def check(self, result, what):
        if result != VK_SUCCESS:
            raise VulkanError(f"{what} failed: VkResult={result}")
        return result

    def call(self, name, *args):
        log(f"-> {name}")
        result = getattr(self.lib, name)(*args)
        log(f"<- {name} = {result}")
        return self.check(result, name)

    def void(self, name, *args):
        log(f"-> {name}")
        getattr(self.lib, name)(*args)
        log(f"<- {name} done")


def ptr(obj):
    return ctypes.cast(ctypes.byref(obj), VP)



# --- Phase 2.5: execute one received frame on the real GPU -------------
# A frame spec is a plain dict built by mac_renderer.VulkanRenderer from
# the validated command batch + uploaded buffers:
#   width, height, clear (r,g,b,a floats). Each draw carries its own
#   vertex_data, stride, viewport, flags, shaders and resource bindings.
#   draws: list of dicts, either
#     {"kind": "draw", "vertex_count": n, "first_vertex": n} or
#     {"kind": "indexed", "index_data": bytes, "index_size": 2|4,
#      "index_count": n, "first_index": n, "vertex_offset": n}
# Returns RGBA8 pixels (width*height*4). The fence wait happens before
# returning, so a Present ack sent after this call means GPU completion.
# Hardware-verified 2026-12-19 over LAN (Windows client -> Mac
# VulkanRenderer, 3 frames ack 198/131/130ms, 8192px). That run paid
# full setup per frame; VulkanContext below makes setup persistent.
# The persistent form is UNVERIFIED on hardware until the next M2 run.

VK_BUFFER_USAGE_INDEX_BUFFER_BIT = 0x40
_SIGNATURES.update({
    "vkCmdDrawIndexed": ([VP, U32, U32, U32, ctypes.c_int32, U32], None),
    "vkCmdBindIndexBuffer": ([VP, U64, U64, U32], None),
    "vkResetCommandBuffer": ([VP, U32], ctypes.c_int),
    "vkResetFences": ([VP, U32, VP], ctypes.c_int),
    "vkDestroyBuffer": ([VP, U64, VP], None),
    "vkFreeMemory": ([VP, U64, VP], None),
    "vkDestroyFence": ([VP, U64, VP], None),
    "vkDestroyImage": ([VP, U64, VP], None),
    "vkDestroyImageView": ([VP, U64, VP], None),
    "vkDestroyRenderPass": ([VP, U64, VP], None),
    "vkDestroyFramebuffer": ([VP, U64, VP], None),
    "vkDestroyShaderModule": ([VP, U64, VP], None),
    "vkDestroyPipeline": ([VP, U64, VP], None),
    "vkDestroyPipelineLayout": ([VP, U64, VP], None),
    "vkDestroyCommandPool": ([VP, U64, VP], None),
    "vkCreateSampler": ([VP, VP, VP, VP], ctypes.c_int),
    "vkDestroySampler": ([VP, U64, VP], None),
    "vkCreateDescriptorSetLayout": ([VP, VP, VP, VP], ctypes.c_int),
    "vkDestroyDescriptorSetLayout": ([VP, U64, VP], None),
    "vkCreateDescriptorPool": ([VP, VP, VP, VP], ctypes.c_int),
    "vkDestroyDescriptorPool": ([VP, U64, VP], None),
    "vkResetDescriptorPool": ([VP, U64, U32], ctypes.c_int),
    "vkAllocateDescriptorSets": ([VP, VP, VP], ctypes.c_int),
    "vkUpdateDescriptorSets": ([VP, U32, VP, U32, VP], None),
    "vkCmdBindDescriptorSets": ([VP, U32, U64, U32, U32, VP, U32, VP],
                                None),
    "vkCmdPipelineBarrier": ([VP, U32, U32, U32, U32, VP, U32, VP,
                              U32, VP], None),
    "vkCmdCopyBufferToImage": ([VP, U64, U64, U32, U32, VP], None),
    "vkCmdPushConstants": ([VP, U64, U32, U32, U32, VP], None),
})
VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT = 0x2


def load_shaders(vert_spv=None, frag_spv=None):
    if vert_spv is not None and frag_spv is not None:
        return vert_spv, frag_spv
    glslang = find_glslang()
    if not glslang:
        raise VulkanError(
            "glslangValidator not found; run: brew install glslang")
    return (compile_shader(glslang, VERT_GLSL, "vert"),
            compile_shader(glslang, FRAG_GLSL, "frag"))


VK_SHADER_STAGE_COMPUTE_BIT = 0x20
VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT = 0x800
VK_PIPELINE_STAGE_HOST_BIT = 0x4000
VK_ACCESS_HOST_READ_BIT = 0x2000
VK_ACCESS_SHADER_WRITE_BIT = 0x40
VK_IMAGE_LAYOUT_GENERAL = 1
VK_PIPELINE_BIND_POINT_COMPUTE = 1
VK_FORMAT_R32_UINT = 98


class _Descriptors:
    """One snapshot and pool per dispatch or draw. UNVERIFIED on Mac hardware."""

    def __init__(self, context, job, notes, compute):
        self.ctx = context
        self.job = job
        self.notes = notes
        self.compute = compute
        self.buffers = {}
        self.images = {}
        self.outputs = {}
        self.dynamic = []
        self.entries = {}
        self.storage_images = set()
        self.input_images = set()
        layouts = []
        sets = job["sets"]
        for i in sets.keys() - set(range(len(job["layouts"]))):
            notes.append(f"set {i} missing from layout, ignored")
        for i, declarations in enumerate(job["layouts"]):
            if i not in sets:
                notes.append(f"missing set {i}, using defaults")
            counts = Counter()
            for entry in sets.get(i, ()):
                b, typ, element = entry[:3]
                key = i, b, element
                if key in self.entries:
                    notes.append(f"duplicate descriptor {key}, using last")
                self.entries[key] = entry
                counts[b] = max(counts[b], element + 1)
            bindings = []
            seen = set()
            for b, typ, declared, stages in sorted(declarations):
                if b in seen:
                    notes.append(f"set {i} duplicate binding {b}, skipped")
                    continue
                seen.add(b)
                if not declared or typ not in range(11):
                    notes.append(f"set {i} binding {b} zero count or unsupported type, skipped")
                    continue
                count = max(1, min(declared, counts[b], 4096))
                if typ == 10:
                    # Input attachments are restricted to the fragment stage.
                    stages = VK_SHADER_STAGE_FRAGMENT_BIT
                    notes.append(f"set {i} binding {b} input attachment restricted to fragment stage")
                elif compute:
                    stages |= VK_SHADER_STAGE_COMPUTE_BIT
                bindings.append((b, typ, count, stages or VK_SHADER_STAGE_ALL_GRAPHICS))
            layouts.append(tuple(bindings))
        self.layouts = tuple(layouts)
        valid = set()
        for key, typ in self.slots():
            valid.add(key)
            entry = self.entries.get(key)
            if entry and entry[1] != typ:
                notes.append(f"descriptor {key} type mismatch, using default")
                del self.entries[key]
            elif entry and typ == 3:
                self.storage_images.add(entry[3])
            elif entry and typ == 10:
                self.input_images.add(entry[3])
        for key in self.entries.keys() - valid:
            notes.append(f"descriptor {key} outside layout, ignored")
        self.handles = (U64 * len(layouts))(*(
            context._cache_layout(layout, [
                DescriptorSetLayoutBinding(*binding, None) for binding in layout
            ]).value for layout in layouts))

    def slots(self):
        for i, layout in enumerate(self.layouts):
            for b, typ, count, _ in layout:
                for element in range(count):
                    yield (i, b, element), typ

    def buffer(self, handle):
        if handle not in self.buffers:
            data = self.job["buffers"][handle] if handle else bytes(256)
            # Transfer src/dst, uniform/storage texel, uniform/storage, indirect.
            self.buffers[handle] = self.allocate(data, 0x3F | 0x100)
        return self.buffers[handle]

    def allocate(self, data, usage):
        pair = self.ctx._make_buffer(data, usage)
        self.cleanup.callback(self.ctx._destroy_buffer, *pair)
        return pair

    def buffer_info(self, key, typ, handle, offset, size, dynamic):
        texel = typ in (4, 5)
        if texel:
            self.notes.append(f"descriptor {key} assuming R32_UINT texel format")
        if typ not in (8, 9):
            dynamic = 0
        data = self.job["buffers"].get(handle, b"")
        remaining = len(data) - offset - dynamic
        if size in (0, 2**64 - 1):
            size = remaining
        elif size > remaining:
            self.notes.append(f"descriptor {key} range clamped to buffer")
            size = remaining
        if texel and size % 4:
            self.notes.append(f"descriptor {key} range rounded down to whole texels")
            size -= size % 4
        if (not handle or offset < 0 or not 0 <= dynamic < 2**32 or
                size <= 0 or (texel and offset % 4)):
            self.notes.append(f"descriptor {key} missing or invalid buffer {handle}, using zeros")
            handle, offset, dynamic, size = 0, 0, 0, 256
        buffer, memory = self.buffer(handle)
        if handle and typ in (5, 7, 9):
            self.outputs["buffers", handle] = memory, len(data)
        if typ in (8, 9):
            self.dynamic.append(dynamic)
        if not texel:
            return DescriptorBufferInfo(buffer, offset, size)
        info = BufferViewCreateInfo(ST["buffer_view"], None, 0, buffer,
                                    VK_FORMAT_R32_UINT, offset, size)
        view = U64()
        self.ctx.vk.call("vkCreateBufferView", self.ctx.device, ptr(info), None, ptr(view))
        self.cleanup.callback(self.ctx.vk.void, "vkDestroyBufferView",
                              self.ctx.device, view, None)
        return view

    def image_info(self, key, typ, handle):
        sampler = 0
        if typ in (0, 1):
            self.notes.append(f"descriptor {key} using default sampler")
            sampler = self.ctx._get_sampler()
        if typ == 0:
            return DescriptorImageInfo(sampler, 0, 0)
        storage = handle in self.storage_images
        if handle not in self.images:
            tex = self.job["textures"].get(handle, {})
            w, h = tex.get("width", 0), tex.get("height", 0)
            data = tex.get("data", b"")
            fmt = texture_formats.get(tex.get("format_code"))
            valid = (handle and fmt and not fmt.block_bytes and w > 0 and h > 0
                     and len(data) == fmt.upload_size(w, h))
            features = (U32 * 3)()
            if valid:
                self.ctx.vk.void("vkGetPhysicalDeviceFormatProperties",
                                 self.ctx.physical, fmt.vk_format, features)
                valid = features[1] & 1 and (not storage or features[1] & 2)
            if not valid:
                w, h, data = 1, 1, b"\xff\x00\xff\xff"
                fmt = texture_formats.get(1)
            # Avoid requesting unsupported storage usage on sampled sRGB images.
            usage = (VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT
                     | VK_IMAGE_USAGE_TRANSFER_DST_BIT)
            if not valid or features[1] & 2:
                usage |= 0x8  # STORAGE
            if handle in self.input_images:
                usage |= 0x80  # INPUT_ATTACHMENT
            image = self.ctx._image(w, h, fmt.vk_format, usage, VK_IMAGE_ASPECT_COLOR_BIT)
            self.cleanup.callback(self.ctx._destroy_image, image)
            image.update(width=w, height=h)
            staging, _ = self.allocate(data, VK_BUFFER_USAGE_TRANSFER_SRC_BIT)
            # Aliased sampled and storage descriptors must agree on a single layout.
            layout = VK_IMAGE_LAYOUT_GENERAL if storage else VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL
            stage = VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT if self.compute else 0x8000
            copy = self.ctx._record_texture_upload(self.ctx.cmd, image, staging, stage, layout)
            self.images[handle] = image, layout, valid, copy, len(data)
        image, layout, valid, _, _ = self.images[handle]
        if not valid:
            self.notes.append(f"descriptor {key} missing or unsupported image {handle}, using magenta")
        return DescriptorImageInfo(sampler, image["view"], layout)

    def prepare(self, cleanup):
        self.cleanup = cleanup
        n = len(self.layouts)
        if not n:
            return
        vk, device = self.ctx.vk, self.ctx.device
        counts = Counter(typ for _, typ in self.slots())
        sizes = (DescriptorPoolSize * len(counts))(*(
            DescriptorPoolSize(t, count) for t, count in counts.items()))
        info = DescriptorPoolCreateInfo(ST["descriptor_pool"], None, 0, n,
                                        len(sizes), ptr(sizes))
        pool = U64()
        vk.call("vkCreateDescriptorPool", device, ptr(info), None, ptr(pool))
        cleanup.callback(vk.void, "vkDestroyDescriptorPool", device, pool, None)
        alloc = DescriptorSetAllocateInfo(ST["descriptor_set_allocate"], None,
                                          pool, n, ptr(self.handles))
        self.sets = (U64 * n)()
        vk.call("vkAllocateDescriptorSets", device, ptr(alloc), self.sets)
        for key, typ in self.slots():
            i, b, element = key
            entry = self.entries.get(key)
            handle, offset, size, _, dynamic = entry[3:] if entry else (0,) * 5
            if typ in (0, 1, 2, 3, 10):
                resource = self.image_info(key, typ, handle)
                pointers = ptr(resource), None, None
            else:
                resource = self.buffer_info(key, typ, handle, offset, size, dynamic)
                pointers = ((None, None, ptr(resource)) if typ in (4, 5)
                            else (None, ptr(resource), None))
            # Update synchronously while the pointed-to ctypes object is alive.
            write = WriteDescriptorSet(ST["write_descriptor_set"], None,
                                       self.sets[i], b, element, 1, typ, *pointers)
            vk.void("vkUpdateDescriptorSets", device, 1, ptr(write), 0, None)

    def bind(self, layout):
        if self.layouts:
            offsets = (U32 * len(self.dynamic))(*self.dynamic)
            self.ctx.vk.void("vkCmdBindDescriptorSets", self.ctx.cmd,
                             VK_PIPELINE_BIND_POINT_COMPUTE if self.compute else 0,
                             layout, 0, len(self.sets), self.sets, len(offsets), offsets)

    def copy_storage_images(self):
        vk, cmd = self.ctx.vk, self.ctx.cmd
        for handle in self.storage_images:
            image, layout, valid, copy, size = self.images[handle]
            if not valid:
                continue
            barrier = ImageMemoryBarrier(
                ST["image_memory_barrier"], None, VK_ACCESS_SHADER_WRITE_BIT,
                VK_ACCESS_TRANSFER_READ_BIT, layout, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                0xFFFFFFFF, 0xFFFFFFFF, image["image"],
                ImageSubresourceRange(VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1))
            vk.void("vkCmdPipelineBarrier", cmd, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                    VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, None, 0, None, 1, ptr(barrier))
            buffer, memory = self.allocate(size, VK_BUFFER_USAGE_TRANSFER_DST_BIT)
            vk.void("vkCmdCopyImageToBuffer", cmd, image["image"],
                    VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, buffer, 1, ptr(copy))
            self.outputs["textures", handle] = memory, size

    def readback(self, result):
        vk, device = self.ctx.vk, self.ctx.device
        for (kind, handle), (memory, size) in self.outputs.items():
            mapped = VP()
            vk.call("vkMapMemory", device, memory, 0, size, 0, ptr(mapped))
            try:
                result[kind][handle] = ctypes.string_at(mapped, size)
            finally:
                vk.void("vkUnmapMemory", device, memory)


class VulkanContext:
    """Persistent instance/device/queue + cached target/pipeline.

    Phase 2.5 hardware run (2026-12-19) measured ~130ms ack/frame
    because every frame paid: glslang subprocess x2, instance+device
    creation, shader/pipeline/renderpass/framebuffer creation, image
    allocation, readback, PNG save. This context pays setup once;
    per frame only vertex/index buffer upload, command recording,
    submit+fence and optional readback remain. UNVERIFIED on hardware in
    this form until the next M2 run; timings land in last_timings.
    """

    def __init__(self, vert_spv=None, frag_spv=None):
        import time
        t0 = time.perf_counter()
        self.vert_spv, self.frag_spv = load_shaders(vert_spv, frag_spv)
        self.shader_compile_s = time.perf_counter() - t0
        lib, lib_path = find_vulkan_lib()
        if lib is None:
            raise VulkanError(
                "libvulkan not found. Run: brew install molten-vk "
                "vulkan-loader glslang (or set M2RG_VULKAN_LIB).")
        log(f"using {lib_path}")
        self.vk = Vulkan(lib)
        self.instance = VP()
        self.device = VP()
        self.queue = VP()
        self.family = 0
        self.mem_props = None
        self.pool = U64(0)
        self.cmd = VP()
        self.fence = U64(0)
        self._targets = {}
        self._pipelines = {}
        self._shader_modules = None
        self._shader_cache = {}
        self._textured_spv = None
        self._descriptor_layouts = {}
        self._descriptor_pool = U64(0)
        self._descriptor_capacity = 0
        self._textures = OrderedDict()
        self._sampler = U64(0)
        self._closed = False
        self.last_descriptor_notes = []
        self.last_timings = {}
        self.frames_rendered = 0
        try:
            self._create_instance()
            self._create_device()
            self._create_pool_cmd_fence()
        except Exception:
            self.close()
            raise

    # -- setup (once) ---------------------------------------------------
    def _create_instance(self):
        vk = self.vk
        app = ApplicationInfo(ST["application"], None, b"m2rg-receiver", 1,
                              b"m2rg", 1, VK_API_VERSION_1_0)
        ecount = U32(0)
        vk.call("vkEnumerateInstanceExtensionProperties", None,
                ctypes.byref(ecount), None)
        iexts = (ExtensionProperties * ecount.value)()
        vk.call("vkEnumerateInstanceExtensionProperties", None,
                ctypes.byref(ecount), iexts)
        use_portability = b"VK_KHR_portability_enumeration" in \
            [e.extensionName for e in iexts]
        ext_names = (ctypes.c_char_p * 1)(
            b"VK_KHR_portability_enumeration")
        inst_info = InstanceCreateInfo(
            ST["instance"], None,
            VK_INSTANCE_CREATE_ENUMERATE_PORTABILITY_BIT_KHR
            if use_portability else 0,
            ptr(app), 0, None, 1 if use_portability else 0,
            ctypes.cast(ext_names, VP) if use_portability else None)
        vk.call("vkCreateInstance", ctypes.byref(inst_info), None,
                ctypes.byref(self.instance))

    def _create_device(self):
        vk, instance = self.vk, self.instance
        count = U32(0)
        vk.call("vkEnumeratePhysicalDevices", instance,
                ctypes.byref(count), None)
        if count.value == 0:
            raise VulkanError(
                "no Vulkan physical devices (MoltenVK missing?)")
        devices = (VP * count.value)()
        vk.call("vkEnumeratePhysicalDevices", instance,
                ctypes.byref(count), devices)
        # With both MoltenVK and KosmicKrisp installed the loader may
        # enumerate two "Apple M2" devices; name alone cannot tell
        # them apart. Select the driver with VK_DRIVER_FILES (see
        # docs/kosmickrisp-eval.md); M2RG_VK_DEVICE_INDEX is only a
        # tie-breaker. UNVERIFIED on hardware with both ICDs present.
        names = []
        for dev in devices:
            props = ctypes.create_string_buffer(2048)
            vk.void("vkGetPhysicalDeviceProperties", VP(dev), props)
            names.append(props.raw[20:20 + 256].split(b"\0")[0]
                         .decode(errors="replace"))
        index = int(os.environ.get("M2RG_VK_DEVICE_INDEX", "0"))
        if not 0 <= index < count.value:
            raise VulkanError(
                f"M2RG_VK_DEVICE_INDEX={index} out of range; "
                f"devices={names}")
        physical = VP(devices[index])  # wrap: bare int truncates
        self.physical = physical
        self.device_names = names
        log(f"physical devices: {names}; using index {index}")
        qcount = U32(0)
        vk.void("vkGetPhysicalDeviceQueueFamilyProperties", physical,
                ctypes.byref(qcount), None)
        families = (QueueFamilyProperties * qcount.value)()
        vk.void("vkGetPhysicalDeviceQueueFamilyProperties", physical,
                ctypes.byref(qcount), families)
        graphics = [i for i, f in enumerate(families)
                    if f.queueFlags & VK_QUEUE_GRAPHICS_BIT]
        self.family = next((i for i in graphics if families[i].queueFlags & 2),
                           graphics[0])
        self._has_compute = bool(families[self.family].queueFlags & 2)
        ecount = U32(0)
        vk.call("vkEnumerateDeviceExtensionProperties", physical, None,
                ctypes.byref(ecount), None)
        exts = (ExtensionProperties * ecount.value)()
        vk.call("vkEnumerateDeviceExtensionProperties", physical, None,
                ctypes.byref(ecount), exts)
        enabled = [b"VK_KHR_portability_subset"] if \
            b"VK_KHR_portability_subset" in \
            [e.extensionName for e in exts] else []
        enabled_arr = (ctypes.c_char_p * len(enabled))(*enabled) \
            if enabled else None
        # Enable only features the device actually reports (enabling
        # an unsupported feature fails vkCreateDevice). BC texture
        # compression is required to create BC1-BC7 images at all;
        # geometry/tessellation/cull-distance are enabled when present
        # (KosmicKrisp) so future translated shaders can use them.
        # UNVERIFIED on hardware in this form.
        supported = PhysicalDeviceFeatures()
        vk.void("vkGetPhysicalDeviceFeatures", physical,
                ctypes.byref(supported))
        features = PhysicalDeviceFeatures()
        self.enabled_features = {}
        for name, idx in FEATURE_INDEX.items():
            present = bool(getattr(supported, f"f{idx}"))
            self.enabled_features[name] = present
            if present:
                setattr(features, f"f{idx}", 1)
        log(f"device features enabled: {self.enabled_features}")
        priority = F32(1.0)
        queue_info = DeviceQueueCreateInfo(
            ST["device_queue"], None, 0, self.family, 1, ptr(priority))
        device_info = DeviceCreateInfo(
            ST["device"], None, 0, 1, ptr(queue_info), 0, None,
            len(enabled),
            ctypes.cast(enabled_arr, VP) if enabled else None,
            ptr(features))
        vk.call("vkCreateDevice", physical, ctypes.byref(device_info),
                None, ctypes.byref(self.device))
        vk.void("vkGetDeviceQueue", self.device, self.family, 0,
                ctypes.byref(self.queue))
        self.mem_props = PhysicalDeviceMemoryProperties()
        vk.void("vkGetPhysicalDeviceMemoryProperties", physical,
                ctypes.byref(self.mem_props))

    def _create_pool_cmd_fence(self):
        vk, device = self.vk, self.device
        pool_info = CommandPoolCreateInfo(
            ST["command_pool"], None,
            VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, self.family)
        vk.call("vkCreateCommandPool", device, ctypes.byref(pool_info),
                None, ctypes.byref(self.pool))
        alloc_info = CommandBufferAllocateInfo(
            ST["command_buffer_allocate"], None, self.pool,
            VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1)
        vk.call("vkAllocateCommandBuffers", device,
                ctypes.byref(alloc_info), ctypes.byref(self.cmd))
        fence_info = FenceCreateInfo(ST["fence"], None, 0)
        vk.call("vkCreateFence", device, ctypes.byref(fence_info), None,
                ctypes.byref(self.fence))

    # -- helpers ---------------------------------------------------------
    def _memory_type(self, bits, wanted):
        for i in range(self.mem_props.memoryTypeCount):
            if bits & (1 << i) and \
                    self.mem_props.memoryTypes[i].propertyFlags & wanted \
                    == wanted:
                return i
        raise VulkanError("no suitable memory type")

    def _allocate(self, reqs, wanted):
        info = MemoryAllocateInfo(
            ST["memory_allocate"], None, reqs.size,
            self._memory_type(reqs.memoryTypeBits, wanted))
        memory = U64(0)
        self.vk.call("vkAllocateMemory", self.device,
                     ctypes.byref(info), None, ctypes.byref(memory))
        return memory

    def _make_buffer(self, data_or_size, usage):
        """Returns (buffer, memory); caller destroys both."""
        vk, device = self.vk, self.device
        size = len(data_or_size) if isinstance(
            data_or_size, (bytes, bytearray)) else data_or_size
        info = BufferCreateInfo(ST["buffer"], None, 0, size, usage,
                                VK_SHARING_MODE_EXCLUSIVE, 0, None)
        buffer = U64(0)
        vk.call("vkCreateBuffer", device, ctypes.byref(info), None,
                ctypes.byref(buffer))
        memory = U64()
        try:
            reqs = MemoryRequirements()
            vk.void("vkGetBufferMemoryRequirements", device, buffer,
                    ctypes.byref(reqs))
            memory = self._allocate(
                reqs, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT
                | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)
            vk.call("vkBindBufferMemory", device, buffer, memory, 0)
            if isinstance(data_or_size, (bytes, bytearray)):
                mapped = VP()
                vk.call("vkMapMemory", device, memory, 0, size, 0,
                        ctypes.byref(mapped))
                try:
                    ctypes.memmove(mapped.value, bytes(data_or_size), size)
                finally:
                    vk.void("vkUnmapMemory", device, memory)
        except BaseException:
            vk.void("vkDestroyBuffer", device, buffer, None)
            if memory.value:
                vk.void("vkFreeMemory", device, memory, None)
            raise
        return buffer, memory

    def _destroy_buffer(self, buffer, memory):
        self.vk.void("vkDestroyBuffer", self.device, buffer, None)
        self.vk.void("vkFreeMemory", self.device, memory, None)

    def _image(self, width, height, fmt, usage, aspect,
               samples=VK_SAMPLE_COUNT_1_BIT):
        vk, device = self.vk, self.device
        image_info = ImageCreateInfo(
            ST["image"], None, 0, VK_IMAGE_TYPE_2D,
            fmt, Extent3D(width, height, 1), 1, 1,
            samples, VK_IMAGE_TILING_OPTIMAL,
            usage,
            VK_SHARING_MODE_EXCLUSIVE, 0, None, VK_IMAGE_LAYOUT_UNDEFINED)
        image = U64(0)
        vk.call("vkCreateImage", device, ctypes.byref(image_info), None,
                ctypes.byref(image))
        image_mem = U64()
        try:
            reqs = MemoryRequirements()
            vk.void("vkGetImageMemoryRequirements", device, image,
                    ctypes.byref(reqs))
            image_mem = self._allocate(reqs, 0)
            vk.call("vkBindImageMemory", device, image, image_mem, 0)
            view_info = ImageViewCreateInfo(
                ST["image_view"], None, 0, image, VK_IMAGE_VIEW_TYPE_2D,
                fmt, (U32 * 4)(0, 0, 0, 0),
                ImageSubresourceRange(aspect, 0, 1, 0, 1))
            view = U64(0)
            vk.call("vkCreateImageView", device, ctypes.byref(view_info),
                    None, ctypes.byref(view))
        except BaseException:
            vk.void("vkDestroyImage", device, image, None)
            if image_mem.value:
                vk.void("vkFreeMemory", device, image_mem, None)
            raise
        return {"image": image, "image_mem": image_mem, "view": view}

    def _destroy_image(self, entry):
        self.vk.void("vkDestroyImageView", self.device, entry["view"], None)
        self.vk.void("vkDestroyImage", self.device, entry["image"], None)
        self.vk.void("vkFreeMemory", self.device, entry["image_mem"], None)

    def _target(self, width, height, depth=False, stencil=False,
                msaa=False, color_attachments=1):
        """Cached render target: image/view/renderpass/framebuffer/
        readback buffer for one configuration.

        Attachment order: for each color attachment, the (possibly
        multisampled) color image followed by its resolve image when
        msaa; then the depth/stencil image last. Attachment 0's
        single-sample image is target["image"] and is what readback
        copies. MSAA/MRT/stencil forms are UNVERIFIED on hardware.
        """
        color_attachments = max(1, min(8, color_attachments))
        key = (width, height, depth, stencil, msaa, color_attachments)
        if key in self._targets:
            return self._targets[key]
        vk, device = self.vk, self.device
        samples = VK_SAMPLE_COUNT_4_BIT if msaa else VK_SAMPLE_COUNT_1_BIT
        descriptions = []
        views = []
        color_refs = []
        resolve_refs = []
        extra_images = []
        target = {"extra_images": extra_images, "samples": samples,
                  "color_attachments": color_attachments,
                  "has_depth": bool(depth or stencil),
                  "stencil": bool(stencil)}
        for i in range(color_attachments):
            final = (VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL if i == 0
                     else VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL)
            usage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | (
                VK_IMAGE_USAGE_TRANSFER_SRC_BIT if i == 0 else 0)
            if msaa:
                msaa_image = self._image(
                    width, height, VK_FORMAT_R8G8B8A8_UNORM,
                    VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT,
                    VK_IMAGE_ASPECT_COLOR_BIT, samples=samples)
                extra_images.append(msaa_image)
                color_refs.append(AttachmentReference(
                    len(descriptions),
                    VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL))
                descriptions.append(AttachmentDescription(
                    0, VK_FORMAT_R8G8B8A8_UNORM, samples,
                    VK_ATTACHMENT_LOAD_OP_CLEAR,
                    VK_ATTACHMENT_STORE_OP_DONT_CARE,
                    VK_ATTACHMENT_LOAD_OP_DONT_CARE,
                    VK_ATTACHMENT_STORE_OP_DONT_CARE,
                    VK_IMAGE_LAYOUT_UNDEFINED,
                    VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL))
                views.append(msaa_image["view"].value)
                resolve_image = self._image(
                    width, height, VK_FORMAT_R8G8B8A8_UNORM, usage,
                    VK_IMAGE_ASPECT_COLOR_BIT)
                if i == 0:
                    target.update(resolve_image)
                else:
                    extra_images.append(resolve_image)
                resolve_refs.append(AttachmentReference(
                    len(descriptions),
                    VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL))
                descriptions.append(AttachmentDescription(
                    0, VK_FORMAT_R8G8B8A8_UNORM, VK_SAMPLE_COUNT_1_BIT,
                    VK_ATTACHMENT_LOAD_OP_DONT_CARE,
                    VK_ATTACHMENT_STORE_OP_STORE,
                    VK_ATTACHMENT_LOAD_OP_DONT_CARE,
                    VK_ATTACHMENT_STORE_OP_DONT_CARE,
                    VK_IMAGE_LAYOUT_UNDEFINED, final))
                views.append(resolve_image["view"].value)
            else:
                image = self._image(width, height,
                                    VK_FORMAT_R8G8B8A8_UNORM, usage,
                                    VK_IMAGE_ASPECT_COLOR_BIT)
                if i == 0:
                    target.update(image)
                else:
                    extra_images.append(image)
                color_refs.append(AttachmentReference(
                    len(descriptions),
                    VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL))
                descriptions.append(AttachmentDescription(
                    0, VK_FORMAT_R8G8B8A8_UNORM, VK_SAMPLE_COUNT_1_BIT,
                    VK_ATTACHMENT_LOAD_OP_CLEAR,
                    VK_ATTACHMENT_STORE_OP_STORE,
                    VK_ATTACHMENT_LOAD_OP_DONT_CARE,
                    VK_ATTACHMENT_STORE_OP_DONT_CARE,
                    VK_IMAGE_LAYOUT_UNDEFINED, final))
                views.append(image["view"].value)
        depth_ref = None
        if depth or stencil:
            fmt = (VK_FORMAT_D32_SFLOAT_S8_UINT if stencil
                   else VK_FORMAT_D32_SFLOAT)
            aspect = VK_IMAGE_ASPECT_DEPTH_BIT | (
                VK_IMAGE_ASPECT_STENCIL_BIT if stencil else 0)
            target["depth"] = self._image(
                width, height, fmt,
                VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT, aspect,
                samples=samples)
            views.append(target["depth"]["view"].value)
            layout = VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL
            descriptions.append(AttachmentDescription(
                0, fmt, samples,
                VK_ATTACHMENT_LOAD_OP_CLEAR,
                VK_ATTACHMENT_STORE_OP_DONT_CARE,
                VK_ATTACHMENT_LOAD_OP_CLEAR if stencil
                else VK_ATTACHMENT_LOAD_OP_DONT_CARE,
                VK_ATTACHMENT_STORE_OP_DONT_CARE,
                VK_IMAGE_LAYOUT_UNDEFINED, layout))
            depth_ref = AttachmentReference(len(descriptions) - 1, layout)
        target["attachment_count"] = len(descriptions)
        count = len(views)
        attachments = (U64 * count)(*views)
        descriptions_arr = (AttachmentDescription * count)(*descriptions)
        color_refs_arr = (AttachmentReference * len(color_refs))(*color_refs)
        resolve_refs_arr = ((AttachmentReference * len(resolve_refs))
                            (*resolve_refs)) if msaa else None
        subpass = SubpassDescription(
            0, VK_PIPELINE_BIND_POINT_GRAPHICS, 0, None,
            len(color_refs), ptr(color_refs_arr),
            ptr(resolve_refs_arr) if msaa else None,
            ptr(depth_ref) if depth_ref else None, 0, None)
        dependency = SubpassDependency(
            0, VK_SUBPASS_EXTERNAL,
            VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,
            VK_PIPELINE_STAGE_TRANSFER_BIT,
            VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT,
            VK_ACCESS_TRANSFER_READ_BIT, 0)
        rp_info = RenderPassCreateInfo(ST["render_pass"], None, 0, count,
                                       ptr(descriptions_arr), 1,
                                       ptr(subpass), 1, ptr(dependency))
        render_pass = U64(0)
        vk.call("vkCreateRenderPass", device, ctypes.byref(rp_info),
                None, ctypes.byref(render_pass))
        fb_info = FramebufferCreateInfo(
            ST["framebuffer"], None, 0, render_pass, count,
            ctypes.cast(attachments, VP), width, height, 1)
        framebuffer = U64(0)
        vk.call("vkCreateFramebuffer", device, ctypes.byref(fb_info),
                None, ctypes.byref(framebuffer))
        readback, readback_mem = self._make_buffer(
            width * height * 4, VK_BUFFER_USAGE_TRANSFER_DST_BIT)
        target.update(render_pass=render_pass, framebuffer=framebuffer,
                      readback=readback, readback_mem=readback_mem)
        self._targets[key] = target
        return target

    def _module(self, spv):
        key = hashlib.sha256(spv).digest()
        if key not in self._shader_cache:
            if len(spv) % 4:
                raise VulkanError("SPIR-V size not multiple of 4")
            buf = (U32 * (len(spv) // 4)).from_buffer_copy(spv)
            info = ShaderModuleCreateInfo(
                ST["shader_module"], None, 0, len(spv),
                ctypes.cast(buf, VP))
            handle = U64(0)
            self.vk.call("vkCreateShaderModule", self.device,
                         ctypes.byref(info), None, ctypes.byref(handle))
            self._shader_cache[key] = handle
        return self._shader_cache[key]

    def _shaders(self):
        if self._shader_modules is None:
            self._shader_modules = (self._module(self.vert_spv),
                                    self._module(self.frag_spv))
        return self._shader_modules

    def _shaders_for(self, spec):
        """Client SPIR-V if supplied, else GLSL fallback pair."""
        if spec.get("vert_spv") and spec.get("frag_spv"):
            return (self._module(spec["vert_spv"]),
                    self._module(spec["frag_spv"]))
        if spec.get("flags", 0) & PIPELINE_TEXTURED:
            if self._textured_spv is None:
                glslang = find_glslang()
                if not glslang:
                    raise VulkanError(
                        "glslangValidator not found; brew install glslang")
                self._textured_spv = (
                    compile_shader(glslang, VERT_GLSL_TEXTURED, "vert"),
                    compile_shader(glslang, FRAG_GLSL_TEXTURED, "frag"))
            return (self._module(self._textured_spv[0]),
                    self._module(self._textured_spv[1]))
        return self._shaders()

    def _descriptor_layout(self, flags):
        if flags in self._descriptor_layouts:
            return self._descriptor_layouts[flags]
        bindings = []
        if flags & PIPELINE_UNIFORM_MVP:
            bindings.append(DescriptorSetLayoutBinding(
                0, VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, 1,
                VK_SHADER_STAGE_VERTEX_BIT, None))
        if flags & PIPELINE_TEXTURED:
            bindings.append(DescriptorSetLayoutBinding(
                1, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, 1,
                VK_SHADER_STAGE_FRAGMENT_BIT, None))
        return self._cache_layout(flags, bindings)

    def _cache_layout(self, flags, bindings):
        if flags in self._descriptor_layouts:
            return self._descriptor_layouts[flags]
        arr = (DescriptorSetLayoutBinding * len(bindings))(*bindings)
        info = DescriptorSetLayoutCreateInfo(
            ST["descriptor_set_layout"], None, 0, len(bindings),
            ctypes.cast(arr, VP))
        layout = U64(0)
        self.vk.call("vkCreateDescriptorSetLayout", self.device,
                     ctypes.byref(info), None, ctypes.byref(layout))
        self._descriptor_layouts[flags] = layout
        return layout

    def _prepare_pool(self, count):
        if not count:
            return
        vk, device = self.vk, self.device
        if count > self._descriptor_capacity:
            if self._descriptor_pool.value:
                vk.void("vkDestroyDescriptorPool", device, self._descriptor_pool, None)
                self._descriptor_pool = U64(0)
                self._descriptor_capacity = 0
            capacity = max(16, count)
            sizes = (DescriptorPoolSize * 2)(
                DescriptorPoolSize(VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, capacity),
                DescriptorPoolSize(VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, capacity))
            info = DescriptorPoolCreateInfo(
                ST["descriptor_pool"], None, 0, capacity, 2, ptr(sizes))
            vk.call("vkCreateDescriptorPool", device, ctypes.byref(info),
                    None, ctypes.byref(self._descriptor_pool))
            self._descriptor_capacity = capacity
        else:
            vk.call("vkResetDescriptorPool", device, self._descriptor_pool, 0)

    def _descriptor_set(self, flags, uniform_buffer, texture_entry):
        vk, device = self.vk, self.device
        layout = self._descriptor_layout(flags)
        layouts = (U64 * 1)(layout.value)
        alloc = DescriptorSetAllocateInfo(
            ST["descriptor_set_allocate"], None, self._descriptor_pool,
            1, ctypes.cast(layouts, VP))
        descriptor_set = U64(0)
        vk.call("vkAllocateDescriptorSets", device, ctypes.byref(alloc),
                ctypes.byref(descriptor_set))
        writes = []
        buffer_info = image_info = None
        if flags & PIPELINE_UNIFORM_MVP:
            buffer_info = DescriptorBufferInfo(uniform_buffer, 0, 64)
            writes.append(WriteDescriptorSet(
                ST["write_descriptor_set"], None, descriptor_set, 0, 0,
                1, VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, None,
                ptr(buffer_info), None))
        if flags & PIPELINE_TEXTURED:
            image_info = DescriptorImageInfo(
                self._get_sampler(), texture_entry["view"],
                VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL)
            writes.append(WriteDescriptorSet(
                ST["write_descriptor_set"], None, descriptor_set, 1, 0,
                1, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,
                ptr(image_info), None, None))
        arr = (WriteDescriptorSet * len(writes))(*writes)
        vk.void("vkUpdateDescriptorSets", device, len(writes), arr, 0,
                None)
        return descriptor_set

    def _get_sampler(self):
        if not self._sampler.value:
            info = SamplerCreateInfo(
                ST["sampler"], None, 0, VK_FILTER_NEAREST,
                VK_FILTER_NEAREST, VK_SAMPLER_MIPMAP_MODE_NEAREST,
                VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
                VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
                VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE, 0.0, 0, 1.0, 0, 0,
                0.0, 0.0, VK_BORDER_COLOR_FLOAT_TRANSPARENT_BLACK, 0)
            self.vk.call("vkCreateSampler", self.device,
                         ctypes.byref(info), None,
                         ctypes.byref(self._sampler))
        return self._sampler

    def _texture(self, spec_texture):
        """Cached GPU texture; returns (entry, staging or None).
        Staging buffer must be copied in the frame command buffer
        (entry['uploaded'] flips after the submit)."""
        data = spec_texture["data"]
        key = (spec_texture["key"], spec_texture["width"],
               spec_texture["height"], spec_texture["format_code"],
               hashlib.sha256(data).digest())
        if key in self._textures:
            self._textures.move_to_end(key)
            return self._textures[key], None
        width, height = spec_texture["width"], spec_texture["height"]
        tex_fmt = texture_formats.get(spec_texture["format_code"])
        if tex_fmt is None:
            # Unknown format: 1x1 magenta instead of failing the
            # frame (session stays alive, picture is visibly wrong).
            log(f"unknown texture format_code "
                f"{spec_texture['format_code']}: magenta substitution")
            width, height = 1, 1
            data = b"\xff\x00\xff\xff"
            fmt = VK_FORMAT_R8G8B8A8_UNORM
        elif tex_fmt.block_bytes and not getattr(
                self, "enabled_features", {}).get("textureCompressionBC"):
            # No BC support reported: CPU-decode BC1-BC5 to RGBA8,
            # magenta for BC6H/BC7, instead of failing image creation.
            decoded = texture_formats.decode_to_rgba8(
                tex_fmt.code, width, height, data)
            log(f"{tex_fmt.name} without textureCompressionBC: "
                f"{'CPU decode' if decoded else 'magenta substitution'}")
            data = decoded or b"\xff\x00\xff\xff"
            if decoded is None:
                width, height = 1, 1
            fmt = VK_FORMAT_R8G8B8A8_UNORM
        else:
            # BC1-BC7/sRGB pass through to the GPU image format;
            # requires textureCompressionBC (enabled in
            # _create_device when reported). UNVERIFIED on hardware.
            fmt = tex_fmt.vk_format
        entry = self._image(width, height, fmt,
                            VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_SAMPLED_BIT,
                            VK_IMAGE_ASPECT_COLOR_BIT)
        entry.update(width=width, height=height, uploaded=False)
        try:
            staging = self._make_buffer(data, VK_BUFFER_USAGE_TRANSFER_SRC_BIT)
        except Exception:
            self._destroy_image(entry)
            raise
        self._textures[key] = entry
        return entry, staging

    def evict_texture(self, handle):
        """Called between synchronous renders. Drop all versions of a handle."""
        for key in list(self._textures):
            if key[0] == handle:
                self._destroy_image(self._textures.pop(key))

    def _trim_textures(self):
        # Only after the fence (or idle). A frame may reference more than the cap.
        for key in list(self._textures):
            if not self._textures[key]["uploaded"]:
                self._destroy_image(self._textures.pop(key))
        while len(self._textures) > TEXTURE_CACHE_LIMIT:
            self._destroy_image(self._textures.popitem(last=False)[1])

    def _pipeline(self, spec, target, generic=None):
        width, height = spec["width"], spec["height"]
        viewport = spec.get("viewport") or (0, 0, width, height)
        flags = spec.get("flags", 0)
        shader_key = tuple(
            hashlib.sha256(spec[k]).digest() if spec.get(k) else None
            for k in ("vert_spv", "frag_spv"))
        stencil_state = spec.get("stencil_state")
        stencil_key = None
        if stencil_state is not None and getattr(stencil_state, "enable", 0):
            stencil_key = (stencil_state.compare_op, stencil_state.reference,
                           stencil_state.compare_mask,
                           stencil_state.write_mask, stencil_state.fail_op,
                           stencil_state.depth_fail_op,
                           stencil_state.pass_op)
        key = (width, height, spec["stride"], tuple(viewport), flags,
               shader_key, target.get("has_depth", "depth" in target),
               target.get("samples", VK_SAMPLE_COUNT_1_BIT),
               target.get("color_attachments", 1), stencil_key,
               generic.layouts if generic else None)
        if key in self._pipelines:
            return self._pipelines[key]
        vk, device = self.vk, self.device
        vert, frag = self._shaders_for(spec)
        stages = (PipelineShaderStageCreateInfo * 2)(
            PipelineShaderStageCreateInfo(
                ST["pipeline_shader_stage"], None, 0,
                VK_SHADER_STAGE_VERTEX_BIT, vert, b"main", None),
            PipelineShaderStageCreateInfo(
                ST["pipeline_shader_stage"], None, 0,
                VK_SHADER_STAGE_FRAGMENT_BIT, frag, b"main", None))
        binding = VertexInputBinding(0, spec["stride"], 0)
        depth = bool(flags & PIPELINE_DEPTH)
        fmt = VK_FORMAT_R32G32B32_SFLOAT if depth else VK_FORMAT_R32G32_SFLOAT
        attrs = [VertexInputAttribute(0, 0, fmt, 0)]
        if flags & PIPELINE_TEXTURED:
            attrs.append(VertexInputAttribute(1, 0, VK_FORMAT_R32G32_SFLOAT,
                                              12 if depth else 8))
        attributes = (VertexInputAttribute * len(attrs))(*attrs)
        vertex_input = PipelineVertexInputState(
            ST["pipeline_vertex_input"], None, 0, 1, ptr(binding), len(attrs),
            ptr(attributes))
        if stencil_key is not None:
            op_state = StencilOpState(
                stencil_state.fail_op, stencil_state.pass_op,
                stencil_state.depth_fail_op, stencil_state.compare_op,
                stencil_state.compare_mask, stencil_state.write_mask,
                stencil_state.reference)
            depth_state = PipelineDepthStencilState(
                ST["pipeline_depth_stencil"], None, 0, depth, depth,
                VK_COMPARE_OP_LESS, 0, 1, op_state, op_state, 0.0, 1.0)
        else:
            depth_state = PipelineDepthStencilState(
                ST["pipeline_depth_stencil"], None, 0, depth, depth,
                VK_COMPARE_OP_LESS)
        assembly = PipelineInputAssemblyState(
            ST["pipeline_input_assembly"], None, 0,
            VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST, 0)
        vx, vy, vw, vh = viewport
        vp = Viewport(float(vx), float(vy), float(vw), float(vh), 0, 1)
        scissor = Rect2D(Offset2D(0, 0), Extent2D(width, height))
        viewport_state = PipelineViewportState(
            ST["pipeline_viewport"], None, 0, 1, ptr(vp), 1, ptr(scissor))
        raster = PipelineRasterizationState(
            ST["pipeline_rasterization"], None, 0, 0, 0,
            VK_POLYGON_MODE_FILL, VK_CULL_MODE_NONE,
            VK_FRONT_FACE_COUNTER_CLOCKWISE, 0, 0, 0, 0, 1.0)
        multisample = PipelineMultisampleState(
            ST["pipeline_multisample"], None, 0,
            target.get("samples", VK_SAMPLE_COUNT_1_BIT),
            0, 1.0, None, 0, 0)
        blend_count = target.get("color_attachments", 1)
        blend_attachments = (ColorBlendAttachment * blend_count)(
            *([ColorBlendAttachment(0, 0, 0, 0, 0, 0, 0, 0xF)]
              * blend_count))
        blend = PipelineColorBlendState(
            ST["pipeline_color_blend"], None, 0, 0, 0, blend_count,
            ptr(blend_attachments), (F32 * 4)(0, 0, 0, 0))
        flags &= DESCRIPTOR_FLAGS
        set_layouts = ()
        if generic:
            set_layouts = generic.handles
        elif flags:
            set_layouts = (U64 * 1)(
                self._descriptor_layout(flags).value)
        push_range = PushConstantRange(
            VK_SHADER_STAGE_ALL_GRAPHICS, 0, PUSH_CONSTANTS_SIZE)
        layout_info = PipelineLayoutCreateInfo(
            ST["pipeline_layout"], None, 0, len(set_layouts),
            ptr(set_layouts) if set_layouts else None,
            1, ptr(push_range))
        layout = U64(0)
        vk.call("vkCreatePipelineLayout", device,
                ctypes.byref(layout_info), None, ctypes.byref(layout))
        pipeline_info = GraphicsPipelineCreateInfo(
            ST["graphics_pipeline"], None, 0, 2,
            ctypes.cast(stages, VP), ptr(vertex_input), ptr(assembly),
            None, ptr(viewport_state), ptr(raster), ptr(multisample),
            ptr(depth_state) if target.get("has_depth", "depth" in target)
            else None,
            ptr(blend), None, layout, target["render_pass"], 0,
            0, -1)
        pipeline = U64(0)
        try:
            vk.call("vkCreateGraphicsPipelines", device, 0, 1,
                    ctypes.byref(pipeline_info), None, ctypes.byref(pipeline))
        except BaseException:
            vk.void("vkDestroyPipelineLayout", device, layout, None)
            raise
        entry = (pipeline, layout)
        self._pipelines[key] = entry
        return entry

    def _record_texture_upload(self, cmd, entry, staging_buffer,
                               stage=VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT,
                               layout=VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL):
        vk = self.vk
        range_ = ImageSubresourceRange(VK_IMAGE_ASPECT_COLOR_BIT, 0, 1,
                                       0, 1)
        to_dst = ImageMemoryBarrier(
            ST["image_memory_barrier"], None, 0,
            VK_ACCESS_TRANSFER_WRITE_BIT, VK_IMAGE_LAYOUT_UNDEFINED,
            VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 0xFFFFFFFF, 0xFFFFFFFF,
            entry["image"], range_)
        vk.void("vkCmdPipelineBarrier", cmd,
                VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,
                VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, None, 0, None, 1,
                ctypes.byref(to_dst))
        copy = BufferImageCopy(
            0, 0, 0, (U32 * 4)(VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1),
            (ctypes.c_int32 * 3)(0, 0, 0),
            Extent3D(entry["width"], entry["height"], 1))
        vk.void("vkCmdCopyBufferToImage", cmd, staging_buffer,
                entry["image"], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1,
                ctypes.byref(copy))
        to_read = ImageMemoryBarrier(
            ST["image_memory_barrier"], None,
            VK_ACCESS_TRANSFER_WRITE_BIT, VK_ACCESS_SHADER_READ_BIT |
            (VK_ACCESS_SHADER_WRITE_BIT if layout == VK_IMAGE_LAYOUT_GENERAL else 0),
            VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
            layout, 0xFFFFFFFF,
            0xFFFFFFFF, entry["image"], range_)
        vk.void("vkCmdPipelineBarrier", cmd,
                VK_PIPELINE_STAGE_TRANSFER_BIT,
                stage, 0, 0, None, 0,
                None, 1, ctypes.byref(to_read))
        return copy

    def _compute_pipeline(self, job, descriptors):
        spirv, entry = job["spirv"], job["entry"] or b"main"
        key = ("compute", hashlib.sha256(spirv).digest(), entry, descriptors.layouts)
        if key in self._pipelines:
            return self._pipelines[key]
        stage = PipelineShaderStageCreateInfo(
            ST["pipeline_shader_stage"], None, 0, VK_SHADER_STAGE_COMPUTE_BIT,
            self._module(spirv), entry, None)
        push = PushConstantRange(VK_SHADER_STAGE_COMPUTE_BIT, 0, PUSH_CONSTANTS_SIZE)
        info = PipelineLayoutCreateInfo(ST["pipeline_layout"], None, 0,
                                        len(descriptors.handles), ptr(descriptors.handles),
                                        1, ptr(push))
        layout, pipeline = U64(), U64()
        self.vk.call("vkCreatePipelineLayout", self.device, ptr(info), None, ptr(layout))
        try:
            create = ComputePipelineCreateInfo(ST["compute_pipeline"], None, 0,
                                               stage, layout, 0, -1)
            self.vk.call("vkCreateComputePipelines", self.device, 0, 1,
                         ptr(create), None, ptr(pipeline))
        except BaseException:
            self.vk.void("vkDestroyPipelineLayout", self.device, layout, None)
            raise
        self._pipelines[key] = pipeline, layout
        return pipeline, layout

    def dispatch_compute(self, job):
        """Execute one snapshot synchronously. UNVERIFIED on Mac/MoltenVK hardware."""
        if self._closed:
            raise VulkanError("VulkanContext is closed")
        notes = []
        result = {"buffers": {}, "textures": {}, "degraded": notes}
        indirect = job.get("indirect")
        if indirect is None and 0 in job["groups"]:
            notes.append("zero dispatch skipped")
            return result
        if not self._has_compute:
            notes.append("queue lacks compute support, dispatch skipped")
            return result
        if indirect is not None:
            handle, offset = indirect
            if (not handle or offset < 0 or offset % 4 or
                    offset + 12 > len(job["buffers"].get(handle, b""))):
                notes.append("missing or invalid indirect buffer, dispatch skipped")
                return result
        descriptors = _Descriptors(self, job, notes, True)
        pipeline, layout = self._compute_pipeline(job, descriptors)
        vk, device, cmd = self.vk, self.device, self.cmd
        compute = VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT
        transfer = VK_PIPELINE_STAGE_TRANSFER_BIT

        def barrier(src, dst, writes, reads):
            memory = MemoryBarrier(ST["memory_barrier"], None, writes, reads)
            vk.void("vkCmdPipelineBarrier", cmd, src, dst, 0, 1, ptr(memory),
                    0, None, 0, None)

        with ExitStack() as cleanup:
            vk.call("vkResetCommandBuffer", cmd, 0)
            begin = CommandBufferBeginInfo(ST["command_buffer_begin"], None, 0, None)
            vk.call("vkBeginCommandBuffer", cmd, ptr(begin))
            descriptors.prepare(cleanup)
            barrier(transfer, compute, VK_ACCESS_TRANSFER_WRITE_BIT,
                    VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT)
            vk.void("vkCmdBindPipeline", cmd, VK_PIPELINE_BIND_POINT_COMPUTE, pipeline)
            descriptors.bind(layout)
            push = job.get("push_constants", b"")[:PUSH_CONSTANTS_SIZE]
            if push:
                push += bytes(-len(push) % 4)
                data = ctypes.create_string_buffer(push, len(push))
                vk.void("vkCmdPushConstants", cmd, layout, VK_SHADER_STAGE_COMPUTE_BIT,
                        0, len(push), ptr(data))
            if indirect is None:
                vk.void("vkCmdDispatch", cmd, *job["groups"])
            else:
                vk.void("vkCmdDispatchIndirect", cmd, descriptors.buffer(handle)[0], offset)
            barrier(compute, transfer | VK_PIPELINE_STAGE_HOST_BIT,
                    VK_ACCESS_SHADER_WRITE_BIT, VK_ACCESS_TRANSFER_READ_BIT | VK_ACCESS_HOST_READ_BIT)
            descriptors.copy_storage_images()
            vk.call("vkEndCommandBuffer", cmd)
            vk.call("vkResetFences", device, 1, ptr(self.fence))
            cmds = (VP * 1)(cmd)
            submit = SubmitInfo(ST["submit"], None, 0, None, None, 1, ptr(cmds), 0, None)
            vk.call("vkQueueSubmit", self.queue, 1, ptr(submit), self.fence)
            try:
                vk.call("vkWaitForFences", device, 1, ptr(self.fence), 1, 10_000_000_000)
            except BaseException:
                vk.call("vkDeviceWaitIdle", device)
                raise
            descriptors.readback(result)
        return result

    # -- per frame --------------------------------------------------------
    def render(self, spec, readback=True):
        import time
        if self._closed:
            raise VulkanError("VulkanContext is closed")
        vk, device, cmd = self.vk, self.device, self.cmd
        width, height = spec["width"], spec["height"]
        timings = {}
        t0 = time.perf_counter()
        # Also accept legacy callers with shared bindings on the frame.
        draws = [{**spec, **draw} for draw in spec["draws"]]
        depth = any(d.get("flags", 0) & PIPELINE_DEPTH for d in draws)
        stencil = any(getattr(d.get("stencil_state"), "enable", 0)
                      for d in draws)
        msaa = any(d.get("flags", 0) & PIPELINE_MSAA4 for d in draws)
        target = self._target(
            width, height, depth, stencil=stencil, msaa=msaa,
            color_attachments=spec.get("color_attachments", 1))
        # Generic graphics snapshots live for this frame. Storage writes
        # are not read back or propagated between draws.
        self.last_descriptor_notes = []
        generic = [_Descriptors(self, d["generic"], self.last_descriptor_notes, False)
                   if d.get("generic") is not None else None for d in draws]
        pipelines = [self._pipeline(draw, target, g) for draw, g in zip(draws, generic)]
        self._prepare_pool(sum(bool(d.get("flags", 0) & DESCRIPTOR_FLAGS)
                               for d, g in zip(draws, generic) if not g))
        timings["setup_cache_s"] = time.perf_counter() - t0

        cleanup = ExitStack()
        temps = []
        buffers = {}
        uploads = []
        bindings = []
        pending = False

        def buffer(data, usage):
            key = (id(data), usage)
            if key not in buffers:
                payload = data[:64] if usage == VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT else data
                allocation = self._make_buffer(payload, usage)
                temps.append(allocation)
                buffers[key] = allocation[0]
            return buffers[key]

        try:
            t0 = time.perf_counter()
            for draw, g in zip(draws, generic):
                flags = 0 if g else draw.get("flags", 0) & DESCRIPTOR_FLAGS
                vertex = buffer(draw["vertex_data"], VK_BUFFER_USAGE_VERTEX_BUFFER_BIT)
                index = texture = uniform = descriptor = None
                if draw["kind"] == "indexed":
                    index = buffer(draw["index_data"], VK_BUFFER_USAGE_INDEX_BUFFER_BIT)
                if flags & PIPELINE_TEXTURED:
                    texture, staging = self._texture(draw["texture"])
                    if staging is not None:
                        temps.append(staging)
                        uploads.append((texture, staging[0]))
                if flags & PIPELINE_UNIFORM_MVP:
                    uniform = buffer(draw["uniform_data"], VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT)
                if flags:
                    descriptor = self._descriptor_set(flags, uniform, texture)
                bindings.append((vertex, index, g or descriptor))
            timings["upload_s"] = time.perf_counter() - t0

            t0 = time.perf_counter()
            vk.call("vkResetCommandBuffer", cmd, 0)
            begin = CommandBufferBeginInfo(ST["command_buffer_begin"],
                                           None, 0, None)
            vk.call("vkBeginCommandBuffer", cmd, ctypes.byref(begin))
            for texture, staging_buffer in uploads:
                self._record_texture_upload(cmd, texture, staging_buffer)
            for g in generic:
                if g:
                    g.prepare(cleanup)
            # One clear value per attachment, in _target order:
            # color (x2 per attachment under MSAA: MSAA + resolve),
            # then depth/stencil (float depth, uint32 stencil).
            clears = []
            for _ in range(target.get("color_attachments", 1)):
                clears.append(ClearValue((F32 * 4)(*spec["clear"])))
                if msaa:
                    clears.append(ClearValue((F32 * 4)(*spec["clear"])))
            if depth or stencil:
                clears.append(ClearValue((F32 * 4)(1, 0, 0, 0)))
            clears = (ClearValue * len(clears))(*clears)
            rp_begin = RenderPassBeginInfo(
                ST["render_pass_begin"], None, target["render_pass"],
                target["framebuffer"],
                Rect2D(Offset2D(0, 0), Extent2D(width, height)), len(clears),
                ptr(clears))
            vk.void("vkCmdBeginRenderPass", cmd, ctypes.byref(rp_begin),
                    VK_SUBPASS_CONTENTS_INLINE)
            for draw, (pipeline, layout), binding in zip(draws, pipelines, bindings):
                vbuffer, index, descriptor_set = binding
                vk.void("vkCmdBindPipeline", cmd,
                        VK_PIPELINE_BIND_POINT_GRAPHICS, pipeline)
                offsets = (U64 * 1)(0)
                vertices = (U64 * 1)(vbuffer.value)
                vk.void("vkCmdBindVertexBuffers", cmd, 0, 1, vertices, offsets)
                if isinstance(descriptor_set, _Descriptors):
                    descriptor_set.bind(layout)
                elif descriptor_set is not None:
                    sets = (U64 * 1)(descriptor_set.value)
                    vk.void("vkCmdBindDescriptorSets", cmd,
                            VK_PIPELINE_BIND_POINT_GRAPHICS, layout, 0, 1,
                            sets, 0, None)
                push = draw.get("push_constants") or b""
                if push:
                    push = push[:PUSH_CONSTANTS_SIZE]
                    # vkCmdPushConstants size must be a multiple of 4.
                    push += bytes(-len(push) % 4)
                    buf = ctypes.create_string_buffer(push, len(push))
                    vk.void("vkCmdPushConstants", cmd, layout,
                            VK_SHADER_STAGE_ALL_GRAPHICS, 0, len(push),
                            ctypes.cast(buf, VP))
                if draw["kind"] == "indexed":
                    vk.void("vkCmdBindIndexBuffer", cmd,
                            index, 0,
                            0 if draw["index_size"] == 2 else 1)
                    vk.void("vkCmdDrawIndexed", cmd,
                            draw["index_count"],
                            draw.get("instance_count", 1),
                            draw["first_index"], draw["vertex_offset"],
                            draw.get("first_instance", 0))
                else:
                    vk.void("vkCmdDraw", cmd, draw["vertex_count"],
                            draw.get("instance_count", 1),
                            draw["first_vertex"],
                            draw.get("first_instance", 0))
            vk.void("vkCmdEndRenderPass", cmd)
            if readback:
                copy = BufferImageCopy(
                    0, 0, 0, (U32 * 4)(VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1),
                    (ctypes.c_int32 * 3)(0, 0, 0),
                    Extent3D(width, height, 1))
                vk.void("vkCmdCopyImageToBuffer", cmd, target["image"],
                        VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                        target["readback"], 1, ctypes.byref(copy))
            vk.call("vkEndCommandBuffer", cmd)
            timings["record_s"] = time.perf_counter() - t0

            t0 = time.perf_counter()
            vk.call("vkResetFences", device, 1, ctypes.byref(self.fence))
            cmds = (VP * 1)(cmd)
            submit = SubmitInfo(ST["submit"], None, 0, None, None, 1,
                                ctypes.cast(cmds, VP), 0, None)
            vk.call("vkQueueSubmit", self.queue, 1,
                    ctypes.byref(submit), self.fence)
            pending = True
            # Present ack is only sent after this wait (GPU completion).
            vk.call("vkWaitForFences", device, 1,
                    ctypes.byref(self.fence), 1, 10_000_000_000)
            timings["submit_fence_s"] = time.perf_counter() - t0
            pending = False
            for texture, _ in uploads:
                texture["uploaded"] = True

            if readback:
                t0 = time.perf_counter()
                mapped = VP()
                vk.call("vkMapMemory", device, target["readback_mem"], 0,
                        width * height * 4, 0, ctypes.byref(mapped))
                pixels = ctypes.string_at(mapped.value, width * height * 4)
                vk.void("vkUnmapMemory", device, target["readback_mem"])
                timings["readback_s"] = time.perf_counter() - t0
            else:
                pixels = None
                timings["readback_s"] = 0.0
        finally:
            if pending:  # Fence timeout: avoid freeing in-flight allocations.
                vk.call("vkDeviceWaitIdle", device)
            cleanup.close()
            for handle, memory in temps:
                self._destroy_buffer(handle, memory)
            self._trim_textures()
        self.last_timings = timings
        self.frames_rendered += 1
        return pixels

    def close(self):
        if self._closed:
            return
        self._closed = True
        vk = self.vk
        if self.device.value:
            device = self.device
            vk.call("vkDeviceWaitIdle", device)
            for entry in self._textures.values():
                self._destroy_image(entry)
            self._textures.clear()
            if self._sampler.value:
                vk.void("vkDestroySampler", device, self._sampler, None)
                self._sampler = U64(0)
            if self._descriptor_pool.value:
                vk.void("vkDestroyDescriptorPool", device,
                        self._descriptor_pool, None)
                self._descriptor_pool = U64(0)
            for layout in self._descriptor_layouts.values():
                vk.void("vkDestroyDescriptorSetLayout", device, layout,
                        None)
            self._descriptor_layouts.clear()
            for pipeline, layout in self._pipelines.values():
                vk.void("vkDestroyPipeline", device, pipeline, None)
                vk.void("vkDestroyPipelineLayout", device, layout, None)
            self._pipelines.clear()
            for module in self._shader_cache.values():
                vk.void("vkDestroyShaderModule", device, module, None)
            self._shader_cache.clear()
            self._shader_modules = None
            for target in self._targets.values():
                vk.void("vkDestroyFramebuffer", device,
                        target["framebuffer"], None)
                vk.void("vkDestroyRenderPass", device,
                        target["render_pass"], None)
                self._destroy_image(target)
                for extra in target.get("extra_images", []):
                    self._destroy_image(extra)
                if "depth" in target:
                    self._destroy_image(target["depth"])
                self._destroy_buffer(target["readback"],
                                     target["readback_mem"])
            self._targets.clear()
            if self.fence.value:
                vk.void("vkDestroyFence", device, self.fence, None)
            if self.pool.value:
                vk.void("vkDestroyCommandPool", device, self.pool, None)
            vk.void("vkDestroyDevice", device, None)
            self.device = VP()
        if self.instance.value:
            vk.void("vkDestroyInstance", self.instance, None)
            self.instance = VP()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def render_frame(spec, vert_spv=None, frag_spv=None, context=None, readback=True):
    """Render one frame spec offscreen; return RGBA8 bytes or None if readback is disabled.

    With context=None a throwaway VulkanContext is created and closed
    (single-shot tool path). The receiver passes a persistent
    context so setup cost is paid once per session, not per frame.
    """
    if context is not None:
        return context.render(spec) if readback else context.render(spec, readback=False)
    with VulkanContext(vert_spv, frag_spv) as ctx:
        return ctx.render(spec) if readback else ctx.render(spec, readback=False)
