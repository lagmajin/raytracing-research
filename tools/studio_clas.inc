// Included inside the ray-query pass. Restricted to one contiguous triangle
// mesh plus the unmodified procedural hair BLAS. No vertex quantization.
#ifdef VK_NV_cluster_acceleration_structure
struct StudioClusters {
    using Triangle = VkClusterAccelerationStructureBuildTriangleClusterInfoNV;
    using Bottom = VkClusterAccelerationStructureBuildClustersBottomLevelInfoNV;
    VkClusterAccelerationStructureTriangleClusterInputNV triangles{
        VK_STRUCTURE_TYPE_CLUSTER_ACCELERATION_STRUCTURE_TRIANGLE_CLUSTER_INPUT_NV};
    VkClusterAccelerationStructureClustersBottomLevelInputNV bottom{
        VK_STRUCTURE_TYPE_CLUSTER_ACCELERATION_STRUCTURE_CLUSTERS_BOTTOM_LEVEL_INPUT_NV};
    VkClusterAccelerationStructureCommandsInfoNV batches[2]{};
    Buffer indices, records, addresses, bottomInfo, bottomAddress, storage[2];
    VkDeviceAddress blas=0;
    VkDeviceSize extra=0;
    PFN_vkCmdBuildClusterAccelerationStructureIndirectNV build=nullptr;
} clusters_;

