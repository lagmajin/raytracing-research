#include "shadow_eight.hpp"
#include <array>
#include <cassert>
#include <iostream>
#include <random>
using namespace rt;

int main() {
    Scene scene;
    scene.materials.push_back({Kind::Diffuse,{1,1,1}});
    std::mt19937 rng(249);
    std::uniform_real_distribution<double> pos(-3,3);
    for(int i=0;i<64;++i)
        scene.primitives.push_back({Shape::Triangle,0,{pos(rng),pos(rng),pos(rng)},
                                    {1,1,0},{0,0,0.02}});
    for(const char* mode:{"fixed","reinsert","dobb","both","morton","ploc"}) {
#ifdef _WIN32
        _putenv_s("RT_CPU_SHADOW8",mode);
#else
        setenv("RT_CPU_SHADOW8",mode,1);
#endif
        auto words=shadowEight(scene,true);
        auto value=[&](unsigned i){float f; std::memcpy(&f,&words.at(i),4);return f;};
        std::array<bool,64> seen{};
        const bool rotated=*mode=='d'||*mode=='b';
        assert(words.size()==1009+64+9*rotated);
        for(unsigned i=0;i<64;++i) {
            unsigned id=words.at(words.size()-64+i);
            assert(!seen.at(id)); seen[id]=true;
            const auto& f=scene.primitives[id];
            for(unsigned n:{0u,1+i/8}) {
                unsigned frame=rotated?words.at(1009+n):0;
                assert(frame<=3);
                if(rotated && n) assert(frame==1);
                unsigned base=1+n*48+(n?i%8:i/8);
                for(Vec p:{f.p,f.p+f.u,f.p+f.v}) for(int a=0;a<3;++a) {
                    double x=shadowFrame(p,frame)[a];
                    assert(value(base+a*8)<=x && x<=value(base+a*8+24));
                }
            }
        }
    }
    for(auto mode:{"inline","inline_split"}) {
#ifdef _WIN32
        _putenv_s("RT_CPU_SHADOW8",mode);
#else
        setenv("RT_CPU_SHADOW8",mode,1);
#endif
        ShadowCandidates candidates(true);
        for(unsigned i=0;i<64;++i) candidates.visit(scene,i);
        auto words=shadowEight(scene,true,&candidates);
        assert(words==shadowEight(scene,true));
        auto value=[&](unsigned i){float f;std::memcpy(&f,&words.at(i),4);return f;};
        unsigned unique=0;
        for(unsigned id=0;id<64;++id) {
            auto& f=scene.primitives[id];
            unsigned count=0;
            for(unsigned i=0;i<64;++i) if(words.at(1009+i)==id) {
                ++count;
                for(unsigned a=0;a<3;++a) {
                    unsigned b=433+i*9+a;
                    assert(value(b)==float(f.p[a]) && value(b+3)==float(f.u[a]) && value(b+6)==float(f.v[a]));
                }
            }
            if(!count) continue;
            ++unique;
            for(int u=0;u<=10;++u) for(int v=0;v<=10-u;++v) {
                Vec p=f.p+f.u*(u*.1)+f.v*(v*.1);
                bool covered=false;
                for(unsigned i=0;i<64;++i) if(words.at(1009+i)==id) {
                    bool inside=true;
                    for(unsigned base:{1+i/8,1+48*(1+i/8)+i%8}) for(int j=0;j<3;++j)
                        inside &= value(base+8*j)<=p[j] && p[j]<=value(base+8*j+24);
                    covered |= inside;
                }
                assert(covered);
            }
        }
        assert(unique==(std::string(mode)=="inline"?64:56));
    }
    auto buildMode=[&](const char* mode) {
#ifdef _WIN32
        _putenv_s("RT_CPU_SHADOW8",mode);
#else
        setenv("RT_CPU_SHADOW8",mode,1);
#endif
        return shadowEight(scene,true);
    };
    auto distinct=[&](auto words) {
        std::vector<bool> mask(scene.primitives.size());
        for(unsigned i=0;i<64;++i) mask.at(words.at(1009+i))=true;
        return std::count(mask.begin(),mask.end(),true);
    };
    auto saved=scene.primitives;
    for(auto& f:scene.primitives) { f.u={1,0,0}; f.v={0,1,0}; }
    assert(distinct(buildMode("auto_split"))==64);
    for(unsigned i=0;i<3;++i) {
        scene.primitives[i].u={10,10,0};
        scene.primitives[i].v={0,0,1};
    }
    assert(distinct(buildMode("auto_split"))==61);
    scene.primitives.resize(4096,scene.primitives.back());
    auto parallel=buildMode("mini");
    assert(distinct(parallel)==64 && parallel==buildMode("mini"));
    scene.lights={0};
    auto adaptive=buildMode("adaptive");
    assert(distinct(adaptive)>=56 && adaptive==buildMode("adaptive"));
    scene.lights.clear();
    scene.primitives=saved;
    // Force two levels of collisions, then exact ties.
    for(int i=0;i<64;++i)
        scene.primitives[i].p={i==63?1.e9:i==62?10000.:double(61-i),0,0};
#ifdef _WIN32
    _putenv_s("RT_CPU_SHADOW8","morton");
#else
    setenv("RT_CPU_SHADOW8","morton",1);
#endif
    auto sorted=shadowEight(scene,true);
    for(unsigned i=0;i<64;++i)
        assert(sorted.at(1009+i)==(i<62?61-i:i));
    for(auto& p:scene.primitives) p.p={0,0,0};
    auto tied=shadowEight(scene,true);
    assert(tied==shadowEight(scene,true));
    std::array<bool,64> ids{};
    for(unsigned i=0;i<64;++i) ids.at(tied.at(1009+i))=true;
    for(bool found:ids) assert(found);
    scene.primitives.pop_back();
    assert(!shadowEight(scene,true)[0]);
    scene.opacityPixels.push_back(1.f);
    assert(!shadowEight(scene,true)[0]);
    std::cout<<"All 64 IDs and both levels of bounds passed.\n";
}
