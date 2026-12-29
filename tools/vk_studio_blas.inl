// Included in RayQueryPass. Only the static, unindexed single BLAS is portable
// across process lifetimes. Instance addresses and TLAS are always rebuilt.
rt::pso::Entry studioCache_;
std::vector<unsigned char> studioBlob_;
Buffer studioTransfer_;

void prepareStudioCache(const std::vector<Vertex>& vertices) {
    rt::pso::Options opt{true,std::getenv("RT_STUDIO_CACHE")};
    if(!opt.active() || sampling_.studio.empty() || (meshes_.size()!=1 && !(sampling_.pathOptions&2048u)) ||
       sampling_.spatialLeaf || sampling_.roomCompact || sampling_.packedVertices) return;
    const auto& mesh=meshes_.front();
    if(mesh.range.primitiveCount*3ull!=vertices.size() && !(sampling_.pathOptions&2048u)) return;
    if(sampling_.pathOptions&2048u) studioCache_.word(mesh.range.primitiveCount);
    studioCache_.maxBytes=512u<<20;
    studioCache_.word(mesh.build.flags);
    studioCache_.word(mesh.geometry.flags);
    studioCache_.word(blasBytes_);
    studioCache_.word(sizeof(Vertex));
    // Do not key on padding or unused attributes.
    uint64_t key=0;
    for(const auto& v:vertices) key=rt::pso::hash(v.position,sizeof(v.position),key);
    studioCache_.word(key);
    VkPhysicalDeviceProperties props{};
    vkGetPhysicalDeviceProperties(physical_,&props);
    studioCache_.word(props.deviceID);
    studioCache_.word(props.driverVersion);
    studioCache_.add(props.pipelineCacheUUID,VK_UUID_SIZE);
    studioBlob_=studioCache_.read(opt,"vk-blas-v1");
    if(studioBlob_.size()<56) { studioBlob_.clear(); return; }
    VkAccelerationStructureVersionInfoKHR version{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_VERSION_INFO_KHR};
    version.pVersionData=studioBlob_.data();
    VkAccelerationStructureCompatibilityKHR result{};
    load<PFN_vkGetDeviceAccelerationStructureCompatibilityKHR>("vkGetDeviceAccelerationStructureCompatibilityKHR")(
        device_,&version,&result);
    uint64_t fields[3];
    std::memcpy(fields,studioBlob_.data()+32,sizeof(fields));
    if(result!=VK_ACCELERATION_STRUCTURE_COMPATIBILITY_COMPATIBLE_KHR ||
       fields[0]!=studioBlob_.size() || fields[1]>blasBytes_ || fields[2]) studioBlob_.clear();
}
VkDeviceAddress studioAddress(size_t bytes,unsigned char*& mapped) {
    studioTransfer_=makeBuffer(physical_,device_,bytes+255,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,
        VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT,true,true);
    auto base=bufferAddress(studioTransfer_.buffer);
    auto addr=alignAddress(base,256);
    mapped=static_cast<unsigned char*>(studioTransfer_.mapped)+(addr-base);
    return addr;
}
bool restoreStudio(VkCommandBuffer cmd,VkAccelerationStructureKHR dst) {
    if(studioBlob_.empty()) return false;
    VkCopyMemoryToAccelerationStructureInfoKHR op{VK_STRUCTURE_TYPE_COPY_MEMORY_TO_ACCELERATION_STRUCTURE_INFO_KHR};
    unsigned char* mapped;
    op.src.deviceAddress=studioAddress(studioBlob_.size(),mapped);
    std::memcpy(mapped,studioBlob_.data(),studioBlob_.size());
    op.dst=dst;
    op.mode=VK_COPY_ACCELERATION_STRUCTURE_MODE_DESERIALIZE_KHR;
    load<PFN_vkCmdCopyMemoryToAccelerationStructureKHR>("vkCmdCopyMemoryToAccelerationStructureKHR")(cmd,&op);
    std::cerr<<"studio_blas_cache=hit bytes="<<studioBlob_.size()<<"\n";
    return true;
}
template<class Flush> void saveStudio(VkCommandBuffer cmd,Flush flush) {
    if(studioCache_.path.empty() || !studioBlob_.empty()) return;
    auto src=meshes_.front().handle;
    VkQueryPoolCreateInfo query{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
    query.queryType=VK_QUERY_TYPE_ACCELERATION_STRUCTURE_SERIALIZATION_SIZE_KHR;
    query.queryCount=1;
    vkCheck(vkCreateQueryPool(device_,&query,nullptr,&compactPool_),"serialization query");
    vkCmdResetQueryPool(cmd,compactPool_,0,1);
    load<PFN_vkCmdWriteAccelerationStructuresPropertiesKHR>("vkCmdWriteAccelerationStructuresPropertiesKHR")(
        cmd,1,&src,query.queryType,compactPool_,0);
    flush();
    VkDeviceSize bytes=0;
    vkCheck(vkGetQueryPoolResults(device_,compactPool_,0,1,sizeof(bytes),&bytes,sizeof(bytes),
            VK_QUERY_RESULT_64_BIT|VK_QUERY_RESULT_WAIT_BIT),"serialized BLAS size");
    if(bytes && bytes<=studioCache_.maxBytes) {
        VkCopyAccelerationStructureToMemoryInfoKHR op{VK_STRUCTURE_TYPE_COPY_ACCELERATION_STRUCTURE_TO_MEMORY_INFO_KHR};
        unsigned char* mapped;
        op.src=src;
        op.dst.deviceAddress=studioAddress(bytes,mapped);
        op.mode=VK_COPY_ACCELERATION_STRUCTURE_MODE_SERIALIZE_KHR;
        load<PFN_vkCmdCopyAccelerationStructureToMemoryKHR>("vkCmdCopyAccelerationStructureToMemoryKHR")(cmd,&op);
        VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
        barrier.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT|VK_ACCESS_ACCELERATION_STRUCTURE_WRITE_BIT_KHR;
        barrier.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
        vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&barrier,0,nullptr,0,nullptr);
        flush();
        studioCache_.writeAsync(mapped,size_t(bytes));
    }
    std::cerr<<"studio_blas_cache=miss bytes="<<studioCache_.bytes<<"\n";
}
