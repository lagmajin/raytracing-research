// Standalone C++17 test. Leave RT_STUDIO_LINEAR unset.
#include "wave_studio.hpp"
#include <cassert>
#include <iostream>

static void testShadowSchedule() {
    wave_studio::Sequence seq(0);
    seq.tuneShadow=true;
    // Alternating order balances probe batches, a single spike cannot win.
    for(unsigned i=0;i<6;++i) {
        const bool fast=i==1 || i==2 || i==5;
        assert(seq.fastShadow(i)==fast);
        seq.observeShadow(i,i==2?500.0:fast?96.0:100.0);
    }
    assert(seq.fastShadow(6) && seq.fastShadow(23));
    for(unsigned i=24;i<30;++i)
        seq.observeShadow(i,seq.fastShadow(i)?99.0:100.0);
    assert(!seq.fastShadow(30)); // 1% is below hysteresis
    for(unsigned i=0;i<6;++i)
        seq.observeShadow(i,i==3?0.0:seq.fastShadow(i)?60.0:100.0);
    assert(!seq.fastShadow(6)); // invalid timing keeps the conservative choice
    for(unsigned i=0;i<64;++i) assert(((seq.word(i)>>8)&63u)==i);
}

static void testMeshProposal() {
    struct Input {
        std::vector<rt::Material> materials;
        std::vector<rt::Primitive> primitives;
    } scene;
    scene.materials.push_back({rt::Kind::Unlit});
    scene.materials.push_back({rt::Kind::Diffuse});
    for(int k=1;k<=10;++k)
        scene.primitives.push_back({rt::Shape::Triangle,0,{0,0,1},{double(k),0,0},{0,2,0}});
    scene.primitives.push_back({rt::Shape::Triangle,1,{},{100,0,0},{0,2,0}});
    scene.primitives.push_back({rt::Shape::Triangle,0,{},{1,0,0},{2,0,0}});
#ifdef _WIN32
    _putenv_s("RT_STUDIO_MESH_NEE","1");
#else
    setenv("RT_STUDIO_MESH_NEE","1",1);
#endif
    std::vector<float> data(20);
    data[0]=1;
    auto tree=data;
    tree[3]=1;
    wave_studio::meshProposal(scene,tree);
    assert(tree.size()==20 && tree[3]==1);
    auto lut=std::vector<float>(4096,0);
    wave_studio::meshProposal(scene,lut);
    assert(lut[3]==0);
    wave_studio::meshProposal(scene,data);
    assert(data.size()==4096 && data[3]==-8 && data[0]==1);
    float sum=0;
    for(int i=0;i<8;++i) {
        sum+=float(i+3);
        assert(data[4096-96+12*i+11]==sum);
    }
}
int main() {
    testMeshProposal();
    testShadowSchedule();
    const std::vector<std::string> names={"mapStudio0","mapStudio192","mapn4","mapStudio","mapStudio8x"};
    for(size_t i=0;i<=names.size();++i) assert(wave_studio::atlasMaterial(names,i)==(i<2));
    assert(wave_studio::atlasMaterial({"skyStudio0"},0,"skyStudio"));
    for(float kind: {2.f,4.f,5.f,6.f}) {
        std::vector<float> lamps(4+2*16);
        lamps[4+16+3]=kind;
        const auto original=lamps;
        wave_studio::buildTree(lamps,2);
        assert(lamps==original);
    }
    const std::vector<int> materials={0,1};
    auto native=[&](const std::vector<int>& faces) {
        return wave_studio::hasStrandSuffix(faces,materials,
            [](int m){return m==1;},[](int f){return f;});
    };
    assert(!native({}) && !native({0,0}) && native({0,1}));
    bool rejected=false;
    try { native({1,0}); } catch(const std::runtime_error&) { rejected=true; }
    assert(rejected);
    for(unsigned count=1;count<=255;++count) {
        std::vector<float> data(4+16*count);
        for(unsigned i=0;i<count;++i) {
            float* light=data.data()+4+16*i;
            light[0]=i<3 ? 0.f : float(i*i);
            light[3]=float(i%2);
            light[4]=light[9]=1.f;
            light[8]=float(i%5)*.7f;
            light[15]=i%2 ? float(i%7)+.25f : 0.f;
            light[12]=1.f;
        }
        auto base=data.size();
        wave_studio::buildTree(data,count);
        assert(data.size()*sizeof(float)<=wave_studio::bytes);
        if(count<2 || count>102) {
            assert(data[3]==0 && data.size()==base);
            continue;
        }
        assert(data[3]==1 && data.size()==base+24*(count-1));
        std::vector<unsigned> visits(count);
        std::vector<size_t> ancestors;
        auto walk=[&](auto&& self,int link,int depth)->void {
            assert(depth<=10 && link);
            if(link<0) {
                assert(unsigned(-link)<=count);
                ++visits[-link-1];
                auto l=data.data()+4+16*(-link-1);
                for(auto b:ancestors) {
                    double r=std::sqrt(double(data[b+9]));
                    double d=std::abs(double(l[0])-data[b]);
                    double extent=l[3]>0 ? l[15] : .5*std::hypot(1.+l[8],1.);
                    assert(d+extent<=r+1e-5*(1+r));
                }
                return;
            }
            assert(unsigned(link)<count);
            for(int j=0;j<2;++j) {
                auto b=base+24*(link-1)+12*j;
                assert(data[b+3]>0 && data[b+8]>=0);
                ancestors.push_back(b);
                self(self,int(data[b+7]),depth+1);
                ancestors.pop_back();
            }
        };
        walk(walk,1,0);
        for(auto v:visits) assert(v==1);
    }
    std::cout<<"Studio tree coverage and fallback OK\n";
}
