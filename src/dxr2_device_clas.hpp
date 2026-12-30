// Single format for the hardware builder. The shader snaps eligible positions
// to the COMPRESSED1 grid without a CPU round trip or two destination queues.
struct DeviceClas {
    using Desc=D3D12_RTAS_CLUSTER_TRIANGLES_INPUTS_DESC;
    Desc desc{};
    UINT capacity=0;
    UINT64 batchBytes=0;
    void plan(ID3D12DeviceRaytracing2* device,Desc base,UINT count,D3D12_RTAS_OPERATION_PREBUILD_INFO& sizes) {
        capacity=std::min(512u,count);
        // Limit the number of extra dispatches while avoiding unused tail slots.
        if(count>capacity) {
            UINT padding=capacity;
            for(UINT n=512;n>=384;--n) {
                UINT unused=(n-count%n)%n;
                if(unused<padding) { capacity=n; padding=unused; }
            }
        }
        desc=base;
        desc.ClusterLimits.MaxArgCount=capacity;
        desc.ClusterLimits.MaxTotalTriangleCount=std::min(base.ClusterLimits.MaxTotalTriangleCount,capacity*84);
        desc.ClusterLimits.MaxSumOfUniqueVertexIndexCounts=std::min(base.ClusterLimits.MaxSumOfUniqueVertexIndexCounts,capacity*252);
        D3D12_RTAS_OPERATION_INPUTS in{};
        in.Type=D3D12_RTAS_OPERATION_TYPE_BUILD_CLAS_FROM_TRIANGLES;
        in.pClusterTrianglesDesc=&desc;
        device->GetRTASOperationPrebuildInfo(&in,&sizes);
        batchBytes=(sizes.ResultDataMaxSizeInBytes+255)&~UINT64(255);
        sizes.ResultDataMaxSizeInBytes=batchBytes*((count+capacity-1)/capacity);
    }
    void record(Device& d,ID3D12CommandListRaytracing2* commands,MixedInput& mixed,UINT shapes,
                ID3D12Resource* vertices,ID3D12Resource* indices,ID3D12Resource* geometry,
                ID3D12Resource* clas,ID3D12Resource* scratch,ID3D12Resource* addresses) {
        using Arg=D3D12_RTAS_OPERATION_BUILD_CLAS_FROM_TRIANGLES_ARGS;
        static_assert(sizeof(Arg)==80 && offsetof(Arg,VertexBuffer)==32 && offsetof(Arg,GeometryIndexAndFlagsArray)==48);
        auto& gpu=mixed.gpu;
        auto code=loadComputeBinary(std::string(RT_CLUSTER_SHADER_PATH)+".device");
        check(d.device->CreateRootSignature(0,code.data(),code.size(),IID_PPV_ARGS(&gpu.root)),"device CLAS root");
        D3D12_COMPUTE_PIPELINE_STATE_DESC ps{};
        ps.pRootSignature=gpu.root.Get(); ps.CS={code.data(),code.size()};
        check(d.device->CreateComputePipelineState(&ps,IID_PPV_ARGS(&gpu.pso)),"device CLAS PSO");
        const UINT count=UINT(mixed.quantized.size());
        auto mask=d.upload(std::vector<UINT>(mixed.quantized.begin(),mixed.quantized.end()));
        auto tmp=d.buffer(capacity*(80+3024),D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto va=tmp->GetGPUVirtualAddress();
        auto list=d.list.Get();
        constexpr auto read=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
        constexpr auto write=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
        for(UINT first=0;first<count;first+=capacity) {
            if(first) {
                gpu.transition(list,tmp.Get(),read,write);
                d.uavBarrier(scratch);
            }
            list->SetComputeRootSignature(gpu.root.Get());
            list->SetPipelineState(gpu.pso.Get());
            list->SetComputeRootShaderResourceView(1,vertices->GetGPUVirtualAddress());
            list->SetComputeRootShaderResourceView(2,mask->GetGPUVirtualAddress());
            list->SetComputeRootUnorderedAccessView(3,va);
            UINT params[13]={shapes,fineGrid?19u:17u,0,first};
            UINT64 sources[]={vertices->GetGPUVirtualAddress(),indices->GetGPUVirtualAddress(),
                geometry->GetGPUVirtualAddress(),va};
            std::memcpy(params+4,sources,sizeof(sources));
            params[12]=capacity;
            list->SetComputeRoot32BitConstants(0,13,params,0);
            auto part=desc;
            part.ClusterLimits.MaxArgCount=std::min(capacity,count-first);
            list->Dispatch(part.ClusterLimits.MaxArgCount,1,1);
            gpu.transition(list,tmp.Get(),write,read);
            D3D12_RTAS_BATCHED_OPERATION_DATA batch{};
            batch.BatchScratchData=scratch->GetGPUVirtualAddress();
            batch.BatchResultData=clas->GetGPUVirtualAddress()+batchBytes*(first/capacity);
            batch.IndirectArgumentArray={va,sizeof(Arg)};
            batch.ResultAddressArray={addresses->GetGPUVirtualAddress()+8ull*first,8};
            D3D12_RTAS_OPERATION_DESC op{};
            op.Inputs.Type=D3D12_RTAS_OPERATION_TYPE_BUILD_CLAS_FROM_TRIANGLES;
            op.Inputs.pClusterTrianglesDesc=&part;
            op.pBatchedOperationData=&batch;
            commands->ExecuteIndirectRTASOperations(1,&op,D3D12_EXECUTE_INDIRECT_RTAS_OPERATIONS_FLAG_NONE);
        }
    }
};
