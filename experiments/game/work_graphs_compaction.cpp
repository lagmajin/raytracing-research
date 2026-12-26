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
#include <string>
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
    if(argc!=9 && argc!=10) { std::cerr<<"usage: work_graphs_compaction graph.dxil fused.dxil reset.dxil classify.dxil arguments.dxil shade.dxil count mask [work_iters]\n"; return 2; }
    try {
        struct Control { unsigned gridX,gridY,gridZ,count,mask; };
        const auto parse=[](const char* text) -> unsigned {
            std::string s(text); size_t end=0;
            if(s.empty() || s[0]=='-') throw std::runtime_error("invalid unsigned argument");
            unsigned long value=std::stoul(s,&end);
            if(end!=s.size() || value>0xfffffffful) throw std::runtime_error("invalid unsigned argument");
            return static_cast<unsigned>(value);
        };
        const unsigned count=parse(argv[7]),mask=parse(argv[8]);
        const unsigned workIters=argc==10?parse(argv[9]):16;
        if(count>4096) throw std::runtime_error("count must be 0..4096");
        if(workIters>1024) throw std::runtime_error("work_iters must be 0..1024");
        const unsigned groups=std::max(1u,(count+63)/64), wordsPerOutput=groups*64;
        const UINT64 outputBytes=UINT64(wordsPerOutput)*sizeof(unsigned);
        Control control{groups,1,1,count,mask};
        auto graphShader=read(argv[1]), computeShader=read(argv[2]);
        auto resetShader=read(argv[3]), classifyShader=read(argv[4]), argumentsShader=read(argv[5]), shadeShader=read(argv[6]);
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
        D3D12_ROOT_PARAMETER rootParameter[5]{}; rootParameter[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV; rootParameter[0].Descriptor.ShaderRegister=0; rootParameter[0].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        rootParameter[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS; rootParameter[1].Constants.ShaderRegister=0; rootParameter[1].Constants.Num32BitValues=2; rootParameter[1].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        rootParameter[2].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV; rootParameter[2].Descriptor.ShaderRegister=1; rootParameter[2].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        rootParameter[3].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV; rootParameter[3].Descriptor.ShaderRegister=2; rootParameter[3].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        rootParameter[4].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV; rootParameter[4].Descriptor.ShaderRegister=3; rootParameter[4].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        D3D12_ROOT_SIGNATURE_DESC rootDesc{}; rootDesc.NumParameters=5; rootDesc.pParameters=rootParameter;
        ComPtr<ID3DBlob> rootBlob,errors; check(D3D12SerializeRootSignature(&rootDesc,D3D_ROOT_SIGNATURE_VERSION_1,&rootBlob,&errors),"serialize root");
        ComPtr<ID3D12RootSignature> root; check(device->CreateRootSignature(0,rootBlob->GetBufferPointer(),rootBlob->GetBufferSize(),IID_PPV_ARGS(&root)),"root");
        D3D12_COMPUTE_PIPELINE_STATE_DESC cp{}; cp.pRootSignature=root.Get(); cp.CS={computeShader.data(),computeShader.size()};
        ComPtr<ID3D12PipelineState> pipeline; check(device->CreateComputePipelineState(&cp,IID_PPV_ARGS(&pipeline)),"compute pipeline");
        ComPtr<ID3D12PipelineState> resetPipeline,classifyPipeline,argumentsPipeline,shadePipeline;
        cp.CS={resetShader.data(),resetShader.size()}; check(device->CreateComputePipelineState(&cp,IID_PPV_ARGS(&resetPipeline)),"reset pipeline");
        cp.CS={classifyShader.data(),classifyShader.size()}; check(device->CreateComputePipelineState(&cp,IID_PPV_ARGS(&classifyPipeline)),"classify pipeline");
        cp.CS={argumentsShader.data(),argumentsShader.size()}; check(device->CreateComputePipelineState(&cp,IID_PPV_ARGS(&argumentsPipeline)),"arguments pipeline");
        cp.CS={shadeShader.data(),shadeShader.size()}; check(device->CreateComputePipelineState(&cp,IID_PPV_ARGS(&shadePipeline)),"shade pipeline");
        D3D12_INDIRECT_ARGUMENT_DESC dispatchArgument{}; dispatchArgument.Type=D3D12_INDIRECT_ARGUMENT_TYPE_DISPATCH;
        D3D12_COMMAND_SIGNATURE_DESC signatureDesc{}; signatureDesc.ByteStride=sizeof(D3D12_DISPATCH_ARGUMENTS); signatureDesc.NumArgumentDescs=1; signatureDesc.pArgumentDescs=&dispatchArgument;
        ComPtr<ID3D12CommandSignature> signature; check(device->CreateCommandSignature(&signatureDesc,nullptr,IID_PPV_ARGS(&signature)),"dispatch command signature");
        D3D12_DXIL_LIBRARY_DESC library{}; library.DXILLibrary={graphShader.data(),graphShader.size()};
        D3D12_WORK_GRAPH_DESC graph{}; graph.ProgramName=L"minimal"; graph.Flags=D3D12_WORK_GRAPH_FLAG_INCLUDE_ALL_AVAILABLE_NODES;
        ID3D12RootSignature* rootPtr=root.Get();
        D3D12_STATE_SUBOBJECT sub[3]={{D3D12_STATE_SUBOBJECT_TYPE_DXIL_LIBRARY,&library},{D3D12_STATE_SUBOBJECT_TYPE_GLOBAL_ROOT_SIGNATURE,&rootPtr},{D3D12_STATE_SUBOBJECT_TYPE_WORK_GRAPH,&graph}};
        D3D12_STATE_OBJECT_DESC stateDesc{D3D12_STATE_OBJECT_TYPE_EXECUTABLE,3,sub};
        ComPtr<ID3D12StateObject> state; check(device5->CreateStateObject(&stateDesc,IID_PPV_ARGS(&state)),"work graph state");
        ComPtr<ID3D12StateObjectProperties1> stateProps; check(state.As(&stateProps),"state properties1");
        ComPtr<ID3D12WorkGraphProperties> graphProps; check(state.As(&graphProps),"graph properties");
        UINT index=graphProps->GetWorkGraphIndex(L"minimal"); if(index==UINT_MAX) throw std::runtime_error("graph not found");
        D3D12_NODE_ID node{L"classify",0}; UINT entry=graphProps->GetEntrypointIndex(index,node); if(entry==UINT_MAX) throw std::runtime_error("entry not found");
        D3D12_WORK_GRAPH_MEMORY_REQUIREMENTS memory{}; graphProps->GetWorkGraphMemoryRequirements(index,&memory);
        if(memory.MaxSizeInBytes>256*1024*1024) throw std::runtime_error("backing memory limit exceeded");
        ComPtr<ID3D12Resource> backing;
        if(memory.MaxSizeInBytes) backing=buffer(device.Get(),memory.MaxSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto graphOutput=buffer(device.Get(),outputBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto computeOutput=buffer(device.Get(),outputBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto twoPassOutput=buffer(device.Get(),outputBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto workQueue=buffer(device.Get(),outputBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto counter=buffer(device.Get(),sizeof(unsigned),D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto arguments=buffer(device.Get(),sizeof(D3D12_DISPATCH_ARGUMENTS),D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto readback=buffer(device.Get(),3*outputBytes,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_FLAG_NONE);
        D3D12_COMMAND_QUEUE_DESC queueDesc{}; queueDesc.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;
        ComPtr<ID3D12CommandQueue> queue; check(device->CreateCommandQueue(&queueDesc,IID_PPV_ARGS(&queue)),"queue");
        constexpr unsigned warmup=8, measured=32, rounds=warmup+measured, queryCount=rounds*6;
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
        dispatch.NodeCPUInput.EntrypointIndex=entry; dispatch.NodeCPUInput.NumRecords=1; dispatch.NodeCPUInput.pRecords=&control; dispatch.NodeCPUInput.RecordStrideInBytes=sizeof(control);
        // Separate initialization/warmup from the recorded steady-state samples.
        list10->DispatchGraph(&dispatch);
        D3D12_RESOURCE_BARRIER initBarrier{}; initBarrier.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV; initBarrier.UAV.pResource=nullptr;
        list->ResourceBarrier(1,&initBarrier);
        program.WorkGraph.Flags=D3D12_SET_WORK_GRAPH_FLAG_NONE;
        for(unsigned round=0;round<rounds;++round) {
            for(unsigned position=0;position<3;++position) {
                // Rotate execution order to distribute order-dependent noise.
                const unsigned mode=(position+round)%3;
                const unsigned base=round*6+mode*2;
                if(mode==0) {
                    list->SetComputeRootUnorderedAccessView(0,graphOutput->GetGPUVirtualAddress());
                    list10->SetProgram(&program);
                } else {
                    list->SetPipelineState(mode==1?pipeline.Get():resetPipeline.Get());
                    list->SetComputeRootUnorderedAccessView(0,mode==1?computeOutput->GetGPUVirtualAddress():twoPassOutput->GetGPUVirtualAddress());
                    list->SetComputeRoot32BitConstants(1,2,&control.count,0);
                    if(mode==2) {
                        list->SetComputeRootUnorderedAccessView(2,workQueue->GetGPUVirtualAddress());
                        list->SetComputeRootUnorderedAccessView(3,counter->GetGPUVirtualAddress());
                        list->SetComputeRootUnorderedAccessView(4,arguments->GetGPUVirtualAddress());
                    }
                }
                list->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,base);
                if(mode==0) list10->DispatchGraph(&dispatch);
                else if(mode==1) list->Dispatch(groups,1,1);
                else {
                    // Reset counter, classify and append, build indirect args,
                    // then execute only the compacted records. All setup and
                    // synchronization between these phases are timed.
                    list->Dispatch(1,1,1);
                    list->ResourceBarrier(1,&initBarrier);
                    list->SetPipelineState(classifyPipeline.Get());
                    list->Dispatch(groups,1,1);
                    list->ResourceBarrier(1,&initBarrier);
                    list->SetPipelineState(argumentsPipeline.Get());
                    list->Dispatch(1,1,1);
                    D3D12_RESOURCE_BARRIER argBarrier{}; argBarrier.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                    argBarrier.Transition.pResource=arguments.Get(); argBarrier.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                    argBarrier.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS; argBarrier.Transition.StateAfter=D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT;
                    list->ResourceBarrier(1,&argBarrier);
                    list->SetPipelineState(shadePipeline.Get());
                    list->ExecuteIndirect(signature.Get(),1,arguments.Get(),0,nullptr,0);
                    std::swap(argBarrier.Transition.StateBefore,argBarrier.Transition.StateAfter);
                    list->ResourceBarrier(1,&argBarrier);
                }
                list->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,base+1);
                // Avoid overlapping writes and backing-memory reuse; outside timing interval.
                list->ResourceBarrier(1,&initBarrier);
            }
        }
        list->ResolveQueryData(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,queryCount,timestamps.Get(),0);
        D3D12_RESOURCE_BARRIER barriers[3]{};
        for(int i=0;i<3;++i) { barriers[i].Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION; barriers[i].Transition.pResource=i==0?graphOutput.Get():i==1?computeOutput.Get():twoPassOutput.Get(); barriers[i].Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES; barriers[i].Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS; barriers[i].Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE; }
        list->ResourceBarrier(3,barriers); list->CopyBufferRegion(readback.Get(),0,graphOutput.Get(),0,outputBytes); list->CopyBufferRegion(readback.Get(),outputBytes,computeOutput.Get(),0,outputBytes); list->CopyBufferRegion(readback.Get(),2*outputBytes,twoPassOutput.Get(),0,outputBytes);
        check(list->Close(),"close"); ID3D12CommandList* lists[]={list.Get()}; queue->ExecuteCommandLists(1,lists);
        ComPtr<ID3D12Fence> fence; check(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"fence"); check(queue->Signal(fence.Get(),1),"signal");
        HANDLE event=CreateEventW(nullptr,FALSE,FALSE,nullptr); if(!event) throw std::runtime_error("create event");
        check(fence->SetEventOnCompletion(1,event),"fence event"); DWORD waited=WaitForSingleObject(event,30000); CloseHandle(event); if(waited!=WAIT_OBJECT_0) throw std::runtime_error("GPU wait failed");
        void* mapped=nullptr; D3D12_RANGE range{0,SIZE_T(3*outputBytes)}; check(readback->Map(0,&range,&mapped),"map");
        const auto* words=static_cast<const unsigned*>(mapped); bool good=true;
        for(unsigned i=0;i<wordsPerOutput;++i) {
            unsigned expected=0xffffffffu;
            if(i<control.count && ((i & control.mask)==0)) { expected=i+1; for(unsigned k=0;k<workIters;k++) expected=(expected^(expected>>13))*1664525u+1013904223u; }
            if(words[i]!=expected || words[i+wordsPerOutput]!=expected || words[i+2*wordsPerOutput]!=expected) { std::cerr<<"mismatch index="<<i<<" graph="<<words[i]<<" compute="<<words[i+wordsPerOutput]<<" two_pass="<<words[i+2*wordsPerOutput]<<" expected="<<expected<<"\n"; good=false; break; }
        }
        D3D12_RANGE written{0,0}; readback->Unmap(0,&written);
        void* timeData=nullptr; D3D12_RANGE timeRange{0,queryCount*sizeof(UINT64)};
        check(timestamps->Map(0,&timeRange,&timeData),"map timestamps");
        const auto* ticks=static_cast<const UINT64*>(timeData);
        std::vector<double> graphTimes,computeTimes,twoPassTimes;
        for(unsigned round=warmup;round<rounds;++round) {
            const unsigned base=round*6;
            if(ticks[base+1]<ticks[base] || ticks[base+3]<ticks[base+2] || ticks[base+5]<ticks[base+4]) throw std::runtime_error("invalid timestamp order");
            graphTimes.push_back(1e6*double(ticks[base+1]-ticks[base])/double(frequency));
            computeTimes.push_back(1e6*double(ticks[base+3]-ticks[base+2])/double(frequency));
            twoPassTimes.push_back(1e6*double(ticks[base+5]-ticks[base+4])/double(frequency));
        }
        timestamps->Unmap(0,&written);
        auto report=[](const char* label,std::vector<double>& values) {
            std::sort(values.begin(),values.end());
            std::cout<<label<<"_us_min="<<values.front()<<" median="<<(values[values.size()/2-1]+values[values.size()/2])/2<<" max="<<values.back()<<'\n';
        };
        std::cout<<"count="<<control.count<<" mask="<<control.mask<<" groups="<<groups<<" work_iters="<<workIters<<"\nbacking_bytes="<<memory.MaxSizeInBytes<<"\nvalues="<<(good?"equal":"mismatch")<<" words_checked="<<wordsPerOutput<<"\ntimestamp_frequency="<<frequency<<" warmup="<<warmup<<" measured="<<measured<<'\n';
        report("work_graph",graphTimes); report("compute_fused",computeTimes); report("compute_compaction_indirect",twoPassTimes);
        return good?0:1;
    } catch(const std::exception& e) { std::cerr<<"work_graphs_compaction: "<<e.what()<<'\n'; return 1; }
}
