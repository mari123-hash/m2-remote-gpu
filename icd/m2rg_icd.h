#ifndef M2RG_ICD_H
#define M2RG_ICD_H
/* Standalone 64-bit Vulkan ABI subset. Do not include with SDK headers. */
#include <stdint.h>
#include <stddef.h>
#if UINTPTR_MAX != UINT64_MAX
#error "m2rg ICD requires a 64-bit target"
#endif
#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#define CALL __stdcall
#else
#define EXPORT __attribute__((visibility("default")))
#define CALL
#endif
typedef int32_t VkResult;
typedef uint32_t VkBool32;
typedef void (CALL *PFN_vkVoidFunction)(void);
typedef struct Instance *VkInstance;
typedef struct Physical *VkPhysicalDevice;
typedef struct Device *VkDevice;
typedef struct VkAllocationCallbacks VkAllocationCallbacks;
enum {
    VK_NOT_READY = 1, VK_TIMEOUT = 2, VK_EVENT_SET = 3, VK_EVENT_RESET = 4,
    VK_ERROR_OUT_OF_DEVICE_MEMORY = -2, VK_ERROR_MEMORY_MAP_FAILED = -5,
    VK_SUCCESS = 0, VK_INCOMPLETE = 5, VK_ERROR_OUT_OF_HOST_MEMORY = -1,
    VK_ERROR_INITIALIZATION_FAILED = -3, VK_ERROR_LAYER_NOT_PRESENT = -6,
    VK_ERROR_EXTENSION_NOT_PRESENT = -7, VK_ERROR_FEATURE_NOT_PRESENT = -8,
    VK_ERROR_INCOMPATIBLE_DRIVER = -9, VK_ERROR_FORMAT_NOT_SUPPORTED = -11,
    VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DESCRIPTOR_INDEXING_PROPERTIES = 1000161002,
    VK_STRUCTURE_TYPE_DEVICE_QUEUE_INFO_2 = 1000145003,
    VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2 = 1000059001,
    VK_STRUCTURE_TYPE_FORMAT_PROPERTIES_2 = 1000059002,
    VK_STRUCTURE_TYPE_IMAGE_FORMAT_PROPERTIES_2 = 1000059003,
    VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_IMAGE_FORMAT_INFO_2 = 1000059004,
    VK_STRUCTURE_TYPE_QUEUE_FAMILY_PROPERTIES_2 = 1000059005,
    VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MEMORY_PROPERTIES_2 = 1000059006,
    VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2 = 1000059000,
    VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ROBUSTNESS_2_FEATURES_EXT = 1000286000
};
typedef struct {
    VkBool32 robustBufferAccess, fullDrawIndexUint32, imageCubeArray, independentBlend,
        geometryShader, tessellationShader, sampleRateShading, dualSrcBlend, logicOp,
        multiDrawIndirect, drawIndirectFirstInstance, depthClamp, depthBiasClamp,
        fillModeNonSolid, depthBounds, wideLines, largePoints, alphaToOne, multiViewport,
        samplerAnisotropy, textureCompressionETC2, textureCompressionASTC_LDR,
        textureCompressionBC, occlusionQueryPrecise, pipelineStatisticsQuery,
        vertexPipelineStoresAndAtomics, fragmentStoresAndAtomics,
        shaderTessellationAndGeometryPointSize, shaderImageGatherExtended,
        shaderStorageImageExtendedFormats, shaderStorageImageMultisample,
        shaderStorageImageReadWithoutFormat, shaderStorageImageWriteWithoutFormat,
        shaderUniformBufferArrayDynamicIndexing, shaderSampledImageArrayDynamicIndexing,
        shaderStorageBufferArrayDynamicIndexing, shaderStorageImageArrayDynamicIndexing,
        shaderClipDistance, shaderCullDistance, shaderFloat64, shaderInt64, shaderInt16,
        shaderResourceResidency, shaderResourceMinLod, sparseBinding, sparseResidencyBuffer,
        sparseResidencyImage2D, sparseResidencyImage3D, sparseResidency2Samples,
        sparseResidency4Samples, sparseResidency8Samples, sparseResidency16Samples,
        sparseResidencyAliased, variableMultisampleRate, inheritedQueries;
} VkPhysicalDeviceFeatures;
typedef struct {
    uint32_t sType;
    void *pNext;
    VkPhysicalDeviceFeatures features;
} VkPhysicalDeviceFeatures2;
typedef struct {
    uint32_t sType;
    void *pNext;
    VkBool32 robustBufferAccess2, robustImageAccess2, nullDescriptor;
} VkPhysicalDeviceRobustness2FeaturesEXT;
typedef struct {
    uint32_t maxImageDimension1D;
    uint32_t maxImageDimension2D;
    uint32_t maxImageDimension3D;
    uint32_t maxImageDimensionCube;
    uint32_t maxImageArrayLayers;
    uint32_t maxTexelBufferElements;
    uint32_t maxUniformBufferRange;
    uint32_t maxStorageBufferRange;
    uint32_t maxPushConstantsSize;
    uint32_t maxMemoryAllocationCount;
    uint32_t maxSamplerAllocationCount;
    uint64_t bufferImageGranularity;
    uint64_t sparseAddressSpaceSize;
    uint32_t maxBoundDescriptorSets;
    uint32_t maxPerStageDescriptorSamplers;
    uint32_t maxPerStageDescriptorUniformBuffers;
    uint32_t maxPerStageDescriptorStorageBuffers;
    uint32_t maxPerStageDescriptorSampledImages;
    uint32_t maxPerStageDescriptorStorageImages;
    uint32_t maxPerStageDescriptorInputAttachments;
    uint32_t maxPerStageResources;
    uint32_t maxDescriptorSetSamplers;
    uint32_t maxDescriptorSetUniformBuffers;
    uint32_t maxDescriptorSetUniformBuffersDynamic;
    uint32_t maxDescriptorSetStorageBuffers;
    uint32_t maxDescriptorSetStorageBuffersDynamic;
    uint32_t maxDescriptorSetSampledImages;
    uint32_t maxDescriptorSetStorageImages;
    uint32_t maxDescriptorSetInputAttachments;
    uint32_t maxVertexInputAttributes;
    uint32_t maxVertexInputBindings;
    uint32_t maxVertexInputAttributeOffset;
    uint32_t maxVertexInputBindingStride;
    uint32_t maxVertexOutputComponents;
    uint32_t maxTessellationGenerationLevel;
    uint32_t maxTessellationPatchSize;
    uint32_t maxTessellationControlPerVertexInputComponents;
    uint32_t maxTessellationControlPerVertexOutputComponents;
    uint32_t maxTessellationControlPerPatchOutputComponents;
    uint32_t maxTessellationControlTotalOutputComponents;
    uint32_t maxTessellationEvaluationInputComponents;
    uint32_t maxTessellationEvaluationOutputComponents;
    uint32_t maxGeometryShaderInvocations;
    uint32_t maxGeometryInputComponents;
    uint32_t maxGeometryOutputComponents;
    uint32_t maxGeometryOutputVertices;
    uint32_t maxGeometryTotalOutputComponents;
    uint32_t maxFragmentInputComponents;
    uint32_t maxFragmentOutputAttachments;
    uint32_t maxFragmentDualSrcAttachments;
    uint32_t maxFragmentCombinedOutputResources;
    uint32_t maxComputeSharedMemorySize;
    uint32_t maxComputeWorkGroupCount[3];
    uint32_t maxComputeWorkGroupInvocations;
    uint32_t maxComputeWorkGroupSize[3];
    uint32_t subPixelPrecisionBits;
    uint32_t subTexelPrecisionBits;
    uint32_t mipmapPrecisionBits;
    uint32_t maxDrawIndexedIndexValue;
    uint32_t maxDrawIndirectCount;
    float maxSamplerLodBias;
    float maxSamplerAnisotropy;
    uint32_t maxViewports;
    uint32_t maxViewportDimensions[2];
    float viewportBoundsRange[2];
    uint32_t viewportSubPixelBits;
    size_t minMemoryMapAlignment;
    uint64_t minTexelBufferOffsetAlignment;
    uint64_t minUniformBufferOffsetAlignment;
    uint64_t minStorageBufferOffsetAlignment;
    uint32_t minTexelOffset;
    uint32_t maxTexelOffset;
    uint32_t minTexelGatherOffset;
    uint32_t maxTexelGatherOffset;
    float minInterpolationOffset;
    float maxInterpolationOffset;
    uint32_t subPixelInterpolationOffsetBits;
    uint32_t maxFramebufferWidth;
    uint32_t maxFramebufferHeight;
    uint32_t maxFramebufferLayers;
    uint32_t framebufferColorSampleCounts;
    uint32_t framebufferDepthSampleCounts;
    uint32_t framebufferStencilSampleCounts;
    uint32_t framebufferNoAttachmentsSampleCounts;
    uint32_t maxColorAttachments;
    uint32_t sampledImageColorSampleCounts;
    uint32_t sampledImageIntegerSampleCounts;
    uint32_t sampledImageDepthSampleCounts;
    uint32_t sampledImageStencilSampleCounts;
    uint32_t storageImageSampleCounts;
    uint32_t maxSampleMaskWords;
    VkBool32 timestampComputeAndGraphics;
    float timestampPeriod;
    uint32_t maxClipDistances;
    uint32_t maxCullDistances;
    uint32_t maxCombinedClipAndCullDistances;
    uint32_t discreteQueuePriorities;
    float pointSizeRange[2];
    float lineWidthRange[2];
    float pointSizeGranularity;
    float lineWidthGranularity;
    VkBool32 strictLines;
    VkBool32 standardSampleLocations;
    uint64_t optimalBufferCopyOffsetAlignment;
    uint64_t optimalBufferCopyRowPitchAlignment;
    uint64_t nonCoherentAtomSize;
} VkPhysicalDeviceLimits;
typedef struct {
    uint32_t apiVersion, driverVersion, vendorID, deviceID, deviceType;
    char deviceName[256];
    uint8_t pipelineCacheUUID[16];
    VkPhysicalDeviceLimits limits;
    uint32_t sparseProperties[5];
} VkPhysicalDeviceProperties;
typedef struct {
    uint32_t queueFlags, queueCount, timestampValidBits, minImageTransferGranularity[3];
} VkQueueFamilyProperties;
typedef struct { char extensionName[256]; uint32_t specVersion; } VkExtensionProperties;
typedef struct VkLayerProperties VkLayerProperties;
typedef struct {
    uint32_t sType;
    const void *pNext;
    uint32_t flags;
    const void *pApplicationInfo;
    uint32_t enabledLayerCount;
    const char *const *ppEnabledLayerNames;
    uint32_t enabledExtensionCount;
    const char *const *ppEnabledExtensionNames;
} VkInstanceCreateInfo;
typedef struct {
    uint32_t sType;
    const void *pNext;
    uint32_t flags, queueFamilyIndex, queueCount;
    const float *pQueuePriorities;
} VkDeviceQueueCreateInfo;
typedef struct {
    uint32_t sType;
    const void *pNext;
    uint32_t flags, queueCreateInfoCount;
    const VkDeviceQueueCreateInfo *pQueueCreateInfos;
    uint32_t enabledLayerCount;
    const char *const *ppEnabledLayerNames;
    uint32_t enabledExtensionCount;
    const char *const *ppEnabledExtensionNames;
    const VkPhysicalDeviceFeatures *pEnabledFeatures;
} VkDeviceCreateInfo;

