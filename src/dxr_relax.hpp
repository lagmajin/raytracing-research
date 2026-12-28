#pragma once
#include "live_relax.hpp"

struct DxrRelax : LiveRelax {
    Microsoft::WRL::ComPtr<ID3D12Resource> tex[5];
    UINT w,h;
    DxrRelax(ID3D12Device* device,ID3D12CommandQueue* queue,UINT width,UINT height):w(width),h(height) {
        if(w%16 || (uint64_t(w)*h)%32) throw std::runtime_error("NRD requires aligned rows and planes");
        nri::QueueFamilyD3D12Desc family{};
        family.d3d12Queues=&queue; family.queueNum=1; family.queueType=nri::QueueType::GRAPHICS;
        nri::DeviceCreationD3D12Desc wrap{};
        wrap.d3d12Device=device; wrap.queueFamilies=&family; wrap.queueFamilyNum=1;
        wrap.disableNVAPIInitialization=true;
        init(w,h,wrap);
        D3D12_HEAP_PROPERTIES heap{};
        heap.Type=D3D12_HEAP_TYPE_DEFAULT;
        D3D12_RESOURCE_DESC desc{};
        desc.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;
        desc.Width=w; desc.Height=h; desc.MipLevels=desc.DepthOrArraySize=1;
        desc.Format=DXGI_FORMAT_R32G32B32A32_FLOAT;
        desc.SampleDesc.Count=1; desc.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
        for(int i=0;i<5;++i)
            if(FAILED(device->CreateCommittedResource(&heap,D3D12_HEAP_FLAG_NONE,&desc,
                i==4?D3D12_RESOURCE_STATE_UNORDERED_ACCESS:D3D12_RESOURCE_STATE_COPY_DEST,
                nullptr,IID_PPV_ARGS(&tex[i])))) throw std::runtime_error("NRD texture allocation");
    }
    void record(ID3D12GraphicsCommandList* list,ID3D12CommandAllocator* allocator,ID3D12Resource* film) {
        nrd::ResourceSnapshot snap{};
        D3D12_TEXTURE_COPY_LOCATION buffer{},image{};
        buffer.pResource=film; buffer.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
        buffer.PlacedFootprint.Footprint={DXGI_FORMAT_R32G32B32A32_FLOAT,w,h,1,w*16};
        for(int i=0;i<5;++i) {
            image.pResource=tex[i].Get();
            if(i<4) {
                buffer.PlacedFootprint.Offset=uint64_t(i+1)*w*h*16;
                list->CopyTextureRegion(&image,0,0,0,&buffer,nullptr);
            }
            nrd::Resource res{};
            res.d3d12.resource=image.pResource;
            res.d3d12.format=DXGI_FORMAT_R32G32B32A32_FLOAT;
            bind(snap,i,res);
        }
        nri::CommandBufferD3D12Desc cmd{};
        cmd.d3d12CommandList=list; cmd.d3d12CommandAllocator=allocator;
        integration.DenoiseD3D12(&id,1,cmd,snap);
        D3D12_RESOURCE_BARRIER barriers[2]{};
        barriers[0].Transition={film,0,D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_COPY_DEST};
        barriers[1].Transition={image.pResource,0,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_SOURCE};
        list->ResourceBarrier(2,barriers);
        buffer.PlacedFootprint.Offset=0;
        list->CopyTextureRegion(&buffer,0,0,0,&image,nullptr);
        for(auto& b:barriers) std::swap(b.Transition.StateBefore,b.Transition.StateAfter);
        list->ResourceBarrier(2,barriers);
    }
};
