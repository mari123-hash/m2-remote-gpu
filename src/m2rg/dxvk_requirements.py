"""DXVK 3.2.1 hard requirements, single source of truth.

Distilled from docs/dxvk-requirements.md (DXVK 3.2.1 source
getFeatureList() require=true items checkable from vulkaninfo JSON).
Used by tools/vulkaninfo_check.py (screening a real device) and by
m2rg.icd_caps (validating the virtual ICD declaration manifest).
"""
from __future__ import annotations



def _req(struct, names):
    return [(struct, n, n) for n in names.split()]


# (feature struct, field, label)
REQUIRED_FEATURES = (
    _req("VkPhysicalDeviceFeatures",
         "depthBiasClamp depthClamp dualSrcBlend fillModeNonSolid "
         "fragmentStoresAndAtomics fullDrawIndexUint32 geometryShader "
         "imageCubeArray independentBlend multiDrawIndirect multiViewport "
         "occlusionQueryPrecise robustBufferAccess sampleRateShading "
         "samplerAnisotropy shaderClipDistance shaderCullDistance "
         "shaderImageGatherExtended shaderInt16 shaderInt64 "
         "shaderSampledImageArrayDynamicIndexing textureCompressionBC")
    + _req("VkPhysicalDeviceVulkan11Features",
           "shaderDrawParameters storageBuffer16BitAccess")
    + _req("VkPhysicalDeviceVulkan12Features",
           "bufferDeviceAddress descriptorIndexing "
           "descriptorBindingSampledImageUpdateAfterBind "
           "descriptorBindingUpdateUnusedWhilePending "
           "descriptorBindingPartiallyBound storageBuffer8BitAccess "
           "hostQueryReset runtimeDescriptorArray samplerMirrorClampToEdge "
           "scalarBlockLayout shaderInt8 timelineSemaphore "
           "uniformBufferStandardLayout vulkanMemoryModel")
    + _req("VkPhysicalDeviceVulkan13Features",
           "inlineUniformBlock computeFullSubgroups dynamicRendering "
           "maintenance4 shaderDemoteToHelperInvocation "
           "shaderZeroInitializeWorkgroupMemory subgroupSizeControl "
           "synchronization2")
    + _req("VkPhysicalDeviceRobustness2FeaturesKHR",
           "robustBufferAccess2 nullDescriptor")
    + _req("VkPhysicalDeviceVulkan14Features", "maintenance5 maintenance6")
)

REQUIRED_EXTENSIONS = [
    "VK_EXT_depth_clip_enable",
    "VK_KHR_maintenance5",
    "VK_KHR_maintenance6",
    "VK_KHR_load_store_op_none",
    "VK_EXT_robustness2",
    "VK_KHR_swapchain",
]

# The five requirements the measured M2 / MoltenVK 1.4.2 device does NOT
# meet (docs/vulkaninfo-m2-verdict.md, 2026-12-19). The virtual ICD
# declares these honestly as absent; a DXVK fork relaxes the require
# checks. Nothing may silently move an item in or out of this set
# without a new hardware measurement.
KNOWN_MISSING_FEATURES = frozenset({
    "geometryShader",
    "shaderCullDistance",
    "robustBufferAccess2",
    "nullDescriptor",
})
KNOWN_MISSING_EXTENSIONS = frozenset({"VK_EXT_depth_clip_enable"})

MIN_PUSH_CONSTANTS = 256
