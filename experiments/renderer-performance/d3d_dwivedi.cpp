#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <d3d12sdklayers.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <array>
#include <fstream>
#include <iostream>
#include <vector>
#include <algorithm>
#include <cmath>
#include <stdexcept>
using Microsoft::WRL::ComPtr;
#include <iomanip>
#define OK(x) do { HRESULT status=(x); if(FAILED(status)) { std::cerr<<#x<<" "<<std::hex<<status<<"\n"; return 1; } } while(0)
using Resource=ComPtr<ID3D12Resource>;
std::vector<char> read(const char* filename) {
    std::ifstream stream(filename,std::ios::binary|std::ios::ate);
    if(!stream) throw std::runtime_error(filename);
    std::vector<char> v(size_t(stream.tellg()));
    stream.seekg(0);
    if(!stream.read(v.data(),v.size())) throw std::runtime_error(filename);
    return v;
}

int main(int argc,char** argv) {
    if(argc!=3) return 2;
    ComPtr<IDXGIFactory6> factory;
    ComPtr<IDXGIAdapter1> adapter;
    ComPtr<ID3D12Device> dev;
    OK(CreateDXGIFactory2(0,IID_PPV_ARGS(&factory)));
    OK(factory->EnumAdapterByGpuPreference(0,DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE,IID_PPV_ARGS(&adapter)));
    OK(D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_12_1,IID_PPV_ARGS(&dev)));
    ComPtr<ID3D12CommandQueue> queue;
    D3D12_COMMAND_QUEUE_DESC q{};
    OK(dev->CreateCommandQueue(&q,IID_PPV_ARGS(&queue)));
    ComPtr<ID3D12CommandAllocator> alloc;
    ComPtr<ID3D12GraphicsCommandList> list;
    OK(dev->CreateCommandAllocator(q.Type,IID_PPV_ARGS(&alloc)));
    OK(dev->CreateCommandList(0,q.Type,alloc.Get(),nullptr,IID_PPV_ARGS(&list)));
    D3D12_ROOT_PARAMETER p[2]{};
    p[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    p[0].Constants.Num32BitValues=3;
    p[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV;
    D3D12_ROOT_SIGNATURE_DESC rs{2,p};
    ComPtr<ID3DBlob> blob;
    ComPtr<ID3D12RootSignature> root;
    OK(D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,&blob,nullptr));
    OK(dev->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(&root)));
    ComPtr<ID3D12PipelineState> ps[2];
    for(int m=0;m<2;++m) {
        auto dxil=read(argv[m+1]);
        D3D12_COMPUTE_PIPELINE_STATE_DESC desc{};
        desc.pRootSignature=root.Get(); desc.CS={dxil.data(),dxil.size()};
        OK(dev->CreateComputePipelineState(&desc,IID_PPV_ARGS(&ps[m])));
    }
    auto buffer=[&](size_t size,D3D12_HEAP_TYPE heap,bool writable=false) {
        D3D12_HEAP_PROPERTIES props{}; props.Type=heap;
        props.CreationNodeMask=props.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC desc{};
        desc.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER; desc.Width=size; desc.Height=1;
        desc.DepthOrArraySize=desc.MipLevels=desc.SampleDesc.Count=1;
        desc.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        if(writable) desc.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
        auto state=heap==D3D12_HEAP_TYPE_UPLOAD?D3D12_RESOURCE_STATE_GENERIC_READ:
            heap==D3D12_HEAP_TYPE_READBACK?D3D12_RESOURCE_STATE_COPY_DEST:D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
        Resource r;
        if(FAILED(dev->CreateCommittedResource(&props,D3D12_HEAP_FLAG_NONE,&desc,state,nullptr,IID_PPV_ARGS(&r))))
            throw std::runtime_error("buffer");
        return r;
    };
    constexpr unsigned paths=262144;
    auto resident=buffer((64+paths)*4,D3D12_HEAP_TYPE_DEFAULT,true);
    auto back=buffer((64+paths)*4,D3D12_HEAP_TYPE_READBACK);
    auto ticks=buffer(32,D3D12_HEAP_TYPE_READBACK);
    D3D12_QUERY_HEAP_DESC qd{D3D12_QUERY_HEAP_TYPE_TIMESTAMP,4};
    ComPtr<ID3D12QueryHeap> query;
    OK(dev->CreateQueryHeap(&qd,IID_PPV_ARGS(&query)));
    ComPtr<ID3D12Fence> fence;
    OK(dev->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)));
    UINT64 frequency;
    OK(queue->GetTimestampFrequency(&frequency));
    UINT64 serial=0;
    std::cout<<std::setprecision(10)<<"config,seed,mode,train_ms,walk_ms,mean,variance,max,copy_ms\n";
    for(unsigned config=0;config<8;config++) for(unsigned rep=0;rep<18;rep++) for(unsigned i=0;i<6;i++) {
        unsigned mode=(i+rep)%6, seed=rep*6+mode+1, args[]={config,mode,seed};
        if(serial) { OK(alloc->Reset()); OK(list->Reset(alloc.Get(),nullptr)); }
        list->SetComputeRootSignature(root.Get());
        list->SetComputeRoot32BitConstants(0,3,args,0);
        list->SetComputeRootUnorderedAccessView(1,resident->GetGPUVirtualAddress());
        list->EndQuery(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
        if(mode>=2) {
            list->SetPipelineState(ps[0].Get()); list->Dispatch(8,1,1);
            D3D12_RESOURCE_BARRIER b{}; b.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV; b.UAV.pResource=resident.Get();
            list->ResourceBarrier(1,&b);
        }
        list->EndQuery(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
        list->SetPipelineState(ps[1].Get()); list->Dispatch(paths/64,1,1);
        list->EndQuery(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,2);
        D3D12_RESOURCE_BARRIER b{}; b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        b.Transition.pResource=resident.Get(); b.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        b.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS; b.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE;
        list->ResourceBarrier(1,&b); list->CopyResource(back.Get(),resident.Get());
        list->EndQuery(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,3);
        std::swap(b.Transition.StateBefore,b.Transition.StateAfter); list->ResourceBarrier(1,&b);
        list->ResolveQueryData(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,4,ticks.Get(),0);
        OK(list->Close()); ID3D12CommandList* batch[]={list.Get()}; queue->ExecuteCommandLists(1,batch);
        OK(queue->Signal(fence.Get(),++serial)); OK(fence->SetEventOnCompletion(serial,nullptr));
        OK(dev->GetDeviceRemovedReason());
        void *data,*time; OK(back->Map(0,nullptr,&data)); OK(ticks->Map(0,nullptr,&time));
        auto values=static_cast<float*>(data)+64; auto t=static_cast<UINT64*>(time);
        double sum=0,sq=0,peak=0;
        for(unsigned j=0;j<paths;j++) { double v=values[j]; if(!std::isfinite(v)||v<0) return 3; sum+=v; sq+=v*v; peak=std::max(peak,v); }
        if(rep>=2) std::cout<<config<<","<<seed<<","<<mode<<","<<(mode>=2?(t[1]-t[0])*1000.0/frequency:0)<<","<<(t[2]-t[1])*1000.0/frequency<<","<<sum/paths<<","<<(sq-sum*sum/paths)/(paths-1)<<","<<peak<<","<<(t[3]-t[2])*1000.0/frequency<<"\n";
        back->Unmap(0,nullptr); ticks->Unmap(0,nullptr);
    }
}
