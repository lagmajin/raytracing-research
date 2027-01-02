#include "../include/transport_aov.h"
#include "../include/ray_lod.hpp"
#include "rt.hpp"
#include <functional>
#include "wave_studio.hpp"
#include <random>
#include "../include/room_beams.hpp"
#include "../include/room_connections.hpp"
#include "gi_file.hpp"
#include "scene_features.hpp"
#include "room_panels.hpp"
#include "pipeline_store.hpp"
#include "scene_upload.hpp"
#include "shadow_eight.hpp"
#include "live_view.hpp"
#include "nri_vk_instances.hpp"

#ifdef RT_PARALLEL_READBACK
#include <oneapi/tbb/parallel_for.h>
#include <oneapi/tbb/task_arena.h>
#endif
#include <future>
#include <thread>
#if defined(_WIN32) && !defined(VK_USE_PLATFORM_WIN32_KHR)
#define VK_USE_PLATFORM_WIN32_KHR
#endif
#include <NRI.h>
#include <Extensions/NRIDeviceCreation.h>
#include <Extensions/NRIWrapperVK.h>
#include <vulkan/vulkan.h>
#ifdef RT_ROOM_OIDN
#include <OpenImageDenoise/oidn.h>
#endif

#include <algorithm>
#include <array>
#include <charconv>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <filesystem>
#include <sstream>
#include <iomanip>
#include <iostream>
#include <iterator>
#include <limits>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#ifdef RT_LIVE_NRD
#define LIVE_VK
#include "live_relax.hpp"
#endif
namespace {
using namespace rt;

static std::string jsonQuote(const std::string& input) {
    std::ostringstream out; out<<'"';
    for(unsigned char c:input) {
        if(c=='"' || c=='\\') out<<'\\'<<char(c);
        else if(c<0x20) out<<"\\u00"<<std::hex<<std::setw(2)<<std::setfill('0')<<unsigned(c)<<std::dec;
        else out<<char(c);
    }
    out<<'"'; return out.str();
}
constexpr uint32_t kMissId = 0xffffffffu;
constexpr VkDeviceSize kMaxVisibilityTableBytes = VkDeviceSize(128) * 1024 * 1024;
constexpr float kNearPlane = 0.01f;
constexpr float kFarPlane = 1000.0f;
constexpr float kRayPlaneMinCosine = 0.1f;

struct RayVertex {
    float position[3], shadingNormal[3], uv[2];
};
static_assert(sizeof(RayVertex)==32);
struct Vertex {
    float position[3];
    float normal[3]; // flat geometric normal
    uint32_t material;
    uint32_t primitive;
    float barycentric[3];
    float planePoint[3];
    float shadingNormal[3];
    float uv[2];
    float basisU[3];
    float basisV[3];
    float normalBase[3];
    float normalDeltaU[3];
    float normalDeltaV[3];
    float uvBase[2];
    float uvDeltaU[2];
    float uvDeltaV[2];
};
static_assert(sizeof(Vertex) == 40 * sizeof(uint32_t), "compute shader vertex word stride changed");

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
    if(flags&VK_MEMORY_PROPERTY_HOST_CACHED_BIT)
        return memoryType(physical,bits,flags & ~VK_MEMORY_PROPERTY_HOST_CACHED_BIT);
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

struct StaticBlock;
struct Buffer {
    std::shared_ptr<StaticBlock> block;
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
            block=std::move(other.block);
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
    VkCommandPool copyPool = VK_NULL_HANDLE;
    VkSemaphore ready = VK_NULL_HANDLE;
    VkSemaphore secondReady = VK_NULL_HANDLE;
    VkFence secondFence = VK_NULL_HANDLE;
    ~GpuObjects() {
        if (secondReady) vkDestroySemaphore(device, secondReady, nullptr);
        if (secondFence) vkDestroyFence(device, secondFence, nullptr);
        if (ready) vkDestroySemaphore(device, ready, nullptr);
        if (copyPool) vkDestroyCommandPool(device, copyPool, nullptr);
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
                  VkBufferUsageFlags usage, VkMemoryPropertyFlags properties, bool map,
                  bool deviceAddress = false, VkDeviceSize* exported = nullptr) {
    Buffer result{};
    result.device = device;
    VkBufferCreateInfo info{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
    VkExternalMemoryBufferCreateInfo external{VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_BUFFER_CREATE_INFO};
    external.handleTypes=VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_WIN32_BIT;
    if(exported) info.pNext=&external;
    info.size = size;
    info.usage = usage | (deviceAddress ? VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT : 0);
    info.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    vkCheck(vkCreateBuffer(device, &info, nullptr, &result.buffer), "vkCreateBuffer");
    VkMemoryRequirements requirements{};
    vkGetBufferMemoryRequirements(device, result.buffer, &requirements);
    VkMemoryAllocateInfo allocation{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    allocation.allocationSize = requirements.size;
    allocation.memoryTypeIndex = memoryType(physical, requirements.memoryTypeBits, properties);
    VkMemoryAllocateFlagsInfo addressFlags{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO};
    if (deviceAddress) {
        addressFlags.flags = VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT;
        allocation.pNext = &addressFlags;
    }
    VkExportMemoryAllocateInfo share{VK_STRUCTURE_TYPE_EXPORT_MEMORY_ALLOCATE_INFO};
    if(exported) {
        *exported=requirements.size;
        share.handleTypes=external.handleTypes;
        share.pNext=allocation.pNext;
        allocation.pNext=&share;
    }
    vkCheck(vkAllocateMemory(device, &allocation, nullptr, &result.memory), "vkAllocateMemory(buffer)");
    vkCheck(vkBindBufferMemory(device, result.buffer, result.memory, 0), "vkBindBufferMemory");
    if (map) vkCheck(vkMapMemory(device, result.memory, 0, requirements.size, 0, &result.mapped), "vkMapMemory");
    return result;
}

Image makeImage(VkPhysicalDevice physical, VkDevice device, uint32_t width, uint32_t height,
                VkFormat format, VkImageUsageFlags usage, VkImageAspectFlags aspect, const uint32_t* families = nullptr) {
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
    if (families) {
        info.sharingMode = VK_SHARING_MODE_CONCURRENT;
        info.queueFamilyIndexCount = 2;
        info.pQueueFamilyIndices = families;
    }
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

// The driver may accept a seed without using it. Report seeded,
// not a cache hit. Do not save an empty Vulkan header.
template<class Create>
void cachedPipeline(VkDevice device,const VkPhysicalDeviceProperties& props,
                    pso::Entry& entry,const pso::Options& options,const char* name,Create create) {
    const auto start=pso::Clock::now();
    entry.word(props.vendorID);
    entry.word(props.deviceID);
    entry.word(props.driverVersion);
    entry.add(props.pipelineCacheUUID,VK_UUID_SIZE);
    auto blob=entry.read(options,name);
    VkPipelineCache handle=VK_NULL_HANDLE;
    if(!entry.path.empty()) {
        VkPipelineCacheCreateInfo ci{VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO};
        if(!blob.empty()) {
            VkPipelineCacheHeaderVersionOne h{};
            if(blob.size()>=sizeof(h)) std::memcpy(&h,blob.data(),sizeof(h));
            if(h.headerSize==sizeof(h) && h.headerVersion==VK_PIPELINE_CACHE_HEADER_VERSION_ONE &&
               h.vendorID==props.vendorID && h.deviceID==props.deviceID &&
               std::memcmp(h.pipelineCacheUUID,props.pipelineCacheUUID,VK_UUID_SIZE)==0) {
                ci.initialDataSize=blob.size();
                ci.pInitialData=blob.data();
            } else { entry.status="invalid"; blob.clear(); entry.bytes=0; }
        }
        if(vkCreatePipelineCache(device,&ci,nullptr,&handle)!=VK_SUCCESS) {
            entry.status="unavailable";
            handle=VK_NULL_HANDLE;
        }
    }
    VkResult result=create(handle);
    if(result!=VK_SUCCESS && handle) {
        vkDestroyPipelineCache(device,handle,nullptr);
        handle=VK_NULL_HANDLE;
        entry.status="rejected";
        result=create(VK_NULL_HANDLE);
    }
    if(handle) {
        // Each entry represents one shader configuration. A valid seed
        // already contains this pipeline. Avoid serializing it again.
        size_t n=0;
        if(blob.empty() &&
           vkGetPipelineCacheData(device,handle,&n,nullptr)==VK_SUCCESS && n<=pso::Entry::limit &&
           n>sizeof(VkPipelineCacheHeaderVersionOne)) {
            try {
                std::vector<unsigned char> data(n);
                if(vkGetPipelineCacheData(device,handle,&n,data.data())==VK_SUCCESS)
                    entry.write(data.data(),n);
            } catch(const std::bad_alloc&) { entry.status="unavailable"; }
        }
        vkDestroyPipelineCache(device,handle,nullptr);
    }
    vkCheck(result,name);
    std::cout<<name<<"_cache="<<entry.status<<" "<<name<<"_bytes="<<entry.bytes
             <<" "<<name<<"_ms="<<pso::elapsed(start)<<"\n";
}

// Previous versions derive the film extent from the G-buffer. Their
// full-ray path would silently render only a single pixel with placeholders.
constexpr uint32_t rayOnlySpecId = 90;
bool hasSpecId(const std::vector<uint32_t>& code,uint32_t id) {
    constexpr uint32_t opDecorate=71, specId=1;
    for(size_t i=5;i<code.size();) {
        uint32_t n=code[i]>>16;
        if(!n || n>code.size()-i) return false;
        if(n==4 && (code[i]&0xffffu)==opDecorate && code[i+2]==specId &&
           code[i+3]==id) return true;
        i+=n;
    }
    return false;
}

VkShaderModule makeShader(VkDevice device, const char* path, pso::Entry* entry, bool rayOnly=false,bool packed=false,bool compact=false,bool roomQueue=false,bool roomDiagnostic=false,bool fixedPrimary=false,bool filmShift=false,bool stereoCache=false,bool beam=false,bool connections=false,bool spatial=false,bool globalRoom=false,bool wideRoom=false,bool tiles=false,bool poses=false) {
    const std::vector<uint32_t> code = readSpirv(path);
    if(poses!=hasSpecId(code,112)) throw std::runtime_error("RT_TWO_POSES and --pose-triangles must match");
    if(tiles!=hasSpecId(code,111)) throw std::runtime_error("room tile shader mismatch");
    if(wideRoom!=hasSpecId(code,110)) throw std::runtime_error("wide room shader mismatch");
    if(globalRoom!=hasSpecId(code,109)) throw std::runtime_error("global room shader mismatch");
    if(spatial!=hasSpecId(code,108)) throw std::runtime_error("spatial BLAS requires matching primitive remap");
    if(connections!=hasSpecId(code,106)) throw std::runtime_error("connection masks and shader must match");
    if(beam!=hasSpecId(code,105)) throw std::runtime_error("beam and shader must match");
    if(stereoCache!=hasSpecId(code,104)) throw std::runtime_error("stereo cache and shader must match");
    if(filmShift!=hasSpecId(code,103)) throw std::runtime_error("film step and shader must match");
    if(fixedPrimary!=hasSpecId(code,102))
        throw std::runtime_error("fixed-primary flag and shader must match");
    if(roomDiagnostic!=hasSpecId(code,99))
        throw std::runtime_error("room diagnostic shader requires --room-nodes and unpaired box resolve");
    if(packed && roomQueue!=hasSpecId(code,98))
        throw std::runtime_error("room queue shader requires --room-nodes and GPU mean");
    if(packed && compact!=hasSpecId(code,92))
        throw std::runtime_error("packed shader must match --triangle-positions");
    if(packed!=hasSpecId(code,91))
        throw std::runtime_error("shader vertex layout does not match --packed-vertices");
    if(rayOnly && !hasSpecId(code,rayOnlySpecId))
        throw std::runtime_error("--ray-only requires a rebuilt direct shadow shader with SpecId 90");
    if(entry) entry->add(code.data(),code.size()*sizeof(uint32_t));
    VkShaderModuleCreateInfo info{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    info.codeSize = code.size() * sizeof(uint32_t);
    info.pCode = code.data();
    VkShaderModule shader = VK_NULL_HANDLE;
    vkCheck(vkCreateShaderModule(device, &info, nullptr, &shader), "vkCreateShaderModule");
    return shader;
}

struct alignas(16) GpuMaterial {
    float diffuse[4];
    float emission[4];
    float uvTransform[4];
    uint32_t kind;
    uint32_t textureOffset;
    uint32_t textureWidth;
    uint32_t textureHeight;
    float coeff[8];
    uint32_t finish, diffusionUm, reserved[2];
};
static_assert(sizeof(GpuMaterial) == 112);

// Pack the three coefficients of the bilinear luminance derivative in
// otherwise unused albedo alpha. A shared exponent preserves faint grain.
// Keep bits 27..30 in [1,14] so even a float copy stays finite and normal.
static void bakeGrain(const GpuMaterial& m,std::vector<std::array<float,4>>& texels) {
    const size_t w=m.textureWidth,h=m.textureHeight;
    auto* image=texels.data()+m.textureOffset;
    auto luma=[](const auto& p){return .2126f*p[0]+.7152f*p[1]+.0722f*p[2];};
    for(size_t y=0;y<h;++y) {
        auto* top=image+y*w;
        const auto* bottom=image+(y+1==h ? 0 : y+1)*w;
        float a=luma(top[0]), c=luma(bottom[0]);
        for(size_t x=0;x<w;++x) {
            const size_t next=x+1==w ? 0 : x+1;
            const float b=luma(top[next]), d=luma(bottom[next]);
            const float gx=b-a,gy=c-a,cross=(d-c)-gx;
            const float peak=std::max({std::abs(gx),std::abs(gy),std::abs(cross)});
            uint32_t bits=0;
            std::memcpy(&bits,&peak,sizeof(bits));
            const int power=std::clamp(int(bits>>23)-126,-10,3);
            const float scale=255.f*float(1<<(3-power))*.125f;
            auto encode=[scale](float value){
                if(!std::isfinite(value)) return 0u;
                const float v=std::clamp(value*scale,-255.f,255.f);
                return uint32_t(int(v+(v<0 ? -.5f : .5f)))&511u;
            };
            bits=encode(gx)|(encode(gy)<<9)|(encode(cross)<<18)|(uint32_t(power+11)<<27);
            std::memcpy(&top[x][3],&bits,sizeof(bits));
            a=b;
            c=d;
        }
    }
}
struct alignas(16) GpuTriangleInfo {
    uint32_t ids[4]; // scene primitive, material, unused, unused
    float normal[4];
    float a[4];
    float b[4];
    float c[4];
    uint32_t neighbors[4]; // triangles across edges opposite a, b, c
};
struct alignas(16) GpuTriangleInfoCompact {
    uint32_t ids[4];
    float normal[4];
    uint32_t neighbors[4];
};
static_assert(sizeof(GpuTriangleInfoCompact) == 48);
struct alignas(16) GpuLightInfo {
    float positionArea[4];
    float normal[4];
    float emission[4];
    uint32_t meta[4]; // scene primitive ID, first triangle, is triangle, profile offset + 1
    float axis[4];
};
// Device-local, immutable SSBOs only. Lifetime follows the last bound buffer.
struct StaticBlock {
    VkDevice device{};
    VkDeviceMemory memory{};
    ~StaticBlock(){ if(memory) vkFreeMemory(device,memory,nullptr); }
};
struct StaticUploads {
    struct Copy { Buffer source; VkBuffer target; VkDeviceSize size; };
    std::vector<Copy> pending;
    void promote(VkPhysicalDevice physical,VkDevice device,Buffer& src,VkDeviceSize bytes,
                 VkBufferUsageFlags usage,bool address=false) {
        auto target=makeBuffer(physical,device,bytes,usage|VK_BUFFER_USAGE_TRANSFER_DST_BIT,
                               VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,false,address);
        pending.push_back({std::move(src),target.buffer,bytes});
        src=std::move(target);
    }
    bool pack(VkPhysicalDevice physical,VkDevice device,Buffer* (&src)[3],const VkDeviceSize (&bytes)[3]) {
        Buffer targets[3];
        VkDeviceSize offsets[3]{}, total=0;
        uint32_t mask=~0u;
        for(int i=0;i<3;++i) {
            if(!bytes[i]) return false;
            auto& b=targets[i];
            b.device=device;
            VkBufferCreateInfo ci{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
            ci.size=bytes[i];
            ci.usage=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT|VK_BUFFER_USAGE_TRANSFER_DST_BIT;
            vkCheck(vkCreateBuffer(device,&ci,nullptr,&b.buffer),"scene buffer");
            VkBufferMemoryRequirementsInfo2 query{VK_STRUCTURE_TYPE_BUFFER_MEMORY_REQUIREMENTS_INFO_2};
            query.buffer=b.buffer;
            VkMemoryDedicatedRequirements dedicated{VK_STRUCTURE_TYPE_MEMORY_DEDICATED_REQUIREMENTS};
            VkMemoryRequirements2 out{VK_STRUCTURE_TYPE_MEMORY_REQUIREMENTS_2};
            out.pNext=&dedicated;
            vkGetBufferMemoryRequirements2(device,&query,&out);
            if(dedicated.requiresDedicatedAllocation) return false;
            auto r=out.memoryRequirements;
            mask&=r.memoryTypeBits;
            offsets[i]=(total+r.alignment-1)&~(r.alignment-1);
            total=offsets[i]+r.size;
        }
        VkPhysicalDeviceMemoryProperties props{};
        vkGetPhysicalDeviceMemoryProperties(physical,&props);
        VkMemoryAllocateInfo alloc{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
        alloc.allocationSize=total;
        uint32_t type=0;
        for(;type<props.memoryTypeCount;++type)
            if((mask&(1u<<type)) && (props.memoryTypes[type].propertyFlags&VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)) break;
        if(type==props.memoryTypeCount) return false;
        alloc.memoryTypeIndex=type;
        auto arena=std::make_shared<StaticBlock>();
        arena->device=device;
        if(vkAllocateMemory(device,&alloc,nullptr,&arena->memory)!=VK_SUCCESS) return false;
        for(int i=0;i<3;++i) {
            targets[i].block=arena;
            vkCheck(vkBindBufferMemory(device,targets[i].buffer,arena->memory,offsets[i]),"scene bind");
            pending.push_back({std::move(*src[i]),targets[i].buffer,bytes[i]});
            *src[i]=std::move(targets[i]);
        }
        std::cerr<<"scene_pool="<<total<<"\n";
        return true;
    }
    void record(VkCommandBuffer cmd) const {
        if(pending.empty()) return;
        for(const auto& c:pending) {
            VkBufferCopy region{0,0,c.size};
            vkCmdCopyBuffer(cmd,c.source.buffer,c.target,1,&region);
        }
        VkMemoryBarrier b{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
        b.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
        b.dstAccessMask=VK_ACCESS_MEMORY_READ_BIT;
        vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,
                             0,1,&b,0,nullptr,0,nullptr);
    }
};

#ifdef RT_LIVE_NRD
#include "vk_relax.hpp"
#endif
#include "vk_executable_stats.inc"
struct SamplingOptions {
    bool pendingMis=false;
    bool triangleQueries=false;
    std::vector<std::string> misShaders;
    wave_studio::LocalStudy localStudy;
    bool preFiber=false,treeLinks=false,byDepth=false;
    bool studioBudget=false;
    bool studioClusters=false;
    unsigned studioSM=0;
    bool studioBallot=false,studioWave=false,studioPartition=false,studioSync=false,studioWide=false;
    bool executableStats=false,probeDeepBeauty=false;
    bool packedVertices=false, filmPair=false, coldTextures=false;
    VkDeviceSize vertexStride() const { return packedVertices ? sizeof(RayVertex) : sizeof(Vertex); }
    bool minimizeOverlap=false,liveTune=false;
    uint32_t spatialLeaf=0;
    bool globalRoom=false, wideRoom=false, tiles=false, workerSweep=false;
    uint32_t ticketPhase=0;
    uint32_t tileWorkers=1024;
    bool roomBound=false, roomOpaque=false, roomLean=false, roomCompact=false;
    bool rayOnly=false, roomPanels=false, roomOpenings=false, fixedPrimary=false;
    const char* nodeFile=nullptr;
    const char* resolve=nullptr;
    bool cudaFilter=false, quickFilter=false;
    unsigned timingBatches=1;
    room_parallax::Path offsets{-.032f,.032f};
    bool filmShift=false, stereo=false, beam=false, connections=false;
    float filmStep[2]={};
    bool timingStream=false;
    const char* timingReference=nullptr;
    bool realtimeNrd=false,flatNrd=false;
    const nri::DeviceCreationVKDesc* wrapper=nullptr;
    bool studioService=false,localScene=false,interactive=false,history=false,nrdInput=false;
    bool specializeScene=true,materialWave=false,materialSer=false,pathWave=false,forceBins=false;
    std::vector<float> studio;
    uint32_t pathOptions=0;
    uint32_t pathPlanes() const { return (pathOptions&32u ? 2 : 0)+(pathOptions&16u ? 3 : 0)+(pathOptions&4u ? 7 : 8); }
    pso::Options pipelineStore;
    bool average = false, overlap = false, gpuMean = false;
    float adaptiveError = 0;
    bool varianceGuard = false, compactActive = false;
    bool lodSession=false;
    unsigned rayLod=0, detailLod=0;
    bool footprintGI=false, earlyGI=false;
    uint32_t cacheFlags = 0;
    bool resample = false, adaptiveDenoise = false, splitDenoise = false, feedbackDenoise = false, iterativeDenoise = false, detailDenoise = false, pairedRR = false, shadowCV = false, sharedShadow = false, screenReuse = false, bandShadow = false, previousCamera = false;
    Vec oldEye{}, oldTarget{};
    std::vector<std::pair<Vec, Vec>> giViews;
    const char *giLoad=nullptr,*giSave=nullptr,*giScene=nullptr;
    bool pipeline = false, transfer = false, ambiguousEdges = false;
    uint32_t frames = 1, families[2]{};
    VkQueue copyQueue = VK_NULL_HANDLE;
    uint32_t bounces = 0;
    uint32_t samples = 0;
    uint32_t areaSamples = 0, areaFloor = 0;
    uint32_t ssaa = 1;
    bool sequenceFrames = false;
    uint32_t instanceTriangles = 0, poseTriangles = 0;
    bool mipmaps = false;
    bool adaptive = false;
    const char* events = nullptr;
    const char* guides = nullptr;
    bool surfaceGuides=false;
    bool mis = false;
    bool envImportance = false;
};
struct DirectPush {
    float eyeScale[4];
    float forwardAspect[4];
    float right[4];
    float up[4];
    uint32_t meta[4]; // light count, indirect bounces, indirect samples, flags
    uint32_t environment[4]; // texel offset, width, height, area samples
};
static_assert(sizeof(DirectPush) == 96);

#ifdef RT_ROOM_OIDN
#include "room_oidn.inc"
#endif
class RayQueryPass {
#include "vk_virtual_texture.inl"
public:
    RayQueryPass(VkPhysicalDevice physical, VkDevice device, const Scene& scene,
                 const std::vector<Vertex>& vertices, const Buffer& vertexBuffer,
                 const GpuObjects& gbuffer, const char* shaderPath, uint32_t timestampValidBits,
                 uint32_t benchmarkPairs, bool offsetOriginSegment, bool emitVisibility,
                 bool positionFetch, bool compactTrianglePositions, const char* mixDir, SamplingOptions sampling)
        : physical_(physical), device_(device), scene_(scene), width_(uint32_t(scene.width)),
          height_(uint32_t(scene.height)), pixelCount_(size_t(width_) * height_) {
        getBufferAddress_ = load<PFN_vkGetBufferDeviceAddress>("vkGetBufferDeviceAddress");
        getBuildSizes_ = load<PFN_vkGetAccelerationStructureBuildSizesKHR>("vkGetAccelerationStructureBuildSizesKHR");
        createAS_ = load<PFN_vkCreateAccelerationStructureKHR>("vkCreateAccelerationStructureKHR");
        getASAddress_ = load<PFN_vkGetAccelerationStructureDeviceAddressKHR>("vkGetAccelerationStructureDeviceAddressKHR");
        cmdBuildAS_ = load<PFN_vkCmdBuildAccelerationStructuresKHR>("vkCmdBuildAccelerationStructuresKHR");
        destroyAS_ = load<PFN_vkDestroyAccelerationStructureKHR>("vkDestroyAccelerationStructureKHR");
        timestampValidBits_ = timestampValidBits;
        offsetOriginSegment_ = offsetOriginSegment;
        emitVisibility_ = emitVisibility;
        mixDir_ = mixDir;
        transportCount_ = sampling.surfaceGuides ? 2u : transport::layerCount(scene.lights.size());
        if (transportCount_ && (mixDir_ || emitVisibility_))
            throw std::runtime_error("transport layers require --no-visibility without Light Mix");
        sampling_ = sampling;
        if(sampling_.pathOptions&2048u) {
            sampling_.preFiber=std::getenv("RT_STUDIO_FIBER")!=nullptr;
            sampling_.treeLinks=std::getenv("RT_STUDIO_LINKS")!=nullptr;
            sampling_.byDepth=sampling_.bounces>0 && std::getenv("RT_STUDIO_BOUNCE");
            std::cerr<<"studio_variants="<<sampling_.preFiber<<","<<sampling_.treeLinks<<","<<sampling_.byDepth<<"\n";
        }
        sampling_.localStudy.configure(sampling_.pathWave && (sampling_.pathOptions&2048u) &&
            !(sampling_.pathOptions&2u) && (std::string(wave_studio::suffix(sampling_.pathOptions))==".wave" ||
            std::string(wave_studio::suffix(sampling_.pathOptions))==".wave.qualityglass"),true);
        sequence_=wave_studio::Sequence(sampling_.pathOptions);
        const bool qualityHair=std::string(wave_studio::suffix(sampling_.pathOptions))==".wave.qualityglass";
        sampling_.localStudy.hairProfile(qualityHair,16,sequence_.planes,false);
        if(qualityHair && sampling_.localStudy.route==3) sampling_.localStudy.rows=16;
        if(std::strcmp(wave_studio::suffix(sampling_.pathOptions),".wave")!=0)
            sampling_.studioWave=sampling_.studioPartition=false;
        sampling_.studioBallot &= sampling_.studioWave && !sampling_.studioSM && !sampling_.studioClusters;
        if(sampling_.studioWave) sequence_.tag|=16384u;
        if(sampling_.pathOptions&512u)
            std::cerr<<"studio_wave="<<sampling_.studioWave<<" partition="<<sampling_.studioPartition<<" sync2="<<sampling_.studioSync<<"\n";
        positionFetch_ = positionFetch;
        positionFetchActive_ = positionFetch;
        compactTrianglePositions_ = compactTrianglePositions;
        VkPhysicalDeviceProperties properties{};
        vkGetPhysicalDeviceProperties(physical_, &properties);
        timestampPeriodNs_ = properties.limits.timestampPeriod;
        if (timestampValidBits_) {
            VkQueryPoolCreateInfo queryInfo{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
            queryInfo.queryType = VK_QUERY_TYPE_TIMESTAMP;
            timestampQueryCount_ = sampling_.timingStream ? 6+(sampling_.timingBatches-1)*(sampling_.stereo ? sampling_.frames : 1u) :
                2 + (benchmarkPairs ? 4 * benchmarkPairs : 3);
            if(sampling_.studioService) timestampQueryCount_=6;
            queryInfo.queryCount = timestampQueryCount_;
            vkCheck(vkCreateQueryPool(device_, &queryInfo, nullptr, &timestampPool_), "vkCreateQueryPool(timestamps)");
            if((!sampling_.studio.empty() || (sampling_.pathWave && std::getenv("RT_GRID_WAVE"))) && sampling_.samples<=4096 && (sequence_.count>1 || std::getenv("RT_STUDIO_STAGES"))) {
                timingFrames_=sequence_.count>1 && !(std::getenv("RT_STUDIO_STAGES") && std::getenv("RT_WFL_LAST"));
                stageCount_=timingFrames_ ? sequence_.count : (sampling_.localStudy.route==53?5:3)*(1+sampling_.bounces)*sampling_.samples;
                queryInfo.queryCount=stageCount_+1;
                vkCheck(vkCreateQueryPool(device_,&queryInfo,nullptr,&studioPool_),"studio timestamps");
            }
        }
        init(scene, vertices, vertexBuffer, gbuffer, shaderPath);
    }
    RayQueryPass(const RayQueryPass&) = delete;
    RayQueryPass& operator=(const RayQueryPass&) = delete;
    ~RayQueryPass() {
#ifdef _WIN32
        if(cudaFilm_) CloseHandle(cudaFilm_);
        for(auto h:cudaSync_) if(h) CloseHandle(h);
        for(auto s:filmReady_) if(s) vkDestroySemaphore(device_,s,nullptr);
#endif
        if(resolvePipeline_) vkDestroyPipeline(device_,resolvePipeline_,nullptr);
        if(serPipeline_) vkDestroyPipeline(device_,serPipeline_,nullptr);
        if(serShader_) vkDestroyShaderModule(device_,serShader_,nullptr);
        if(ticketStage_) vkDestroyPipeline(device_,ticketStage_,nullptr);
        for(auto p:pathStages_) if(p) vkDestroyPipeline(device_,p,nullptr);
        for(auto state:misPipelines_) vkDestroyPipeline(device_,state,nullptr);
        if (referencePipeline_) vkDestroyPipeline(device_, referencePipeline_, nullptr);
        if(primaryBuild_) vkDestroyPipeline(device_,primaryBuild_,nullptr);
        if (pipeline_) vkDestroyPipeline(device_, pipeline_, nullptr);
        if(compactPool_) vkDestroyQueryPool(device_,compactPool_,nullptr);
        if(studioPool_) vkDestroyQueryPool(device_,studioPool_,nullptr);
        if (timestampPool_) vkDestroyQueryPool(device_, timestampPool_, nullptr);
        if (pipelineLayout_) vkDestroyPipelineLayout(device_, pipelineLayout_, nullptr);
        if (descriptorPool_) vkDestroyDescriptorPool(device_, descriptorPool_, nullptr);
        if (descriptorLayout_) vkDestroyDescriptorSetLayout(device_, descriptorLayout_, nullptr);
        if (shader_) vkDestroyShaderModule(device_, shader_, nullptr);
        if (tlas_ && destroyAS_) destroyAS_(device_, tlas_, nullptr);
        for (auto& mesh : meshes_) if (mesh.handle) destroyAS_(device_, mesh.handle, nullptr);
    }

    size_t updateStudio(VkCommandBuffer command,const StudioEdit& edit,const Scene& scene) {
        delta_.update(edit,scene,sampling_.studio,[&](unsigned id,const auto& rgb) {
            vkCmdUpdateBuffer(command,materialBuffer_.buffer,
                id*sizeof(GpuMaterial)+offsetof(GpuMaterial,diffuse),12,rgb.data());
        });
        return delta_.bytes;
    }
    void resetFrame(VkCommandBuffer command) {
        if(timestampPool_) vkCmdResetQueryPool(command,timestampPool_,2,sampling_.studioService ? 4 : 3);
        uploads_.pending.clear();
    }
    template<class Flush>
    void recordBuild(VkCommandBuffer command, Flush flush) {
        uploads_.record(command);
        if (timestampPool_) {
            vkCmdResetQueryPool(command, timestampPool_, 0, timestampQueryCount_);
            vkCmdWriteTimestamp(command, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, timestampPool_, 0);
        }
        VkMemoryBarrier buildBarrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
        buildBarrier.srcAccessMask = VK_ACCESS_ACCELERATION_STRUCTURE_WRITE_BIT_KHR;
        buildBarrier.dstAccessMask = VK_ACCESS_ACCELERATION_STRUCTURE_READ_BIT_KHR |
                                     VK_ACCESS_ACCELERATION_STRUCTURE_WRITE_BIT_KHR;
        for (auto& mesh : meshes_) {
            mesh.build.scratchData.deviceAddress = alignAddress(bufferAddress(reuseWaveScratch_ ? visibility_.buffer : scratch_.buffer), scratchAlignment_);
            const VkAccelerationStructureBuildRangeInfoKHR* range = &mesh.range;
#ifdef VK_NV_cluster_acceleration_structure
            if(sampling_.studioClusters && &mesh==&meshes_.front())
                recordClusters(command,mesh.build.scratchData.deviceAddress);
            else
#endif
            if(&mesh!=&meshes_.front() || !restoreStudio(command,mesh.handle)) cmdBuildAS_(command, 1, &mesh.build, &range);
            // The next BLAS or TLAS reuses this scratch allocation.
            vkCmdPipelineBarrier(command, VK_PIPELINE_STAGE_ACCELERATION_STRUCTURE_BUILD_BIT_KHR,
                                 VK_PIPELINE_STAGE_ACCELERATION_STRUCTURE_BUILD_BIT_KHR, 0,
                                 1, &buildBarrier, 0, nullptr, 0, nullptr);
        }
        if(!sampling_.studioClusters) saveStudio(command,flush);
        if(sampling_.roomCompact) {
            auto writeSize=load<PFN_vkCmdWriteAccelerationStructuresPropertiesKHR>("vkCmdWriteAccelerationStructuresPropertiesKHR");
            auto copy=load<PFN_vkCmdCopyAccelerationStructureKHR>("vkCmdCopyAccelerationStructureKHR");
            VkQueryPoolCreateInfo info{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
            info.queryType=VK_QUERY_TYPE_ACCELERATION_STRUCTURE_COMPACTED_SIZE_KHR;
            info.queryCount=1;
            vkCheck(vkCreateQueryPool(device_,&info,nullptr,&compactPool_),"compact query");
            vkCmdResetQueryPool(command,compactPool_,0,1);
            auto& mesh=meshes_.front();
            writeSize(command,1,&mesh.handle,info.queryType,compactPool_,0);
            flush();
            VkDeviceSize bytes=0;
            vkCheck(vkGetQueryPoolResults(device_,compactPool_,0,1,sizeof(bytes),&bytes,sizeof(bytes),
                                          VK_QUERY_RESULT_64_BIT|VK_QUERY_RESULT_WAIT_BIT),"compact size");
            if(!bytes || bytes>compactSourceBytes_) throw std::runtime_error("invalid compact size");
            bool fits=true;
            if(sampling_.studioBudget) {
                VkPhysicalDeviceMemoryBudgetPropertiesEXT budget{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MEMORY_BUDGET_PROPERTIES_EXT};
                VkPhysicalDeviceMemoryProperties2 mem{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MEMORY_PROPERTIES_2};
                mem.pNext=&budget;
                vkGetPhysicalDeviceMemoryProperties2(physical_,&mem);
                for(uint32_t j=0;j<mem.memoryProperties.memoryHeapCount;++j)
                    if((mem.memoryProperties.memoryHeaps[j].flags&VK_MEMORY_HEAP_DEVICE_LOCAL_BIT) &&
                       budget.heapUsage[j]+bytes+(32ull<<20)>budget.heapBudget[j]) fits=false;
            }
            if(fits) {
                std::cerr<<"blas_pack="<<compactSourceBytes_<<"/"<<bytes<<"\n";
                auto storage=makeBuffer(physical_,device_,bytes,VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_STORAGE_BIT_KHR,
                                        VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,false,true);
                VkAccelerationStructureCreateInfoKHR ci{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_CREATE_INFO_KHR};
                ci.buffer=storage.buffer;
                ci.size=bytes;
                ci.type=VK_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL_KHR;
                VkCopyAccelerationStructureInfoKHR op{VK_STRUCTURE_TYPE_COPY_ACCELERATION_STRUCTURE_INFO_KHR};
                op.src=mesh.handle;
                op.mode=VK_COPY_ACCELERATION_STRUCTURE_MODE_COMPACT_KHR;
                vkCheck(createAS_(device_,&ci,nullptr,&op.dst),"compact destination");
                copy(command,&op);
                vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_ACCELERATION_STRUCTURE_BUILD_BIT_KHR,
                    VK_PIPELINE_STAGE_ACCELERATION_STRUCTURE_BUILD_BIT_KHR,0,1,&buildBarrier,0,nullptr,0,nullptr);
                try { flush(); } catch(...) { destroyAS_(device_,op.dst,nullptr); throw; }
                destroyAS_(device_,mesh.handle,nullptr);
                mesh.handle=op.dst;
                mesh.storage=std::move(storage);
                mesh.build.dstAccelerationStructure=mesh.handle;
                asStorageBytes_=asStorageBytes_-compactSourceBytes_+bytes;
                VkAccelerationStructureDeviceAddressInfoKHR address{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_DEVICE_ADDRESS_INFO_KHR};
                address.accelerationStructure=mesh.handle;
                static_cast<VkAccelerationStructureInstanceKHR*>(instanceBuffer_.mapped)->accelerationStructureReference=
                    getASAddress_(device_,&address);
            }
        }
        tlasBuild_.scratchData.deviceAddress = alignAddress(bufferAddress(reuseWaveScratch_ ? visibility_.buffer : scratch_.buffer), scratchAlignment_);
        const VkAccelerationStructureBuildRangeInfoKHR* tlasRange = &tlasRange_;
        cmdBuildAS_(command, 1, &tlasBuild_, &tlasRange);
        VkMemoryBarrier tlasBarrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
        tlasBarrier.srcAccessMask = VK_ACCESS_ACCELERATION_STRUCTURE_WRITE_BIT_KHR;
        tlasBarrier.dstAccessMask = VK_ACCESS_ACCELERATION_STRUCTURE_READ_BIT_KHR;
        VkPipelineStageFlags consumers=traceStages();
        if(reuseWaveScratch_) {
            // Scratch is dead. Queue headers, shader writes and indirect reads follow.
            tlasBarrier.srcAccessMask|=VK_ACCESS_ACCELERATION_STRUCTURE_READ_BIT_KHR;
            tlasBarrier.dstAccessMask|=VK_ACCESS_TRANSFER_WRITE_BIT|VK_ACCESS_SHADER_WRITE_BIT|
                VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_INDIRECT_COMMAND_READ_BIT;
            consumers|=VK_PIPELINE_STAGE_TRANSFER_BIT|VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT|VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT;
        }
        vkCmdPipelineBarrier(command, VK_PIPELINE_STAGE_ACCELERATION_STRUCTURE_BUILD_BIT_KHR,
                             consumers, 0,
                             1, &tlasBarrier, 0, nullptr, 0, nullptr);
        if (timestampPool_)
            vkCmdWriteTimestamp(command, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, timestampPool_, 1);
        if(std::getenv("RT_STAGE_RELEASE") && sampling_.pathWave && !sampling_.transfer && !sampling_.interactive) {
            flush();
            std::cerr<<"stage_release="<<uploads_.pending.size()<<"\n";
            uploads_.pending.clear();
            scratch_=Buffer{};
        }
    }

    void startWorkloadTimestamp(VkCommandBuffer command, uint32_t queryIndex) const {
        if (timestampPool_)
            vkCmdWriteTimestamp(command, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, timestampPool_, queryIndex);
    }

    uint32_t pathFlags() const {
        return sampling_.bounces | (sampling_.detailLod<<13u) | (sampling_.rayLod<<15u) | (sampling_.footprintGI ? 0x00040000u : 0u) | (sampling_.earlyGI ? 0x00020000u : 0u) | sampling_.cacheFlags | (sampling_.screenReuse ? 0x02000000u : 0u) | (sampling_.previousCamera ? 0x08000000u : 0u) | (sampling_.bandShadow ? 0x10000000u : 0u) | (sampling_.sharedShadow ? 0x20000000u : 0u) | (sampling_.shadowCV ? 0x40000000u : 0u) | (sampling_.pairedRR ? 0x80000000u : 0u);
    }
    uint32_t shadingFlags(bool fullPrimaryRay) const {
        return (fullPrimaryRay ? 1u : 0u) | (offsetOriginSegment_ ? 2u : 0u)
                     | (emitVisibility_ ? 4u : 0u) | (positionFetchActive_ ? 8u : 0u) | (mixDir_ ? 16u : 0u)
                     | (sampling_.bounces ? 32u : 0u) | (sampling_.mis ? 64u : 0u)
                     | (sampling_.envImportance ? 128u : 0u) | (sampling_.adaptive ? 256u : 0u)
                     | (sampling_.events ? 512u : 0u) | (sampling_.mipmaps ? 1024u : 0u)
                     | (sampling_.areaFloor << 11u) | ((sampling_.surfaceGuides ? 8u : transport::selection()) << 24u);
    }
    void recordDispatch(VkCommandBuffer command, const Scene& scene, bool fullPrimaryRay,
                        bool copyOutputs, uint32_t timestampEndIndex = UINT32_MAX, uint32_t workerOverride=0, std::function<VkCommandBuffer()> yieldBatch={},wave_studio::Flow* flow=nullptr,unsigned sliceFrames=0,
                        bool reuseRaster=false) {
        fullPrimaryRay_ = fullPrimaryRay;
        const uint32_t inputImages[6] = {0, 1, 3, 4, 5, 6};
        if (!fullPrimaryRay && !reuseRaster) {
            VkImageMemoryBarrier inputBarriers[std::size(inputImages)]{};
            for (size_t i = 0; i < std::size(inputImages); ++i) {
            inputBarriers[i].sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
            inputBarriers[i].srcAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
            inputBarriers[i].dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
            inputBarriers[i].oldLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
            inputBarriers[i].newLayout = VK_IMAGE_LAYOUT_GENERAL;
            inputBarriers[i].srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
            inputBarriers[i].dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
            inputBarriers[i].image = gbufferImages_[inputImages[i]];
            inputBarriers[i].subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
            }
            vkCmdPipelineBarrier(command, VK_PIPELINE_STAGE_TRANSFER_BIT, traceStages(),
                             0, 0, nullptr, 0, nullptr, uint32_t(std::size(inputImages)), inputBarriers);
        }
        VkImageMemoryBarrier outputBegin{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
        outputBegin.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        outputBegin.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        outputBegin.image = frames_[active_].image.image;
        outputBegin.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        VkPipelineStageFlags outputSrcStage = VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT;
        if (!frames_[active_].initialized) {
            outputBegin.dstAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
            outputBegin.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED;
            outputBegin.newLayout = VK_IMAGE_LAYOUT_GENERAL;
        } else if (frames_[active_].transferSrc) {
            outputBegin.srcAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
            outputBegin.dstAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
            outputBegin.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
            outputBegin.newLayout = VK_IMAGE_LAYOUT_GENERAL;
            outputSrcStage = VK_PIPELINE_STAGE_TRANSFER_BIT;
        } else {
            outputBegin.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
            outputBegin.dstAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
            outputBegin.oldLayout = VK_IMAGE_LAYOUT_GENERAL;
            outputBegin.newLayout = VK_IMAGE_LAYOUT_GENERAL;
            outputSrcStage = traceStages();
        }
        if (sampling_.gpuMean && frames_[active_].initialized)
            outputBegin.dstAccessMask |= VK_ACCESS_SHADER_READ_BIT;
        vkCmdPipelineBarrier(command, outputSrcStage, traceStages(),
                             0, 0, nullptr, 0, nullptr, 1, &outputBegin);
        frames_[active_].initialized = true;
        frames_[active_].transferSrc = false;

        CameraFrame camera = makeCameraFrame(scene);
        if(camera.aperture>0) {
            // One stratified pupil position per accumulated frame. Keep every
            // pixel's focus-plane intersection fixed using an off-axis frustum.
            double u=(sampleFrame_+.5)/sampling_.frames;
            double v=std::fmod((sampleFrame_+.5)*.6180339887498949,1.);
            Vec lens=cameraRay(camera,camera.width*.5,camera.height*.5,u,v).o;
            camera.forward=camera.forward+(camera.eye-lens)*(1./camera.focalDistance);
            camera.eye=lens;
        }
        if(sampling_.filmPair) {
            // Two diagonal quarter-pixel offsets. Shift the focus plane
            // independently of the lens so the frustum remains off-axis.
            const double delta=(sampleFrame_==0 ? -.5 : .5)*camera.scale/camera.width;
            camera.forward=camera.forward+(camera.right-camera.up)*delta;
        }
        DirectPush push{};
        // Keep the push ABI. Frame zero retains the original random sequence.
        const float offset=sampling_.stereo ? sampling_.offsets[
            (filmFrames_[referenceActive_]++ % sampling_.frames)%sampling_.offsets.size()] : 0.f;
        const bool caching=sampling_.fixedPrimary && !referenceActive_;
        const auto pose=caching ? poses_.visit(offset) : room_parallax::Lookup{0,false};
        const bool buildPrimary=pose.fill;
        if(sampling_.fixedPrimary && !referenceActive_) {
            if(!fullPrimaryRay || camera.aperture>0)
                throw std::runtime_error("fixed primary requires pinhole full rays");
            if(primaryBarrier_ || (sampling_.stereo && buildPrimary)) {
                VkMemoryBarrier read{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
                read.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
                read.dstAccessMask=VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT;
                vkCmdPipelineBarrier(command,traceStages(),traceStages(),0,1,&read,0,nullptr,0,nullptr);
            }
            primaryBarrier_=buildPrimary;
        }
        push.right[3] = float(sampleFrame_);
        if(sampling_.history) push.up[3]=sampling_.realtimeNrd ? (sampling_.flatNrd?-4.f:-5.f) : sampling_.nrdInput ? -3.f : -2.f;
        if (sampling_.gpuMean) push.up[3] = sampling_.adaptiveError > 0 ? sampling_.adaptiveError : -1.f;
        push.environment[0] = environment_.textureOffset;
        push.environment[1] = environment_.textureWidth;
        push.environment[2] = environment_.textureHeight;
        push.environment[3] = sampling_.areaSamples;
        push.eyeScale[0] = float(camera.eye.x); push.eyeScale[1] = float(camera.eye.y);
        push.eyeScale[2] = float(camera.eye.z); push.eyeScale[3] = float(camera.scale);
        push.forwardAspect[0] = float(camera.forward.x); push.forwardAspect[1] = float(camera.forward.y);
        push.forwardAspect[2] = float(camera.forward.z); push.forwardAspect[3] = float(camera.height) / camera.width;
        push.right[0] = float(camera.right.x); push.right[1] = float(camera.right.y); push.right[2] = float(camera.right.z);
        push.up[0] = float(camera.up.x); push.up[1] = float(camera.up.y); push.up[2] = float(camera.up.z);
        push.meta[0] = uint32_t(lights_.size()); push.meta[1] = pathFlags() | (lodRequest_.preview ? 4096u : 0u); push.meta[2] = sampling_.samples | (lodRequest_.metric==7 ? (lodRequest_.compact ? 0xc0000000u : 0x80000000u) : 0u);
        push.meta[3] = shadingFlags(fullPrimaryRay);
        if(sampling_.stereo) {
            for(int i=0;i<3;++i) push.eyeScale[i]+=offset*push.right[i];
            if(sampling_.fixedPrimary && !referenceActive_) push.up[3]=float(pose.slot);
        }
        if(sampling_.filmShift) {
            // Independent counters keep both orders of the paired run aligned.
            unsigned frame=filmFrames_[referenceActive_]++ % sampling_.frames;
            push.up[3]=sampling_.filmStep[0]*frame;
            float dy=sampling_.filmStep[1]*frame;
            // Sample count is specialized (SpecId 82), freeing meta.z.
            std::memcpy(&push.meta[2],&dy,sizeof(dy));
        }

        // SpecId 98 uses binding 8 first for GI, then for the resolved RGB.
        // Acquire it before the first dispatch after a CUDA-filtered batch.
        if (roomQueue_ && released_) {
            VkBufferMemoryBarrier acquire{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
            acquire.buffer=visibility_.buffer;
            acquire.size=VK_WHOLE_SIZE;
            acquire.srcQueueFamilyIndex=VK_QUEUE_FAMILY_EXTERNAL;
            acquire.dstQueueFamilyIndex=sampling_.families[0];
            acquire.dstAccessMask=VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT;
            vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,traceStages(),
                                 0,0,nullptr,1,&acquire,0,nullptr);
            released_=false;
        }
        // The live set can shrink only at the same checkpoints as the shader.
        const bool roomIndirect=roomQueue_ && sampleFrame_>=32;
        const bool select = (sampling_.varianceGuard && sampleFrame_>=5) ||
                            (roomIndirect && sampleFrame_%8==0);
        const bool indirect = roomIndirect || (select && sampling_.compactActive);
        const VkDeviceSize queueOffset = VkDeviceSize(pixelCount_)*16;
        // Bits 21:20 encode split (10), suppression (01), smooth (11).
        if (sampling_.resample && !sampling_.splitDenoise) push.meta[3] |= 1u<<20;
        if (sampling_.adaptiveDenoise) push.meta[3] |= 1u<<21;
        if (sampling_.varianceGuard) push.meta[3] |= 1u<<17;
        if (indirect) push.meta[3] |= 1u<<18;
        if (select && indirect) {
            // The previous indirect draw and its shader must finish reading the header.
            VkMemoryBarrier reuse{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            reuse.srcAccessMask = VK_ACCESS_INDIRECT_COMMAND_READ_BIT | VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT;
            reuse.dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
            vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT | traceStages(),
                                 VK_PIPELINE_STAGE_TRANSFER_BIT,0,1,&reuse,0,nullptr,0,nullptr);
            uint32_t header[4]{0,128,0,1};
            vkCmdUpdateBuffer(command,visibility_.buffer,queueOffset,sizeof(header),header);
            reuse.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
            reuse.dstAccessMask = VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT | VK_ACCESS_INDIRECT_COMMAND_READ_BIT;
            vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_TRANSFER_BIT,
                traceStages() | VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT,0,1,&reuse,0,nullptr,0,nullptr);
        }
        if (visibilityInitialized_) {
            VkBufferMemoryBarrier visibilityWaw{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
            visibilityWaw.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
            visibilityWaw.dstAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
            if (roomQueue_ || roomDiagnostic_ || sampling_.history || sampling_.adaptiveError) visibilityWaw.dstAccessMask |= VK_ACCESS_SHADER_READ_BIT;
            visibilityWaw.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
            visibilityWaw.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
            visibilityWaw.buffer = visibility_.buffer;
            visibilityWaw.offset = 0;
            visibilityWaw.size = VK_WHOLE_SIZE;
            vkCmdPipelineBarrier(command, traceStages(),
                                 traceStages(), 0,
                                 0, nullptr, 1, &visibilityWaw, 0, nullptr);
        }
        vkCmdBindPipeline(command, VK_PIPELINE_BIND_POINT_COMPUTE, buildPrimary ? primaryBuild_ : pipeline_);
        vkCmdBindDescriptorSets(command, VK_PIPELINE_BIND_POINT_COMPUTE, pipelineLayout_, 0, 1,
                                &frames_[active_].descriptors, 0, nullptr);
        if (sampling_.previousCamera && sampleFrame_==0) for(size_t j=0;j<sampling_.giViews.size();++j) {
            auto prior=push;
            if(sampling_.cacheFlags==0x00300000u) {
                if(!j) prior.meta[1]&=~0x08000000u;
                if((sampling_.giViews.size()-1-j)&1u) prior.meta[1]|=0x00080000u;
            }
            const auto& view=sampling_.giViews[j];
            Vec dir=view.second-view.first;
            if(!(length(cross(dir,scene.up))>1e-8) || !std::isfinite(length(dir)) || scene.aperture!=0)
                throw std::runtime_error("Invalid previous pinhole pose");
            Vec f=unit(dir), r=unit(cross(f,scene.up)), u=cross(r,f);
            for(int k=0;k<3;++k) {
                prior.eyeScale[k]=float(view.first[k]);
                prior.forwardAspect[k]=float(f[k]); prior.right[k]=float(r[k]); prior.up[k]=float(u[k]);
            }
            prior.meta[1]|=0x04000000u;
            prior.meta[3]|=1u; // Trace the prior view without using current raster positions.
            vkCmdPushConstants(command,pipelineLayout_,traceShaders(),0,sizeof(prior),&prior);
            vkCmdDispatch(command,(width_+7)/8,(height_+7)/8,1);
            VkMemoryBarrier ready{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            ready.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT|VK_ACCESS_SHADER_READ_BIT;
            ready.dstAccessMask=VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT;
            vkCmdPipelineBarrier(command,traceStages(),traceStages(),0,1,&ready,0,nullptr,0,nullptr);
        }
        if(sampling_.giSave && sampleFrame_==0) push.meta[1]|=0x80000u;
        if (select) {
            auto selection = push;
            selection.meta[3] |= 1u<<19;
            // Reuse the resolve bit during selection and publish bit during resolve.
            if (sampling_.feedbackDenoise) selection.meta[3] |= 1u<<22;
            if (sampling_.iterativeDenoise) selection.meta[3] |= 1u<<23;
            // Selection and resolve never update guarded moments.
            if (sampling_.detailDenoise) selection.meta[3] &= ~(1u<<17);
            vkCmdPushConstants(command,pipelineLayout_,traceShaders(),0,sizeof(selection),&selection);
            vkCmdDispatch(command,(width_+7)/8,(height_+7)/8,1);
            VkMemoryBarrier ready{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            ready.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT | VK_ACCESS_SHADER_READ_BIT;
            ready.dstAccessMask = VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT | VK_ACCESS_INDIRECT_COMMAND_READ_BIT;
            vkCmdPipelineBarrier(command,traceStages(),
                traceStages() | VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT,0,1,&ready,0,nullptr,0,nullptr);
        }
        vkCmdPushConstants(command, pipelineLayout_, traceShaders(), 0, sizeof(push), &push);
        if((sampling_.tiles || sampling_.globalRoom) && (!referenceActive_ || sampling_.ticketPhase)) {
            VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            auto sync=[&](VkPipelineStageFlags from,VkAccessFlags src,VkPipelineStageFlags to,VkAccessFlags dst) {
                barrier.srcAccessMask=src; barrier.dstAccessMask=dst;
                vkCmdPipelineBarrier(command,from,to,0,1,&barrier,0,nullptr,0,nullptr);
            };
            constexpr auto cs=VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT;
            constexpr auto rw=VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT;
            sync(cs|VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT,rw|VK_ACCESS_INDIRECT_COMMAND_READ_BIT,
                VK_PIPELINE_STAGE_TRANSFER_BIT|cs,VK_ACCESS_TRANSFER_WRITE_BIT|rw);
            const uint32_t init[]={0,sampling_.tiles ? 1u : 256u,sampling_.tiles ? 1u : 0u,1,0,0,0,0};
            vkCmdUpdateBuffer(command,visibility_.buffer,0,sampling_.tiles ? 32 : 16,init);
            sync(VK_PIPELINE_STAGE_TRANSFER_BIT,VK_ACCESS_TRANSFER_WRITE_BIT,cs|VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT,
                rw|VK_ACCESS_INDIRECT_COMMAND_READ_BIT);
            if(sampling_.ticketPhase && !referenceActive_) {
                vkCmdBindPipeline(command,VK_PIPELINE_BIND_POINT_COMPUTE,ticketStage_);
                vkCmdDispatch(command,workerOverride ? workerOverride : sampling_.tileWorkers,1,1);
            } else {
                if(sampling_.tiles) vkCmdDispatch(command,(((width_+31)/32)*((height_+31)/32)+63)/64,1,1);
                else vkCmdDispatch(command,(width_+7)/8,(height_+7)/8,1);
                sync(cs,rw,cs|VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT,rw|VK_ACCESS_INDIRECT_COMMAND_READ_BIT);
                vkCmdBindPipeline(command,VK_PIPELINE_BIND_POINT_COMPUTE,pathStages_[0]);
                vkCmdDispatchIndirect(command,visibility_.buffer,sampling_.tiles ? 0 : 4);
                if(sampling_.tiles) {
                    vkCmdBindPipeline(command,VK_PIPELINE_BIND_POINT_COMPUTE,pathStages_[1]);
                    // Ticket comparisons keep the original persistent baseline fixed.
                    const uint32_t workers = sampling_.ticketPhase && referenceActive_ ? 1024u : sampling_.tileWorkers;
                    vkCmdDispatch(command,workerOverride ? workerOverride : workers,1,1);
                }
            }
            sync(cs,rw,cs,rw);
        } else if(sampling_.pathWave) {
            VkMemoryBarrier stage{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            stage.srcAccessMask=stage.dstAccessMask=VK_ACCESS_SHADER_WRITE_BIT|VK_ACCESS_SHADER_READ_BIT;
            push.up[3]=float(sampling_.pathOptions|uint32_t(sampling_.forceBins));
            const bool global=(sampling_.pathOptions&2u)!=0u;
            const bool captureSM=sampling_.studioSM && !studioReady_;
            if(sampling_.studioSM) {
                vkCmdFillBuffer(command,visibility_.buffer,smOffset_,smBytes,0);
                VkMemoryBarrier reset{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
                reset.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
                reset.dstAccessMask=VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT;
                vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_TRANSFER_BIT,traceStages(),0,1,&reset,0,nullptr,0,nullptr);
            }
            const VkDeviceSize planeEnd=VkDeviceSize(pixelCount_)*16*sampling_.pathPlanes();
            const VkDeviceSize headers=planeEnd+(sampling_.studio.empty()?0:wave_studio::bytes);
            if(!sampling_.studio.empty() && (!sampling_.studioService || !studioReady_ || delta_.bytes)) {
                const auto& records=studioReady_ ? delta_.lights : sampling_.studio;
                if(!records.empty())
                    vkCmdUpdateBuffer(command,visibility_.buffer,planeEnd,records.size()*sizeof(float),records.data());
                studioReady_=sampling_.studioService;
                VkMemoryBarrier lights{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
                lights.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
                lights.dstAccessMask=VK_ACCESS_SHADER_READ_BIT;
                vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_TRANSFER_BIT,traceStages(),0,1,&lights,0,nullptr,0,nullptr);
            }
            const uint32_t steps=3*(1+sampling_.bounces);
            if(global) {
                std::vector<uint32_t> init(4*steps*sampling_.samples);
                for(size_t j=0;j<init.size();j+=4) init[j+2]=init[j+3]=1;
                vkCmdUpdateBuffer(command,visibility_.buffer,headers,init.size()*4,init.data());
                if(std::getenv("RT_GRID_WAVE"))
                {
                    auto offset=headers+init.size()*4;
                    if(shadowEightWords_.empty()) vkCmdFillBuffer(command,visibility_.buffer,offset,81920,0);
                    else {
                        vkCmdFillBuffer(command,visibility_.buffer,offset,4096,0);
                        auto n=shadowEightWords_.size()*4;
                        vkCmdUpdateBuffer(command,visibility_.buffer,offset+4096,n,shadowEightWords_.data());
                        vkCmdFillBuffer(command,visibility_.buffer,offset+4096+n,81920-4096-n,0);
                    }
                }
                VkMemoryBarrier ready{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
                ready.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
                ready.dstAccessMask=VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT|VK_ACCESS_INDIRECT_COMMAND_READ_BIT;
                vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_TRANSFER_BIT,traceStages()|VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT,0,1,&ready,0,nullptr,0,nullptr);
                stage.dstAccessMask|=VK_ACCESS_INDIRECT_COMMAND_READ_BIT;
            }
            if(studioPool_) vkCmdResetQueryPool(command,studioPool_,0,stageCount_+1);
            for(unsigned frame=0;frame<sequence_.count;++frame) {
                if(sliceFrames && frame && frame%sliceFrames==0) {
                    command=yieldBatch();
                    vkCmdBindDescriptorSets(command,VK_PIPELINE_BIND_POINT_COMPUTE,pipelineLayout_,0,1,
                                            &frames_[active_].descriptors,0,nullptr);
                }
                if(studioPool_ && timingFrames_) vkCmdWriteTimestamp(command,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,studioPool_,frame);
                if(sequence_.repeatStatic && frame) {
                    VkMemoryBarrier reset{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
                    reset.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT|VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_INDIRECT_COMMAND_READ_BIT;
                    reset.dstAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
                    vkCmdPipelineBarrier(command,traceStages()|VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,0,1,&reset,0,nullptr,0,nullptr);
                    std::vector<uint32_t> args(4*steps*sampling_.samples);
                    for(size_t j=0;j<args.size();j+=4) args[j+2]=args[j+3]=1;
                    vkCmdUpdateBuffer(command,visibility_.buffer,headers,args.size()*4,args.data());
                    vkCmdFillBuffer(command,visibility_.buffer,headers+args.size()*4,4096,0);
                    std::swap(reset.srcAccessMask,reset.dstAccessMask);
                    vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_TRANSFER_BIT,traceStages()|VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT,0,1,&reset,0,nullptr,0,nullptr);
                }
                wave_studio::Batches batches;
                for(uint32_t s=0;s<sampling_.samples;++s) {
                    if(yieldBatch && !sliceFrames && (flow ? flow->boundary() : s==batches.next)) {
                        command=yieldBatch();
                        if(!flow) batches.complete();
                        vkCmdBindDescriptorSets(command,VK_PIPELINE_BIND_POINT_COMPUTE,pipelineLayout_,0,1,
                                                &frames_[active_].descriptors,0,nullptr);
                    }
                    push.right[3]=float(s+sequence_.word(frame+(sampling_.studioService ? sampleFrame_ : 0u)));
                    for(uint32_t j=0;j<3u*(1+sampling_.bounces);++j) {
                        if(studioPool_ && !timingFrames_ && frame+1==sequence_.count) vkCmdWriteTimestamp(command,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,studioPool_,sampling_.localStudy.route==53?5*(s*(1+sampling_.bounces)+j/3)+2*(j%3):s*steps+j);
                        if(j%3==2 && sampling_.localStudy.inlineShadow(j/3,j/3==sampling_.bounces)) continue;
                        auto activeStage=j%3 ? pathStages_[j%3-1] : pipeline_;
                        if(j%3==1 && sampling_.localStudy.fused(j/3)) activeStage=pathStages_[2];
                        else if(sampling_.byDepth && j%3==1 && j>=3)
                            activeStage=pathStages_[j/3==sampling_.bounces ? 3 : 2];
                        vkCmdBindPipeline(command,VK_PIPELINE_BIND_POINT_COMPUTE,activeStage);
                        const bool retryPrimary=j==0 && s%3==2 && std::getenv("RT_GRID_WAVE") && std::getenv("RT_DI_QUEUE");
                        const bool packedPrimary=(sampling_.pathOptions&272u)==272u && s>=5 && j==0;
                        if(packedPrimary) {
                            push.meta[2]=steps;
                            vkCmdPushConstants(command,pipelineLayout_,traceShaders(),0,sizeof(push),&push);
                            vkCmdDispatch(command,(width_+7)/8,(height_+7)/8,1);
                            vkCmdPipelineBarrier(command,traceStages(),traceStages()|VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT,0,1,&stage,0,nullptr,0,nullptr);
                        }
                        push.meta[2]=j;
                        vkCmdPushConstants(command,pipelineLayout_,traceShaders(),0,sizeof(push),&push);
                        if(global && (j || packedPrimary || retryPrimary)) vkCmdDispatchIndirect(command,visibility_.buffer,headers+16*(s*steps+j-1)+4);
                        else {
                            uint32_t rows=j%3==2 ? sampling_.localStudy.rows : 8;
                            vkCmdDispatch(command,(width_+7)/8,(height_+rows-1)/rows,1);
                        }
                        if(splitMaterial_ && j%3==1) {
                            vkCmdPipelineBarrier(command,traceStages(),traceStages(),0,1,&stage,0,nullptr,0,nullptr);
                            vkCmdBindPipeline(command,VK_PIPELINE_BIND_POINT_COMPUTE,pathStages_[2]);
                            vkCmdDispatch(command,(width_+7)/8,(height_+7)/8,1);
                        }
                        if(sampling_.localStudy.route==53 && j%3!=2) {
                            vkCmdPipelineBarrier(command,traceStages(),traceStages(),0,1,&stage,0,nullptr,0,nullptr);
                            if(studioPool_ && !timingFrames_ && frame+1==sequence_.count)
                                vkCmdWriteTimestamp(command,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,studioPool_,5*(s*(1+sampling_.bounces)+j/3)+2*(j%3)+1);
                            push.meta[2]=j+65536u;
                            vkCmdPushConstants(command,pipelineLayout_,traceShaders(),0,sizeof(push),&push);
                            vkCmdDispatch(command,(width_+7)/8,(height_+7)/8,1);
                        }
                        if(sampling_.studioSync && !global) {
                            // Local dispatches consume only compute storage writes.
                            VkMemoryBarrier2 memory{VK_STRUCTURE_TYPE_MEMORY_BARRIER_2};
                            memory.srcStageMask=memory.dstStageMask=VK_PIPELINE_STAGE_2_COMPUTE_SHADER_BIT;
                            memory.srcAccessMask=VK_ACCESS_2_SHADER_STORAGE_WRITE_BIT;
                            memory.dstAccessMask=VK_ACCESS_2_SHADER_STORAGE_READ_BIT|VK_ACCESS_2_SHADER_STORAGE_WRITE_BIT;
                            if(sampling_.studioWide) {
                                // Isolate the API change from narrowing the dependency.
                                memory.srcStageMask=traceStages();
                                memory.dstStageMask=traceStages()|VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT;
                                memory.srcAccessMask=stage.srcAccessMask;
                                memory.dstAccessMask=stage.dstAccessMask;
                            }
                            VkDependencyInfo dep{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
                            dep.memoryBarrierCount=1;
                            dep.pMemoryBarriers=&memory;
                            vkCmdPipelineBarrier2(command,&dep);
                        } else vkCmdPipelineBarrier(command,traceStages(),traceStages()|VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT,0,1,&stage,0,nullptr,0,nullptr);
                    }
                }
                vkCmdBindPipeline(command,VK_PIPELINE_BIND_POINT_COMPUTE,pipeline_);
                if(studioPool_ && !timingFrames_ && frame+1==sequence_.count) {
                    vkCmdWriteTimestamp(command,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,studioPool_,stageCount_);
                    stagePending_=true;
                }
                if(sampling_.pathOptions&16u) {
                    push.meta[2]=0;
                    for(unsigned pass=0;pass<sequence_.resolvePasses(frame);++pass) {
                        push.right[3]=float(sampling_.samples+pass+sequence_.word(frame+(sampling_.studioService ? sampleFrame_ : 0u)));
                        vkCmdPushConstants(command,pipelineLayout_,traceShaders(),0,sizeof(push),&push);
                        vkCmdDispatch(command,(width_+7)/8,(height_+7)/8,1);
                        vkCmdPipelineBarrier(command,traceStages(),traceStages()|VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT,0,1,&stage,0,nullptr,0,nullptr);
                    }
                }
            }
            if(studioPool_ && timingFrames_) {
                vkCmdWriteTimestamp(command,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,studioPool_,stageCount_);
                stagePending_=true;
            }
            push.meta[2]=UINT32_MAX;
            vkCmdPushConstants(command,pipelineLayout_,traceShaders(),0,sizeof(push),&push);
            vkCmdDispatch(command,(width_+7)/8,(height_+7)/8,1);
            if(captureSM || layerBytes_) {
                VkMemoryBarrier done{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
                done.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
                done.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT;
                vkCmdPipelineBarrier(command,traceStages(),VK_PIPELINE_STAGE_TRANSFER_BIT,0,1,&done,0,nullptr,0,nullptr);
                VkBufferCopy copy{layerBytes_ ? layerOffset_ : smOffset_,0,layerBytes_ ? layerBytes_ : smBytes};
                vkCmdCopyBuffer(command,visibility_.buffer,layerBytes_ ? layerReport_.buffer : smReport_.buffer,1,&copy);
                done.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
                done.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
                vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&done,0,nullptr,0,nullptr);
            }
        } else if(sampling_.materialSer) {
            vkCmdBindPipeline(command,VK_PIPELINE_BIND_POINT_RAY_TRACING_KHR,serPipeline_);
            vkCmdBindDescriptorSets(command,VK_PIPELINE_BIND_POINT_RAY_TRACING_KHR,pipelineLayout_,0,1,
                                    &frames_[active_].descriptors,0,nullptr);
            VkStridedDeviceAddressRegionKHR empty{};
            traceRays_(command,&raygen_,&empty,&empty,&empty,width_,height_,1);
        } else if (indirect)
            vkCmdDispatchIndirect(command,visibility_.buffer,queueOffset+4);
        else if(sampling_.wideRoom && !referenceActive_) vkCmdDispatch(command,width_/128,(height_+7)/8,1);
        else if(lodRequest_.compact && lodRequest_.metric==7)
            vkCmdDispatchIndirect(command,visibility_.buffer,lodRequest_.argsOffset);
        else if(lodRequest_.preview) vkCmdDispatch(command,80,45,1);
        else vkCmdDispatch(command, (width_ + 7) / 8, (height_ + 7) / 8, 1);
        if (copyOutputs && sampling_.resample) {
            // The list is dead after the last indirect dispatch. Reuse it as
            // filter scratch, then publish to the normal readback image.
            VkMemoryBarrier next{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            next.srcAccessMask = VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT;
            next.dstAccessMask = VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT;
            for (unsigned phase : {22u,23u}) {
                vkCmdPipelineBarrier(command,traceStages(),
                                     traceStages(),0,1,&next,0,nullptr,0,nullptr);
                auto resolve = push;
                resolve.meta[3] |= 1u<<phase;
                if (sampling_.feedbackDenoise && phase==22) resolve.meta[3] |= 1u<<23;
                // The full-frame resolve does not use compact dispatch.
                resolve.meta[3] &= ~(1u<<18);
                if (sampling_.iterativeDenoise) resolve.meta[3] |= 1u<<18;
                if (sampling_.detailDenoise) resolve.meta[3] &= ~(1u<<17);
                vkCmdPushConstants(command,pipelineLayout_,traceShaders(),0,sizeof(resolve),&resolve);
                vkCmdDispatch(command,(width_+7)/8,(height_+7)/8,1);
            }
        }
        visibilityInitialized_ = roomQueue_ || roomDiagnostic_ || sampling_.history || emitVisibility_ || mixDir_ || transportCount_ || sampling_.adaptiveError;
#ifdef RT_LIVE_NRD
        if(relax_) relax_->record(command,visibility_.buffer,frames_[active_].image.image,scene);
#endif
        if (timestampPool_ && timestampEndIndex != UINT32_MAX)
            vkCmdWriteTimestamp(command, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, timestampPool_, timestampEndIndex);

        if(sampling_.resolve) {
            // Paired timing uses 2/3/4 for A and B. Defer resolve (3/4)
            // and CUDA ownership transfer to the final unpaired candidate.
            if(timestampEndIndex!=UINT32_MAX && (!sampling_.timingReference || copyOutputs))
                recordResolve(command,copyOutputs);
            return;
        }
        if(lodRequest_.metric && timestampEndIndex!=UINT32_MAX) {
            auto reduce=[&](unsigned task,unsigned x,unsigned y) {
                VkMemoryBarrier ready{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
                ready.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
                ready.dstAccessMask=VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT;
                vkCmdPipelineBarrier(command,traceStages(),traceStages(),0,1,&ready,0,nullptr,0,nullptr);
                push.meta[1]=0xad0a0000u|task;
                vkCmdPushConstants(command,pipelineLayout_,traceShaders(),0,sizeof(push),&push);
                vkCmdDispatch(command,x,y,1);
            };
            if(lodRequest_.metric==1) reduce(0,240,135);
            else {
                reduce(lodRequest_.metric-1,240,3);
                reduce(3,16,1);
                if(lodRequest_.compact && lodRequest_.metric==6) {
                    reduce(7,16,1);
                    VkMemoryBarrier queue{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
                    queue.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
                    queue.dstAccessMask=VK_ACCESS_INDIRECT_COMMAND_READ_BIT|VK_ACCESS_SHADER_READ_BIT;
                    vkCmdPipelineBarrier(command,traceStages(),VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT|traceStages(),
                                         0,1,&queue,0,nullptr,0,nullptr);
                }
                VkMemoryBarrier ready{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
                ready.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
                ready.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT;
                vkCmdPipelineBarrier(command,traceStages(),VK_PIPELINE_STAGE_TRANSFER_BIT,0,1,&ready,0,nullptr,0,nullptr);
                VkBufferCopy copy{lodRequest_.resultOffset,0,lodRequest_.resultBytes};
                vkCmdCopyBuffer(command,visibility_.buffer,tileReport_.buffer,1,&copy);
            }
        }
        if (!copyOutputs) return;
        if(sampling_.tiles) {
            VkMemoryBarrier ready{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            ready.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
            ready.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT;
            vkCmdPipelineBarrier(command,traceStages(),VK_PIPELINE_STAGE_TRANSFER_BIT,0,1,&ready,0,nullptr,0,nullptr);
            VkBufferCopy copy{0,0,32};
            vkCmdCopyBuffer(command,visibility_.buffer,tileReport_.buffer,1,&copy);
        }

        VkImageMemoryBarrier outputEnd{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
        outputEnd.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
        outputEnd.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
        outputEnd.oldLayout = VK_IMAGE_LAYOUT_GENERAL;
        outputEnd.newLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
        outputEnd.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        outputEnd.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        outputEnd.image = frames_[active_].image.image;
        outputEnd.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        vkCmdPipelineBarrier(command, traceStages(), VK_PIPELINE_STAGE_TRANSFER_BIT,
                             0, 0, nullptr, 0, nullptr, 1, &outputEnd);
        frames_[active_].transferSrc = true;
        if (!sampling_.copyQueue) recordCopy(command);
        if (sampling_.nrdInput || emitVisibility_ || mixDir_ || transportCount_ || sampling_.giSave) {
            VkBufferMemoryBarrier visibilityBarrier{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
            visibilityBarrier.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
            visibilityBarrier.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
            visibilityBarrier.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
            visibilityBarrier.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
            visibilityBarrier.buffer = visibility_.buffer;
            visibilityBarrier.offset = 0;
            visibilityBarrier.size = VK_WHOLE_SIZE;
            vkCmdPipelineBarrier(command, traceStages(), VK_PIPELINE_STAGE_HOST_BIT,
                                 0, 0, nullptr, 1, &visibilityBarrier, 0, nullptr);
        }
    }

    void recordResolve(VkCommandBuffer cmd,bool last) {
        constexpr auto compute=VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT;
        VkBufferMemoryBarrier b{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
        b.buffer=visibility_.buffer;
        b.size=VK_WHOLE_SIZE;
        if(released_) {
            b.srcQueueFamilyIndex=VK_QUEUE_FAMILY_EXTERNAL;
            b.dstQueueFamilyIndex=sampling_.families[0];
            b.dstAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
            vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,compute,0,0,nullptr,1,&b,0,nullptr);
        }
        VkMemoryBarrier image{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
        image.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
        image.dstAccessMask=VK_ACCESS_SHADER_READ_BIT;
        if(roomQueue_) image.dstAccessMask|=VK_ACCESS_SHADER_WRITE_BIT;
        vkCmdPipelineBarrier(cmd,compute,compute,0,1,&image,0,nullptr,0,nullptr);
        vkCmdBindPipeline(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,resolvePipeline_);
        vkCmdDispatch(cmd,(filmWidth()+7)/8,(filmHeight()+7)/8,1);
        b.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
        if(sampling_.cudaFilter) {
            b.srcQueueFamilyIndex=sampling_.families[0];
            b.dstQueueFamilyIndex=VK_QUEUE_FAMILY_EXTERNAL;
            b.dstAccessMask=0;
            vkCmdPipelineBarrier(cmd,compute,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,0,0,nullptr,1,&b,0,nullptr);
            released_=true;
        }
        startWorkloadTimestamp(cmd,4);
        if(last && !sampling_.cudaFilter) {
            b.srcQueueFamilyIndex=b.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;
            b.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT;
            vkCmdPipelineBarrier(cmd,compute,VK_PIPELINE_STAGE_TRANSFER_BIT,0,0,nullptr,1,&b,0,nullptr);
            VkBufferCopy copy{0,0,VkDeviceSize(filmWidth())*filmHeight()*16*resolvePlanes()};
            vkCmdCopyBuffer(cmd,visibility_.buffer,frames_[0].staging.buffer,1,&copy);
            if(roomDiagnostic_) {
                b.buffer=frames_[0].staging.buffer;
                b.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
                b.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
                vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,0,nullptr,1,&b,0,nullptr);
            }
        }
    }

    void afterResolve(bool last) {
        if(!sampling_.resolve) return;
        std::cout<<"resolve_ms="<<elapsedMs(3,4)<<"\n";
#ifdef RT_ROOM_OIDN
        if(sampling_.cudaFilter) oidn_.run(last ? frames_[0].staging.mapped : nullptr);
#endif
    }

    void selectMis(unsigned slot) {
        if(slot==activeMis_) return;
        if(activeMis_) std::swap(pipeline_,misPipelines_.at(activeMis_-1));
        if(slot) std::swap(pipeline_,misPipelines_.at(slot-1));
        activeMis_=slot;
    }
    void swapTimingPipeline() {
        referenceActive_=!referenceActive_;
        std::swap(pipeline_,referencePipeline_);
        std::swap(roomQueue_,referenceRoomQueue_);
    }
    void selectLod(const ray_lod::Request& r) {
        if((r.metric || r.preview) && (width_!=1920 || height_!=1080))
            throw std::runtime_error("LOD probes require full HD");
        lodRequest_=r;
        sampling_.detailLod=r.detail;
        sampling_.rayLod=r.ray;
        sampling_.frames=r.start+r.passes;
    }
    void reportLod() const { lodRequest_.report(tileReport_.mapped); }
    void selectFrame(unsigned frame) {
        active_ = sampling_.overlap ? frame%2 : 0;
        sampleFrame_ = frame;
    }

    void accumulate(unsigned slot, std::vector<Vec>& sum) const {
        const auto* rgba = static_cast<const float*>(frames_[slot].staging.mapped);
        auto add = [&](size_t i) {
            sum[i] = sum[i] + Vec{rgba[i*4], rgba[i*4+1], rgba[i*4+2]};
        };
#ifdef RT_PARALLEL_READBACK
        oneapi::tbb::parallel_for(oneapi::tbb::blocked_range<size_t>(0, sum.size(), 8192),
            [&](const auto& block) {
                for (size_t i=block.begin(); i<block.end(); ++i) add(i);
            });
#else
        for (size_t i=0; i<sum.size(); ++i) add(i);
#endif
    }

    VkSemaphore selectFilm(uint64_t serial) {
        if(filmReady_[0]) filmSlot_=unsigned(serial&1);
        else if(nativePair_) filmSlot_=nativeSerial_++&1u;
        return filmReady_[filmSlot_];
    }
    void reportFilm() const {
#ifdef _WIN32
        if(cudaFilm_) std::cout<<" cuda_handle="<<uintptr_t(cudaFilm_)<<" cuda_bytes="<<cudaBytes_
                              <<" cuda_width="<<width_<<" cuda_height="<<height_;
        if(cudaFilm_ && std::getenv("RT_STUDIO_COMPUTE")) {
            VkPhysicalDeviceIDProperties id{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ID_PROPERTIES};
            VkPhysicalDeviceProperties2 props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2,&id};
            vkGetPhysicalDeviceProperties2(physical_,&props);
            if(!id.deviceLUIDValid) throw std::runtime_error("Studio device has no LUID");
            uint64_t luid=0;
            std::memcpy(&luid,id.deviceLUID,sizeof(luid));
            std::cout<<" cuda_luid="<<luid<<" cuda_pair="<<nativePair_;
        }
        if(cudaSync_[0]) std::cout<<" cuda_sync0="<<uintptr_t(cudaSync_[0])<<" cuda_sync1="<<uintptr_t(cudaSync_[1]);
#endif
    }
    void recordCopy(VkCommandBuffer command, unsigned slot = 0) const {
        VkBufferMemoryBarrier b{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
        b.buffer=frames_[slot].staging.buffer;
        b.size=cudaBytes_ && (filmReady_[0] || nativePair_) ? pixelCount_*16ull : VK_WHOLE_SIZE;
        b.offset=filmSlot_*pixelCount_*16ull;
        if(cudaReleased_[filmSlot_]) {
            b.srcQueueFamilyIndex=VK_QUEUE_FAMILY_EXTERNAL;
            b.dstQueueFamilyIndex=sampling_.families[0];
            b.dstAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
            vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,0,0,nullptr,1,&b,0,nullptr);
        }
        VkBufferImageCopy copy{};
        copy.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
        copy.imageExtent = {width_, height_, 1};
        copy.bufferOffset=b.offset;
        vkCmdCopyImageToBuffer(command, frames_[slot].image.image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                               frames_[slot].staging.buffer, 1, &copy);
        if(cudaBytes_) {
            b.srcQueueFamilyIndex=sampling_.families[0];
            b.dstQueueFamilyIndex=VK_QUEUE_FAMILY_EXTERNAL;
            b.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
            b.dstAccessMask=0;
            vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,0,0,nullptr,1,&b,0,nullptr);
            cudaReleased_[filmSlot_]=true;
        }
    }

    uint32_t studioFrames() const { return sampling_.pathWave ? sequence_.count : 1u; }
    void setCpuPrepareMs(double milliseconds) { cpuPrepareMs_ = milliseconds; }
    void setPositionFetchActive(bool active) { positionFetchActive_ = active; }

    void reportStudioModes() const {
        if(sampling_.pathWave) {
            VkMemoryRequirements requirements{};
            vkGetBufferMemoryRequirements(device_,visibility_.buffer,&requirements);
            std::cout<<" state_bytes="<<requirements.size<<" filter_bits="<<(sampling_.pathOptions&96u);
        }
        std::cout<<" ballot="<<sampling_.studioBallot<<" sm="<<sampling_.studioSM;
        if(sampling_.studioSM) {
            const auto* counts=static_cast<const uint32_t*>(smReport_.mapped);
            for(unsigned i=0;i<=256;++i) {
                if(i>=sampling_.studioSM && !(counts[4*i]|counts[4*i+1]|counts[4*i+2])) continue;
                for(unsigned stage=0;stage<3;++stage)
                    std::cout<<" sm"<<i<<"_"<<stage<<"="<<counts[4*i+stage];
            }
        }
        std::cout<<" clas="<<sampling_.studioClusters<<" as_bytes="<<asStorageBytes_;
#ifdef VK_NV_cluster_acceleration_structure
        std::cout<<" cluster_inputs="<<clusters_.extra<<" clusters="<<clusters_.bottom.maxTotalClusterCount;
#endif
        std::cout<<" partition="<<sampling_.studioPartition<<" wave_ops="<<sampling_.studioWave
                 <<" sync2="<<sampling_.studioSync<<" wide="<<sampling_.studioWide;
    }
    void observeShadow(double ms) {
        if(!sequence_.tuneShadow) return;
        std::cout<<" shadow_fast="<<sequence_.fastShadow(sampleFrame_);
        sequence_.observeShadow(sampleFrame_,ms);
    }
    double elapsedMs(uint32_t beginIndex, uint32_t endIndex) const {
        if((stagePending_ || beginIndex==3 || (beginIndex==2 && sampling_.pathWave)) && sampling_.studioBudget) {
            VkPhysicalDeviceMemoryBudgetPropertiesEXT budget{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MEMORY_BUDGET_PROPERTIES_EXT};
            VkPhysicalDeviceMemoryProperties2 mem{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MEMORY_PROPERTIES_2};
            mem.pNext=&budget;
            vkGetPhysicalDeviceMemoryProperties2(physical_,&mem);
            VkDeviceSize local=0;
            for(uint32_t j=0;j<mem.memoryProperties.memoryHeapCount;++j)
                if(mem.memoryProperties.memoryHeaps[j].flags&VK_MEMORY_HEAP_DEVICE_LOCAL_BIT) local+=budget.heapUsage[j];
            std::cerr<<"studio_budget=complete local="<<local<<"\n";
        }
        if(stagePending_) {
            std::vector<uint64_t> ticks(stageCount_+1);
            vkCheck(vkGetQueryPoolResults(device_,studioPool_,0,stageCount_+1,ticks.size()*8,ticks.data(),8,
                VK_QUERY_RESULT_64_BIT|VK_QUERY_RESULT_WAIT_BIT),"studio stages");
            if(!timingFrames_ && sampling_.localStudy.route==53)
                wave_studio::queueTimes(ticks.data(),stageCount_,1+sampling_.bounces,timestampPeriodNs_/1e6,~uint64_t(0)>>(64-timestampValidBits_));
            else (timingFrames_ ? wave_studio::frameTimes : wave_studio::stages)(ticks.data(),stageCount_,timestampPeriodNs_/1e6,~uint64_t(0)>>(64-timestampValidBits_));
            if(!timingFrames_ && sampling_.localStudy.route!=53) wave_studio::bounceTimes(ticks.data(),stageCount_,1+sampling_.bounces,
                timestampPeriodNs_/1e6,~uint64_t(0)>>(64-timestampValidBits_));
            if(sequence_.count==1 && std::getenv("RT_GRID_WAVE")) {
                const unsigned stride=3*(1+sampling_.bounces);
                const auto mask=~uint64_t(0)>>(64-timestampValidBits_);
                std::cerr<<"studio_samples_ms=";
                for(unsigned j=0;j<stageCount_;j+=stride)
                    std::cerr<<(j ? "," : "")<<((ticks[j+stride]-ticks[j])&mask)*(timestampPeriodNs_/1e6);
                std::cerr<<"\n";
            }
            stagePending_=false;
        }
        uint64_t timestamps[2]{};
        vkCheck(vkGetQueryPoolResults(device_, timestampPool_, beginIndex, 2, sizeof(timestamps), timestamps,
                                      sizeof(uint64_t), VK_QUERY_RESULT_64_BIT | VK_QUERY_RESULT_WAIT_BIT),
                "vkGetQueryPoolResults(timestamps)");
        uint64_t ticks = timestamps[1] - timestamps[0];
        if (timestampValidBits_ < 64)
            ticks &= (uint64_t(1) << timestampValidBits_) - 1;
        return double(ticks) * double(timestampPeriodNs_) / 1.0e6;
    }

    void printAsBuildTiming() const {
        if (timestampPool_)
            std::cout << std::fixed << std::setprecision(6)
                      << "gpu_as_build_ms=" << elapsedMs(0, 1)
                      << " requested_as_bytes=" << asStorageBytes_
                      << " timestamp_period_ns=" << timestampPeriodNs_ << "\n";
    }

    uint32_t filmWidth() const { return width_ / sampling_.ssaa; }
    uint32_t filmHeight() const { return height_ / sampling_.ssaa; }
    // Binding 8 plane zero is reserved for the final box resolve. The other
    // planes hold running linear RGB means, never passed through OIDN.
    static constexpr const char* diagnosticNames_[]={"emission","point","window","direct","indirect"};
    static constexpr const char* lobeNames_[]={"emission","diffuse_direct","diffuse_indirect",
        "glossy_direct","glossy_indirect","transmission_direct","transmission_indirect","base_color"};
    size_t resolvePlanes() const {
        return roomLobes_ ? 1+std::size(lobeNames_) : roomDiagnostic_ ? 1+std::size(diagnosticNames_) : 1;
    }

    // Resolve linear radiance before display conversion. Stream one output row,
    // so the host never needs an extra high-resolution film per light.
    template<class Read>
    void resolveFilm(const std::string& path, Read read) const {
        const uint32_t n = sampling_.resolve ? 1 : sampling_.ssaa;
        std::ofstream out(path, std::ios::binary);
        if (!out) throw std::runtime_error("cannot create PFM: " + path);
        out << "PF\n" << filmWidth() << " " << filmHeight() << "\n-1.0\n";
        std::vector<float> row(3 * size_t(filmWidth()));
        for (uint32_t y = filmHeight(); y-- > 0;) {
            for (uint32_t x = 0; x < filmWidth(); ++x) {
                Vec sum{};
                for (uint32_t dy = 0; dy < n; ++dy)
                    for (uint32_t dx = 0; dx < n; ++dx)
                        sum = sum + read(size_t(y*n + dy) * (sampling_.resolve ? filmWidth() : width_) + x*n + dx);
                for (int c = 0; c < 3; ++c) row[x*3+c] = float(sum[c] / (n*n));
            }
            out.write(reinterpret_cast<const char*>(row.data()), row.size()*sizeof(float));
        }
        out.close();
        if (!out) throw std::runtime_error("failed writing PFM: " + path);
    }

    void writeMix() const {
        namespace fs = std::filesystem;
        const fs::path dir(mixDir_);
        if (!fs::create_directories(dir))
            throw std::runtime_error("Light Mix requires a new output directory");
        auto layer = [&](const std::string& name, const Buffer& buffer, size_t stride, size_t index) {
            const float* data = static_cast<const float*>(buffer.mapped);
            resolveFilm((dir / name).string(), [&](size_t p) {
                const float* rgb = data + 4 * (p * stride + index);
                return Vec{rgb[0], rgb[1], rgb[2]};
            });
        };
        const size_t stride = lights_.size() + 1 + size_t(scene_.hasEnv());
        if (scene_.hasEnv()) layer("environment.pfm", visibility_, stride, lights_.size() + 1);
        else resolveFilm((dir / "environment.pfm").string(), [](size_t) { return Vec{}; });
        layer("beauty.pfm", frames_[active_].staging, 1, 0);
        const size_t count = lights_.size();
        layer("remainder.pfm", visibility_, stride, count);
        std::ostringstream manifest;
        manifest << std::setprecision(9) << "{\n  \"format\": \"rt-light-mix-v2\", \"width\": " << filmWidth()
                 << ", \"height\": " << filmHeight() << ", \"spp\": " << sampling_.ssaa * sampling_.ssaa << ", \"seed\": 0, \"max_depth\": " << (1 + sampling_.bounces)
                 << ", \"environment_importance\": " << (sampling_.envImportance ? "true" : "false")
                 << ", \"mipmaps\": " << (sampling_.mipmaps ? "true" : "false")
                 << ", \"adaptive_area\": " << (sampling_.adaptive ? "true" : "false")
                 << ", \"mis\": " << (sampling_.mis ? "true" : "false")
                 << ", \"area_floor\": " << sampling_.areaFloor
                 << ", \"area_samples\": " << sampling_.areaSamples
                 << ", \"indirect_bounces\": " << sampling_.bounces << ", \"indirect_samples\": " << sampling_.samples << ","
                 << "\n  \"environment_nee\": false, \"environment_uniform_share\": 0,"
                 << "\n  \"remainder\": \"remainder.pfm\", \"environment\": \"environment.pfm\", \"lights\": [\n";
        for (size_t i = 0; i < count; ++i) {
            const auto id = lights_[i].meta[0];
            const auto* rgb = lights_[i].emission;
            const auto name = id < scene_.primitiveObjects.size() ? scene_.primitiveObjects[id] : "";
            std::ostringstream file;
            file << "light_" << std::setw(4) << std::setfill('0') << i << ".pfm";
            layer(file.str(), visibility_, stride, i);
            manifest << "    {\"index\": " << i << ", \"primitive\": " << id << ", \"object\": " << jsonQuote(name)
                     << ", \"file\": \"" << file.str() << "\", \"rgb\": [" << rgb[0] << ", " << rgb[1]
                     << ", " << rgb[2] << "]}" << (i + 1 == count ? "\n" : ",\n");
        }
        std::ofstream out(dir / "manifest.json");
        out << manifest.str() << "  ]\n}\n";
        out.close();
        if (!out) throw std::runtime_error("failed writing Light Mix manifest");
    }

    void writeOutputs(const char* pfmPath, const char* visibilityPath) const {
        if(layerBytes_) wave_studio::saveLayers(pfmPath,layerReport_.mapped,layerBytes_);
        rt::StartupStage stage{"output"};
        if(sampling_.tiles) {
            auto counts=static_cast<const uint32_t*>(tileReport_.mapped);
            std::cout<<"wide_tiles="<<counts[0]<<" persistent_tiles="<<counts[4]<<" tickets="<<counts[5]<<"\n";
        }
        if(sampling_.nrdInput) {
            size_t offset=((sampleFrame_&1u)*(2ull*pixelCount_+4)+pixelCount_)*16;
            std::ofstream file(std::string(pfmPath)+".guide",std::ios::binary);
            file.write(static_cast<const char*>(visibility_.mapped)+offset,pixelCount_*16ull);
            if(!file) throw std::runtime_error("write NRD guides");
        }
        if(sampling_.giSave) gi_file::write(sampling_.giSave,giIdentity_,
            static_cast<char*>(visibility_.mapped)+16*(6ull*pixelCount_+1)+gi_file::bytes(pixelCount_));
        const auto* rgba = static_cast<const float*>(frames_[active_].staging.mapped);
        if(cudaBytes_ || sampling_.studioService || (sampling_.interactive && !sampling_.history && !sampling_.resolve && std::getenv("RT_STUDIO_RGBA_MAP"))) {
            if(!cudaBytes_) rt::saveStudio(pfmPath,width_,height_,rgba);
            return;
        }
        if(sampling_.resolve) {
            if(std::getenv("RT_FAST_LOAD"))
                rt::saveStudio(pfmPath,filmWidth(),filmHeight(),rgba);
            else resolveFilm(pfmPath,[&](size_t i){ return Vec{rgba[4*i],rgba[4*i+1],rgba[4*i+2]}; });
            if(roomDiagnostic_) {
                for(size_t k=0;k+1<resolvePlanes();++k) {
                    auto path=std::filesystem::path(pfmPath);
                    path.replace_extension(std::string(roomLobes_ ? lobeNames_[k] : diagnosticNames_[k])+".pfm");
                    const auto* plane=rgba+4*(1+k)*pixelCount_;
                    resolveFilm(path.string(),[&](size_t i){ return Vec{plane[4*i],plane[4*i+1],plane[4*i+2]}; });
                }
            }
            return;
        }
        if (sampling_.gpuMean) {
            uint64_t evaluated = 0;
            for (size_t i=0; i<pixelCount_; ++i) {
                float count = std::abs(rgba[4*i+3]);
                if (!(count>=1 && count<=sampling_.frames)) throw std::runtime_error("invalid GPU pass count");
                evaluated += uint64_t(count);
            }
            std::cout << "gpu_mean=1 evaluated_pixel_passes=" << evaluated
                      << " readback_bytes=" << uint64_t(pixelCount_)*16 << "\n";
        }
        if(sampling_.ssaa==1 && std::getenv("RT_FAST_LOAD"))
            rt::saveStudio(pfmPath,width_,height_,rgba);
        else resolveFilm(pfmPath, [&](size_t p) { return Vec{rgba[4*p], rgba[4*p+1], rgba[4*p+2]}; });
        if (sampling_.events) {
            resolveFilm(sampling_.events, [&](size_t p) {
                const uint32_t bits = uint32_t(rgba[p*4+3]);
                return Vec{double((bits >> 2) & 127), double((bits >> 9) & 127),
                           double((bits >> 16) & 127)} / double(std::max(1u, sampling_.samples));
            });
        }
        if (sampling_.adaptive) {
            uint64_t low = 0, high = 0;
            for (size_t p = 0; p < pixelCount_; ++p) {
                const uint32_t bits = uint32_t(rgba[4*p+3]);
                low += (bits & 3u) == 1;
                high += (bits & 3u) == 2;
            }
            const uint32_t n = sampling_.areaSamples;
                std::cout << "adaptive_area low_pixels=" << low << " high_pixels=" << high
                          << " pilot_inclusive_samples=" << lights_.size() * (low * (4 + sampling_.areaFloor) + high * n)
                          << " fixed_samples=" << lights_.size() * (low + high) * n << "\n";
        }
        if (transportCount_) {
            const float* layers = static_cast<const float*>(visibility_.mapped);
            auto writeLayer = [&](unsigned k) {
                resolveFilm(sampling_.surfaceGuides ? std::string(pfmPath)+(k?".normal.pfm":".albedo.pfm")
                                                     : transport::layerPath(pfmPath,k), [&](size_t p) {
                    const float* rgb = layers + 4 * (transportCount_*p+k);
                    return Vec{rgb[0],rgb[1],rgb[2]};
                });
            };
#ifdef RT_PARALLEL_READBACK
            // Each writer has its own stream and scanline. Join before unmapping.
            oneapi::tbb::task_arena writers(4);
            writers.execute([&] { oneapi::tbb::parallel_for(0u, transportCount_, writeLayer); });
#else
            for (unsigned k=0; k<transportCount_; ++k) writeLayer(k);
#endif
        }
        if (mixDir_) writeMix();
        uint64_t visible = 0, blocked = 0;
        if (visibilityPath) {
            std::ofstream tsv(visibilityPath);
            if (!tsv) throw std::runtime_error(std::string("cannot create shadow visibility TSV: ") + visibilityPath);
            const uint32_t* visibility = static_cast<const uint32_t*>(visibility_.mapped);
            tsv << "RT_SHADOW_VISIBILITY 1\nsize " << width_ << " " << height_
                << "\npixel_center 0.5 0.5\nrow_order top_down\n"
                << "shadow_ray origin_offset=1e-7 t_min=1e-7 t_max=distance-2e-7\n"
                << "sample_area 0.5 0.5\ncolumns x y light_primitive_id visible blocker_primitive_id blocker_t source_primitive_id\n";
            for (uint32_t y = 0; y < height_; ++y) for (uint32_t x = 0; x < width_; ++x) {
                const size_t pixel = size_t(y) * width_ + x;
                for (size_t light = 0; light < lights_.size(); ++light) {
                    const size_t base = (pixel * lights_.size() + light) * 4;
                    const uint32_t state = visibility[base];
                    if (!state) continue;
                    visible += state == 1;
                    blocked += state == 2;
                    float blockerT = 0.0f;
                    std::memcpy(&blockerT, &visibility[base + 2], sizeof(blockerT));
                    tsv << x << " " << y << " " << lights_[light].meta[0] << " " << (state == 1 ? 1 : 0) << " "
                        << visibility[base + 1] << " " << blockerT
                        << " " << visibility[base + 3] << "\n";
                }
            }
            if (!tsv) throw std::runtime_error("failed writing shadow visibility TSV");
        }
        std::cout << "direct_shadow=ok segment=" << (offsetOriginSegment_ ? "offset-origin" : "original")
                  << " position_fetch=" << (positionFetch_ ? "enabled" : "disabled")
                  << " lights=" << lights_.size() << " scene_features=" << featureMask_ << " specialized=" << sampling_.specializeScene;
        if (visibilityPath)
            std::cout << " samples=" << visible + blocked << " visible=" << visible << " blocked=" << blocked;
        std::cout << " pfm=" << pfmPath << " visibility=" << (visibilityPath ? visibilityPath : "disabled") << "\n";
        std::cout << "position_storage triangle_metadata_bytes=" << triangleMetadataBytes_
                  << " source_vertex_bytes=" << vertexBufferBytes_
                  << " as_storage_bytes=" << asStorageBytes_ << "\n";
        std::cout << std::fixed << std::setprecision(6)
                  << "direct_prepare mode=" << (fullPrimaryRay_ ? "full-ray" : "hybrid")
                  << " cpu_ms=" << cpuPrepareMs_ << "\n";
    }

private:
    VkDeviceSize cudaBytes_=0;
    mutable bool cudaReleased_[2]{};
    VkSemaphore filmReady_[2]{};
    unsigned filmSlot_=0, nativeSerial_=0;
    bool nativePair_=false;
#ifdef _WIN32
    HANDLE cudaFilm_=nullptr,cudaSync_[2]{};
#endif
    template<class T> T load(const char* name) {
        T function = reinterpret_cast<T>(vkGetDeviceProcAddr(device_, name));
        if (!function) throw std::runtime_error(std::string("missing Vulkan ray-query function: ") + name);
        return function;
    }
    VkDeviceAddress bufferAddress(VkBuffer buffer) const {
        VkBufferDeviceAddressInfo info{VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO};
        info.buffer = buffer;
        return getBufferAddress_(device_, &info);
    }
    VkDeviceAddress alignAddress(VkDeviceAddress address, VkDeviceSize alignment) const {
        return (address + alignment - 1) & ~(VkDeviceAddress(alignment) - 1);
    }
#include "studio_clas.inc"
    void createAccelerationStructure(VkAccelerationStructureTypeKHR type,
                                     VkAccelerationStructureBuildGeometryInfoKHR& build,
                                     uint32_t primitiveCount, VkAccelerationStructureKHR& handle,
                                     Buffer& storage, VkDeviceSize& scratchSize) {
        VkAccelerationStructureBuildSizesInfoKHR sizes{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_SIZES_INFO_KHR};
        getBuildSizes_(device_, VK_ACCELERATION_STRUCTURE_BUILD_TYPE_DEVICE_KHR, &build,
                       &primitiveCount, &sizes);
        storage = makeBuffer(physical_, device_, sizes.accelerationStructureSize,
            VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_STORAGE_BIT_KHR, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT, false, true);
        VkAccelerationStructureCreateInfoKHR create{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_CREATE_INFO_KHR};
        create.buffer = storage.buffer;
        create.size = sizes.accelerationStructureSize;
        create.type = type;
        vkCheck(createAS_(device_, &create, nullptr, &handle), "vkCreateAccelerationStructureKHR");
        build.dstAccelerationStructure = handle;
        scratchSize = std::max(scratchSize, sizes.buildScratchSize);
        asStorageBytes_ += sizes.accelerationStructureSize;
    }
    void init(const Scene& scene, const std::vector<Vertex>& vertices, const Buffer& vertexBuffer,
              const GpuObjects& gbuffer, const char* shaderPath) {
        vertexBufferBytes_ = VkDeviceSize(vertices.size()) * sampling_.vertexStride();
        if (sampling_.envImportance && scene.envPixels.empty())
            throw std::runtime_error("--env-importance requires a latitude-longitude envmap");
        // WFL point and area emitters live outside the legacy light array.
        const bool studioLights = sampling_.pathWave && !sampling_.studio.empty() && sampling_.studio[0] > 0;
        if (scene.lights.empty() && !scene.hasEnv() && !studioLights)
            throw std::runtime_error("direct-shadow probe requires at least one area light or an environment");
        const bool specular = std::any_of(scene.primitives.begin(), scene.primitives.end(), [&](const Primitive& p) {
            const Kind kind = scene.materials[p.material].kind;
            return kind == Kind::Mirror || kind == Kind::Glass;
        });
        if (specular || scene.hasEnv() || sampling_.mis) {
            if (emitVisibility_)
                throw std::runtime_error("specular and environment previews require --no-visibility");
            if (!sampling_.bounces) {
                const bool stochastic = std::any_of(scene.primitives.begin(), scene.primitives.end(), [&](const Primitive& p) {
                    const Kind kind = scene.materials[p.material].kind;
                    return kind == Kind::Diffuse || kind == Kind::GGX || kind == Kind::Glass;
                });
                sampling_.bounces = specular ? 4u : 1u;
                sampling_.samples = stochastic && !sampling_.history ? 8u : 1u;
            }
            offsetOriginSegment_ = true;
        }
        if (scene.lights.size() > std::numeric_limits<uint32_t>::max())
            throw std::runtime_error("direct-shadow probe has too many area lights");
        VkPhysicalDeviceProperties deviceProperties{};
        vkGetPhysicalDeviceProperties(physical_, &deviceProperties);
        const VkDeviceSize deviceStorageRange = deviceProperties.limits.maxStorageBufferRange;
        const VkDeviceSize maxStorageRange = transportCount_>=7 ? deviceStorageRange : std::min(deviceStorageRange, kMaxVisibilityTableBytes);
        const VkDeviceSize lightCount = VkDeviceSize(scene.lights.size());
        const VkDeviceSize recordBytes = sizeof(uint32_t) * 4;
        const VkDeviceSize bytesPerPixel = transportCount_ ? transportCount_ * recordBytes : (lightCount + (mixDir_ ? 1 + VkDeviceSize(scene.hasEnv()) : 0)) * recordBytes;
        if ((mixDir_ || transportCount_) && pixelCount_ > maxStorageRange / bytesPerPixel)
            throw std::runtime_error("AOV layers exceed device storage range or 128 MiB limit; reduce resolution or lights");
        if (emitVisibility_ && (!bytesPerPixel || VkDeviceSize(pixelCount_) > maxStorageRange / bytesPerPixel)) {
            const double requiredMiB = double(pixelCount_) * double(lightCount) * double(recordBytes) / (1024.0 * 1024.0);
            const double limitMiB = double(maxStorageRange) / (1024.0 * 1024.0);
            throw std::runtime_error("per-light visibility table needs " + std::to_string(requiredMiB)
                + " MiB, above the visibility-table limit " + std::to_string(limitMiB)
                + " MiB (device maxStorageBufferRange "
                + std::to_string(double(deviceStorageRange) / (1024.0 * 1024.0))
                + " MiB); reduce resolution or area-light count");
        }
        for (const Material& material : scene.materials) {
            if (material.kind != Kind::Diffuse && material.kind != Kind::Light && material.kind != Kind::Unlit &&
                material.kind != Kind::Mirror && material.kind != Kind::Glass && material.kind != Kind::GGX)
                throw std::runtime_error("direct-shadow probe supports diffuse, GGX, mirror, glass, light, and unlit materials only");
        }
        if (!scene.opacityPixels.empty())
            throw std::runtime_error("direct-shadow probe does not support opacity maps because they change visibility");
        if (!scene.normalPixels.empty())
            throw std::runtime_error("direct-shadow probe does not support normal maps yet");
        lights_.reserve(scene.lights.size());
        for (int lightId : scene.lights) {
            const Primitive& light = scene.primitives[size_t(lightId)];
            if (light.shape != Shape::Triangle && light.shape != Shape::Quad)
                throw std::runtime_error("direct-shadow probe supports triangle and quad area lights only");
            const Vec sample = light.sampleArea(.5, .5);
            const Vec normal = unit(cross(light.u, light.v));
            const auto& mat = scene.materials.at(light.material);
            const Vec emission = mat.photometryOffset == UINT32_MAX ? scene.emissionRadiance(lightId,-normal) : mat.color;
            GpuLightInfo info{};
            info.positionArea[0] = float(sample.x); info.positionArea[1] = float(sample.y);
            info.positionArea[2] = float(sample.z); info.positionArea[3] = float(light.area());
            info.normal[0] = float(normal.x); info.normal[1] = float(normal.y); info.normal[2] = float(normal.z);
            info.emission[0] = float(emission.x); info.emission[1] = float(emission.y); info.emission[2] = float(emission.z);
            info.meta[0] = uint32_t(lightId);
            info.meta[2] = light.shape == Shape::Triangle ? 1u : 0u;
            if (mat.photometryOffset != UINT32_MAX) {
                const Vec axis = unit(light.u);
                for (int c=0;c<3;++c) info.axis[c]=float(axis[c]);
                info.meta[3]=mat.photometryOffset+1;
            }
            lights_.push_back(info);
        }
        std::vector<GpuLightInfo> packedLights=lights_;
        if(hasSpecId(readSpirv(shaderPath),122)) {
            if(scene.lights.empty() || scene.lights.size()>8 || scene.medium.enabled)
                throw std::runtime_error("learned light tree requires 1..8 surface lights");
            Scene trainer=scene;
            trainer.build(); trainer.prepareLights(); trainer.buildLightTree();
            std::vector<double> weights(trainer.lights.size(),.001);
            auto camera=makeCameraFrame(trainer);
            Stats st{};
            auto start=std::chrono::steady_clock::now();
            for(int y=4;y<trainer.height;y+=8) for(int x=4;x<trainer.width;x+=8) {
                Hit hit;
                if(!trainer.intersect(cameraRay(camera,x+.5,y+.5),hit,st)) continue;
                for(size_t j=0;j<weights.size();++j) {
                    const auto& light=trainer.lightInfo[j]; Vec delta=light.center-hit.p;
                    double distance=length(delta); if(distance<=1e-5) continue;
                    Vec dir=delta/distance;
                    double a=std::max(0.,dot(hit.n,dir)),b=std::max(0.,-dot(light.normal,dir));
                    if(a==0 || b==0) continue;
                    Hit blocker;
                    if(trainer.intersect(Ray{hit.p,dir,1e-5,distance-1e-5},blocker,st,false,true)) continue;
                    weights[j]+=light.power*a*b/(distance*distance);
                }
            }
            std::vector<double> mass(trainer.lightTree.size()),lo(mass.size()),hi(mass.size());
            for(size_t k=mass.size();k--;) {
                const auto& n=trainer.lightTree[k];
                if(n.index>=0) mass[k]=lo[k]=hi[k]=weights.at(n.index);
                else { mass[k]=mass.at(n.left)+mass.at(n.right); lo[k]=std::min(lo.at(n.left),lo.at(n.right)); hi[k]=std::max(hi.at(n.left),hi.at(n.right)); }
                if(!std::isfinite(mass[k]) || mass[k]>std::numeric_limits<float>::max())
                    throw std::runtime_error("learned light mass exceeds finite GPU range");
            }
            for(size_t k=0;k<mass.size();++k) {
                const auto& n=trainer.lightTree[k]; GpuLightInfo node{};
                node.positionArea[0]=float(mass[k]); node.positionArea[1]=float(lo[k]); node.positionArea[2]=float(hi[k]);
                node.meta[0]=uint32_t(n.left); node.meta[1]=uint32_t(n.right); node.meta[2]=uint32_t(n.split); node.meta[3]=uint32_t(n.index);
                packedLights.push_back(node);
            }
            size_t first=packedLights.size(); packedLights.resize(first+weights.size());
            for(size_t j=0;j<weights.size();++j) packedLights[first+trainer.leafPosition[j]].meta[0]=uint32_t(j);
            std::cout<<"learned_light_training_ms="<<std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count()<<"\n";
        }
        const bool hotBins=sampling_.pathWave && std::getenv("RT_BIN_LAYOUT");
        static_assert(sizeof(GpuLightInfo)==80);
        if(hotBins && packedLights.size()!=lights_.size()) throw std::runtime_error("Material bins require plain lights");
        const VkDeviceSize lightBytes=VkDeviceSize(packedLights.size()) * sizeof(GpuLightInfo);
        const VkDeviceSize lightBufferBytes=lightBytes+(hotBins ? ((scene.materials.size()+3)/4)*16 : 0);
        if (lightBufferBytes > maxStorageRange)
            throw std::runtime_error("area-light data exceeds this device's maxStorageBufferRange");
        lightBuffer_ = makeBuffer(physical_, device_, std::max<VkDeviceSize>(lightBufferBytes, sizeof(GpuLightInfo)),
            VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_SRC_BIT, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, true);
        std::vector<std::array<float, 4>> textureTexels;
        if (scene.photometryData.size()>deviceStorageRange/sizeof(textureTexels[0]))
            throw std::runtime_error("photometric tables exceed device storage");
        for (float factor:scene.photometryData) textureTexels.push_back({factor,0,0,0});
        auto appendTexture = [&](const std::vector<Vec>& pixels, int width, int height,
                                 GpuMaterial& gpu, double scale = 1.0) {
            if (width <= 0 || height <= 0 || pixels.size() != size_t(width) * size_t(height))
                throw std::runtime_error("invalid preview texture dimensions");
            if (uint64_t(textureTexels.size()) + uint64_t(pixels.size()) > deviceStorageRange / sizeof(textureTexels[0]))
                throw std::runtime_error("combined albedo and environment textures exceed device storage range");
            gpu.textureOffset = uint32_t(textureTexels.size());
            gpu.textureWidth = uint32_t(width);
            gpu.textureHeight = uint32_t(height);
            for (const Vec& pixel : pixels)
                textureTexels.push_back({float(pixel.x * scale), float(pixel.y * scale), float(pixel.z * scale), 1.0f});
        };
        if (scene.hasEnv()) {
            if (scene.envPixels.empty()) {
                appendTexture({scene.envColor}, 1, 1, environment_);
            } else {
                appendTexture(scene.envPixels, scene.envWidth, scene.envHeight, environment_, scene.envScale);
                if (sampling_.envImportance) {
                    // Store the importance CDF in unused alpha; use the rounded CDF on both GPU paths.
                    std::vector<double> rgb;
                    rgb.reserve(scene.envPixels.size() * 3);
                    for (const Vec& c : scene.envPixels) rgb.insert(rgb.end(), {c.x, c.y, c.z});
                    EnvironmentDistribution dist(scene.envWidth, scene.envHeight, rgb);
                    for (size_t i = 0; i < dist.cdf().size(); ++i)
                        textureTexels[environment_.textureOffset + i][3] = float(dist.cdf()[i]);
                }
            }
        }
        auto appendMips = [&](const auto& levels, const auto& sizes) {
            if (!sampling_.lodSession && !sampling_.mipmaps && !(sampling_.detailLod&2u)) return;
            GpuMaterial unused{};
            for (size_t i = 1; i < levels.size(); ++i)
                appendTexture(levels[i], sizes[i][0], sizes[i][1], unused);
        };
        GpuMaterial globalTexture{};
        const bool hasGlobalTexture = !scene.albedoPixels.empty();
        if (hasGlobalTexture) {
            appendTexture(scene.albedoPixels, scene.albedoWidth, scene.albedoHeight, globalTexture);
            appendMips(scene.albedoMips, scene.albedoMipSize);
        }
        // Index by scene primitive so raster and ray-query hits use the same UV axis.
        uint32_t axisBase=0;
        if (std::any_of(scene.materials.begin(),scene.materials.end(),[](const auto& m){return m.surfaceOptics;})) {
            if (textureTexels.size()+scene.primitives.size()>deviceStorageRange/sizeof(textureTexels[0]))
                throw std::runtime_error("surface frame table exceeds device storage");
            axisBase=uint32_t(textureTexels.size())+1;
            for (const auto& face:scene.primitives) {
                Vec t=face.u*face.uvV[1]-face.v*face.uvU[1];
                if (dot(t,t)>1e-20) t=unit(t);
                textureTexels.push_back({float(t.x),float(t.y),float(t.z),0});
            }
        }
        std::vector<GpuMaterial> materials;
        materials.reserve(scene.materials.size());
        for (const Material& m : scene.materials) {
            GpuMaterial gpu{};
            gpu.diffuse[0] = float(m.color.x); gpu.diffuse[1] = float(m.color.y); gpu.diffuse[2] = float(m.color.z);
            gpu.emission[0] = float(m.color.x); gpu.emission[1] = float(m.color.y); gpu.emission[2] = float(m.color.z);
            gpu.finish = m.strand && !sampling_.studio.empty() ? 4u : uint32_t(m.finish);
            if(m.strand) std::copy_n(m.coeff.begin(),3,gpu.coeff);
            gpu.reserved[1] = m.surfaceOptics ? axisBase : 0;
            gpu.reserved[0] = m.photometryOffset != UINT32_MAX;
            if (m.finish==Finish::Fabric && (m.detail==14 || m.detail==15 || m.detail==18))
                gpu.diffusionUm = m.clothSigmaUm;
            gpu.diffuse[3] = float(m.ior);
            if((sampling_.pathOptions&512u) && (m.albedoMap>=0 || (m.kind==Kind::Unlit &&
                wave_studio::atlasMaterial(scene.materialNames,materials.size(),"emitNoCast")))) {
                if(m.kind==Kind::Diffuse && wave_studio::atlasMaterial(scene.materialNames,materials.size()))
                    gpu.diffuse[3]=-gpu.diffuse[3];
                if(m.kind==Kind::Unlit)
                    gpu.diffuse[3]=wave_studio::portalCode(scene.materialNames,materials.size(),gpu.diffuse[3]);
            }
            if((sampling_.pathOptions&512u) && m.kind==Kind::Diffuse && m.albedoMap<0 &&
               wave_studio::atlasMaterial(scene.materialNames,materials.size(),"matteNoCast"))
                gpu.diffuse[3]=-6.f;
            switch (m.kind) {
            case Kind::Diffuse: gpu.kind = 0; break;
            case Kind::Light: gpu.kind = 1; break;
            case Kind::Unlit: gpu.kind = 2; break;
            case Kind::Mirror: gpu.kind = 3; break;
            case Kind::Glass:
                gpu.kind = 4;
                if((sampling_.pathOptions&2048u) && std::getenv("RT_STUDIO_NORMAL")) gpu.emission[3]=-1.f;
                break;
            case Kind::GGX:
                gpu.kind = 5;
                gpu.diffuse[3] = float(m.invLoss);
                gpu.emission[3] = float(m.alpha);
                std::copy_n(m.coeff.begin(), m.reduced ? (m.alpha < .25 ? 6 : 4) : 8, gpu.coeff);
                break;
            default: throw std::runtime_error("unsupported Vulkan preview material");
            }
            gpu.uvTransform[0] = float(m.uvScale[0]); gpu.uvTransform[1] = float(m.uvScale[1]);
            gpu.uvTransform[2] = float(m.uvOffset[0]); gpu.uvTransform[3] = float(m.uvOffset[1]);
            if (m.albedoMap >= 0) {
                if (size_t(m.albedoMap) >= scene.materialAlbedoMaps.size())
                    throw std::runtime_error("material albedo map index is out of range");
                const TextureImage& image = scene.materialAlbedoMaps[size_t(m.albedoMap)];
                if(wave_studio::compressedAtlas(sampling_.pathOptions)) {
                    if(hasGlobalTexture || sampling_.mipmaps || sampling_.lodSession || sampling_.detailLod)
                        throw std::runtime_error("NTC needs material-local level-zero atlases");
                    gpu.textureOffset=uint32_t(textureTexels.size());
                    gpu.textureWidth=image.width;
                    gpu.textureHeight=image.height;
                    const bool rgb8=wave_studio::qualityAtlas();
                    const bool vectorMap=wave_studio::glassOnly(scene.materials,m.albedoMap);
                    if(vectorMap) std::cerr<<"studio_vector_layer=1\n";
                    if(vectorMap) gpu.emission[3]=-2.f;
                    const size_t stride=rgb8 ? 4 : 2;
                    textureTexels.resize(textureTexels.size()+(image.pixels.size()*stride+15)/16);
                    auto dst=reinterpret_cast<unsigned char*>(textureTexels.data()+gpu.textureOffset);
                    for(auto& c:image.pixels) {
                        uint32_t z=rgb8 ? wave_studio::atlasRGB8(float(c.x),float(c.y),float(c.z))
                                        : vectorMap ? wave_studio::glassLatent(float(c.x),float(c.y),float(c.z))
                                        : wave_studio::latent(float(c.x),float(c.y),float(c.z));
                        std::memcpy(dst,&z,stride);
                        dst+=stride;
                    }
                } else appendTexture(image.pixels, image.width, image.height, gpu);
                appendMips(image.mips, image.mipSize);
            } else if (hasGlobalTexture && m.kind != Kind::GGX) {
                gpu.textureOffset = globalTexture.textureOffset;
                gpu.textureWidth = globalTexture.textureWidth;
                gpu.textureHeight = globalTexture.textureHeight;
            }
            materials.push_back(gpu);
        }
        // Binding 13 stores four vec4s per procedural closure. The photometry
        // slot is free on non-emissive surfaces; offset zero means no graph.
        if(sampling_.nodeFile) {
            std::ifstream graph(sampling_.nodeFile);
            std::string tag;
            const auto nodeCode=readSpirv(shaderPath);
            if(!(graph>>tag) || (tag!="room_nodes_1" && tag!="room_nodes_2") || !hasSpecId(nodeCode,96))
                throw std::runtime_error("invalid room graph or missing node shader");
            const bool extended=tag=="room_nodes_2";
            roomQueue_=hasSpecId(nodeCode,98);
            roomDiagnostic_=hasSpecId(nodeCode,99);
            roomLobes_=roomDiagnostic_ && hasSpecId(nodeCode,100);
            if(roomDiagnostic_) {
                if(roomQueue_ || !sampling_.resolve || sampling_.ssaa!=1 || !sampling_.gpuMean ||
                   sampling_.timingReference || sampling_.cudaFilter || sampling_.quickFilter)
                    throw std::runtime_error("room diagnostics require unpaired --gpu-mean --ssaa 1 and --room-resolve <shader> box without compact queue");
                if(pixelCount_>deviceStorageRange/(16*resolvePlanes()) || pixelCount_>UINT32_MAX/resolvePlanes())
                    throw std::runtime_error("room diagnostic planes exceed storage range");
            }
            referenceRoomQueue_=sampling_.timingReference && hasSpecId(readSpirv(sampling_.timingReference),98);
            if((roomQueue_ || referenceRoomQueue_) && !sampling_.gpuMean)
                throw std::runtime_error("room stream compaction requires GPU mean");
            std::array<std::array<float,4>,4> portals{};
            if(extended) {
                for(auto& row:portals) for(auto& v:row)
                    if(!(graph>>v) || !std::isfinite(v)) throw std::runtime_error("invalid room openings");
            }
            while(graph>>tag) {
                const bool point=extended && tag=="point_radial";
                const bool shade=extended && tag=="lamp_shade";
                if((point || shade) && !(graph>>tag))
                    throw std::runtime_error("missing luminaire material");
                const bool cameraHidden=extended && tag=="camera_hidden";
                if(cameraHidden && !(graph>>tag))
                    throw std::runtime_error("camera_hidden requires a light material");
                auto it=std::find(scene.materialNames.begin(),scene.materialNames.end(),tag);
                if(it==scene.materialNames.end()) throw std::runtime_error("unknown node material "+tag);
                auto& m=materials.at(size_t(it-scene.materialNames.begin()));
                if(shade) {
                    if(m.kind!=2) throw std::runtime_error("lamp shade requires unlit material");
                    m.diffusionUm=UINT32_MAX-1;
                    continue;
                }
                if(point) {
                    float v[8];
                    for(float& f:v)
                        if(!(graph>>f) || !std::isfinite(f)) throw std::runtime_error("invalid radial point");
                    if(m.kind!=1 || v[3]<=0 || v[4]<0 || std::min({v[5],v[6],v[7]})<0)
                        throw std::runtime_error("invalid point source");
                    const auto id=size_t(it-scene.materialNames.begin());
                    GpuLightInfo* match=nullptr;
                    float best=.25f*.25f;
                    for(auto& l:lights_) {
                        if(scene.primitives[l.meta[0]].material!=id || l.normal[3]!=0 || l.meta[3]) continue;
                        float dist=0;
                        for(int c=0;c<3;c++) {
                            float d=v[c]-l.positionArea[c];
                            dist+=d*d;
                        }
                        if(dist<best) {best=dist;match=&l;}
                    }
                    if(!match) throw std::runtime_error("missing nearby point proxy");
                    for(int c=0;c<3;c++) {
                        if(m.coeff[3]!=0 && m.coeff[c]!=v[5+c]) throw std::runtime_error("point material has inconsistent power");
                        m.coeff[c]=v[5+c];
                        match->axis[c]=v[c];
                    }
                    m.coeff[3]=1;
                    match->normal[3]=v[3];
                    match->axis[3]=v[4];
                    match->emission[3]=float(id);
                    continue;
                }
                if(cameraHidden) {
                    // Emissive proxy geometry has no fabric diffusion radius.
                    if(m.kind!=1 || m.diffusionUm!=0)
                        throw std::runtime_error("camera_hidden requires a distinct light material");
                    m.diffusionUm=UINT32_MAX;
                    continue;
                }
                if(m.reserved[0]) throw std::runtime_error("duplicate room material");
                if(m.kind==4 && tag=="windowPane") {
                    m.reserved[0]=UINT32_MAX;
                    continue;
                }
                if(m.kind!=0 && m.kind!=5) throw std::runtime_error("unsupported procedural closure");
                m.reserved[0]=uint32_t(textureTexels.size()+1);
                // V2 appends two control vectors, a 256-entry color/roughness
                // table and optionally a 128x128 UV scalar field.
                size_t count=extended ? 262 : 4;
                for(size_t k=0;k<count;++k) {
                    std::array<float,4> t{};
                    for(auto& v:t) if(!(graph>>v) || !std::isfinite(v) || std::abs(v)>10000)
                        throw std::runtime_error("invalid room graph parameter");
                    if(k==4 && t[3]>0.5f) count+=128*128;
                    textureTexels.push_back(t);
                }
                if(!extended) textureTexels.push_back({0,0,0,0});
            }
            if(extended && (hasSpecId(nodeCode,97) ||
               (sampling_.timingReference && hasSpecId(readSpirv(sampling_.timingReference),97)))) {
                const auto start=std::chrono::steady_clock::now();
                size_t pixels=0;
                for(const auto& m:materials) {
                    if(m.finish!=1 || m.reserved[1]!=0 || m.kind!=5 || !m.reserved[0] ||
                       std::min(m.textureWidth,m.textureHeight)<2 ||
                       textureTexels[m.reserved[0]+3][1]<=0.f) continue;
                    bakeGrain(m,textureTexels);
                    pixels+=size_t(m.textureWidth)*m.textureHeight;
                }
                std::cout<<"grain_texels="<<pixels<<" grain_precompute_ms="
                         <<std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count()<<'\n';
            }
            textureTexels.insert(textureTexels.end(),portals.begin(),portals.end());
        }
        if (textureTexels.empty()) textureTexels.push_back({1, 1, 1, 1});
        VkDeviceSize textureBytes = VkDeviceSize(textureTexels.size()) * sizeof(textureTexels[0]);
        if(sampling_.pathOptions&2048u) std::cerr<<"studio_texel_buffer_bytes="<<textureBytes<<"\n";
        if (textureBytes > deviceStorageRange)
            throw std::runtime_error("combined albedo and environment textures exceed this device's maxStorageBufferRange");
        textureBuffer_ = makeBuffer(physical_, device_, textureBytes,
            VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_SRC_BIT, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, true);
        std::memcpy(textureBuffer_.mapped, textureTexels.data(), size_t(textureBytes));
        if((sampling_.pathOptions==2u || ((sampling_.pathOptions&2048u) && !sampling_.studioSM && !sampling_.studioClusters &&
            !sampling_.studioPartition && !sampling_.studioBallot && !sampling_.studioWave &&
            std::string_view(wave_studio::suffix(sampling_.pathOptions))==".wave.qualityglass" &&
            wave_studio::qualityAtlas() && std::getenv("RT_STUDIO_GLASS"))) &&
           sampling_.packedVertices && sampling_.rayOnly && sampling_.localScene && !sampling_.interactive)
            if(auto path=std::getenv("RT_VT_FILE")) setupPages(path,textureBytes,deviceStorageRange,textureTexels.data());
        materialBuffer_ = makeBuffer(physical_, device_, sizeof(GpuMaterial) * materials.size(),
            VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_SRC_BIT, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, true);
        std::memcpy(materialBuffer_.mapped, materials.data(), sizeof(GpuMaterial) * materials.size());

        std::vector<GpuTriangleInfo> triangleInfo;
        ShadowCandidates shadowCandidates;
        rt::PackedRecords packedInfo;
        if(!sampling_.packedVertices && !sampling_.lodSession && !(sampling_.detailLod&1u))
            packedInfo.read(scene,"faces-vk-1",sampling_.mipmaps,triangleInfo,vertices.size()/3);
        if(packedInfo.hit) shadowCandidates.fused=false;
        if(!packedInfo.hit) {
        triangleInfo.reserve(vertices.size() / 3);
        for (size_t primitiveId = 0; primitiveId < scene.primitives.size(); ++primitiveId) {
            const Primitive& p = scene.primitives[primitiveId];
            if(shadowCandidates.fused) shadowCandidates.visit(scene,unsigned(primitiveId));
            const Vec normal = unit(cross(p.u, p.v));
            const uint32_t triangles = p.shape == Shape::Quad ? 2u : 1u;
            for (uint32_t tri = 0; tri < triangles; ++tri) {
                GpuTriangleInfo info{};
                std::fill(info.neighbors, info.neighbors + 3, kMissId);
                info.ids[0] = uint32_t(primitiveId);
                info.ids[1] = uint32_t(p.material);
                info.normal[3] = float(p.area());
                if (sampling_.mipmaps) {
                    const double twiceArea = length(cross(p.u, p.v));
                    for (int axis = 0; axis < 2; ++axis) {
                        const float density = twiceArea > 0 ?
                            float(length(p.v * p.uvU[axis] - p.u * p.uvV[axis]) / twiceArea) : 0.f;
                        std::memcpy(&info.ids[2 + axis], &density, sizeof(density));
                    }
                }
                info.normal[0] = float(normal.x); info.normal[1] = float(normal.y); info.normal[2] = float(normal.z);
                const size_t vertexBase = triangleInfo.size() * 3;
                // UV density is nonnegative. Its sign marks almost planar shading.
                if(sampling_.lodSession || (sampling_.detailLod&1u)) {
                    bool flat=true;
                    for(size_t j=0;j<3;++j) {
                        const auto& n=vertices[vertexBase+j].shadingNormal;
                        flat &= n[0]*normal.x+n[1]*normal.y+n[2]*normal.z > .99999;
                    }
                    if(flat) info.ids[2]|=0x80000000u;
                }
                if(sampling_.packedVertices && compactTrianglePositions_) {
                    // Cache material class in the unused fourth adjacency lane.
                    info.neighbors[3]=materials[info.ids[1]].kind+1u;
                }
                float* points[3] = {info.a, info.b, info.c};
                for (size_t vertex = 0; vertex < 3; ++vertex)
                    std::copy(vertices[vertexBase + vertex].position,
                              vertices[vertexBase + vertex].position + 3, points[vertex]);
                triangleInfo.push_back(info);
            }
        }
        packedInfo.save(triangleInfo);
        }
        if (triangleInfo.size() != vertices.size() / 3)
            throw std::runtime_error("triangle metadata does not match G-buffer geometry");
        // The first triangle has vertices p, p+u, p+v for both supported shapes.
        if (sampling_.areaSamples > 1 || sampling_.pathWave) {
            for (auto& light : lights_) {
                const auto first = std::lower_bound(triangleInfo.begin(), triangleInfo.end(), light.meta[0],
                    [](const GpuTriangleInfo& t, uint32_t id) { return t.ids[0] < id; });
                if (first == triangleInfo.end() || first->ids[0] != light.meta[0])
                    throw std::runtime_error("area light missing from triangle buffer");
                light.meta[1] = uint32_t(first - triangleInfo.begin());
            }
        }
        if((sampling_.filmShift || sampling_.stereo) && (!sampling_.roomOpenings || !sampling_.specializeScene ||
           sampling_.frames<2 || sampling_.filmPair || sampling_.adaptiveError || sampling_.pathWave ||
           sampling_.materialWave || sampling_.overlap || sampling_.materialSer || sampling_.giSave ||
           sampling_.events || transportCount_ || scene.aperture!=0 || pathFlags()!=1))
            throw std::runtime_error("film steps require static pinhole room openings and at least two frames");
        uint32_t radius=0;
        if(sampling_.ticketPhase>=5 || sampling_.roomBound || sampling_.roomOpaque || sampling_.spatialLeaf) {
            if(!sampling_.roomPanels || !sampling_.roomOpenings || !sampling_.stereo ||
               sampling_.fixedPrimary || sampling_.instanceTriangles || !sampling_.specializeScene)
                throw std::runtime_error("room AS experiments require static uninstanced stereo openings");
            if(sampling_.roomBound || sampling_.ticketPhase>=5) {
                double r2=0;
                for(const auto& v:vertices) {
                    double d=0;
                    for(int k=0;k<3;++k) d+=double(v.position[k])*v.position[k];
                    if(!(d<1.e8)) throw std::runtime_error("invalid room radius");
                    r2=std::max(r2,d);
                }
                radius=uint32_t(std::ceil(std::sqrt(r2)))+1;
                std::cout<<"room_radius="<<radius<<"\n";
            }
        }
        if(sampling_.roomPanels) {
            if(!sampling_.rayOnly || sampling_.nodeFile || sampling_.interactive || sampling_.history ||
               sampling_.previousCamera || sampling_.gpuMean || sampling_.average || mixDir_ || emitVisibility_ ||
               sampling_.bounces!=1 || sampling_.areaSamples!=2 || lights_.size()>16)
                throw std::runtime_error("room panels require a fixed full-ray preview");
            auto start=pso::Clock::now();
            auto count=sampling_.roomOpenings ? room_panels::openings(vertices,lights_) : room_panels::select(vertices,lights_,float(scene.eye.x));
            std::cout<<"room_panels="<<count<<" panel_build_ms="
                     <<std::chrono::duration<double,std::milli>(pso::Clock::now()-start).count()<<'\n';
        }
        // Triangle indices and optional panel metadata are resolved after the
        // learned-tree tail is built. Preserve those updates in every mode.
        std::copy(lights_.begin(),lights_.end(),packedLights.begin());
        if(lightBytes) std::memcpy(lightBuffer_.mapped, packedLights.data(), size_t(lightBytes));
        if(hotBins) {
            if(materials.size()!=scene.materials.size()) throw std::runtime_error("Unexpected material count");
            auto* bins=static_cast<uint32_t*>(lightBuffer_.mapped)+lightBytes/4;
            std::fill_n(bins,(lightBufferBytes-lightBytes)/4,0u);
            for(size_t i=0;i<materials.size();++i) {
                const auto& m=materials[i];
                bins[i]=m.kind==5u ? (m.finish==2u ? 2u : 1u) : m.kind==0u ? 0u : 3u;
            }
        }
        if(sampling_.localScene && lightBufferBytes)
            uploads_.promote(physical_,device_,lightBuffer_,lightBufferBytes,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);
        if(sampling_.connections) {
            auto masks=room_connections::build(scene,scene.lights);
            for(auto& tri:triangleInfo)
                tri.neighbors[3]=(tri.neighbors[3]&255u)|(masks.at(tri.ids[0])<<8);
        }
        struct EdgeOwner { size_t triangle, edge, opposite; };
        std::map<std::array<uint32_t, 6>, EdgeOwner> edgeOwners;
        const size_t edgeCorners[3][2] = {{1, 2}, {2, 0}, {0, 1}};
        auto vertexKey = [](const Vertex& vertex) {
            std::array<uint32_t, 3> key{};
            for (size_t axis = 0; axis < 3; ++axis) {
                float coordinate = vertex.position[axis] == 0.0f ? 0.0f : vertex.position[axis];
                std::memcpy(&key[axis], &coordinate, sizeof(coordinate));
            }
            return key;
        };
        // Studio Wavefront traces all primaries and never consults raster
        // adjacency. Preserve manifold checks whenever explicitly requested.
        if(sampling_.studio.empty() || !sampling_.ambiguousEdges)
        for (size_t triangle = 0; triangle < triangleInfo.size(); ++triangle) {
            for (size_t edge = 0; edge < 3; ++edge) {
                auto a = vertexKey(vertices[triangle * 3 + edgeCorners[edge][0]]);
                auto b = vertexKey(vertices[triangle * 3 + edgeCorners[edge][1]]);
                if (b < a) std::swap(a, b);
                std::array<uint32_t, 6> key{a[0], a[1], a[2], b[0], b[1], b[2]};
                const auto [owner, inserted] = edgeOwners.emplace(key, EdgeOwner{triangle, edge, 0});
                if (!inserted) {
                    const auto [otherTriangle, otherEdge, opposite] = owner->second;
                    if (otherTriangle == SIZE_MAX) continue;
                    auto& neighbor = triangleInfo[otherTriangle].neighbors[otherEdge];
                    if (neighbor != kMissId) {
                        if (!sampling_.ambiguousEdges)
                            throw std::runtime_error("direct-shadow edge fallback requires manifold triangle edges");
                        // No unique opposite face. Remove the first pair too.
                        triangleInfo[neighbor].neighbors[opposite] = kMissId;
                        neighbor = kMissId;
                        owner->second.triangle = SIZE_MAX;
                        continue;
                    }
                    owner->second.opposite = edge;
                    triangleInfo[triangle].neighbors[edge] = uint32_t(otherTriangle);
                    triangleInfo[otherTriangle].neighbors[otherEdge] = uint32_t(triangle);
                }
            }
        }
        auto plan = vkpreview::planInstances(vertices, sampling_.instanceTriangles);
        // Two immutable triangle suffixes, one per pose, with a shared static prefix.
        std::vector<wave_studio::FiberFrame> fiberFrames;
        if(uint32_t n=sampling_.poseTriangles) {
            if(plan.meshes.size()!=1 || triangleInfo.size()>=0x1000000u || 2ull*n>=triangleInfo.size())
                throw std::runtime_error("Invalid two-pose triangle ranges");
            uint32_t base=uint32_t(triangleInfo.size())-2*n;
            plan.meshes={{0,base},{base,n},{base+n,n}};
            plan.instances={{0,0,{}},{base,1,{}},{base+n,2,{}}};
        }
        if((sampling_.pathOptions&2048u) && wave_studio::hasStrandSuffix(triangleInfo,materials,
            [](const auto& m){return m.finish==4u;},[](const auto& q){return q.ids[1];})) {
            if(sampling_.spatialLeaf || sampling_.instanceTriangles || compactTrianglePositions_ || sampling_.roomCompact)
                throw std::runtime_error("native strands require full flat studio metadata");
            uint32_t split=uint32_t(triangleInfo.size());
            while(split && materials[triangleInfo[split-1].ids[1]].finish==4u) --split;
            if(!split || split>=0xffffffu || split==triangleInfo.size())
                throw std::runtime_error("expected native strand suffix");
            uint32_t count=uint32_t(triangleInfo.size())-split;
            plan.meshes.front().count=split;
            // ids.z is spare for native strands. Match the pre-sort DXR ordinal.
            for(uint32_t j=0;j<count;++j) triangleInfo[split+j].ids[2]=split+j;
            auto strandSizes=wave_studio::strandBatches(triangleInfo.begin()+split,triangleInfo.end(),
                [](const GpuTriangleInfo& f,int k){return .5*(double(f.a[k])+f.c[k]);});
            fiberFrames=wave_studio::orientStrands(triangleInfo.begin()+split,strandSizes,
                [](const GpuTriangleInfo& f){return wave_studio::FiberVec{f.c[0]-f.a[0],f.c[1]-f.a[1],f.c[2]-f.a[2]};},
                [](const GpuTriangleInfo& f,int k){return .5*(double(f.a[k])+f.c[k]);});
            size_t frameIndex=0;
            std::cerr<<"fiber_instance_base=1\n";
            std::cerr<<"fiber_rotations="<<fiberFrames.size()<<"\n";
            if(wave_studio::compareFibers()) {
                plan.instances.push_back({split,1,{}});
                plan.meshes.push_back({split,count});
            }
            uint32_t offset=split;
            for(auto batch:strandSizes) {
                plan.instances.push_back({offset,uint32_t(plan.meshes.size()),{}});
                plan.meshes.push_back({offset,batch});
                offset+=batch;
            }
            std::cerr<<"fiber_blas="<<strandSizes.size()<<"\n";
            const bool cachedAxis=wave_studio::fastFiber();
            fiberBoxes_=makeBuffer(physical_,device_,count*sizeof(VkAabbPositionsKHR),
                VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR,
                VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,true,true);
            auto boxes=static_cast<VkAabbPositionsKHR*>(fiberBoxes_.mapped);
            for(uint32_t j=0;j<count;++j) {
                auto& q=triangleInfo[split+j];
                float u[3],v[3];
                for(int k=0;k<3;++k) {u[k]=q.b[k]-q.a[k]; v[k]=q.c[k]-q.a[k];}
                if(cachedAxis) q.normal[3]=wave_studio::fiberAxis(v,q.normal);
                if(sampling_.preFiber) q.normal[0]=wave_studio::fiberRadius2(u);
                if(!fiberFrames.empty() && j>=fiberFrames[frameIndex].end) ++frameIndex;
                auto b=fiberFrames.empty()?rt::fiberBounds(q.a,u,v):fiberFrames[frameIndex].bounds(q.a,u,v);
                boxes[j]={b[0],b[1],b[2],b[3],b[4],b[5]};
            }
            std::cerr<<"studio_aabbs="<<count<<"\n";
        }
        const bool identityIndex=sampling_.pathWave && !sampling_.spatialLeaf && std::getenv("RT_IDENTITY_INDEX");
        if(identityIndex) {
            spatialIndices_=makeBuffer(physical_,device_,vertices.size()*sizeof(uint32_t),
                VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR,
                VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,true,true);
            auto* indices=static_cast<uint32_t*>(spatialIndices_.mapped);
            for(size_t j=0;j<vertices.size();++j) indices[j]=uint32_t(j);
        }
        if(sampling_.minimizeOverlap && !sampling_.spatialLeaf)
            throw std::runtime_error("overlap splitting requires spatial BLAS");
        if(sampling_.spatialLeaf) {
            if(!compactTrianglePositions_ || sampling_.connections || sampling_.beam ||
               triangleInfo.size()>=0x1000000 || triangleInfo.size()*3!=vertices.size())
                throw std::runtime_error("invalid spatial room topology");
            auto start=pso::Clock::now();
            auto order=vkpreview::spatialOrder(vertices,sampling_.spatialLeaf,plan,sampling_.minimizeOverlap);
            spatialIndices_=makeBuffer(physical_,device_,vertices.size()*sizeof(uint32_t),
                VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR,
                VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,true,true);
            auto dst=static_cast<uint32_t*>(spatialIndices_.mapped);
            for(size_t i=0;i<order.size();++i) {
                triangleInfo[i].neighbors[3]=(triangleInfo[i].neighbors[3]&255u)|(order[i]<<8);
                for(unsigned j=0;j<3;++j) *dst++=3*order[i]+j;
            }
            std::cout<<"spatial_ms="<<std::chrono::duration<double,std::milli>(pso::Clock::now()-start).count()<<"\n";
            std::cout<<"overlap_volume="<<vkpreview::overlapVolume(vertices,order,plan)<<"\n";
        }
        std::future<void> streamJob;
        if (compactTrianglePositions_) {
            std::vector<GpuTriangleInfoCompact> compact;
            compact.reserve(triangleInfo.size());
            for (const GpuTriangleInfo& source : triangleInfo) {
                GpuTriangleInfoCompact target{};
                std::copy(std::begin(source.ids), std::end(source.ids), std::begin(target.ids));
                std::copy(std::begin(source.normal), std::end(source.normal), std::begin(target.normal));
                std::copy(std::begin(source.neighbors), std::end(source.neighbors), std::begin(target.neighbors));
                compact.push_back(target);
            }
            triangleMetadataBytes_ = sizeof(GpuTriangleInfoCompact) * compact.size();
            triangleInfoBuffer_ = makeBuffer(physical_, device_, triangleMetadataBytes_,
                VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_SRC_BIT, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, true);
            std::memcpy(triangleInfoBuffer_.mapped, compact.data(), size_t(triangleMetadataBytes_));
        } else {
            triangleMetadataBytes_ = sizeof(GpuTriangleInfo) * triangleInfo.size();
            triangleInfoBuffer_ = makeBuffer(physical_, device_, triangleMetadataBytes_,
                VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_SRC_BIT, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, true);
            if((!sampling_.studio.empty() || std::getenv("RT_GPU_BINARY")) && std::getenv("RT_STUDIO_STREAM"))
                streamJob=rt::streamRecords("vk-faces-v1",triangleInfoBuffer_.mapped,triangleInfo.data(),size_t(triangleMetadataBytes_));
            else std::memcpy(triangleInfoBuffer_.mapped, triangleInfo.data(), size_t(triangleMetadataBytes_));
        }
        if(sampling_.localScene) {
            Buffer* sources[]={&materialBuffer_,&triangleInfoBuffer_,&textureBuffer_};
            const VkDeviceSize sizes[]={materials.size()*sizeof(GpuMaterial),triangleMetadataBytes_,textureBytes};
            if(vtHost_.buffer) {
                uploads_.promote(physical_,device_,textureBuffer_,textureBytes,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT|VK_BUFFER_USAGE_TRANSFER_SRC_BIT);
                uploads_.promote(physical_,device_,materialBuffer_,sizes[0],VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);
                uploads_.promote(physical_,device_,triangleInfoBuffer_,sizes[1],VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);
            } else if(sampling_.coldTextures || !std::getenv("RT_SCENE_POOL") || !uploads_.pack(physical_,device_,sources,sizes)) {
                if(!sampling_.coldTextures) uploads_.promote(physical_,device_,textureBuffer_,textureBytes,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);
                uploads_.promote(physical_,device_,materialBuffer_,materials.size()*sizeof(GpuMaterial),VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);
                uploads_.promote(physical_,device_,triangleInfoBuffer_,triangleMetadataBytes_,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);
            }
        }

        VkDeviceSize scratchSize = 0;
        scratchAlignment_ = 128;
        VkPhysicalDeviceAccelerationStructurePropertiesKHR asProperties{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_PROPERTIES_KHR};
        VkPhysicalDeviceProperties2 properties{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
        properties.pNext = &asProperties;
        vkGetPhysicalDeviceProperties2(physical_, &properties);
        scratchAlignment_ = asProperties.minAccelerationStructureScratchOffsetAlignment;

        if (plan.instances.size() > asProperties.maxInstanceCount)
            throw std::runtime_error("instance count exceeds device limit");
        // Only instance zero needs a new address after compacting the triangle BLAS.
        const bool strandPair=(sampling_.pathOptions&2048u) && plan.meshes.size()>=2 &&
            plan.instances.size()==plan.meshes.size() && plan.instances[0].mesh==0 &&
            std::none_of(plan.instances.begin()+1,plan.instances.end(),[](const auto& inst){return inst.mesh==0;});
        if(std::getenv("RT_AS_PACK") && sampling_.pathWave && !sampling_.transfer && !sampling_.interactive &&
           !sampling_.studioClusters && !sampling_.roomLean && !std::getenv("RT_STUDIO_CACHE") &&
           (strandPair || (plan.meshes.size()==1 && plan.instances.size()==1))) sampling_.roomCompact=true;
        meshes_.resize(plan.meshes.size());
        uint32_t builtTriangles = 0;
        for (size_t i = 0; i < meshes_.size(); ++i) {
            auto& mesh = meshes_[i];
            const auto range = plan.meshes[i];
            builtTriangles += range.count;
            mesh.geometry = {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_KHR};
            mesh.geometry.geometryType = VK_GEOMETRY_TYPE_TRIANGLES_KHR;
            if(sampling_.roomOpaque) mesh.geometry.flags=VK_GEOMETRY_OPAQUE_BIT_KHR;
            auto& geometry = mesh.geometry.geometry.triangles;
            geometry.sType = VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_TRIANGLES_DATA_KHR;
            geometry.vertexFormat = VK_FORMAT_R32G32B32_SFLOAT;
            geometry.vertexData.deviceAddress = bufferAddress(vertexBuffer.buffer) + VkDeviceSize(range.first)*3*sampling_.vertexStride();
            geometry.vertexStride = sampling_.vertexStride();
            geometry.maxVertex = range.count*3 - 1;
            geometry.indexType = VK_INDEX_TYPE_NONE_KHR;
            if(sampling_.spatialLeaf || identityIndex) {
                geometry.vertexData.deviceAddress=bufferAddress(vertexBuffer.buffer);
                geometry.maxVertex=uint32_t(vertices.size()-1);
                geometry.indexType=VK_INDEX_TYPE_UINT32;
                geometry.indexData.deviceAddress=bufferAddress(spatialIndices_.buffer)+VkDeviceSize(range.first)*12;
            }
            if(fiberBoxes_.buffer && i>=1) {
                mesh.geometry.geometryType=VK_GEOMETRY_TYPE_AABBS_KHR;
                mesh.geometry.flags|=VK_GEOMETRY_NO_DUPLICATE_ANY_HIT_INVOCATION_BIT_KHR;
                auto& aabb=mesh.geometry.geometry.aabbs;
                aabb={VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_AABBS_DATA_KHR};
                aabb.data.deviceAddress=bufferAddress(fiberBoxes_.buffer)+VkDeviceSize(range.first-plan.meshes.front().count)*sizeof(VkAabbPositionsKHR);
                aabb.stride=sizeof(VkAabbPositionsKHR);
                builtTriangles-=range.count;
            }
            mesh.build = {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_GEOMETRY_INFO_KHR};
            mesh.build.type = VK_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL_KHR;
            mesh.build.flags = VK_BUILD_ACCELERATION_STRUCTURE_PREFER_FAST_TRACE_BIT_KHR
                | (positionFetch_ ? VK_BUILD_ACCELERATION_STRUCTURE_ALLOW_DATA_ACCESS_BIT_KHR : 0);
            if(!i && sampling_.roomCompact) mesh.build.flags |= VK_BUILD_ACCELERATION_STRUCTURE_ALLOW_COMPACTION_BIT_KHR;
            if(sampling_.roomLean) mesh.build.flags |= VK_BUILD_ACCELERATION_STRUCTURE_LOW_MEMORY_BIT_KHR;
            mesh.build.mode = VK_BUILD_ACCELERATION_STRUCTURE_MODE_BUILD_KHR;
            mesh.build.geometryCount = 1;
            mesh.build.pGeometries = &mesh.geometry;
            mesh.range.primitiveCount = range.count;
#ifdef VK_NV_cluster_acceleration_structure
            if(!i && sampling_.studioClusters) {
                sampling_.studioClusters=prepareClusters(geometry.vertexData.deviceAddress,range.count,scratchSize);
                if(sampling_.studioClusters) continue;
            }
#endif
            createAccelerationStructure(mesh.build.type, mesh.build, range.count,
                                        mesh.handle, mesh.storage, scratchSize);
            if(!i) compactSourceBytes_=asStorageBytes_;
        }
        blasBytes_=asStorageBytes_;
        if(!sampling_.studioClusters) prepareStudioCache(vertices);
        if(streamJob.valid()) streamJob.get();
        if(sampling_.roomCompact && !strandPair && (meshes_.size()!=1 || plan.instances.size()!=1))
            throw std::runtime_error("compact room requires one BLAS and instance");
        std::vector<VkAccelerationStructureInstanceKHR> instances(plan.instances.size());
        for (size_t i = 0; i < instances.size(); ++i) {
            auto& instance = instances[i];
            const auto& source = plan.instances[i];
            for (int axis = 0; axis < 3; ++axis) {
                instance.transform.matrix[axis][axis] = 1.0f;
                instance.transform.matrix[axis][3] = source.offset[axis];
            }
            if(!fiberFrames.empty() && i)
                std::memcpy(instance.transform.matrix,fiberFrames.at(i-1).m,sizeof(instance.transform.matrix));
            instance.instanceCustomIndex = source.base;
            instance.mask = sampling_.poseTriangles && i ? uint32_t(i) : 0xff;
            if(strandPair && i && wave_studio::compareFibers()) instance.mask=i==1?1:2;
            if(strandPair && i && wave_studio::diagnostic("hair")) instance.mask=0;
            instance.flags = VK_GEOMETRY_INSTANCE_TRIANGLE_FACING_CULL_DISABLE_BIT_KHR;
            VkAccelerationStructureDeviceAddressInfoKHR address{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_DEVICE_ADDRESS_INFO_KHR};
            address.accelerationStructure = meshes_[source.mesh].handle;
#ifdef VK_NV_cluster_acceleration_structure
            if(sampling_.studioClusters && source.mesh==0) instance.accelerationStructureReference=clusters_.blas;
            else
#endif
            instance.accelerationStructureReference = getASAddress_(device_, &address);
        }
        std::cout << "blas_count=" << meshes_.size() << " tlas_instances=" << instances.size()
                  << " built_triangles=" << builtTriangles << " scene_triangles=" << vertices.size()/3 << "\n";
        const VkDeviceSize instanceBytes = instances.size() * sizeof(instances[0]);
        instanceBuffer_ = makeBuffer(physical_, device_, instanceBytes,
            VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR,
            VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, true, true);
        std::memcpy(instanceBuffer_.mapped, instances.data(), size_t(instanceBytes));
        tlasGeometry_ = {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_KHR};
        tlasGeometry_.geometryType = VK_GEOMETRY_TYPE_INSTANCES_KHR;
        tlasGeometry_.geometry.instances.sType = VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_INSTANCES_DATA_KHR;
        tlasGeometry_.geometry.instances.arrayOfPointers = VK_FALSE;
        tlasGeometry_.geometry.instances.data.deviceAddress = bufferAddress(instanceBuffer_.buffer);
        tlasBuild_ = {VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_GEOMETRY_INFO_KHR};
        tlasBuild_.type = VK_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL_KHR;
        tlasBuild_.flags = VK_BUILD_ACCELERATION_STRUCTURE_PREFER_FAST_TRACE_BIT_KHR
            | (positionFetch_ ? VK_BUILD_ACCELERATION_STRUCTURE_ALLOW_DATA_ACCESS_BIT_KHR : 0);
        tlasBuild_.mode = VK_BUILD_ACCELERATION_STRUCTURE_MODE_BUILD_KHR;
        tlasBuild_.geometryCount = 1;
        tlasBuild_.pGeometries = &tlasGeometry_;
        tlasRange_.primitiveCount = uint32_t(instances.size());
        createAccelerationStructure(VK_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL_KHR,
                                    tlasBuild_, tlasRange_.primitiveCount, tlas_, tlasStorage_, scratchSize);
        // Offline Wavefront has no live path state during the initial AS build.
        // Restrict reuse to the ordinary queue and its native hair counterpart.
        const auto flags=sampling_.pathOptions & ~4096u;
        reuseWaveScratch_=sampling_.pathWave && !sampling_.interactive &&
            (flags==2u || flags==(2048u|512u|16u)) && !std::getenv("RT_GRID_WAVE") &&
            std::getenv("RT_RETIRE_SCRATCH");
        auto allocateScratch=[&] {
            scratch_=makeBuffer(physical_,device_,scratchSize+scratchAlignment_,
                VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,false,true);
        };
        if(!reuseWaveScratch_) allocateScratch();

        gbufferImages_[0] = gbuffer.images[0].image;
        gbufferImages_[1] = gbuffer.images[1].image;
        gbufferImages_[3] = gbuffer.images[3].image;
        gbufferImages_[4] = gbuffer.images[4].image;
        gbufferImages_[5] = gbuffer.images[5].image;
        gbufferImages_[6] = gbuffer.images[6].image;
        const unsigned slots = sampling_.overlap ? 2 : 1;
        for (unsigned i=0; i<slots; ++i) {
            frames_[i].image = makeImage(physical_, device_, width_, height_, VK_FORMAT_R32G32B32A32_SFLOAT,
                VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT, VK_IMAGE_ASPECT_COLOR_BIT,
                sampling_.copyQueue ? sampling_.families : nullptr);
            const VkDeviceSize readPixels=sampling_.resolve ? VkDeviceSize(filmWidth())*filmHeight() : pixelCount_;
#ifdef _WIN32
            if(sampling_.interactive && !sampling_.history && !sampling_.resolve && std::getenv("RT_STUDIO_CUDA_FILM")) {
                if(slots!=1 || sampling_.copyQueue) throw std::runtime_error("CUDA film requires single Studio queue");
                if(std::getenv("RT_STUDIO_CUDA_RING")) {
                    auto exportHandle=load<PFN_vkGetSemaphoreWin32HandleKHR>("vkGetSemaphoreWin32HandleKHR");
                    VkExportSemaphoreCreateInfo external{VK_STRUCTURE_TYPE_EXPORT_SEMAPHORE_CREATE_INFO};
                    external.handleTypes=VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_WIN32_BIT;
                    VkSemaphoreCreateInfo create{VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
                    create.pNext=&external;
                    for(unsigned j=0;j<2;++j) {
                        vkCheck(vkCreateSemaphore(device_,&create,nullptr,&filmReady_[j]),"create film semaphore");
                        VkSemaphoreGetWin32HandleInfoKHR handle{VK_STRUCTURE_TYPE_SEMAPHORE_GET_WIN32_HANDLE_INFO_KHR};
                        handle.semaphore=filmReady_[j];
                        handle.handleType=VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_WIN32_BIT;
                        vkCheck(exportHandle(device_,&handle,&cudaSync_[j]),"export film semaphore");
                    }
                }
                nativePair_=std::getenv("RT_STUDIO_COMPUTE")!=nullptr;
                frames_[i].staging=makeBuffer(physical_,device_,pixelCount_*(nativePair_ ? 48ull : filmReady_[0] ? 32ull : 16ull),
                    VK_BUFFER_USAGE_TRANSFER_DST_BIT | (std::getenv("RT_STUDIO_COMPUTE") ? VK_BUFFER_USAGE_STORAGE_BUFFER_BIT|VK_BUFFER_USAGE_TRANSFER_SRC_BIT : 0),
                    VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,false,false,&cudaBytes_);
                auto get=reinterpret_cast<PFN_vkGetMemoryWin32HandleKHR>(vkGetDeviceProcAddr(device_,"vkGetMemoryWin32HandleKHR"));
                if(!get) throw std::runtime_error("Win32 memory export unavailable");
                VkMemoryGetWin32HandleInfoKHR info{VK_STRUCTURE_TYPE_MEMORY_GET_WIN32_HANDLE_INFO_KHR};
                info.memory=frames_[i].staging.memory;
                info.handleType=VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_WIN32_BIT;
                vkCheck(get(device_,&info,&cudaFilm_),"export Studio film");
                continue;
            }
#endif
            frames_[i].staging = makeBuffer(physical_, device_, readPixels * 16 * resolvePlanes(),
                VK_BUFFER_USAGE_TRANSFER_DST_BIT, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT |
                (sampling_.studioService ? VK_MEMORY_PROPERTY_HOST_CACHED_BIT : 0), true);
        }
        const VkDeviceSize visibilityBytes = (emitVisibility_ || mixDir_ || transportCount_)
            ? VkDeviceSize(pixelCount_) * bytesPerPixel
            : VkDeviceSize(sizeof(uint32_t) * 4);
        if(sampling_.wideRoom && (!sampling_.stereo || !sampling_.roomOpenings || sampling_.fixedPrimary ||
           sampling_.globalRoom || sampling_.beam || sampling_.connections || sampling_.spatialLeaf ||
           sampling_.liveTune || width_%128 || deviceProperties.limits.maxComputeWorkGroupInvocations<1024 ||
           deviceProperties.limits.maxComputeWorkGroupSize[2]<16))
            throw std::runtime_error("wide room needs 1024 invocations and width divisible by 128");
        if(sampling_.lodSession && width_==1920 && height_==1080) {
            const VkDeviceSize size=lodRequest_.scratchBytes;
            if(size>deviceStorageRange || mixDir_ || transportCount_ || emitVisibility_ || sampling_.tiles ||
               sampling_.varianceGuard || sampling_.screenReuse || sampling_.cacheFlags || sampling_.events)
                throw std::runtime_error("LOD reduction needs exclusive storage");
            visibility_=makeBuffer(physical_,device_,size,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT |
                VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_SRC_BIT,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,false);
            tileReport_=makeBuffer(physical_,device_,lodRequest_.resultBytes,VK_BUFFER_USAGE_TRANSFER_DST_BIT,
                VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,true);
        } else if(sampling_.tiles) {
            uint64_t count=uint64_t((width_+31)/32)*((height_+31)/32);
            if(!sampling_.stereo || !sampling_.roomOpenings || sampling_.fixedPrimary ||
               sampling_.wideRoom || sampling_.globalRoom || sampling_.beam || sampling_.connections ||
               sampling_.spatialLeaf || sampling_.roomBound || sampling_.liveTune || sampling_.resolve ||
               sampling_.samples!=1 || count>deviceProperties.limits.maxComputeWorkGroupCount[0] ||
               deviceProperties.limits.maxComputeWorkGroupInvocations<1024 ||
               deviceProperties.limits.maxComputeWorkGroupSize[2]<16 || 32*(count+1)>deviceStorageRange)
                throw std::runtime_error("unsupported room tile profile");
            if(sampling_.ticketPhase) {
                if(!hasSpecId(readSpirv(shaderPath),113) ||
                   (sampling_.timingReference && std::string(sampling_.timingReference)!=shaderPath))
                    throw std::runtime_error("ticket mode requires roompersist for both stages");
                VkPhysicalDeviceSubgroupProperties subgroup{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_PROPERTIES};
                VkPhysicalDeviceProperties2 props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
                props.pNext=&subgroup;
                vkGetPhysicalDeviceProperties2(physical_,&props);
                if(sampling_.ticketPhase>=4 && subgroup.subgroupSize!=32)
                    throw std::runtime_error("warp tickets require subgroup size 32");
            }
            const VkDeviceSize queueBytes=sampling_.ticketPhase && !sampling_.timingReference ? 32 : 32*(count+1);
            visibility_=makeBuffer(physical_,device_,queueBytes,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT |
                VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT |
                VK_BUFFER_USAGE_TRANSFER_SRC_BIT,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,false);
            tileReport_=makeBuffer(physical_,device_,32,VK_BUFFER_USAGE_TRANSFER_DST_BIT,
                VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,true);
        } else if(sampling_.globalRoom) {
            if(!sampling_.stereo || !sampling_.roomOpenings || sampling_.fixedPrimary ||
               sampling_.samples!=1 || sampling_.beam || sampling_.connections || sampling_.spatialLeaf ||
               sampling_.roomBound || sampling_.liveTune || sampling_.pathWave || sampling_.resolve)
                throw std::runtime_error("global queue requires one uncached room path");
            VkDeviceSize bytes=16+VkDeviceSize(pixelCount_)*48;
            if(bytes>deviceStorageRange) throw std::runtime_error("room queue exceeds storage range");
            visibility_=makeBuffer(physical_,device_,bytes,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT |
                VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,false);
            std::cout<<"global_room_bytes="<<bytes<<"\n";
        } else if(sampling_.beam) {
            auto ids=room_beams::build(scene,sampling_.offsets,vertices.size()/3,[&](size_t k) {
                const float* p=vertices[k].position;
                return Vec{p[0],p[1],p[2]};
            });
            ids.resize((ids.size()+3)/4*4,room_beams::miss);
            visibility_=makeBuffer(physical_,device_,ids.size()*4,
                VK_BUFFER_USAGE_STORAGE_BUFFER_BIT|VK_BUFFER_USAGE_TRANSFER_SRC_BIT,
                VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,true);
            std::memcpy(visibility_.mapped,ids.data(),ids.size()*4);
            uploads_.promote(physical_,device_,visibility_,ids.size()*4,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);
        } else if(sampling_.fixedPrimary) {
            if(pathFlags()!=1 || sampling_.adaptiveError || sampling_.overlap || sampling_.pathWave ||
               sampling_.materialWave || sampling_.materialSer || transportCount_ || sampling_.events ||
               sampling_.filmPair || sampling_.giSave || !sampling_.specializeScene)
                throw std::runtime_error("incompatible fixed primary options");
            VkDeviceSize bytes=VkDeviceSize(pixelCount_)*(sampling_.stereo?32:16);
            if(bytes>deviceStorageRange) throw std::runtime_error("primary hits exceed storage range");
            visibility_=makeBuffer(physical_,device_,bytes,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,false);
            std::cout<<"primary_cache_bytes="<<bytes<<'\n';
        } else if(sampling_.pathWave) {
            VkDeviceSize bytes=sequence_.sparseBytes(pixelCount_)+VkDeviceSize(pixelCount_)*16*(sampling_.pathPlanes()+sequence_.planes)+(sampling_.studio.empty()?0:wave_studio::bytes);
            if(sampling_.pathOptions&2u) {
                if((pixelCount_+63ull)/64>deviceProperties.limits.maxComputeWorkGroupCount[0])
                    throw std::runtime_error("Global path queues exceed dispatch limit");
                bytes+=16ull*3*(sampling_.bounces+1)*sampling_.samples;
                if(std::getenv("RT_GRID_WAVE")) {
                    if(sampling_.pathOptions!=2u || sampling_.samples*(sampling_.bounces+1)>1024)
                        throw std::runtime_error("RT_GRID_WAVE requires plain --path-global and <=1024 sample vertices");
                    bytes+=81920;
                    if(shadowHistoryEnabled(std::getenv("RT_GRID_WAVE"))) bytes+=8ull*pixelCount_;
                    if(std::getenv("RT_SHADOW8")) {
                        if(sampling_.samples*(sampling_.bounces+1)>128) throw std::runtime_error("shadow8 cursor overlap");
                        auto words=shadowEight(scene,false,&shadowCandidates);
                        shadowEightWords_.resize(4*words.size());
                        for(size_t k=0;k<words.size();++k) shadowEightWords_[4*k]=words[k];
                    }
                }
            }
            if(sampling_.studioSM) {
                smOffset_=bytes;
                bytes+=smBytes;
                smReport_=makeBuffer(physical_,device_,smBytes,VK_BUFFER_USAGE_TRANSFER_DST_BIT,
                    VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,true);
            }
            layerBytes_=sequence_.layerBytes(sampling_.pathOptions,pixelCount_,
                sampling_.studio.empty()?0:unsigned(sampling_.studio[0]),sampling_.interactive);
            layerOffset_=bytes;
            bytes+=layerBytes_;
            if(bytes>deviceStorageRange) throw std::runtime_error("Path wave exceeds storage buffer range");
            if(layerBytes_) layerReport_=makeBuffer(physical_,device_,layerBytes_,VK_BUFFER_USAGE_TRANSFER_DST_BIT,
                VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,true);
            if(reuseWaveScratch_ && bytes<scratchSize+scratchAlignment_) {
                reuseWaveScratch_=false;
                allocateScratch();
            }
            if(reuseWaveScratch_ && std::getenv("RT_STUDIO_TIMING"))
                std::cerr<<"studio_reused_scratch="<<scratchSize+scratchAlignment_<<"\n";
            visibility_=makeBuffer(physical_,device_,bytes,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT|VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT|VK_BUFFER_USAGE_TRANSFER_DST_BIT|
                ((sampling_.studioSM || layerBytes_)?VK_BUFFER_USAGE_TRANSFER_SRC_BIT:0),VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,false,reuseWaveScratch_);
        } else if (sampling_.adaptiveError) {
            // Beauty only: binding 8 is free for the per-pixel M2 and convergence flag.
            const VkDeviceSize plane = VkDeviceSize(pixelCount_) * 16;
            const VkDeviceSize bytes = plane + (sampling_.varianceGuard ? plane+16 : 0)
                + (sampling_.cacheFlags==0x00300000u ? ((sampling_.previousCamera || sampling_.giSave) ? 7*plane+64 : 2*plane) : 0)
                + (sampling_.cacheFlags==0x00200000u ? (sampling_.previousCamera ? 5 : 3)*plane : 0)
                + ((sampling_.cacheFlags&0x00400000u) ? 16ull*((width_+3ull)/4)*((height_+3ull)/4) : 0)
                + ((sampling_.cacheFlags&0x01800000u) ? plane : 0)
                + ((sampling_.cacheFlags&0x00800000u) ? std::min<VkDeviceSize>(plane,65536ull*16) : 0)
                + ((sampling_.previousCamera || sampling_.giSave) ? plane+64 : 0) + (sampling_.splitDenoise ? 4*plane : sampling_.resample ? 2*plane : 0);
            if (bytes > deviceStorageRange || (sampling_.varianceGuard && pixelCount_>65535ull*8192))
                throw std::runtime_error("moment plane or active queue exceeds device limit");
            VkBufferUsageFlags usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT;
            if (sampling_.compactActive) usage |= VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT;
            const bool files=sampling_.giLoad || sampling_.giSave;
            visibility_ = makeBuffer(physical_, device_, bytes, usage, files ?
                VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT :
                VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT, files);
            if(files) giIdentity_=gi_file::identity(sampling_.giScene,2,width_,height_,triangleInfo.size(),sampling_.samples);
            if(sampling_.giLoad) {
                auto data=gi_file::read(sampling_.giLoad,giIdentity_);
                std::memcpy(static_cast<char*>(visibility_.mapped)+16*(6ull*pixelCount_+1),
                            data.data(),gi_file::bytes(pixelCount_));
            }
        } else {
            if(sampling_.history) {
                VkDeviceSize bytes=(4ull*pixelCount_+8)*16;
                if(bytes>deviceStorageRange) throw std::runtime_error("history exceeds storage range");
#ifdef RT_LIVE_NRD
                if(sampling_.realtimeNrd)
                    relax_=std::make_unique<VkRelax>(physical_,device_,width_,height_,*sampling_.wrapper);
#endif
                visibility_=makeBuffer(physical_,device_,bytes,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT|VK_BUFFER_USAGE_TRANSFER_SRC_BIT,
                    sampling_.nrdInput ? VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT :
                    VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,sampling_.nrdInput);
            } else if(sampling_.resolve) {
                VkDeviceSize bytes=VkDeviceSize(filmWidth())*filmHeight()*16*resolvePlanes(), allocation{};
                if(roomDiagnostic_) std::cout<<"room_diagnostic_bytes="<<bytes<<std::endl;
                VkBufferUsageFlags usage=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_SRC_BIT;
                if(roomQueue_ || referenceRoomQueue_) {
                    // One per-pixel GI plane, dispatch header, then one queue entry per pixel.
                    bytes=(2ull*pixelCount_+1)*16;
                    const auto& limits=deviceProperties.limits;
                    if((pixelCount_+8191ull)/8192>limits.maxComputeWorkGroupCount[1] ||
                       limits.maxComputeWorkGroupCount[0]<128)
                        throw std::runtime_error("room compact queue exceeds dispatch limits");
                    usage|=VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT;
                    std::cout<<"room_stream_bytes="<<bytes<<std::endl;
                }
                if(bytes>deviceStorageRange) throw std::runtime_error("resolve exceeds storage range");
                visibility_=makeBuffer(physical_,device_,bytes,usage,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,false,false,
                    sampling_.cudaFilter ? &allocation : nullptr);
#ifdef RT_ROOM_OIDN
                if(sampling_.cudaFilter) {
                    auto start=std::chrono::steady_clock::now();
                    oidn_.init(physical_,device_,visibility_.memory,allocation,filmWidth(),filmHeight());
                    std::cout<<"cuda_setup_ms="<<std::chrono::duration<double,std::milli>(
                        std::chrono::steady_clock::now()-start).count()<<std::endl;
                }
#endif
            } else visibility_ = makeBuffer(physical_, device_, visibilityBytes, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,
                VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, true);
        }

        const uint32_t bindingCount=vtHost_.buffer ? 15u : 14u;
        VkDescriptorSetLayoutBinding bindings[15]{};
        const VkDescriptorType types[15] = {VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,
            VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,
            VK_DESCRIPTOR_TYPE_ACCELERATION_STRUCTURE_KHR, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,
            VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,
            VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,
            VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,
            VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER};
        for (uint32_t i = 0; i < bindingCount; ++i) {
            bindings[i].binding = i;
            bindings[i].descriptorType = types[i];
            bindings[i].descriptorCount = 1;
            bindings[i].stageFlags = traceShaders();
        }
        VkDescriptorSetLayoutCreateInfo descriptorInfo{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        descriptorInfo.bindingCount = bindingCount;
        descriptorInfo.pBindings = bindings;
        vkCheck(vkCreateDescriptorSetLayout(device_, &descriptorInfo, nullptr, &descriptorLayout_), "vkCreateDescriptorSetLayout(ray query)");
        VkDescriptorPoolSize poolSizes[] = {
            {VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, 7}, {VK_DESCRIPTOR_TYPE_ACCELERATION_STRUCTURE_KHR, 1},
            {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, bindingCount-8u},
        };
        VkDescriptorPoolCreateInfo poolInfo{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
        for (auto& size : poolSizes) size.descriptorCount *= slots;
        poolInfo.maxSets = slots;
        poolInfo.poolSizeCount = uint32_t(std::size(poolSizes));
        poolInfo.pPoolSizes = poolSizes;
        vkCheck(vkCreateDescriptorPool(device_, &poolInfo, nullptr, &descriptorPool_), "vkCreateDescriptorPool(ray query)");
        VkDescriptorSetAllocateInfo setInfo{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
        setInfo.descriptorPool = descriptorPool_;
        setInfo.descriptorSetCount = 1;
        setInfo.pSetLayouts = &descriptorLayout_;
        auto& descriptorSet = frames_[0].descriptors;
        vkCheck(vkAllocateDescriptorSets(device_, &setInfo, &descriptorSet), "vkAllocateDescriptorSets(ray query)");
        const uint32_t imageIndices[6] = {0, 1, 3, 4, 5, 6};
        VkDescriptorImageInfo inputInfos[std::size(imageIndices)]{};
        for (size_t i = 0; i < std::size(imageIndices); ++i) {
            // Full ray mode still has a shared descriptor layout. Alias the
            // read-only placeholders by format, never their owning handles.
            uint32_t slot=imageIndices[i];
            if(sampling_.rayOnly) slot=(slot==3 || slot==4) ? 3 : 0;
            inputInfos[i].imageView = gbuffer.images[slot].view;
            inputInfos[i].imageLayout = VK_IMAGE_LAYOUT_GENERAL;
        }
        VkDescriptorImageInfo outputInfo{};
        outputInfo.imageView = frames_[active_].image.view;
        outputInfo.imageLayout = VK_IMAGE_LAYOUT_GENERAL;
        VkDescriptorBufferInfo materialInfo{materialBuffer_.buffer, 0, VK_WHOLE_SIZE};
        VkDescriptorBufferInfo triangleInfoDesc{triangleInfoBuffer_.buffer, 0, VK_WHOLE_SIZE};
        VkDescriptorBufferInfo visibilityInfo{visibility_.buffer, 0, VK_WHOLE_SIZE};
        VkDescriptorBufferInfo lightInfo{lightBuffer_.buffer, 0, VK_WHOLE_SIZE};
        VkDescriptorBufferInfo vertexInfo{vertexBuffer.buffer, 0, VK_WHOLE_SIZE};
        VkDescriptorBufferInfo textureInfo{textureBuffer_.buffer, 0, VK_WHOLE_SIZE};
        VkWriteDescriptorSetAccelerationStructureKHR asWrite{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET_ACCELERATION_STRUCTURE_KHR};
        asWrite.accelerationStructureCount = 1;
        asWrite.pAccelerationStructures = &tlas_;
        VkWriteDescriptorSet writes[15]{};
        for (size_t i = 0; i < 4; ++i) {
            writes[i].sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
            writes[i].dstSet = descriptorSet; writes[i].dstBinding = uint32_t(i);
            writes[i].descriptorCount = 1; writes[i].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
            writes[i].pImageInfo = &inputInfos[i];
        }
        writes[4] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        writes[4].pNext = &asWrite; writes[4].dstSet = descriptorSet; writes[4].dstBinding = 4;
        writes[4].descriptorCount = 1; writes[4].descriptorType = VK_DESCRIPTOR_TYPE_ACCELERATION_STRUCTURE_KHR;
        writes[5] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        writes[5].dstSet = descriptorSet; writes[5].dstBinding = 5; writes[5].descriptorCount = 1;
        writes[5].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER; writes[5].pBufferInfo = &materialInfo;
        writes[6] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        writes[6].dstSet = descriptorSet; writes[6].dstBinding = 6; writes[6].descriptorCount = 1;
        writes[6].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER; writes[6].pBufferInfo = &triangleInfoDesc;
        writes[7].sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
        writes[7].dstSet = descriptorSet; writes[7].dstBinding = 7; writes[7].descriptorCount = 1;
        writes[7].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE; writes[7].pImageInfo = &outputInfo;
        writes[8] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        writes[8].dstSet = descriptorSet; writes[8].dstBinding = 8; writes[8].descriptorCount = 1;
        writes[8].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER; writes[8].pBufferInfo = &visibilityInfo;
        writes[9] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        writes[9].dstSet = descriptorSet; writes[9].dstBinding = 9; writes[9].descriptorCount = 1;
        writes[9].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER; writes[9].pBufferInfo = &lightInfo;
        writes[10] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        writes[10].dstSet = descriptorSet; writes[10].dstBinding = 10; writes[10].descriptorCount = 1;
        writes[10].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER; writes[10].pBufferInfo = &vertexInfo;
        writes[11] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        writes[11].dstSet = descriptorSet; writes[11].dstBinding = 11; writes[11].descriptorCount = 1;
        writes[11].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE; writes[11].pImageInfo = &inputInfos[4];
        writes[12] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        writes[12].dstSet = descriptorSet; writes[12].dstBinding = 12; writes[12].descriptorCount = 1;
        writes[12].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE; writes[12].pImageInfo = &inputInfos[5];
        writes[13] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        writes[13].dstSet = descriptorSet; writes[13].dstBinding = 13; writes[13].descriptorCount = 1;
        writes[13].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER; writes[13].pBufferInfo = &textureInfo;
        VkDescriptorBufferInfo hostInfo{vtHost_.buffer,0,VK_WHOLE_SIZE};
        if(vtHost_.buffer) {
            writes[14]=writes[13];
            writes[14].dstBinding=14;
            writes[14].pBufferInfo=&hostInfo;
        }
        vkUpdateDescriptorSets(device_, bindingCount, writes, 0, nullptr);
        if (slots == 2) {
            vkCheck(vkAllocateDescriptorSets(device_, &setInfo, &frames_[1].descriptors), "second frame descriptors");
            outputInfo.imageView = frames_[1].image.view;
            for (auto& write : writes) write.dstSet = frames_[1].descriptors;
            vkUpdateDescriptorSets(device_, bindingCount, writes, 0, nullptr);
        }
        pso::Entry computeKey;
        splitMaterial_=sampling_.pathWave && std::getenv("RT_STUDIO_SPLIT_MATERIAL");
        if(splitMaterial_ && (std::string_view(wave_studio::suffix(sampling_.pathOptions))!=".wave.qualityglass" ||
           (sampling_.pathOptions&(2u|8192u)) || sampling_.localStudy.route || sampling_.localStudy.mask ||
           sampling_.byDepth || sampling_.preFiber || sampling_.treeLinks || sampling_.studioSM || sampling_.studioWave ||
           sampling_.studioClusters || sampling_.studioPartition || sampling_.studioBallot || vtHost_.buffer ||
           std::getenv("RT_GRID_WAVE")))
            throw std::runtime_error("Split materials require local qualityglass base");
        shader_ = makeShader(device_, sampling_.pathWave ? (std::string(std::getenv("RT_GRID_WAVE") ? std::getenv("RT_GRID_WAVE") : shaderPath)+(sampling_.studioSM ? ".wave.sm" : sampling_.studioClusters ? ".wave.clas" : sampling_.studioPartition ? ".wave.partition" : sampling_.studioBallot ? ".wave.ballot" : sampling_.studioWave ? ".wave.subgroup" : wave_studio::suffix(sampling_.pathOptions))+((sampling_.pathOptions&8192u) && std::string_view(wave_studio::suffix(sampling_.pathOptions))==".wave.qualityglass" ? ".counts" : "")+(vtHost_.buffer ? ".ray32.vt" : sampling_.packedVertices ? ".ray32" : "")+(splitMaterial_?".split":"")).c_str() : shaderPath,sampling_.pipelineStore.active() ? &computeKey : nullptr,sampling_.rayOnly,sampling_.packedVertices,compactTrianglePositions_,roomQueue_,roomDiagnostic_,sampling_.fixedPrimary,sampling_.filmShift,sampling_.stereo && sampling_.fixedPrimary,sampling_.beam,sampling_.connections,sampling_.spatialLeaf!=0,sampling_.globalRoom,sampling_.wideRoom,sampling_.tiles,sampling_.poseTriangles!=0);
        VkPushConstantRange range{traceShaders(), 0, sizeof(DirectPush)};
        VkPipelineLayoutCreateInfo layoutInfo{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
        layoutInfo.setLayoutCount = 1;
        layoutInfo.pSetLayouts = &descriptorLayout_;
        layoutInfo.pushConstantRangeCount = 1;
        layoutInfo.pPushConstantRanges = &range;
        vkCheck(vkCreatePipelineLayout(device_, &layoutInfo, nullptr, &pipelineLayout_), "vkCreatePipelineLayout(ray query)");
        VkPipelineShaderStageCreateInfo stage{VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO};
        stage.stage = VK_SHADER_STAGE_COMPUTE_BIT;
        stage.module = shader_;
        stage.pName = "main";
        // Never bake the changing prior-pose/bank flags into the pipeline.
        featureMask_=SceneFeatures(scene).flags | (sampling_.materialWave ? 0x80000000u : 0u);
        // Resident A/B tests found a regression for the four-bounce mean.
        // Per-pass compact/select flags must remain dynamic even at one bounce.
        const bool fixedBeauty=!roomQueue_ && !referenceRoomQueue_ && (sampling_.bounces==1 || sampling_.probeDeepBeauty) &&
            sampling_.rayOnly && !sampling_.adaptiveError && !sampling_.varianceGuard &&
            !sampling_.compactActive && !sampling_.resample && !sampling_.adaptiveDenoise && !sampling_.interactive;
        const uint32_t data[]={featureMask_,uint32_t(lights_.size()),sampling_.samples,
            (sampling_.lodSession || sampling_.previousCamera || sampling_.giSave) ? UINT32_MAX : pathFlags(),
            fixedBeauty ? shadingFlags(true) : UINT32_MAX,sampling_.areaSamples,
            uint32_t(fixedBeauty && lights_.size()>1 && !sampling_.gpuMean && !sampling_.history && !sampling_.average &&
                     !emitVisibility_ && !mixDir_ && !transportCount_ && !sampling_.events),
            uint32_t(fixedBeauty && !sampling_.gpuMean && !sampling_.history && !sampling_.average &&
                     !emitVisibility_ && !mixDir_ && !transportCount_ && !sampling_.events),radius};
        const VkSpecializationMapEntry entries[]={{80,0,4},{81,4,4},{82,8,4},{83,12,4},{93,16,4},{94,20,4},{95,24,4},{101,28,4},{107,32,4}};
        VkSpecializationInfo spec{fixedBeauty ? (radius ? 9u : 8u) : 4u,entries,sizeof(data),data};
        if(sampling_.specializeScene) stage.pSpecializationInfo=&spec;
        const bool primaryOnly=sampling_.localStudy.route==11 || sampling_.localStudy.route==12 || sampling_.localStudy.route==18;
        const bool primaryRoute=primaryOnly || sampling_.localStudy.tiledRays() || sampling_.localStudy.route==32 || sampling_.localStudy.route==33 || sampling_.localStudy.route>=36;
        const VkSpecializationMapEntry primaryEntries[]={{80,0,4},{81,4,4},{82,8,4},{83,12,4},{primaryRoute?88u:85u,16,4}};
        uint32_t primaryValues[]={data[0],data[1],data[2],data[3],primaryRoute?sampling_.localStudy.route:1u};
        VkSpecializationInfo primaryInfo{5,primaryEntries,sizeof(primaryValues),primaryValues};
        if(sampling_.preFiber || primaryRoute) {
            if(!sampling_.specializeScene) { primaryInfo.mapEntryCount=1; primaryInfo.pMapEntries=primaryEntries+4; }
            stage.pSpecializationInfo=&primaryInfo;
            computeKey.add(primaryValues,sizeof(primaryValues));
        }
        VkComputePipelineCreateInfo pipelineInfo{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
        pipelineInfo.stage = stage;
        pipelineInfo.layout = pipelineLayout_;
        if(sampling_.resolve) {
            auto info=pipelineInfo;
            info.stage.module=makeShader(device_,sampling_.resolve,nullptr);
            uint32_t args[]={sampling_.ssaa,uint32_t(sampling_.quickFilter)};
            VkSpecializationMapEntry fields[]={{0,0,4},{1,4,4}};
            VkSpecializationInfo options{2,fields,sizeof(args),args};
            info.stage.pSpecializationInfo=&options;
            auto status=vkCreateComputePipelines(device_,VK_NULL_HANDLE,1,&info,nullptr,&resolvePipeline_);
            vkDestroyShaderModule(device_,info.stage.module,nullptr);
            vkCheck(status,"resolve pipeline");
        }
        if(sampling_.specializeScene) computeKey.add(data,sizeof(data));
        if(sampling_.executableStats)
            pipelineInfo.flags|=VK_PIPELINE_CREATE_CAPTURE_STATISTICS_BIT_KHR | VK_PIPELINE_CREATE_CAPTURE_INTERNAL_REPRESENTATIONS_BIT_KHR;
        cachedPipeline(device_,deviceProperties,computeKey,sampling_.pipelineStore,"vk_compute",
            [&](VkPipelineCache cache) {
                return vkCreateComputePipelines(device_,cache,1,&pipelineInfo,nullptr,&pipeline_);
            });
        if(sampling_.executableStats) reportExecutable(device_,pipeline_);
        if(sampling_.tiles) {
            if(!fixedBeauty) throw std::runtime_error("tile queue needs beauty");
            VkSpecializationMapEntry fields[12];
            std::copy_n(entries,8,fields);
            fields[8]={111,32,4}; fields[9]={112,36,4};
            uint32_t values[12]={};
            std::copy_n(data,8,values);
            VkSpecializationInfo options{10,fields,sizeof(values),values};
            auto stageInfo=pipelineInfo;
            stageInfo.stage.pSpecializationInfo=&options;
            for(unsigned i=0;i<2;++i) {
                values[8]=i+1; values[9]=i==0 ? 16 : 1;
                vkCheck(vkCreateComputePipelines(device_,VK_NULL_HANDLE,1,&stageInfo,nullptr,&pathStages_[i]),"tile worker");
                if(sampling_.executableStats) reportExecutable(device_,pathStages_[i]);
            }
            if(sampling_.ticketPhase) {
                fields[10]={113,40,4};
                values[8]=sampling_.ticketPhase; values[9]=1; values[10]=sampling_.ticketPhase>=4 ? 4 : 8;
                options.mapEntryCount=11;
                if(sampling_.ticketPhase>=5) {
                    fields[11]={107,44,4};
                    values[11]=radius;
                    options.mapEntryCount=12;
                }
                vkCheck(vkCreateComputePipelines(device_,VK_NULL_HANDLE,1,&stageInfo,nullptr,&ticketStage_),"direct tile tickets");
                if(sampling_.executableStats) reportExecutable(device_,ticketStage_);
            }
        }
        if(sampling_.globalRoom) {
            if(!fixedBeauty) throw std::runtime_error("global queue needs beauty");
            VkSpecializationMapEntry fields[9];
            std::copy_n(entries,8,fields);
            fields[8]={109,32,4};
            uint32_t values[9]={};
            std::copy_n(data,8,values);
            values[8]=1;
            VkSpecializationInfo options{9,fields,sizeof(values),values};
            auto secondary=pipelineInfo;
            secondary.stage.pSpecializationInfo=&options;
            vkCheck(vkCreateComputePipelines(device_,VK_NULL_HANDLE,1,&secondary,nullptr,&pathStages_[0]),"room secondary");
            if(sampling_.executableStats) reportExecutable(device_,pathStages_[0]);
        }
        if(sampling_.fixedPrimary) {
            if(!fixedBeauty) throw std::runtime_error("primary cache requires fixed beauty");
            VkSpecializationMapEntry fields[9];
            std::copy_n(entries,8,fields);
            fields[8]={102,32,4};
            uint32_t values[9]={};
            std::copy_n(data,8,values);
            VkSpecializationInfo options{9,fields,sizeof(values),values};
            auto build=pipelineInfo;
            build.stage.pSpecializationInfo=&options;
            vkCheck(vkCreateComputePipelines(device_,VK_NULL_HANDLE,1,&build,nullptr,&primaryBuild_),
                    "fixed primary build pipeline");
        }
        if(sampling_.pendingMis && !sampling_.misShaders.empty()) rt::waitForMisShaders();
        for(const auto& file:sampling_.misShaders) {
            auto module=makeShader(device_,file.c_str(),nullptr,sampling_.rayOnly,false,compactTrianglePositions_);
            auto info=pipelineInfo;
            info.stage.module=module;
            VkPipeline state=VK_NULL_HANDLE;
            auto result=vkCreateComputePipelines(device_,VK_NULL_HANDLE,1,&info,nullptr,&state);
            vkDestroyShaderModule(device_,module,nullptr);
            vkCheck(result,"MIS variant");
            misPipelines_.push_back(state);
        }
        if(sampling_.timingReference) {
            auto reference=makeShader(device_,sampling_.timingReference,nullptr,true,sampling_.packedVertices,compactTrianglePositions_,referenceRoomQueue_,false,false,sampling_.filmShift,false,false,false,sampling_.spatialLeaf!=0,false,false,sampling_.ticketPhase!=0);
            if(radius) spec.mapEntryCount=8; // reference has unrestricted traversal
            pipelineInfo.stage.module=reference;
            auto result=vkCreateComputePipelines(device_,VK_NULL_HANDLE,1,&pipelineInfo,nullptr,&referencePipeline_);
            vkDestroyShaderModule(device_,reference,nullptr);
            pipelineInfo.stage=stage;
            vkCheck(result,"timing reference pipeline");
        }
        if(sampling_.pathWave) {
            const VkSpecializationMapEntry waveEntries[]={{80,0,4},{81,4,4},{82,8,4},{83,12,4},{84,16,4},{85,20,4},{86,24,4},{87,28,4},{88,32,4},{113,36,4},{114,40,4},{115,44,4},{116,48,4},{117,52,4},{118,56,4},{119,60,4}};
            // StudioDelta only changes RGB. The count and daylight metadata
            // remain invariant over this pipeline's lifetime.
            const bool fixedDaylight=std::getenv("RT_STUDIO_DAYLIGHT_PSO") && sampling_.studio.size()>43 &&
                sampling_.studio[0]>=6.f && sampling_.studio[43]==-1831.f;
            auto floatWord=[](float x) {
                uint32_t word;
                std::memcpy(&word,&x,sizeof(word));
                return word;
            };
            uint32_t values[]={data[0],data[1],data[2],data[3],0,sampling_.preFiber,sampling_.treeLinks,0,primaryOnly?0u:sampling_.localStudy.route,8,std::getenv("RT_STUDIO_WRAP_ONCE")?1u:0u,std::getenv("RT_STUDIO_FLAT_MATERIAL")?1u:0u,fixedDaylight ? unsigned(sampling_.studio[0]) : 0u,
                fixedDaylight ? (sampling_.pathOptions|uint32_t(sampling_.forceBins)) : ~0u,
                fixedDaylight && sampling_.studio.size()>107 ? floatWord(sampling_.studio[107]) : 0u,
                fixedDaylight && sampling_.studio.size()>95 ? floatWord(sampling_.studio[95]) : 0u};
            VkSpecializationInfo waveInfo{16,waveEntries,sizeof(values),values};
            pipelineInfo.stage.pSpecializationInfo=&waveInfo;
            for(unsigned i=0;i<(sampling_.byDepth?4u:(splitMaterial_ || sampling_.localStudy.mask)?3u:2u);++i) {
                if(i==2 && sampling_.localStudy.mask) values[8]=7;
                values[9]=i==1 ? sampling_.localStudy.rows : 8;
                values[4]=splitMaterial_ && i==2 ? 3 : i==1 ? 2 : 1;
                values[7]=sampling_.byDepth && i!=1 ? (i==0?1:i) : 0;
                const auto stageStart=pso::Clock::now();
                vkCheck(vkCreateComputePipelines(device_,VK_NULL_HANDLE,1,&pipelineInfo,nullptr,&pathStages_[i]),"Wavefront stage");
                if(sampling_.executableStats) {
                    std::cout<<"wavefront_stage="<<i<<"\n";
                    reportExecutable(device_,pathStages_[i]);
                }
                const double stageMs=pso::elapsed(stageStart);
                if(std::getenv("RT_STUDIO_STAGES")) std::cerr<<"studio_pso_ms="<<i<<","<<stageMs<<"\n";
            }
            pipelineInfo.stage=stage;
        }
        if(sampling_.materialSer) {
            VkPhysicalDeviceRayTracingPipelinePropertiesKHR rt{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_PIPELINE_PROPERTIES_KHR};
            VkPhysicalDeviceRayTracingInvocationReorderPropertiesNV reorder{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_INVOCATION_REORDER_PROPERTIES_NV};
            VkPhysicalDeviceProperties2 props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
            props.pNext=&reorder; reorder.pNext=&rt;
            vkGetPhysicalDeviceProperties2(physical_,&props);
            if(!reorder.rayTracingInvocationReorderReorderingHint || pixelCount_>rt.maxRayDispatchInvocationCount)
                throw std::runtime_error("Vulkan hardware reordering unavailable or film too large");
            traceRays_=load<PFN_vkCmdTraceRaysKHR>("vkCmdTraceRaysKHR");
            auto create=load<PFN_vkCreateRayTracingPipelinesKHR>("vkCreateRayTracingPipelinesKHR");
            auto handles=load<PFN_vkGetRayTracingShaderGroupHandlesKHR>("vkGetRayTracingShaderGroupHandlesKHR");
            serShader_=makeShader(device_,(std::string(shaderPath)+".ser").c_str(),nullptr);
            stage.stage=VK_SHADER_STAGE_RAYGEN_BIT_KHR;
            stage.module=serShader_;
            VkRayTracingShaderGroupCreateInfoKHR group{VK_STRUCTURE_TYPE_RAY_TRACING_SHADER_GROUP_CREATE_INFO_KHR};
            group.type=VK_RAY_TRACING_SHADER_GROUP_TYPE_GENERAL_KHR;
            group.closestHitShader=group.anyHitShader=group.intersectionShader=VK_SHADER_UNUSED_KHR;
            VkRayTracingPipelineCreateInfoKHR info{VK_STRUCTURE_TYPE_RAY_TRACING_PIPELINE_CREATE_INFO_KHR};
            info.stageCount=info.groupCount=info.maxPipelineRayRecursionDepth=1;
            info.pStages=&stage; info.pGroups=&group; info.layout=pipelineLayout_;
            vkCheck(create(device_,VK_NULL_HANDLE,VK_NULL_HANDLE,1,&info,nullptr,&serPipeline_),"SER pipeline");
            auto stride=alignAddress(rt.shaderGroupHandleSize,rt.shaderGroupHandleAlignment);
            sbt_=makeBuffer(physical_,device_,stride+rt.shaderGroupBaseAlignment,VK_BUFFER_USAGE_SHADER_BINDING_TABLE_BIT_KHR,
                VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,true,true);
            auto address=bufferAddress(sbt_.buffer);
            raygen_={alignAddress(address,rt.shaderGroupBaseAlignment),stride,stride};
            vkCheck(handles(device_,serPipeline_,0,1,rt.shaderGroupHandleSize,
                static_cast<char*>(sbt_.mapped)+(raygen_.deviceAddress-address)),"SER handle");
        }
    }
    VkPipelineStageFlags traceStages() const {
        return VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT | (sampling_.materialSer ? VK_PIPELINE_STAGE_RAY_TRACING_SHADER_BIT_KHR : 0);
    }
    VkShaderStageFlags traceShaders() const {
        return VK_SHADER_STAGE_COMPUTE_BIT | (sampling_.materialSer ? VK_SHADER_STAGE_RAYGEN_BIT_KHR : 0);
    }
    VkPipeline serPipeline_=VK_NULL_HANDLE;
    VkShaderModule serShader_=VK_NULL_HANDLE;
    Buffer sbt_;
    VkStridedDeviceAddressRegionKHR raygen_{};
    PFN_vkCmdTraceRaysKHR traceRays_=nullptr;
    uint32_t featureMask_=0;
    VkPhysicalDevice physical_;
    VkDevice device_;
    const Scene& scene_;
    uint32_t width_, height_;
    size_t pixelCount_;
    std::vector<GpuLightInfo> lights_;
    uint32_t timestampValidBits_ = 0;
    uint32_t timestampQueryCount_ = 0;
    wave_studio::Sequence sequence_{0};
    std::vector<uint32_t> shadowEightWords_;
    VkQueryPool studioPool_=VK_NULL_HANDLE;
    bool timingFrames_=false;
    unsigned stageCount_=0;
    mutable bool stagePending_=false;
    float timestampPeriodNs_ = 0.0f;
    double cpuPrepareMs_ = 0.0;
    bool fullPrimaryRay_ = false;
    bool offsetOriginSegment_ = false;
    GpuMaterial environment_{};
    SamplingOptions sampling_;
    StudioDelta delta_;
    bool studioReady_=false;
    ray_lod::Request lodRequest_;
#ifdef RT_LIVE_NRD
    std::unique_ptr<VkRelax> relax_;
#endif
    StaticUploads uploads_;
    unsigned transportCount_ = 0;
    const char* mixDir_ = nullptr;
    bool emitVisibility_ = true;
    bool positionFetch_ = false;
    bool positionFetchActive_ = false;
    bool compactTrianglePositions_ = false;
    VkDeviceSize triangleMetadataBytes_ = 0;
    VkDeviceSize vertexBufferBytes_ = 0;
    VkQueryPool compactPool_{};
#include "vk_studio_blas.inl"
    VkDeviceSize blasBytes_=0, compactSourceBytes_=0;
    static constexpr VkDeviceSize smBytes=257*16;
    VkDeviceSize smOffset_=0;
    Buffer smReport_,layerReport_;
    VkDeviceSize layerBytes_=0,layerOffset_=0;
    VkDeviceSize asStorageBytes_ = 0;
    struct Frame {
        Image image;
        Buffer staging;
        VkDescriptorSet descriptors = VK_NULL_HANDLE;
        bool initialized = false, transferSrc = false;
    } frames_[2];
    unsigned active_ = 0, sampleFrame_ = 0;
    bool visibilityInitialized_ = false;
    unsigned filmFrames_[2]={};
    room_parallax::Cache poses_;
    bool referenceActive_ = false, primaryBarrier_ = false;
    bool roomQueue_ = false, referenceRoomQueue_ = false;
    bool roomDiagnostic_ = false, roomLobes_ = false;
    VkDeviceSize scratchAlignment_ = 128;
    PFN_vkGetBufferDeviceAddress getBufferAddress_ = nullptr;
    PFN_vkGetAccelerationStructureBuildSizesKHR getBuildSizes_ = nullptr;
    PFN_vkCreateAccelerationStructureKHR createAS_ = nullptr;
    PFN_vkGetAccelerationStructureDeviceAddressKHR getASAddress_ = nullptr;
    PFN_vkCmdBuildAccelerationStructuresKHR cmdBuildAS_ = nullptr;
    PFN_vkDestroyAccelerationStructureKHR destroyAS_ = nullptr;
    struct Mesh {
        VkAccelerationStructureGeometryKHR geometry{};
        VkAccelerationStructureBuildGeometryInfoKHR build{};
        VkAccelerationStructureBuildRangeInfoKHR range{};
        VkAccelerationStructureKHR handle = VK_NULL_HANDLE;
        Buffer storage;
    };
    std::vector<Mesh> meshes_;
    VkAccelerationStructureGeometryKHR tlasGeometry_{};
    VkAccelerationStructureBuildGeometryInfoKHR tlasBuild_{};
    VkAccelerationStructureBuildRangeInfoKHR tlasRange_{};
    VkAccelerationStructureKHR tlas_ = VK_NULL_HANDLE;
    Buffer fiberBoxes_;
    bool reuseWaveScratch_=false;
    Buffer spatialIndices_, tlasStorage_, scratch_, instanceBuffer_, materialBuffer_, textureBuffer_, triangleInfoBuffer_, lightBuffer_;
    Buffer visibility_;
    VkPipeline resolvePipeline_{};
    bool released_=false;
#ifdef RT_ROOM_OIDN
    RoomOidn oidn_;
#endif
    gi_file::Header giIdentity_{};
    VkImage gbufferImages_[7]{};
    VkDescriptorSetLayout descriptorLayout_ = VK_NULL_HANDLE;
    VkDescriptorPool descriptorPool_ = VK_NULL_HANDLE;
    VkPipelineLayout pipelineLayout_ = VK_NULL_HANDLE;
    std::vector<VkPipeline> misPipelines_;
    unsigned activeMis_=0;
    VkPipeline referencePipeline_ = VK_NULL_HANDLE;
    VkPipeline primaryBuild_ = VK_NULL_HANDLE;
    VkPipeline pipeline_ = VK_NULL_HANDLE;
    Buffer tileReport_;
    VkPipeline ticketStage_{};
    bool splitMaterial_=false;
    VkPipeline pathStages_[4]{};
    VkQueryPool timestampPool_ = VK_NULL_HANDLE;
    VkShaderModule shader_ = VK_NULL_HANDLE;
};

std::vector<Vertex> buildVertices(const Scene& scene) {
    if (scene.medium.enabled)
        throw std::runtime_error("G-buffer probe requires a surface scene");
    std::vector<Vertex> vertices;
    if (std::getenv("RT_FAST_LOAD")) {
        // Avoid moving the entire 160-byte vertex stream at each growth step.
        size_t triangles = scene.primitives.size();
        for (const auto& p : scene.primitives) triangles += p.shape == Shape::Quad;
        if (triangles > vertices.max_size()/3) throw std::length_error("vertex count");
        vertices.reserve(3*triangles);
    }
    for (size_t primitiveId = 0; primitiveId < scene.primitives.size(); ++primitiveId) {
        const Primitive& primitive = scene.primitives[primitiveId];
        if (primitive.shape != Shape::Triangle && primitive.shape != Shape::Quad)
            throw std::runtime_error("G-buffer probe supports triangles and quads only");
        if (primitive.material < 0 || size_t(primitive.material) >= scene.materials.size())
            throw std::runtime_error("invalid primitive material index");
        const Vec normal = unit(cross(primitive.u, primitive.v));
        // The second half of a quad repeats two positions. Reuse the
        // already rounded shading normals and UVs, preserving barycentrics.
        const size_t firstCorner=vertices.size();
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
                if(vertices.size()>=firstCorner+3 && i!=1) {
                    const auto& prior=vertices[firstCorner+i];
                    std::copy_n(prior.shadingNormal,3,vertex.shadingNormal);
                    std::copy_n(prior.uv,2,vertex.uv);
                } else {
                    const Vec shadingNormal = primitive.shadingNormalAt(positions[i], normal);
                    vertex.shadingNormal[0] = float(shadingNormal.x);
                    vertex.shadingNormal[1] = float(shadingNormal.y);
                    vertex.shadingNormal[2] = float(shadingNormal.z);
                    const auto uv = primitive.texcoordAt(positions[i], normal);
                    vertex.uv[0] = float(uv[0]);
                    vertex.uv[1] = float(uv[1]);
                }
                vertex.material = uint32_t(primitive.material);
                vertex.primitive = uint32_t(primitiveId);
                std::copy(bary[i], bary[i] + 3, vertex.barycentric);
                vertex.planePoint[0] = float(primitive.p.x);
                vertex.planePoint[1] = float(primitive.p.y);
                vertex.planePoint[2] = float(primitive.p.z);
                vertex.basisU[0] = float(primitive.u.x);
                vertex.basisU[1] = float(primitive.u.y);
                vertex.basisU[2] = float(primitive.u.z);
                vertex.basisV[0] = float(primitive.v.x);
                vertex.basisV[1] = float(primitive.v.y);
                vertex.basisV[2] = float(primitive.v.z);
                const Vec normalBase = primitive.hasNormals ? primitive.normal0 : normal;
                const Vec normalDeltaU = primitive.hasNormals ? primitive.normalU : Vec{};
                const Vec normalDeltaV = primitive.hasNormals ? primitive.normalV : Vec{};
                vertex.normalBase[0] = float(normalBase.x);
                vertex.normalBase[1] = float(normalBase.y);
                vertex.normalBase[2] = float(normalBase.z);
                vertex.normalDeltaU[0] = float(normalDeltaU.x);
                vertex.normalDeltaU[1] = float(normalDeltaU.y);
                vertex.normalDeltaU[2] = float(normalDeltaU.z);
                vertex.normalDeltaV[0] = float(normalDeltaV.x);
                vertex.normalDeltaV[1] = float(normalDeltaV.y);
                vertex.normalDeltaV[2] = float(normalDeltaV.z);
                std::copy(primitive.uv0.begin(), primitive.uv0.end(), vertex.uvBase);
                std::copy(primitive.uvU.begin(), primitive.uvU.end(), vertex.uvDeltaU);
                std::copy(primitive.uvV.begin(), primitive.uvV.end(), vertex.uvDeltaV);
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

void render(Scene& scene, rt::SceneUpload& upload, std::vector<Vertex> vertices, const char* vertexPath, const char* fragmentPath,
            VkPhysicalDevice physical, VkDevice device, VkQueue queue, uint32_t queueFamily,
            uint32_t timestampValidBits,
            const char* dumpPath, bool rayPlanePosition, const char* directShaderPath,
            const char* directPfmPath, const char* shadowVisibilityPath, bool fullPrimaryRay,
            bool offsetOriginSegment, bool emitVisibility, bool positionFetch,
            bool compactTrianglePositions,
            uint32_t benchmarkPairs, uint32_t benchmarkRepeats,
            const char* fullPfmPath, const char* fullVisibilityPath,
            bool positionFetchBenchmark, const char* bufferPfmPath, const char* bufferVisibilityPath,
            const char* fetchPfmPath, const char* fetchVisibilityPath, const char* mixDir, SamplingOptions sampling) {
    const auto setupStart = std::chrono::steady_clock::now();
    const bool directShadow = directShaderPath != nullptr;
    if(sampling.packedVertices && !sampling.rayOnly)
        throw std::runtime_error("--packed-vertices requires --ray-only");
    if(sampling.connections && (!sampling.stereo || sampling.beam || sampling.fixedPrimary)) throw std::runtime_error("connections need uncached room profile");
    if(sampling.beam && (!sampling.stereo || sampling.fixedPrimary)) throw std::runtime_error("beam needs uncached lateral path");
    if(sampling.stereo && (sampling.filmShift || !sampling.roomOpenings || !sampling.rayOnly || sampling.frames<2))
        throw std::runtime_error("stereo needs full-ray room openings and two frames");
    if(sampling.timingBatches>100 && (!sampling.timingStream || !sampling.fixedPrimary || sampling.frames!=1))
        throw std::runtime_error("extended timing stream requires single-frame fixed primary");
    if(sampling.roomCompact && (sampling.ticketPhase!=4 || sampling.roomLean))
        throw std::runtime_error("compact room needs normal warp tickets");
    if(sampling.roomLean && sampling.ticketPhase!=4)
        throw std::runtime_error("--room-lean requires warp tickets");
    if((sampling.workerSweep && (!sampling.timingStream || !sampling.tiles || sampling.tileWorkers!=1024)) ||
       (sampling.tileWorkers!=1024 && !sampling.tiles))
        throw std::runtime_error("worker sweep requires a room tile timing stream");
    if(sampling.liveTune && (!sampling.timingReference || !sampling.stereo || sampling.fixedPrimary ||
       !sampling.roomOpenings || sampling.timingStream || sampling.timingBatches<10))
        throw std::runtime_error("live tuning needs paired uncached stereo batches");
    if(sampling.timingStream && (sampling.timingReference || sampling.timingBatches<2 ||
       (sampling.stereo ? uint64_t(sampling.frames)*sampling.timingBatches>192 : sampling.frames>2) ||
       !sampling.rayOnly))
        throw std::runtime_error("--timing-stream requires short unpaired ray-only batches");
    if(sampling.timingReference && (!sampling.rayOnly || sampling.timingBatches<2))
        throw std::runtime_error("--timing-reference requires --ray-only and at least two timing batches");
    // The room shader uses a four-slot RNG stride between paths. Deep walks
    // are safe only with one path and no fixed-size history or AOV layout.
    if(sampling.nodeFile && (!sampling.resolve || !sampling.packedVertices || !compactTrianglePositions))
        throw std::runtime_error("room nodes require packed room resolve");
    // Resident Studio traces each bounce in the wavefront kernels. They
    // have their own RNG and do not index the room shader history.
    const bool studioWalk=sampling.pathWave && sampling.studioService &&
        !sampling.resolve && !sampling.history && sampling.bounces<=15;
    if(sampling.bounces>4 && !studioWalk && (!sampling.resolve || sampling.samples!=1))
        throw std::runtime_error("deep walks require --room-resolve and one indirect sample");
    if(sampling.resolve && sampling.timingReference &&
       (!sampling.nodeFile || !sampling.gpuMean || !hasSpecId(readSpirv(sampling.timingReference),96)))
        throw std::runtime_error("paired room resolve requires GPU mean and compatible room node shaders");
    if(sampling.resolve && (!sampling.rayOnly || sampling.timingStream ||
       sampling.overlap || sampling.copyQueue || sampling.resample || sampling.giSave || sampling.giLoad || sampling.nrdInput))
        throw std::runtime_error("room resolve requires plain ray-only beauty");
    if((sampling.resolve || sampling.timingBatches>1) && (!directShadow || !fullPrimaryRay || benchmarkPairs || positionFetchBenchmark ||
        emitVisibility || sampling.transfer || sampling.average || sampling.interactive || sampling.history ||
        sampling.adaptive || sampling.adaptiveError || sampling.cacheFlags || sampling.guides || sampling.bandShadow ||
        sampling.sharedShadow || sampling.events || transport::selection() || mixDir ||
        sampling.materialWave || sampling.materialSer || sampling.pathWave || sampling.screenReuse))
        throw std::runtime_error("--timing-batches requires plain full-ray beauty with --no-visibility");
    const bool rayOnly=sampling.rayOnly;
    if(rayOnly && (!directShadow || !fullPrimaryRay || benchmarkPairs || positionFetchBenchmark ||
                   sampling.guides || sampling.history || sampling.screenReuse || sampling.cacheFlags ||
                   sampling.materialWave || sampling.materialSer || (sampling.pathWave && sampling.interactive && !sampling.studioService) || sampling.bandShadow))
        throw std::runtime_error("--ray-only requires full-ray direct shading without raster benchmarks, guides, history, screen caches or wave scheduling");
    const uint32_t width = uint32_t(scene.width), height = uint32_t(scene.height);
    const size_t pixels = size_t(width) * height;
    VkPhysicalDeviceProperties props{};
    vkGetPhysicalDeviceProperties(physical, &props);
    const auto& limits = props.limits;
    if (width > limits.maxImageDimension2D || height > limits.maxImageDimension2D ||
        width > limits.maxFramebufferWidth || height > limits.maxFramebufferHeight)
        throw std::runtime_error("film exceeds Vulkan image or framebuffer limits");
    if (mixDir && pixels > std::min(VkDeviceSize(limits.maxStorageBufferRange), kMaxVisibilityTableBytes)
                          / 16 / (scene.lights.size() + 1 + scene.hasEnv()))
        throw std::runtime_error("AOV layers exceed device storage range or 128 MiB limit; reduce resolution or lights");
    const VkFormat colorFormats[] = {
        VK_FORMAT_R32G32B32A32_SFLOAT,
        VK_FORMAT_R32G32B32A32_SFLOAT,
        VK_FORMAT_R32_SFLOAT,
        VK_FORMAT_R32_UINT,
        VK_FORMAT_R32_UINT,
        VK_FORMAT_R32G32B32A32_SFLOAT,
        VK_FORMAT_R32G32B32A32_SFLOAT,
    };
    GpuObjects gpu{};
    gpu.device = device;
    gpu.images.reserve(std::size(colorFormats));
    for (uint32_t i = 0; i < std::size(colorFormats); ++i) {
        if(rayOnly) {
            if(i==0 || i==3)
                gpu.images.push_back(makeImage(physical,device,1,1,colorFormats[i],
                                               VK_IMAGE_USAGE_STORAGE_BIT,VK_IMAGE_ASPECT_COLOR_BIT));
            else gpu.images.emplace_back();
            continue;
        }
        VkImageUsageFlags imageUsage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
        if (directShadow && (i == 0 || i == 1 || i == 3 || i == 4 || i == 5 || i == 6))
            imageUsage |= VK_IMAGE_USAGE_STORAGE_BIT;
        gpu.images.push_back(makeImage(physical, device, width, height, colorFormats[i], imageUsage,
                                       VK_IMAGE_ASPECT_COLOR_BIT));
    }
    pso::Entry rasterKey;
    if(!rayOnly) {
        gpu.depth = makeImage(physical, device, width, height, VK_FORMAT_D32_SFLOAT,
            VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT, VK_IMAGE_ASPECT_DEPTH_BIT);

        std::vector<VkAttachmentDescription> attachments(std::size(colorFormats) + 1);
        std::vector<VkAttachmentReference> colorRefs(std::size(colorFormats));
        for (uint32_t i = 0; i < std::size(colorFormats); ++i) {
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
        const uint32_t depthAttachment = uint32_t(std::size(colorFormats));
        attachments[depthAttachment].format = VK_FORMAT_D32_SFLOAT;
        attachments[depthAttachment].samples = VK_SAMPLE_COUNT_1_BIT;
        attachments[depthAttachment].loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR;
        attachments[depthAttachment].storeOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;
        attachments[depthAttachment].stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE;
        attachments[depthAttachment].stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;
        attachments[depthAttachment].initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
        attachments[depthAttachment].finalLayout = VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL;
        VkAttachmentReference depthRef{depthAttachment, VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL};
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

        gpu.vertexShader = makeShader(device, vertexPath,sampling.pipelineStore.active() ? &rasterKey : nullptr);
        gpu.fragmentShader = makeShader(device, fragmentPath,sampling.pipelineStore.active() ? &rasterKey : nullptr);
        VkPushConstantRange pushRange{};
        pushRange.stageFlags = VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT;
        pushRange.size = sizeof(CameraPush);
        VkPipelineLayoutCreateInfo layoutInfo{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
        layoutInfo.pushConstantRangeCount = 1;
        layoutInfo.pPushConstantRanges = &pushRange;
        vkCheck(vkCreatePipelineLayout(device, &layoutInfo, nullptr, &gpu.pipelineLayout), "vkCreatePipelineLayout");
    }

    // makeImage dedicates one DEVICE_LOCAL allocation of requirements.size.
    VkDeviceSize rasterBytes=0;
    auto countImage=[&](const Image& image) {
        if(!image.image) return;
        VkMemoryRequirements req{};
        vkGetImageMemoryRequirements(device,image.image,&req);
        rasterBytes+=req.size;
    };
    for(const auto& image:gpu.images) countImage(image);
    countImage(gpu.depth);
    std::cout<<"gbuffer_device_bytes="<<rasterBytes<<" ray_only="<<rayOnly<<"\n";

    if(sampling.filmPair && (!sampling.rayOnly || !sampling.gpuMean || sampling.frames!=2 ||
       sampling.adaptiveError || sampling.interactive || sampling.history || sampling.previousCamera))
        throw std::runtime_error("--film-pair requires fixed --ray-only --gpu-mean --resident-frames 2");
    if(scene.aperture!=0 && (!sampling.rayOnly || !sampling.gpuMean || sampling.adaptiveError ||
       sampling.previousCamera || sampling.history || sampling.interactive || scene.pupilShift!=0 || scene.spherical!=0))
        throw std::runtime_error("thin lens requires fixed --ray-only --gpu-mean without pupil shift or aberration");
    rt::StartupStage vertexStage{"vertices"};
    if(vertices.empty()) vertices=buildVertices(scene);
    vertexStage.finish();
    rt::StartupStage stagingStage{"vertex_staging"};
    if (directShadow && vertices.size() > limits.maxStorageBufferRange / sampling.vertexStride())
        throw std::runtime_error("vertex data exceeds Vulkan storage buffer range");
    // Raster consumes the wide ABI once. Keep that stream host visible and
    // give the AS builder and repeated wave dispatches only the FP32 ray ABI.
    Buffer rasterStream;
    const char* hot=std::getenv("RT_HOT_STREAM");
    if(hot && sampling.pathWave && sampling.localScene && !sampling.interactive &&
       !sampling.rayOnly && !sampling.packedVertices && sampling.pathOptions==2u &&
       !compactTrianglePositions && !sampling.studioClusters && sampling.studio.empty()) {
        const VkDeviceSize bytes=sizeof(Vertex)*vertices.size();
        rasterStream=makeBuffer(physical,device,bytes,VK_BUFFER_USAGE_VERTEX_BUFFER_BIT,
            VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,true);
        std::memcpy(rasterStream.mapped,vertices.data(),bytes);
        sampling.packedVertices=true;
        sampling.coldTextures=std::strcmp(hot,"metadata")==0;
        std::cerr<<"hot_stream="<<bytes<<"/"<<sizeof(RayVertex)*vertices.size()
                 <<" cold_textures="<<sampling.coldTextures<<"\n";
    }
    StaticUploads geometry;
    VkBufferUsageFlags vertexUsage = VK_BUFFER_USAGE_VERTEX_BUFFER_BIT;
    if (directShadow) vertexUsage |= VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR;
    if (directShadow) vertexUsage |= VK_BUFFER_USAGE_STORAGE_BUFFER_BIT;
    const VkDeviceSize vertexBytes=sampling.vertexStride()*vertices.size();
    gpu.vertices = makeBuffer(physical, device, vertexBytes, vertexUsage | VK_BUFFER_USAGE_TRANSFER_SRC_BIT,
        VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, true, directShadow);
    if(sampling.packedVertices) {
        auto* dst=static_cast<RayVertex*>(gpu.vertices.mapped);
        for(const auto& v:vertices) {
            std::memcpy(dst->position,v.position,sizeof(v.position));
            std::memcpy(dst->shadingNormal,v.shadingNormal,sizeof(v.shadingNormal));
            std::memcpy(dst->uv,v.uv,sizeof(v.uv));
            ++dst;
        }
    } else std::memcpy(gpu.vertices.mapped,vertices.data(),vertexBytes);
    if(sampling.localScene)
        geometry.promote(physical,device,gpu.vertices,vertexBytes,vertexUsage,true);
    // Submit the real vertex transfer while textures, descriptors and PSOs
    // are prepared. The same-queue barrier covers later AS input reads.
    struct EarlyGeometry {
        VkDevice device;
        VkCommandPool pool{};
        VkFence fence{};
        bool submitted=false;
        ~EarlyGeometry() {
            if(submitted) vkWaitForFences(device,1,&fence,VK_TRUE,UINT64_MAX);
            if(fence) vkDestroyFence(device,fence,nullptr);
            if(pool) vkDestroyCommandPool(device,pool,nullptr);
        }
    } early{device};
    if(sampling.localScene && sampling.pathWave && !sampling.interactive && std::getenv("RT_EARLY_GEOMETRY")) {
        VkCommandPoolCreateInfo pool{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
        pool.flags=VK_COMMAND_POOL_CREATE_TRANSIENT_BIT;
        pool.queueFamilyIndex=queueFamily;
        vkCheck(vkCreateCommandPool(device,&pool,nullptr,&early.pool),"early geometry pool");
        VkCommandBufferAllocateInfo alloc{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
        alloc.commandPool=early.pool;
        alloc.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY;
        alloc.commandBufferCount=1;
        VkCommandBuffer copy{};
        vkCheck(vkAllocateCommandBuffers(device,&alloc,&copy),"early geometry command");
        VkCommandBufferBeginInfo start{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        start.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        vkCheck(vkBeginCommandBuffer(copy,&start),"begin early geometry");
        geometry.record(copy);
        vkCheck(vkEndCommandBuffer(copy),"end early geometry");
        VkFenceCreateInfo fence{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
        vkCheck(vkCreateFence(device,&fence,nullptr,&early.fence),"early geometry fence");
        VkSubmitInfo info{VK_STRUCTURE_TYPE_SUBMIT_INFO};
        info.commandBufferCount=1;
        info.pCommandBuffers=&copy;
        vkCheck(vkQueueSubmit(queue,1,&info,early.fence),"early geometry submit");
        early.submitted=true;
    }
    const VkDeviceSize pixelBytes = VkDeviceSize(pixels) * 16;
    const VkDeviceSize scalarBytes = VkDeviceSize(pixels) * 4;
    const VkDeviceSize offsets[] = {0, pixelBytes, pixelBytes * 2, pixelBytes * 2 + scalarBytes,
                                    pixelBytes * 2 + scalarBytes * 2, pixelBytes * 2 + scalarBytes * 3,
                                    pixelBytes * 3 + scalarBytes * 3};
    const VkDeviceSize readbackBytes = !directShadow ? pixelBytes * 4 + scalarBytes * 3 :
                                       sampling.guides ? scalarBytes * 6 : 0;
    std::cout << "gbuffer_readback_bytes=" << readbackBytes << "\n";
    if (readbackBytes) gpu.readback = makeBuffer(physical, device, readbackBytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT,
        VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, true);
    std::unique_ptr<RayQueryPass> rayQueryPass;
    double cpuPrepareMs = 0.0;
    if (directShadow) {
        stagingStage.finish();
        upload.finish(scene);
        rt::StartupStage prepareStage{"ray_resources"};
        rayQueryPass = std::make_unique<RayQueryPass>(physical, device, scene, vertices, gpu.vertices,
            gpu, directShaderPath, timestampValidBits, benchmarkPairs, offsetOriginSegment,
            emitVisibility, positionFetch, compactTrianglePositions, mixDir, sampling);
    }

    if(!rayOnly) {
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
            {6, 0, VK_FORMAT_R32G32B32_SFLOAT, offsetof(Vertex, shadingNormal)},
            {7, 0, VK_FORMAT_R32G32_SFLOAT, offsetof(Vertex, uv)},
            {8, 0, VK_FORMAT_R32G32B32_SFLOAT, offsetof(Vertex, basisU)},
            {9, 0, VK_FORMAT_R32G32B32_SFLOAT, offsetof(Vertex, basisV)},
            {10, 0, VK_FORMAT_R32G32B32_SFLOAT, offsetof(Vertex, normalBase)},
            {11, 0, VK_FORMAT_R32G32B32_SFLOAT, offsetof(Vertex, normalDeltaU)},
            {12, 0, VK_FORMAT_R32G32B32_SFLOAT, offsetof(Vertex, normalDeltaV)},
            {13, 0, VK_FORMAT_R32G32_SFLOAT, offsetof(Vertex, uvBase)},
            {14, 0, VK_FORMAT_R32G32_SFLOAT, offsetof(Vertex, uvDeltaU)},
            {15, 0, VK_FORMAT_R32G32_SFLOAT, offsetof(Vertex, uvDeltaV)},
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
        VkPipelineColorBlendAttachmentState blendAttachments[7]{};
        for (auto& blend : blendAttachments) blend.colorWriteMask = VK_COLOR_COMPONENT_R_BIT | VK_COLOR_COMPONENT_G_BIT |
            VK_COLOR_COMPONENT_B_BIT | VK_COLOR_COMPONENT_A_BIT;
        VkPipelineColorBlendStateCreateInfo blend{VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO};
        blend.attachmentCount = uint32_t(std::size(blendAttachments));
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
        rasterKey.word(width);
        rasterKey.word(height);
        cachedPipeline(device,props,rasterKey,sampling.pipelineStore,"vk_raster",
            [&](VkPipelineCache cache) {
                return vkCreateGraphicsPipelines(device,cache,1,&pipelineInfo,nullptr,&gpu.pipeline);
            });
    }

    VkCommandPoolCreateInfo poolInfo{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    poolInfo.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
    poolInfo.queueFamilyIndex = queueFamily;
    vkCheck(vkCreateCommandPool(device, &poolInfo, nullptr, &gpu.commandPool), "vkCreateCommandPool");
    VkCommandBufferAllocateInfo commandAllocation{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    commandAllocation.commandPool = gpu.commandPool;
    commandAllocation.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
    commandAllocation.commandBufferCount = 3;
    VkCommandBuffer commands[3]{};
    vkCheck(vkAllocateCommandBuffers(device, &commandAllocation, commands), "vkAllocateCommandBuffers");
    VkFenceCreateInfo fenceInfo{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    vkCheck(vkCreateFence(device, &fenceInfo, nullptr, &gpu.fence), "vkCreateFence");
    auto recordRaster = [&](VkCommandBuffer command) {
        if (directShadow) {
            VkMemoryBarrier reuseBarrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            reuseBarrier.srcAccessMask = VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT
                                       | VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT;
            reuseBarrier.dstAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT
                                       | VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT;
            vkCmdPipelineBarrier(command,
                VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT | (sampling.materialSer ? VK_PIPELINE_STAGE_RAY_TRACING_SHADER_BIT_KHR : 0) | VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT
                    | VK_PIPELINE_STAGE_LATE_FRAGMENT_TESTS_BIT,
                VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT | VK_PIPELINE_STAGE_EARLY_FRAGMENT_TESTS_BIT,
                0, 1, &reuseBarrier, 0, nullptr, 0, nullptr);
        }
        VkClearValue clears[8]{};
        clears[0].color.float32[3] = 0;
        clears[1].color.float32[3] = 0;
        clears[2].color.float32[0] = 0;
        clears[3].color.uint32[0] = kMissId;
        clears[4].color.uint32[0] = kMissId;
        clears[7].depthStencil = {1.0f, 0};
        VkRenderPassBeginInfo renderBegin{VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO};
        renderBegin.renderPass = gpu.renderPass;
        renderBegin.framebuffer = gpu.framebuffer;
        renderBegin.renderArea = {{0, 0}, {width, height}};
        renderBegin.clearValueCount = uint32_t(std::size(clears));
        renderBegin.pClearValues = clears;
        vkCmdBeginRenderPass(command, &renderBegin, VK_SUBPASS_CONTENTS_INLINE);
        vkCmdBindPipeline(command, VK_PIPELINE_BIND_POINT_GRAPHICS, gpu.pipeline);
        VkViewport viewport{0, 0, float(width), float(height), 0, 1};
        VkRect2D scissor{{0, 0}, {width, height}};
        vkCmdSetViewport(command, 0, 1, &viewport);
        vkCmdSetScissor(command, 0, 1, &scissor);
        const VkDeviceSize vertexOffset = 0;
        vkCmdBindVertexBuffers(command, 0, 1, rasterStream.buffer ? &rasterStream.buffer : &gpu.vertices.buffer, &vertexOffset);
        const CameraPush camera = makeCameraPush(scene, rayPlanePosition);
        vkCmdPushConstants(command, gpu.pipelineLayout, VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT,
                           0, sizeof(camera), &camera);
        vkCmdDraw(command, uint32_t(vertices.size()), 1, 0, 0);
        vkCmdEndRenderPass(command);
    };
    auto recordGbufferReadback = [&](VkCommandBuffer command) {
        for (uint32_t attachment = 0; attachment < gpu.images.size(); ++attachment) {
            VkBufferImageCopy copy{};
            if (directShadow && attachment != 2 && attachment != 3 && attachment != 5) continue;
            copy.bufferOffset = !directShadow ? offsets[attachment] :
                (attachment == 2 ? 0 : (attachment == 3 ? scalarBytes : scalarBytes * 2));
            copy.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
            copy.imageExtent = {width, height, 1};
            vkCmdCopyImageToBuffer(command, gpu.images[attachment].image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                                   gpu.readback.buffer, 1, &copy);
        }
    };
    VkCommandBuffer transfers[2]{};
    auto& transfer = transfers[0];
    std::future<void> recorded;
    if (sampling.copyQueue) {
        poolInfo.queueFamilyIndex = sampling.families[1];
        vkCheck(vkCreateCommandPool(device, &poolInfo, nullptr, &gpu.copyPool), "copy pool");
        commandAllocation.commandPool = gpu.copyPool;
        commandAllocation.commandBufferCount = sampling.overlap ? 2 : 1;
        vkCheck(vkAllocateCommandBuffers(device, &commandAllocation, transfers), "copy commands");
        VkSemaphoreCreateInfo info{VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
        vkCheck(vkCreateSemaphore(device, &info, nullptr, &gpu.ready), "copy semaphore");
        if (sampling.overlap) {
            vkCheck(vkCreateSemaphore(device, &info, nullptr, &gpu.secondReady), "second copy semaphore");
            vkCheck(vkCreateFence(device, &fenceInfo, nullptr, &gpu.secondFence), "second copy fence");
        }
        recorded = std::async(std::launch::async, [&] {
            VkCommandBufferBeginInfo start{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
            for (unsigned i=0; i<commandAllocation.commandBufferCount; ++i) {
                vkCheck(vkBeginCommandBuffer(transfers[i], &start), "begin copy");
                rayQueryPass->recordCopy(transfers[i], i);
                vkCheck(vkEndCommandBuffer(transfers[i]), "end copy");
            }
        });
    }
    // Optional CPU power tradeoff for predictable, serialized resident draws.
    // Fence completion remains mandatory even when the estimate is wrong.
    const char* napOption=std::getenv("RT_VK_RESIDENT_NAP");
    const bool napEnabled=sampling.interactive && napOption && std::string_view(napOption)=="1";
    int napMs=0;
    uint64_t filmSerial=0;
    auto submitAndWait = [&](VkCommandBuffer command) {
        vkCheck(vkEndCommandBuffer(command), "vkEndCommandBuffer");
        VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
        submit.commandBufferCount = 1;
        submit.pCommandBuffers = &command;
        if (transfer) {
            if (recorded.valid()) recorded.get();
            submit.signalSemaphoreCount = 1;
            submit.pSignalSemaphores = &gpu.ready;
            vkCheck(vkQueueSubmit(queue, 1, &submit, VK_NULL_HANDLE), "graphics submit");
            VkPipelineStageFlags stage = VK_PIPELINE_STAGE_TRANSFER_BIT;
            VkSubmitInfo copy{VK_STRUCTURE_TYPE_SUBMIT_INFO};
            copy.waitSemaphoreCount = copy.commandBufferCount = 1;
            copy.pWaitSemaphores = &gpu.ready;
            copy.pWaitDstStageMask = &stage;
            copy.pCommandBuffers = &transfer;
            auto result = vkQueueSubmit(sampling.copyQueue, 1, &copy, gpu.fence);
            if (result != VK_SUCCESS) vkQueueWaitIdle(queue);
            vkCheck(result, "transfer submit");
        } else vkCheck(vkQueueSubmit(queue, 1, &submit, gpu.fence), "vkQueueSubmit");
        // A resident batch can legitimately exceed the single-draw timeout.
        // Never destroy either pool with pending work on the timeout path.
        // Studio records several frames inside one submission independently of
        // the outer frame loop. Preserve the finite single-frame allowance.
        const uint64_t count = rayQueryPass ? rayQueryPass->studioFrames() : 1u;
        const auto waitStart=std::chrono::steady_clock::now();
        if(napMs>0) std::this_thread::sleep_for(std::chrono::milliseconds(napMs));
        const auto wait = vkWaitForFences(device, 1, &gpu.fence, VK_TRUE,
                                          sampling.frames > 1 ? UINT64_MAX : count * 30'000'000'000ull);
        if(std::getenv("RT_STUDIO_TIMING") && rayQueryPass)
            std::cerr<<"studio_wait_ms="<<std::chrono::duration<double,std::milli>(
                std::chrono::steady_clock::now()-waitStart).count()<<" frames="<<count<<" result="<<wait<<"\n";
        if (wait != VK_SUCCESS) vkDeviceWaitIdle(device);
        vkCheck(wait, "vkWaitForFences");
    };

    VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    if (directShadow) {
        cpuPrepareMs = std::chrono::duration<double, std::milli>(
            std::chrono::steady_clock::now() - setupStart).count();
        rayQueryPass->setCpuPrepareMs(cpuPrepareMs);
    }
    VkCommandBuffer command = commands[0];
    vkCheck(vkBeginCommandBuffer(command, &begin), "vkBeginCommandBuffer(measure)");
    if(!early.submitted) geometry.record(command);
    if(rayOnly) {
        VkImageMemoryBarrier barriers[2]{};
        for(unsigned i=0;i<2;i++) {
            auto& b=barriers[i];
            b.sType=VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
            b.srcQueueFamilyIndex=b.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;
            b.oldLayout=VK_IMAGE_LAYOUT_UNDEFINED;
            b.newLayout=VK_IMAGE_LAYOUT_GENERAL;
            b.dstAccessMask=VK_ACCESS_SHADER_READ_BIT;
            b.image=gpu.images[i ? 3 : 0].image;
            b.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};
        }
        vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,
                             0,0,nullptr,0,nullptr,2,barriers);
    }
    if(sampling.roomCompact && transfer) throw std::runtime_error("compact room requires single queue");
    if(sampling.pendingMis && sampling.interactive)
        std::cout<<"mis_build_recording"<<std::endl;
    if (rayQueryPass) rayQueryPass->recordBuild(command,[&] {
        submitAndWait(command);
        vkCheck(vkResetFences(device,1,&gpu.fence),"reset compact fence");
        vkCheck(vkResetCommandBuffer(command,0),"reset compact commands");
        vkCheck(vkBeginCommandBuffer(command,&begin),"begin compact commands");
    });
    if (positionFetchBenchmark) {
        rayQueryPass->setPositionFetchActive(false);
        for (uint32_t warmupPair = 0; warmupPair < 2; ++warmupPair) {
            const bool fetchFirst = (warmupPair & 1u) != 0;
            for (int position = 0; position < 2; ++position) {
                rayQueryPass->setPositionFetchActive(position == 0 ? fetchFirst : !fetchFirst);
                rayQueryPass->recordDispatch(command, scene, true, false);
            }
        }
        struct SourceTimingSample { bool positionFetch; uint32_t begin; uint32_t end; uint32_t pair; };
        std::vector<SourceTimingSample> sourceSamples;
        uint32_t sampleIndex = 0;
        for (uint32_t pair = 0; pair < benchmarkPairs; ++pair) {
            const bool fetchFirst = (pair & 1u) != 0;
            for (int position = 0; position < 2; ++position) {
                const bool fetchMode = position == 0 ? fetchFirst : !fetchFirst;
                rayQueryPass->setPositionFetchActive(fetchMode);
                const uint32_t queryBegin = 2 + 2 * sampleIndex;
                const uint32_t queryEnd = queryBegin + 1;
                rayQueryPass->startWorkloadTimestamp(command, queryBegin);
                for (uint32_t repeat = 0; repeat < benchmarkRepeats; ++repeat)
                    rayQueryPass->recordDispatch(command, scene, true, false);
                rayQueryPass->startWorkloadTimestamp(command, queryEnd);
                sourceSamples.push_back({fetchMode, queryBegin, queryEnd, pair});
                ++sampleIndex;
            }
        }
        submitAndWait(command);
        rayQueryPass->printAsBuildTiming();
        for (const SourceTimingSample& sample : sourceSamples)
            std::cout << std::fixed << std::setprecision(6)
                      << "gpu_position_source_sample pair=" << sample.pair
                      << " source=" << (sample.positionFetch ? "position-fetch" : "vertex-buffer")
                      << " repeats=" << benchmarkRepeats
                      << " total_ms=" << rayQueryPass->elapsedMs(sample.begin, sample.end)
                      << " workload_ms=" << rayQueryPass->elapsedMs(sample.begin, sample.end) / benchmarkRepeats << "\n";

        rayQueryPass->setPositionFetchActive(false);
        vkCheck(vkResetFences(device, 1, &gpu.fence), "vkResetFences(vertex-buffer output)");
        command = commands[1];
        vkCheck(vkBeginCommandBuffer(command, &begin), "vkBeginCommandBuffer(vertex-buffer output)");
        rayQueryPass->recordDispatch(command, scene, true, true);
        submitAndWait(command);
        rayQueryPass->writeOutputs(bufferPfmPath, bufferVisibilityPath);

        rayQueryPass->setPositionFetchActive(true);
        vkCheck(vkResetFences(device, 1, &gpu.fence), "vkResetFences(position-fetch output)");
        command = commands[2];
        vkCheck(vkBeginCommandBuffer(command, &begin), "vkBeginCommandBuffer(position-fetch output)");
        rayQueryPass->recordDispatch(command, scene, true, true);
        submitAndWait(command);
        rayQueryPass->writeOutputs(fetchPfmPath, fetchVisibilityPath);
        return;
    }
    if (benchmarkPairs) {
        for (uint32_t warmupPair = 0; warmupPair < 2; ++warmupPair) {
            const bool fullFirst = (warmupPair & 1u) != 0;
            for (int position = 0; position < 2; ++position) {
                const bool fullMode = position == 0 ? fullFirst : !fullFirst;
                if (!fullMode) recordRaster(command);
                rayQueryPass->recordDispatch(command, scene, fullMode, false);
            }
        }
        struct TimingSample { bool fullMode; uint32_t begin; uint32_t end; uint32_t pair; };
        std::vector<TimingSample> samples;
        uint32_t sampleIndex = 0;
        for (uint32_t pair = 0; pair < benchmarkPairs; ++pair) {
            const bool fullFirst = (pair & 1u) != 0;
            for (int position = 0; position < 2; ++position) {
                const bool fullMode = position == 0 ? fullFirst : !fullFirst;
                const uint32_t queryBegin = 2 + 2 * sampleIndex;
                const uint32_t queryEnd = queryBegin + 1;
                rayQueryPass->startWorkloadTimestamp(command, queryBegin);
                for (uint32_t repeat = 0; repeat < benchmarkRepeats; ++repeat) {
                    if (!fullMode) recordRaster(command);
                    rayQueryPass->recordDispatch(command, scene, fullMode, false);
                }
                rayQueryPass->startWorkloadTimestamp(command, queryEnd);
                samples.push_back({fullMode, queryBegin, queryEnd, pair});
                ++sampleIndex;
            }
        }
        submitAndWait(command);
        rayQueryPass->printAsBuildTiming();
        for (const TimingSample& sample : samples)
            std::cout << std::fixed << std::setprecision(6)
                      << "gpu_timing_sample pair=" << sample.pair
                      << " mode=" << (sample.fullMode ? "full-ray" : "hybrid")
                      << " repeats=" << benchmarkRepeats
                      << " total_ms=" << rayQueryPass->elapsedMs(sample.begin, sample.end)
                      << " workload_ms=" << rayQueryPass->elapsedMs(sample.begin, sample.end) / benchmarkRepeats << "\n";

        vkCheck(vkResetFences(device, 1, &gpu.fence), "vkResetFences(hybrid output)");
        command = commands[1];
        vkCheck(vkBeginCommandBuffer(command, &begin), "vkBeginCommandBuffer(hybrid output)");
        recordRaster(command);
        rayQueryPass->recordDispatch(command, scene, false, true);
        submitAndWait(command);
        rayQueryPass->writeOutputs(directPfmPath, shadowVisibilityPath);

        vkCheck(vkResetFences(device, 1, &gpu.fence), "vkResetFences(full output)");
        command = commands[2];
        vkCheck(vkBeginCommandBuffer(command, &begin), "vkBeginCommandBuffer(full output)");
        rayQueryPass->recordDispatch(command, scene, true, true);
        submitAndWait(command);
        rayQueryPass->writeOutputs(fullPfmPath, fullVisibilityPath);
        return;
    }

    // Restart the sample sequence on the resident scene. Frame zero overwrites
    // the prior mean. Only the final batch transitions to transfer source.
    if(sampling.timingStream) rayQueryPass->startWorkloadTimestamp(command,5);
    // Independently randomize the first method in each two-batch block.
    std::mt19937 order(114);
    bool useReference=true;
    double lastMs=0, ratio=1;
    unsigned probes=0;
    bool flip=false;
    for(unsigned batch=1;batch<sampling.timingBatches;++batch) {
        if(sampling.stereo && (batch&1u)) flip=(order()&1u)!=0;
        if(!sampling.timingStream) rayQueryPass->startWorkloadTimestamp(command,2);
        const bool audit=!sampling.liveTune || batch<=4 || batch%8==0 || !lastMs;
        const bool paired=sampling.timingReference!=nullptr && audit;
        const bool referenceFirst=paired && (bool(batch&1u)!=flip);
        if(sampling.stereo && paired) std::cout<<"reference_first="<<int(referenceFirst)<<' ';
        for(unsigned pass=0;pass<(paired ? 2u : 1u);++pass) {
            const bool reference=paired ? referenceFirst==(pass==0) : sampling.liveTune && useReference;
            if(reference) rayQueryPass->swapTimingPipeline();
            for(unsigned f=0;f<sampling.frames;++f) {
                if(sampling.gpuMean) rayQueryPass->selectFrame(f);
                const unsigned end=sampling.timingStream ? 5+batch : 3+pass;
                const bool frameTiming=sampling.timingStream && sampling.stereo;
                const auto timestamp=frameTiming ? 6+(batch-1)*sampling.frames+f :
                    (f+1==sampling.frames ? end : UINT32_MAX);
                // Two warmup sweeps then symmetric blocks over the same resident scene.
                constexpr uint32_t workers[]={256,512,1024,2048,2048,1024,512,256};
                const uint32_t overrideCount=sampling.workerSweep && batch>2 ? workers[(batch-3)%8] : 0;
                rayQueryPass->recordDispatch(command,scene,true,false,timestamp,overrideCount);
            }
            if(reference) rayQueryPass->swapTimingPipeline();
        }
        if(sampling.timingStream) continue;
        submitAndWait(command);
        if(!sampling.timingReference) rayQueryPass->afterResolve(false);
        const unsigned start=referenceFirst ? 3 : 2;
        if(sampling.liveTune) {
            double t=rayQueryPass->elapsedMs(start,start+1);
            std::cout<<"live_mode="<<(paired ? "audit" : useReference ? "base" : "wave")<<" ";
            if(paired) {
                double base=rayQueryPass->elapsedMs(5-start,6-start);
                if(base>0 && t>0) {
                    ratio=probes ? .5*ratio+.5*t/base : t/base;
                    ++probes;
                    if(probes>=4 && ratio<.98) useReference=false;
                    if(ratio>1.01) useReference=true;
                }
                lastMs=useReference ? base : t;
            } else if(t>lastMs*1.1 || t<lastMs*.9) {
                lastMs=0;
                probes=0;
                useReference=true;
            } else lastMs=t;
        }
        std::cout<<"resident_batch="<<batch<<" batch_ms="<<rayQueryPass->elapsedMs(start,start+1);
        if(paired) std::cout<<" reference_ms="<<rayQueryPass->elapsedMs(5-start,6-start);
        std::cout<<std::endl;
        vkCheck(vkResetFences(device,1,&gpu.fence),"reset timing fence");
        vkCheck(vkResetCommandBuffer(command,0),"reset timing command");
        vkCheck(vkBeginCommandBuffer(command,&begin),"begin timing command");
        rayQueryPass->resetFrame(command);
    }
    if(sampling.liveTune && useReference) rayQueryPass->swapTimingPipeline();
    if (rayQueryPass) rayQueryPass->startWorkloadTimestamp(command, 2);
    if (sampling.average) {
        // Two pairs of images and staging buffers. Copy completion releases the
        // GPU image, while the CPU future separately releases the staging buffer.
        std::vector<Vec> sums(pixels);
        std::future<void> adding;
        VkFence fences[]{gpu.fence, gpu.secondFence};
        VkSemaphore ready[]{gpu.ready, gpu.secondReady};
        auto waitCopy = [&](unsigned slot) {
            vkCheck(vkWaitForFences(device, 1, &fences[slot], VK_TRUE, UINT64_MAX), "wait frame transfer");
        };
        try {
            for (unsigned frame=0; frame<sampling.frames; ++frame) {
                unsigned slot = sampling.overlap ? frame%2 : 0;
                if (frame) {
                    command = commands[slot];
                    vkCheck(vkResetCommandBuffer(command, 0), "reset frame commands");
                    vkCheck(vkBeginCommandBuffer(command, &begin), "begin frame");
                }
                rayQueryPass->selectFrame(frame);
                if (!fullPrimaryRay) recordRaster(command);
                rayQueryPass->recordDispatch(command, scene, fullPrimaryRay, true,
                    frame+1 == sampling.frames ? 3 : UINT32_MAX);
                vkCheck(vkResetFences(device, 1, &fences[slot]), "reset frame fence");
                if (!sampling.overlap) {
                    submitAndWait(command);
                    rayQueryPass->accumulate(0, sums);
                    continue;
                }
                vkCheck(vkEndCommandBuffer(command), "end frame");
                if (recorded.valid()) recorded.get();
                VkSubmitInfo draw{VK_STRUCTURE_TYPE_SUBMIT_INFO};
                draw.commandBufferCount = draw.signalSemaphoreCount = 1;
                draw.pCommandBuffers = &command;
                draw.pSignalSemaphores = &ready[slot];
                vkCheck(vkQueueSubmit(queue, 1, &draw, VK_NULL_HANDLE), "draw frame");

                // The draw can start before the older CPU sum has finished.
                if (adding.valid()) adding.get();
                VkPipelineStageFlags stage = VK_PIPELINE_STAGE_TRANSFER_BIT;
                VkSubmitInfo copy{VK_STRUCTURE_TYPE_SUBMIT_INFO};
                copy.commandBufferCount = copy.waitSemaphoreCount = 1;
                copy.pWaitSemaphores = &ready[slot];
                copy.pWaitDstStageMask = &stage;
                copy.pCommandBuffers = &transfers[slot];
                vkCheck(vkQueueSubmit(sampling.copyQueue, 1, &copy, fences[slot]), "copy frame");
                if (frame) {
                    waitCopy(slot^1);
                    adding = std::async(std::launch::async, [&, slot] {
                        rayQueryPass->accumulate(slot^1, sums);
                    });
                }
            }
            if (sampling.overlap) {
                unsigned last = (sampling.frames-1)%2;
                waitCopy(last);
                adding.get();
                rayQueryPass->accumulate(last, sums);
            }
        } catch (...) {
            vkDeviceWaitIdle(device);
            throw;
        }
        rayQueryPass->resolveFilm(directPfmPath, [&](size_t i) { return sums[i]/sampling.frames; });
        rayQueryPass->printAsBuildTiming();
        std::cout << "averaged_frames=" << sampling.frames << " frame_pipeline=" << sampling.overlap
                  << " readback_bytes=" << pixels*16ull*sampling.frames << "\n";
        return;
    }
    wave_studio::Slice slice(sampling.pathWave && !sampling.studio.empty() && !transfer &&
        sampling.frames==1 && (sampling.pathOptions&2050u)==2048u);
    for (uint32_t frame = 0; frame < sampling.frames; ++frame) {
        const bool last = frame + 1 == sampling.frames;
        if (sampling.gpuMean) rayQueryPass->selectFrame(frame);
        if (!fullPrimaryRay) {
            if (!sampling.screenReuse || frame==0) recordRaster(command);
            if (last && (!directShadow || sampling.guides)) recordGbufferReadback(command);
        }
        wave_studio::Flow flow(sampling.samples);
        const bool asyncFlow=sampling.pathWave && !sampling.studio.empty() && !transfer &&
            sampling.frames==1 && (sampling.pathOptions&2050u)==2048u && std::getenv("RT_STUDIO_FLOW");
        auto drain=[&] {
            if(!flow.pending) return;
            const auto start=std::chrono::steady_clock::now();
            vkCheck(vkWaitForFences(device,1,&gpu.fence,VK_TRUE,UINT64_MAX),"wait async batch");
            if(std::getenv("RT_STUDIO_TIMING")) std::cerr<<"studio_wait_ms="<<
                std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count()<<" async=1\n";
            vkCheck(vkResetFences(device,1,&gpu.fence),"reset async fence");
            flow.completed();
        };
        std::function<VkCommandBuffer()> yieldBatch;
        if(asyncFlow) flow.tune(sampling.samples);
        if(asyncFlow) yieldBatch=[&] {
            vkCheck(vkEndCommandBuffer(command),"end async batch");
            drain();
            VkSubmitInfo info{VK_STRUCTURE_TYPE_SUBMIT_INFO};
            info.commandBufferCount=1;
            info.pCommandBuffers=&command;
            vkCheck(vkQueueSubmit(queue,1,&info,gpu.fence),"submit async batch");
            flow.submitted();
            command=command==commands[0] ? commands[1] : commands[0];
            vkCheck(vkResetCommandBuffer(command,0),"reset async commands");
            vkCheck(vkBeginCommandBuffer(command,&begin),"begin async commands");
            return command;
        };
        else if(!sampling.studio.empty() && (slice.frames || std::getenv("RT_STUDIO_PACE")) && !transfer &&
           sampling.frames==1 && !(sampling.pathOptions&2u)) yieldBatch=[&] {
            slice.submit([&]{ submitAndWait(command); });
            vkCheck(vkResetFences(device,1,&gpu.fence),"reset batch fence");
            vkCheck(vkResetCommandBuffer(command,0),"reset batch commands");
            vkCheck(vkBeginCommandBuffer(command,&begin),"begin batch");
            return command;
        };
        try {
            if (rayQueryPass) rayQueryPass->recordDispatch(command, scene, fullPrimaryRay, last, last ? 3 : UINT32_MAX,0,yieldBatch,asyncFlow ? &flow : nullptr,slice.frames);
            drain();
        } catch(...) {
            if(flow.pending) vkDeviceWaitIdle(device);
            throw;
        }
    }
    if(rayQueryPass) rayQueryPass->recordPageFeedback(command);
    slice.submit([&]{ submitAndWait(command); });
    if (rayQueryPass) {
        rayQueryPass->savePages();
        if(sampling.timingStream) {
            const unsigned stride=sampling.stereo ? sampling.frames : 1u;
            for(unsigned b=1;b<sampling.timingBatches;++b) {
                double total=0;
                for(unsigned f=0;f<stride;++f) {
                    const unsigned q=5+(b-1)*stride+f;
                    double t=rayQueryPass->elapsedMs(q,q+1);
                    if(sampling.stereo) std::cout<<"view_ms="<<std::fixed<<std::setprecision(6)<<t<<"\n";
                    total+=t;
                }
                std::cout<<"resident_batch="<<b<<" batch_ms="<<total<<"\n";
            }
        }
        rayQueryPass->afterResolve(true);
        if(!sampling.lodSession && !sampling.interactive) rayQueryPass->writeOutputs(directPfmPath, shadowVisibilityPath);
        rayQueryPass->printAsBuildTiming();
        std::cout << std::fixed << std::setprecision(6)
                  << "gpu_workload mode=" << (fullPrimaryRay ? "full-ray" : "hybrid")
                  << " workload_ms=" << rayQueryPass->elapsedMs(2, 3)
                  << " frames=" << sampling.frames << " copy_queue=" << sampling.transfer
                  << " pipeline_setup=" << sampling.pipeline << "\n";
    }
    if(sampling.lodSession) {
        geometry.pending.clear();
        ray_lod::Request request;
        while(request.next()) {
            rayQueryPass->selectLod(request);
            vkCheck(vkResetFences(device,1,&gpu.fence),"reset LOD fence");
            vkCheck(vkResetCommandBuffer(command,0),"reset LOD batch");
            vkCheck(vkBeginCommandBuffer(command,&begin),"begin LOD batch");
            rayQueryPass->resetFrame(command);
            rayQueryPass->startWorkloadTimestamp(command,2);
            for(unsigned frame=0;frame<request.passes;++frame) {
                rayQueryPass->selectFrame(request.start+frame);
                // The six compact passes share the same scene, projection and
                // primary attachments. Rebuild once per request, never across views.
                if(!fullPrimaryRay && (!request.compact || request.metric!=7 || frame==0))
                    recordRaster(command);
                const bool last=frame+1==request.passes;
                rayQueryPass->recordDispatch(command,scene,fullPrimaryRay,last && request.save,last ? 3 : UINT32_MAX);
            }
            submitAndWait(command);
            if(request.save) rayQueryPass->writeOutputs(directPfmPath,shadowVisibilityPath);
            if(request.metric>1) rayQueryPass->reportLod();
            request.done(rayQueryPass->elapsedMs(2,3));
        }
        return;
    }
    if(sampling.interactive) {
        geometry.pending.clear();
        rt::LiveView view;
        view.variantCount=1u+unsigned(sampling.misShaders.size());
        const Vec eye=scene.eye,target=scene.target,originalUp=scene.up;
        const Vec front=unit(target-eye),right=unit(cross(front,scene.up)),up=cross(right,front);
        unsigned frame=0;
        if(sampling.studioService && timestampValidBits) {
            std::cout<<"studio_ready as_ms="<<rayQueryPass->elapsedMs(0,1)<<" warm_gpu_ms="<<rayQueryPass->elapsedMs(2,3);
            rayQueryPass->reportStudioModes();
            rayQueryPass->reportFilm();
            std::cout<<"\n";
        }
        if(!sampling.studioService || !timestampValidBits) {
            std::cout<<"viewport_ready";
            rayQueryPass->reportFilm();
            std::cout<<"\n";
        }
        // Only "continue" advances sampleFrame. The raster pass has no
        // sample-dependent input and its six images remain read-only in GENERAL.
        const bool retainRaster = !fullPrimaryRay && !sampling.studioService &&
            !sampling.poseTriangles && !sampling.history && !sampling.instanceTriangles &&
            !sampling.pathWave && std::getenv("RT_VIEW_RETAIN_RASTER");
        while(view.next(sampling.studioService ? &scene : nullptr,sampling.studioService ? int(sampling.studio[0]) : 0)) {
            if(view.accumulating || sampling.studioService) rayQueryPass->selectFrame(view.sampleFrame);
            else if(sampling.poseTriangles) rayQueryPass->selectFrame(frame++ & 1u);
            else if(sampling.history || sampling.sequenceFrames) rayQueryPass->selectFrame(frame++ % 16777216u);
            else rayQueryPass->selectFrame(0);
            auto start=std::chrono::steady_clock::now();
            scene.eye=eye+view.offset;
            scene.target=scene.eye+view.direction(front,right,up)*length(target-eye);
            rayQueryPass->selectMis(view.variant);
            scene.up=up;
            if(sampling.studioService && !view.yaw && !view.pitch) {
                scene.target=target+view.offset;
                scene.up=originalUp;
            }
            auto filmSignal=rayQueryPass->selectFilm(filmSerial);
            VkFence frameFence=gpu.fence;
            if(filmSignal) {
                if(!view.accumulating) throw std::runtime_error("CUDA ring requires camera accumulation");
                if(!gpu.secondFence) vkCheck(vkCreateFence(device,&fenceInfo,nullptr,&gpu.secondFence),"film fence");
                command=commands[filmSerial&1];
                if(filmSerial&1) frameFence=gpu.secondFence;
                if(filmSerial>=2 && vkGetFenceStatus(device,frameFence)!=VK_SUCCESS)
                    vkCheck(vkWaitForFences(device,1,&frameFence,VK_TRUE,UINT64_MAX),"reuse film slot");
            }
            vkCheck(vkResetFences(device,1,&frameFence),"reset view fence");
            vkCheck(vkResetCommandBuffer(command,0),"reset view");
            vkCheck(vkBeginCommandBuffer(command,&begin),"begin view");
            if(filmSignal && filmSerial) {
                // Scratch and accumulation remain ordered on the render queue.
                VkMemoryBarrier reuse{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
                reuse.srcAccessMask=VK_ACCESS_MEMORY_WRITE_BIT;
                reuse.dstAccessMask=VK_ACCESS_MEMORY_READ_BIT|VK_ACCESS_MEMORY_WRITE_BIT;
                vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,
                                     0,1,&reuse,0,nullptr,0,nullptr);
            }
            rayQueryPass->resetFrame(command);
            const auto updated=sampling.studioService ? rayQueryPass->updateStudio(command,view.edit,scene) : 0;
            rayQueryPass->startWorkloadTimestamp(command,2);
            const bool reuseRaster = retainRaster && view.accumulating && view.sampleFrame>0;
            if(!fullPrimaryRay && !reuseRaster) recordRaster(command);
            rayQueryPass->startWorkloadTimestamp(command,3);
            rayQueryPass->recordDispatch(command,scene,fullPrimaryRay,view.readback,4,0,{},nullptr,0,reuseRaster);
            if(sampling.studioService) rayQueryPass->startWorkloadTimestamp(command,5);
            auto waitStart=std::chrono::steady_clock::now();
            if(filmSignal) {
                vkCheck(vkEndCommandBuffer(command),"end film");
                VkSubmitInfo draw{VK_STRUCTURE_TYPE_SUBMIT_INFO};
                draw.commandBufferCount=1;
                draw.pCommandBuffers=&command;
                draw.signalSemaphoreCount=1;
                draw.pSignalSemaphores=&filmSignal;
                vkCheck(vkQueueSubmit(queue,1,&draw,frameFence),"submit film");
                std::cout<<"film_submitted "<<++filmSerial<<std::endl;
                continue;
            }
            submitAndWait(command);
            double wall=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();
            auto saveStart=std::chrono::steady_clock::now();
            if(view.save) rayQueryPass->writeOutputs(directPfmPath,shadowVisibilityPath);
            const double raster=timestampValidBits ? rayQueryPass->elapsedMs(2,3) : 0;
            const double shading=timestampValidBits ? rayQueryPass->elapsedMs(3,4) : 0;
            std::cout<<"view_done gpu_ms="<<raster+shading<<" wall_ms="<<wall<<" raster_ms="<<raster;
            rayQueryPass->observeShadow(shading);
            if(napEnabled) {
                // Back off quickly after a shorter draw. Ignore startup timing.
                const int target=static_cast<int>(std::clamp((raster+shading)*0.65,0.0,6.0));
                napMs=view.save ? 0 : std::min(napMs+1,target);
            }
            if(sampling.studioService) std::cout<<" copy_ms="<<(timestampValidBits ? rayQueryPass->elapsedMs(4,5) : 0.)
                     <<" fence_ms="<<std::chrono::duration<double,std::milli>(saveStart-waitStart).count()
                     <<" update_bytes="<<updated<<" save_ms="<<std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-saveStart).count();
            std::cout<<std::endl;
        }
        if(filmSerial) vkCheck(vkQueueWaitIdle(queue),"drain film");
    }
    if (sampling.guides) {
        std::ofstream stream(sampling.guides, std::ios::binary);
        stream.write(static_cast<const char*>(gpu.readback.mapped), std::streamsize(pixels * 24));
        stream.close();
        if (!stream) throw std::runtime_error("cannot write denoise guides");
    }
    if (directShadow) return;

    const auto* bytes = static_cast<const uint8_t*>(gpu.readback.mapped);
    const float* positions = reinterpret_cast<const float*>(bytes + offsets[0]);
    const float* normals = reinterpret_cast<const float*>(bytes + offsets[1]);
    const float* distances = reinterpret_cast<const float*>(bytes + offsets[2]);
    const uint32_t* materials = reinterpret_cast<const uint32_t*>(bytes + offsets[3]);
    const uint32_t* primitiveIds = reinterpret_cast<const uint32_t*>(bytes + offsets[4]);
    const float* shadingNormals = reinterpret_cast<const float*>(bytes + offsets[5]);
    const float* texcoords = reinterpret_cast<const float*>(bytes + offsets[6]);
    if (dumpPath) {
        std::ofstream dump(dumpPath);
        if (!dump) throw std::runtime_error(std::string("cannot create G-buffer TSV: ") + dumpPath);
        dump << std::setprecision(std::numeric_limits<float>::max_digits10);
        dump << "RT_GBUFFER_REFERENCE 3\nsize " << width << " " << height
             << "\npixel_center 0.5 0.5\nrow_order top_down\ndepth_convention unit_camera_ray_distance"
             << "\nmiss_id " << kMissId
             << "\ncolumns x y primitive_id edge plane_fallback position_x position_y position_z ray_distance material_id"
             << " geometric_nx geometric_ny geometric_nz shading_nx shading_ny shading_nz uv_u uv_v\n";
        for (uint32_t y = 0; y < height; ++y) for (uint32_t x = 0; x < width; ++x) {
            const size_t pixel = size_t(y) * width + x;
            const bool edge = positions[pixel * 4 + 3] == 2;
            const bool planeFallback = positions[pixel * 4 + 3] == 3;
            dump << x << " " << y << " " << primitiveIds[pixel] << " " << (edge ? 1 : 0) << " "
                 << (planeFallback ? 1 : 0) << " "
                 << positions[pixel * 4] << " " << positions[pixel * 4 + 1] << " "
                 << positions[pixel * 4 + 2] << " " << distances[pixel] << " " << materials[pixel] << " "
                 << normals[pixel * 4] << " " << normals[pixel * 4 + 1] << " " << normals[pixel * 4 + 2] << " "
                 << shadingNormals[pixel * 4] << " " << shadingNormals[pixel * 4 + 1] << " "
                 << shadingNormals[pixel * 4 + 2] << " " << texcoords[pixel * 4] << " "
                 << texcoords[pixel * 4 + 1] << "\n";
        }
    }
    uint64_t cpuHits = 0, gpuHits = 0, edgeFallback = 0, planeFallback = 0, idMismatches = 0;
    uint64_t strictPositionMismatches = 0, strictDistanceMismatches = 0;
    uint64_t strictValueMismatches = 0, valueMismatches = 0;
    double maxPositionError = 0, maxNormalError = 0, maxShadingNormalError = 0, maxUvError = 0, maxDepthError = 0;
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
        const Primitive& primitive = scene.primitives[size_t(hit.primitive)];
        const Vec geometricNormal = unit(cross(primitive.u, primitive.v));
        const Vec shadingNormal = primitive.shadingNormalAt(hit.p, geometricNormal);
        const auto uv = primitive.texcoordAt(hit.p, geometricNormal);
        const double posError = std::max({std::abs(double(positions[pixel * 4]) - hit.p.x),
                                          std::abs(double(positions[pixel * 4 + 1]) - hit.p.y),
                                          std::abs(double(positions[pixel * 4 + 2]) - hit.p.z)});
        const double normalError = std::max({std::abs(double(normals[pixel * 4]) - geometricNormal.x),
                                             std::abs(double(normals[pixel * 4 + 1]) - geometricNormal.y),
                                             std::abs(double(normals[pixel * 4 + 2]) - geometricNormal.z)});
        const double shadingNormalError = std::max({
            std::abs(double(shadingNormals[pixel * 4]) - shadingNormal.x),
            std::abs(double(shadingNormals[pixel * 4 + 1]) - shadingNormal.y),
            std::abs(double(shadingNormals[pixel * 4 + 2]) - shadingNormal.z)});
        const double uvError = std::max(std::abs(double(texcoords[pixel * 4]) - uv[0]),
                                        std::abs(double(texcoords[pixel * 4 + 1]) - uv[1]));
        const double depthError = std::abs(double(distances[pixel]) - hit.t);
        maxPositionError = std::max(maxPositionError, posError);
        maxNormalError = std::max(maxNormalError, normalError);
        maxShadingNormalError = std::max(maxShadingNormalError, shadingNormalError);
        maxUvError = std::max(maxUvError, uvError);
        maxDepthError = std::max(maxDepthError, depthError);
        if (posError > 3e-5) ++strictPositionMismatches;
        if (depthError > 3e-5) ++strictDistanceMismatches;
        if (posError > 3e-5 || normalError > 2e-6 || shadingNormalError > 2e-5
            || uvError > 2e-5 || depthError > 3e-5) ++strictValueMismatches;
        // Vertex positions are uploaded as float and rasterized barycentrics
        // are finite precision; the CPU reference intersects in double.
        if (posError > 5e-4 || normalError > 2e-6 || shadingNormalError > 5e-4
            || uvError > 5e-4 || depthError > 5e-4) ++valueMismatches;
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
              << " max_geometric_normal_error=" << maxNormalError
              << " max_shading_normal_error=" << maxShadingNormalError << " max_uv_error=" << maxUvError
              << " max_ray_distance_error=" << maxDepthError << "\n";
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
        std::cerr << "Setup options: [--pipeline-setup] [--copy-queue] [--resident-frames N] [--timing-batches N] [--room-nodes graph.txt] [--room-resolve resolve.spv box|quick|cuda] [--timing-stream] [--timing-reference compatible.spv] [--ray-only [--packed-vertices] [--film-pair] [--room-panels | --room-openings | --fixed-primary] [--film-step dx dy]] [--executable-stats] [--probe-deep-beauty] [--average-frames | --frame-pipeline | --gpu-mean [--adaptive-error relative [--variance-guard | --compact-active] [--firefly-resample | --adaptive-denoise | --split-denoise | --feedback-denoise | --iterative-denoise | --detail-denoise]]] [--allow-ambiguous-edges]\n";
        std::cerr << "usage: rt_nri_vk_gbuffer_probe scene.rt gbuffer.vert.spv gbuffer.frag.spv "
                     "[--position-mode interpolate|ray-plane] [--dump-tsv file.tsv] "
                     "[--direct-shadow compute.spv image.pfm [visibility.tsv] [--no-visibility [--light-mix-dir new-directory]]] "
                     "[--shader-lod] [--texture-lod] [--ray-lod off|quality|balanced|fast] [--instance-triangles count] [--mipmaps] [--ssaa 1..4] [--adaptive-area [--area-floor count]] [--glass-events events.pfm] [--denoise-guides guides.raw] [--mis] [--env-importance] [--area-samples 1..64] [--paired-rr] [--shadow-cv] [--shared-shadow] [--band-shadow | --world-gi | --compact-gi] [--previous-camera EX EY EZ TX TY TZ] [--indirect-bounces 1..4 (up to 8 with single-path room resolve) [--indirect-samples 1..64]] "
                     "[--direct-mode hybrid|full-ray] "
                     "[--position-fetch] "
                     "[--position-fetch-benchmark pairs buffer.pfm buffer.tsv fetch.pfm fetch.tsv] "
                     "[--shadow-segment original|offset-origin] "
                     "[--direct-benchmark pairs full-image.pfm full-visibility.tsv] [--benchmark-repeats count]\n";
        return 2;
    }
    bool rayPlanePosition = false;
    const char* dumpPath = nullptr;
    const char* directShaderPath = nullptr;
    const char* directPfmPath = nullptr;
    const char* shadowVisibilityPath = nullptr;
    bool fullPrimaryRay = false;
    bool directModeSpecified = false;
    bool offsetOriginSegment = false;
    bool shadowSegmentSpecified = false;
    const char* mixDir = nullptr;
    SamplingOptions sampling;
    bool noVisibility = false;
    bool positionFetch = false;
    bool compactTrianglePositions = false;
    uint32_t benchmarkPairs = 0;
    uint32_t positionFetchBenchmarkPairs = 0;
    uint32_t benchmarkRepeats = 32;
    const char* fullPfmPath = nullptr;
    const char* fullVisibilityPath = nullptr;
    const char* bufferPfmPath = nullptr;
    const char* bufferVisibilityPath = nullptr;
    const char* fetchPfmPath = nullptr;
    const char* fetchVisibilityPath = nullptr;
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
        } else if (option == "--direct-shadow" && i + 1 < argc && !directShaderPath) {
            directShaderPath = argv[i++];
            directPfmPath = argv[i++];
            if (i < argc && argv[i][0] != '-') shadowVisibilityPath = argv[i++];
        } else if ((option == "--indirect-bounces" || option == "--indirect-samples" || option == "--area-samples" || option == "--area-floor") && i < argc) {
            const bool isDepth = option == "--indirect-bounces";
            auto& value = option == "--area-floor" ? sampling.areaFloor :
                          isDepth ? sampling.bounces : (option == "--area-samples" ? sampling.areaSamples : sampling.samples);
            const char* input = argv[i++];
            const char* end = input + std::strlen(input);
            uint32_t parsed = 0;
            const auto result = std::from_chars(input, end, parsed);
            if (value || result.ec != std::errc{} || result.ptr != end || !parsed || parsed > (isDepth ? 8u : 64u)) {
                std::cerr << "invalid or duplicate " << option << "\n";
                return 2;
            }
            value = parsed;
        } else if (option == "--light-mix-dir" && i < argc && !mixDir) {
            mixDir = argv[i++];
        } else if (option == "--ssaa" && i < argc) {
            const std::string value = argv[i++];
            if (value != "1" && value != "2" && value != "3" && value != "4") {
                std::cerr << "--ssaa requires a side length in 1..4\n";
                return 2;
            }
            sampling.ssaa = uint32_t(value[0] - '0');
        } else if (option == "--instance-triangles" && i < argc) {
            const char* input = argv[i++];
            const char* end = input + std::strlen(input);
            const auto parsed = std::from_chars(input, end, sampling.instanceTriangles);
            if (parsed.ec != std::errc{} || parsed.ptr != end || !sampling.instanceTriangles) {
                std::cerr << "--instance-triangles requires a positive group size\n";
                return 2;
            }
        } else if (option == "--mipmaps") {
            sampling.mipmaps = true;
        } else if (option == "--adaptive-area") {
            sampling.adaptive = true;
        } else if (option == "--surface-guides") {
            sampling.surfaceGuides=true;
        } else if (option == "--denoise-guides" && i < argc && !sampling.guides) {
            sampling.guides = argv[i++];
        } else if (option == "--glass-events" && i < argc && !sampling.events) {
            sampling.events = argv[i++];
        } else if (option == "--env-importance") {
            sampling.envImportance = true;
        } else if (option == "--mis") {
            sampling.mis = true;
        } else if (option == "--firefly-resample") {
            sampling.resample = sampling.varianceGuard = true;
        } else if ((option=="--gi-load" || option=="--gi-save") && i<argc) {
            (option=="--gi-load"?sampling.giLoad:sampling.giSave)=argv[i++];
        } else if (option=="--path-studio") {
            sampling.pathWave=true; sampling.pathOptions|=512u;
            if(std::getenv("RT_STUDIO_NATIVE")) sampling.pathOptions|=2048u;
            else if(std::getenv("RT_STUDIO_TUBES")) sampling.pathOptions|=1024u;
            sampling.studio=wave_studio::read(argv[1]);
            wave_studio::profileTree(sampling.studio);
            if(std::getenv("RT_STUDIO_TIMING")) std::cerr<<"studio_sources="<<unsigned(sampling.studio[0])<<" aperture="<<sampling.studio[1]<<" focus="<<sampling.studio[2]<<"\n";
        } else if (option=="--path-stream") {
            sampling.pathWave=true; sampling.pathOptions|=258u;
        } else if (option=="--path-guide") {
            sampling.pathWave=true;
            sampling.pathOptions|=136u;
        } else if (option=="--path-split" || option=="--path-neural") {
            sampling.pathWave=true;
            sampling.pathOptions|=16u|(option=="--path-split" ? 32u : 64u);
        } else if (option=="--path-global" || option=="--path-half" || option=="--path-optics" || option=="--path-adaptive") {
            sampling.pathWave=true;
            sampling.pathOptions|=option=="--path-global" ? 2u : option=="--path-half" ? 4u : option=="--path-optics" ? 8u : 16u;
        } else if (option=="--path-wave" || option=="--path-wave-sort") {
            sampling.pathWave=true; sampling.forceBins=option=="--path-wave-sort";
        } else if (option=="--material-wavefront") {
            sampling.materialWave=true;
        } else if (option=="--material-ser") {
            sampling.materialSer=true;
        } else if (option=="--no-pipeline-cache") {
            sampling.pipelineStore.enabled=false;
        } else if (option=="--pipeline-cache-dir" && i<argc) {
            sampling.pipelineStore.directory=argv[i++];
        } else if (option=="--no-scene-specialization") {
            sampling.specializeScene=false;
        } else if (option == "--previous-camera" && i+6<=argc) {
            try {
                sampling.oldEye={std::stod(argv[i]),std::stod(argv[i+1]),std::stod(argv[i+2])};
                sampling.oldTarget={std::stod(argv[i+3]),std::stod(argv[i+4]),std::stod(argv[i+5])};
            } catch (const std::exception&) { return 2; }
            i+=6; sampling.previousCamera=true;
            sampling.giViews.emplace_back(sampling.oldEye,sampling.oldTarget);
        } else if (option == "--shared-shadow" || option == "--band-shadow" || option == "--screen-reuse" ||
                   option == "--compact-gi" || option == "--world-gi" || option == "--hybrid-cache" || option == "--radiance-cache" || option == "--hybrid-shadow-map" || option == "--hierarchical-z") {
            if(option=="--compact-gi") sampling.cacheFlags=0x00300000u;
            if(option=="--world-gi") sampling.cacheFlags=0x00200000u;
            if(option=="--hybrid-cache") sampling.cacheFlags=0x01c00000u;
            if(option=="--radiance-cache") sampling.cacheFlags=0x01000000u;
            if(option=="--hybrid-shadow-map") sampling.cacheFlags=0x00800000u;
            if(option=="--hierarchical-z") sampling.cacheFlags=0x00400000u;
            if(sampling.cacheFlags) sampling.screenReuse=true;
            if(option == "--screen-reuse") sampling.screenReuse=true;
            if(option != "--shared-shadow") sampling.bandShadow=true;
            sampling.sharedShadow = sampling.shadowCV = sampling.pairedRR = sampling.detailDenoise = sampling.iterativeDenoise =
                sampling.feedbackDenoise = sampling.splitDenoise = sampling.adaptiveDenoise = sampling.resample = sampling.varianceGuard = true;
        } else if (option == "--shadow-cv") {
            sampling.shadowCV = sampling.pairedRR = true;
        } else if (option == "--lod-session") {
            sampling.lodSession=true;
        } else if (option == "--shader-lod") {
            sampling.detailLod|=1u;
        } else if (option == "--texture-lod") {
            sampling.detailLod|=2u;
        } else if (option == "--ray-lod") {
            if(i>=argc) throw std::runtime_error("missing --ray-lod value");
            sampling.rayLod=ray_lod::parse(argv[i++]);
        } else if (option == "--paired-rr") {
            sampling.pairedRR = true;
        } else if (option == "--detail-denoise") {
            sampling.detailDenoise = sampling.iterativeDenoise = sampling.feedbackDenoise =
                sampling.splitDenoise = sampling.adaptiveDenoise = sampling.resample = sampling.varianceGuard = true;
        } else if (option == "--iterative-denoise") {
            sampling.iterativeDenoise = sampling.feedbackDenoise = sampling.splitDenoise =
                sampling.adaptiveDenoise = sampling.resample = sampling.varianceGuard = true;
        } else if (option == "--feedback-denoise") {
            sampling.feedbackDenoise = sampling.splitDenoise = sampling.adaptiveDenoise =
                sampling.resample = sampling.varianceGuard = true;
        } else if (option == "--split-denoise") {
            sampling.splitDenoise = sampling.adaptiveDenoise = sampling.resample = sampling.varianceGuard = true;
        } else if (option == "--adaptive-denoise") {
            sampling.adaptiveDenoise = sampling.resample = sampling.varianceGuard = true;
        } else if (option == "--variance-guard") {
            sampling.varianceGuard = true;
        } else if (option == "--compact-active") {
            sampling.varianceGuard = sampling.compactActive = true;
        } else if (option == "--gpu-mean") {
            sampling.gpuMean = true;
        } else if (option == "--adaptive-error" && i < argc) {
            std::string value = argv[i++];
            size_t end = 0;
            try { sampling.adaptiveError = std::stof(value, &end); }
            catch (const std::exception&) { return 2; }
            if (end != value.size() || !(sampling.adaptiveError > 0 && sampling.adaptiveError <= 1)) return 2;
            sampling.gpuMean = true;
        } else if (option == "--frame-pipeline") {
            sampling.average = sampling.transfer = sampling.overlap = true;
        } else if (option == "--average-frames") {
            sampling.average = true;
#ifdef RT_LIVE_NRD
        } else if (option=="--live-nrd" || option=="--live-nrd-flat") {
            sampling.flatNrd=option=="--live-nrd-flat";
            sampling.realtimeNrd=sampling.history=sampling.interactive=sampling.pipeline=sampling.localScene=true;
#endif
        } else if (option=="--temporal-view" || option=="--nrd-input") {
            sampling.history=sampling.interactive=sampling.pipeline=sampling.localScene=true;
            sampling.nrdInput=option=="--nrd-input";
        } else if (option == "--studio-service") {
            sampling.studioService=sampling.interactive=sampling.pipeline=sampling.localScene=true;
        } else if (option == "--triangle-queries") {
            sampling.triangleQueries=true;
        } else if (option == "--mis-pending") {
            sampling.pendingMis=true;
        } else if (option == "--mis-shader" && i<argc) {
            if(sampling.misShaders.size()>=3) throw std::runtime_error("at most three additional MIS shaders");
            sampling.misShaders.emplace_back(argv[i++]);
        } else if (option == "--interactive") {
            sampling.interactive=sampling.pipeline=sampling.localScene=true;
        } else if (option == "--probe-deep-beauty") {
            sampling.probeDeepBeauty=true;
        } else if (option == "--executable-stats") {
            sampling.executableStats=true;
        } else if (option == "--film-pair") {
            sampling.filmPair=true;
        } else if (option == "--packed-vertices") {
            sampling.packedVertices=true;
        } else if (option == "--room-connections") {
            sampling.connections=true;
        } else if (option == "--room-beam") {
            sampling.beam=true;
        } else if (option == "--room-stereo" || option.rfind("--room-stereo=",0)==0) {
            if(option.find('=')!=std::string::npos)
                sampling.offsets=room_parallax::parse(option.substr(option.find('=')+1));
            sampling.stereo=true;
        } else if (option == "--sequence-frames") {
            sampling.sequenceFrames=true;
        } else if (option == "--pose-triangles" && i<argc) {
            auto count=std::stoull(argv[i++]);
            if(!count || count>=0x800000u) return 2;
            sampling.poseTriangles=uint32_t(count);
        } else if (option == "--film-step" && i+1<argc) {
            sampling.filmShift=true;
            for(float& step:sampling.filmStep) {
                std::string value=argv[i++];
                size_t end=0;
                step=std::stof(value,&end);
                if(end!=value.size() || !std::isfinite(step) || std::abs(step)>16384.f) return 2;
            }
        } else if (option == "--fixed-primary") {
            sampling.fixedPrimary=sampling.roomOpenings=sampling.roomPanels=true;
        } else if (option == "--room-wide") {
            sampling.wideRoom=true;
        } else if (option=="--direct-tickets" || option=="--warp-tickets" || option=="--cluster-tickets" || option=="--duo-tickets") {
            sampling.tiles=true;
            sampling.ticketPhase=option=="--duo-tickets" ? 6 : option=="--cluster-tickets" ? 5 : option=="--warp-tickets" ? 4 : 3;
        } else if (option == "--tile-workers" && i<argc) {
            const char* input=argv[i++];
            const char* end=input+std::strlen(input);
            auto parsed=std::from_chars(input,end,sampling.tileWorkers);
            if(parsed.ec!=std::errc{} || parsed.ptr!=end || sampling.tileWorkers<64 || sampling.tileWorkers>8192)
                return 2;
        } else if (option == "--tile-worker-sweep") {
            sampling.workerSweep=true;
        } else if (option == "--room-tiles") {
            sampling.tiles=true;
        } else if (option == "--room-global") {
            sampling.globalRoom=true;
        } else if (option == "--room-overlap") {
            sampling.minimizeOverlap=true;
        } else if (option == "--room-live-tune") {
            sampling.liveTune=true;
        } else if (option == "--room-spatial" && i<argc) {
            sampling.spatialLeaf=uint32_t(std::stoul(argv[i++]));
            if(sampling.spatialLeaf<1024) return 2;
        } else if (option == "--room-bound") {
            sampling.roomBound=true;
        } else if (option == "--footprint-gi" || option == "--early-footprint-gi") {
            sampling.earlyGI=option=="--early-footprint-gi";
            sampling.footprintGI=true;
        } else if (option == "--room-compact") {
            sampling.roomCompact=true;
        } else if (option == "--room-lean") {
            sampling.roomLean=true;
        } else if (option == "--room-opaque") {
            sampling.roomOpaque=true;
        } else if (option == "--room-openings") {
            sampling.roomOpenings=sampling.roomPanels=true;
        } else if (option == "--room-panels") {
            sampling.roomPanels=true;
        } else if (option == "--ray-only") {
            sampling.rayOnly=true;
        } else if (option == "--local-scene") {
            sampling.localScene=true;
        } else if (option == "--pipeline-setup") {
            sampling.pipeline = true;
        } else if (option == "--copy-queue") {
            sampling.transfer = true;
        } else if (option == "--allow-ambiguous-edges") {
            sampling.ambiguousEdges = true;
        } else if (option == "--timing-reference" && i < argc) {
            sampling.timingReference=argv[i++];
        } else if (option == "--room-nodes" && i<argc) {
            sampling.nodeFile=argv[i++];
        } else if (option == "--room-resolve" && i+1<argc) {
            sampling.resolve=argv[i++];
            std::string mode=argv[i++];
            sampling.cudaFilter=mode=="cuda";
            sampling.quickFilter=mode=="quick";
            if(!sampling.cudaFilter && !sampling.quickFilter && mode!="box") return 2;
        } else if (option == "--timing-stream") {
            sampling.timingStream=true;
        } else if (option == "--timing-batches" && i < argc) {
            std::string count=argv[i++];
            if(count.empty() || count.size()>3 || count.find_first_not_of("0123456789")!=std::string::npos ||
               !(sampling.timingBatches=unsigned(std::stoul(count))) || sampling.timingBatches>256) return 2;
        } else if (option == "--resident-frames" && i < argc) {
            std::string count = argv[i++];
            if (count.empty() || count.size()>4 || count.find_first_not_of("0123456789")!=std::string::npos ||
                !(sampling.frames = uint32_t(std::stoul(count))) || sampling.frames>1024) return 2;
        } else if (option == "--no-visibility") {
            noVisibility = true;
        } else if (option == "--position-fetch") {
            positionFetch = true;
            compactTrianglePositions = true;
        } else if (option == "--position-fetch-benchmark" && i + 4 < argc && !positionFetchBenchmarkPairs) {
            try {
                const unsigned long parsed = std::stoul(argv[i++]);
                if (parsed < 3 || parsed > 1000) throw std::runtime_error("pair count out of range");
                positionFetchBenchmarkPairs = uint32_t(parsed);
            } catch (const std::exception&) {
                std::cerr << "position-fetch benchmark pair count must be between 3 and 1000\n";
                return 2;
            }
            bufferPfmPath = argv[i++];
            bufferVisibilityPath = argv[i++];
            fetchPfmPath = argv[i++];
            fetchVisibilityPath = argv[i++];
            positionFetch = true;
            compactTrianglePositions = true;
        } else if (option == "--triangle-positions" && i < argc) {
            const std::string source = argv[i++];
            if (source == "vertex-buffer") compactTrianglePositions = true;
            else if (source == "metadata") compactTrianglePositions = false;
            else {
                std::cerr << "triangle position source must be metadata or vertex-buffer\n";
                return 2;
            }
        } else if (option == "--direct-mode" && i < argc && !directModeSpecified) {
            const std::string mode = argv[i++];
            if (mode == "hybrid") fullPrimaryRay = false;
            else if (mode == "full-ray") fullPrimaryRay = true;
            else {
                std::cerr << "direct mode must be hybrid or full-ray\n";
                return 2;
            }
            directModeSpecified = true;
        } else if (option == "--shadow-segment" && i < argc && !shadowSegmentSpecified) {
            const std::string mode = argv[i++];
            if (mode == "original") offsetOriginSegment = false;
            else if (mode == "offset-origin") offsetOriginSegment = true;
            else {
                std::cerr << "shadow segment must be original or offset-origin\n";
                return 2;
            }
            shadowSegmentSpecified = true;
        } else if (option == "--direct-benchmark" && i + 2 < argc && !benchmarkPairs) {
            try {
                const unsigned long parsed = std::stoul(argv[i++]);
                if (parsed < 3 || parsed > 1000) throw std::runtime_error("pair count out of range");
                benchmarkPairs = uint32_t(parsed);
            } catch (const std::exception&) {
                std::cerr << "direct benchmark pair count must be between 3 and 1000\n";
                return 2;
            }
            fullPfmPath = argv[i++];
            fullVisibilityPath = argv[i++];
        } else if (option == "--benchmark-repeats" && i < argc) {
            try {
                const unsigned long parsed = std::stoul(argv[i++]);
                if (parsed < 1 || parsed > 4096) throw std::runtime_error("repeat count out of range");
                benchmarkRepeats = uint32_t(parsed);
            } catch (const std::exception&) {
                std::cerr << "benchmark repeat count must be between 1 and 4096\n";
                return 2;
            }
        } else {
            std::cerr << "invalid or incomplete option: " << option << "\n";
            return 2;
        }
    }
    if (directShaderPath && !rayPlanePosition) {
        std::cerr << "--direct-shadow requires --position-mode ray-plane\n";
        return 2;
    }
    if (directModeSpecified && !directShaderPath) {
        std::cerr << "--direct-mode requires --direct-shadow\n";
        return 2;
    }
    if (shadowSegmentSpecified && !directShaderPath) {
        std::cerr << "--shadow-segment requires --direct-shadow\n";
        return 2;
    }
    if(sampling.surfaceGuides && (!directShaderPath || !noVisibility || sampling.pathWave || sampling.interactive ||
        sampling.guides || sampling.gpuMean || sampling.resolve || sampling.history || sampling.frames!=1 ||
        sampling.cacheFlags || sampling.events || sampling.adaptive || sampling.adaptiveError || sampling.transfer ||
        sampling.materialSer || sampling.mis || benchmarkPairs || mixDir || transport::selection()))
        throw std::runtime_error("--surface-guides requires plain inline Vulkan rendering");
    if (sampling.guides && (!noVisibility || !directShaderPath || fullPrimaryRay || benchmarkPairs ||
        positionFetchBenchmarkPairs || std::string(sampling.guides) == directPfmPath ||
        (sampling.events && std::string(sampling.guides) == sampling.events))) {
        std::cerr << "--denoise-guides needs a separate file and hybrid --no-visibility mode\n";
        return 2;
    }
    if (sampling.events && (!noVisibility || !directShaderPath || std::string(sampling.events) == directPfmPath)) {
        std::cerr << "--glass-events requires --direct-shadow --no-visibility and a distinct output\n";
        return 2;
    }
    if (sampling.areaFloor && !sampling.adaptive) {
        std::cerr << "--area-floor requires --adaptive-area\n";
        return 2;
    }
    if (sampling.adaptive) {
        if (!sampling.areaSamples) sampling.areaSamples = 32;
        if (sampling.areaSamples < 16) {
            std::cerr << "--adaptive-area requires 16..64 area samples\n";
            return 2;
        }
        if (!sampling.areaFloor) sampling.areaFloor = sampling.areaSamples / 4;
        if (sampling.areaFloor < 4 || sampling.areaFloor >= sampling.areaSamples - 4) {
            std::cerr << "--area-floor must be at least 4 and below area-samples minus 4\n";
            return 2;
        }
    }
    if (sampling.mis) {
        if (sampling.areaSamples == 1) {
            std::cerr << "--mis requires area sampling with at least two points\n";
            return 2;
        }
        if (!sampling.areaSamples) sampling.areaSamples = 8;
    }
    if (!sampling.areaSamples) sampling.areaSamples = 1;
    if (sampling.areaSamples > 1) {
        if (!directShaderPath || !noVisibility || benchmarkPairs || positionFetchBenchmarkPairs ||
            (shadowSegmentSpecified && !offsetOriginSegment)) {
            std::cerr << "area sampling requires --direct-shadow --no-visibility with offset-origin and no benchmark\n";
            return 2;
        }
        offsetOriginSegment = true;
    }
    if(sampling.lodSession && (!sampling.gpuMean || sampling.frames!=2 || sampling.detailLod ||
        sampling.rayLod || sampling.timingBatches!=1 || sampling.interactive || sampling.adaptiveError ||
        sampling.resolve || sampling.mipmaps || benchmarkPairs || sampling.transfer))
        throw std::runtime_error("--lod-session needs two ordinary GPU mean frames");
    if((sampling.lodSession || sampling.rayLod || sampling.detailLod) && (!sampling.bounces || sampling.pairedRR || sampling.pathWave || sampling.roomPanels))
        throw std::runtime_error("--ray-lod requires ordinary indirect paths without paired RR");
    if (sampling.samples && !sampling.bounces) {
        std::cerr << "--indirect-samples requires --indirect-bounces\n";
        return 2;
    }
    if (sampling.bounces) {
        if (!directShaderPath || !noVisibility || benchmarkPairs || positionFetchBenchmarkPairs ||
            (shadowSegmentSpecified && !offsetOriginSegment)) {
            std::cerr << "indirect lighting requires --direct-shadow --no-visibility with offset-origin and no benchmark\n";
            return 2;
        }
        offsetOriginSegment = true;
        if (!sampling.samples) sampling.samples = 8;
    }
    if (mixDir && (!*mixDir || !noVisibility || !directShaderPath || benchmarkPairs || positionFetchBenchmarkPairs)) {
        std::cerr << "--light-mix-dir requires --direct-shadow and --no-visibility without benchmarks\n";
        return 2;
    }
    if (noVisibility && !directShaderPath) {
        std::cerr << "--no-visibility requires --direct-shadow\n";
        return 2;
    }
    if (positionFetch && !directShaderPath) {
        std::cerr << "--position-fetch requires --direct-shadow and a shader compiled with "
                     "-DNRI_COMPACT_TRIANGLE_DATA=1 -DNRI_POSITION_FETCH=1\n";
        return 2;
    }
    if (positionFetch) compactTrianglePositions = true;
    if (positionFetchBenchmarkPairs) {
        if (!positionFetch || !directShaderPath || benchmarkPairs || noVisibility) {
            std::cerr << "--position-fetch-benchmark requires direct-shadow with visibility output and cannot be combined with --direct-benchmark\n";
            return 2;
        }
        benchmarkPairs = positionFetchBenchmarkPairs;
    }
    if (noVisibility && shadowVisibilityPath) {
        std::cerr << "--no-visibility cannot be combined with a visibility TSV path\n";
        return 2;
    }
    if (directShaderPath && !noVisibility && !shadowVisibilityPath) {
        std::cerr << "--direct-shadow requires a visibility TSV path or --no-visibility\n";
        return 2;
    }
    if (benchmarkPairs && !directShaderPath) {
        std::cerr << "--direct-benchmark requires --direct-shadow\n";
        return 2;
    }
    if (benchmarkPairs && directModeSpecified) {
        std::cerr << "--direct-benchmark selects both modes; omit --direct-mode\n";
        return 2;
    }
    if (benchmarkPairs && noVisibility) {
        std::cerr << "--direct-benchmark requires visibility TSV output\n";
        return 2;
    }
    if (benchmarkRepeats != 32 && !benchmarkPairs) {
        std::cerr << "--benchmark-repeats requires --direct-benchmark\n";
        return 2;
    }
    nri::Device* nriDevice = nullptr;
    VkInstance instance = VK_NULL_HANDLE;
    VkDevice device = VK_NULL_HANDLE;
    try {
        Scene scene;
        if(sampling.realtimeNrd && sampling.nrdInput)
            throw std::runtime_error("choose external or live NRD");
        if(sampling.history && (fullPrimaryRay || sampling.events || sampling.materialWave ||
           sampling.materialSer || transport::selection()))
            throw std::runtime_error("live history requires hybrid pinhole beauty");
        if(sampling.localScene && !directShaderPath)
            throw std::runtime_error("local scene requires --direct-shadow");
        if(sampling.studioService && (!sampling.pathWave || !rt::studioServiceSupported(sampling.pathOptions) ||
            sampling.history))
            throw std::runtime_error("studio service needs local native adaptive Wavefront");
        if(!sampling.misShaders.empty() && (!sampling.interactive || sampling.poseTriangles || sampling.packedVertices || sampling.pathWave ||
           sampling.studioService || sampling.timingReference || !fullPrimaryRay || sampling.tiles || sampling.resolve))
            throw std::runtime_error("MIS variants require plain interactive full-ray");
        if(sampling.sequenceFrames && (!sampling.interactive || !fullPrimaryRay || !sampling.rayOnly ||
           sampling.history || sampling.poseTriangles || sampling.pathWave || sampling.studioService))
            throw std::runtime_error("--sequence-frames needs plain interactive full-ray without history or poses");
        if(sampling.poseTriangles && (!fullPrimaryRay || !sampling.rayOnly || !sampling.interactive || sampling.history || sampling.instanceTriangles ||
           sampling.spatialLeaf || sampling.roomCompact || sampling.studioService || sampling.pathOptions ||
           sampling.filmShift || sampling.studioClusters))
            throw std::runtime_error("--pose-triangles needs plain interactive full-ray and RT_TWO_POSES");
        if(sampling.interactive && (!noVisibility || sampling.frames!=1 || sampling.transfer ||
            sampling.guides || sampling.gpuMean || sampling.average || benchmarkPairs || mixDir ||
            (sampling.pathWave && !sampling.studioService) || sampling.cacheFlags || sampling.ssaa!=1))
            throw std::runtime_error("interactive requires one plain --no-visibility beauty frame");
        if ((sampling.transfer || sampling.frames > 1) && (!directShaderPath || benchmarkPairs))
            throw std::runtime_error("copy queue and resident frames require non-benchmark direct shadow");
        sampling.giScene=argv[1];
        if((sampling.giLoad || sampling.giSave) && (sampling.cacheFlags!=0x00300000u || (sampling.giLoad && sampling.previousCamera)))
            throw std::runtime_error("GI files require compact GI. Do not combine load with prior poses");
        if(sampling.giLoad) sampling.previousCamera=true;
        if(sampling.footprintGI && (sampling.cacheFlags!=0x00300000u || sampling.giViews.empty() || sampling.giLoad))
            throw std::runtime_error("--footprint-gi requires --compact-gi with --previous-camera");
        if(sampling.giViews.size()>1 && sampling.cacheFlags!=0x00300000u)
            throw std::runtime_error("Multiple prior poses require --compact-gi");
        if (sampling.screenReuse && ((sampling.previousCamera && !(sampling.cacheFlags&0x00200000u)) || fullPrimaryRay || !sampling.gpuMean || benchmarkPairs))
            throw std::runtime_error("--screen-reuse requires fixed hybrid GPU mean");
        if (sampling.previousCamera && (!sampling.bandShadow || !sampling.gpuMean))
            throw std::runtime_error("--previous-camera requires --band-shadow and GPU mean");
        if (sampling.varianceGuard && !sampling.adaptiveError)
            throw std::runtime_error("guarded sampling requires --adaptive-error");
        if (sampling.gpuMean && sampling.average) throw std::runtime_error("choose one averaging mode");
        if ((sampling.gpuMean || sampling.average) && (sampling.frames < 2 || !noVisibility || sampling.adaptive ||
            sampling.events || sampling.guides || mixDir || transport::selection()))
            throw std::runtime_error("frame averaging requires --resident-frames >=2, --no-visibility and plain beauty");
        rt::SceneUpload upload;
        const bool overlapLoad=sampling.pipeline || std::getenv("RT_OVERLAP_INIT");
        auto loading = std::async(overlapLoad ? std::launch::async : std::launch::deferred, [&] {
            upload.load(scene,argv[1],sampling.pipeline && directShaderPath);
            if (sampling.ssaa != 1) {
                if (!directShaderPath || !noVisibility || benchmarkPairs || positionFetchBenchmarkPairs)
                    throw std::runtime_error("--ssaa requires --direct-shadow --no-visibility without benchmarks");
                if (uint64_t(scene.width) * scene.height * sampling.ssaa * sampling.ssaa > UINT32_MAX)
                    throw std::runtime_error("supersampled film exceeds shader indexing");
                scene.width *= sampling.ssaa;
                scene.height *= sampling.ssaa;
            }
            rt::StartupStage stage{"cpu_accel"};
            if (sampling.pipeline && directShaderPath) scene.prepareLights();
            else scene.build();
        });
        if (!overlapLoad) loading.get();
        std::vector<Vertex> preparedVertices;
        if(sampling.pathWave && !sampling.interactive && std::getenv("RT_PREPARE_VERTICES")) {
            if(loading.valid()) loading.get();
            rt::StartupStage stage{"early_vertices"};
            preparedVertices=buildVertices(scene);
        }
        rt::StartupStage deviceStage{"device"};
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
        std::vector<const char*> rayQueryExtensions = {VK_KHR_ACCELERATION_STRUCTURE_EXTENSION_NAME,
            VK_KHR_DEFERRED_HOST_OPERATIONS_EXTENSION_NAME, VK_KHR_RAY_QUERY_EXTENSION_NAME};
        if(sampling.pathWave && loading.valid()) loading.get();
        if(sampling.pathWave && (!directShaderPath || !noVisibility || !sampling.bounces ||
            sampling.frames!=1 || sampling.events || sampling.guides || sampling.adaptive || transport::selection() ||
            !sampling.specializeScene || sampling.gpuMean || sampling.adaptiveError || sampling.materialSer ||
            sampling.materialWave || positionFetch || compactTrianglePositions || (fullPrimaryRay && !sampling.rayOnly) ||
            benchmarkPairs || mixDir || scene.aperture!=0))
            throw std::runtime_error("Path wave needs static pinhole direct-shadow, --no-visibility and --indirect-bounces");
        if(sampling.triangleQueries) {
            if(!directShaderPath || positionFetch || sampling.materialSer || !sampling.interactive)
                throw std::runtime_error("triangle queries require interactive compute");
            rayQueryExtensions.push_back(VK_KHR_RAY_TRACING_PIPELINE_EXTENSION_NAME);
        }
        if(sampling.materialWave || sampling.materialSer) {
            if(!directShaderPath || !sampling.compactActive || sampling.cacheFlags!=0x00300000u ||
               !sampling.specializeScene || !sampling.splitDenoise || sampling.previousCamera || sampling.giSave ||
               positionFetch || compactTrianglePositions || fullPrimaryRay || benchmarkPairs || mixDir)
                throw std::runtime_error("Material scheduling requires static hybrid compact GI with --compact-active and split denoise");
            if(sampling.materialSer) {
                rayQueryExtensions.push_back(VK_KHR_RAY_TRACING_PIPELINE_EXTENSION_NAME);
                rayQueryExtensions.push_back(VK_NV_RAY_TRACING_INVOCATION_REORDER_EXTENSION_NAME);
            }
        }
        VkPhysicalDevicePipelineExecutablePropertiesFeaturesKHR inspect{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PIPELINE_EXECUTABLE_PROPERTIES_FEATURES_KHR};
        if(sampling.executableStats) {
            if(!directShaderPath || sampling.pipelineStore.active() || sampling.timingReference || sampling.materialSer)
                throw std::runtime_error("--executable-stats needs an uncached compute pass");
            rayQueryExtensions.push_back(VK_KHR_PIPELINE_EXECUTABLE_PROPERTIES_EXTENSION_NAME);
            VkPhysicalDeviceFeatures2 available{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2};
            available.pNext=&inspect;
            vkGetPhysicalDeviceFeatures2(physical,&available);
            if(!inspect.pipelineExecutableInfo) throw std::runtime_error("pipelineExecutableInfo unsupported");
        }
#ifdef _WIN32
        if(sampling.interactive && std::getenv("RT_STUDIO_CUDA_FILM") && !sampling.cudaFilter) {
            rayQueryExtensions.push_back(VK_KHR_EXTERNAL_MEMORY_WIN32_EXTENSION_NAME);
            if(std::getenv("RT_STUDIO_CUDA_RING"))
                rayQueryExtensions.push_back(VK_KHR_EXTERNAL_SEMAPHORE_WIN32_EXTENSION_NAME);
        }
#endif
        if(sampling.cudaFilter) {
#ifdef RT_ROOM_OIDN
            HMODULE library=LoadLibraryW(L"OpenImageDenoise.dll");
            if(!library) throw std::runtime_error("Add the OIDN SDK bin directory to PATH");
            const bool supportsImport=GetProcAddress(library,"oidnNewSharedBufferFromWin32Handle")!=nullptr;
            FreeLibrary(library);
            if(!supportsImport) throw std::runtime_error("OIDN missing Win32 shared buffer import");
            rayQueryExtensions.push_back(VK_KHR_EXTERNAL_MEMORY_WIN32_EXTENSION_NAME);
#else
            throw std::runtime_error("Configure with RT_ROOM_OIDN for Windows CUDA resolve");
#endif
        }
#ifdef VK_NV_cluster_acceleration_structure
        VkPhysicalDeviceClusterAccelerationStructureFeaturesNV clusterFeature{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_CLUSTER_ACCELERATION_STRUCTURE_FEATURES_NV};
#endif
        VkPhysicalDeviceShaderSMBuiltinsFeaturesNV smFeature{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SHADER_SM_BUILTINS_FEATURES_NV};
        if (positionFetch) rayQueryExtensions.push_back(VK_KHR_RAY_TRACING_POSITION_FETCH_EXTENSION_NAME);
        if (directShaderPath) {
            uint32_t extensionCount = 0;
            vkCheck(vkEnumerateDeviceExtensionProperties(physical, nullptr, &extensionCount, nullptr),
                    "vkEnumerateDeviceExtensionProperties(count)");
            std::vector<VkExtensionProperties> extensions(extensionCount);
            vkCheck(vkEnumerateDeviceExtensionProperties(physical, nullptr, &extensionCount, extensions.data()),
                    "vkEnumerateDeviceExtensionProperties");
            if(((sampling.pathWave && (std::getenv("RT_STUDIO_TIMING") || std::getenv("RT_AS_PACK"))) ||
                ((sampling.interactive || (sampling.pathOptions&512u) || (sampling.pathWave && std::getenv("RT_GRID_WAVE"))) && std::getenv("RT_STUDIO_STAGES"))) && std::any_of(extensions.begin(),extensions.end(),[](const auto& e) {
                return !std::strcmp(e.extensionName,VK_EXT_MEMORY_BUDGET_EXTENSION_NAME);
            })) {
                rayQueryExtensions.push_back(VK_EXT_MEMORY_BUDGET_EXTENSION_NAME);
                sampling.studioBudget=true;
            }
            if(sampling.interactive && !(sampling.pathOptions&512u) && std::getenv("RT_FILTER_PARTITION")) {
                VkPhysicalDeviceSubgroupProperties sg{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_PROPERTIES};
                VkPhysicalDeviceProperties2 props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
                props.pNext=&sg;
                vkGetPhysicalDeviceProperties2(physical,&props);
                const auto mask=VK_SUBGROUP_FEATURE_BALLOT_BIT|VK_SUBGROUP_FEATURE_SHUFFLE_BIT|
                                VK_SUBGROUP_FEATURE_PARTITIONED_BIT_NV;
                if(!(sg.supportedStages&VK_SHADER_STAGE_COMPUTE_BIT) || (sg.supportedOperations&mask)!=mask ||
                   !std::any_of(extensions.begin(),extensions.end(),[](const auto& e) {
                       return !std::strcmp(e.extensionName,VK_NV_SHADER_SUBGROUP_PARTITIONED_EXTENSION_NAME);
                   }))
                    throw std::runtime_error("Wave filter requires compute partition, ballot and shuffle support");
                rayQueryExtensions.push_back(VK_NV_SHADER_SUBGROUP_PARTITIONED_EXTENSION_NAME);
            }
            if(sampling.pathOptions&512u) {
#ifdef VK_NV_cluster_acceleration_structure
                if(std::getenv("RT_STUDIO_CLAS") && sampling.studioService && (sampling.pathOptions&2048u)
                    && !sampling.spatialLeaf && !sampling.roomCompact && !sampling.roomLean && !sampling.roomOpaque
                    && !std::getenv("RT_STUDIO_WAVE") && !std::getenv("RT_STUDIO_PARTITION")
                    && !std::getenv("RT_STUDIO_CACHE") && !std::strcmp(wave_studio::suffix(sampling.pathOptions),".wave")
                    && std::any_of(extensions.begin(),extensions.end(),[](const auto& e){
                        return !std::strcmp(e.extensionName,VK_NV_CLUSTER_ACCELERATION_STRUCTURE_EXTENSION_NAME);
                    })) {
                    VkPhysicalDeviceFeatures2 f{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2,&clusterFeature};
                    vkGetPhysicalDeviceFeatures2(physical,&f);
                    if(clusterFeature.clusterAccelerationStructure) {
                        rayQueryExtensions.push_back(VK_NV_CLUSTER_ACCELERATION_STRUCTURE_EXTENSION_NAME);
                        sampling.studioClusters=true;
                    }
                }
#endif
                VkPhysicalDeviceSubgroupProperties sg{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_PROPERTIES};
                VkPhysicalDeviceProperties2 props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
                props.pNext=&sg;
                vkGetPhysicalDeviceProperties2(physical,&props);
                const auto supports=[&](VkSubgroupFeatureFlags mask) {
                    return (sg.supportedStages&VK_SHADER_STAGE_COMPUTE_BIT) && (sg.supportedOperations&mask)==mask;
                };
                const auto basic=VK_SUBGROUP_FEATURE_BASIC_BIT|VK_SUBGROUP_FEATURE_BALLOT_BIT|VK_SUBGROUP_FEATURE_ARITHMETIC_BIT;
                if(std::getenv("RT_STUDIO_SM") && sampling.studioService && !sampling.studioClusters &&
                    !std::getenv("RT_STUDIO_WAVE") && !std::getenv("RT_STUDIO_PARTITION") &&
                    !std::strcmp(wave_studio::suffix(sampling.pathOptions),".wave") &&
                    supports(VK_SUBGROUP_FEATURE_BASIC_BIT|VK_SUBGROUP_FEATURE_BALLOT_BIT) &&
                    std::any_of(extensions.begin(),extensions.end(),[](const auto& e) {
                        return !std::strcmp(e.extensionName,VK_NV_SHADER_SM_BUILTINS_EXTENSION_NAME);
                    })) {
                    VkPhysicalDeviceFeatures2 f{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2,&smFeature};
                    vkGetPhysicalDeviceFeatures2(physical,&f);
                    VkPhysicalDeviceShaderSMBuiltinsPropertiesNV sm{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SHADER_SM_BUILTINS_PROPERTIES_NV};
                    VkPhysicalDeviceProperties2 hw{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2,&sm};
                    vkGetPhysicalDeviceProperties2(physical,&hw);
                    if(smFeature.shaderSMBuiltins && sm.shaderSMCount && sm.shaderSMCount<=256) {
                        rayQueryExtensions.push_back(VK_NV_SHADER_SM_BUILTINS_EXTENSION_NAME);
                        sampling.studioSM=sm.shaderSMCount;
                    }
                }
                sampling.studioWave=std::getenv("RT_STUDIO_WAVE") && supports(basic);
                sampling.studioBallot=sampling.studioWave && !std::strcmp(std::getenv("RT_STUDIO_WAVE"),"ballot")
                    && !std::getenv("RT_STUDIO_PARTITION");
                if(std::getenv("RT_STUDIO_PARTITION") && supports(basic|VK_SUBGROUP_FEATURE_SHUFFLE_BIT|VK_SUBGROUP_FEATURE_PARTITIONED_BIT_NV)
                   && std::any_of(extensions.begin(),extensions.end(),[](const auto& e) {
                       return !std::strcmp(e.extensionName,VK_NV_SHADER_SUBGROUP_PARTITIONED_EXTENSION_NAME);
                   })) {
                    rayQueryExtensions.push_back(VK_NV_SHADER_SUBGROUP_PARTITIONED_EXTENSION_NAME);
                    sampling.studioPartition=true;
                }
                VkPhysicalDeviceVulkan13Features f13{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES};
                VkPhysicalDeviceFeatures2 f{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2};
                f.pNext=&f13;
                vkGetPhysicalDeviceFeatures2(physical,&f);
                sampling.studioSync=std::getenv("RT_STUDIO_SYNC") && f13.synchronization2 &&
                    props.properties.apiVersion>=VK_API_VERSION_1_3 && !(sampling.pathOptions&2u) && !sampling.materialSer;
                sampling.studioWide=sampling.studioSync && std::string(std::getenv("RT_STUDIO_SYNC"))=="wide";
            }
            for (const char* required : rayQueryExtensions) {
                const bool available = std::any_of(extensions.begin(), extensions.end(), [required](const auto& extension) {
                    return std::strcmp(extension.extensionName, required) == 0;
                });
                if (!available) throw std::runtime_error(std::string("required Vulkan extension unavailable: ") + required);
            }
            VkPhysicalDeviceRayQueryFeaturesKHR supportedRay{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_QUERY_FEATURES_KHR};
            VkPhysicalDeviceAccelerationStructureFeaturesKHR supportedAS{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_FEATURES_KHR};
            VkPhysicalDeviceVulkan12Features supported12{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES};
            VkPhysicalDeviceRayTracingPositionFetchFeaturesKHR supportedPositionFetch{
                VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_POSITION_FETCH_FEATURES_KHR};
            supported12.pNext = &supportedAS;
            supportedAS.pNext = &supportedRay;
            supportedRay.pNext = positionFetch ? &supportedPositionFetch : nullptr;
            VkPhysicalDeviceRayTracingPipelineFeaturesKHR culling{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_PIPELINE_FEATURES_KHR};
            if(sampling.triangleQueries) supportedRay.pNext=&culling;
            VkPhysicalDeviceFeatures2 supported{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2};
            supported.pNext = &supported12;
            vkGetPhysicalDeviceFeatures2(physical, &supported);
            if(sampling.triangleQueries && !culling.rayTraversalPrimitiveCulling)
                throw std::runtime_error("triangle queries need rayTraversalPrimitiveCulling");
            if (!supportedRay.rayQuery || !supportedAS.accelerationStructure || !supported12.bufferDeviceAddress)
                throw std::runtime_error("ray query, acceleration structure, or buffer device address feature unavailable");
            if (positionFetch && !supportedPositionFetch.rayTracingPositionFetch)
                throw std::runtime_error("VK_KHR_ray_tracing_position_fetch is present but rayTracingPositionFetch is unsupported");
        }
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
        const uint32_t timestampValidBits = families[queueFamily].timestampValidBits;
        if (directShaderPath && !timestampValidBits)
            throw std::runtime_error("selected queue family does not support timestamps");
        const float priority = 1;
        VkDeviceQueueCreateInfo queueInfo{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
        sampling.families[0]=queueFamily;
        queueInfo.queueFamilyIndex = queueFamily;
        queueInfo.queueCount = 1;
        queueInfo.pQueuePriorities = &priority;
        VkPhysicalDeviceVulkan13Features features13{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES};
        features13.dynamicRendering = VK_TRUE;
        features13.synchronization2 = VK_TRUE;
        VkPhysicalDeviceVulkan12Features features12{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES};
        VkPhysicalDeviceAccelerationStructureFeaturesKHR accelerationFeatures{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_FEATURES_KHR};
        VkPhysicalDeviceRayTracingPipelineFeaturesKHR serPipeline{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_PIPELINE_FEATURES_KHR};
        VkPhysicalDeviceRayTracingInvocationReorderFeaturesNV serFeature{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_INVOCATION_REORDER_FEATURES_NV};
        VkPhysicalDeviceRayQueryFeaturesKHR rayQueryFeatures{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_QUERY_FEATURES_KHR};
        VkPhysicalDeviceRayTracingPositionFetchFeaturesKHR positionFetchFeatures{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_POSITION_FETCH_FEATURES_KHR};
        if (directShaderPath) {
            features13.pNext = &features12;
            features12.bufferDeviceAddress = VK_TRUE;
            features12.pNext = &accelerationFeatures;
            accelerationFeatures.accelerationStructure = VK_TRUE;
            accelerationFeatures.pNext = &rayQueryFeatures;
            rayQueryFeatures.rayQuery = VK_TRUE;
            if(sampling.triangleQueries) {
                rayQueryFeatures.pNext=&serPipeline;
                serPipeline.rayTraversalPrimitiveCulling=VK_TRUE;
            }
            if(sampling.materialSer) {
                rayQueryFeatures.pNext=&serPipeline;
                serPipeline.rayTracingPipeline=VK_TRUE;
                serPipeline.pNext=&serFeature;
                serFeature.rayTracingInvocationReorder=VK_TRUE;
            }
            if (positionFetch) {
                rayQueryFeatures.pNext = &positionFetchFeatures;
                positionFetchFeatures.rayTracingPositionFetch = VK_TRUE;
            }
        }
        VkDeviceCreateInfo deviceInfo{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
        if(sampling.executableStats) {
            inspect.pNext=features13.pNext;
            features13.pNext=&inspect;
        }
#ifdef VK_NV_cluster_acceleration_structure
        if(sampling.studioClusters) {
            clusterFeature.pNext=features13.pNext;
            features13.pNext=&clusterFeature;
        }
#endif
        if(sampling.studioSM) {
            smFeature.pNext=features13.pNext;
            features13.pNext=&smFeature;
        }
        deviceInfo.pNext = &features13;
        deviceInfo.queueCreateInfoCount = 1;
        VkDeviceQueueCreateInfo requested[2]{queueInfo,queueInfo};
        if (sampling.transfer) {
            for (uint32_t family = 0; family < families.size(); ++family) {
                const auto flags = families[family].queueFlags;
                if ((flags & VK_QUEUE_TRANSFER_BIT) && !(flags & (VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT))) {
                    sampling.families[0] = queueFamily;
                    sampling.families[1] = requested[1].queueFamilyIndex = family;
                    deviceInfo.queueCreateInfoCount = 2;
                    break;
                }
            }
            if (deviceInfo.queueCreateInfoCount != 2) throw std::runtime_error("no transfer-only queue");
        }
        deviceInfo.pQueueCreateInfos = requested;
        if (directShaderPath) {
            deviceInfo.enabledExtensionCount = uint32_t(rayQueryExtensions.size());
            deviceInfo.ppEnabledExtensionNames = rayQueryExtensions.data();
        }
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
        if (sampling.transfer) vkGetDeviceQueue(device, sampling.families[1], 0, &sampling.copyQueue);
        deviceStage.finish();
        if (loading.valid()) loading.get();
        if((sampling.pathOptions&2048u) && std::getenv("RT_STUDIO_NAS")) sampling.pathOptions|=1024u;
        if(sampling.pathOptions&2048u) sampling.pathOptions|=wave_studio::experiments(sampling.pathOptions)|wave_studio::fiberTable(scene,sampling.studio);
        wave_studio::meshProposal(scene,sampling.studio);
        sampling.wrapper=&creation;
        render(scene, upload, std::move(preparedVertices), argv[2], argv[3], physical, device, queue, queueFamily,
               timestampValidBits, dumpPath, rayPlanePosition, directShaderPath, directPfmPath,
               shadowVisibilityPath, fullPrimaryRay, offsetOriginSegment, !noVisibility, positionFetch,
               compactTrianglePositions,
               benchmarkPairs, benchmarkRepeats,
               fullPfmPath, fullVisibilityPath, positionFetchBenchmarkPairs != 0,
               bufferPfmPath, bufferVisibilityPath, fetchPfmPath, fetchVisibilityPath, mixDir, sampling);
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
