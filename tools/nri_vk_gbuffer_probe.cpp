#include "rt.hpp"

#include <NRI.h>
#include <Extensions/NRIDeviceCreation.h>
#include <Extensions/NRIWrapperVK.h>
#include <vulkan/vulkan.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <iterator>
#include <limits>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace {
using namespace rt;
constexpr uint32_t kMissId = 0xffffffffu;
constexpr float kNearPlane = 0.01f;
constexpr float kFarPlane = 1000.0f;
constexpr float kRayPlaneMinCosine = 0.1f;

struct Vertex {
    float position[3];
    float normal[3];
    uint32_t material;
    uint32_t primitive;
    float barycentric[3];
    float planePoint[3];
};

struct CameraPush {
    float eyeScale[4];
    float forwardAspect[4];
    float right[4];
    float up[4];
    float clip[4];
    float viewportMode[4];
};

void vkCheck(VkResult result, const char* phase) {
    if (result != VK_SUCCESS)
        throw std::runtime_error(std::string(phase) + " failed with VkResult=" + std::to_string(result));
}

std::vector<uint32_t> readSpirv(const char* path) {
    std::ifstream stream(path, std::ios::binary | std::ios::ate);
    if (!stream) throw std::runtime_error(std::string("cannot open SPIR-V: ") + path);
    const std::streamsize bytes = stream.tellg();
    if (bytes <= 0 || bytes % 4) throw std::runtime_error(std::string("invalid SPIR-V size: ") + path);
    std::vector<uint32_t> data(static_cast<size_t>(bytes) / 4);
    stream.seekg(0);
    if (!stream.read(reinterpret_cast<char*>(data.data()), bytes))
        throw std::runtime_error(std::string("cannot read SPIR-V: ") + path);
    return data;
}

uint32_t memoryType(VkPhysicalDevice physical, uint32_t bits, VkMemoryPropertyFlags flags) {
    VkPhysicalDeviceMemoryProperties properties{};
    vkGetPhysicalDeviceMemoryProperties(physical, &properties);
    for (uint32_t i = 0; i < properties.memoryTypeCount; ++i)
        if ((bits & (1u << i)) && (properties.memoryTypes[i].propertyFlags & flags) == flags) return i;
    throw std::runtime_error("required Vulkan memory type is unavailable");
}

struct Image {
    VkDevice device = VK_NULL_HANDLE;
    VkImage image = VK_NULL_HANDLE;
    VkDeviceMemory memory = VK_NULL_HANDLE;
    VkImageView view = VK_NULL_HANDLE;
    Image() = default;
    Image(const Image&) = delete;
    Image& operator=(const Image&) = delete;
    Image(Image&& other) noexcept { *this = std::move(other); }
    Image& operator=(Image&& other) noexcept {
        if (this != &other) {
            if (view) vkDestroyImageView(device, view, nullptr);
            if (image) vkDestroyImage(device, image, nullptr);
            if (memory) vkFreeMemory(device, memory, nullptr);
            device = std::exchange(other.device, VK_NULL_HANDLE);
            image = std::exchange(other.image, VK_NULL_HANDLE);
            memory = std::exchange(other.memory, VK_NULL_HANDLE);
            view = std::exchange(other.view, VK_NULL_HANDLE);
        }
        return *this;
    }
    ~Image() {
        if (view) vkDestroyImageView(device, view, nullptr);
        if (image) vkDestroyImage(device, image, nullptr);
        if (memory) vkFreeMemory(device, memory, nullptr);
    }
};

struct Buffer {
    VkDevice device = VK_NULL_HANDLE;
    VkBuffer buffer = VK_NULL_HANDLE;
    VkDeviceMemory memory = VK_NULL_HANDLE;
    void* mapped = nullptr;
    Buffer() = default;
    Buffer(const Buffer&) = delete;
    Buffer& operator=(const Buffer&) = delete;
    Buffer(Buffer&& other) noexcept { *this = std::move(other); }
    Buffer& operator=(Buffer&& other) noexcept {
        if (this != &other) {
            if (mapped) vkUnmapMemory(device, memory);
            if (buffer) vkDestroyBuffer(device, buffer, nullptr);
            if (memory) vkFreeMemory(device, memory, nullptr);
            device = std::exchange(other.device, VK_NULL_HANDLE);
            buffer = std::exchange(other.buffer, VK_NULL_HANDLE);
            memory = std::exchange(other.memory, VK_NULL_HANDLE);
            mapped = std::exchange(other.mapped, nullptr);
        }
        return *this;
    }
    ~Buffer() {
        if (mapped) vkUnmapMemory(device, memory);
        if (buffer) vkDestroyBuffer(device, buffer, nullptr);
        if (memory) vkFreeMemory(device, memory, nullptr);
    }
};