typedef struct Queue *VkQueue;
typedef uint32_t VkFormat, VkImageType, VkImageTiling, VkImageUsageFlags, VkImageCreateFlags;
typedef struct {
    uint32_t sType;
    const void *pNext;
    uint32_t flags, queueFamilyIndex, queueIndex;
} VkDeviceQueueInfo2;
typedef struct { uint32_t propertyFlags, heapIndex; } VkMemoryType;
typedef struct { uint64_t size; uint32_t flags; } VkMemoryHeap;
typedef struct {
    uint32_t memoryTypeCount;
    VkMemoryType memoryTypes[32];
    uint32_t memoryHeapCount;
    VkMemoryHeap memoryHeaps[16];
} VkPhysicalDeviceMemoryProperties;
typedef struct {
    uint32_t linearTilingFeatures, optimalTilingFeatures, bufferFeatures;
} VkFormatProperties;
typedef struct { uint32_t width, height, depth; } VkExtent3D;
typedef struct {
    VkExtent3D maxExtent;
    uint32_t maxMipLevels, maxArrayLayers, sampleCounts;
    uint64_t maxResourceSize;
} VkImageFormatProperties;
typedef struct {
    uint32_t sType;
    const void *pNext;
    VkFormat format;
    VkImageType type;
    VkImageTiling tiling;
    VkImageUsageFlags usage;
    VkImageCreateFlags flags;
} VkPhysicalDeviceImageFormatInfo2;
typedef struct {
    uint32_t sType;
    void *pNext;
    uint32_t maxUpdateAfterBindDescriptorsInAllPools;
    uint32_t omitted[10];
    uint32_t maxPerStageDescriptorUpdateAfterBindSampledImages;
    uint32_t tail[11];
} VkPhysicalDeviceDescriptorIndexingProperties;
typedef struct { uint32_t sType; void *pNext; VkPhysicalDeviceProperties properties; } VkPhysicalDeviceProperties2;
typedef struct { uint32_t sType; void *pNext; VkPhysicalDeviceMemoryProperties memoryProperties; } VkPhysicalDeviceMemoryProperties2;
typedef struct { uint32_t sType; void *pNext; VkFormatProperties formatProperties; } VkFormatProperties2;
typedef struct { uint32_t sType; void *pNext; VkImageFormatProperties imageFormatProperties; } VkImageFormatProperties2;
typedef struct { uint32_t sType; void *pNext; VkQueueFamilyProperties queueFamilyProperties; } VkQueueFamilyProperties2;
typedef uint32_t VkSampleCountFlags;
typedef struct {
    VkExtent3D imageGranularity;
    uint32_t aspectMask, flags;
} VkSparseImageFormatProperties;
typedef struct {
    uint32_t sType;
    const void *pNext;
    VkFormat format;
    VkImageType type;
    VkSampleCountFlags samples;
    VkImageUsageFlags usage;
    VkImageTiling tiling;
} VkPhysicalDeviceSparseImageFormatInfo2;
typedef struct {
    uint32_t sType;
    void *pNext;
    VkSparseImageFormatProperties properties;
} VkSparseImageFormatProperties2;

EXPORT void CALL vkGetPhysicalDeviceQueueFamilyProperties2(VkPhysicalDevice physical, uint32_t *count,
    VkQueueFamilyProperties2 *out);
EXPORT VkResult CALL vkEnumerateDeviceLayerProperties(VkPhysicalDevice physical, uint32_t *count,
    VkLayerProperties *out);
EXPORT void CALL vkGetPhysicalDeviceProperties2(VkPhysicalDevice physical,
    VkPhysicalDeviceProperties2 *out);
EXPORT void CALL vkGetPhysicalDeviceMemoryProperties(VkPhysicalDevice physical,
    VkPhysicalDeviceMemoryProperties *out);
EXPORT void CALL vkGetPhysicalDeviceMemoryProperties2(VkPhysicalDevice physical,
    VkPhysicalDeviceMemoryProperties2 *out);
EXPORT void CALL vkGetPhysicalDeviceFormatProperties(VkPhysicalDevice physical, VkFormat format,
    VkFormatProperties *out);
EXPORT void CALL vkGetPhysicalDeviceFormatProperties2(VkPhysicalDevice physical, VkFormat format,
    VkFormatProperties2 *out);
