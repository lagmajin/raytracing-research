// Only a static triangle BLAS is persisted. TLAS contains live addresses.
template<class Faces> static ComPtr<ID3D12Resource> studioBlas(Device& d,
        const D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS& in,
        const void* vertices,size_t bytes,const Faces& faces) {
    rt::pso::Options options{true,std::getenv("RT_STUDIO_CACHE")};
    if(!options.active()) return d.buildAS(in);
    rt::pso::Entry cache;
    cache.maxBytes=512u<<20;
    cache.add(vertices,bytes);
    cache.add(faces.indices16.data(),faces.indices16.size()*sizeof(uint16_t));
    cache.add(faces.indices32.data(),faces.indices32.size()*sizeof(uint32_t));
    cache.word(in.pGeometryDescs->Triangles.IndexFormat);
    cache.word(in.Flags);
    cache.word(in.pGeometryDescs->Flags);
    auto luid=d.device->GetAdapterLuid();
    cache.add(&luid,sizeof(luid));
    D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO info{};
    d.device->GetRaytracingAccelerationStructurePrebuildInfo(&in,&info);
    cache.word(info.ResultDataMaxSizeInBytes);
    auto blob=cache.read(options,"dxr-blas-v1");
    D3D12_SERIALIZED_RAYTRACING_ACCELERATION_STRUCTURE_HEADER header{};
    if(blob.size()>=sizeof(header)) {
        std::memcpy(&header,blob.data(),sizeof(header));
        if(header.SerializedSizeInBytesIncludingHeader==blob.size() &&
           header.DeserializedSizeInBytes && header.DeserializedSizeInBytes<=info.ResultDataMaxSizeInBytes &&
           !header.NumBottomLevelAccelerationStructurePointersAfterHeader &&
           d.device->CheckDriverMatchingIdentifier(D3D12_SERIALIZED_DATA_RAYTRACING_ACCELERATION_STRUCTURE,
                &header.DriverMatchingIdentifier)==D3D12_DRIVER_MATCHING_IDENTIFIER_COMPATIBLE_WITH_DEVICE) {
            auto dst=d.buffer(info.ResultDataMaxSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,
                D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
            auto src=d.upload(blob);
            d.list->CopyRaytracingAccelerationStructure(dst->GetGPUVirtualAddress(),src->GetGPUVirtualAddress(),
                D3D12_RAYTRACING_ACCELERATION_STRUCTURE_COPY_MODE_DESERIALIZE);
            d.uavBarrier(dst.Get());
            std::cerr<<"studio_blas_cache=hit bytes="<<blob.size()<<"\n";
            return dst;
        }
    }
    auto as=d.buildAS(in);
    auto readback=[&](ID3D12Resource* src,UINT64 n) {
        auto rb=d.buffer(n,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        D3D12_RESOURCE_BARRIER barrier{};
        barrier.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        barrier.Transition.pResource=src;
        barrier.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
        barrier.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE;
        d.list->ResourceBarrier(1,&barrier);
        d.list->CopyBufferRegion(rb.Get(),0,src,0,n);
        d.submit();
        check(d.allocator->Reset(),"studio reset allocator");
        check(d.list->Reset(d.allocator.Get(),nullptr),"studio reset list");
        return rb;
    };
    using Size=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_POSTBUILD_INFO_SERIALIZATION_DESC;
    auto target=[&](UINT64 n){return d.buffer(n,D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);};
    auto sizeBuffer=target(sizeof(Size));
    D3D12_RAYTRACING_ACCELERATION_STRUCTURE_POSTBUILD_INFO_DESC query{};
    query.InfoType=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_POSTBUILD_INFO_SERIALIZATION;
    query.DestBuffer=sizeBuffer->GetGPUVirtualAddress();
    auto addr=as->GetGPUVirtualAddress();
    d.list->EmitRaytracingAccelerationStructurePostbuildInfo(&query,1,&addr);
    auto sizes=readback(sizeBuffer.Get(),sizeof(Size));
    void* ptr=nullptr;
    check(sizes->Map(0,nullptr,&ptr),"studio serialization size");
    auto n=static_cast<Size*>(ptr)->SerializedSizeInBytes;
    sizes->Unmap(0,nullptr);
    if(n && n<=cache.maxBytes) {
        auto serialized=target(n);
        d.list->CopyRaytracingAccelerationStructure(serialized->GetGPUVirtualAddress(),addr,
            D3D12_RAYTRACING_ACCELERATION_STRUCTURE_COPY_MODE_SERIALIZE);
        auto rb=readback(serialized.Get(),n);
        check(rb->Map(0,nullptr,&ptr),"studio serialization");
        cache.writeAsync(ptr,n);
        rb->Unmap(0,nullptr);
    }
    std::cerr<<"studio_blas_cache=miss bytes="<<cache.bytes<<"\n";
    return as;
}
