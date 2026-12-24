#include "rt.hpp"
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <stdexcept>

using namespace rt;
int main(int argc,char** argv) {
    if(argc!=8) return 2;
    Scene scene;
    scene.load(argv[1]);
    if(scene.medium.enabled) return 2;
    scene.sah=true; scene.eight=true; scene.avx=Scene::hasAvx2();
    scene.compact=true; scene.adaptive=true; scene.build();
    const std::string mode=argv[3];
    if(mode!="snapshot" && mode!="separate" && mode!="direct" && mode!="verify") return 2;
    uint64_t seed=std::strtoull(argv[4],nullptr,10);
    int counts[]={std::atoi(argv[5]),std::atoi(argv[6]),std::atoi(argv[7])};
    for(int n:counts) if(n<1 || n>256) return 2;
    Options opt; opt.lightSampling=LightSampling::Power;
    Stats stats;
    std::vector<Vec> pixels(size_t(scene.width)*scene.height);
    auto start=std::chrono::steady_clock::now();
    for(int y=0;y<scene.height;++y) for(int x=0;x<scene.width;++x) {
        size_t index=size_t(y)*scene.width+x;
        Vec sum{};
        int levels=mode=="direct" ? 1 : 3;
        for(int level=0;level<levels;++level) {
            int n=mode=="direct" ? counts[0] : counts[level];
            for(int k=0;k<n;++k) {
                Rng rng(seed ^ ((uint64_t(index)+1)*0xd2b74407b1ce6e93ULL)
                    ^ ((uint64_t(k)+1)*0x9e3779b97f4a7c15ULL)
                    ^ ((uint64_t(level)+1)*0xa0761d6478bd642fULL));
                double u=rng.uniform(),v=rng.uniform();
                Ray ray=cameraRay(scene,x+u,y+v);
                Rng initial=rng;
                if(mode=="direct") {
                    opt.maxDepth=6;
                    sum=sum+trace(scene,ray,rng,opt,stats)/double(n);
                    continue;
                }
                int hi=2+2*level,lo=hi-2;
                Vec value{};
                if(mode=="snapshot" || mode=="verify") {
                    Vec snapshots[7];
                    opt.maxDepth=hi; opt.depthSnapshots=snapshots;
                    trace(scene,ray,rng,opt,stats);
                    opt.depthSnapshots=nullptr;
                    value=level ? snapshots[hi]-snapshots[lo] : snapshots[hi];
                    if(mode=="verify") {
                        auto stopped=[&](int d) {
                            Rng copy=initial; Options independent=opt; independent.maxDepth=d;
                            return trace(scene,ray,copy,independent,stats);
                        };
                        Vec expected=stopped(hi);
                        if(level) expected=expected-stopped(lo);
                        if(value.x!=expected.x || value.y!=expected.y || value.z!=expected.z)
                            throw std::runtime_error("snapshot mismatch");
                    }
                } else {
                    opt.maxDepth=hi;
                    value=trace(scene,ray,rng,opt,stats);
                    if(level) {
                        opt.maxDepth=lo;
                        value=value-trace(scene,ray,initial,opt,stats);
                    }
                }
                sum=sum+value/double(n);
            }
        }
        pixels[index]=sum;
    }
    double ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();
    writePfm(argv[2],scene.width,scene.height,pixels);
    std::printf("{\"render_ms\":%.6f,\"bounce\":%llu,\"shadow\":%llu}\n",ms,
                (unsigned long long)stats.bounce,(unsigned long long)stats.shadow);
}