bool prepareClusters(VkDeviceAddress vertices, uint32_t count, VkDeviceSize& scratchSize) {
    constexpr uint32_t block=64;
    if(!count || count>UINT32_MAX/3 || sampling_.vertexStride()>UINT16_MAX) return false;
    const uint32_t groups=(count+block-1)/block;
    VkPhysicalDeviceClusterAccelerationStructurePropertiesNV caps{
        VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_CLUSTER_ACCELERATION_STRUCTURE_PROPERTIES_NV};
    VkPhysicalDeviceProperties2 props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2,&caps};
    vkGetPhysicalDeviceProperties2(physical_,&props);
    if(caps.maxVerticesPerCluster<3*block || caps.maxTrianglesPerCluster<block ||
       groups-1>caps.maxClusterGeometryIndex || groups>0x1000000) return false;
    auto& c=clusters_;
    c.build=load<PFN_vkCmdBuildClusterAccelerationStructureIndirectNV>("vkCmdBuildClusterAccelerationStructureIndirectNV");
    auto sizes=load<PFN_vkGetClusterAccelerationStructureBuildSizesNV>("vkGetClusterAccelerationStructureBuildSizesNV");
    auto& t=c.triangles;
    t.vertexFormat=VK_FORMAT_R32G32B32_SFLOAT;
    t.maxGeometryIndexValue=groups-1;
    t.maxClusterUniqueGeometryCount=1;
    t.maxClusterTriangleCount=std::min(count,block);
    t.maxClusterVertexCount=t.maxClusterTriangleCount*3;
    t.maxTotalTriangleCount=count;
    t.maxTotalVertexCount=count*3;
    c.bottom.maxTotalClusterCount=c.bottom.maxClusterCountPerAccelerationStructure=groups;
    auto input=[&](Buffer& buf,VkDeviceSize bytes,VkBufferUsageFlags extra=0) {
        buf=makeBuffer(physical_,device_,bytes,VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR |
            VK_BUFFER_USAGE_STORAGE_BUFFER_BIT|extra,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,true,true);
        c.extra+=bytes;
        return bufferAddress(buf.buffer);
    };
    const auto index=input(c.indices,block*3);
    for(unsigned j=0;j<block*3;++j) static_cast<uint8_t*>(c.indices.mapped)[j]=uint8_t(j);
    using Tri=StudioClusters::Triangle;
    using Bottom=StudioClusters::Bottom;
    const auto records=input(c.records,groups*sizeof(Tri));
    for(uint32_t j=0;j<groups;++j) {
        Tri r{};
        r.clusterID=j;
        r.baseGeometryIndexAndGeometryFlags.geometryIndex=j;
        r.triangleCount=std::min(block,count-j*block);
        r.vertexCount=r.triangleCount*3;
        r.indexType=r.opacityMicromapIndexType=VK_CLUSTER_ACCELERATION_STRUCTURE_INDEX_FORMAT_8BIT_NV;
        r.indexBuffer=index;
        r.vertexBuffer=vertices+VkDeviceSize(j)*block*3*sampling_.vertexStride();
        r.vertexBufferStride=uint16_t(sampling_.vertexStride());
        std::memcpy(static_cast<char*>(c.records.mapped)+j*sizeof(Tri),&r,sizeof(r));
    }
    c.addresses=makeBuffer(physical_,device_,8ull*groups,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT |
        VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_STORAGE_BIT_KHR |
        VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,false,true);
    c.extra+=8ull*groups;
    const auto refs=bufferAddress(c.addresses.buffer);
    const auto bottom=input(c.bottomInfo,sizeof(Bottom));
    Bottom b{groups,8,refs};
    std::memcpy(c.bottomInfo.mapped,&b,sizeof(b));
    scratchAlignment_=std::max<VkDeviceSize>(scratchAlignment_,caps.clusterScratchByteAlignment);
    for(unsigned i=0;i<2;++i) {
        auto& batch=c.batches[i];
        batch.sType=VK_STRUCTURE_TYPE_CLUSTER_ACCELERATION_STRUCTURE_COMMANDS_INFO_NV;
        auto& in=batch.input;
        in.sType=VK_STRUCTURE_TYPE_CLUSTER_ACCELERATION_STRUCTURE_INPUT_INFO_NV;
        in.maxAccelerationStructureCount=i?1:groups;
        in.flags=VK_BUILD_ACCELERATION_STRUCTURE_PREFER_FAST_TRACE_BIT_KHR;
        in.opType=i?VK_CLUSTER_ACCELERATION_STRUCTURE_OP_TYPE_BUILD_CLUSTERS_BOTTOM_LEVEL_NV:
                    VK_CLUSTER_ACCELERATION_STRUCTURE_OP_TYPE_BUILD_TRIANGLE_CLUSTER_NV;
        in.opMode=i?VK_CLUSTER_ACCELERATION_STRUCTURE_OP_MODE_EXPLICIT_DESTINATIONS_NV:
                    VK_CLUSTER_ACCELERATION_STRUCTURE_OP_MODE_IMPLICIT_DESTINATIONS_NV;
        if(i) in.opInput.pClustersBottomLevel=&c.bottom;
        else in.opInput.pTriangleClusters=&t;
        VkAccelerationStructureBuildSizesInfoKHR size{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_SIZES_INFO_KHR};
        sizes(device_,&in,&size);
        if(!size.accelerationStructureSize) throw std::runtime_error("Invalid cluster size");
        scratchSize=std::max(scratchSize,size.buildScratchSize);
        auto align=i?caps.clusterBottomLevelByteAlignment:caps.clusterByteAlignment;
        c.storage[i]=makeBuffer(physical_,device_,size.accelerationStructureSize+align,
            VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_STORAGE_BIT_KHR,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT,false,true);
        asStorageBytes_+=size.accelerationStructureSize;
        auto dst=alignAddress(bufferAddress(c.storage[i].buffer),align);
        if(i) {
            c.blas=dst;
            batch.dstAddressesArray={input(c.bottomAddress,8,VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_STORAGE_BIT_KHR),8,8};
            std::memcpy(c.bottomAddress.mapped,&dst,8);
            batch.srcInfosArray={bottom,sizeof(Bottom),sizeof(Bottom)};
        } else {
            batch.dstImplicitData=dst;
            batch.dstAddressesArray={refs,8,8ull*groups};
            batch.srcInfosArray={records,sizeof(Tri),groups*sizeof(Tri)};
        }
    }
    return true;
}
void recordClusters(VkCommandBuffer cmd,VkDeviceAddress scratch) {
    auto& c=clusters_;
    for(auto& b:c.batches) b.scratchData=scratch;
    c.build(cmd,&c.batches[0]);
    VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
    barrier.srcAccessMask=VK_ACCESS_MEMORY_WRITE_BIT;
    barrier.dstAccessMask=VK_ACCESS_MEMORY_READ_BIT|VK_ACCESS_MEMORY_WRITE_BIT;
    vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_ACCELERATION_STRUCTURE_BUILD_BIT_KHR,
        VK_PIPELINE_STAGE_ACCELERATION_STRUCTURE_BUILD_BIT_KHR,0,1,&barrier,0,nullptr,0,nullptr);
    c.build(cmd,&c.batches[1]);
}
#endif