struct GpuObjects {
    VkDevice device = VK_NULL_HANDLE;
    std::vector<Image> images;
    Image depth;
    Buffer vertices;
    Buffer readback;
    VkRenderPass renderPass = VK_NULL_HANDLE;
    VkFramebuffer framebuffer = VK_NULL_HANDLE;
    VkPipelineLayout pipelineLayout = VK_NULL_HANDLE;
    VkPipeline pipeline = VK_NULL_HANDLE;
    VkShaderModule vertexShader = VK_NULL_HANDLE;
    VkShaderModule fragmentShader = VK_NULL_HANDLE;
    VkCommandPool commandPool = VK_NULL_HANDLE;
    VkFence fence = VK_NULL_HANDLE;
    ~GpuObjects() {
        if (fence) vkDestroyFence(device, fence, nullptr);
        if (commandPool) vkDestroyCommandPool(device, commandPool, nullptr);
        if (pipeline) vkDestroyPipeline(device, pipeline, nullptr);
        if (pipelineLayout) vkDestroyPipelineLayout(device, pipelineLayout, nullptr);
        if (framebuffer) vkDestroyFramebuffer(device, framebuffer, nullptr);
        if (renderPass) vkDestroyRenderPass(device, renderPass, nullptr);
        if (vertexShader) vkDestroyShaderModule(device, vertexShader, nullptr);
        if (fragmentShader) vkDestroyShaderModule(device, fragmentShader, nullptr);
    }
};

