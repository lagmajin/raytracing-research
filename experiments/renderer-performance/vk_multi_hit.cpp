#include "multi_hit.hpp"
#include "multi_hit_audit.hpp"
#include "vk_probe.hpp"
#include <cmath>
using namespace rt;
using Clock=std::chrono::steady_clock;
static double ms(Clock::time_point t) {
    return std::chrono::duration<double,std::milli>(Clock::now()-t).count();
}
struct Test : VulkanProbe {
    std::vector<U> input;
    void vec(Vec v,double pad=0) {
        for(int i=0;i<3;i++) {
            float f=float(v[i]+pad*(1+std::abs(v[i])));
            U bits;
            memcpy(&bits,&f,4);
            input.push_back(bits);
        }
    }
    void flatten(const Scene& s,int index) {
        auto& n=s.nodes[index];
        vec(n.box.lo,-2e-6);
        vec(n.box.hi,2e-6);
        size_t escape=input.size();
        input.insert(input.end(),{0u,0u,0u});
        if(n.left<0) {
            input[escape+1]=n.begin;
            input[escape+2]=n.end;
        } else {
            flatten(s,n.left);
            flatten(s,n.right);
        }
        input[escape]=U(input.size());
    }
    int run(const char* scene,const char* a,const char* b,const char* audit) {
        Scene s;
        auto start=Clock::now();
        s.load(scene);
        s.build();
        std::cout<<"load_build_ms "<<ms(start)<<"\n";
        start=Clock::now();
        auto cam=makeCameraFrame(s);
        U rays=s.width*s.height;
        for(int y=0;y<s.height;y++) for(int x=0;x<s.width;x++) {
            auto r=cameraRay(cam,x+.5,y+.5);
            vec(r.o); vec(r.d);
        }
        if(s.nodes.empty()) return 2;
        flatten(s,0);
        U faces=U(input.size());
        for(int id:s.order) {
            auto& f=s.primitives[id];
            if(f.shape==Shape::Sphere) { std::cerr<<"sphere unsupported\n"; return 2; }
            vec(f.p); vec(f.u); vec(f.v);
            input.push_back(id);
            input.push_back(f.shape==Shape::Triangle);
        }
        std::cout<<"pack_ms "<<ms(start)<<"\n";
        if(int rc=init()) return rc;
        if(int rc=open(nullptr,nullptr,0,1)) return rc;
        U dest=U(input.size()),stride=rays*129;
        if(int rc=allocate(4ull*(input.size()+2ull*stride))) return rc;
        start=Clock::now();
        memcpy(words,input.data(),4ull*input.size());
        std::cout<<"mapped_copy_ms "<<ms(start)<<" bytes "<<bytes<<"\n";
        if(int rc=makePipelines(a,b)) return rc;
        VkQueue queue;
        vkGetDeviceQueue(d,family,0,&queue);
        VkQueryPool pool;
        VkQueryPoolCreateInfo ci{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
        ci.queryType=VK_QUERY_TYPE_TIMESTAMP;
        ci.queryCount=4;
        OK(vkCreateQueryPool(d,&ci,nullptr,&pool));
        for(U mode=0;mode<2;mode++) {
            auto c=cmd[mode];
            VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
            OK(vkBeginCommandBuffer(c,&bi));
            vkCmdResetQueryPool(c,pool,mode*2,2);
            vkCmdBindPipeline(c,VK_PIPELINE_BIND_POINT_COMPUTE,pipes[mode]);
            vkCmdBindDescriptorSets(c,VK_PIPELINE_BIND_POINT_COMPUTE,root,0,1,&set,0,nullptr);
            U args[]={rays,faces,dest+mode*stride};
            vkCmdPushConstants(c,root,VK_SHADER_STAGE_COMPUTE_BIT,0,sizeof(args),args);
            vkCmdWriteTimestamp(c,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,pool,mode*2);
            vkCmdDispatch(c,(rays+63)/64,1,1);
            vkCmdWriteTimestamp(c,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,pool,mode*2+1);
            VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            barrier.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT;
            barrier.dstAccessMask=VK_ACCESS_HOST_READ_BIT;
            vkCmdPipelineBarrier(c,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_HOST_BIT,
                                 0,1,&barrier,0,nullptr,0,nullptr);
            OK(vkEndCommandBuffer(c));
        }
        for(int rep=-4;rep<32;rep++) {
            VkCommandBuffer pair[]={cmd[rep&1],cmd[1-(rep&1)]};
            VkSubmitInfo si{VK_STRUCTURE_TYPE_SUBMIT_INFO};
            si.commandBufferCount=2;
            si.pCommandBuffers=pair;
            OK(vkQueueSubmit(queue,1,&si,VK_NULL_HANDLE));
            OK(vkQueueWaitIdle(queue));
            uint64_t t[4];
            OK(vkGetQueryPoolResults(d,pool,0,4,sizeof(t),t,8,VK_QUERY_RESULT_64_BIT|VK_QUERY_RESULT_WAIT_BIT));
            if(rep>=0) std::cout<<"gpu_ms "<<(t[1]-t[0])*props.properties.limits.timestampPeriod*1e-6
                <<" "<<(t[3]-t[2])*props.properties.limits.timestampPeriod*1e-6<<"\n";
        }
        U errors=0,total=0,peak=0;
        for(U i=0;i<rays;i++) {
            U* x=words+dest+i;
            U n=x[0];
            if(n>64 || n!=x[stride]) { ++errors; continue; }
            total+=n;
            peak=std::max(peak,n);
            for(U j=1;j<=2*n;j++) if(x[j*rays]!=x[stride+j*rays]) { ++errors; break; }
        }
        std::cout<<"events "<<total<<" max "<<peak<<" errors "<<errors<<"\n";
        if(audit && !errors) auditHits(s,words+dest,rays,audit);
        vkDestroyQueryPool(d,pool,nullptr);
        destroy();
        vkDestroyInstance(instance,nullptr);
        return errors || !total ? 3 : 0;
    }
};
int main(int argc,char** argv) {
    if(argc!=4 && argc!=5) return 2;
    return Test{}.run(argv[1],argv[2],argv[3],argv[4]);
}
