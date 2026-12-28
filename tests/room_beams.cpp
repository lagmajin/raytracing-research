#ifdef NDEBUG
#undef NDEBUG
#endif
#include "../include/room_beams.hpp"
#include <cassert>
#include <random>

using namespace rt;

int main() {
    Scene scene;
    scene.width=scene.height=16;
    scene.eye={0,0,0};
    scene.target={0,0,-1};
    scene.up={0,1,0};
    scene.fov=4;
    std::vector<Vec> xyz{{-5,-5,-3},{5,-5,-3},{0,5,-3}};
    auto first=[&]() {
        return room_beams::build(scene,{-.2f,.2f},xyz.size()/3,
            [&](size_t i){return xyz[i];}).at(0);
    };
    assert(first()==0);
    // A sliver blocks only intermediate poses, absent at both endpoints.
    xyz.insert(xyz.end(),{{-.0001,-1,-1},{.0001,-1,-1},{0,1,-1}});
    assert(first()==room_beams::miss);
    for(int i=3;i<6;++i) xyz[i].z=-4;
    assert(first()==0);
    for(int i=3;i<6;++i) xyz[i].z=-3;
    assert(first()==room_beams::miss);
    xyz[3]={-2,-2,-1}; xyz[4]={2,-2,-1}; xyz[5]={0,2,-1};
    assert(first()==1);
    std::swap(xyz[3],xyz[4]);
    assert(first()==1);
    xyz[5].z=.25;
    assert(first()==room_beams::miss);
    // Independent sampled oracle with a wall, slanted faces and near-plane crossings.
    scene.width=scene.height=128;
    scene.fov=60;
    std::mt19937 rng(30);
    std::uniform_real_distribution<double> rand(-1.,1.);
    int checked=0;
    for(int trial=0;trial<40;++trial) {
        xyz.resize(3);
        for(int j=0;j<10;++j) {
            Vec p{2*rand(rng),2*rand(rng),2*rand(rng)-1.5};
            for(int k=0;k<3;++k) xyz.push_back(p+Vec{rand(rng),rand(rng),rand(rng)}*.25);
        }
        auto ids=room_beams::build(scene,{-.2f,.2f},xyz.size()/3,[&](size_t i){return xyz[i];});
        for(size_t i=0;i<ids.size();++i) if(ids[i]!=room_beams::miss) {
            for(int sample=0;sample<20;++sample) {
                Vec o{.2*rand(rng),0,0};
                Vec d{(double(i%8)+.5+rand(rng)*.5-4)/std::sqrt(48.),
                      (4-double(i/8)-.5+rand(rng)*.5)/std::sqrt(48.),-1};
                double best=INFINITY;
                uint32_t winner=room_beams::miss;
                for(size_t j=0;j<xyz.size();j+=3) {
                    Vec a=xyz[j],u=xyz[j+1]-a,v=xyz[j+2]-a;
                    Vec g=cross(d,v),q=cross(o-a,u);
                    double det=dot(u,g);
                    if(det==0) continue;
                    double x=dot(o-a,g)/det,y=dot(d,q)/det,t=dot(v,q)/det;
                    if(t>0 && t<best && x>=0 && y>=0 && x+y<=1) {
                        best=t;
                        winner=uint32_t(j/3);
                    }
                }
                assert(ids[i]==winner);
                ++checked;
            }
        }
    }
    assert(checked>1000);
    std::cout<<"oracle checks="<<checked<<'\n';
    scene.aperture=.01;
    try { first(); return 1; } catch(const std::runtime_error&) {}
}
