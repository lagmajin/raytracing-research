#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include "rt.hpp"
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>

using Microsoft::WRL::ComPtr;
using namespace rt;
static void check(HRESULT hr,const char* what) {
    if(FAILED(hr)) throw std::runtime_error(what);
}
struct Gpu {
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12GraphicsCommandList> list;
    std::string adapter;
    Gpu() {
        ComPtr<IDXGIFactory6> factory;
        check(CreateDXGIFactory2(0,IID_PPV_ARGS(&factory)),"Create factory");
        for(UINT i=0;;++i) {
            ComPtr<IDXGIAdapter1> a;
            if(factory->EnumAdapterByGpuPreference(i,DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE,
                IID_PPV_ARGS(&a))==DXGI_ERROR_NOT_FOUND) break;
            DXGI_ADAPTER_DESC1 desc{}; check(a->GetDesc1(&desc),"Adapter description");
            if(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) continue;
            if(SUCCEEDED(D3D12CreateDevice(a.Get(),D3D_FEATURE_LEVEL_12_0,IID_PPV_ARGS(&device)))) {
                char name[256]{};
                WideCharToMultiByte(CP_UTF8,0,desc.Description,-1,name,sizeof(name),nullptr,nullptr);
                adapter=name; break;
            }
        }
        if(!device) throw std::runtime_error("No D3D12 hardware adapter");
        D3D12_COMMAND_QUEUE_DESC q{}; q.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;
        check(device->CreateCommandQueue(&q,IID_PPV_ARGS(&queue)),"Create queue");
        check(device->CreateCommandAllocator(q.Type,IID_PPV_ARGS(&allocator)),"Create allocator");
        check(device->CreateCommandList(0,q.Type,allocator.Get(),nullptr,IID_PPV_ARGS(&list)),"Create list");
    }
    ComPtr<ID3D12Resource> resource(const D3D12_RESOURCE_DESC& desc,D3D12_HEAP_TYPE heap,
                                    D3D12_RESOURCE_STATES state) {
        D3D12_HEAP_PROPERTIES hp{}; hp.Type=heap; hp.CreationNodeMask=hp.VisibleNodeMask=1;
        ComPtr<ID3D12Resource> r;
        check(device->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&desc,state,nullptr,
            IID_PPV_ARGS(&r)),"Create resource");
        return r;
    }
    ComPtr<ID3D12Resource> buffer(uint64_t bytes,D3D12_HEAP_TYPE heap,D3D12_RESOURCE_STATES state,
                                  D3D12_RESOURCE_FLAGS flags=D3D12_RESOURCE_FLAG_NONE) {
        D3D12_RESOURCE_DESC d{}; d.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER; d.Width=bytes;
        d.Height=1; d.DepthOrArraySize=1; d.MipLevels=1; d.SampleDesc.Count=1;
        d.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR; d.Flags=flags;
        return resource(d,heap,state);
    }
    void transition(ID3D12Resource* r,D3D12_RESOURCE_STATES from,D3D12_RESOURCE_STATES to) {
        D3D12_RESOURCE_BARRIER b{}; b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        b.Transition.pResource=r; b.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        b.Transition.StateBefore=from; b.Transition.StateAfter=to; list->ResourceBarrier(1,&b);
    }
    void barrier(ID3D12Resource* r) {
        D3D12_RESOURCE_BARRIER b{}; b.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;
        b.UAV.pResource=r; list->ResourceBarrier(1,&b);
    }
    void submit() {
        check(list->Close(),"Close list");
        ComPtr<ID3D12Fence> fence; check(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"Fence");
        HANDLE event=CreateEventW(nullptr,FALSE,FALSE,nullptr);
        if(!event) throw std::runtime_error("Create event");
        ID3D12CommandList* lists[]={list.Get()}; queue->ExecuteCommandLists(1,lists);
        check(queue->Signal(fence.Get(),1),"Signal");
        check(fence->SetEventOnCompletion(1,event),"Fence event");
        WaitForSingleObject(event,INFINITE); CloseHandle(event);
        check(device->GetDeviceRemovedReason(),"Device removed");
    }
};
struct Params {
    float eye[4],forward[4],right[4],up[4],lens[4];
    uint32_t mode,mirror;
};
static void put(float* a,Vec v) { a[0]=float(v.x); a[1]=float(v.y); a[2]=float(v.z); a[3]=0; }
int main(int argc,char** argv) {
    try {
        std::string prefix=argc>1 ? argv[1] : "out/ray-cone-gpu";
        double angle=argc>2 ? std::stod(argv[2]) : 15;
        std::string mode=argc>3 ? argv[3] : "floor";
        double phase=argc>4 ? std::stod(argv[4]) : 0;
        if(!(angle>0 && angle<90) || (mode!="floor" && mode!="mirror") || !std::isfinite(phase))
            throw std::runtime_error("Usage: rt_ray_cone_gpu prefix angle floor|mirror [phase]");
        Scene scene; scene.width=256; scene.height=144;
        double r=angle*pi/180;
        scene.eye={0,std::sqrt(40.)*std::sin(r),std::sqrt(40.)*std::cos(r)};
        scene.target={0,0,0}; scene.up={0,1,0}; scene.fov=65;
        CameraFrame camera=makeCameraFrame(scene);
        Params p{}; put(p.eye,camera.eye); put(p.forward,camera.forward);
        put(p.right,camera.right); put(p.up,camera.up);
        p.lens[0]=float(scene.width); p.lens[1]=float(scene.height);
        p.lens[2]=float(camera.scale); p.lens[3]=float(phase); p.mirror=mode=="mirror";
        Gpu g;
        D3D12_FEATURE_DATA_D3D12_OPTIONS options{};
        check(g.device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS,&options,sizeof(options)),"Device options");
        if(!options.DoublePrecisionFloatShaderOps) throw std::runtime_error("FP64 diagnostic requires shader double precision");
        double camera64[5][4]={{camera.eye.x,camera.eye.y,camera.eye.z,0},
            {camera.forward.x,camera.forward.y,camera.forward.z,0},
            {camera.right.x,camera.right.y,camera.right.z,0},
            {camera.up.x,camera.up.y,camera.up.z,0},{camera.scale,0,0,0}};
        auto preciseCamera=g.buffer(sizeof(camera64),D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        void* cameraMap=nullptr; D3D12_RANGE cameraEmpty{0,0};
        check(preciseCamera->Map(0,&cameraEmpty,&cameraMap),"Map precise camera");
        std::memcpy(cameraMap,camera64,sizeof(camera64)); preciseCamera->Unmap(0,nullptr);
        D3D12_RESOURCE_DESC td{}; td.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;
        td.Width=256; td.Height=256; td.DepthOrArraySize=1; td.MipLevels=9;
        td.Format=DXGI_FORMAT_R32_FLOAT; td.SampleDesc.Count=1;
        auto texture=g.resource(td,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COPY_DEST);
        D3D12_PLACED_SUBRESOURCE_FOOTPRINT footprints[9]{};
        UINT rows[9]{}; UINT64 rowBytes[9]{},total=0;
        g.device->GetCopyableFootprints(&td,0,9,0,footprints,rows,rowBytes,&total);
        auto upload=g.buffer(total,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        void* mapped=nullptr; D3D12_RANGE empty{0,0};
        check(upload->Map(0,&empty,&mapped),"Map texture upload");
        for(unsigned mip=0;mip<9;++mip) {
            unsigned n=256>>mip;
            for(unsigned y=0;y<n;++y) {
                auto* dst=reinterpret_cast<float*>(static_cast<char*>(mapped)+footprints[mip].Offset+
                                                   y*footprints[mip].Footprint.RowPitch);
                for(unsigned x=0;x<n;++x) dst[x]=mip>=2 ? .5f : ((x/(2>>mip)+y/(2>>mip))&1) ? .9f : .1f;
            }
        }
        upload->Unmap(0,nullptr);
        for(unsigned mip=0;mip<9;++mip) {
            D3D12_TEXTURE_COPY_LOCATION src{},dst{};
            src.pResource=upload.Get(); src.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
            src.PlacedFootprint=footprints[mip]; dst.pResource=texture.Get();
            dst.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX; dst.SubresourceIndex=mip;
            g.list->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
        }
        g.transition(texture.Get(),D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
        D3D12_DESCRIPTOR_HEAP_DESC hd{}; hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
        hd.NumDescriptors=1; hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        ComPtr<ID3D12DescriptorHeap> heap; check(g.device->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&heap)),"Heap");
        D3D12_SHADER_RESOURCE_VIEW_DESC srv{}; srv.Format=td.Format;
        srv.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D; srv.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        srv.Texture2D.MipLevels=9; g.device->CreateShaderResourceView(texture.Get(),&srv,heap->GetCPUDescriptorHandleForHeapStart());
        D3D12_DESCRIPTOR_RANGE range{}; range.RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_SRV;
        range.NumDescriptors=1; range.OffsetInDescriptorsFromTableStart=D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND;
        D3D12_ROOT_PARAMETER root[4]{};
        root[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        root[0].DescriptorTable.NumDescriptorRanges=1; root[0].DescriptorTable.pDescriptorRanges=&range;
        root[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV; root[1].Descriptor.ShaderRegister=0;
        root[2].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        root[2].Constants.Num32BitValues=sizeof(Params)/4;
        root[3].ParameterType=D3D12_ROOT_PARAMETER_TYPE_SRV; root[3].Descriptor.ShaderRegister=1;
        D3D12_STATIC_SAMPLER_DESC sampler{}; sampler.Filter=D3D12_FILTER_MIN_MAG_MIP_LINEAR;
        sampler.AddressU=sampler.AddressV=sampler.AddressW=D3D12_TEXTURE_ADDRESS_MODE_WRAP;
        sampler.MaxLOD=D3D12_FLOAT32_MAX; sampler.ComparisonFunc=D3D12_COMPARISON_FUNC_ALWAYS;
        D3D12_ROOT_SIGNATURE_DESC rs{}; rs.NumParameters=4; rs.pParameters=root;
        rs.NumStaticSamplers=1; rs.pStaticSamplers=&sampler;
        ComPtr<ID3DBlob> blob,errors;
        check(D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,&blob,&errors),"Serialize root");
        ComPtr<ID3D12RootSignature> signature;
        check(g.device->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(&signature)),"Root");
        std::ifstream shader(RT_RAY_CONE_SHADER_PATH,std::ios::binary|std::ios::ate);
        if(!shader) throw std::runtime_error("Open shader");
        size_t size=size_t(shader.tellg()); std::vector<char> code(size);
        shader.seekg(0); shader.read(code.data(),size);
        D3D12_COMPUTE_PIPELINE_STATE_DESC ps{}; ps.pRootSignature=signature.Get(); ps.CS={code.data(),code.size()};
        ComPtr<ID3D12PipelineState> pipeline; check(g.device->CreateComputePipelineState(&ps,IID_PPV_ARGS(&pipeline)),"PSO");
        const size_t pixels=size_t(scene.width)*scene.height, bytes=pixels*4*sizeof(float);
        auto output=g.buffer(bytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto readback=g.buffer(bytes*5,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        D3D12_QUERY_HEAP_DESC qh{}; qh.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP; qh.Count=10;
        ComPtr<ID3D12QueryHeap> query; check(g.device->CreateQueryHeap(&qh,IID_PPV_ARGS(&query)),"Timestamp heap");
        auto ticks=g.buffer(80,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        g.list->SetPipelineState(pipeline.Get()); g.list->SetComputeRootSignature(signature.Get());
        ID3D12DescriptorHeap* heaps[]={heap.Get()}; g.list->SetDescriptorHeaps(1,heaps);
        g.list->SetComputeRootDescriptorTable(0,heap->GetGPUDescriptorHandleForHeapStart());
        g.list->SetComputeRootUnorderedAccessView(1,output->GetGPUVirtualAddress());
        g.list->SetComputeRootShaderResourceView(3,preciseCamera->GetGPUVirtualAddress());
        auto dispatch=[&] { g.list->Dispatch((scene.width+7)/8,(scene.height+7)/8,1); g.barrier(output.Get()); };
        for(unsigned m=0;m<5;++m) {
            p.mode=m; g.list->SetComputeRoot32BitConstants(2,sizeof(p)/4,&p,0);
            dispatch();
            g.list->EndQuery(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,2*m);
            for(unsigned rep=0;rep<64;++rep) dispatch();
            g.list->EndQuery(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,2*m+1);
            g.transition(output.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_SOURCE);
            g.list->CopyBufferRegion(readback.Get(),bytes*m,output.Get(),0,bytes);
            g.transition(output.Get(),D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        }
        g.list->ResolveQueryData(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,10,ticks.Get(),0);
        g.submit();
        UINT64 freq=0; check(g.queue->GetTimestampFrequency(&freq),"Timestamp frequency");
        D3D12_RANGE tr{0,80}; check(ticks->Map(0,&tr,&mapped),"Map timestamps");
        auto ts=static_cast<const uint64_t*>(mapped);
        double ms[5]; for(unsigned i=0;i<5;++i) ms[i]=1000.*double(ts[2*i+1]-ts[2*i])/double(freq)/64;
        ticks->Unmap(0,nullptr);
        auto parent=std::filesystem::path(prefix).parent_path();
        if(!parent.empty()) std::filesystem::create_directories(parent);
        D3D12_RANGE rr{0,bytes*5}; check(readback->Map(0,&rr,&mapped),"Map images");
        auto data=static_cast<const float*>(mapped);
        const char* names[]={"fixed","cone","differential","manual","precise"};
        for(unsigned m=0;m<5;++m) {
            std::vector<Vec> image(pixels);
            for(size_t i=0;i<pixels;++i) {
                double v=data[(m*pixels+i)*4]; image[i]={v,v,v};
            }
            writePfm(prefix+"-"+names[m]+".pfm",scene.width,scene.height,image);
        }
        readback->Unmap(0,nullptr);
        std::cout<<std::setprecision(9)<<"adapter="<<g.adapter<<" mode="<<mode<<" angle="<<angle
                 <<" phase="<<phase<<" fixed_ms="<<ms[0]<<" cone_ms="<<ms[1]<<" differential_ms="<<ms[2]
                 <<" manual_ms="<<ms[3]<<" precise_ms="<<ms[4]<<"\n";
    } catch(const std::exception& e) { std::cerr<<e.what()<<"\n"; return 1; }
}
