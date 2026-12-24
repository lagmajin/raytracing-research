#include "rt.hpp"
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <stdexcept>
#include <thread>

using namespace rt;
int main(int argc,char** argv) {
    if(argc!=9) return 2;
    Scene scene; scene.load(argv[1]);
    if(scene.medium.enabled) return 2;
    scene.sah=true; scene.eight=true; scene.avx=Scene::hasAvx2();
    scene.compact=true; scene.adaptive=true; scene.build();
    std::string mode=argv[3];
    if(mode!="snapshot" && mode!="separate" && mode!="direct" && mode!="verify"
       && mode!="depth2" && mode!="depth4" && mode!="depth6") return 2;
    uint64_t seed=std::strtoull(argv[4],nullptr,10);
    int counts[]={std::atoi(argv[5]),std::atoi(argv[6]),std::atoi(argv[7])};
    int workers=std::atoi(argv[8]);
    if(workers<1 || workers>64) return 2;
    for(int n:counts) if(n<1 || n>256) return 2;
    std::vector<Vec> pixels(size_t(scene.width)*scene.height);
    std::vector<Stats> counters(workers);
    std::atomic<int> next{0};
    std::atomic<bool> mismatch{false};
    auto start=std::chrono::steady_clock::now();
    auto work=[&](int worker) {
        Options opt; opt.lightSampling=LightSampling::Power;
        Stats& stats=counters[worker];
        for(int y=next.fetch_add(1);y<scene.height;y=next.fetch_add(1)) {
            for(int x=0;x<scene.width;++x) {
                size_t index=size_t(y)*scene.width+x;
                Vec sum{};
                bool single=mode=="direct" || mode=="depth2" || mode=="depth4" || mode=="depth6";
                for(int level=0;level<(single?1:3);++level) {
                    int n=counts[level];
                    for(int k=0;k<n;++k) {
                        Rng rng(seed ^ ((uint64_t(index)+1)*0xd2b74407b1ce6e93ULL)
                            ^ ((uint64_t(k)+1)*0x9e3779b97f4a7c15ULL)
                            ^ ((uint64_t(level)+1)*0xa0761d6478bd642fULL));
                        double u=rng.uniform(),v=rng.uniform();
                        Ray ray=cameraRay(scene,x+u,y+v);
                        Rng initial=rng;
                        Vec value{};
                        if(single) {
                            opt.maxDepth=mode=="depth2"?2:mode=="depth4"?4:6;
                            value=trace(scene,ray,rng,opt,stats);
                        } else {
                            int hi=2+2*level,lo=hi-2;
                            if(mode=="snapshot" || mode=="verify") {
                                Vec snapshots[7];
                                opt.maxDepth=hi; opt.depthSnapshots=snapshots;
                                trace(scene,ray,rng,opt,stats); opt.depthSnapshots=nullptr;
                                value=level ? snapshots[hi]-snapshots[lo] : snapshots[hi];
                                if(mode=="verify") {
                                    auto stopped=[&](int d) {
                                        Rng copy=initial; Options o=opt; o.maxDepth=d;
                                        return trace(scene,ray,copy,o,stats);
                                    };
                                    Vec expected=stopped(hi);
                                    if(level) expected=expected-stopped(lo);
                                    if(value.x!=expected.x || value.y!=expected.y || value.z!=expected.z)
                                        mismatch.store(true);
                                }
                            } else {
                                opt.maxDepth=hi; value=trace(scene,ray,rng,opt,stats);
                                if(level) {
                                    opt.maxDepth=lo;
                                    value=value-trace(scene,ray,initial,opt,stats);
                                }
                            }
                        }
                        sum=sum+value/double(n);
                    }
                }
                pixels[index]=sum;
            }
        }
    };
    if(workers==1) work(0);
    else {
        std::vector<std::thread> threads;
        for(int i=0;i<workers;++i) threads.emplace_back(work,i);
        for(auto& t:threads) t.join();
    }
    if(mismatch.load()) return 3;
    double ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();
    Stats total;
    for(const auto& c:counters) total.accumulate(c);
    writePfm(argv[2],scene.width,scene.height,pixels);
    std::printf("{\"render_ms\":%.6f,\"bounce\":%llu,\"shadow\":%llu}\n",ms,
                (unsigned long long)total.bounce,(unsigned long long)total.shadow);
}
