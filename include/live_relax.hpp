#pragma once
#include <NRI.h>
#ifndef LIVE_VK
#include <Extensions/NRIWrapperD3D12.h>
#endif
#include <Extensions/NRIHelper.h>
#include <NRD.h>
#include <NRDIntegration.h>
#include <NRDIntegration.hpp>

struct LiveRelax {
    nrd::Integration integration;
    nrd::CommonSettings common{};
    unsigned frame=0;
    nrd::Identifier id=0;
    static void require(nrd::Result r) {
        if(r!=nrd::Result::SUCCESS) throw std::runtime_error("NRD RELAX initialization/settings failed");
    }
    template<class Wrapper> void init(unsigned w,unsigned h,const Wrapper& device) {
        if(nrd::GetLibraryDesc()->normalEncoding!=nrd::NormalEncoding::R10_G10_B10_A2_UNORM)
            throw std::runtime_error("live RELAX requires NRD_NORMAL_ENCODING=2");
        if(!w || !h || w>65535 || h>65535) throw std::runtime_error("invalid NRD dimensions");
        nrd::DenoiserDesc desc{id,nrd::Denoiser::RELAX_DIFFUSE};
        nrd::InstanceCreationDesc instance{};
        instance.denoisers=&desc; instance.denoisersNum=1;
        nrd::IntegrationCreationDesc config{};
        config.resourceWidth=uint16_t(w); config.resourceHeight=uint16_t(h);
        config.queuedFrameNum=1;
        config.autoWaitForIdle=false;
#ifdef LIVE_VK
        require(integration.RecreateVK(config,instance,device));
#else
        require(integration.RecreateD3D12(config,instance,device));
#endif
        nrd::RelaxSettings settings{};
        settings.atrousIterationNum=2;
        settings.diffusePrepassBlurRadius=0;
        settings.diffuseMaxAccumulatedFrameNum=16;
        require(integration.SetDenoiserSettings(id,&settings));
        common.resourceSize[0]=common.rectSize[0]=common.resourceSizePrev[0]=common.rectSizePrev[0]=uint16_t(w);
        common.resourceSize[1]=common.rectSize[1]=common.resourceSizePrev[1]=common.rectSizePrev[1]=uint16_t(h);
        common.isMotionVectorInWorldSpace=true;
        common.motionVectorScale[2]=1;
        common.denoisingRange=10000;
    }
    void begin(rt::Vec eye,rt::Vec f,rt::Vec r,rt::Vec u,double fov) {
        float x=float(1/std::tan(fov*0.008726646259971648));
        float projection[]={x,0,0,0,0,x*common.rectSize[0]/common.rectSize[1],0,0,
                            0,0,1.00001f,1,0,0,-.0100001f,0};
        float view[]={float(r.x),float(u.x),float(f.x),0,float(r.y),float(u.y),float(f.y),0,
                      float(r.z),float(u.z),float(f.z),0,float(-dot(r,eye)),float(-dot(u,eye)),float(-dot(f,eye)),1};
        memcpy(common.worldToViewMatrixPrev,frame?common.worldToViewMatrix:view,sizeof(view));
        memcpy(common.worldToViewMatrix,view,sizeof(view));
        memcpy(common.viewToClipMatrix,projection,sizeof(view));
        memcpy(common.viewToClipMatrixPrev,projection,sizeof(view));
        common.accumulationMode=frame?nrd::AccumulationMode::CONTINUE:nrd::AccumulationMode::RESTART;
        common.frameIndex=frame++;
        integration.NewFrame();
        require(integration.SetCommonSettings(common));
    }
    void bind(nrd::ResourceSnapshot& snapshot,int i,nrd::Resource res) {
        using T=nrd::ResourceType;
        constexpr T slots[]={T::IN_DIFF_RADIANCE_HITDIST,T::IN_NORMAL_ROUGHNESS,T::IN_MV,T::IN_VIEWZ,
                             T::OUT_DIFF_RADIANCE_HITDIST};
        snapshot.restoreInitialState=true;
        res.state={nri::AccessBits::COPY_DESTINATION,nri::Layout::COPY_DESTINATION,nri::StageBits::COPY};
        if(i==4) res.state={nri::AccessBits::SHADER_RESOURCE_STORAGE,nri::Layout::SHADER_RESOURCE_STORAGE,nri::StageBits::COMPUTE_SHADER};
        snapshot.SetResource(slots[i],res);
    }
};