EXPORT VkResult CALL vkGetPhysicalDeviceImageFormatProperties(VkPhysicalDevice physical,
    VkFormat format, VkImageType type, VkImageTiling tiling, VkImageUsageFlags usage,
    VkImageCreateFlags flags, VkImageFormatProperties *out);
EXPORT VkResult CALL vkGetPhysicalDeviceImageFormatProperties2(VkPhysicalDevice physical,
    const VkPhysicalDeviceImageFormatInfo2 *info, VkImageFormatProperties2 *out);
EXPORT void CALL vkGetDeviceQueue(VkDevice device, uint32_t family, uint32_t index, VkQueue *out);
EXPORT void CALL vkGetDeviceQueue2(VkDevice device, const VkDeviceQueueInfo2 *info, VkQueue *out);
EXPORT VkResult CALL vkDeviceWaitIdle(VkDevice device);
EXPORT VkResult CALL vkQueueWaitIdle(VkQueue queue);
EXPORT VkResult CALL vk_icdNegotiateLoaderICDInterfaceVersion(uint32_t *);
EXPORT PFN_vkVoidFunction CALL vk_icdGetInstanceProcAddr(VkInstance, const char *);
EXPORT PFN_vkVoidFunction CALL vk_icdGetPhysicalDeviceProcAddr(VkInstance, const char *);
EXPORT void CALL vkGetPhysicalDeviceSparseImageFormatProperties(VkPhysicalDevice, VkFormat,
    VkImageType, VkSampleCountFlags, VkImageUsageFlags, VkImageTiling, uint32_t *,
    VkSparseImageFormatProperties *);
EXPORT void CALL vkGetPhysicalDeviceSparseImageFormatProperties2(VkPhysicalDevice,
    const VkPhysicalDeviceSparseImageFormatInfo2 *, uint32_t *, VkSparseImageFormatProperties2 *);
EXPORT VkResult CALL vkEnumerateInstanceVersion(uint32_t *);
EXPORT VkResult CALL vkEnumerateInstanceExtensionProperties(const char *, uint32_t *,
    VkExtensionProperties *);
EXPORT VkResult CALL vkEnumerateInstanceLayerProperties(uint32_t *, VkLayerProperties *);
EXPORT VkResult CALL vkCreateInstance(const VkInstanceCreateInfo *, const VkAllocationCallbacks *,
    VkInstance *);
EXPORT void CALL vkDestroyInstance(VkInstance, const VkAllocationCallbacks *);
EXPORT VkResult CALL vkEnumeratePhysicalDevices(VkInstance, uint32_t *, VkPhysicalDevice *);
EXPORT void CALL vkGetPhysicalDeviceProperties(VkPhysicalDevice, VkPhysicalDeviceProperties *);
EXPORT void CALL vkGetPhysicalDeviceFeatures(VkPhysicalDevice, VkPhysicalDeviceFeatures *);
EXPORT void CALL vkGetPhysicalDeviceFeatures2(VkPhysicalDevice, VkPhysicalDeviceFeatures2 *);
EXPORT void CALL vkGetPhysicalDeviceQueueFamilyProperties(VkPhysicalDevice, uint32_t *,
    VkQueueFamilyProperties *);
EXPORT VkResult CALL vkEnumerateDeviceExtensionProperties(VkPhysicalDevice, const char *, uint32_t *,
    VkExtensionProperties *);
EXPORT VkResult CALL vkCreateDevice(VkPhysicalDevice, const VkDeviceCreateInfo *,
    const VkAllocationCallbacks *, VkDevice *);
EXPORT void CALL vkDestroyDevice(VkDevice, const VkAllocationCallbacks *);
EXPORT PFN_vkVoidFunction CALL vkGetDeviceProcAddr(VkDevice, const char *);
typedef struct {
    uint32_t sType; void *pNext;
    VkBool32 storageBuffer16BitAccess, uniformAndStorageBuffer16BitAccess,
        storagePushConstant16, storageInputOutput16, multiview, multiviewGeometryShader,
        multiviewTessellationShader, variablePointersStorageBuffer, variablePointers,
        protectedMemory, samplerYcbcrConversion, shaderDrawParameters;
} VkPhysicalDeviceVulkan11Features;
typedef struct {
    uint32_t sType; void *pNext;
    VkBool32 samplerMirrorClampToEdge, drawIndirectCount, storageBuffer8BitAccess,
        uniformAndStorageBuffer8BitAccess, storagePushConstant8, shaderBufferInt64Atomics,
        shaderSharedInt64Atomics, shaderFloat16, shaderInt8, descriptorIndexing,
        shaderInputAttachmentArrayDynamicIndexing, shaderUniformTexelBufferArrayDynamicIndexing,
        shaderStorageTexelBufferArrayDynamicIndexing,
        shaderUniformBufferArrayNonUniformIndexing, shaderSampledImageArrayNonUniformIndexing,
        shaderStorageBufferArrayNonUniformIndexing, shaderStorageImageArrayNonUniformIndexing,
        shaderInputAttachmentArrayNonUniformIndexing,
        shaderUniformTexelBufferArrayNonUniformIndexing,
        shaderStorageTexelBufferArrayNonUniformIndexing,
        descriptorBindingUniformBufferUpdateAfterBind,
        descriptorBindingSampledImageUpdateAfterBind,
        descriptorBindingStorageImageUpdateAfterBind,
        descriptorBindingStorageBufferUpdateAfterBind,
        descriptorBindingUniformTexelBufferUpdateAfterBind,
        descriptorBindingStorageTexelBufferUpdateAfterBind,
        descriptorBindingUpdateUnusedWhilePending, descriptorBindingPartiallyBound,
        descriptorBindingVariableDescriptorCount, runtimeDescriptorArray, samplerFilterMinmax,
        scalarBlockLayout, imagelessFramebuffer, uniformBufferStandardLayout,
        shaderSubgroupExtendedTypes, separateDepthStencilLayouts, hostQueryReset,
        timelineSemaphore, bufferDeviceAddress, bufferDeviceAddressCaptureReplay,
        bufferDeviceAddressMultiDevice, vulkanMemoryModel, vulkanMemoryModelDeviceScope,
        vulkanMemoryModelAvailabilityVisibilityChains, shaderOutputViewportIndex,
        shaderOutputLayer, subgroupBroadcastDynamicId;
} VkPhysicalDeviceVulkan12Features;
typedef struct {
    uint32_t sType; void *pNext;
    VkBool32 robustImageAccess, inlineUniformBlock,
        descriptorBindingInlineUniformBlockUpdateAfterBind, pipelineCreationCacheControl,
        privateData, shaderDemoteToHelperInvocation, shaderTerminateInvocation,
        subgroupSizeControl, computeFullSubgroups, synchronization2, textureCompressionASTC_HDR,
        shaderZeroInitializeWorkgroupMemory, dynamicRendering, shaderIntegerDotProduct,
        maintenance4;
} VkPhysicalDeviceVulkan13Features;
typedef struct {
    uint32_t sType; void *pNext;
    VkBool32 globalPriorityQuery, shaderSubgroupRotate, shaderSubgroupRotateClustered,
        shaderFloatControls2, shaderExpectAssume, rectangularLines, bresenhamLines, smoothLines,
        stippledRectangularLines, stippledBresenhamLines, stippledSmoothLines,
        vertexAttributeInstanceRateDivisor, vertexAttributeInstanceRateZeroDivisor,
        indexTypeUint8, dynamicRenderingLocalRead, maintenance5, maintenance6,
        pipelineProtectedAccess, pipelineRobustness, hostImageCopy, pushDescriptor;
} VkPhysicalDeviceVulkan14Features;

