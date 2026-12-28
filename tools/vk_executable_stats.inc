// Diagnostic-only pipeline capture. Do not include these runs in timing samples.
static void reportExecutable(VkDevice device,VkPipeline pipeline) {
    auto properties=reinterpret_cast<PFN_vkGetPipelineExecutablePropertiesKHR>(
        vkGetDeviceProcAddr(device,"vkGetPipelineExecutablePropertiesKHR"));
    auto statistics=reinterpret_cast<PFN_vkGetPipelineExecutableStatisticsKHR>(
        vkGetDeviceProcAddr(device,"vkGetPipelineExecutableStatisticsKHR"));
    auto representations=reinterpret_cast<PFN_vkGetPipelineExecutableInternalRepresentationsKHR>(
        vkGetDeviceProcAddr(device,"vkGetPipelineExecutableInternalRepresentationsKHR"));
    if(!properties || !statistics || !representations) throw std::runtime_error("pipeline inspection unavailable");
    VkPipelineInfoKHR info{VK_STRUCTURE_TYPE_PIPELINE_INFO_KHR};
    info.pipeline=pipeline;
    uint32_t count=0;
    vkCheck(properties(device,&info,&count,nullptr),"executable count");
    std::vector<VkPipelineExecutablePropertiesKHR> props(count);
    for(auto& p:props) p.sType=VK_STRUCTURE_TYPE_PIPELINE_EXECUTABLE_PROPERTIES_KHR;
    vkCheck(properties(device,&info,&count,props.data()),"executable properties");
    for(uint32_t i=0;i<count;++i) {
        std::cout<<"executable="<<props[i].name<<" subgroup="<<props[i].subgroupSize<<"\n";
        VkPipelineExecutableInfoKHR e{VK_STRUCTURE_TYPE_PIPELINE_EXECUTABLE_INFO_KHR};
        e.pipeline=pipeline;
        e.executableIndex=i;
        uint32_t n=0;
        vkCheck(statistics(device,&e,&n,nullptr),"stats count");
        std::vector<VkPipelineExecutableStatisticKHR> stats(n);
        for(auto& s:stats) s.sType=VK_STRUCTURE_TYPE_PIPELINE_EXECUTABLE_STATISTIC_KHR;
        vkCheck(statistics(device,&e,&n,stats.data()),"stats");
        for(const auto& s:stats) {
            std::cout<<"stat "<<s.name<<"=";
            switch(s.format) {
                case VK_PIPELINE_EXECUTABLE_STATISTIC_FORMAT_BOOL32_KHR: std::cout<<s.value.b32; break;
                case VK_PIPELINE_EXECUTABLE_STATISTIC_FORMAT_INT64_KHR: std::cout<<s.value.i64; break;
                case VK_PIPELINE_EXECUTABLE_STATISTIC_FORMAT_UINT64_KHR: std::cout<<s.value.u64; break;
                case VK_PIPELINE_EXECUTABLE_STATISTIC_FORMAT_FLOAT64_KHR: std::cout<<s.value.f64; break;
                default: break;
            }
            std::cout<<"\n";
        }
        n=0;
        vkCheck(representations(device,&e,&n,nullptr),"IR count");
        std::cout<<"representations="<<n<<"\n";
        std::vector<VkPipelineExecutableInternalRepresentationKHR> ir(n);
        for(auto& r:ir) r.sType=VK_STRUCTURE_TYPE_PIPELINE_EXECUTABLE_INTERNAL_REPRESENTATION_KHR;
        vkCheck(representations(device,&e,&n,ir.data()),"IR size");
        std::vector<std::vector<char>> bytes(n);
        for(uint32_t j=0;j<n;++j) {
            bytes[j].resize(ir[j].dataSize);
            ir[j].pData=bytes[j].data();
        }
        vkCheck(representations(device,&e,&n,ir.data()),"IR data");
        for(uint32_t j=0;j<n;++j) {
            std::cout<<"representation="<<ir[j].name<<" bytes="<<ir[j].dataSize<<"\n";
            if(ir[j].isText && ir[j].dataSize) std::cout.write(bytes[j].data(),ir[j].dataSize-1)<<"\n";
        }
    }
}
