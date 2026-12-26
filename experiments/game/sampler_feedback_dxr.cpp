#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <d3d12sdklayers.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <cstdint>
#include <cstring>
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
static ComPtr<ID3D12Resource> buffer(ID3D12Device* d,UINT64 size,D3D12_HEAP_TYPE type,D3D12_RESOURCE_STATES state,D3D12_RESOURCE_FLAGS flags=D3D12_RESOURCE_FLAG_NONE) {
    if(!size || size>64ull*1024*1024) throw std::runtime_error("buffer size outside safety limit");
    D3D12_RESOURCE_DESC desc{}; desc.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER; desc.Width=size; desc.Height=1;
    desc.DepthOrArraySize=1; desc.MipLevels=1; desc.SampleDesc.Count=1; desc.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR; desc.Flags=flags;
    return resource(d,desc,type,state);
}
static void upload(ID3D12Resource* resource,const void* data,size_t size) {
    void* p=nullptr; D3D12_RANGE none{0,0}; check(resource->Map(0,&none,&p),"upload map");
    std::memcpy(p,data,size); D3D12_RANGE range{0,size}; resource->Unmap(0,&range);
}
static void transition(ID3D12GraphicsCommandList* cl,ID3D12Resource* r,D3D12_RESOURCE_STATES before,D3D12_RESOURCE_STATES after) {
    D3D12_RESOURCE_BARRIER b{}; b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    b.Transition.pResource=r; b.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    b.Transition.StateBefore=before; b.Transition.StateAfter=after; cl->ResourceBarrier(1,&b);
}
int main(int argc,char** argv) {
    if(argc<3 || argc>4 || (argc==4 && std::string(argv[3])!="--debug")) {
        std::cerr<<"usage: sampler_feedback_dxr compute.dxil raytracing.dxil [--debug]\n"; return 2;
    }
#ifndef RT_ACKNOWLEDGE_SAMPLER_FEEDBACK_DXR_TDR
    std::cerr<<"DXR sampler feedback execution disabled: prior attempts triggered GPU TDR; see docs/game/sampler-feedback-dxr-attempt.md\n";
    return 77;
#endif
    try {
        constexpr UINT size=64,mips=7,region=16,decodedSize=size/region;
        const auto code=load(argv[1]), rtCode=load(argv[2]);
        if(argc==4) {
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
        D3D12_FEATURE_DATA_D3D12_OPTIONS5 rtCaps{};
        status=device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS5,&rtCaps,sizeof(rtCaps));
        if(FAILED(status) || rtCaps.RaytracingTier<D3D12_RAYTRACING_TIER_1_0) { std::cout<<"DXR unavailable or query failed\n"; return 77; }
        ComPtr<ID3D12Device5> d5;
        if(FAILED(device.As(&d5))) { std::cout<<"ID3D12Device5 unavailable\n"; return 77; }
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
        auto computeDecoded=resource(device.Get(),decDesc,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_RESOLVE_DEST);
        auto resultDecoded=resource(device.Get(),decDesc,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_RESOLVE_DEST);
        auto resetDecoded=resource(device.Get(),decDesc,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_RESOLVE_DEST);
        D3D12_PLACED_SUBRESOURCE_FOOTPRINT layout{}; UINT rowCount=0; UINT64 rowBytes=0,totalBytes=0;
        device->GetCopyableFootprints(&decDesc,0,1,0,&layout,&rowCount,&rowBytes,&totalBytes);
        if(totalBytes>1024*1024 || rowCount!=decodedSize || rowBytes!=decodedSize) throw std::runtime_error("unexpected readback layout");
        D3D12_RESOURCE_DESC readDesc{}; readDesc.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER; readDesc.Width=totalBytes;
        readDesc.Height=1; readDesc.DepthOrArraySize=1; readDesc.MipLevels=1; readDesc.SampleDesc.Count=1; readDesc.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        auto clearRead=resource(device.Get(),readDesc,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        auto computeRead=resource(device.Get(),readDesc,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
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
        D3D12_ROOT_PARAMETER rp[3]{}; rp[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        rp[0].DescriptorTable.NumDescriptorRanges=2; rp[0].DescriptorTable.pDescriptorRanges=ranges; rp[0].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        rp[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_SRV; rp[1].Descriptor.ShaderRegister=1; rp[1].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        rp[2].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV; rp[2].Descriptor.ShaderRegister=1; rp[2].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        D3D12_STATIC_SAMPLER_DESC sampler{}; sampler.Filter=D3D12_FILTER_MIN_MAG_MIP_POINT;
        sampler.AddressU=sampler.AddressV=sampler.AddressW=D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
        sampler.MaxAnisotropy=1; sampler.ComparisonFunc=D3D12_COMPARISON_FUNC_NEVER;
        sampler.MinLOD=0; sampler.MaxLOD=float(mips-1); sampler.ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        D3D12_ROOT_SIGNATURE_DESC rootDesc{}; rootDesc.NumParameters=3; rootDesc.pParameters=rp;
        rootDesc.NumStaticSamplers=1; rootDesc.pStaticSamplers=&sampler;
        ComPtr<ID3DBlob> blob,errors;
        check(D3D12SerializeRootSignature(&rootDesc,D3D_ROOT_SIGNATURE_VERSION_1,&blob,&errors),"serialize root");
        ComPtr<ID3D12RootSignature> root; check(device->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(&root)),"root");
        D3D12_COMPUTE_PIPELINE_STATE_DESC pipelineDesc{}; pipelineDesc.pRootSignature=root.Get(); pipelineDesc.CS={code.data(),code.size()};
        ComPtr<ID3D12PipelineState> pipeline; check(device->CreateComputePipelineState(&pipelineDesc,IID_PPV_ARGS(&pipeline)),"pipeline");
        D3D12_DXIL_LIBRARY_DESC library{}; library.DXILLibrary={rtCode.data(),rtCode.size()};
        D3D12_HIT_GROUP_DESC hitGroup{}; hitGroup.HitGroupExport=L"HitGroup";
        hitGroup.Type=D3D12_HIT_GROUP_TYPE_TRIANGLES; hitGroup.ClosestHitShaderImport=L"ClosestHit";
        D3D12_GLOBAL_ROOT_SIGNATURE globalRoot{root.Get()};
        D3D12_RAYTRACING_SHADER_CONFIG shaderConfig{sizeof(uint32_t),2*sizeof(float)};
        D3D12_RAYTRACING_PIPELINE_CONFIG pipelineConfig{1};
        D3D12_STATE_SUBOBJECT objects[]={
            {D3D12_STATE_SUBOBJECT_TYPE_DXIL_LIBRARY,&library},
            {D3D12_STATE_SUBOBJECT_TYPE_HIT_GROUP,&hitGroup},
            {D3D12_STATE_SUBOBJECT_TYPE_GLOBAL_ROOT_SIGNATURE,&globalRoot},
            {D3D12_STATE_SUBOBJECT_TYPE_RAYTRACING_SHADER_CONFIG,&shaderConfig},
            {D3D12_STATE_SUBOBJECT_TYPE_RAYTRACING_PIPELINE_CONFIG,&pipelineConfig}};
        D3D12_STATE_OBJECT_DESC stateDesc{D3D12_STATE_OBJECT_TYPE_RAYTRACING_PIPELINE,UINT(std::size(objects)),objects};
        ComPtr<ID3D12StateObject> state; check(d5->CreateStateObject(&stateDesc,IID_PPV_ARGS(&state)),"raytracing pipeline");
        ComPtr<ID3D12StateObjectProperties> props; check(state.As(&props),"state properties");
        auto record=[&](const wchar_t* name) {
            const void* id=props->GetShaderIdentifier(name); if(!id) throw std::runtime_error("missing shader identifier");
            auto r=buffer(device.Get(),D3D12_RAYTRACING_SHADER_TABLE_BYTE_ALIGNMENT,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
            upload(r.Get(),id,D3D12_SHADER_IDENTIFIER_SIZE_IN_BYTES); return r;
        };
        auto rgRecord=record(L"RayGen"), hitRecord=record(L"HitGroup"), missRecord=record(L"Miss");
        constexpr UINT recordSize=D3D12_SHADER_IDENTIFIER_SIZE_IN_BYTES;
        D3D12_DISPATCH_RAYS_DESC rays{};
        rays.RayGenerationShaderRecord={rgRecord->GetGPUVirtualAddress(),recordSize};
        rays.HitGroupTable={hitRecord->GetGPUVirtualAddress(),recordSize,recordSize};
        rays.MissShaderTable={missRecord->GetGPUVirtualAddress(),recordSize,recordSize};
        rays.Width=8; rays.Height=rays.Depth=1;
        D3D12_COMMAND_QUEUE_DESC qd{}; qd.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;
        ComPtr<ID3D12CommandQueue> queue; check(device->CreateCommandQueue(&qd,IID_PPV_ARGS(&queue)),"queue");
        ComPtr<ID3D12CommandAllocator> allocator; check(device->CreateCommandAllocator(qd.Type,IID_PPV_ARGS(&allocator)),"allocator");
        ComPtr<ID3D12GraphicsCommandList> cmd; check(device->CreateCommandList(0,qd.Type,allocator.Get(),pipeline.Get(),IID_PPV_ARGS(&cmd)),"list");
        ComPtr<ID3D12GraphicsCommandList1> cmd1; check(cmd.As(&cmd1),"command list 1");
        ComPtr<ID3D12GraphicsCommandList4> cmd4; check(cmd.As(&cmd4),"command list 4");
        const float vertices[]={-1,-1,0, 1,-1,0, 0,1,0};
        auto verticesBuffer=buffer(device.Get(),sizeof(vertices),D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        upload(verticesBuffer.Get(),vertices,sizeof(vertices));
        D3D12_RAYTRACING_GEOMETRY_DESC geometry{}; geometry.Type=D3D12_RAYTRACING_GEOMETRY_TYPE_TRIANGLES;
        geometry.Flags=D3D12_RAYTRACING_GEOMETRY_FLAG_OPAQUE;
        geometry.Triangles.VertexBuffer.StartAddress=verticesBuffer->GetGPUVirtualAddress();
        geometry.Triangles.VertexBuffer.StrideInBytes=3*sizeof(float); geometry.Triangles.VertexCount=3;
        geometry.Triangles.VertexFormat=DXGI_FORMAT_R32G32B32_FLOAT;
        geometry.Triangles.IndexFormat=DXGI_FORMAT_UNKNOWN;
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS bi{};
        bi.Type=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL;
        bi.DescsLayout=D3D12_ELEMENTS_LAYOUT_ARRAY; bi.NumDescs=1; bi.pGeometryDescs=&geometry;
        D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO bs{};
        d5->GetRaytracingAccelerationStructurePrebuildInfo(&bi,&bs);
        auto blas=buffer(device.Get(),bs.ResultDataMaxSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto bscratch=buffer(device.Get(),bs.ScratchDataSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_DESC build{};
        build.Inputs=bi; build.DestAccelerationStructureData=blas->GetGPUVirtualAddress(); build.ScratchAccelerationStructureData=bscratch->GetGPUVirtualAddress();
        cmd4->BuildRaytracingAccelerationStructure(&build,0,nullptr);
        D3D12_RESOURCE_BARRIER uav{}; uav.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV; uav.UAV.pResource=blas.Get(); cmd->ResourceBarrier(1,&uav);
        D3D12_RAYTRACING_INSTANCE_DESC inst{};
        inst.Transform[0][0]=inst.Transform[1][1]=inst.Transform[2][2]=1;
        inst.InstanceMask=0xff; inst.AccelerationStructure=blas->GetGPUVirtualAddress();
        auto instance=buffer(device.Get(),sizeof(inst),D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        upload(instance.Get(),&inst,sizeof(inst));
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS ti{};
        ti.Type=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL;
        ti.DescsLayout=D3D12_ELEMENTS_LAYOUT_ARRAY; ti.NumDescs=1; ti.InstanceDescs=instance->GetGPUVirtualAddress();
        D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO ts{};
        d5->GetRaytracingAccelerationStructurePrebuildInfo(&ti,&ts);
        auto tlas=buffer(device.Get(),ts.ResultDataMaxSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto tscratch=buffer(device.Get(),ts.ScratchDataSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        build={}; build.Inputs=ti; build.DestAccelerationStructureData=tlas->GetGPUVirtualAddress(); build.ScratchAccelerationStructureData=tscratch->GetGPUVirtualAddress();
        cmd4->BuildRaytracingAccelerationStructure(&build,0,nullptr);
        uav.UAV.pResource=tlas.Get(); cmd->ResourceBarrier(1,&uav);
        auto hits=buffer(device.Get(),8*sizeof(uint32_t),D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto hitsRead=buffer(device.Get(),8*sizeof(uint32_t),D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        ID3D12DescriptorHeap* heaps[]={gpuHeap.Get()}; cmd->SetDescriptorHeaps(1,heaps);
        cmd->SetComputeRootSignature(root.Get()); cmd->SetComputeRootDescriptorTable(0,gpuHeap->GetGPUDescriptorHandleForHeapStart());
        cmd->SetComputeRootShaderResourceView(1,tlas->GetGPUVirtualAddress());
        cmd->SetComputeRootUnorderedAccessView(2,hits->GetGPUVirtualAddress());
        auto feedbackGpu=gpuHeap->GetGPUDescriptorHandleForHeapStart(); feedbackGpu.ptr+=inc;
        const UINT ignoredClear[4]={0,0,0,0};
        cmd->ClearUnorderedAccessViewUint(feedbackGpu,cpuHandle,feedback.Get(),ignoredClear,0,nullptr);
        transition(cmd.Get(),feedback.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_RESOLVE_SOURCE);
        cmd1->ResolveSubresourceRegion(clearDecoded.Get(),0,0,0,feedback.Get(),UINT_MAX,nullptr,DXGI_FORMAT_R8_UINT,D3D12_RESOLVE_MODE_DECODE_SAMPLER_FEEDBACK);
        transition(cmd.Get(),feedback.Get(),D3D12_RESOURCE_STATE_RESOLVE_SOURCE,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        cmd->Dispatch(1,1,1);
        transition(cmd.Get(),feedback.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_RESOLVE_SOURCE);
        cmd1->ResolveSubresourceRegion(computeDecoded.Get(),0,0,0,feedback.Get(),UINT_MAX,nullptr,DXGI_FORMAT_R8_UINT,D3D12_RESOLVE_MODE_DECODE_SAMPLER_FEEDBACK);
        transition(cmd.Get(),feedback.Get(),D3D12_RESOURCE_STATE_RESOLVE_SOURCE,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        cmd->ClearUnorderedAccessViewUint(feedbackGpu,cpuHandle,feedback.Get(),ignoredClear,0,nullptr);
        uav.UAV.pResource=feedback.Get(); cmd->ResourceBarrier(1,&uav);
        cmd4->SetPipelineState1(state.Get()); cmd4->DispatchRays(&rays);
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
        copy(clearDecoded.Get(),clearRead.Get()); copy(computeDecoded.Get(),computeRead.Get()); copy(resultDecoded.Get(),resultRead.Get()); copy(resetDecoded.Get(),resetRead.Get());
        transition(cmd.Get(),hits.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_SOURCE);
        cmd->CopyBufferRegion(hitsRead.Get(),0,hits.Get(),0,8*sizeof(uint32_t));
        check(cmd->Close(),"close"); ID3D12CommandList* lists[]={cmd.Get()}; queue->ExecuteCommandLists(1,lists);
        ComPtr<ID3D12Fence> fence; check(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"fence");
        check(queue->Signal(fence.Get(),1),"signal"); HANDLE event=CreateEventW(nullptr,FALSE,FALSE,nullptr);
        if(!event) throw std::runtime_error("event failed");
        status=fence->SetEventOnCompletion(1,event); if(FAILED(status)) { CloseHandle(event); check(status,"fence event"); }
        DWORD waited=WaitForSingleObject(event,30000); CloseHandle(event); if(waited!=WAIT_OBJECT_0) throw std::runtime_error("GPU wait timed out");
        check(device->GetDeviceRemovedReason(),"device removed during dispatch");
        // A request may be expanded to the aligned 2^mip square of mip-0
        // regions by the implementation. Compare against both CPU bounds.
        constexpr uint8_t exact[16]={1,3,255,255,255,255,0,255,255,255,255,255,255,255,255,4};
        constexpr uint8_t expanded[16]={1,1,2,2,1,1,0,2,2,2,2,2,2,2,2,2};
        auto verify=[&](ID3D12Resource* data,bool clear,std::vector<uint8_t>* values=nullptr) {
            void* mapped=nullptr; D3D12_RANGE rr{0,SIZE_T(totalBytes)}; check(data->Map(0,&rr,&mapped),"readback map");
            const uint8_t* bytes=static_cast<const uint8_t*>(mapped); bool good=true;
            for(UINT y=0;y<decodedSize;++y) for(UINT x=0;x<decodedSize;++x) {
                unsigned value=bytes[layout.Offset+size_t(y)*layout.Footprint.RowPitch+x];
                if(values) values->push_back(uint8_t(value));
                const unsigned index=y*decodedSize+x;
                unsigned lo=clear?255:expanded[index],hi=clear?255:exact[index];
                if(value<lo || value>hi) { std::cerr<<(clear?"clear":"sample")<<" mismatch ("<<x<<','<<y<<") got="<<value<<" accepted="<<lo<<".."<<hi<<'\n'; good=false; }
                if(!clear) std::cout<<value<<(x+1==decodedSize?'\n':' ');
            }
            D3D12_RANGE written{0,0}; data->Unmap(0,&written); return good;
        };
        std::vector<uint8_t> computeValues,dxrValues;
        const bool cleared=verify(clearRead.Get(),true), computeValid=verify(computeRead.Get(),false,&computeValues),
                   valid=verify(resultRead.Get(),false,&dxrValues), reset=verify(resetRead.Get(),true);
        const bool match=computeValues==dxrValues;
        bool hitsValid=true; void* hitData=nullptr; D3D12_RANGE hitRange{0,8*sizeof(uint32_t)};
        check(hitsRead->Map(0,&hitRange,&hitData),"hit readback map");
        const auto* hitWords=static_cast<const uint32_t*>(hitData);
        for(unsigned i=0;i<8;++i) if(hitWords[i]!=(i<5?1u:0u)) {
            std::cerr<<"hit mismatch index="<<i<<" value="<<hitWords[i]<<'\n'; hitsValid=false;
        }
        D3D12_RANGE noWrites{0,0}; hitsRead->Unmap(0,&noWrites);
        unsigned debugErrors=0;
        if(argc==4) {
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
        std::cout<<"clear_16="<<(cleared?"ok":"mismatch")<<" compute_16="<<(computeValid?"ok":"mismatch")
                 <<" dxr_16="<<(valid?"ok":"mismatch")<<" compare="<<(match?"equal":"mismatch")<<" hits_8="<<(hitsValid?"ok":"mismatch")
                 <<" reset_16="<<(reset?"ok":"mismatch")<<" debug_errors="<<debugErrors
                 <<" feedback_alloc_bytes="<<alloc.SizeInBytes<<" readback_bytes_each="<<totalBytes<<'\n';
        return cleared && computeValid && valid && match && hitsValid && reset && !debugErrors?0:1;
    } catch(const std::exception& e) { std::cerr<<"sampler feedback: "<<e.what()<<'\n'; return 1; }
}
