#pragma once
#include "multi_hit.hpp"
#include <cstring>
#include <fstream>

// Straight-through diagnostic. Glass interfaces use normal incidence
// Fresnel loss; the first opaque boundary terminates the ray.
static Vec preview(const Scene& s,const Events& hits,bool layers) {
    double tr=1;
    Vec color{};
    for(auto [t,id]:hits) {
        const auto& m=s.materials.at(s.primitives.at(id).material);
        double f=(m.ior-1)/(m.ior+1);
        double a=layers ? .25 : (m.kind==Kind::Glass ? f*f : 1.);
        color=color+m.color*(tr*a);
        tr*=1-a;
        if(tr==0) break;
    }
    return color+Vec{1,1,1}*tr;
}

static void auditHits(const Scene& s,const uint32_t* data,uint32_t rays,std::string prefix) {
    auto cam=makeCameraFrame(s);
    std::ofstream csv(prefix+".csv");
    if(!csv) throw std::runtime_error("audit output");
    csv<<"x,y,cpu_count,gpu_count,first_diff,cpu_id,gpu_id,same_set\n";
    size_t nearPairs=0;
    size_t passes=0,changed=0,counts=0,reorders=0,total=0,first=0;
    double maxDt=0;
    Events cpu,gpu;
    std::vector<Vec> images[6];
    for(uint32_t i=0;i<rays;i++) {
        int x=i%s.width,y=i/s.width;
        query<1>(s,cameraRay(cam,x+.5,y+.5),cpu,passes);
        total+=cpu.size();
        gpu.clear();
        for(uint32_t j=0;j<data[i];j++) {
            float t;
            memcpy(&t,data+i+(2*j+1)*rays,sizeof(t));
            gpu.emplace_back(t,int(data[i+(2*j+2)*rays]));
            if(!std::isfinite(t) || (j && gpu[j]<=gpu[j-1]))
                throw std::runtime_error("invalid GPU ordering");
        }
        size_t k=0;
        while(k<std::min(cpu.size(),gpu.size()) && cpu[k].second==gpu[k].second) {
            maxDt=std::max(maxDt,std::abs(cpu[k].first-gpu[k].first));
            ++k;
        }
        if(k!=cpu.size() || k!=gpu.size()) {
            auto ids=[](const Events& list) {
                std::vector<int> v;
                for(auto e:list) v.push_back(e.second);
                std::sort(v.begin(),v.end());
                return v;
            };
            bool same=ids(cpu)==ids(gpu);
            if(same) {
                auto it=std::find_if(cpu.begin()+k,cpu.end(),[&](Event e){return e.second==gpu[k].second;});
                double t=cpu[k].first;
                nearPairs+=std::abs(it->first-t)<=8*std::numeric_limits<float>::epsilon()*t;
            }
            reorders+=same;
            counts+=cpu.size()!=gpu.size();
            first+=k==0;
            ++changed;
            csv<<x<<","<<y<<","<<cpu.size()<<","<<gpu.size()<<","<<k<<","
               <<(k<cpu.size()?cpu[k].second:-1)<<","<<(k<gpu.size()?gpu[k].second:-1)<<","<<same<<"\n";
        }
        for(int j=0;j<4;j++) images[j].push_back(preview(s,j%2?gpu:cpu,j>=2));
        // Sensitivity test only. Anchor each cluster to its nearest event;
        // an epsilon comparator inside std::sort would not be transitive.
        for(int j=0;j<2;++j) {
            auto& list=j?gpu:cpu;
            for(auto a=list.begin();a!=list.end();) {
                auto b=a+1;
                while(b!=list.end() && b->first-a->first<=8*std::numeric_limits<float>::epsilon()*a->first) ++b;
                std::sort(a,b,[](Event l,Event r){return l.second<r.second;});
                a=b;
            }
            images[4+j].push_back(preview(s,list,true));
        }
    }
    std::cout<<"cpu_events "<<total<<" changed "<<changed<<" counts "<<counts<<" reorder "<<reorders
             <<" near_pairs "<<nearPairs<<" first "<<first<<" max_prefix_dt "<<maxDt<<"\n";
    for(int j:{0,2,4}) {
        double mse=0,bias=0,peak=0;
        size_t changedPixels=0;
        for(uint32_t i=0;i<rays;i++) {
            Vec d=images[j+1][i]-images[j][i];
            changedPixels+=dot(d,d)>0;
            for(int c=0;c<3;c++) {
                mse+=d[c]*d[c];
                bias+=d[c];
                peak=std::max(peak,std::abs(d[c]));
            }
        }
        std::string label=j==4?"cluster":j?"layers":"glass";
        auto name=prefix+"-"+label;
        writePfm(name+"-cpu.pfm",s.width,s.height,images[j]);
        writePfm(name+"-vk.pfm",s.width,s.height,images[j+1]);
        std::cout<<label<<" changed "<<changedPixels<<" mse "<<mse/(3.*rays)
                 <<" bias "<<bias/(3.*rays)<<" max "<<peak<<"\n";
    }
}
