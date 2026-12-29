#include "vk_probe.hpp"
#include <cmath>
#include <iomanip>

struct Dwivedi : VulkanProbe {
    int run(const char* train,const char* walk) {
        constexpr U paths=262144;
        if(int rc=init()) return rc;
        if(int rc=open(nullptr,nullptr,0,1)) return rc;
        if(int rc=allocate((64+paths)*4,VK_BUFFER_USAGE_TRANSFER_SRC_BIT)) return rc;
        constexpr VkDeviceSize size=paths*sizeof(float);
        VkBufferCreateInfo bc{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
        bc.size=size;
        bc.usage=VK_BUFFER_USAGE_TRANSFER_DST_BIT;
        VkBuffer readback;
        OK(vkCreateBuffer(d,&bc,nullptr,&readback));
        VkMemoryRequirements req;
        vkGetBufferMemoryRequirements(d,readback,&req);
        VkPhysicalDeviceMemoryProperties mem;
        vkGetPhysicalDeviceMemoryProperties(gpu,&mem);
        VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
        ai.allocationSize=req.size;
        auto flags=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT|
                   VK_MEMORY_PROPERTY_HOST_CACHED_BIT;
        U& type=ai.memoryTypeIndex;
        while(type<mem.memoryTypeCount && (!(req.memoryTypeBits&(1u<<type)) ||
              (mem.memoryTypes[type].propertyFlags&flags)!=flags)) ++type;
        if(type==mem.memoryTypeCount) return 77;
        VkDeviceMemory staging;
        OK(vkAllocateMemory(d,&ai,nullptr,&staging));
        OK(vkBindBufferMemory(d,readback,staging,0));
        void* ptr;
        OK(vkMapMemory(d,staging,0,size,0,&ptr));
        if(int rc=makePipelines(train,walk)) return rc;
        VkQueue q;
        vkGetDeviceQueue(d,family,0,&q);
        VkQueryPoolCreateInfo ci{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
        ci.queryType=VK_QUERY_TYPE_TIMESTAMP;
        ci.queryCount=4;
        VkQueryPool pool;
        OK(vkCreateQueryPool(d,&ci,nullptr,&pool));
        std::cout<<std::setprecision(10)<<"config,seed,mode,train_ms,walk_ms,mean,variance,max,copy_ms\n";
        std::vector<float> values(paths);
        for(U config=0;config<8;config++) for(U rep=0;rep<18;rep++) for(U i=0;i<6;i++) {
            U mode=(i+rep)%6,seed=rep*6+mode+1;
            auto c=cmd[0];
            OK(vkResetCommandPool(d,cmdPool,0));
            VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
            OK(vkBeginCommandBuffer(c,&bi));
            vkCmdResetQueryPool(c,pool,0,4);
            vkCmdBindDescriptorSets(c,VK_PIPELINE_BIND_POINT_COMPUTE,root,0,1,&set,0,nullptr);
            U params[]={config,mode,seed};
            vkCmdPushConstants(c,root,VK_SHADER_STAGE_COMPUTE_BIT,0,sizeof(params),params);
            vkCmdWriteTimestamp(c,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,pool,0);
            VkMemoryBarrier mb{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            mb.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
            if(mode>=2) {
                vkCmdBindPipeline(c,VK_PIPELINE_BIND_POINT_COMPUTE,pipes[0]);
                vkCmdDispatch(c,8,1,1);
                mb.dstAccessMask=VK_ACCESS_SHADER_READ_BIT;
                vkCmdPipelineBarrier(c,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                                     0,1,&mb,0,nullptr,0,nullptr);
            }
            vkCmdWriteTimestamp(c,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,pool,1);
            vkCmdBindPipeline(c,VK_PIPELINE_BIND_POINT_COMPUTE,pipes[1]);
            vkCmdDispatch(c,paths/64,1,1);
            vkCmdWriteTimestamp(c,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,pool,2);
            mb.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT;
            vkCmdPipelineBarrier(c,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,
                                 0,1,&mb,0,nullptr,0,nullptr);
            VkBufferCopy region{64*4,0,size};
            vkCmdCopyBuffer(c,buf,readback,1,&region);
            vkCmdWriteTimestamp(c,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,pool,3);
            mb.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;
            mb.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
            vkCmdPipelineBarrier(c,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,
                                 0,1,&mb,0,nullptr,0,nullptr);
            OK(vkEndCommandBuffer(c));
            VkSubmitInfo si{VK_STRUCTURE_TYPE_SUBMIT_INFO};
            si.commandBufferCount=1;
            si.pCommandBuffers=&c;
            OK(vkQueueSubmit(q,1,&si,VK_NULL_HANDLE));
            OK(vkQueueWaitIdle(q));
            uint64_t times[4];
            OK(vkGetQueryPoolResults(d,pool,0,4,sizeof(times),times,8,VK_QUERY_RESULT_64_BIT|VK_QUERY_RESULT_WAIT_BIT));
            double scale=props.properties.limits.timestampPeriod*1e-6,sum=0,sq=0,peak=0;
            memcpy(values.data(),ptr,size);
            for(float v:values) {
                if(!std::isfinite(v) || v<0) return 3;
                sum+=v;
                sq+=double(v)*v;
                peak=std::max(peak,double(v));
            }
            if(rep>=2) std::cout<<config<<","<<seed<<","<<mode<<","
                <<(mode>=2?(times[1]-times[0])*scale:0)<<","<<(times[2]-times[1])*scale<<","
                <<sum/paths<<","<<(sq-sum*sum/paths)/(paths-1)<<","<<peak<<","<<(times[3]-times[2])*scale<<"\n";
        }
        vkDestroyQueryPool(d,pool,nullptr);
        vkUnmapMemory(d,staging);
        vkDestroyBuffer(d,readback,nullptr);
        vkFreeMemory(d,staging,nullptr);
        destroy();
        vkDestroyInstance(instance,nullptr);
        return 0;
    }
};
int main(int argc,char** argv) {
    return argc==3?Dwivedi{}.run(argv[1],argv[2]):2;
}
