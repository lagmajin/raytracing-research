    VkBuffer film{};
    VkDeviceMemory filmMemory{};
    VkPhysicalDevice physical{};
    VkPipeline pipeline{};
    VkPipelineLayout layoutCS{};
    VkDescriptorSetLayout bindings{};
    VkDescriptorPool descriptors{};
    VkDescriptorSet set{};
    VkShaderModule module{};

    void destroyCompute() {
        vkDestroyPipeline(device,pipeline,nullptr);
        vkDestroyShaderModule(device,module,nullptr);
        vkDestroyPipelineLayout(device,layoutCS,nullptr);
        vkDestroyDescriptorPool(device,descriptors,nullptr);
        vkDestroyDescriptorSetLayout(device,bindings,nullptr);
        vkDestroyBuffer(device,film,nullptr);
        vkFreeMemory(device,filmMemory,nullptr);
    }
    uint32_t typeFor(const VkMemoryRequirements& req,VkMemoryPropertyFlags flags) {
        VkPhysicalDeviceMemoryProperties mp{};
        vkGetPhysicalDeviceMemoryProperties(physical,&mp);
        for(uint32_t i=0;i<mp.memoryTypeCount;i++)
            if((req.memoryTypeBits&(1u<<i)) && (mp.memoryTypes[i].propertyFlags&flags)==flags) return i;
        throw std::runtime_error("No suitable display memory type");
    }
    void setupCompute() {
        VkExternalMemoryBufferCreateInfo ex{VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_BUFFER_CREATE_INFO};
        ex.handleTypes=VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_WIN32_BIT;
        VkBufferCreateInfo bc{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,&ex};
        bc.size=3*(filmSize()/2);
        bc.usage=VK_BUFFER_USAGE_TRANSFER_DST_BIT|VK_BUFFER_USAGE_TRANSFER_SRC_BIT|VK_BUFFER_USAGE_STORAGE_BUFFER_BIT;
        TRY(vkCreateBuffer(device,&bc,nullptr,&film));
        VkMemoryRequirements req{};
        vkGetBufferMemoryRequirements(device,film,&req);
        VkImportMemoryWin32HandleInfoKHR imp{VK_STRUCTURE_TYPE_IMPORT_MEMORY_WIN32_HANDLE_INFO_KHR};
        imp.handleType=VK_EXTERNAL_MEMORY_HANDLE_TYPE_OPAQUE_WIN32_BIT;
        imp.handle=input;
        VkMemoryAllocateInfo ma{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,&imp};
        ma.allocationSize=req.size;
        ma.memoryTypeIndex=typeFor(req,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        TRY(vkAllocateMemory(device,&ma,nullptr,&filmMemory));
        TRY(vkBindBufferMemory(device,film,filmMemory,0));
        VkDescriptorSetLayoutBinding bind[2]{};
        for(unsigned i=0;i<2;++i) bind[i]={i,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr};
        VkDescriptorSetLayoutCreateInfo dl{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        dl.bindingCount=2;
        dl.pBindings=bind;
        TRY(vkCreateDescriptorSetLayout(device,&dl,nullptr,&bindings));
        VkDescriptorPoolSize size{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,2};
        VkDescriptorPoolCreateInfo poolInfo{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
        poolInfo.maxSets=poolInfo.poolSizeCount=1;
        poolInfo.pPoolSizes=&size;
        TRY(vkCreateDescriptorPool(device,&poolInfo,nullptr,&descriptors));
        VkDescriptorSetAllocateInfo alloc{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
        alloc.descriptorPool=descriptors;
        alloc.descriptorSetCount=1;
        alloc.pSetLayouts=&bindings;
        TRY(vkAllocateDescriptorSets(device,&alloc,&set));
        VkDescriptorBufferInfo info[2]={{film,0,VK_WHOLE_SIZE},{buffer,0,VK_WHOLE_SIZE}};
        VkWriteDescriptorSet write[2]{};
        for(unsigned i=0;i<2;++i) {
            write[i].sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
            write[i].dstSet=set;
            write[i].dstBinding=i;
            write[i].descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
            write[i].descriptorCount=1;
            write[i].pBufferInfo=&info[i];
        }
        vkUpdateDescriptorSets(device,2,write,0,nullptr);
        VkPushConstantRange range{VK_SHADER_STAGE_COMPUTE_BIT,0,sizeof(pc)};
        VkPipelineLayoutCreateInfo pl{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
        pl.setLayoutCount=pl.pushConstantRangeCount=1;
        pl.pSetLayouts=&bindings;
        pl.pPushConstantRanges=&range;
        TRY(vkCreatePipelineLayout(device,&pl,nullptr,&layoutCS));
        VkShaderModuleCreateInfo sm{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
        std::vector<uint32_t> code(sizeof(display_spirv)/4);
        memcpy(code.data(),display_spirv,sizeof(display_spirv));
        sm.codeSize=sizeof(display_spirv);
        sm.pCode=code.data();
        TRY(vkCreateShaderModule(device,&sm,nullptr,&module));
        VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
        ci.layout=layoutCS;
        ci.stage.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
        ci.stage.stage=VK_SHADER_STAGE_COMPUTE_BIT;
        ci.stage.module=module;
        ci.stage.pName="main";
        TRY(vkCreateComputePipelines(device,VK_NULL_HANDLE,1,&ci,nullptr,&pipeline));
    }
    void accessFilm(bool take) {
        VkBufferMemoryBarrier b{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
        // Only this producer slot changes ownership. The third plane is
        // private to the display device and holds the progressive mean.
        b.buffer=film; b.size=filmSize()/2; b.offset=pc.slot*b.size;
        b.srcQueueFamilyIndex=take?VK_QUEUE_FAMILY_EXTERNAL:family;
        b.dstQueueFamilyIndex=take?family:VK_QUEUE_FAMILY_EXTERNAL;
        if(take) b.dstAccessMask=VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT|VK_ACCESS_TRANSFER_READ_BIT;
        else b.srcAccessMask=VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT|VK_ACCESS_TRANSFER_READ_BIT;
        vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,
                             0,0,nullptr,1,&b,0,nullptr);
    }
    void compute() {
        accessFilm(true);
        vkCmdBindPipeline(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,pipeline);
        vkCmdBindDescriptorSets(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,layoutCS,0,1,&set,0,nullptr);
        dispatch([&](UINT x,UINT y){
            vkCmdPushConstants(cmd,layoutCS,VK_SHADER_STAGE_COMPUTE_BIT,0,sizeof(pc),&pc);
            vkCmdDispatch(cmd,x,y,1);
            VkMemoryBarrier b{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            b.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
            b.dstAccessMask=VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT|VK_ACCESS_TRANSFER_READ_BIT;
            vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT|VK_PIPELINE_STAGE_TRANSFER_BIT,0,1,&b,0,nullptr,0,nullptr);
        });
        accessFilm(false);
    }
    void download(bool packed,void* data) override {
        VkBufferCreateInfo bc{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
        bc.size=packed?UINT64(pitch)*h:filmSize()/2;
        bc.usage=VK_BUFFER_USAGE_TRANSFER_DST_BIT;
        struct Readback {
            VkDevice device;
            VkBuffer buf{};
            VkDeviceMemory mem{};
            ~Readback(){ vkDestroyBuffer(device,buf,nullptr); vkFreeMemory(device,mem,nullptr); }
        } staging{device};
        TRY(vkCreateBuffer(device,&bc,nullptr,&staging.buf));
        VkMemoryRequirements req{};
        vkGetBufferMemoryRequirements(device,staging.buf,&req);
        VkMemoryAllocateInfo ma{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
        ma.allocationSize=req.size;
        ma.memoryTypeIndex=typeFor(req,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
        TRY(vkAllocateMemory(device,&ma,nullptr,&staging.mem));
        TRY(vkBindBufferMemory(device,staging.buf,staging.mem,0));
        begin();
        if(!packed) accessFilm(true);
        VkBufferCopy copy{packed?0:(pc.batch==UINT_MAX?pc.slot:2)*bc.size,0,bc.size};
        vkCmdCopyBuffer(cmd,packed?buffer:film,staging.buf,1,&copy);
        if(!packed) accessFilm(false);
        submit(nullptr);
        void* ptr{};
        TRY(vkMapMemory(device,staging.mem,0,bc.size,0,&ptr));
        memcpy(data,ptr,bc.size);
        vkUnmapMemory(device,staging.mem);
    }