/* x64 only. Opaque inputs which are never dereferenced use const void *. */
typedef uint32_t U32;
typedef uint64_t Handle, Size;
typedef struct Command *VkCommandBuffer;
typedef struct { U32 sType; const void *pNext; } Header;
typedef struct { Header h; U32 flags; } VkFenceCreateInfo, VkSemaphoreCreateInfo;
typedef struct { Header h; VkBool32 supported; } VkDescriptorSetLayoutSupport;
typedef struct { Header h; Size linearTilingFeatures, optimalTilingFeatures, bufferFeatures; } VkFormatProperties3;
/* Prefix through the last measured descriptor limit, never copied as a whole. */
typedef struct {
    Header h; U32 driverID; char driverName[256], driverInfo[256];
    unsigned char conformanceVersion[4];
    U32 denormBehaviorIndependence, roundingModeIndependence, floatControls[15];
    U32 maxUpdateAfterBindDescriptorsInAllPools, omitted[10];
    U32 maxPerStageDescriptorUpdateAfterBindSampledImages;
} Vulkan12PropertiesPrefix;
typedef struct {
    Header h; Handle imageView; U32 imageLayout, resolveMode; Handle resolveImageView;
    U32 resolveImageLayout, loadOp, storeOp, clearValue[4];
} VkRenderingAttachmentInfo;
typedef struct { Header h; Size allocationSize; U32 memoryTypeIndex; } VkMemoryAllocateInfo;
typedef struct { Header h; Handle memory; Size offset, size; } VkMappedMemoryRange;
typedef struct {
    Header h; U32 flags; Size size; U32 usage, sharingMode, queueFamilyIndexCount;
    const U32 *pQueueFamilyIndices;
} VkBufferCreateInfo;
typedef struct {
    Header h; U32 flags, imageType, format; VkExtent3D extent;
    U32 mipLevels, arrayLayers, samples, tiling, usage, sharingMode, queueFamilyIndexCount;
    const U32 *pQueueFamilyIndices; U32 initialLayout;
} VkImageCreateInfo;
typedef struct { Header h; U32 flags; Handle buffer; U32 format; Size offset, range; } VkBufferViewCreateInfo;
typedef struct {
    Header h; U32 flags; Handle image; U32 viewType, format, components[4], subresourceRange[5];
} VkImageViewCreateInfo;
typedef struct { Size size, alignment; U32 memoryTypeBits; } VkMemoryRequirements;
typedef struct { Header h; VkMemoryRequirements memoryRequirements; } VkMemoryRequirements2;
typedef struct { Header h; Handle object; } ObjectInfo;
typedef struct { Header h; const VkBufferCreateInfo *pCreateInfo; } VkDeviceBufferMemoryRequirements;
typedef struct { Header h; const VkImageCreateInfo *pCreateInfo; U32 planeAspect; } VkDeviceImageMemoryRequirements;
typedef struct { Header h; Handle resource, memory; Size memoryOffset; } BindInfo;
typedef struct { Header h; VkResult *pResult; } VkBindMemoryStatus;
typedef struct { Header h; U32 flags, maxSets, poolSizeCount; const void *pPoolSizes; } VkDescriptorPoolCreateInfo;
typedef struct { Header h; Handle descriptorPool; U32 descriptorSetCount; const Handle *pSetLayouts; } VkDescriptorSetAllocateInfo;
typedef struct {
    Header h; Handle dstSet; U32 dstBinding, dstArrayElement, descriptorCount, descriptorType;
    const void *pImageInfo, *pBufferInfo; const Handle *pTexelBufferView;
} VkWriteDescriptorSet;
typedef struct {
    Header h; Handle srcSet; U32 srcBinding, srcArrayElement; Handle dstSet;
    U32 dstBinding, dstArrayElement, descriptorCount;
} VkCopyDescriptorSet;
typedef struct { Header h; U32 flags; size_t codeSize; const U32 *pCode; } VkShaderModuleCreateInfo;
typedef struct { Header h; Handle commandPool; U32 level, commandBufferCount; } VkCommandBufferAllocateInfo;
typedef struct { Header h; U32 semaphoreType; Size initialValue; } VkSemaphoreTypeCreateInfo;
typedef struct { Header h; Handle semaphore; Size value; } VkSemaphoreSignalInfo;
typedef struct { Header h; U32 flags, semaphoreCount; const Handle *pSemaphores; const Size *pValues; } VkSemaphoreWaitInfo;
typedef struct {
    Header h; U32 waitSemaphoreCount; const Handle *pWaitSemaphores;
    const U32 *pWaitDstStageMask; U32 commandBufferCount; const VkCommandBuffer *pCommandBuffers;
    U32 signalSemaphoreCount; const Handle *pSignalSemaphores;
} VkSubmitInfo;
typedef struct {
    Header h; U32 waitSemaphoreValueCount; const Size *pWaitSemaphoreValues;
    U32 signalSemaphoreValueCount; const Size *pSignalSemaphoreValues;
} VkTimelineSemaphoreSubmitInfo;
typedef struct { Header h; Handle semaphore; Size value, stageMask; U32 deviceIndex; } VkSemaphoreSubmitInfo;
typedef struct { Header h; VkCommandBuffer commandBuffer; U32 deviceMask; } VkCommandBufferSubmitInfo;
typedef struct {
    Header h; U32 flags, waitSemaphoreInfoCount; const VkSemaphoreSubmitInfo *pWaitSemaphoreInfos;
    U32 commandBufferInfoCount; const VkCommandBufferSubmitInfo *pCommandBufferInfos;
    U32 signalSemaphoreInfoCount; const VkSemaphoreSubmitInfo *pSignalSemaphoreInfos;
} VkSubmitInfo2;
typedef struct { U32 width, height; } VkExtent2D;
typedef struct {
    U32 minImageCount, maxImageCount; VkExtent2D currentExtent, minImageExtent, maxImageExtent;
    U32 maxImageArrayLayers, supportedTransforms, currentTransform, supportedCompositeAlpha, supportedUsageFlags;
} VkSurfaceCapabilitiesKHR;
typedef struct { U32 format, colorSpace; } VkSurfaceFormatKHR;
typedef struct { Header h; VkSurfaceCapabilitiesKHR caps; } VkSurfaceCapabilities2KHR;
typedef struct { Header h; VkSurfaceFormatKHR format; } VkSurfaceFormat2KHR;
typedef struct {
    Header h; U32 flags; Handle surface; U32 minImageCount, imageFormat, imageColorSpace;
    VkExtent2D imageExtent; U32 imageArrayLayers, imageUsage, imageSharingMode, queueFamilyIndexCount;
    const U32 *pQueueFamilyIndices; U32 preTransform, compositeAlpha, presentMode, clipped;
    Handle oldSwapchain;
} VkSwapchainCreateInfoKHR;
typedef struct { Header h; Handle swapchain; Size timeout; Handle semaphore, fence; U32 deviceMask; } VkAcquireNextImageInfoKHR;
typedef struct {
    Header h; U32 waitSemaphoreCount; const Handle *pWaitSemaphores; U32 swapchainCount;
    const Handle *pSwapchains; const U32 *pImageIndices; VkResult *pResults;
} VkPresentInfoKHR;
typedef struct {
    Header h; U32 flags, renderArea[4], layerCount, viewMask, colorAttachmentCount;
    const VkRenderingAttachmentInfo *pColorAttachments, *pDepthAttachment, *pStencilAttachment;
} VkRenderingInfo;
typedef struct {
    Header h; Handle renderPass, framebuffer; U32 renderArea[4], clearValueCount;
    const void *pClearValues;
} VkRenderPassBeginInfo;
typedef struct {
    Header h; U32 dependencyFlags, memoryBarrierCount; const void *pMemoryBarriers;
    U32 bufferMemoryBarrierCount; const void *pBufferMemoryBarriers;
    U32 imageMemoryBarrierCount; const void *pImageMemoryBarriers;
} VkDependencyInfo;
typedef struct {
    Header h; U32 stageFlags; Handle layout; U32 firstSet, descriptorSetCount;
    const Handle *pDescriptorSets; U32 dynamicOffsetCount; const U32 *pDynamicOffsets;
} VkBindDescriptorSetsInfo;
typedef struct { Header h; Handle layout; U32 stageFlags, offset, size; const void *pValues; } VkPushConstantsInfo;
typedef struct { Header h; Handle src; Handle dst; U32 regionCount; const void *pRegions; } VkCopyBufferInfo2;
typedef struct { Header h; Handle src; U32 srcLayout; Handle dst; U32 dstLayout; U32 regionCount; const void *pRegions; } VkCopyImageInfo2;
typedef struct { Header h; Handle src; Handle dst; U32 dstLayout; U32 regionCount; const void *pRegions; } VkCopyBufferToImageInfo2;
typedef struct { Header h; Handle src; U32 srcLayout; Handle dst; U32 regionCount; const void *pRegions; } VkCopyImageToBufferInfo2;
typedef struct { Header h; Handle src; U32 srcLayout; Handle dst; U32 dstLayout; U32 regionCount; const void *pRegions; U32 filter; } VkBlitImageInfo2;
typedef struct { Header h; Handle src; U32 srcLayout; Handle dst; U32 dstLayout; U32 regionCount; const void *pRegions; } VkResolveImageInfo2;
EXPORT VkResult CALL vkAllocateMemory(VkDevice d, const VkMemoryAllocateInfo *info,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT VkResult CALL vkMapMemory(VkDevice d, Handle id, Size offset, Size size, U32 flags, void **out);
EXPORT void CALL vkUnmapMemory(VkDevice d, Handle id);
EXPORT VkResult CALL vkFlushMappedMemoryRanges(VkDevice d, U32 n, const VkMappedMemoryRange *ranges);
EXPORT VkResult CALL vkInvalidateMappedMemoryRanges(VkDevice d, U32 n,
    const VkMappedMemoryRange *ranges);
EXPORT void CALL vkGetDeviceMemoryCommitment(VkDevice d, Handle id, Size *out);
EXPORT Size CALL vkGetBufferDeviceAddress(VkDevice d, const ObjectInfo *info);
EXPORT void CALL vkGetDescriptorSetLayoutSupport(VkDevice d, const void *ci,
    VkDescriptorSetLayoutSupport *out);
EXPORT VkResult CALL vkAllocateDescriptorSets(VkDevice d, const VkDescriptorSetAllocateInfo *ci,
    Handle *out);
EXPORT VkResult CALL vkFreeDescriptorSets(VkDevice d, Handle id, U32 n, const Handle *sets);
EXPORT VkResult CALL vkResetDescriptorPool(VkDevice d, Handle id, U32 flags);
EXPORT void CALL vkUpdateDescriptorSets(VkDevice d, U32 n, const VkWriteDescriptorSet *writes,
    U32 count, const VkCopyDescriptorSet *copies);
EXPORT void CALL vkUpdateDescriptorSetWithTemplate(VkDevice d, Handle id, Handle tpl, const void *data);
EXPORT VkResult CALL vkCreateShaderModule(VkDevice d, const VkShaderModuleCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT VkResult CALL vkGetPipelineCacheData(VkDevice d, Handle cache, size_t *size, void *out);
EXPORT VkResult CALL vkMergePipelineCaches(VkDevice d, Handle cache, U32 n, const Handle *src);
EXPORT void CALL vkResetQueryPool(VkDevice d, Handle pool, U32 first, U32 n);
EXPORT VkResult CALL vkGetQueryPoolResults(VkDevice d, Handle pool, U32 first, U32 n, size_t size,
    void *out, Size stride, U32 flags);
EXPORT VkResult CALL vkCreateSemaphore(VkDevice d, const VkSemaphoreCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT VkResult CALL vkSignalSemaphore(VkDevice d, const VkSemaphoreSignalInfo *info);
EXPORT VkResult CALL vkGetSemaphoreCounterValue(VkDevice d, Handle id, Size *out);
EXPORT VkResult CALL vkWaitSemaphores(VkDevice d, const VkSemaphoreWaitInfo *info, Size timeout);
EXPORT VkResult CALL vkGetFenceStatus(VkDevice d, Handle id);
EXPORT VkResult CALL vkWaitForFences(VkDevice d, U32 n, const Handle *ids, U32 all, Size timeout);
EXPORT VkResult CALL vkResetFences(VkDevice d, U32 n, const Handle *ids);
EXPORT VkResult CALL vkGetEventStatus(VkDevice d, Handle id);
EXPORT VkResult CALL vkSetEvent(VkDevice d, Handle id);
EXPORT VkResult CALL vkResetEvent(VkDevice d, Handle id);
EXPORT VkResult CALL vkQueueSubmit(VkQueue q, U32 n, const VkSubmitInfo *infos, Handle fence);
EXPORT VkResult CALL vkQueueSubmit2(VkQueue q, U32 n, const VkSubmitInfo2 *infos, Handle fence);
EXPORT VkResult CALL vkQueueBindSparse(VkQueue q, U32 n, const void *infos, Handle fence);
EXPORT U32 CALL vkGetPhysicalDeviceWin32PresentationSupportKHR(VkPhysicalDevice p, U32 family);
EXPORT VkResult CALL vkGetPhysicalDeviceSurfaceSupportKHR(VkPhysicalDevice p, U32 family, Handle id,
    U32 *out);
EXPORT VkResult CALL vkGetPhysicalDeviceSurfaceCapabilitiesKHR(VkPhysicalDevice p, Handle id,
    VkSurfaceCapabilitiesKHR *out);
EXPORT VkResult CALL vkGetPhysicalDeviceSurfaceCapabilities2KHR(VkPhysicalDevice p,
    const ObjectInfo *info, VkSurfaceCapabilities2KHR *out);
EXPORT VkResult CALL vkGetPhysicalDeviceSurfaceFormatsKHR(VkPhysicalDevice p, Handle id, U32 *n,
    VkSurfaceFormatKHR *out);
EXPORT VkResult CALL vkGetPhysicalDeviceSurfaceFormats2KHR(VkPhysicalDevice p, const ObjectInfo *info,
    U32 *n, VkSurfaceFormat2KHR *out);
EXPORT VkResult CALL vkGetPhysicalDeviceSurfacePresentModesKHR(VkPhysicalDevice p, Handle id, U32 *n,
    U32 *out);
EXPORT VkResult CALL vkCreateSwapchainKHR(VkDevice d, const VkSwapchainCreateInfoKHR *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkDestroySwapchainKHR(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkGetSwapchainImagesKHR(VkDevice d, Handle id, U32 *n, Handle *out);
EXPORT VkResult CALL vkAcquireNextImageKHR(VkDevice d, Handle id, Size timeout, Handle sem,
    Handle fence, U32 *out);
EXPORT VkResult CALL vkAcquireNextImage2KHR(VkDevice d, const VkAcquireNextImageInfoKHR *ci, U32 *out);
EXPORT VkResult CALL vkQueuePresentKHR(VkQueue q, const VkPresentInfoKHR *info);
EXPORT VkResult CALL vkResetCommandPool(VkDevice d, Handle pool, U32 flags);
EXPORT void CALL vkDestroyCommandPool(VkDevice d, Handle pool, const VkAllocationCallbacks *alloc);
EXPORT void CALL vkFreeCommandBuffers(VkDevice d, Handle pool, U32 n, const VkCommandBuffer *buffers);
EXPORT VkResult CALL vkAllocateCommandBuffers(VkDevice d, const VkCommandBufferAllocateInfo *ci,
    VkCommandBuffer *out);
EXPORT VkResult CALL vkResetCommandBuffer(VkCommandBuffer b, U32 flags);
EXPORT VkResult CALL vkBeginCommandBuffer(VkCommandBuffer b, const void *info);
EXPORT VkResult CALL vkEndCommandBuffer(VkCommandBuffer b);
EXPORT U32 CALL m2rg_icd_debug_command_count(VkCommandBuffer b);
EXPORT U32 CALL m2rg_icd_debug_recorded_bytes(VkCommandBuffer b);
EXPORT void CALL vkFreeMemory(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreateBuffer(VkDevice d, const VkBufferCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkDestroyBuffer(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreateImage(VkDevice d, const VkImageCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkDestroyImage(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreateBufferView(VkDevice d, const VkBufferViewCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkDestroyBufferView(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreateImageView(VkDevice d, const VkImageViewCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkDestroyImageView(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreateSampler(VkDevice d, const void *ci, const VkAllocationCallbacks *alloc,
    Handle *out);
EXPORT void CALL vkDestroySampler(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreateDescriptorSetLayout(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkDestroyDescriptorSetLayout(VkDevice d, Handle id,
    const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreateDescriptorPool(VkDevice d, const VkDescriptorPoolCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkDestroyDescriptorPool(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreatePipelineLayout(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkDestroyPipelineLayout(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT void CALL vkDestroyShaderModule(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT void CALL vkDestroyPipeline(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreatePipelineCache(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkDestroyPipelineCache(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreateRenderPass(VkDevice d, const void *ci, const VkAllocationCallbacks *alloc,
    Handle *out);
EXPORT void CALL vkDestroyRenderPass(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreateFramebuffer(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkDestroyFramebuffer(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreateQueryPool(VkDevice d, const void *ci, const VkAllocationCallbacks *alloc,
    Handle *out);
EXPORT void CALL vkDestroyQueryPool(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreateCommandPool(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT VkResult CALL vkCreateFence(VkDevice d, const VkFenceCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkDestroyFence(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT void CALL vkDestroySemaphore(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreateEvent(VkDevice d, const void *ci, const VkAllocationCallbacks *alloc,
    Handle *out);
EXPORT void CALL vkDestroyEvent(VkDevice d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreateWin32SurfaceKHR(VkInstance d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkDestroySurfaceKHR(VkInstance d, Handle id, const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreateDebugUtilsMessengerEXT(VkInstance d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkDestroyDebugUtilsMessengerEXT(VkInstance d, Handle id,
    const VkAllocationCallbacks *alloc);
EXPORT VkResult CALL vkCreateDescriptorUpdateTemplate(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkDestroyDescriptorUpdateTemplate(VkDevice d, Handle id,
    const VkAllocationCallbacks *alloc);
EXPORT void CALL vkGetBufferMemoryRequirements(VkDevice d, Handle id, VkMemoryRequirements *out);
EXPORT void CALL vkGetBufferMemoryRequirements2(VkDevice d, const ObjectInfo *info,
    VkMemoryRequirements2 *out);
EXPORT void CALL vkGetDeviceBufferMemoryRequirements(VkDevice d,
    const VkDeviceBufferMemoryRequirements *info, VkMemoryRequirements2 *out);
EXPORT VkResult CALL vkBindBufferMemory(VkDevice d, Handle id, Handle mem, Size offset);
EXPORT VkResult CALL vkBindBufferMemory2(VkDevice d, U32 n, const BindInfo *infos);
EXPORT void CALL vkGetImageMemoryRequirements(VkDevice d, Handle id, VkMemoryRequirements *out);
EXPORT void CALL vkGetImageMemoryRequirements2(VkDevice d, const ObjectInfo *info,
    VkMemoryRequirements2 *out);
EXPORT void CALL vkGetDeviceImageMemoryRequirements(VkDevice d,
    const VkDeviceImageMemoryRequirements *info, VkMemoryRequirements2 *out);
EXPORT VkResult CALL vkBindImageMemory(VkDevice d, Handle id, Handle mem, Size offset);
EXPORT VkResult CALL vkBindImageMemory2(VkDevice d, U32 n, const BindInfo *infos);
EXPORT VkResult CALL vkCreateGraphicsPipelines(VkDevice d, Handle cache, U32 n, const void *infos,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT VkResult CALL vkCreateComputePipelines(VkDevice d, Handle cache, U32 n, const void *infos,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT VkResult CALL vkSetDebugUtilsObjectNameEXT(VkDevice d, const void *info);
EXPORT VkResult CALL vkSetDebugUtilsObjectTagEXT(VkDevice d, const void *info);
EXPORT void CALL vkSubmitDebugUtilsMessageEXT(VkInstance instance, U32 severity, U32 types,
    const void *data);
EXPORT void CALL vkQueueBeginDebugUtilsLabelEXT(VkQueue obj, const void *info);
EXPORT void CALL vkQueueInsertDebugUtilsLabelEXT(VkQueue obj, const void *info);
EXPORT void CALL vkQueueEndDebugUtilsLabelEXT(VkQueue obj);
EXPORT void CALL vkCmdBeginDebugUtilsLabelEXT(VkCommandBuffer obj, const void *info);
EXPORT void CALL vkCmdInsertDebugUtilsLabelEXT(VkCommandBuffer obj, const void *info);
EXPORT void CALL vkCmdEndDebugUtilsLabelEXT(VkCommandBuffer obj);
EXPORT void CALL vkGetImageSparseMemoryRequirements(VkDevice d, Handle image, U32 *count, void *out);
EXPORT void CALL vkGetImageSparseMemoryRequirements2(VkDevice d, const void *image, U32 *count,
    void *out);
EXPORT void CALL vkGetRenderAreaGranularity(VkDevice d, Handle pass, VkExtent2D *out);
EXPORT void CALL vkGetImageSubresourceLayout(VkDevice d, Handle image, const void *sub, Size *out);
EXPORT VkResult CALL vkCreateRenderPass2(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkGetPhysicalDeviceExternalSemaphoreProperties(VkPhysicalDevice p, const void *info,
    Header *out);
EXPORT void CALL vkCmdBeginRenderPass(VkCommandBuffer b, const VkRenderPassBeginInfo *info,
    U32 contents);
EXPORT void CALL vkCmdEndRenderPass(VkCommandBuffer b);
EXPORT void CALL vkCmdBeginRendering(VkCommandBuffer b, const VkRenderingInfo *info);
EXPORT void CALL vkCmdEndRendering(VkCommandBuffer b);
EXPORT void CALL vkCmdBindPipeline(VkCommandBuffer b, U32 point, Handle pipeline);
EXPORT void CALL vkCmdBindDescriptorSets(VkCommandBuffer b, U32 point, Handle layout, U32 first,
    U32 count, const Handle *sets, U32 n, const U32 *offsets);
EXPORT void CALL vkCmdBindVertexBuffers(VkCommandBuffer b, U32 first, U32 count, const Handle *buffers,
    const Size *offsets);
EXPORT void CALL vkCmdBindIndexBuffer(VkCommandBuffer b, Handle buffer, Size offset, U32 type);
EXPORT void CALL vkCmdBindVertexBuffers2(VkCommandBuffer b, U32 first, U32 count,
    const Handle *buffers, const Size *offsets, const Size *sizes, const Size *strides);
EXPORT void CALL vkCmdBindIndexBuffer2(VkCommandBuffer b, Handle buffer, Size offset, Size size,
    U32 type);
EXPORT void CALL vkCmdDraw(VkCommandBuffer b, U32 vertices, U32 instances, U32 first,
    U32 firstInstance);
EXPORT void CALL vkCmdDrawIndexed(VkCommandBuffer b, U32 indices, U32 instances, U32 first,
    int32_t base, U32 firstInstance);
EXPORT void CALL vkCmdDrawIndirect(VkCommandBuffer b, Handle buffer, Size offset, U32 count,
    U32 stride);
EXPORT void CALL vkCmdDrawIndirectCount(VkCommandBuffer b, Handle buffer, Size offset, Handle counts,
    Size countOffset, U32 maxCount, U32 stride);
EXPORT void CALL vkCmdDrawIndexedIndirect(VkCommandBuffer b, Handle buffer, Size offset, U32 count,
    U32 stride);
EXPORT void CALL vkCmdDrawIndexedIndirectCount(VkCommandBuffer b, Handle buffer, Size offset,
    Handle counts, Size countOffset, U32 maxCount, U32 stride);
EXPORT void CALL vkCmdDispatch(VkCommandBuffer b, U32 x, U32 y, U32 z);
EXPORT void CALL vkCmdDispatchIndirect(VkCommandBuffer b, Handle buffer, Size offset);
EXPORT void CALL vkCmdCopyBuffer(VkCommandBuffer b, Handle src, Handle dst, U32 n, const void *regions);
EXPORT void CALL vkCmdCopyImage(VkCommandBuffer b, Handle src, U32 srcLayout, Handle dst,
    U32 dstLayout, U32 n, const void *regions);
EXPORT void CALL vkCmdCopyBufferToImage(VkCommandBuffer b, Handle src, Handle dst, U32 dstLayout,
    U32 n, const void *regions);
EXPORT void CALL vkCmdCopyImageToBuffer(VkCommandBuffer b, Handle src, U32 srcLayout, Handle dst,
    U32 n, const void *regions);
EXPORT void CALL vkCmdBlitImage(VkCommandBuffer b, Handle src, U32 srcLayout, Handle dst,
    U32 dstLayout, U32 n, const void *regions, U32 filter);
EXPORT void CALL vkCmdResolveImage(VkCommandBuffer b, Handle src, U32 srcLayout, Handle dst,
    U32 dstLayout, U32 n, const void *regions);
EXPORT void CALL vkCmdClearColorImage(VkCommandBuffer b, Handle image, U32 layout, const void *value,
    U32 n, const void *ranges);
EXPORT void CALL vkCmdClearDepthStencilImage(VkCommandBuffer b, Handle image, U32 layout,
    const void *value, U32 n, const void *ranges);
EXPORT void CALL vkCmdClearAttachments(VkCommandBuffer b, U32 n, const void *attachments, U32 count,
    const void *rects);
EXPORT void CALL vkCmdFillBuffer(VkCommandBuffer b, Handle buffer, Size offset, Size size, U32 data);
EXPORT void CALL vkCmdUpdateBuffer(VkCommandBuffer b, Handle buffer, Size offset, Size size,
    const void *data);
EXPORT void CALL vkCmdPipelineBarrier(VkCommandBuffer b, U32 src, U32 dst, U32 flags, U32 m,
    const void *memory, U32 n, const void *buffers, U32 k, const void *images);
EXPORT void CALL vkCmdPipelineBarrier2(VkCommandBuffer b, const VkDependencyInfo *info);
EXPORT void CALL vkCmdSetViewport(VkCommandBuffer b, U32 first, U32 n, const void *values);
EXPORT void CALL vkCmdSetViewportWithCount(VkCommandBuffer b, U32 n, const void *values);
EXPORT void CALL vkCmdSetScissor(VkCommandBuffer b, U32 first, U32 n, const void *values);
EXPORT void CALL vkCmdSetScissorWithCount(VkCommandBuffer b, U32 n, const void *values);
EXPORT void CALL vkCmdSetLineWidth(VkCommandBuffer b, float width);
EXPORT void CALL vkCmdSetDepthBias(VkCommandBuffer b, float constant, float clamp, float slope);
EXPORT void CALL vkCmdSetBlendConstants(VkCommandBuffer b, const float *values);
EXPORT void CALL vkCmdSetDepthBounds(VkCommandBuffer b, float min, float max);
EXPORT void CALL vkCmdSetStencilCompareMask(VkCommandBuffer b, U32 face, U32 value);
EXPORT void CALL vkCmdSetStencilWriteMask(VkCommandBuffer b, U32 face, U32 value);
EXPORT void CALL vkCmdSetStencilReference(VkCommandBuffer b, U32 face, U32 value);
EXPORT void CALL vkCmdPushConstants(VkCommandBuffer b, Handle layout, U32 stages, U32 offset, U32 size,
    const void *data);
EXPORT void CALL vkCmdSetCullMode(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetFrontFace(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetPrimitiveTopology(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetDepthTestEnable(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetDepthWriteEnable(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetDepthCompareOp(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetStencilTestEnable(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetRasterizerDiscardEnable(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetDepthBiasEnable(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetPrimitiveRestartEnable(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetDepthBoundsTestEnable(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetStencilOp(VkCommandBuffer b, U32 face, U32 fail, U32 pass, U32 depthFail,
    U32 compare);
EXPORT void CALL vkCmdExecuteCommands(VkCommandBuffer b, U32 n, const VkCommandBuffer *buffers);
EXPORT void CALL vkCmdResetQueryPool(VkCommandBuffer b, Handle pool, U32 first, U32 count);
EXPORT void CALL vkCmdWriteTimestamp(VkCommandBuffer b, U32 stages, Handle pool, U32 query);
EXPORT void CALL vkCmdWriteTimestamp2(VkCommandBuffer b, Size stages, Handle pool, U32 query);
EXPORT void CALL vkCmdBeginQuery(VkCommandBuffer b, Handle pool, U32 index, U32 flags);
EXPORT void CALL vkCmdEndQuery(VkCommandBuffer b, Handle pool, U32 index);
EXPORT void CALL vkCmdCopyQueryPoolResults(VkCommandBuffer b, Handle pool, U32 first, U32 count,
    Handle buffer, Size offset, Size stride, U32 flags);
EXPORT void CALL vkCmdSetEvent(VkCommandBuffer b, Handle event, U32 stages);
EXPORT void CALL vkCmdResetEvent(VkCommandBuffer b, Handle event, U32 stages);
EXPORT void CALL vkCmdWaitEvents(VkCommandBuffer b, U32 count, const Handle *events, U32 src, U32 dst,
    U32 m, const void *memory, U32 n, const void *buffers, U32 k, const void *images);
EXPORT void CALL vkCmdWaitEvents2(VkCommandBuffer b, U32 count, const Handle *events,
    const VkDependencyInfo *deps);
EXPORT void CALL vkCmdSetEvent2(VkCommandBuffer b, Handle event, const VkDependencyInfo *info);
EXPORT void CALL vkCmdResetEvent2(VkCommandBuffer b, Handle event, Size stages);
EXPORT void CALL vkCmdBindDescriptorSets2(VkCommandBuffer b, const VkBindDescriptorSetsInfo *info);
EXPORT void CALL vkCmdPushConstants2(VkCommandBuffer b, const VkPushConstantsInfo *info);
EXPORT void CALL vkCmdNextSubpass(VkCommandBuffer b, U32 contents);
EXPORT void CALL vkCmdBeginRenderPass2(VkCommandBuffer b, const VkRenderPassBeginInfo *info,
    const void *sub);
EXPORT void CALL vkCmdEndRenderPass2(VkCommandBuffer b, const void *sub);
EXPORT void CALL vkCmdNextSubpass2(VkCommandBuffer b, const void *begin, const void *end);
EXPORT void CALL vkCmdCopyBuffer2(VkCommandBuffer b, const VkCopyBufferInfo2 *info);
EXPORT void CALL vkCmdCopyImage2(VkCommandBuffer b, const VkCopyImageInfo2 *info);
EXPORT void CALL vkCmdCopyBufferToImage2(VkCommandBuffer b, const VkCopyBufferToImageInfo2 *info);
EXPORT void CALL vkCmdCopyImageToBuffer2(VkCommandBuffer b, const VkCopyImageToBufferInfo2 *info);
EXPORT void CALL vkCmdBlitImage2(VkCommandBuffer b, const VkBlitImageInfo2 *info);
EXPORT void CALL vkCmdResolveImage2(VkCommandBuffer b, const VkResolveImageInfo2 *info);
EXPORT void CALL vkGetPhysicalDeviceFeatures2KHR(VkPhysicalDevice physical,
    VkPhysicalDeviceFeatures2 *out);
EXPORT void CALL vkGetPhysicalDeviceProperties2KHR(VkPhysicalDevice physical,
    VkPhysicalDeviceProperties2 *out);
EXPORT void CALL vkGetPhysicalDeviceMemoryProperties2KHR(VkPhysicalDevice physical,
    VkPhysicalDeviceMemoryProperties2 *out);
EXPORT void CALL vkGetPhysicalDeviceQueueFamilyProperties2KHR(VkPhysicalDevice physical,
    uint32_t *count, VkQueueFamilyProperties2 *out);
EXPORT VkResult CALL vkGetPhysicalDeviceImageFormatProperties2KHR(VkPhysicalDevice physical,
    const VkPhysicalDeviceImageFormatInfo2 *info, VkImageFormatProperties2 *out);
EXPORT void CALL vkGetPhysicalDeviceFormatProperties2KHR(VkPhysicalDevice physical, VkFormat format,
    VkFormatProperties2 *out);
EXPORT void CALL vkGetPhysicalDeviceSparseImageFormatProperties2KHR(VkPhysicalDevice physical,
    const VkPhysicalDeviceSparseImageFormatInfo2 *info, uint32_t *count,
    VkSparseImageFormatProperties2 *out);
EXPORT void CALL vkGetPhysicalDeviceExternalSemaphorePropertiesKHR(VkPhysicalDevice p,
    const void *info, Header *out);
EXPORT VkResult CALL vkBindBufferMemory2KHR(VkDevice d, U32 n, const BindInfo *infos);
EXPORT VkResult CALL vkBindImageMemory2KHR(VkDevice d, U32 n, const BindInfo *infos);
EXPORT void CALL vkGetBufferMemoryRequirements2KHR(VkDevice d, const ObjectInfo *info,
    VkMemoryRequirements2 *out);
EXPORT void CALL vkGetImageMemoryRequirements2KHR(VkDevice d, const ObjectInfo *info,
    VkMemoryRequirements2 *out);
EXPORT void CALL vkGetDeviceBufferMemoryRequirementsKHR(VkDevice d,
    const VkDeviceBufferMemoryRequirements *info, VkMemoryRequirements2 *out);
EXPORT void CALL vkGetDeviceImageMemoryRequirementsKHR(VkDevice d,
    const VkDeviceImageMemoryRequirements *info, VkMemoryRequirements2 *out);
EXPORT void CALL vkGetImageSparseMemoryRequirements2KHR(VkDevice d, const void *image, U32 *count,
    void *out);
EXPORT Size CALL vkGetBufferDeviceAddressKHR(VkDevice d, const ObjectInfo *info);
EXPORT void CALL vkGetDescriptorSetLayoutSupportKHR(VkDevice d, const void *ci,
    VkDescriptorSetLayoutSupport *out);
EXPORT VkResult CALL vkGetSemaphoreCounterValueKHR(VkDevice d, Handle id, Size *out);
EXPORT VkResult CALL vkWaitSemaphoresKHR(VkDevice d, const VkSemaphoreWaitInfo *info, Size timeout);
EXPORT VkResult CALL vkSignalSemaphoreKHR(VkDevice d, const VkSemaphoreSignalInfo *info);
EXPORT VkResult CALL vkQueueSubmit2KHR(VkQueue q, U32 n, const VkSubmitInfo2 *infos, Handle fence);
EXPORT VkResult CALL vkCreateRenderPass2KHR(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT VkResult CALL vkCreateDescriptorUpdateTemplateKHR(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out);
EXPORT void CALL vkDestroyDescriptorUpdateTemplateKHR(VkDevice d, Handle id,
    const VkAllocationCallbacks *alloc);
EXPORT void CALL vkUpdateDescriptorSetWithTemplateKHR(VkDevice d, Handle id, Handle tpl,
    const void *data);
EXPORT void CALL vkCmdBeginRenderingKHR(VkCommandBuffer b, const VkRenderingInfo *info);
EXPORT void CALL vkCmdEndRenderingKHR(VkCommandBuffer b);
EXPORT void CALL vkCmdDrawIndirectCountKHR(VkCommandBuffer b, Handle buffer, Size offset,
    Handle counts, Size countOffset, U32 maxCount, U32 stride);
EXPORT void CALL vkCmdDrawIndexedIndirectCountKHR(VkCommandBuffer b, Handle buffer, Size offset,
    Handle counts, Size countOffset, U32 maxCount, U32 stride);
EXPORT void CALL vkCmdBindIndexBuffer2KHR(VkCommandBuffer b, Handle buffer, Size offset, Size size,
    U32 type);
EXPORT void CALL vkCmdPipelineBarrier2KHR(VkCommandBuffer b, const VkDependencyInfo *info);
EXPORT void CALL vkCmdWriteTimestamp2KHR(VkCommandBuffer b, Size stages, Handle pool, U32 query);
EXPORT void CALL vkCmdWaitEvents2KHR(VkCommandBuffer b, U32 count, const Handle *events,
    const VkDependencyInfo *deps);
EXPORT void CALL vkCmdSetEvent2KHR(VkCommandBuffer b, Handle event, const VkDependencyInfo *info);
EXPORT void CALL vkCmdResetEvent2KHR(VkCommandBuffer b, Handle event, Size stages);
EXPORT void CALL vkCmdBindDescriptorSets2KHR(VkCommandBuffer b, const VkBindDescriptorSetsInfo *info);
EXPORT void CALL vkCmdPushConstants2KHR(VkCommandBuffer b, const VkPushConstantsInfo *info);
EXPORT void CALL vkCmdBeginRenderPass2KHR(VkCommandBuffer b, const VkRenderPassBeginInfo *info,
    const void *sub);
EXPORT void CALL vkCmdEndRenderPass2KHR(VkCommandBuffer b, const void *sub);
EXPORT void CALL vkCmdNextSubpass2KHR(VkCommandBuffer b, const void *begin, const void *end);
EXPORT void CALL vkCmdCopyBuffer2KHR(VkCommandBuffer b, const VkCopyBufferInfo2 *info);
EXPORT void CALL vkCmdCopyImage2KHR(VkCommandBuffer b, const VkCopyImageInfo2 *info);
EXPORT void CALL vkCmdCopyBufferToImage2KHR(VkCommandBuffer b, const VkCopyBufferToImageInfo2 *info);
EXPORT void CALL vkCmdCopyImageToBuffer2KHR(VkCommandBuffer b, const VkCopyImageToBufferInfo2 *info);
EXPORT void CALL vkCmdBlitImage2KHR(VkCommandBuffer b, const VkBlitImageInfo2 *info);
EXPORT void CALL vkCmdResolveImage2KHR(VkCommandBuffer b, const VkResolveImageInfo2 *info);
EXPORT void CALL vkCmdSetCullModeEXT(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetFrontFaceEXT(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetPrimitiveTopologyEXT(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetDepthTestEnableEXT(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetDepthWriteEnableEXT(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetDepthCompareOpEXT(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetStencilTestEnableEXT(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetRasterizerDiscardEnableEXT(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetDepthBiasEnableEXT(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetPrimitiveRestartEnableEXT(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetDepthBoundsTestEnableEXT(VkCommandBuffer b, U32 value);
EXPORT void CALL vkCmdSetStencilOpEXT(VkCommandBuffer b, U32 face, U32 fail, U32 pass, U32 depthFail,
    U32 compare);
EXPORT void CALL vkCmdSetViewportWithCountEXT(VkCommandBuffer b, U32 n, const void *values);
EXPORT void CALL vkCmdSetScissorWithCountEXT(VkCommandBuffer b, U32 n, const void *values);
EXPORT void CALL vkCmdBindVertexBuffers2EXT(VkCommandBuffer b, U32 first, U32 count,
    const Handle *buffers, const Size *offsets, const Size *sizes, const Size *strides);
EXPORT void CALL vkResetQueryPoolEXT(VkDevice d, Handle pool, U32 first, U32 n);
EXPORT PFN_vkVoidFunction CALL vkGetInstanceProcAddr(VkInstance instance, const char *name);
#endif
