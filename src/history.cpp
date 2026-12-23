#include "rt.hpp"
#include <chrono>
#include <iostream>
using namespace rt;
struct Sample { Vec rgb; Hit hit; int paths=0; };
int main(int argc,char** argv) {
    if(argc!=4) return 2;
    const int mode=std::stoi(argv[1]), spp=std::stoi(argv[2]), seed=std::stoi(argv[3]);
    if(mode<0 || mode>3 || spp<1 || (mode==3 && spp>4)) return 2;
    const std::string dir="out/history/";
    Scene prev;
    std::vector<Sample> history, next;
    for(int f=0;f<6;++f) {
        Scene s;
        s.load(dir+std::to_string(f)+".rt");
        s.build();
        int w=s.width,h=s.height, moving=int(s.primitives.size())-1;
        std::vector<Vec> image(w*h),mask(w*h);
        Stats stats;
        Options opt;
        auto start=std::chrono::steady_clock::now();
        if(mode) { next.resize(w*h); history.resize(w*h); }
        int reused=0;
        for(int i=0;i<w*h;++i) {
            int x=i%w,y=i/w;
            Rng rng((seed*16+f)^((uint64_t(i)+1)*0xd2b74407b1ce6e93ULL));
            Sample* cur=mode ? &next[i] : nullptr;
            if(cur) *cur=Sample{};
            auto lookup=[&]() -> const Sample* {
                if(!s.intersect(cameraRay(s,x+.5,y+.5),cur->hit,stats) || !f) return nullptr;
                // The generated cameras translate without rotation, looking along -Z.
                Vec p=cur->hit.p;
                if(cur->hit.primitive==moving) p=p+prev.primitives[moving].p-s.primitives[moving].p;
                Vec d=p-prev.eye;
                if(d.z>=0) return nullptr;
                double scale=w/(-2*d.z*std::tan(prev.fov*pi/360));
                int u=int(std::floor(w*.5+d.x*scale)),v=int(std::floor(h*.5-d.y*scale));
                if(u<0 || u>=w || v<0 || v>=h) return nullptr;
                const auto& old=history[v*w+u];
                if(cur->hit.primitive!=moving && old.hit.primitive==moving) mask[i].x=1;
                if(old.hit.primitive<0) return nullptr;
                if(mode>=2 && (old.hit.primitive!=cur->hit.primitive ||
                   dot(old.hit.n,cur->hit.n)<.95 || std::abs(old.hit.p.z-p.z)>.05)) return nullptr;
                return &old;
            };
            const Sample* old=cur ? lookup() : nullptr;
            const int count=(mode==3 && !old) ? 4 : spp;
            Vec sum;
            for(int k=0;k<count;++k) {
                double u=rng.uniform(),v=rng.uniform();
                sum=sum+trace(s,cameraRay(s,x+u,y+v),rng,opt,stats);
            }
            image[i]=sum/count;
            if(!cur) continue;
            // Weight by path count, including the four-sample reset frame.
            cur->paths=count;
            if(old) {
                cur->paths+=old->paths;
                image[i]=(old->rgb*old->paths+sum)/cur->paths;
                ++reused;
            }
            cur->rgb=image[i];
        }
        if(mode) history.swap(next);
        double ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();
        std::cout<<ms<<" "<<reused<<" "<<(history.capacity()+next.capacity())*sizeof(Sample)<<"\n";
        writePfm(dir+"img"+std::to_string(f)+".pfm",w,h,image);
        if(mode==2) writePfm(dir+"mask"+std::to_string(f)+".pfm",w,h,mask);
        prev=std::move(s);
    }
}
