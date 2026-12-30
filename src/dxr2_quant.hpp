// Classification returns one word per cluster. Reuse only a batch of packed
// positions at a time so the entire compressed scene never resides in VRAM.
static bool gpuQuant=false;
struct MixedGpu {
    ComPtr<ID3D12RootSignature> root;
    ComPtr<ID3D12PipelineState> pso;
    ComPtr<ID3D12Resource> src,ids,tmp;
    UINT faces=0;
    double classifyMs=0;
    void dispatch(ID3D12GraphicsCommandList* list,ID3D12Resource* dst,UINT first,UINT count,bool pack) {
        UINT params[]={faces,fineGrid?19u:17u,UINT(pack),first};
        list->SetComputeRootSignature(root.Get());
        list->SetPipelineState(pso.Get());
        list->SetComputeRoot32BitConstants(0,4,params,0);
        list->SetComputeRootShaderResourceView(1,src->GetGPUVirtualAddress());
        list->SetComputeRootShaderResourceView(2,(pack?ids:src)->GetGPUVirtualAddress());
        list->SetComputeRootUnorderedAccessView(3,dst->GetGPUVirtualAddress());
        list->Dispatch(count,1,1);
    }
    static void transition(ID3D12GraphicsCommandList* list,ID3D12Resource* buf,D3D12_RESOURCE_STATES a,D3D12_RESOURCE_STATES b) {
        D3D12_RESOURCE_BARRIER t{};
        t.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        t.Transition={buf,D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,a,b};
        list->ResourceBarrier(1,&t);
    }
    void classify(Device& d,const std::vector<float>& v,std::vector<unsigned char>& mask) {
        const UINT count=UINT(mask.size());
        if(count>65535) throw std::runtime_error("use CPU mixed CLAS above 65535 clusters");
        faces=UINT(v.size()/18);
        src=d.upload(v);
        auto code=loadComputeBinary(std::string(RT_CLUSTER_SHADER_PATH)+".quant");
        check(d.device->CreateRootSignature(0,code.data(),code.size(),IID_PPV_ARGS(&root)),"quant root");
        D3D12_COMPUTE_PIPELINE_STATE_DESC ps{};
        ps.pRootSignature=root.Get(); ps.CS={code.data(),code.size()};
        check(d.device->CreateComputePipelineState(&ps,IID_PPV_ARGS(&pso)),"quant pipeline");
        // Keep the main list open. Only the small format mask must be ready
        // for CPU prebuild queries before recording the CLAS batches.
        ComPtr<ID3D12CommandAllocator> alloc;
        ComPtr<ID3D12GraphicsCommandList> list;
        check(d.device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&alloc)),"mask allocator");
        check(d.device->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,alloc.Get(),nullptr,IID_PPV_ARGS(&list)),"mask list");
        auto flags=d.buffer(count*4,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto result=d.buffer(16+count*4,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        ComPtr<ID3D12QueryHeap> query;
        D3D12_QUERY_HEAP_DESC q{D3D12_QUERY_HEAP_TYPE_TIMESTAMP,2,0};
        check(d.device->CreateQueryHeap(&q,IID_PPV_ARGS(&query)),"quant timestamps");
        list->EndQuery(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
        dispatch(list.Get(),flags.Get(),0,count,false);
        transition(list.Get(),flags.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_SOURCE);
        list->CopyBufferRegion(result.Get(),16,flags.Get(),0,count*4);
        list->EndQuery(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
        list->ResolveQueryData(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,2,result.Get(),0);
        check(list->Close(),"quant close");
        ComPtr<ID3D12Fence> fence;
        check(d.device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"quant fence");
        ID3D12CommandList* lists[]={list.Get()};
        d.queue->ExecuteCommandLists(1,lists);
        check(d.queue->Signal(fence.Get(),1),"quant signal");
        check(fence->SetEventOnCompletion(1,nullptr),"quant wait");
        check(d.device->GetDeviceRemovedReason(),"quant device");
        UINT64 hz;
        check(d.queue->GetTimestampFrequency(&hz),"quant clock");
        void* ptr=nullptr;
        check(result->Map(0,nullptr,&ptr),"mask map");
        auto ticks=static_cast<const UINT64*>(ptr);
        classifyMs=1000.*(ticks[1]-ticks[0])/hz;
        auto words=reinterpret_cast<const UINT*>(ticks+2);
        for(UINT i=0;i<count;++i) mask[i]=mask[i] && words[i]==1;
        result->Unmap(0,nullptr);
    }
};
