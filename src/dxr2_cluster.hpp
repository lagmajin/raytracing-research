static std::string packetVariant;
static bool glassFit=false;
static unsigned crossTile=0, blockerPolicy=0;
static bool materialOrder=false;
static bool clasOrder=false,clasStf=false;
static bool clasTriangles=false;
// Experimental DXR 2.0 CLAS path. Included after Device in dxr.cpp.
static bool useClusterTemplates=false, gpuClusterArgs=false;
static bool objectPositions=false,compressedVertices=false,relocateClas=false;
static UINT64 packedBytes=0,relocationBytes=0;
// A single power-of-two grid prevents cracks between adjacent clusters.
static int positionExponent(const std::vector<float>& positions) {
    double peak=0;
    for(float x:positions) {
        if(!std::isfinite(x)) throw std::runtime_error("nonfinite position");
        peak=std::max(peak,std::abs(double(x)));
    }
    int e=peak ? std::max(-126,int(std::ceil(std::log2(peak/32767.)))) : 0;
    if(e>105) throw std::runtime_error("COMPRESSED1 overflow");
    return e;
}
static ComPtr<ID3D12Resource> packPositions(Device& d,const std::vector<float>& positions) {
    int e=positionExponent(positions);
    std::vector<UINT16> packed;
    packed.reserve(positions.size()+6*((positions.size()+755)/756));
    for(size_t i=0;i<positions.size();i+=42*18) {
        packed.insert(packed.end(),{UINT16(e+127),0xff80,255,0xff80,15,0xff80});
        for(size_t j=i;j<std::min(i+42*18,positions.size());++j)
            packed.push_back(UINT16(32768+std::lround(std::ldexp(double(positions[j]),-e))));
    }
    packedBytes=packed.size()*2;
    return d.upload(packed);
}
#include "dxr2_mixed.hpp"
#include "dxr2_device_clas.hpp"
struct ClusterBuildStats {
    MixedInput mixed;
    ComPtr<ID3D12RootSignature> templateRoot;
    ComPtr<ID3D12PipelineState> templatePSO;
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
    const UINT records=deviceClas ? 0u : gpuClusterArgs ? 1u : useClusterTemplates ? (1u+UINT(clusterCount>1 && shapes%shapesPerCluster!=0)) : clusterCount;
    std::vector<UINT> indices(shapesPerCluster * 6), geometry((useClusterTemplates ? std::min(shapes,shapesPerCluster) : shapes) * 2);
    for (UINT i = 0; i < indices.size(); ++i) indices[i] = i;
    for (UINT i = 0; i < geometry.size(); ++i) geometry[i] = i / 2;
    auto indexBuffer = d.upload(indices), geometryBuffer = d.upload(geometry);
    std::vector<D3D12_RTAS_OPERATION_BUILD_CLAS_FROM_TRIANGLES_ARGS> args(records);
    for (UINT i = 0; i < records; ++i) {
        UINT first = i * shapesPerCluster, count = std::min(shapesPerCluster, shapes - first);
        if(useClusterTemplates) {
            if(i>0) count=shapes%shapesPerCluster;
            first=0;
        }
        auto& a = args[i];
        a.ClusterID = useClusterTemplates ? 0 : i;
        a.TriangleCount = UINT16(count * 2);
        a.UniqueVertexIndexCount = UINT16(count * 6);
        a.BaseGeometryIndexAndFlags = D3D12_RTAS_CLUSTERED_GEOMETRY_FLAG_OPAQUE;
        a.VertexBufferStride = 12;
        a.IndexBufferStride = sizeof(UINT);
        a.GeometryIndexAndFlagsArrayStride = sizeof(UINT);
        a.VertexBuffer = vertices->GetGPUVirtualAddress() + uint64_t(first) * 6 * 12;
        if(compressedVertices) {
            a.VertexBufferStride=0;
            a.VertexBuffer=vertices->GetGPUVirtualAddress()+UINT64(i)*(12+42*18*2);
        }
        if(mixedClas) {
            a.VertexBuffer=vertices->GetGPUVirtualAddress()+stats.mixed.offsets.at(i);
            if(stats.mixed.quantized[i]) a.VertexBufferStride=0;
        }
        a.IndexBuffer = indexBuffer->GetGPUVirtualAddress();
        a.GeometryIndexAndFlagsArray = geometryBuffer->GetGPUVirtualAddress() + uint64_t(first) * 2 * sizeof(UINT);
    }
    ComPtr<ID3D12Resource> argBuffer;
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
    if(compressedVertices) {
        desc.VertexFormat=D3D12_VERTEX_FORMAT_COMPRESSED1;
        desc.MaxCompressedClusterPositionsSize=12+42*18*2;
    }
    if(objectPositions) desc.Flags|=D3D12_RTAS_OPERATION_FLAG_ALLOW_DATA_ACCESS;
    desc.IndexFormat = D3D12_INDEX_FORMAT_UINT32;
    desc.GeometryIndexAndFlagsIndexFormat = D3D12_INDEX_FORMAT_NONE;
    desc.OpacityMicromapIndexFormat = D3D12_INDEX_FORMAT_NONE;
    D3D12_RTAS_OPERATION_INPUTS input{};
    input.Type = D3D12_RTAS_OPERATION_TYPE_BUILD_CLAS_FROM_TRIANGLES;
    input.pClusterTrianglesDesc = &desc;
    D3D12_RTAS_INSTANTIATE_CLUSTER_TEMPLATE_INPUTS_DESC inst{};
    if(useClusterTemplates || gpuClusterArgs) {
        using Direct=D3D12_RTAS_OPERATION_BUILD_CLAS_FROM_TRIANGLES_ARGS;
        static_assert(sizeof(Direct)==80 && offsetof(Direct,TriangleCount)==8 &&
                      offsetof(Direct,VertexBuffer)==32 && offsetof(Direct,GeometryIndexAndFlagsArray)==48);
        using Arg=D3D12_RTAS_OPERATION_INSTANTIATE_CLUSTER_TEMPLATES_ARGS;
        static_assert(sizeof(Arg)==32 && offsetof(Arg,VertexBuffer)==16);
        auto uav=[&](UINT64 bytes) {
            return d.buffer(std::max<UINT64>(bytes,256),D3D12_HEAP_TYPE_DEFAULT,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        };
        auto readable=[&](ID3D12Resource* r) {
            D3D12_RESOURCE_BARRIER b{};
            b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            b.Transition={r,D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                          D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE};
            d.list->ResourceBarrier(1,&b);
        };
        ComPtr<ID3D12Resource> table;
        if(gpuClusterArgs) {
            table=d.upload(args);
        } else {
            std::vector<D3D12_RTAS_OPERATION_BUILD_CLUSTER_TEMPLATES_FROM_TRIANGLES_ARGS> data(records);
            for(UINT i=0;i<records;i++) data[i].TrianglesArgs=args[i];
            auto recordsBuffer=d.upload(data);
            D3D12_RTAS_CLUSTER_TEMPLATE_TRIANGLES_INPUTS_DESC td{};
            td.ClusterLimits=desc.ClusterLimits;
            td.ClusterLimits.MaxArgCount=records;
            td.ClusterLimits.MaxTotalTriangleCount=0;
            td.ClusterLimits.MaxSumOfUniqueVertexIndexCounts=0;
            for(auto& a:args) {
                td.ClusterLimits.MaxTotalTriangleCount+=a.TriangleCount;
                td.ClusterLimits.MaxSumOfUniqueVertexIndexCounts+=a.UniqueVertexIndexCount;
            }
            td.Flags=desc.Flags;
            td.Mode=desc.Mode;
            td.VertexHintFormat=td.VertexInstantiationFormat=desc.VertexFormat;
            td.IndexFormat=desc.IndexFormat;
            td.GeometryIndexAndFlagsIndexFormat=td.OpacityMicromapIndexFormat=D3D12_INDEX_FORMAT_NONE;
            D3D12_RTAS_OPERATION_DESC make{};
            make.Inputs.Type=D3D12_RTAS_OPERATION_TYPE_BUILD_CLUSTER_TEMPLATES_FROM_TRIANGLES;
            make.Inputs.pClusterTemplateTrianglesDesc=&td;
            D3D12_RTAS_OPERATION_PREBUILD_INFO size{};
            device->GetRTASOperationPrebuildInfo(&make.Inputs,&size);
            if(!size.ResultDataMaxSizeInBytes) throw std::runtime_error("Invalid cluster template sizes");
            auto storage=d.buffer(size.ResultDataMaxSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,
                D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
            auto work=uav(size.ScratchDataSizeInBytes);
            table=uav(8*records);
            D3D12_RTAS_BATCHED_OPERATION_DATA build{};
            build.BatchResultData=storage->GetGPUVirtualAddress();
            build.BatchScratchData=work->GetGPUVirtualAddress();
            build.ResultAddressArray={table->GetGPUVirtualAddress(),8};
            build.IndirectArgumentArray={recordsBuffer->GetGPUVirtualAddress(),sizeof(data[0])};
            make.pBatchedOperationData=&build;
            commands->ExecuteIndirectRTASOperations(1,&make,D3D12_EXECUTE_INDIRECT_RTAS_OPERATIONS_FLAG_NONE);
            d.uavBarrier(storage.Get());
            readable(table.Get());
            inst.ClusterLimits=desc.ClusterLimits;
            inst.Mode=desc.Mode;
            inst.Flags=desc.Flags;
            inst.VertexSourceFormat=desc.VertexFormat;
            input.Type=D3D12_RTAS_OPERATION_TYPE_INSTANTIATE_CLUSTER_TEMPLATES;
            input.pInstantiateClusterTemplateDesc=&inst;
            std::cerr<<"cluster_templates="<<records<<" template_bytes="<<size.ResultDataMaxSizeInBytes
                     <<" gpu_args="<<clusterCount<<" template_scratch="<<size.ScratchDataSizeInBytes<<"\n";
        }
        auto code=loadComputeBinary(std::string(RT_CLUSTER_SHADER_PATH)+".instances");
        check(d.device->CreateRootSignature(0,code.data(),code.size(),IID_PPV_ARGS(&stats.templateRoot)),"cluster root");
        D3D12_COMPUTE_PIPELINE_STATE_DESC ps{};
        ps.pRootSignature=stats.templateRoot.Get();
        ps.CS={code.data(),code.size()};
        check(d.device->CreateComputePipelineState(&ps,IID_PPV_ARGS(&stats.templatePSO)),"cluster arguments PSO");
        argBuffer=uav(UINT64(clusterCount)*(gpuClusterArgs ? sizeof(Direct) : sizeof(Arg)));
        UINT64 va=vertices->GetGPUVirtualAddress();
        UINT constants[]={UINT(va),UINT(va>>32),shapes,shapesPerCluster,UINT(gpuClusterArgs)};
        d.list->SetComputeRootSignature(stats.templateRoot.Get());
        d.list->SetPipelineState(stats.templatePSO.Get());
        d.list->SetComputeRoot32BitConstants(0,5,constants,0);
        d.list->SetComputeRootShaderResourceView(1,table->GetGPUVirtualAddress());
        d.list->SetComputeRootUnorderedAccessView(2,argBuffer->GetGPUVirtualAddress());
        d.list->Dispatch((clusterCount+63)/64,1,1);
        readable(argBuffer.Get());
    } else if(!deviceClas) {
        if(mixedClas) std::stable_partition(args.begin(),args.end(),[](const auto& a){return a.VertexBufferStride!=0;});
        if(gpuQuant && stats.mixed.compactCount) {
            auto& gpu=stats.mixed.gpu;
            auto split=clusterCount-stats.mixed.compactCount;
            gpu.tmp=d.buffer(1524ull*std::min(1024u,stats.mixed.compactCount),D3D12_HEAP_TYPE_DEFAULT,
                D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
            std::vector<UINT> order(clusterCount);
            for(UINT i=split;i<clusterCount;++i) {
                order[i]=args[i].ClusterID;
                args[i].VertexBuffer=gpu.tmp->GetGPUVirtualAddress()+UINT64((i-split)%1024)*1524;
            }
            gpu.ids=d.upload(order);
        }
        argBuffer=d.upload(args);
    }
    struct Chunk { UINT first; UINT64 offset; D3D12_RTAS_CLUSTER_TRIANGLES_INPUTS_DESC desc; };
    std::vector<Chunk> chunks;
    D3D12_RTAS_OPERATION_PREBUILD_INFO sizes{};
    DeviceClas plan;
    if(deviceClas) plan.plan(device.Get(),desc,clusterCount,sizes);
    else if(mixedClas) {
        const UINT split=clusterCount-stats.mixed.compactCount;
        for(UINT first=0;first<clusterCount;) {
            bool packed=first>=split;
            UINT n=packed ? std::min(1024u,clusterCount-first) : split-first;
            auto part=desc;
            part.ClusterLimits.MaxArgCount=n;
            part.ClusterLimits.MaxTotalTriangleCount=0;
            part.ClusterLimits.MaxSumOfUniqueVertexIndexCounts=0;
            for(UINT j=first;j<first+n;++j) {
                part.ClusterLimits.MaxTotalTriangleCount+=args[j].TriangleCount;
                part.ClusterLimits.MaxSumOfUniqueVertexIndexCounts+=args[j].UniqueVertexIndexCount;
            }
            if(packed) {
                part.VertexFormat=D3D12_VERTEX_FORMAT_COMPRESSED1;
                part.MaxCompressedClusterPositionsSize=12+42*18*2;
            }
            D3D12_RTAS_OPERATION_PREBUILD_INFO cap{};
            input.pClusterTrianglesDesc=&part;
            device->GetRTASOperationPrebuildInfo(&input,&cap);
            if(!cap.ResultDataMaxSizeInBytes) throw std::runtime_error("invalid mixed CLAS size");
            chunks.push_back({first,sizes.ResultDataMaxSizeInBytes,part});
            sizes.ResultDataMaxSizeInBytes+=(cap.ResultDataMaxSizeInBytes+255)&~UINT64(255);
            sizes.ScratchDataSizeInBytes=std::max(sizes.ScratchDataSizeInBytes,cap.ScratchDataSizeInBytes);
            first+=n;
        }
        input.pClusterTrianglesDesc=&desc;
    } else device->GetRTASOperationPrebuildInfo(&input, &sizes);
    if (!sizes.ResultDataMaxSizeInBytes) throw std::runtime_error("Invalid CLAS prebuild size");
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
    // CLAS and Cluster BLAS builds are ordered. Share the larger scratch allocation.
    if(mixedClas) sizes.ScratchDataSizeInBytes=std::max(sizes.ScratchDataSizeInBytes,blasSizes.ScratchDataSizeInBytes);
    auto clas = d.buffer(sizes.ResultDataMaxSizeInBytes, D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    auto scratch = d.buffer(std::max<uint64_t>(sizes.ScratchDataSizeInBytes, 256), D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    auto addresses = d.buffer(uint64_t(clusterCount) * sizeof(D3D12_GPU_VIRTUAL_ADDRESS), D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    if(deviceClas) {
        plan.record(d,commands.Get(),stats.mixed,shapes,vertices,indexBuffer.Get(),geometryBuffer.Get(),clas.Get(),scratch.Get(),addresses.Get());
    } else {
        D3D12_RTAS_BATCHED_OPERATION_DATA batch{};
        batch.BatchResultData = clas->GetGPUVirtualAddress();
        batch.BatchScratchData = scratch->GetGPUVirtualAddress();
        batch.ResultAddressArray = {addresses->GetGPUVirtualAddress(), sizeof(D3D12_GPU_VIRTUAL_ADDRESS)};
        batch.IndirectArgumentArray = {argBuffer->GetGPUVirtualAddress(), useClusterTemplates ? sizeof(D3D12_RTAS_OPERATION_INSTANTIATE_CLUSTER_TEMPLATES_ARGS) : sizeof(args[0])};
        D3D12_RTAS_OPERATION_DESC op{};
        op.Inputs = input;
        op.pBatchedOperationData = &batch;
        for(auto& chunk:chunks) {
            if(chunk.first) d.uavBarrier(scratch.Get());
            if(gpuQuant && chunk.desc.VertexFormat==D3D12_VERTEX_FORMAT_COMPRESSED1) {
                auto& gpu=stats.mixed.gpu;
                if(chunk.first>clusterCount-stats.mixed.compactCount)
                    gpu.transition(d.list.Get(),gpu.tmp.Get(),D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                gpu.dispatch(d.list.Get(),gpu.tmp.Get(),chunk.first,chunk.desc.ClusterLimits.MaxArgCount,true);
                gpu.transition(d.list.Get(),gpu.tmp.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
            }
            op.Inputs.pClusterTrianglesDesc=&chunk.desc;
            batch.BatchResultData=clas->GetGPUVirtualAddress()+chunk.offset;
            batch.ResultAddressArray.StartAddress=addresses->GetGPUVirtualAddress()+UINT64(chunk.first)*8;
            batch.IndirectArgumentArray.StartAddress=argBuffer->GetGPUVirtualAddress()+UINT64(chunk.first)*sizeof(args[0]);
            commands->ExecuteIndirectRTASOperations(1,&op,D3D12_EXECUTE_INDIRECT_RTAS_OPERATIONS_FLAG_NONE);
        }
        if(chunks.empty()) commands->ExecuteIndirectRTASOperations(1, &op, D3D12_EXECUTE_INDIRECT_RTAS_OPERATIONS_FLAG_NONE);
    }
    d.uavBarrier(clas.Get());
    d.uavBarrier(addresses.Get());
    D3D12_RESOURCE_BARRIER read{};
    read.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    read.Transition.pResource = addresses.Get();
    read.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    read.Transition.StateBefore = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    read.Transition.StateAfter = D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
    d.list->ResourceBarrier(1, &read);

    if(relocateClas) {
        // Each source address is also a MOVE_CLUSTER_OBJECTS_ARGS record.
        D3D12_RTAS_CLUSTER_MOVES_DESC moves{};
        moves.Flags=D3D12_RTAS_CLUSTER_MOVE_OPERATION_FLAG_NO_OVERLAP;
        moves.MaxArgCount=clusterCount;
        moves.Mode=D3D12_RTAS_OPERATION_MODE_IMPLICIT_DESTINATIONS;
        moves.Type=D3D12_RTAS_MOVE_OPERATION_TYPE_CLUSTER_LEVEL_ACCELERATION_STRUCTURE;
        moves.MaxBytesMoved=sizes.ResultDataMaxSizeInBytes;
        D3D12_RTAS_OPERATION_DESC move{};
        move.Inputs.Type=D3D12_RTAS_OPERATION_TYPE_MOVE_CLUSTER_OBJECTS;
        move.Inputs.pClusterMovesDesc=&moves;
        D3D12_RTAS_OPERATION_PREBUILD_INFO capacity{};
        device->GetRTASOperationPrebuildInfo(&move.Inputs,&capacity);
        // MOVE reports zero result size. The original implicit allocation bounds the packed sum.
        relocationBytes=moves.MaxBytesMoved;
        if(!relocationBytes) throw std::runtime_error("CLAS move unavailable");
        auto moved=d.buffer(relocationBytes,D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto workspace=d.buffer(std::max<UINT64>(256,capacity.ScratchDataSizeInBytes),D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto remap=d.buffer(UINT64(clusterCount)*8,D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        D3D12_RTAS_BATCHED_OPERATION_DATA transfer{};
        transfer.BatchResultData=moved->GetGPUVirtualAddress();
        transfer.BatchScratchData=workspace->GetGPUVirtualAddress();
        transfer.IndirectArgumentArray={addresses->GetGPUVirtualAddress(),8};
        transfer.ResultAddressArray={remap->GetGPUVirtualAddress(),8};
        move.pBatchedOperationData=&transfer;
        commands->ExecuteIndirectRTASOperations(1,&move,D3D12_EXECUTE_INDIRECT_RTAS_OPERATIONS_FLAG_NONE);
        d.uavBarrier(moved.Get());
        read.Transition.pResource=remap.Get();
        d.list->ResourceBarrier(1,&read);
        addresses=remap;
    }
    auto blas = d.buffer(blasSizes.ResultDataMaxSizeInBytes, D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    if(mixedClas) d.uavBarrier(scratch.Get());
    auto blasScratch = mixedClas ? scratch : d.buffer(std::max<uint64_t>(blasSizes.ScratchDataSizeInBytes, 256), D3D12_HEAP_TYPE_DEFAULT,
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
                         (mixedClas ? 0 : std::max<uint64_t>(blasSizes.ScratchDataSizeInBytes, 256));
    return blas;
}
