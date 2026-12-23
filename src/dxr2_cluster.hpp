// Experimental DXR 2.0 CLAS path. Included after Device in dxr.cpp.
struct ClusterBuildStats {
    UINT count = 0;
    uint64_t clasBytes = 0, blasBytes = 0, scratchBytes = 0;
};

static bool supportsClusters(ID3D12Device* device) {
    ComPtr<ID3D12Device16> d16;
    if (FAILED(device->QueryInterface(IID_PPV_ARGS(&d16)))) return false;
    D3D12_FEATURE_DATA_D3D12_OPTIONS_RAYTRACING2 caps{};
    return SUCCEEDED(d16->CheckFeatureSupport1(D3D12_FEATURE_D3D12_OPTIONS_RAYTRACING2,
        &caps, sizeof(caps), D3D12_PREVIEW_SDK_VERSION)) && caps.ClustersAndPTLASSupported;
}

static ComPtr<ID3D12Resource> buildClustered(Device& d, ID3D12Resource* vertices,
                                            UINT shapes, ClusterBuildStats& stats) {
    if (!shapes || shapes > 0x1000000u) throw std::runtime_error("Invalid clustered geometry count");
    ComPtr<ID3D12DeviceRaytracing2> device;
    ComPtr<ID3D12CommandListRaytracing2> commands;
    check(d.device.As(&device), "Query ID3D12DeviceRaytracing2");
    check(d.list.As(&commands), "Query ID3D12CommandListRaytracing2");

    // Each shape has six vertex records and two triangles. A triangle's
    // second triangle is degenerate, matching the traditional geometry buffer.
    constexpr UINT shapesPerCluster = 42;
    const UINT clusterCount = (shapes + shapesPerCluster - 1) / shapesPerCluster;
    std::vector<UINT> indices(shapesPerCluster * 6), geometry(shapes * 2);
    for (UINT i = 0; i < indices.size(); ++i) indices[i] = i;
    for (UINT i = 0; i < geometry.size(); ++i) geometry[i] = i / 2;
    auto indexBuffer = d.upload(indices), geometryBuffer = d.upload(geometry);
    std::vector<D3D12_RTAS_OPERATION_BUILD_CLAS_FROM_TRIANGLES_ARGS> args(clusterCount);
    for (UINT i = 0; i < clusterCount; ++i) {
        UINT first = i * shapesPerCluster, count = std::min(shapesPerCluster, shapes - first);
        auto& a = args[i];
        a.ClusterID = i;
        a.TriangleCount = UINT16(count * 2);
        a.UniqueVertexIndexCount = UINT16(count * 6);
        a.BaseGeometryIndexAndFlags = D3D12_RTAS_CLUSTERED_GEOMETRY_FLAG_OPAQUE;
        a.VertexBufferStride = 12;
        a.IndexBufferStride = sizeof(UINT);
        a.GeometryIndexAndFlagsArrayStride = sizeof(UINT);
        a.VertexBuffer = vertices->GetGPUVirtualAddress() + uint64_t(first) * 6 * 12;
        a.IndexBuffer = indexBuffer->GetGPUVirtualAddress();
        a.GeometryIndexAndFlagsArray = geometryBuffer->GetGPUVirtualAddress() + uint64_t(first) * 2 * sizeof(UINT);
    }
    auto argBuffer = d.upload(args);
    D3D12_RTAS_CLUSTER_TRIANGLES_INPUTS_DESC desc{};
    desc.ClusterLimits.MaxArgCount = clusterCount;
    desc.ClusterLimits.MaxGeometryIndexValue = shapes - 1;
    desc.ClusterLimits.MaxUniqueGeometryIndexAndFlagsCountPerCluster = std::min(shapesPerCluster, shapes);
    desc.ClusterLimits.MaxTriangleCountPerCluster = std::min(shapesPerCluster, shapes) * 2;
    desc.ClusterLimits.MaxUniqueVertexIndexCountPerCluster = std::min(shapesPerCluster, shapes) * 6;
    desc.ClusterLimits.MaxTotalTriangleCount = shapes * 2;
    desc.ClusterLimits.MaxSumOfUniqueVertexIndexCounts = shapes * 6;
    desc.Flags = D3D12_RTAS_OPERATION_FLAG_FAST_TRACE;
    desc.Mode = D3D12_RTAS_OPERATION_MODE_IMPLICIT_DESTINATIONS;
    desc.VertexFormat = D3D12_VERTEX_FORMAT_FLOAT32_3;
    desc.IndexFormat = D3D12_INDEX_FORMAT_UINT32;
    desc.GeometryIndexAndFlagsIndexFormat = D3D12_INDEX_FORMAT_NONE;
    desc.OpacityMicromapIndexFormat = D3D12_INDEX_FORMAT_NONE;
    D3D12_RTAS_OPERATION_INPUTS input{};
    input.Type = D3D12_RTAS_OPERATION_TYPE_BUILD_CLAS_FROM_TRIANGLES;
    input.pClusterTrianglesDesc = &desc;
    D3D12_RTAS_OPERATION_PREBUILD_INFO sizes{};
    device->GetRTASOperationPrebuildInfo(&input, &sizes);
    if (!sizes.ResultDataMaxSizeInBytes) throw std::runtime_error("Invalid CLAS prebuild size");
    auto clas = d.buffer(sizes.ResultDataMaxSizeInBytes, D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    auto scratch = d.buffer(std::max<uint64_t>(sizes.ScratchDataSizeInBytes, 256), D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    auto addresses = d.buffer(uint64_t(clusterCount) * sizeof(D3D12_GPU_VIRTUAL_ADDRESS), D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    D3D12_RTAS_BATCHED_OPERATION_DATA batch{};
    batch.BatchResultData = clas->GetGPUVirtualAddress();
    batch.BatchScratchData = scratch->GetGPUVirtualAddress();
    batch.ResultAddressArray = {addresses->GetGPUVirtualAddress(), sizeof(D3D12_GPU_VIRTUAL_ADDRESS)};
    batch.IndirectArgumentArray = {argBuffer->GetGPUVirtualAddress(), sizeof(args[0])};
    D3D12_RTAS_OPERATION_DESC op{};
    op.Inputs = input;
    op.pBatchedOperationData = &batch;
    commands->ExecuteIndirectRTASOperations(1, &op, D3D12_EXECUTE_INDIRECT_RTAS_OPERATIONS_FLAG_NONE);
    d.uavBarrier(clas.Get());
    d.uavBarrier(addresses.Get());
    D3D12_RESOURCE_BARRIER read{};
    read.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    read.Transition.pResource = addresses.Get();
    read.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    read.Transition.StateBefore = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    read.Transition.StateAfter = D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
    d.list->ResourceBarrier(1, &read);

    D3D12_RTAS_CLAS_INPUTS_DESC blasDesc{};
    blasDesc.Flags = D3D12_RTAS_OPERATION_FLAG_FAST_TRACE;
    blasDesc.MaxArgCount = 1;
    blasDesc.Mode = D3D12_RTAS_OPERATION_MODE_EXPLICIT_DESTINATIONS;
    blasDesc.MaxTotalClasCount = clusterCount;
    blasDesc.MaxClasCountPerArg = clusterCount;
    D3D12_RTAS_OPERATION_INPUTS blasInput{};
    blasInput.Type = D3D12_RTAS_OPERATION_TYPE_BUILD_BLAS_FROM_CLAS;
    blasInput.pClasDesc = &blasDesc;
    D3D12_RTAS_OPERATION_PREBUILD_INFO blasSizes{};
    device->GetRTASOperationPrebuildInfo(&blasInput, &blasSizes);
    if (!blasSizes.ResultDataMaxSizeInBytes) throw std::runtime_error("Invalid cluster BLAS prebuild size");
    auto blas = d.buffer(blasSizes.ResultDataMaxSizeInBytes, D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    auto blasScratch = d.buffer(std::max<uint64_t>(blasSizes.ScratchDataSizeInBytes, 256), D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    D3D12_GPU_VIRTUAL_ADDRESS dest = blas->GetGPUVirtualAddress();
    auto destBuffer = d.upload(&dest, sizeof(dest));
    D3D12_RTAS_OPERATION_BUILD_BLAS_FROM_CLAS_ARGS blasArgs{};
    blasArgs.ClasAddressCount = clusterCount;
    blasArgs.ClasAddressStride = sizeof(D3D12_GPU_VIRTUAL_ADDRESS);
    blasArgs.ClasAddressArray = addresses->GetGPUVirtualAddress();
    auto blasArgBuffer = d.upload(&blasArgs, sizeof(blasArgs));
    D3D12_RTAS_BATCHED_OPERATION_DATA blasBatch{};
    blasBatch.BatchScratchData = blasScratch->GetGPUVirtualAddress();
    blasBatch.ResultAddressArray = {destBuffer->GetGPUVirtualAddress(), sizeof(dest)};
    blasBatch.IndirectArgumentArray = {blasArgBuffer->GetGPUVirtualAddress(), sizeof(blasArgs)};
    D3D12_RTAS_OPERATION_DESC blasOp{};
    blasOp.Inputs = blasInput;
    blasOp.pBatchedOperationData = &blasBatch;
    commands->ExecuteIndirectRTASOperations(1, &blasOp, D3D12_EXECUTE_INDIRECT_RTAS_OPERATIONS_FLAG_NONE);
    d.uavBarrier(blas.Get());
    stats.count = clusterCount;
    stats.clasBytes = sizes.ResultDataMaxSizeInBytes;
    stats.blasBytes = blasSizes.ResultDataMaxSizeInBytes;
    stats.scratchBytes = std::max<uint64_t>(sizes.ScratchDataSizeInBytes, 256) +
                         std::max<uint64_t>(blasSizes.ScratchDataSizeInBytes, 256);
    return blas;
}
