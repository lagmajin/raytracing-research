#define NOMINMAX
#define VK_USE_PLATFORM_WIN32_KHR
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_5.h>
#include <wrl/client.h>
#include <vulkan/vulkan.h>
#include <algorithm>
#include <cstring>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>
#include "display_dxil.h"
#include "display_spirv.h"

namespace {
using Microsoft::WRL::ComPtr;
void check(long result,const char* what) {
    if(result<0) throw std::runtime_error(std::string(what)+" ("+std::to_string(result)+")");
}
#define TRY(call) check((call),#call)

struct View {
    HANDLE input{},meanHandle{};
    struct Params {
        UINT sw,sh,width,height,vw,vh,pitch,batch;
        float exposure;
        UINT stage,slot;
    } pc{};
    UINT64 filmSize() const { return UINT64(pc.sw)*pc.sh*32; }
    virtual void download(bool,void*)=0;
    template<class F> void dispatch(F launch) {
        bool scaled=pc.vw!=pc.sw || pc.vh!=pc.sh;
        if(scaled && pc.batch && pc.batch!=UINT_MAX) {
            pc.stage=1;
            launch((pc.sw+15)/16,(pc.sh+15)/16);
        }
        pc.stage=scaled?2:0;
        launch((w+15)/16,(h+15)/16);
    }
    HANDLE shared{};
    UINT64 bytes{};
    UINT w{},h{},pitch{};
    virtual ~View(){ if(shared) CloseHandle(shared); }
    virtual void init(HWND,const LUID&)=0;
    virtual void show(bool)=0;
};

struct Dx final : View {
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12Fence> fence;
    ComPtr<IDXGISwapChain3> chain;
    ComPtr<ID3D12Resource> buffer;
#include "display_dx.inc"
    UINT64 serial{};
    UINT flags{};
    void init(HWND hwnd,const LUID& luid) override {
        ComPtr<IDXGIFactory5> factory;
        TRY(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
        ComPtr<IDXGIAdapter1> adapter;
        TRY(factory->EnumAdapterByLuid(luid,IID_PPV_ARGS(&adapter)));
        TRY(D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_11_0,IID_PPV_ARGS(&device)));
        D3D12_COMMAND_QUEUE_DESC q{};
        TRY(device->CreateCommandQueue(&q,IID_PPV_ARGS(&queue)));
        TRY(device->CreateCommandAllocator(q.Type,IID_PPV_ARGS(&allocator)));
        TRY(device->CreateCommandList(0,q.Type,allocator.Get(),nullptr,IID_PPV_ARGS(&list)));
        TRY(list->Close());
        TRY(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)));
        DXGI_SWAP_CHAIN_DESC1 desc{};
        desc.Width=w; desc.Height=h; desc.BufferCount=2;
        desc.Format=DXGI_FORMAT_B8G8R8A8_UNORM;
        desc.SampleDesc.Count=1;
        desc.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;
        desc.SwapEffect=DXGI_SWAP_EFFECT_FLIP_DISCARD;
        BOOL tearing=FALSE;
        if(SUCCEEDED(factory->CheckFeatureSupport(DXGI_FEATURE_PRESENT_ALLOW_TEARING,&tearing,sizeof(tearing))) && tearing) {
            desc.Flags=DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING;
            flags=DXGI_PRESENT_ALLOW_TEARING;
        }
        ComPtr<IDXGISwapChain1> base;
        TRY(factory->CreateSwapChainForHwnd(queue.Get(),hwnd,&desc,nullptr,nullptr,&base));
        TRY(base.As(&chain));
        factory->MakeWindowAssociation(hwnd,DXGI_MWA_NO_ALT_ENTER);
        D3D12_HEAP_PROPERTIES heap{};
        heap.Type=D3D12_HEAP_TYPE_DEFAULT;
        D3D12_RESOURCE_DESC d{};
        d.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;
        d.Width=UINT64(pitch)*h;
        d.Height=d.DepthOrArraySize=d.MipLevels=d.SampleDesc.Count=1;
        d.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        if(input) d.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
        TRY(device->CreateCommittedResource(&heap,input?D3D12_HEAP_FLAG_NONE:D3D12_HEAP_FLAG_SHARED,&d,D3D12_RESOURCE_STATE_COMMON,
                                             nullptr,IID_PPV_ARGS(&buffer)));
        bytes=device->GetResourceAllocationInfo(0,1,&d).SizeInBytes;
        if(input) { setupCompute(); return; }
        TRY(device->CreateSharedHandle(buffer.Get(),nullptr,GENERIC_ALL,nullptr,&shared));
    }
    void show(bool verify) override {
        TRY(allocator->Reset());
        TRY(list->Reset(allocator.Get(),nullptr));
        if(input) compute();
        ComPtr<ID3D12Resource> image;
        TRY(chain->GetBuffer(chain->GetCurrentBackBufferIndex(),IID_PPV_ARGS(&image)));
        D3D12_TEXTURE_COPY_LOCATION src{},dst{};
        src.pResource=buffer.Get();
        src.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
        src.PlacedFootprint.Footprint={DXGI_FORMAT_B8G8R8A8_UNORM,w,h,1,pitch};
        dst.pResource=image.Get();
        auto change=[&](ID3D12Resource* res,D3D12_RESOURCE_STATES from,D3D12_RESOURCE_STATES to){
            D3D12_RESOURCE_BARRIER b{};
            b.Transition={res,0,from,to};
            list->ResourceBarrier(1,&b);
        };
        constexpr auto read=D3D12_RESOURCE_STATE_COPY_SOURCE,write=D3D12_RESOURCE_STATE_COPY_DEST;
        constexpr auto common=D3D12_RESOURCE_STATE_COMMON;
        change(image.Get(),common,write);
        change(buffer.Get(),common,read);
        list->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
        if(verify) {
            change(image.Get(),write,read);
            change(buffer.Get(),read,write);
            list->CopyTextureRegion(&src,0,0,0,&dst,nullptr);
        }
        change(image.Get(),verify?read:write,common);
        change(buffer.Get(),verify?write:read,common);
        TRY(list->Close());
        ID3D12CommandList* work[]={list.Get()};
        queue->ExecuteCommandLists(1,work);
        TRY(queue->Signal(fence.Get(),++serial));
        HRESULT result=chain->Present(0,flags);
        TRY(fence->SetEventOnCompletion(serial,nullptr));
        TRY(result);
    }
};

