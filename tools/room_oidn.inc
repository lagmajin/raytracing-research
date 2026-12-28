// Owned by one synchronous Vulkan resident session. Keep the imported buffer
// alive until the final OIDN call completes, before freeing Vulkan memory.
struct RoomOidn {
    OIDNDevice device{};
    OIDNBuffer input{}, output{};
    OIDNFilter filter{};
    size_t bytes{};
    ~RoomOidn() {
        if(filter) oidnReleaseFilter(filter);
        if(output) oidnReleaseBuffer(output);
        if(input) oidnReleaseBuffer(input);
        if(device) oidnReleaseDevice(device);
    }
    void check() {
        const char* message=nullptr;
        if(oidnGetDeviceError(device,&message)!=OIDN_ERROR_NONE)
            throw std::runtime_error(message ? message : "OIDN failure");
    }
    void init(VkPhysicalDevice physical,VkDevice vk,VkDeviceMemory memory,
              size_t allocation,uint32_t width,uint32_t height) {
        VkPhysicalDeviceIDProperties id{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ID_PROPERTIES};
        VkPhysicalDeviceProperties2 props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
        props.pNext=&id;
        vkGetPhysicalDeviceProperties2(physical,&props);
        device=oidnNewDeviceByUUID(id.deviceUUID);
        check();
        if(!device) throw std::runtime_error("No OIDN device matching Vulkan UUID");
        oidnCommitDevice(device);
        check();
        if(oidnGetDeviceInt(device,"type")!=OIDN_DEVICE_TYPE_CUDA)
            throw std::runtime_error("Expected CUDA OIDN backend");
        auto get=reinterpret_cast<PFN_vkGetMemoryWin32HandleKHR>(vkGetDeviceProcAddr(vk,"vkGetMemoryWin32HandleKHR"));
        if(!get) throw std::runtime_error("No Win32 memory export");
        VkMemoryGetWin32HandleInfoKHR info{VK_STRUCTURE_TYPE_MEMORY_GET_WIN32_HANDLE_INFO_KHR};
        info.memory=memory;
        info.handleType=VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_WIN32_BIT;
        HANDLE handle=nullptr;
        vkCheck(get(vk,&info,&handle),"export film");
        input=oidnNewSharedBufferFromWin32Handle(device,OIDN_EXTERNAL_MEMORY_TYPE_FLAG_OPAQUE_WIN32,
                                                 handle,nullptr,allocation);
        CloseHandle(handle);
        check();
        bytes=size_t(width)*height*16;
        output=oidnNewBuffer(device,bytes);
        check();
        filter=oidnNewFilter(device,"RT");
        check();
        oidnSetFilterImage(filter,"color",input,OIDN_FORMAT_FLOAT3,width,height,0,16,0);
        oidnSetFilterImage(filter,"output",output,OIDN_FORMAT_FLOAT3,width,height,0,16,0);
        oidnSetFilterBool(filter,"hdr",true);
        oidnCommitFilter(filter);
        check();
    }
    void run(void* finalPixels) {
        auto start=std::chrono::steady_clock::now();
        oidnExecuteFilter(filter);
        check();
        std::cout<<"cuda_filter_ms="<<std::chrono::duration<double,std::milli>(
            std::chrono::steady_clock::now()-start).count()<<"\n";
        if(finalPixels) {
            oidnReadBuffer(output,0,bytes,finalPixels);
            check();
        }
    }
};