Buffer makeBuffer(VkPhysicalDevice physical, VkDevice device, VkDeviceSize size,
                  VkBufferUsageFlags usage, VkMemoryPropertyFlags properties, bool map) {
    Buffer result{};
    result.device = device;
    VkBufferCreateInfo info{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
    info.size = size;
    info.usage = usage;
    info.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    vkCheck(vkCreateBuffer(device, &info, nullptr, &result.buffer), "vkCreateBuffer");
    VkMemoryRequirements requirements{};
    vkGetBufferMemoryRequirements(device, result.buffer, &requirements);
    VkMemoryAllocateInfo allocation{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    allocation.allocationSize = requirements.size;
    allocation.memoryTypeIndex = memoryType(physical, requirements.memoryTypeBits, properties);
    vkCheck(vkAllocateMemory(device, &allocation, nullptr, &result.memory), "vkAllocateMemory(buffer)");
    vkCheck(vkBindBufferMemory(device, result.buffer, result.memory, 0), "vkBindBufferMemory");
    if (map) vkCheck(vkMapMemory(device, result.memory, 0, requirements.size, 0, &result.mapped), "vkMapMemory");
    return result;
}

Image makeImage(VkPhysicalDevice physical, VkDevice device, uint32_t width, uint32_t height,
                VkFormat format, VkImageUsageFlags usage, VkImageAspectFlags aspect) {
    Image result{};
    result.device = device;
    VkImageCreateInfo info{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    info.imageType = VK_IMAGE_TYPE_2D;
    info.format = format;
    info.extent = {width, height, 1};
    info.mipLevels = 1;
    info.arrayLayers = 1;
    info.samples = VK_SAMPLE_COUNT_1_BIT;
    info.tiling = VK_IMAGE_TILING_OPTIMAL;
    info.usage = usage;
    info.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    info.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
    vkCheck(vkCreateImage(device, &info, nullptr, &result.image), "vkCreateImage");
    VkMemoryRequirements requirements{};
    vkGetImageMemoryRequirements(device, result.image, &requirements);
    VkMemoryAllocateInfo allocation{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    allocation.allocationSize = requirements.size;
    allocation.memoryTypeIndex = memoryType(physical, requirements.memoryTypeBits, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
    vkCheck(vkAllocateMemory(device, &allocation, nullptr, &result.memory), "vkAllocateMemory(image)");
    vkCheck(vkBindImageMemory(device, result.image, result.memory, 0), "vkBindImageMemory");
    VkImageViewCreateInfo viewInfo{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
    viewInfo.image = result.image;
    viewInfo.viewType = VK_IMAGE_VIEW_TYPE_2D;
    viewInfo.format = format;
    viewInfo.subresourceRange = {aspect, 0, 1, 0, 1};
    vkCheck(vkCreateImageView(device, &viewInfo, nullptr, &result.view), "vkCreateImageView");
    return result;
}

VkShaderModule makeShader(VkDevice device, const char* path) {
    const std::vector<uint32_t> code = readSpirv(path);
    VkShaderModuleCreateInfo info{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    info.codeSize = code.size() * sizeof(uint32_t);
    info.pCode = code.data();
    VkShaderModule shader = VK_NULL_HANDLE;
    vkCheck(vkCreateShaderModule(device, &info, nullptr, &shader), "vkCreateShaderModule");
    return shader;
}

std::vector<Vertex> buildVertices(const Scene& scene) {
    if (scene.aperture != 0 || scene.medium.enabled)
        throw std::runtime_error("G-buffer probe requires a pinhole surface scene");
    std::vector<Vertex> vertices;
    for (size_t primitiveId = 0; primitiveId < scene.primitives.size(); ++primitiveId) {
        const Primitive& primitive = scene.primitives[primitiveId];
        if (primitive.shape != Shape::Triangle && primitive.shape != Shape::Quad)
            throw std::runtime_error("G-buffer probe supports triangles and quads only");
        if (primitive.hasNormals)
            throw std::runtime_error("G-buffer probe currently requires flat geometric normals");
        if (primitive.material < 0 || size_t(primitive.material) >= scene.materials.size())
            throw std::runtime_error("invalid primitive material index");
        const Vec normal = unit(cross(primitive.u, primitive.v));
        auto appendTriangle = [&](Vec a, Vec b, Vec c) {
            const Vec positions[3] = {a, b, c};
            const float bary[3][3] = {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}};
            for (int i = 0; i < 3; ++i) {
                Vertex vertex{};
                vertex.position[0] = float(positions[i].x);
                vertex.position[1] = float(positions[i].y);
                vertex.position[2] = float(positions[i].z);
                vertex.normal[0] = float(normal.x);
                vertex.normal[1] = float(normal.y);
                vertex.normal[2] = float(normal.z);
                vertex.material = uint32_t(primitive.material);
                vertex.primitive = uint32_t(primitiveId);
                std::copy(bary[i], bary[i] + 3, vertex.barycentric);
                vertex.planePoint[0] = float(primitive.p.x);
                vertex.planePoint[1] = float(primitive.p.y);
                vertex.planePoint[2] = float(primitive.p.z);
                vertices.push_back(vertex);
            }
        };
        appendTriangle(primitive.p, primitive.p + primitive.u, primitive.p + primitive.v);
        if (primitive.shape == Shape::Quad)
            appendTriangle(primitive.p + primitive.u, primitive.p + primitive.u + primitive.v,
                           primitive.p + primitive.v);
    }
    return vertices;
}

CameraPush makeCameraPush(const Scene& scene, bool rayPlanePosition) {
    const CameraFrame camera = makeCameraFrame(scene);
    CameraPush push{};
    push.eyeScale[0] = float(camera.eye.x); push.eyeScale[1] = float(camera.eye.y);
    push.eyeScale[2] = float(camera.eye.z); push.eyeScale[3] = float(camera.scale);
    push.forwardAspect[0] = float(camera.forward.x); push.forwardAspect[1] = float(camera.forward.y);
    push.forwardAspect[2] = float(camera.forward.z); push.forwardAspect[3] = float(camera.height) / camera.width;
    push.right[0] = float(camera.right.x); push.right[1] = float(camera.right.y); push.right[2] = float(camera.right.z);
    push.up[0] = float(camera.up.x); push.up[1] = float(camera.up.y); push.up[2] = float(camera.up.z);
    push.clip[0] = kNearPlane; push.clip[1] = kFarPlane;
    push.viewportMode[0] = float(camera.width);
    push.viewportMode[1] = float(camera.height);
    push.viewportMode[2] = rayPlanePosition ? 1.0f : 0.0f;
    push.viewportMode[3] = kRayPlaneMinCosine;
    return push;
}

void render(const Scene& scene, const char* vertexPath, const char* fragmentPath,
            VkPhysicalDevice physical, VkDevice device, VkQueue queue, uint32_t queueFamily,
            const char* dumpPath, bool rayPlanePosition) {
    const uint32_t width = uint32_t(scene.width), height = uint32_t(scene.height);
    const size_t pixels = size_t(width) * height;
    const VkFormat colorFormats[] = {
        VK_FORMAT_R32G32B32A32_SFLOAT,
        VK_FORMAT_R32G32B32A32_SFLOAT,
        VK_FORMAT_R32_SFLOAT,
        VK_FORMAT_R32_UINT,
        VK_FORMAT_R32_UINT,
    };
    GpuObjects gpu{};
    gpu.device = device;
    gpu.images.reserve(5);
    for (int i = 0; i < 5; ++i)
        gpu.images.push_back(makeImage(physical, device, width, height, colorFormats[i],
            VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT, VK_IMAGE_ASPECT_COLOR_BIT));
    gpu.depth = makeImage(physical, device, width, height, VK_FORMAT_D32_SFLOAT,
        VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT, VK_IMAGE_ASPECT_DEPTH_BIT);

    std::vector<VkAttachmentDescription> attachments(6);
    std::vector<VkAttachmentReference> colorRefs(5);
    for (uint32_t i = 0; i < 5; ++i) {
        attachments[i].format = colorFormats[i];
        attachments[i].samples = VK_SAMPLE_COUNT_1_BIT;
        attachments[i].loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR;
        attachments[i].storeOp = VK_ATTACHMENT_STORE_OP_STORE;
        attachments[i].stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE;
        attachments[i].stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;
        attachments[i].initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
        attachments[i].finalLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
        colorRefs[i] = {i, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL};
    }
    attachments[5].format = VK_FORMAT_D32_SFLOAT;
    attachments[5].samples = VK_SAMPLE_COUNT_1_BIT;
    attachments[5].loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR;
    attachments[5].storeOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;
    attachments[5].stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE;
    attachments[5].stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;
    attachments[5].initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
    attachments[5].finalLayout = VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL;
    VkAttachmentReference depthRef{5, VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL};
    VkSubpassDescription subpass{};
    subpass.pipelineBindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS;
    subpass.colorAttachmentCount = uint32_t(colorRefs.size());
    subpass.pColorAttachments = colorRefs.data();
    subpass.pDepthStencilAttachment = &depthRef;
    VkSubpassDependency dependencies[2]{};
    dependencies[0].srcSubpass = VK_SUBPASS_EXTERNAL;
    dependencies[0].dstSubpass = 0;
    dependencies[0].srcStageMask = VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT;
    dependencies[0].dstStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT | VK_PIPELINE_STAGE_EARLY_FRAGMENT_TESTS_BIT;
    dependencies[0].dstAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT | VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT;
    dependencies[1].srcSubpass = 0;
    dependencies[1].dstSubpass = VK_SUBPASS_EXTERNAL;
    dependencies[1].srcStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT;
    dependencies[1].dstStageMask = VK_PIPELINE_STAGE_TRANSFER_BIT;
    dependencies[1].srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
    dependencies[1].dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
    VkRenderPassCreateInfo renderPassInfo{VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO};
    renderPassInfo.attachmentCount = uint32_t(attachments.size());
    renderPassInfo.pAttachments = attachments.data();
    renderPassInfo.subpassCount = 1;
    renderPassInfo.pSubpasses = &subpass;
    renderPassInfo.dependencyCount = 2;
    renderPassInfo.pDependencies = dependencies;
    vkCheck(vkCreateRenderPass(device, &renderPassInfo, nullptr, &gpu.renderPass), "vkCreateRenderPass");
    std::vector<VkImageView> views;
    for (const Image& image : gpu.images) views.push_back(image.view);
    views.push_back(gpu.depth.view);
    VkFramebufferCreateInfo framebufferInfo{VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO};
    framebufferInfo.renderPass = gpu.renderPass;
    framebufferInfo.attachmentCount = uint32_t(views.size());
    framebufferInfo.pAttachments = views.data();
    framebufferInfo.width = width;
    framebufferInfo.height = height;
    framebufferInfo.layers = 1;
    vkCheck(vkCreateFramebuffer(device, &framebufferInfo, nullptr, &gpu.framebuffer), "vkCreateFramebuffer");

    gpu.vertexShader = makeShader(device, vertexPath);
    gpu.fragmentShader = makeShader(device, fragmentPath);
    VkPushConstantRange pushRange{};
    pushRange.stageFlags = VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT;
    pushRange.size = sizeof(CameraPush);
    VkPipelineLayoutCreateInfo layoutInfo{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    layoutInfo.pushConstantRangeCount = 1;
    layoutInfo.pPushConstantRanges = &pushRange;
    vkCheck(vkCreatePipelineLayout(device, &layoutInfo, nullptr, &gpu.pipelineLayout), "vkCreatePipelineLayout");

    const std::vector<Vertex> vertices = buildVertices(scene);
    gpu.vertices = makeBuffer(physical, device, sizeof(Vertex) * vertices.size(), VK_BUFFER_USAGE_VERTEX_BUFFER_BIT,
        VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, true);
    std::memcpy(gpu.vertices.mapped, vertices.data(), sizeof(Vertex) * vertices.size());
    const VkDeviceSize pixelBytes = VkDeviceSize(pixels) * 16;
    const VkDeviceSize offsets[] = {0, pixelBytes, pixelBytes * 2, pixelBytes * 2 + pixels * 4,
                                    pixelBytes * 2 + pixels * 8};
    const VkDeviceSize readbackBytes = pixelBytes * 2 + pixels * 12;
    gpu.readback = makeBuffer(physical, device, readbackBytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT,
        VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, true);

    VkPipelineShaderStageCreateInfo shaderStages[2]{};
    shaderStages[0].sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
    shaderStages[0].stage = VK_SHADER_STAGE_VERTEX_BIT;
    shaderStages[0].module = gpu.vertexShader;
    shaderStages[0].pName = "main";
    shaderStages[1].sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
    shaderStages[1].stage = VK_SHADER_STAGE_FRAGMENT_BIT;
    shaderStages[1].module = gpu.fragmentShader;
    shaderStages[1].pName = "main";
    VkVertexInputBindingDescription vertexBinding{0, sizeof(Vertex), VK_VERTEX_INPUT_RATE_VERTEX};
    VkVertexInputAttributeDescription attributes[] = {
        {0, 0, VK_FORMAT_R32G32B32_SFLOAT, offsetof(Vertex, position)},
        {1, 0, VK_FORMAT_R32G32B32_SFLOAT, offsetof(Vertex, normal)},
        {2, 0, VK_FORMAT_R32_UINT, offsetof(Vertex, material)},
        {3, 0, VK_FORMAT_R32_UINT, offsetof(Vertex, primitive)},
        {4, 0, VK_FORMAT_R32G32B32_SFLOAT, offsetof(Vertex, barycentric)},
        {5, 0, VK_FORMAT_R32G32B32_SFLOAT, offsetof(Vertex, planePoint)},
    };
    VkPipelineVertexInputStateCreateInfo vertexInput{VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
    vertexInput.vertexBindingDescriptionCount = 1;
    vertexInput.pVertexBindingDescriptions = &vertexBinding;
    vertexInput.vertexAttributeDescriptionCount = uint32_t(std::size(attributes));
    vertexInput.pVertexAttributeDescriptions = attributes;
    VkPipelineInputAssemblyStateCreateInfo inputAssembly{VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO};
    inputAssembly.topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST;
    VkPipelineViewportStateCreateInfo viewportState{VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO};
    viewportState.viewportCount = 1;
    viewportState.scissorCount = 1;
    VkPipelineRasterizationStateCreateInfo rasterization{VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO};
    rasterization.polygonMode = VK_POLYGON_MODE_FILL;
    rasterization.cullMode = VK_CULL_MODE_NONE;
    rasterization.frontFace = VK_FRONT_FACE_COUNTER_CLOCKWISE;
    rasterization.lineWidth = 1.0f;
    VkPipelineMultisampleStateCreateInfo multisample{VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO};
    multisample.rasterizationSamples = VK_SAMPLE_COUNT_1_BIT;
    VkPipelineDepthStencilStateCreateInfo depthState{VK_STRUCTURE_TYPE_PIPELINE_DEPTH_STENCIL_STATE_CREATE_INFO};
    depthState.depthTestEnable = VK_TRUE;
    depthState.depthWriteEnable = VK_TRUE;
    depthState.depthCompareOp = VK_COMPARE_OP_LESS;
    VkPipelineColorBlendAttachmentState blendAttachments[5]{};
    for (auto& blend : blendAttachments) blend.colorWriteMask = VK_COLOR_COMPONENT_R_BIT | VK_COLOR_COMPONENT_G_BIT |
        VK_COLOR_COMPONENT_B_BIT | VK_COLOR_COMPONENT_A_BIT;
    VkPipelineColorBlendStateCreateInfo blend{VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO};
    blend.attachmentCount = 5;
    blend.pAttachments = blendAttachments;
    VkDynamicState dynamicValues[] = {VK_DYNAMIC_STATE_VIEWPORT, VK_DYNAMIC_STATE_SCISSOR};
    VkPipelineDynamicStateCreateInfo dynamic{VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO};
    dynamic.dynamicStateCount = 2;
    dynamic.pDynamicStates = dynamicValues;
    VkGraphicsPipelineCreateInfo pipelineInfo{VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO};
    pipelineInfo.stageCount = 2;
    pipelineInfo.pStages = shaderStages;
    pipelineInfo.pVertexInputState = &vertexInput;
    pipelineInfo.pInputAssemblyState = &inputAssembly;
    pipelineInfo.pViewportState = &viewportState;
    pipelineInfo.pRasterizationState = &rasterization;
    pipelineInfo.pMultisampleState = &multisample;
    pipelineInfo.pDepthStencilState = &depthState;
    pipelineInfo.pColorBlendState = &blend;
    pipelineInfo.pDynamicState = &dynamic;
    pipelineInfo.layout = gpu.pipelineLayout;
    pipelineInfo.renderPass = gpu.renderPass;
    pipelineInfo.subpass = 0;
    vkCheck(vkCreateGraphicsPipelines(device, VK_NULL_HANDLE, 1, &pipelineInfo, nullptr, &gpu.pipeline),
            "vkCreateGraphicsPipelines");

    VkCommandPoolCreateInfo poolInfo{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    poolInfo.queueFamilyIndex = queueFamily;
    vkCheck(vkCreateCommandPool(device, &poolInfo, nullptr, &gpu.commandPool), "vkCreateCommandPool");
    VkCommandBufferAllocateInfo commandAllocation{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    commandAllocation.commandPool = gpu.commandPool;
    commandAllocation.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
    commandAllocation.commandBufferCount = 1;
    VkCommandBuffer command = VK_NULL_HANDLE;
    vkCheck(vkAllocateCommandBuffers(device, &commandAllocation, &command), "vkAllocateCommandBuffers");
    VkFenceCreateInfo fenceInfo{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    vkCheck(vkCreateFence(device, &fenceInfo, nullptr, &gpu.fence), "vkCreateFence");
    VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    vkCheck(vkBeginCommandBuffer(command, &begin), "vkBeginCommandBuffer");
    VkClearValue clears[6]{};
    clears[0].color.float32[3] = 0;
    clears[1].color.float32[3] = 0;
    clears[2].color.float32[0] = 0;
    clears[3].color.uint32[0] = kMissId;
    clears[4].color.uint32[0] = kMissId;
    clears[5].depthStencil = {1.0f, 0};
    VkRenderPassBeginInfo renderBegin{VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO};
    renderBegin.renderPass = gpu.renderPass;
    renderBegin.framebuffer = gpu.framebuffer;
    renderBegin.renderArea = {{0, 0}, {width, height}};
    renderBegin.clearValueCount = 6;
    renderBegin.pClearValues = clears;
    vkCmdBeginRenderPass(command, &renderBegin, VK_SUBPASS_CONTENTS_INLINE);
    vkCmdBindPipeline(command, VK_PIPELINE_BIND_POINT_GRAPHICS, gpu.pipeline);
    VkViewport viewport{0, 0, float(width), float(height), 0, 1};
    VkRect2D scissor{{0, 0}, {width, height}};
    vkCmdSetViewport(command, 0, 1, &viewport);
    vkCmdSetScissor(command, 0, 1, &scissor);
    const VkDeviceSize vertexOffset = 0;
    vkCmdBindVertexBuffers(command, 0, 1, &gpu.vertices.buffer, &vertexOffset);
    const CameraPush camera = makeCameraPush(scene, rayPlanePosition);
    vkCmdPushConstants(command, gpu.pipelineLayout, VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT,
                       0, sizeof(camera), &camera);
    vkCmdDraw(command, uint32_t(vertices.size()), 1, 0, 0);
    vkCmdEndRenderPass(command);
    for (uint32_t attachment = 0; attachment < 5; ++attachment) {
        VkBufferImageCopy copy{};
        copy.bufferOffset = offsets[attachment];
        copy.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
        copy.imageExtent = {width, height, 1};
        vkCmdCopyImageToBuffer(command, gpu.images[attachment].image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                               gpu.readback.buffer, 1, &copy);
    }
    vkCheck(vkEndCommandBuffer(command), "vkEndCommandBuffer");
    VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
    submit.commandBufferCount = 1;
    submit.pCommandBuffers = &command;
    vkCheck(vkQueueSubmit(queue, 1, &submit, gpu.fence), "vkQueueSubmit");
    vkCheck(vkWaitForFences(device, 1, &gpu.fence, VK_TRUE, 30'000'000'000ull), "vkWaitForFences");

    const auto* bytes = static_cast<const uint8_t*>(gpu.readback.mapped);
    const float* positions = reinterpret_cast<const float*>(bytes + offsets[0]);
    const float* normals = reinterpret_cast<const float*>(bytes + offsets[1]);
    const float* distances = reinterpret_cast<const float*>(bytes + offsets[2]);
    const uint32_t* materials = reinterpret_cast<const uint32_t*>(bytes + offsets[3]);
    const uint32_t* primitiveIds = reinterpret_cast<const uint32_t*>(bytes + offsets[4]);
    if (dumpPath) {
        std::ofstream dump(dumpPath);
        if (!dump) throw std::runtime_error(std::string("cannot create G-buffer TSV: ") + dumpPath);
        dump << std::setprecision(std::numeric_limits<float>::max_digits10);
        dump << "RT_GBUFFER_REFERENCE 2\nsize " << width << " " << height
             << "\npixel_center 0.5 0.5\nrow_order top_down\nposition_mode "
             << (rayPlanePosition ? "ray_plane" : "interpolated")
             << "\ncolumns x y primitive_id edge plane_fallback position_x position_y position_z ray_distance\n";
        for (uint32_t y = 0; y < height; ++y) for (uint32_t x = 0; x < width; ++x) {
            const size_t pixel = size_t(y) * width + x;
            const bool edge = positions[pixel * 4 + 3] == 2;
            const bool planeFallback = positions[pixel * 4 + 3] == 3;
            dump << x << " " << y << " " << primitiveIds[pixel] << " " << (edge ? 1 : 0) << " "
                 << (planeFallback ? 1 : 0) << " "
                 << positions[pixel * 4] << " " << positions[pixel * 4 + 1] << " "
                 << positions[pixel * 4 + 2] << " " << distances[pixel] << "\n";
        }
    }
    uint64_t cpuHits = 0, gpuHits = 0, edgeFallback = 0, planeFallback = 0, idMismatches = 0;
    uint64_t strictPositionMismatches = 0, strictDistanceMismatches = 0;
    uint64_t strictValueMismatches = 0, valueMismatches = 0;
    double maxPositionError = 0, maxNormalError = 0, maxDepthError = 0;
    double maxPlaneReconstructionError = 0;
    uint32_t cpuMinX = width, cpuMinY = height, cpuMaxX = 0, cpuMaxY = 0;
    uint32_t gpuMinX = width, gpuMinY = height, gpuMaxX = 0, gpuMaxY = 0;
    bool printedMismatch = false;
    std::vector<uint64_t> cpuPrimitiveHits(scene.primitives.size()), gpuPrimitiveHits(scene.primitives.size());
    Stats stats;
    for (uint32_t y = 0; y < height; ++y) for (uint32_t x = 0; x < width; ++x) {
        const size_t pixel = size_t(y) * width + x;
        Hit hit;
        const Ray ray = cameraRay(scene, double(x) + .5, double(y) + .5);
        const bool cpuHit = scene.intersect(ray, hit, stats, false, false, HitAttributes::Full);
        cpuHits += cpuHit;
        if (cpuHit) {
            cpuMinX = std::min(cpuMinX, x); cpuMinY = std::min(cpuMinY, y);
            cpuMaxX = std::max(cpuMaxX, x); cpuMaxY = std::max(cpuMaxY, y);
            ++cpuPrimitiveHits[size_t(hit.primitive)];
            const Primitive& primitive = scene.primitives[size_t(hit.primitive)];
            const Vec planeNormal = unit(cross(primitive.u, primitive.v));
            const double denominator = dot(ray.d, planeNormal);
            if (std::abs(denominator) > 1e-12) {
                const double planeT = dot(primitive.p - ray.o, planeNormal) / denominator;
                const Vec planePoint = ray.o + ray.d * planeT;
                const double reconstructionError = std::max({std::abs(planePoint.x - hit.p.x),
                    std::abs(planePoint.y - hit.p.y), std::abs(planePoint.z - hit.p.z)});
                maxPlaneReconstructionError = std::max(maxPlaneReconstructionError, reconstructionError);
            }
        }
        const bool gpuHit = positions[pixel * 4 + 3] != 0;
        if (positions[pixel * 4 + 3] == 2) {
            ++edgeFallback;
            continue;
        }
        if (positions[pixel * 4 + 3] == 3) {
            ++planeFallback;
            continue;
        }
        gpuHits += gpuHit;
        if (gpuHit) {
            gpuMinX = std::min(gpuMinX, x); gpuMinY = std::min(gpuMinY, y);
            gpuMaxX = std::max(gpuMaxX, x); gpuMaxY = std::max(gpuMaxY, y);
        }
        if (cpuHit != gpuHit) {
            ++idMismatches;
            if (!printedMismatch) {
                std::cout << "first_coverage_mismatch x=" << x << " y=" << y << " cpu_hit=" << cpuHit
                          << " gpu_hit=" << gpuHit << " cpu_primitive=" << hit.primitive
                          << " gpu_primitive=" << primitiveIds[pixel] << " gpu_position="
                          << positions[pixel * 4] << "," << positions[pixel * 4 + 1] << ","
                          << positions[pixel * 4 + 2] << "\n";
                printedMismatch = true;
            }
            continue;
        }
        if (!cpuHit) continue;
        const uint32_t cpuMaterial = uint32_t(scene.primitives[size_t(hit.primitive)].material);
        if (materials[pixel] != cpuMaterial || primitiveIds[pixel] != uint32_t(hit.primitive)) {
            ++idMismatches;
            continue;
        }
        ++gpuPrimitiveHits[size_t(primitiveIds[pixel])];
        const double posError = std::max({std::abs(double(positions[pixel * 4]) - hit.p.x),
                                          std::abs(double(positions[pixel * 4 + 1]) - hit.p.y),
                                          std::abs(double(positions[pixel * 4 + 2]) - hit.p.z)});
        const double normalError = std::max({std::abs(double(normals[pixel * 4]) - hit.n.x),
                                             std::abs(double(normals[pixel * 4 + 1]) - hit.n.y),
                                             std::abs(double(normals[pixel * 4 + 2]) - hit.n.z)});
        const double depthError = std::abs(double(distances[pixel]) - hit.t);
        maxPositionError = std::max(maxPositionError, posError);
        maxNormalError = std::max(maxNormalError, normalError);
        maxDepthError = std::max(maxDepthError, depthError);
        if (posError > 3e-5) ++strictPositionMismatches;
        if (depthError > 3e-5) ++strictDistanceMismatches;
        if (posError > 3e-5 || normalError > 2e-6 || depthError > 3e-5) ++strictValueMismatches;
        // Vertex positions are uploaded as float and rasterized barycentrics
        // are finite precision; the CPU reference intersects in double.
        if (posError > 5e-4 || normalError > 2e-6 || depthError > 5e-4) ++valueMismatches;
    }
    std::cout << "nri_vk_gbuffer=summary device=" << scene.width << "x" << scene.height
              << " pixel_sample=center row_order=top_down clear_ids=0xffffffff edge_ids=0xffffffff"
              << " cpu_hits=" << cpuHits << " gpu_hits=" << gpuHits
              << " edge_fallback=" << edgeFallback << " id_mismatches=" << idMismatches
              << " plane_fallback=" << planeFallback
              << " position_mode=" << (rayPlanePosition ? "ray_plane" : "interpolated")
              << " min_ray_plane_cosine=" << kRayPlaneMinCosine
              << " strict_position_3e-5=" << strictPositionMismatches
              << " strict_distance_3e-5=" << strictDistanceMismatches
              << " strict_3e-5_value_mismatches=" << strictValueMismatches
              << " value_mismatches=" << valueMismatches << " max_position_error=" << maxPositionError
              << " max_normal_error=" << maxNormalError << " max_ray_distance_error=" << maxDepthError << "\n";
    std::cout << "max_cpu_plane_reconstruction_error=" << maxPlaneReconstructionError << "\n";
    std::cout << "cpu_bounds=" << cpuMinX << "," << cpuMinY << "-" << cpuMaxX << "," << cpuMaxY
              << " gpu_bounds=" << gpuMinX << "," << gpuMinY << "-" << gpuMaxX << "," << gpuMaxY << "\n";
    for (size_t i = 0; i < scene.primitives.size(); ++i) {
        const Primitive& p = scene.primitives[i];
        const CameraFrame camera = makeCameraFrame(scene);
        const Vec verticesForPrint[4] = {p.p, p.p + p.u, p.p + p.v, p.p + p.u + p.v};
        const size_t count = p.shape == Shape::Quad ? 4 : 3;
        std::cout << "primitive=" << i << " shape=" << (p.shape == Shape::Quad ? "quad" : "triangle")
                  << " cpu_hits=" << cpuPrimitiveHits[i] << " gpu_hits=" << gpuPrimitiveHits[i] << " projected=";
        for (size_t j = 0; j < count; ++j) {
            const Vec d = verticesForPrint[j] - camera.eye;
            const double z = dot(d, camera.forward);
            const double ndcX = dot(d, camera.right) / (z * camera.scale);
            const double ndcY = dot(d, camera.up) / (z * camera.scale * double(camera.height) / camera.width);
            const double clipZ = kFarPlane / (kFarPlane - kNearPlane) * z - kFarPlane * kNearPlane /
                                 (kFarPlane - kNearPlane);
            std::cout << (j ? ";" : "") << "(" << (ndcX + 1) * .5 * camera.width << ","
                      << (1 - ndcY) * .5 * camera.height << ",w=" << z << ",z=" << clipZ
                      << ",ndc=" << ndcX << "," << -ndcY << ")";
        }
        std::cout << "\n";
    }
    if (idMismatches || valueMismatches)
        throw std::runtime_error("Vulkan G-buffer did not match CPU center-ray reference outside edge fallback");
}

} // namespace

int main(int argc, char** argv) {
    if (argc < 4) {
        std::cerr << "usage: rt_nri_vk_gbuffer_probe scene.rt gbuffer.vert.spv gbuffer.frag.spv "
                     "[--position-mode interpolate|ray-plane] [--dump-tsv file.tsv]\n";
        return 2;
    }
    bool rayPlanePosition = false;
    const char* dumpPath = nullptr;
    for (int i = 4; i < argc;) {
        const std::string option = argv[i++];
        if (option == "--dump-tsv" && i < argc && !dumpPath) {
            dumpPath = argv[i++];
        } else if (option == "--position-mode" && i < argc) {
            const std::string mode = argv[i++];
            if (mode == "interpolate") rayPlanePosition = false;
            else if (mode == "ray-plane") rayPlanePosition = true;
            else {
                std::cerr << "position mode must be interpolate or ray-plane\n";
                return 2;
            }
        } else {
            std::cerr << "invalid or incomplete option: " << option << "\n";
            return 2;
        }
    }
    nri::Device* nriDevice = nullptr;
    VkInstance instance = VK_NULL_HANDLE;
    VkDevice device = VK_NULL_HANDLE;
    try {
        Scene scene;
        scene.load(argv[1]);
        scene.build();
        VkApplicationInfo application{VK_STRUCTURE_TYPE_APPLICATION_INFO};
        application.pApplicationName = "rt_nri_vk_gbuffer_probe";
        application.applicationVersion = 1;
        application.pEngineName = "raytracing-research";
        application.engineVersion = 1;
        application.apiVersion = VK_API_VERSION_1_3;
        VkInstanceCreateInfo instanceInfo{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
        instanceInfo.pApplicationInfo = &application;
        vkCheck(vkCreateInstance(&instanceInfo, nullptr, &instance), "vkCreateInstance");
        uint32_t physicalCount = 0;
        vkCheck(vkEnumeratePhysicalDevices(instance, &physicalCount, nullptr), "vkEnumeratePhysicalDevices(count)");
        if (!physicalCount) throw std::runtime_error("no Vulkan physical device");
        std::vector<VkPhysicalDevice> physicals(physicalCount);
        vkCheck(vkEnumeratePhysicalDevices(instance, &physicalCount, physicals.data()), "vkEnumeratePhysicalDevices");
        VkPhysicalDevice physical = physicals.front();
        VkPhysicalDeviceProperties properties{};
        vkGetPhysicalDeviceProperties(physical, &properties);
        uint32_t familyCount = 0;
        vkGetPhysicalDeviceQueueFamilyProperties(physical, &familyCount, nullptr);
        std::vector<VkQueueFamilyProperties> families(familyCount);
        vkGetPhysicalDeviceQueueFamilyProperties(physical, &familyCount, families.data());
        uint32_t queueFamily = UINT32_MAX;
        for (uint32_t i = 0; i < familyCount; ++i) {
            if (families[i].queueCount && (families[i].queueFlags & VK_QUEUE_GRAPHICS_BIT)) {
                queueFamily = i;
                break;
            }
        }
        if (queueFamily == UINT32_MAX) throw std::runtime_error("no graphics queue family");
        const float priority = 1;
        VkDeviceQueueCreateInfo queueInfo{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
        queueInfo.queueFamilyIndex = queueFamily;
        queueInfo.queueCount = 1;
        queueInfo.pQueuePriorities = &priority;
        VkPhysicalDeviceVulkan13Features features13{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES};
        features13.dynamicRendering = VK_TRUE;
        features13.synchronization2 = VK_TRUE;
        VkDeviceCreateInfo deviceInfo{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
        deviceInfo.pNext = &features13;
        deviceInfo.queueCreateInfoCount = 1;
        deviceInfo.pQueueCreateInfos = &queueInfo;
        vkCheck(vkCreateDevice(physical, &deviceInfo, nullptr, &device), "vkCreateDevice");

        nri::QueueFamilyVKDesc queueDesc{};
        queueDesc.queueNum = 1;
        queueDesc.queueType = nri::QueueType::GRAPHICS;
        queueDesc.familyIndex = queueFamily;
        nri::DeviceCreationVKDesc creation{};
        creation.vkBindingOffsets = {};
        creation.vkInstance = instance;
        creation.vkDevice = device;
        creation.vkPhysicalDevice = physical;
        creation.queueFamilies = &queueDesc;
        creation.queueFamilyNum = 1;
        creation.minorVersion = uint8_t(VK_VERSION_MINOR(properties.apiVersion));
        creation.enableNRIValidation = true;
        const nri::Result createResult = nri::nriCreateDeviceFromVKDevice(creation, nriDevice);
        if (createResult != nri::Result::SUCCESS || !nriDevice)
            throw std::runtime_error("NRI failed to wrap the Vulkan device: " + std::to_string(int(createResult)));
        nri::CoreInterface core{};
        const nri::Result coreResult = nri::nriGetInterface(*nriDevice, "CoreInterface", sizeof(core), &core);
        if (coreResult != nri::Result::SUCCESS) throw std::runtime_error("NRI CoreInterface unavailable");
        VkQueue queue = VK_NULL_HANDLE;
        vkGetDeviceQueue(device, queueFamily, 0, &queue);
        render(scene, argv[2], argv[3], physical, device, queue, queueFamily,
               dumpPath, rayPlanePosition);
        nri::nriDestroyDevice(nriDevice);
        vkDestroyDevice(device, nullptr);
        vkDestroyInstance(instance, nullptr);
        return 0;
    } catch (const std::exception& exception) {
        std::cerr << "nri_vk_gbuffer=failed reason=\"" << exception.what() << "\"\n";
        if (nriDevice) nri::nriDestroyDevice(nriDevice);
        if (device) vkDestroyDevice(device, nullptr);
        if (instance) vkDestroyInstance(instance, nullptr);
        return 1;
    }
}
