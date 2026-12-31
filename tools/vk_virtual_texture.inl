// Static scene feedback is a placement hint only. Never deserialize offsets or texels.
Buffer vtHost_,vtRead_;
std::string vtPath_;
std::vector<unsigned char> vtUsed_;
VkDeviceSize vtTableBytes_=0,vtBits_=0;

void setupPages(const char* path,VkDeviceSize& bytes,VkDeviceSize limit,const void* source) {
    constexpr size_t page=1024;
    const size_t count=(bytes+page-1)/page;
    vtUsed_.resize(count);
    std::ifstream in(path,std::ios::binary|std::ios::ate);
    if(in && in.tellg()==std::streamoff(count)) {
        in.seekg(0);
        in.read(reinterpret_cast<char*>(vtUsed_.data()),count);
        if(!in) std::fill(vtUsed_.begin(),vtUsed_.end(),0);
    }
    vtTableBytes_=((count+3)/4)*16;
    vtBits_=((count+127)/128)*16;
    const auto resident=std::count(vtUsed_.begin(),vtUsed_.end(),1);
    const VkDeviceSize total=vtTableBytes_+vtBits_+resident*page;
    if(count<=1 || total>=bytes || total>limit) {
        // A single page or a dense atlas cannot pay for a page table.
        std::cerr<<"vt_bypass="<<count<<"\n";
        return;
    }
    vtPath_=path;
    vtHost_=std::move(textureBuffer_);
    const auto host=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    vtRead_=makeBuffer(physical_,device_,vtBits_,VK_BUFFER_USAGE_TRANSFER_DST_BIT,host,true);
    textureBuffer_=makeBuffer(physical_,device_,total,VK_BUFFER_USAGE_TRANSFER_SRC_BIT,host,true);
    auto dst=static_cast<unsigned char*>(textureBuffer_.mapped);
    // Never read back through the write-combined upload mapping.
    auto src=static_cast<const unsigned char*>(source);
    auto table=reinterpret_cast<uint32_t*>(dst);
    size_t offset=vtTableBytes_+vtBits_;
    std::memset(dst,0,offset);
    for(size_t i=0;i<count;++i) if(vtUsed_[i]==1) {
        table[i]=uint32_t(offset/16);
        std::memcpy(dst+offset,src+i*page,std::min(page,size_t(bytes)-i*page));
        offset+=page;
    }
    bytes=total;
}
public:
void recordPageFeedback(VkCommandBuffer cmd) {
    if(!vtHost_.buffer) return;
    VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
    barrier.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
    barrier.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT;
    vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,
                         0,1,&barrier,0,nullptr,0,nullptr);
    VkBufferCopy copy{vtTableBytes_,0,vtBits_};
    vkCmdCopyBuffer(cmd,textureBuffer_.buffer,vtRead_.buffer,1,&copy);
}
void savePages() {
    if(!vtHost_.buffer) return;
    auto bits=static_cast<const uint32_t*>(vtRead_.mapped);
    size_t loaded=0,missing=0;
    for(size_t i=0;i<vtUsed_.size();++i) {
        if(vtUsed_[i]==1) ++loaded;
        else if(bits[i/32]&(1u<<(i%32))) { vtUsed_[i]=1; ++missing; }
    }
    std::cerr<<"vt_pages="<<loaded<<"/"<<vtUsed_.size()<<"/"<<missing<<"\n";
    if(missing) {
        std::ofstream out(vtPath_,std::ios::binary);
        out.write(reinterpret_cast<const char*>(vtUsed_.data()),vtUsed_.size());
        if(!out) std::cerr<<"virtual page history not saved\n";
    }
}