struct VkView final : View {
    VkInstance instance{};
    VkSurfaceKHR surface{};
    VkDevice device{};
    VkQueue queue{};
    uint32_t family{};
    VkSwapchainKHR chain{};
    VkCommandPool pool{};
    VkCommandBuffer cmd{};
    VkBuffer buffer{};
    VkDeviceMemory memory{};
    VkSemaphore acquire{};
    VkFence fence{};
    std::vector<VkImage> images;
    std::vector<VkSemaphore> ready;
    bool readable=false;
#include "display_vk.inc"
    ~VkView() override {
        if(device) {
            vkDeviceWaitIdle(device);
            destroyCompute();
            for(auto s:ready) vkDestroySemaphore(device,s,nullptr);
            vkDestroySemaphore(device,acquire,nullptr);
            vkDestroyFence(device,fence,nullptr);
            vkDestroyCommandPool(device,pool,nullptr);
            vkDestroyBuffer(device,buffer,nullptr);
            vkFreeMemory(device,memory,nullptr);
            vkDestroySwapchainKHR(device,chain,nullptr);
            vkDestroyDevice(device,nullptr);
        }
        if(surface) vkDestroySurfaceKHR(instance,surface,nullptr);
        if(instance) vkDestroyInstance(instance,nullptr);
    }
    void init(HWND hwnd,const LUID& luid) override {
        VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
        app.apiVersion=VK_API_VERSION_1_1;
        const char* extensions[]={VK_KHR_SURFACE_EXTENSION_NAME,VK_KHR_WIN32_SURFACE_EXTENSION_NAME};
        VkInstanceCreateInfo ci{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
        ci.pApplicationInfo=&app;
        ci.enabledExtensionCount=2;
        ci.ppEnabledExtensionNames=extensions;
        TRY(vkCreateInstance(&ci,nullptr,&instance));
        VkWin32SurfaceCreateInfoKHR info{VK_STRUCTURE_TYPE_WIN32_SURFACE_CREATE_INFO_KHR};
        info.hinstance=GetModuleHandleW(nullptr);
        info.hwnd=hwnd;
        TRY(vkCreateWin32SurfaceKHR(instance,&info,nullptr,&surface));
        uint32_t n=0;
        TRY(vkEnumeratePhysicalDevices(instance,&n,nullptr));
        std::vector<VkPhysicalDevice> devices(n);
        TRY(vkEnumeratePhysicalDevices(instance,&n,devices.data()));
        VkPhysicalDevice gpu{};
        for(auto candidate:devices) {
            VkPhysicalDeviceIDProperties id{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ID_PROPERTIES};
            VkPhysicalDeviceProperties2 props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2,&id};
            vkGetPhysicalDeviceProperties2(candidate,&props);
            if(id.deviceLUIDValid && !memcmp(&luid,id.deviceLUID,sizeof(luid))) gpu=candidate;
        }
        if(!gpu) throw std::runtime_error("No Vulkan device matching display LUID");
        physical=gpu;
        vkGetPhysicalDeviceQueueFamilyProperties(gpu,&n,nullptr);
        std::vector<VkQueueFamilyProperties> queues(n);
        vkGetPhysicalDeviceQueueFamilyProperties(gpu,&n,queues.data());
        for(family=0;family<n;++family) {
            VkBool32 supported{};
            TRY(vkGetPhysicalDeviceSurfaceSupportKHR(gpu,family,surface,&supported));
            if(supported && (queues[family].queueFlags&VK_QUEUE_GRAPHICS_BIT) && (!input || (queues[family].queueFlags&VK_QUEUE_COMPUTE_BIT))) break;
        }
        if(family==n) throw std::runtime_error("No Vulkan presentation queue");
        float priority=1;
        VkDeviceQueueCreateInfo q{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
        q.queueFamilyIndex=family; q.queueCount=1; q.pQueuePriorities=&priority;
        const char* ext[]={VK_KHR_SWAPCHAIN_EXTENSION_NAME,VK_KHR_EXTERNAL_MEMORY_WIN32_EXTENSION_NAME};
        VkDeviceCreateInfo dc{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
        dc.queueCreateInfoCount=1; dc.pQueueCreateInfos=&q;
        dc.enabledExtensionCount=2; dc.ppEnabledExtensionNames=ext;
        TRY(vkCreateDevice(gpu,&dc,nullptr,&device));
        vkGetDeviceQueue(device,family,0,&queue);
        VkSurfaceCapabilitiesKHR caps{};
        TRY(vkGetPhysicalDeviceSurfaceCapabilitiesKHR(gpu,surface,&caps));
        TRY(vkGetPhysicalDeviceSurfaceFormatsKHR(gpu,surface,&n,nullptr));
        std::vector<VkSurfaceFormatKHR> formats(n);
        TRY(vkGetPhysicalDeviceSurfaceFormatsKHR(gpu,surface,&n,formats.data()));
        if(std::none_of(formats.begin(),formats.end(),[](auto f){
            return f.format==VK_FORMAT_B8G8R8A8_UNORM && f.colorSpace==VK_COLOR_SPACE_SRGB_NONLINEAR_KHR;
        }) || !(caps.supportedUsageFlags&VK_IMAGE_USAGE_TRANSFER_DST_BIT))
            throw std::runtime_error("No BGRA8 transfer presentation");
        VkSwapchainCreateInfoKHR sc{VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR};
        sc.surface=surface;
        sc.minImageCount=std::max(3u,caps.minImageCount);
        if(caps.maxImageCount) sc.minImageCount=std::min(sc.minImageCount,caps.maxImageCount);
        sc.imageFormat=VK_FORMAT_B8G8R8A8_UNORM;
        sc.imageColorSpace=VK_COLOR_SPACE_SRGB_NONLINEAR_KHR;
        sc.imageExtent={w,h};
        sc.imageArrayLayers=1;
        sc.imageUsage=VK_IMAGE_USAGE_TRANSFER_DST_BIT;
        readable=(caps.supportedUsageFlags&VK_IMAGE_USAGE_TRANSFER_SRC_BIT)!=0;
        if(readable) sc.imageUsage|=VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
        sc.preTransform=caps.currentTransform;
        sc.compositeAlpha=VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR;
        sc.clipped=VK_FALSE;
        TRY(vkGetPhysicalDeviceSurfacePresentModesKHR(gpu,surface,&n,nullptr));
        std::vector<VkPresentModeKHR> modes(n);
        TRY(vkGetPhysicalDeviceSurfacePresentModesKHR(gpu,surface,&n,modes.data()));
        sc.presentMode=VK_PRESENT_MODE_FIFO_KHR;
        for(auto mode:modes) {
            if(mode==VK_PRESENT_MODE_IMMEDIATE_KHR) sc.presentMode=mode;
            if(mode==VK_PRESENT_MODE_MAILBOX_KHR) { sc.presentMode=mode; break; }
        }
        TRY(vkCreateSwapchainKHR(device,&sc,nullptr,&chain));
        TRY(vkGetSwapchainImagesKHR(device,chain,&n,nullptr));
        images.resize(n); ready.resize(n);
        TRY(vkGetSwapchainImagesKHR(device,chain,&n,images.data()));
        VkSemaphoreCreateInfo sem{VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
        TRY(vkCreateSemaphore(device,&sem,nullptr,&acquire));
        for(auto& s:ready) TRY(vkCreateSemaphore(device,&sem,nullptr,&s));
        VkFenceCreateInfo fc{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
        TRY(vkCreateFence(device,&fc,nullptr,&fence));
        VkCommandPoolCreateInfo pc{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
        pc.queueFamilyIndex=family;
        TRY(vkCreateCommandPool(device,&pc,nullptr,&pool));
        VkCommandBufferAllocateInfo alloc{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
        alloc.commandPool=pool; alloc.commandBufferCount=1;
        TRY(vkAllocateCommandBuffers(device,&alloc,&cmd));
        VkExternalMemoryBufferCreateInfo external{VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_BUFFER_CREATE_INFO};
        external.handleTypes=VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_WIN32_BIT;
        VkBufferCreateInfo bc{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,&external};
        bc.size=UINT64(pitch)*h;
        bc.usage=VK_BUFFER_USAGE_TRANSFER_SRC_BIT|VK_BUFFER_USAGE_TRANSFER_DST_BIT;
        if(input) { bc.pNext=nullptr; bc.usage|=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT; }
        TRY(vkCreateBuffer(device,&bc,nullptr,&buffer));
        VkMemoryRequirements req{};
        vkGetBufferMemoryRequirements(device,buffer,&req);
        VkPhysicalDeviceMemoryProperties mp{};
        vkGetPhysicalDeviceMemoryProperties(gpu,&mp);
        VkExportMemoryAllocateInfo ex{VK_STRUCTURE_TYPE_EXPORT_MEMORY_ALLOCATE_INFO};
        ex.handleTypes=external.handleTypes;
        VkMemoryAllocateInfo ma{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,&ex};
        ma.allocationSize=bytes=req.size;
        for(;ma.memoryTypeIndex<mp.memoryTypeCount;++ma.memoryTypeIndex)
            if((req.memoryTypeBits&(1u<<ma.memoryTypeIndex)) &&
                (mp.memoryTypes[ma.memoryTypeIndex].propertyFlags&VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)) break;
        if(ma.memoryTypeIndex==mp.memoryTypeCount) throw std::runtime_error("No Vulkan device memory");
        if(input) ma.pNext=nullptr;
        TRY(vkAllocateMemory(device,&ma,nullptr,&memory));
        TRY(vkBindBufferMemory(device,buffer,memory,0));
        if(input) { setupCompute(); return; }
        auto get=reinterpret_cast<PFN_vkGetMemoryWin32HandleKHR>(vkGetDeviceProcAddr(device,"vkGetMemoryWin32HandleKHR"));
        if(!get) throw std::runtime_error("No Vulkan Win32 export");
        VkMemoryGetWin32HandleInfoKHR handle{VK_STRUCTURE_TYPE_MEMORY_GET_WIN32_HANDLE_INFO_KHR};
        handle.memory=memory;
        handle.handleType=VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_WIN32_BIT;
        TRY(get(device,&handle,&shared));
        begin();
        ownership(false);
        submit(nullptr);
    }
    void begin() {
        TRY(vkResetCommandPool(device,pool,0));
        VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        TRY(vkBeginCommandBuffer(cmd,&bi));
    }
    void ownership(bool take) {
        VkBufferMemoryBarrier b{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
        b.buffer=buffer; b.size=VK_WHOLE_SIZE;
        b.srcQueueFamilyIndex=take?VK_QUEUE_FAMILY_EXTERNAL:family;
        b.dstQueueFamilyIndex=take?family:VK_QUEUE_FAMILY_EXTERNAL;
        if(take) b.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT;
        else b.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT|VK_ACCESS_TRANSFER_READ_BIT;
        vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,
                             0,0,nullptr,1,&b,0,nullptr);
    }
    void submit(uint32_t* index) {
        TRY(vkEndCommandBuffer(cmd));
        VkPipelineStageFlags stage=VK_PIPELINE_STAGE_TRANSFER_BIT;
        VkSubmitInfo s{VK_STRUCTURE_TYPE_SUBMIT_INFO};
        s.commandBufferCount=1; s.pCommandBuffers=&cmd;
        if(index) {
            s.waitSemaphoreCount=s.signalSemaphoreCount=1;
            s.pWaitSemaphores=&acquire; s.pWaitDstStageMask=&stage;
            s.pSignalSemaphores=&ready[*index];
        }
        TRY(vkResetFences(device,1,&fence));
        TRY(vkQueueSubmit(queue,1,&s,fence));
        if(index) {
            VkPresentInfoKHR pi{VK_STRUCTURE_TYPE_PRESENT_INFO_KHR};
            pi.waitSemaphoreCount=1; pi.pWaitSemaphores=&ready[*index];
            pi.swapchainCount=1; pi.pSwapchains=&chain; pi.pImageIndices=index;
            TRY(vkQueuePresentKHR(queue,&pi));
        }
        TRY(vkWaitForFences(device,1,&fence,VK_TRUE,UINT64_MAX));
    }
    void show(bool verify) override {
        if(verify && !readable) throw std::runtime_error("Swapchain readback unsupported");
        uint32_t i{};
        auto result=vkAcquireNextImageKHR(device,chain,2000000000ull,acquire,VK_NULL_HANDLE,&i);
        if(result!=VK_SUCCESS && result!=VK_SUBOPTIMAL_KHR) throw std::runtime_error("Swapchain acquire failed");
        begin();
        if(input) compute(); else ownership(true);
        auto layout=[&](VkImageLayout before,VkImageLayout after,VkAccessFlags src,VkAccessFlags dst){
            VkImageMemoryBarrier b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
            b.image=images[i]; b.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};
            b.srcQueueFamilyIndex=b.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;
            b.oldLayout=before; b.newLayout=after; b.srcAccessMask=src; b.dstAccessMask=dst;
            vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,
                                 0,0,nullptr,0,nullptr,1,&b);
        };
        VkBufferImageCopy copy{};
        copy.bufferRowLength=pitch/4; copy.imageExtent={w,h,1};
        copy.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1};
        constexpr auto dst=VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,src=VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
        layout(VK_IMAGE_LAYOUT_UNDEFINED,dst,0,VK_ACCESS_TRANSFER_WRITE_BIT);
        vkCmdCopyBufferToImage(cmd,buffer,images[i],dst,1,&copy);
        if(verify) {
            layout(dst,src,VK_ACCESS_TRANSFER_WRITE_BIT,VK_ACCESS_TRANSFER_READ_BIT);
            vkCmdCopyImageToBuffer(cmd,images[i],src,buffer,1,&copy);
        }
        layout(verify?src:dst,VK_IMAGE_LAYOUT_PRESENT_SRC_KHR,
               verify?VK_ACCESS_TRANSFER_READ_BIT:VK_ACCESS_TRANSFER_WRITE_BIT,0);
        if(!input) ownership(false);
        submit(&i);
    }
};
thread_local std::string error;
}
extern "C" __declspec(dllexport) View* open_view(HWND hwnd,int vulkan,UINT64 id,UINT w,UINT h,HANDLE* handle,UINT64* bytes) {
    try {
        std::unique_ptr<View> v;
        if(vulkan) v=std::make_unique<VkView>();
        else v=std::make_unique<Dx>();
        LUID luid;
        memcpy(&luid,&id,sizeof(id));
        v->w=w; v->h=h; v->pitch=(w*4+255)&~255u;
        v->init(hwnd,luid);
        *handle=v->shared; *bytes=v->bytes;
        return v.release();
    } catch(const std::exception& e) { error=e.what(); return nullptr; }
}
extern "C" __declspec(dllexport) int present_view(View* view,int verify) {
    try { view->show(verify!=0); return 1; }
    catch(const std::exception& e) { error=e.what(); return 0; }
}
extern "C" __declspec(dllexport) void close_view(View* v) { delete v; }
extern "C" __declspec(dllexport) const char* view_error() { return error.c_str(); }

extern "C" __declspec(dllexport) View* open_compute_pair(HWND hwnd,int vk,UINT64 id,UINT w,UINT h,
                                                   HANDLE input,UINT sw,UINT sh,HANDLE meanHandle) {
    try {
        std::unique_ptr<View> v;
        if(vk) v=std::make_unique<VkView>(); else v=std::make_unique<Dx>();
        LUID luid;
        memcpy(&luid,&id,sizeof(id));
        v->w=w; v->h=h; v->pitch=(w*4+255)&~255u;
        v->input=input; v->meanHandle=meanHandle;
        v->pc={sw,sh,w,h,0,0,v->pitch/4};
        v->init(hwnd,luid);
        return v.release();
    } catch(const std::exception& e) { error=e.what(); return nullptr; }
}
extern "C" __declspec(dllexport) int show_compute_pair(View* v,UINT slot,UINT batch,float exposure,UINT vw,UINT vh,int verify) {
    v->pc.batch=batch; v->pc.slot=slot;
    v->pc.exposure=exposure;
    v->pc.vw=vw; v->pc.vh=vh;
    return present_view(v,verify);
}
extern "C" __declspec(dllexport) int read_compute(View* v,int packed,void* pixels,UINT64 bytes) {
    try {
        if(!pixels || bytes!=(packed?UINT64(v->pitch)*v->h:v->filmSize()/2))
            throw std::runtime_error("Incorrect readback size");
        v->download(packed!=0,pixels);
        return 1;
    } catch(const std::exception& e) { error=e.what(); return 0; }
}
