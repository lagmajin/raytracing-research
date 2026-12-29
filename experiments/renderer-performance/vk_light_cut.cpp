#include "vk_probe.hpp"
#include <cmath>
#include <cstring>
#include <string>

int main(int argc,char** argv) {
    if(argc!=6) return 2;
    VulkanProbe v;
    if(int rc=v.init()) return rc;
    if(int rc=v.open(nullptr,nullptr,0,1)) return rc;
    if(int rc=v.allocate((4+4*65536)*4)) return rc;
    for(unsigned i=0;i<4;i++) {
        float x=std::stof(argv[i+2]);
        if(!std::isfinite(x) || x<=0) return 2;
        std::memcpy(v.words+i,&x,4);
    }
    if(int rc=v.makePipelines(argv[1],argv[1])) return rc;
    VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    OK(vkBeginCommandBuffer(v.cmd[0],&begin));
    vkCmdBindPipeline(v.cmd[0],VK_PIPELINE_BIND_POINT_COMPUTE,v.pipes[0]);
    vkCmdBindDescriptorSets(v.cmd[0],VK_PIPELINE_BIND_POINT_COMPUTE,v.root,0,1,&v.set,0,nullptr);
    vkCmdDispatch(v.cmd[0],1024,1,1);
    VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
    barrier.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
    barrier.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
    vkCmdPipelineBarrier(v.cmd[0],VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_HOST_BIT,
                         0,1,&barrier,0,nullptr,0,nullptr);
    OK(vkEndCommandBuffer(v.cmd[0]));
    VkQueue queue; vkGetDeviceQueue(v.d,v.family,0,&queue);
    VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
    submit.commandBufferCount=1; submit.pCommandBuffers=v.cmd;
    OK(vkQueueSubmit(queue,1,&submit,VK_NULL_HANDLE)); OK(vkQueueWaitIdle(queue));
    unsigned counts[4]{},cuts=0,errors=0;
    float pdf[4]{};
    for(unsigned i=0;i<65536;i++) {
        auto p=v.words+4+4*i;
        if(p[0]>=4 || p[1]!=p[2] || p[3]>1) { ++errors; continue; }
        counts[p[0]]++; cuts+=p[3]; std::memcpy(pdf+p[0],p+1,4);
    }
    double sum=0;
    for(unsigned i=0;i<4;i++) {
        sum+=pdf[i];
        std::cout<<i<<" count "<<counts[i]<<" pdf "<<pdf[i]<<"\n";
        if(!counts[i] || std::abs(double(counts[i])/65536-pdf[i])>2./65536) ++errors;
    }
    std::cout<<"cuts "<<cuts<<" of 65536 sum "<<sum<<" errors "<<errors<<"\n";
    v.destroy(); vkDestroyInstance(v.instance,nullptr);
    return errors || std::abs(sum-1)>1e-6 ? 3 : 0;
}
