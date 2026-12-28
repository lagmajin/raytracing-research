// Included after the probe's Image helper.
struct VkRelax : LiveRelax {
    Image inputs[4];
    unsigned w,h;
    VkRelax(VkPhysicalDevice physical,VkDevice device,unsigned width,unsigned height,
            const nri::DeviceCreationVKDesc& wrapper):w(width),h(height) {
        init(w,h,wrapper);
        for(auto& i:inputs) i=makeImage(physical,device,w,h,VK_FORMAT_R32G32B32A32_SFLOAT,
            VK_IMAGE_USAGE_TRANSFER_DST_BIT|VK_IMAGE_USAGE_SAMPLED_BIT,VK_IMAGE_ASPECT_COLOR_BIT);
    }
    void record(VkCommandBuffer cmd,VkBuffer data,VkImage output,const Scene& scene) {
        Vec f=unit(scene.target-scene.eye),r=unit(cross(f,scene.up));
        begin(scene.eye,f,r,cross(r,f),scene.fov);
        VkMemoryBarrier ready{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
        ready.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
        ready.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT;
        VkImageMemoryBarrier barriers[4]{};
        for(int i=0;i<4;++i) {
            auto& b=barriers[i];
            b.sType=VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
            b.dstAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
            b.newLayout=VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
            b.srcQueueFamilyIndex=b.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED;
            b.image=inputs[i].image;
            b.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1};
        }
        vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,
            VK_PIPELINE_STAGE_TRANSFER_BIT|VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,0,1,&ready,0,nullptr,4,barriers);
        nrd::ResourceSnapshot snap{};
        for(int i=0;i<5;++i) {
            VkImage image=i<4?inputs[i].image:output;
            if(i<4) {
                VkBufferImageCopy region{};
                region.bufferOffset=uint64_t(i)*w*h*16;
                region.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1};
                region.imageExtent={w,h,1};
                vkCmdCopyBufferToImage(cmd,data,image,VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,1,&region);
            }
            nrd::Resource res{};
            res.vk.image=(uint64_t)image;
            res.vk.format=VK_FORMAT_R32G32B32A32_SFLOAT;
            bind(snap,i,res);
        }
        nri::CommandBufferVKDesc buffer{};
        buffer.vkCommandBuffer=cmd;
        buffer.queueType=nri::QueueType::GRAPHICS;
        integration.DenoiseVK(&id,1,buffer,snap);
    }
};
