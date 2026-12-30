// Partition zero holds static surfaces. Pack up to 64 movable instances per partition.
static bool translatePartitions=false;
static UINT64 partitionBytes=0, updateBytes=0;
static ComPtr<ID3D12Resource> partitioned(Device& d,
    const std::vector<D3D12_RAYTRACING_INSTANCE_DESC>& instances,
    ComPtr<ID3D12Resource> previous,const std::vector<UINT>& changed,float dx,ComPtr<ID3D12Resource>* reuse=nullptr,
    D3D12_RTAS_PARTITIONED_TLAS_OPERATION_DATA* pose=nullptr) {
    ComPtr<ID3D12DeviceRaytracing2> device;
    ComPtr<ID3D12CommandListRaytracing2> commands;
    check(d.device.As(&device),"PTLAS device");
    check(d.list.As(&commands),"PTLAS command list");
    D3D12_RTAS_PARTITIONED_TLAS_INPUTS_DESC desc{};
    desc.Flags=D3D12_RTAS_PARTITIONED_TLAS_FLAG_FAST_TRACE;
    if(translatePartitions) desc.Flags|=D3D12_RTAS_PARTITIONED_TLAS_FLAG_ENABLE_PARTITION_TRANSLATION;
    desc.InstanceCount=UINT(instances.size());
    desc.MaxInstancePerPartitionCount=std::min(64u,desc.InstanceCount-1);
    desc.PartitionCount=1+(desc.InstanceCount-2)/desc.MaxInstancePerPartitionCount+1;
    D3D12_RTAS_OPERATION_INPUTS input{};
    input.Type=D3D12_RTAS_OPERATION_TYPE_PARTITIONED_TLAS;
    input.pPartitionedTLASInputsDesc=&desc;
    // A pose record is local to one replay on the same in-place TLAS and scratch.
    // Device::resources keeps the two sets of immutable upload buffers alive.
    auto dst=previous;
    D3D12_RTAS_PARTITIONED_TLAS_OPERATION_DATA data{};
    if(pose && pose->IndirectPartitionedTlasOps) {
        data=*pose;
    } else {
        D3D12_RTAS_OPERATION_PREBUILD_INFO sizes{};
        device->GetRTASOperationPrebuildInfo(&input,&sizes);
        if(!sizes.ResultDataMaxSizeInBytes) throw std::runtime_error("Invalid PTLAS size");
        partitionBytes=sizes.ResultDataMaxSizeInBytes;
        if(!dst) dst=d.buffer(sizes.ResultDataMaxSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto tmp=reuse && *reuse ? *reuse : d.buffer(sizes.ScratchDataSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        if(reuse) *reuse=tmp;
        std::vector<D3D12_RTAS_PARTITIONED_TLAS_OPERATION_WRITE_INSTANCE_ARGS> writes;
        for(UINT j=0;j<(previous ? (translatePartitions ? 0 : changed.size()) : instances.size());++j) {
            UINT i=previous ? changed[j] : j;
            const auto& src=instances[i];
            D3D12_RTAS_PARTITIONED_TLAS_OPERATION_WRITE_INSTANCE_ARGS w{};
            std::memcpy(w.Transform,src.Transform,sizeof(w.Transform));
            w.InstanceIndex=i;
            w.PartitionIndex=i ? 1+(i-1)/desc.MaxInstancePerPartitionCount : 0;
            w.InstanceID=src.InstanceID;
            w.InstanceMask=src.InstanceMask;
            w.AccelerationStructure=src.AccelerationStructure;
            writes.push_back(w);
        }
        std::vector<D3D12_RTAS_PARTITIONED_TLAS_OPERATION_TRANSLATE_PARTITION_ARGS> shifts;
        if(previous && translatePartitions) {
            for(size_t j=0;j<changed.size();) {
                UINT i=changed[j], k=desc.MaxInstancePerPartitionCount;
                UINT n=std::min(k,desc.InstanceCount-i);
                if(!i || (i-1)%k || j+n>changed.size() || changed[j+n-1]!=i+n-1)
                    throw std::runtime_error("translation requires complete contiguous partitions");
                shifts.push_back({1+(i-1)/k,{dx,0,0}});
                j+=n;
            }
        }
        auto args=shifts.empty()?d.upload(writes):d.upload(shifts);
        D3D12_RTAS_PARTITIONED_TLAS_OPERATION op{};
        op.Type=D3D12_RTAS_PARTITIONED_TLAS_OPERATION_TYPE_WRITE_INSTANCE;
        op.ArgCount=UINT(writes.size());
        op.ArgData={args->GetGPUVirtualAddress(),sizeof(writes[0])};
        if(!shifts.empty()) {
            op.Type=D3D12_RTAS_PARTITIONED_TLAS_OPERATION_TYPE_TRANSLATE_PARTITION;
            op.ArgCount=UINT(shifts.size());
            op.ArgData={args->GetGPUVirtualAddress(),sizeof(shifts[0])};
        }
        if(previous) updateBytes=op.ArgCount*op.ArgData.StrideInBytes;
        UINT count=1;
        auto ops=d.upload(&op,sizeof(op)), num=d.upload(&count,sizeof(count));
        data.SourceAccelerationStructureData=previous ? previous->GetGPUVirtualAddress() : 0;
        data.DestAccelerationStructureData=dst->GetGPUVirtualAddress();
        data.ScratchAccelerationStructureData=tmp->GetGPUVirtualAddress();
        data.IndirectPartitionedTlasOpCount=num->GetGPUVirtualAddress();
        data.IndirectPartitionedTlasOps=ops->GetGPUVirtualAddress();
        if(pose) *pose=data;
    }
    D3D12_RTAS_OPERATION_DESC request{};
    request.Inputs=input;
    request.pPartitionedTlasOperationData=&data;
    commands->ExecuteIndirectRTASOperations(1,&request,D3D12_EXECUTE_INDIRECT_RTAS_OPERATIONS_FLAG_NONE);
    d.uavBarrier(dst.Get());
    return dst;
}
