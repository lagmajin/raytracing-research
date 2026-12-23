// Partition zero holds static surfaces. Pack up to 64 movable instances per partition.
static ComPtr<ID3D12Resource> partitioned(Device& d,
    const std::vector<D3D12_RAYTRACING_INSTANCE_DESC>& instances,
    ComPtr<ID3D12Resource> previous,const std::vector<UINT>& changed) {
    ComPtr<ID3D12DeviceRaytracing2> device;
    ComPtr<ID3D12CommandListRaytracing2> commands;
    check(d.device.As(&device),"PTLAS device");
    check(d.list.As(&commands),"PTLAS command list");
    D3D12_RTAS_PARTITIONED_TLAS_INPUTS_DESC desc{};
    desc.Flags=D3D12_RTAS_PARTITIONED_TLAS_FLAG_FAST_TRACE;
    desc.InstanceCount=UINT(instances.size());
    desc.MaxInstancePerPartitionCount=std::min(64u,desc.InstanceCount-1);
    desc.PartitionCount=1+(desc.InstanceCount-2)/desc.MaxInstancePerPartitionCount+1;
    D3D12_RTAS_OPERATION_INPUTS input{};
    input.Type=D3D12_RTAS_OPERATION_TYPE_PARTITIONED_TLAS;
    input.pPartitionedTLASInputsDesc=&desc;
    D3D12_RTAS_OPERATION_PREBUILD_INFO sizes{};
    device->GetRTASOperationPrebuildInfo(&input,&sizes);
    if(!sizes.ResultDataMaxSizeInBytes) throw std::runtime_error("Invalid PTLAS size");
    auto dst=previous ? previous : d.buffer(sizes.ResultDataMaxSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    auto tmp=d.buffer(sizes.ScratchDataSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    std::vector<D3D12_RTAS_PARTITIONED_TLAS_OPERATION_WRITE_INSTANCE_ARGS> writes;
    for(UINT j=0;j<(previous ? changed.size() : instances.size());++j) {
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
    auto args=d.upload(writes);
    D3D12_RTAS_PARTITIONED_TLAS_OPERATION op{};
    op.Type=D3D12_RTAS_PARTITIONED_TLAS_OPERATION_TYPE_WRITE_INSTANCE;
    op.ArgCount=UINT(writes.size());
    op.ArgData={args->GetGPUVirtualAddress(),sizeof(writes[0])};
    UINT count=1;
    auto ops=d.upload(&op,sizeof(op)), num=d.upload(&count,sizeof(count));
    D3D12_RTAS_PARTITIONED_TLAS_OPERATION_DATA data{};
    data.SourceAccelerationStructureData=previous ? previous->GetGPUVirtualAddress() : 0;
    data.DestAccelerationStructureData=dst->GetGPUVirtualAddress();
    data.ScratchAccelerationStructureData=tmp->GetGPUVirtualAddress();
    data.IndirectPartitionedTlasOpCount=num->GetGPUVirtualAddress();
    data.IndirectPartitionedTlasOps=ops->GetGPUVirtualAddress();
    D3D12_RTAS_OPERATION_DESC request{};
    request.Inputs=input;
    request.pPartitionedTlasOperationData=&data;
    commands->ExecuteIndirectRTASOperations(1,&request,D3D12_EXECUTE_INDIRECT_RTAS_OPERATIONS_FLAG_NONE);
    d.uavBarrier(dst.Get());
    return dst;
}
