#pragma once
#if defined(_WIN32) && __has_include(<dstorage.h>)
#include <dstorage.h>
#include <wrl/client.h>
#include <thread>
namespace rt {
// Use the same CPU-visible staging target for Vulkan and D3D12. No driver
// blob enters this path. Runtime DLLs must be installed beside the executable.
inline bool studioStorage(const std::filesystem::path& path, void* dst,size_t bytes,ID3D12Device* device=nullptr,ID3D12Resource* gpu=nullptr) {
    using Microsoft::WRL::ComPtr;
    static auto dll=LoadLibraryExW(L"dstorage.dll",nullptr,LOAD_LIBRARY_SEARCH_APPLICATION_DIR|LOAD_LIBRARY_SEARCH_SYSTEM32);
    if(!dll) return false;
    static auto get=reinterpret_cast<decltype(&DStorageGetFactory)>(GetProcAddress(dll,"DStorageGetFactory"));
    ComPtr<IDStorageFactory> factory;
    ComPtr<IDStorageQueue> queue;
    ComPtr<IDStorageFile> file;
    ComPtr<IDStorageStatusArray> status;
    DSTORAGE_QUEUE_DESC desc{};
    desc.Device=device;
    desc.SourceType=DSTORAGE_REQUEST_SOURCE_FILE;
    desc.Capacity=DSTORAGE_MIN_QUEUE_CAPACITY;
    desc.Priority=DSTORAGE_PRIORITY_NORMAL;
    if(!get || FAILED(get(IID_PPV_ARGS(&factory))) ||
       FAILED(factory->OpenFile(path.c_str(),IID_PPV_ARGS(&file))) ||
       FAILED(factory->CreateQueue(&desc,IID_PPV_ARGS(&queue))) ||
       FAILED(factory->CreateStatusArray(1,"studio",IID_PPV_ARGS(&status)))) return false;
    for(size_t offset=0;offset<bytes;) {
        UINT32 n=UINT32(std::min<size_t>(16u<<20,bytes-offset));
        DSTORAGE_REQUEST req{};
        req.Options.SourceType=DSTORAGE_REQUEST_SOURCE_FILE;
        req.Options.DestinationType=DSTORAGE_REQUEST_DESTINATION_MEMORY;
        req.Source.File={file.Get(),sizeof(pso::Entry::Header)+offset,n};
        if(gpu) {
            req.Options.DestinationType=DSTORAGE_REQUEST_DESTINATION_BUFFER;
            req.Destination.Buffer={gpu,offset,n};
        } else req.Destination.Memory={static_cast<unsigned char*>(dst)+offset,n};
        req.UncompressedSize=n;
        queue->EnqueueRequest(&req);
        offset+=n;
    }
    queue->EnqueueStatus(status.Get(),0);
    queue->Submit();
    while(!status->IsComplete(0)) std::this_thread::sleep_for(std::chrono::milliseconds(1));
    return status->GetHResult(0)==S_OK;
}
}
#else
namespace rt {
inline bool studioStorage(const std::filesystem::path&,void*,size_t) {return false;}
}
#endif
