#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <algorithm>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <vector>

using Microsoft::WRL::ComPtr;
static void check(HRESULT hr,const char* what) { if(FAILED(hr)) { std::cerr<<what<<" HRESULT=0x"<<std::hex<<unsigned(hr)<<'\n'; throw std::runtime_error(what); } }
static std::vector<char> read(const char* path) {
    std::ifstream f(path,std::ios::binary|std::ios::ate);
    if(!f || f.tellg()<=0) throw std::runtime_error("cannot read shader");
    std::vector<char> out(size_t(f.tellg())); f.seekg(0); f.read(out.data(),out.size());
    if(!f) throw std::runtime_error("shader read failed"); return out;
}
static ComPtr<ID3D12Resource> buffer(ID3D12Device* d,UINT64 size,D3D12_HEAP_TYPE heap,D3D12_RESOURCE_STATES state,D3D12_RESOURCE_FLAGS flags) {
    D3D12_HEAP_PROPERTIES hp{}; hp.Type=heap; hp.CreationNodeMask=hp.VisibleNodeMask=1;
    D3D12_RESOURCE_DESC rd{}; rd.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER; rd.Width=size; rd.Height=1; rd.DepthOrArraySize=1; rd.MipLevels=1; rd.SampleDesc.Count=1; rd.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR; rd.Flags=flags;
    ComPtr<ID3D12Resource> r; check(d->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&rd,state,nullptr,IID_PPV_ARGS(&r)),"buffer"); return r;
}
int main(int argc,char** argv) {
    if(argc!=3) { std::cerr<<"usage: work_graphs_run graph.dxil compute.dxil\n"; return 2; }
    try {
        auto graphShader=read(argv[1]), computeShader=read(argv[2]);
        ComPtr<IDXGIFactory6> factory; check(CreateDXGIFactory2(0,IID_PPV_ARGS(&factory)),"factory");
        ComPtr<ID3D12Device> device;
        for(UINT i=0;;++i) {
            ComPtr<IDXGIAdapter1> adapter;
            HRESULT hr=factory->EnumAdapterByGpuPreference(i,DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE,IID_PPV_ARGS(&adapter));
            if(hr==DXGI_ERROR_NOT_FOUND) break; check(hr,"adapter");
            DXGI_ADAPTER_DESC1 desc{}; check(adapter->GetDesc1(&desc),"adapter desc");
            if(desc.Flags&DXGI_ADAPTER_FLAG_SOFTWARE) continue;
            if(SUCCEEDED(D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_12_0,IID_PPV_ARGS(&device)))) break;
        }
        if(!device) throw std::runtime_error("no compatible physical GPU");
        D3D12_FEATURE_DATA_D3D12_OPTIONS21 caps{};
        HRESULT hr=device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS21,&caps,sizeof(caps));
        if(FAILED(hr) || caps.WorkGraphsTier<D3D12_WORK_GRAPHS_TIER_1_0) { std::cout<<"work graphs unsupported or query failed\n"; return 77; }
        ComPtr<ID3D12Device5> device5; check(device.As(&device5),"device5");
        D3D12_ROOT_PARAMETER rootParameter{}; rootParameter.ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV; rootParameter.Descriptor.ShaderRegister=0; rootParameter.ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        D3D12_ROOT_SIGNATURE_DESC rootDesc{}; rootDesc.NumParameters=1; rootDesc.pParameters=&rootParameter;
        ComPtr<ID3DBlob> rootBlob,errors; check(D3D12SerializeRootSignature(&rootDesc,D3D_ROOT_SIGNATURE_VERSION_1,&rootBlob,&errors),"serialize root");
        ComPtr<ID3D12RootSignature> root; check(device->CreateRootSignature(0,rootBlob->GetBufferPointer(),rootBlob->GetBufferSize(),IID_PPV_ARGS(&root)),"root");
        D3D12_COMPUTE_PIPELINE_STATE_DESC cp{}; cp.pRootSignature=root.Get(); cp.CS={computeShader.data(),computeShader.size()};
        ComPtr<ID3D12PipelineState> pipeline; check(device->CreateComputePipelineState(&cp,IID_PPV_ARGS(&pipeline)),"compute pipeline");
        D3D12_DXIL_LIBRARY_DESC library{}; library.DXILLibrary={graphShader.data(),graphShader.size()};
        D3D12_WORK_GRAPH_DESC graph{}; graph.ProgramName=L"minimal"; graph.Flags=D3D12_WORK_GRAPH_FLAG_INCLUDE_ALL_AVAILABLE_NODES;
        ID3D12RootSignature* rootPtr=root.Get();
        D3D12_STATE_SUBOBJECT sub[3]={{D3D12_STATE_SUBOBJECT_TYPE_DXIL_LIBRARY,&library},{D3D12_STATE_SUBOBJECT_TYPE_GLOBAL_ROOT_SIGNATURE,&rootPtr},{D3D12_STATE_SUBOBJECT_TYPE_WORK_GRAPH,&graph}};
        D3D12_STATE_OBJECT_DESC stateDesc{D3D12_STATE_OBJECT_TYPE_EXECUTABLE,3,sub};
        ComPtr<ID3D12StateObject> state; check(device5->CreateStateObject(&stateDesc,IID_PPV_ARGS(&state)),"work graph state");
        ComPtr<ID3D12StateObjectProperties1> stateProps; check(state.As(&stateProps),"state properties1");
        ComPtr<ID3D12WorkGraphProperties> graphProps; check(state.As(&graphProps),"graph properties");
        UINT index=graphProps->GetWorkGraphIndex(L"minimal"); if(index==UINT_MAX) throw std::runtime_error("graph not found");
        D3D12_NODE_ID node{L"main",0}; UINT entry=graphProps->GetEntrypointIndex(index,node); if(entry==UINT_MAX) throw std::runtime_error("entry not found");
        D3D12_WORK_GRAPH_MEMORY_REQUIREMENTS memory{}; graphProps->GetWorkGraphMemoryRequirements(index,&memory);
        if(memory.MaxSizeInBytes>256*1024*1024) throw std::runtime_error("backing memory limit exceeded");
        ComPtr<ID3D12Resource> backing;
        if(memory.MaxSizeInBytes) backing=buffer(device.Get(),memory.MaxSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto graphOutput=buffer(device.Get(),256,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto computeOutput=buffer(device.Get(),256,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto readback=buffer(device.Get(),512,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_FLAG_NONE);
        D3D12_COMMAND_QUEUE_DESC queueDesc{}; queueDesc.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;
        ComPtr<ID3D12CommandQueue> queue; check(device->CreateCommandQueue(&queueDesc,IID_PPV_ARGS(&queue)),"queue");
        constexpr unsigned warmup=8, measured=32, rounds=warmup+measured, queryCount=rounds*4;
        UINT64 frequency=0; check(queue->GetTimestampFrequency(&frequency),"timestamp frequency");
        if(!frequency) throw std::runtime_error("zero timestamp frequency");
        D3D12_QUERY_HEAP_DESC queryDesc{}; queryDesc.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP; queryDesc.Count=queryCount;
        ComPtr<ID3D12QueryHeap> queries; check(device->CreateQueryHeap(&queryDesc,IID_PPV_ARGS(&queries)),"timestamp heap");
        auto timestamps=buffer(device.Get(),queryCount*sizeof(UINT64),D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_FLAG_NONE);
        ComPtr<ID3D12CommandAllocator> allocator; check(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&allocator)),"allocator");
        ComPtr<ID3D12GraphicsCommandList> list; check(device->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,allocator.Get(),nullptr,IID_PPV_ARGS(&list)),"command list");
        ComPtr<ID3D12GraphicsCommandList10> list10; check(list.As(&list10),"command list 10");
        list->SetComputeRootSignature(root.Get()); list->SetComputeRootUnorderedAccessView(0,graphOutput->GetGPUVirtualAddress());
        D3D12_SET_PROGRAM_DESC program{}; program.Type=D3D12_PROGRAM_TYPE_WORK_GRAPH;
        program.WorkGraph.ProgramIdentifier=stateProps->GetProgramIdentifier(L"minimal"); program.WorkGraph.Flags=D3D12_SET_WORK_GRAPH_FLAG_INITIALIZE;
        if(backing) program.WorkGraph.BackingMemory={backing->GetGPUVirtualAddress(),memory.MaxSizeInBytes};
        list10->SetProgram(&program);
        D3D12_DISPATCH_GRAPH_DESC dispatch{}; dispatch.Mode=D3D12_DISPATCH_MODE_NODE_CPU_INPUT;
        dispatch.NodeCPUInput.EntrypointIndex=entry; dispatch.NodeCPUInput.NumRecords=1;
        // Separate initialization/warmup from the recorded steady-state samples.
        list10->DispatchGraph(&dispatch);
        D3D12_RESOURCE_BARRIER initBarrier{}; initBarrier.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV; initBarrier.UAV.pResource=nullptr;
        list->ResourceBarrier(1,&initBarrier);
        program.WorkGraph.Flags=D3D12_SET_WORK_GRAPH_FLAG_NONE;
        for(unsigned round=0;round<rounds;++round) {
            for(unsigned position=0;position<2;++position) {
                const bool runGraph=(position==(round%2));
                const unsigned base=round*4+(runGraph?0:2);
                if(runGraph) {
                    list->SetComputeRootUnorderedAccessView(0,graphOutput->GetGPUVirtualAddress());
                    list10->SetProgram(&program);
                } else {
                    list->SetPipelineState(pipeline.Get());
                    list->SetComputeRootUnorderedAccessView(0,computeOutput->GetGPUVirtualAddress());
                }
                list->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,base);
                if(runGraph) list10->DispatchGraph(&dispatch); else list->Dispatch(1,1,1);
                list->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,base+1);
                // Avoid overlapping writes and backing-memory reuse; outside timing interval.
                list->ResourceBarrier(1,&initBarrier);
            }
        }
        list->ResolveQueryData(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,queryCount,timestamps.Get(),0);
        D3D12_RESOURCE_BARRIER barriers[2]{};
        for(int i=0;i<2;++i) { barriers[i].Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION; barriers[i].Transition.pResource=i?computeOutput.Get():graphOutput.Get(); barriers[i].Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES; barriers[i].Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS; barriers[i].Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE; }
        list->ResourceBarrier(2,barriers); list->CopyBufferRegion(readback.Get(),0,graphOutput.Get(),0,256); list->CopyBufferRegion(readback.Get(),256,computeOutput.Get(),0,256);
        check(list->Close(),"close"); ID3D12CommandList* lists[]={list.Get()}; queue->ExecuteCommandLists(1,lists);
        ComPtr<ID3D12Fence> fence; check(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"fence"); check(queue->Signal(fence.Get(),1),"signal");
        HANDLE event=CreateEventW(nullptr,FALSE,FALSE,nullptr); if(!event) throw std::runtime_error("create event");
        check(fence->SetEventOnCompletion(1,event),"fence event"); DWORD waited=WaitForSingleObject(event,30000); CloseHandle(event); if(waited!=WAIT_OBJECT_0) throw std::runtime_error("GPU wait failed");
        void* mapped=nullptr; D3D12_RANGE range{0,512}; check(readback->Map(0,&range,&mapped),"map");
        const auto* words=static_cast<const unsigned*>(mapped); bool good=true;
        for(unsigned i=0;i<64;++i) if(words[i]!=i*17+3 || words[i+64]!=i*17+3 || words[i]!=words[i+64]) { std::cerr<<"mismatch index="<<i<<"\n"; good=false; break; }
        D3D12_RANGE written{0,0}; readback->Unmap(0,&written);
        void* timeData=nullptr; D3D12_RANGE timeRange{0,queryCount*sizeof(UINT64)};
        check(timestamps->Map(0,&timeRange,&timeData),"map timestamps");
        const auto* ticks=static_cast<const UINT64*>(timeData);
        std::vector<double> graphTimes,computeTimes;
        for(unsigned round=warmup;round<rounds;++round) {
            const unsigned base=round*4;
            if(ticks[base+1]<ticks[base] || ticks[base+3]<ticks[base+2]) throw std::runtime_error("invalid timestamp order");
            graphTimes.push_back(1e6*double(ticks[base+1]-ticks[base])/double(frequency));
            computeTimes.push_back(1e6*double(ticks[base+3]-ticks[base+2])/double(frequency));
        }
        timestamps->Unmap(0,&written);
        auto report=[](const char* label,std::vector<double>& values) {
            std::sort(values.begin(),values.end());
            std::cout<<label<<"_us_min="<<values.front()<<" median="<<(values[values.size()/2-1]+values[values.size()/2])/2<<" max="<<values.back()<<'\n';
        };
        std::cout<<"backing_bytes="<<memory.MaxSizeInBytes<<"\nvalues="<<(good?"64/64 equal":"mismatch")<<"\ntimestamp_frequency="<<frequency<<" warmup="<<warmup<<" measured="<<measured<<'\n';
        report("work_graph",graphTimes); report("compute",computeTimes);
        return good?0:1;
    } catch(const std::exception& e) { std::cerr<<"work_graphs_run: "<<e.what()<<'\n'; return 1; }
}
