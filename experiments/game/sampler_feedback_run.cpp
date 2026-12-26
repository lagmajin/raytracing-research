#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <d3d12sdklayers.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>
using Microsoft::WRL::ComPtr;

static void check(HRESULT hr,const char* name) {
    if(FAILED(hr)) { std::cerr<<name<<" HRESULT=0x"<<std::hex<<uint32_t(hr)<<std::dec<<'\n'; throw std::runtime_error(name); }
}
static std::vector<char> load(const char* path) {
    std::ifstream file(path,std::ios::binary|std::ios::ate);
    if(!file || file.tellg()<=0 || file.tellg()>1024*1024) throw std::runtime_error("invalid shader file");
    std::vector<char> code(size_t(file.tellg())); file.seekg(0); file.read(code.data(),code.size());
    if(!file) throw std::runtime_error("shader read failed"); return code;
}
static D3D12_HEAP_PROPERTIES heap(D3D12_HEAP_TYPE t) {
    D3D12_HEAP_PROPERTIES h{}; h.Type=t; h.CreationNodeMask=h.VisibleNodeMask=1; return h;
}
static D3D12_RESOURCE_DESC texture(UINT w,UINT h,UINT mips,DXGI_FORMAT format,D3D12_RESOURCE_FLAGS flags) {
    D3D12_RESOURCE_DESC d{}; d.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    d.Width=w; d.Height=h; d.DepthOrArraySize=1; d.MipLevels=UINT16(mips); d.Format=format;
    d.SampleDesc.Count=1; d.Layout=D3D12_TEXTURE_LAYOUT_UNKNOWN; d.Flags=flags; return d;
}
static ComPtr<ID3D12Resource> resource(ID3D12Device* d,const D3D12_RESOURCE_DESC& desc,D3D12_HEAP_TYPE type,D3D12_RESOURCE_STATES state) {
    auto props=heap(type); ComPtr<ID3D12Resource> out;
    check(d->CreateCommittedResource(&props,D3D12_HEAP_FLAG_NONE,&desc,state,nullptr,IID_PPV_ARGS(&out)),"resource"); return out;
}
static void transition(ID3D12GraphicsCommandList* cl,ID3D12Resource* r,D3D12_RESOURCE_STATES before,D3D12_RESOURCE_STATES after) {
    D3D12_RESOURCE_BARRIER b{}; b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    b.Transition.pResource=r; b.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    b.Transition.StateBefore=before; b.Transition.StateAfter=after; cl->ResourceBarrier(1,&b);
}
int main(int argc,char** argv) {
    if(argc<2 || argc>3 || (argc==3 && std::string(argv[2])!="--debug")) {
        std::cerr<<"usage: sampler_feedback_run shader.dxil [--debug]\n"; return 2;
    }
    try {
        constexpr UINT size=64,mips=7,region=16,decodedSize=size/region;
        const auto code=load(argv[1]);
        if(argc==3) {
            ComPtr<ID3D12Debug> debug;
            HRESULT hr=D3D12GetDebugInterface(IID_PPV_ARGS(&debug));
            if(FAILED(hr)) { std::cerr<<"D3D12 debug layer unavailable hr=0x"<<std::hex<<uint32_t(hr)<<'\n'; return 77; }
            debug->EnableDebugLayer();
        }
        ComPtr<IDXGIFactory6> factory; check(CreateDXGIFactory1(IID_PPV_ARGS(&factory)),"factory");
        ComPtr<ID3D12Device> device;
        for(UINT i=0;;++i) {
            ComPtr<IDXGIAdapter1> adapter;
            HRESULT hr=factory->EnumAdapterByGpuPreference(i,DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE,IID_PPV_ARGS(&adapter));
            if(hr==DXGI_ERROR_NOT_FOUND) break; check(hr,"adapter enum");
            DXGI_ADAPTER_DESC1 desc{}; check(adapter->GetDesc1(&desc),"adapter desc");
            if(desc.Flags&DXGI_ADAPTER_FLAG_SOFTWARE) continue;
            if(SUCCEEDED(D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_12_0,IID_PPV_ARGS(&device)))) {
                std::wcout<<L"adapter="<<desc.Description<<L'\n'; break;
            }
        }
        if(!device) { std::cout<<"no physical D3D12 adapter\n"; return 77; }
        D3D12_FEATURE_DATA_D3D12_OPTIONS7 caps{};
        HRESULT status=device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS7,&caps,sizeof(caps));
        if(FAILED(status) || caps.SamplerFeedbackTier==D3D12_SAMPLER_FEEDBACK_TIER_NOT_SUPPORTED) {
            std::cout<<"sampler feedback unavailable or query failed hr=0x"<<std::hex<<uint32_t(status)<<'\n'; return 77;
        }
        D3D12_FEATURE_DATA_SHADER_MODEL sm{D3D_SHADER_MODEL_6_5};
        status=device->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL,&sm,sizeof(sm));
        if(FAILED(status) || sm.HighestShaderModel<D3D_SHADER_MODEL_6_5) { std::cout<<"SM 6.5 unavailable or query failed\n"; return 77; }
        ComPtr<ID3D12Device8> d8;
        if(FAILED(device.As(&d8))) { std::cout<<"ID3D12Device8 unavailable\n"; return 77; }
        std::cout<<"feedback_tier="<<unsigned(caps.SamplerFeedbackTier)<<'\n';
        auto srcDesc=texture(size,size,mips,DXGI_FORMAT_R8G8B8A8_UNORM,D3D12_RESOURCE_FLAG_NONE);
        auto sampled=resource(device.Get(),srcDesc,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
        D3D12_RESOURCE_DESC1 fd{}; fd.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;
        fd.Width=size; fd.Height=size; fd.DepthOrArraySize=1; fd.MipLevels=mips;
        fd.Format=DXGI_FORMAT_SAMPLER_FEEDBACK_MIN_MIP_OPAQUE; fd.SampleDesc.Count=1;
        fd.Layout=D3D12_TEXTURE_LAYOUT_UNKNOWN; fd.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
        fd.SamplerFeedbackMipRegion={region,region,1};
        const auto alloc=d8->GetResourceAllocationInfo2(0,1,&fd,nullptr);
        if(alloc.SizeInBytes>64ull*1024*1024) throw std::runtime_error("feedback allocation size exceeds safety limit");
        ComPtr<ID3D12Resource> feedback; const auto defaultHeap=heap(D3D12_HEAP_TYPE_DEFAULT);
        check(d8->CreateCommittedResource2(&defaultHeap,D3D12_HEAP_FLAG_NONE,&fd,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                                            nullptr,nullptr,IID_PPV_ARGS(&feedback)),"feedback resource");
        auto decDesc=texture(decodedSize,decodedSize,1,DXGI_FORMAT_R8_UINT,D3D12_RESOURCE_FLAG_NONE);
        auto clearDecoded=resource(device.Get(),decDesc,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_RESOLVE_DEST);
        auto resultDecoded=resource(device.Get(),decDesc,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_RESOLVE_DEST);
        auto resetDecoded=resource(device.Get(),decDesc,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_RESOLVE_DEST);
        D3D12_PLACED_SUBRESOURCE_FOOTPRINT layout{}; UINT rowCount=0; UINT64 rowBytes=0,totalBytes=0;
        device->GetCopyableFootprints(&decDesc,0,1,0,&layout,&rowCount,&rowBytes,&totalBytes);
        if(totalBytes>1024*1024 || rowCount!=decodedSize || rowBytes!=decodedSize) throw std::runtime_error("unexpected readback layout");
        D3D12_RESOURCE_DESC readDesc{}; readDesc.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER; readDesc.Width=totalBytes;
        readDesc.Height=1; readDesc.DepthOrArraySize=1; readDesc.MipLevels=1; readDesc.SampleDesc.Count=1; readDesc.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        auto clearRead=resource(device.Get(),readDesc,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        auto resultRead=resource(device.Get(),readDesc,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        auto resetRead=resource(device.Get(),readDesc,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        D3D12_DESCRIPTOR_HEAP_DESC hd{}; hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV; hd.NumDescriptors=2; hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        ComPtr<ID3D12DescriptorHeap> gpuHeap; check(device->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&gpuHeap)),"gpu heap");
        hd.NumDescriptors=1; hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_NONE;
        ComPtr<ID3D12DescriptorHeap> cpuHeap; check(device->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&cpuHeap)),"cpu heap");
        const UINT inc=device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
        auto gpuCpu=gpuHeap->GetCPUDescriptorHandleForHeapStart();
        D3D12_SHADER_RESOURCE_VIEW_DESC srv{}; srv.Format=srcDesc.Format; srv.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D;
        srv.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING; srv.Texture2D.MipLevels=mips;
        device->CreateShaderResourceView(sampled.Get(),&srv,gpuCpu);
        gpuCpu.ptr+=inc; d8->CreateSamplerFeedbackUnorderedAccessView(sampled.Get(),feedback.Get(),gpuCpu);
        auto cpuHandle=cpuHeap->GetCPUDescriptorHandleForHeapStart();
        d8->CreateSamplerFeedbackUnorderedAccessView(sampled.Get(),feedback.Get(),cpuHandle);
        D3D12_DESCRIPTOR_RANGE ranges[2]{};
        ranges[0].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_SRV; ranges[0].NumDescriptors=1; ranges[0].BaseShaderRegister=0; ranges[0].OffsetInDescriptorsFromTableStart=0;
        ranges[1].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_UAV; ranges[1].NumDescriptors=1; ranges[1].BaseShaderRegister=0; ranges[1].OffsetInDescriptorsFromTableStart=1;
        D3D12_ROOT_PARAMETER rp{}; rp.ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        rp.DescriptorTable.NumDescriptorRanges=2; rp.DescriptorTable.pDescriptorRanges=ranges; rp.ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        D3D12_STATIC_SAMPLER_DESC sampler{}; sampler.Filter=D3D12_FILTER_MIN_MAG_MIP_POINT;
        sampler.AddressU=sampler.AddressV=sampler.AddressW=D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
        sampler.MaxAnisotropy=1; sampler.ComparisonFunc=D3D12_COMPARISON_FUNC_NEVER;
        sampler.MinLOD=0; sampler.MaxLOD=float(mips-1); sampler.ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        D3D12_ROOT_SIGNATURE_DESC rootDesc{}; rootDesc.NumParameters=1; rootDesc.pParameters=&rp;
        rootDesc.NumStaticSamplers=1; rootDesc.pStaticSamplers=&sampler;
        ComPtr<ID3DBlob> blob,errors;
        check(D3D12SerializeRootSignature(&rootDesc,D3D_ROOT_SIGNATURE_VERSION_1,&blob,&errors),"serialize root");
        ComPtr<ID3D12RootSignature> root; check(device->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(&root)),"root");
        D3D12_COMPUTE_PIPELINE_STATE_DESC pipelineDesc{}; pipelineDesc.pRootSignature=root.Get(); pipelineDesc.CS={code.data(),code.size()};
        ComPtr<ID3D12PipelineState> pipeline; check(device->CreateComputePipelineState(&pipelineDesc,IID_PPV_ARGS(&pipeline)),"pipeline");
        D3D12_COMMAND_QUEUE_DESC qd{}; qd.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;
        ComPtr<ID3D12CommandQueue> queue; check(device->CreateCommandQueue(&qd,IID_PPV_ARGS(&queue)),"queue");
        ComPtr<ID3D12CommandAllocator> allocator; check(device->CreateCommandAllocator(qd.Type,IID_PPV_ARGS(&allocator)),"allocator");
        ComPtr<ID3D12GraphicsCommandList> cmd; check(device->CreateCommandList(0,qd.Type,allocator.Get(),pipeline.Get(),IID_PPV_ARGS(&cmd)),"list");
        ComPtr<ID3D12GraphicsCommandList1> cmd1; check(cmd.As(&cmd1),"command list 1");
        ID3D12DescriptorHeap* heaps[]={gpuHeap.Get()}; cmd->SetDescriptorHeaps(1,heaps);
        cmd->SetComputeRootSignature(root.Get()); cmd->SetComputeRootDescriptorTable(0,gpuHeap->GetGPUDescriptorHandleForHeapStart());
        auto feedbackGpu=gpuHeap->GetGPUDescriptorHandleForHeapStart(); feedbackGpu.ptr+=inc;
        const UINT ignoredClear[4]={0,0,0,0};
        cmd->ClearUnorderedAccessViewUint(feedbackGpu,cpuHandle,feedback.Get(),ignoredClear,0,nullptr);
        transition(cmd.Get(),feedback.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_RESOLVE_SOURCE);
        cmd1->ResolveSubresourceRegion(clearDecoded.Get(),0,0,0,feedback.Get(),UINT_MAX,nullptr,DXGI_FORMAT_R8_UINT,D3D12_RESOLVE_MODE_DECODE_SAMPLER_FEEDBACK);
        transition(cmd.Get(),feedback.Get(),D3D12_RESOURCE_STATE_RESOLVE_SOURCE,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        cmd->Dispatch(1,1,1);
        transition(cmd.Get(),feedback.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_RESOLVE_SOURCE);
        cmd1->ResolveSubresourceRegion(resultDecoded.Get(),0,0,0,feedback.Get(),UINT_MAX,nullptr,DXGI_FORMAT_R8_UINT,D3D12_RESOLVE_MODE_DECODE_SAMPLER_FEEDBACK);
        transition(cmd.Get(),feedback.Get(),D3D12_RESOURCE_STATE_RESOLVE_SOURCE,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        cmd->ClearUnorderedAccessViewUint(feedbackGpu,cpuHandle,feedback.Get(),ignoredClear,0,nullptr);
        transition(cmd.Get(),feedback.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_RESOLVE_SOURCE);
        cmd1->ResolveSubresourceRegion(resetDecoded.Get(),0,0,0,feedback.Get(),UINT_MAX,nullptr,DXGI_FORMAT_R8_UINT,D3D12_RESOLVE_MODE_DECODE_SAMPLER_FEEDBACK);
        auto copy=[&](ID3D12Resource* decoded,ID3D12Resource* read) {
            transition(cmd.Get(),decoded,D3D12_RESOURCE_STATE_RESOLVE_DEST,D3D12_RESOURCE_STATE_COPY_SOURCE);
            D3D12_TEXTURE_COPY_LOCATION src{}; src.pResource=decoded; src.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
            D3D12_TEXTURE_COPY_LOCATION dst{}; dst.pResource=read; dst.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT; dst.PlacedFootprint=layout;
            cmd->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
        };
        copy(clearDecoded.Get(),clearRead.Get()); copy(resultDecoded.Get(),resultRead.Get()); copy(resetDecoded.Get(),resetRead.Get());
        check(cmd->Close(),"close"); ID3D12CommandList* lists[]={cmd.Get()}; queue->ExecuteCommandLists(1,lists);
        ComPtr<ID3D12Fence> fence; check(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"fence");
        check(queue->Signal(fence.Get(),1),"signal"); HANDLE event=CreateEventW(nullptr,FALSE,FALSE,nullptr);
        if(!event) throw std::runtime_error("event failed");
        status=fence->SetEventOnCompletion(1,event); if(FAILED(status)) { CloseHandle(event); check(status,"fence event"); }
        DWORD waited=WaitForSingleObject(event,30000); CloseHandle(event); if(waited!=WAIT_OBJECT_0) throw std::runtime_error("GPU wait timed out");
        // A request may be expanded to the aligned 2^mip square of mip-0
        // regions by the implementation. Compare against both CPU bounds.
        constexpr uint8_t exact[16]={1,3,255,255,255,255,0,255,255,255,255,255,255,255,255,4};
        constexpr uint8_t expanded[16]={1,1,2,2,1,1,0,2,2,2,2,2,2,2,2,2};
        unsigned extra=0;
        auto verify=[&](ID3D12Resource* data,bool clear) {
            void* mapped=nullptr; D3D12_RANGE rr{0,SIZE_T(totalBytes)}; check(data->Map(0,&rr,&mapped),"readback map");
            const uint8_t* bytes=static_cast<const uint8_t*>(mapped); bool good=true;
            for(UINT y=0;y<decodedSize;++y) for(UINT x=0;x<decodedSize;++x) {
                unsigned value=bytes[layout.Offset+size_t(y)*layout.Footprint.RowPitch+x];
                const unsigned index=y*decodedSize+x;
                unsigned lo=clear?255:expanded[index],hi=clear?255:exact[index];
                if(value<lo || value>hi) { std::cerr<<(clear?"clear":"sample")<<" mismatch ("<<x<<','<<y<<") got="<<value<<" accepted="<<lo<<".."<<hi<<'\n'; good=false; }
                if(!clear && value<hi) ++extra;
                if(!clear) std::cout<<value<<(x+1==decodedSize?'\n':' ');
            }
            D3D12_RANGE written{0,0}; data->Unmap(0,&written); return good;
        };
        const bool cleared=verify(clearRead.Get(),true), valid=verify(resultRead.Get(),false), reset=verify(resetRead.Get(),true);
        unsigned debugErrors=0;
        if(argc==3) {
            ComPtr<ID3D12InfoQueue> info;
            check(device.As(&info),"debug info queue");
            for(UINT64 i=0;i<info->GetNumStoredMessages();++i) {
                SIZE_T size=0; check(info->GetMessage(i,nullptr,&size),"debug message size");
                std::vector<unsigned char> data(size);
                auto* message=reinterpret_cast<D3D12_MESSAGE*>(data.data());
                check(info->GetMessage(i,message,&size),"debug message");
                if(message->Severity==D3D12_MESSAGE_SEVERITY_ERROR || message->Severity==D3D12_MESSAGE_SEVERITY_CORRUPTION) {
                    ++debugErrors; std::cerr<<"D3D12 debug error: "<<message->pDescription<<'\n';
                }
            }
        }
        std::cout<<"clear_16="<<(cleared?"ok":"mismatch")<<" sampled_16="<<(valid?"ok":"mismatch")
                 <<" reset_16="<<(reset?"ok":"mismatch")<<" expanded_cells="<<extra<<" debug_errors="<<debugErrors
                 <<" feedback_alloc_bytes="<<alloc.SizeInBytes<<" readback_bytes_each="<<totalBytes<<'\n';
        return cleared && valid && reset && !debugErrors?0:1;
    } catch(const std::exception& e) { std::cerr<<"sampler feedback: "<<e.what()<<'\n'; return 1; }
}
