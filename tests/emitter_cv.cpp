#include "emitter_cv.hpp"
#include <iostream>
using namespace rt;

static void require(bool b) {
    if(!b) throw std::runtime_error("projected emitter verification failed");
}
int main() {
    Scene s;
    s.width=8; s.height=8; s.eye={}; s.target={0,0,-1}; s.up={0,1,0}; s.fov=90;
    s.materials.push_back({Kind::Light,{3,2,1}});
    s.primitives.push_back({Shape::Quad,0,{-.86,-.64,-1},{.99,0,0},{0,1.02,0}});
    s.lights.push_back(0);
    s.build();
    EmitterControls cv;
    cv.build(s);
    Rng rng(19);
    Stats stats;
    double total=0;
    for(int y=0;y<8;y++) for(int x=0;x<8;x++) {
        auto overlap=[](int i,double lo,double hi) {
            return std::max(0.,std::min(i+1.,hi)-std::max(double(i),lo));
        };
        double area=overlap(x,4-4*.86,4+4*.13)*overlap(y,4-4*.38,4+4*.64);
        auto rec=cv.at(y*8+x);
        require((rec!=nullptr)==(area>0 && area<1));
        if(rec) require(std::abs(rec->area-area)<1e-12);
        total+=area;
        for(int k=0;k<128;k++) {
            double a=rng.uniform(),b=rng.uniform();
            Hit h;
            bool hit=s.intersect(cameraRay(s,x+a,y+b),h,stats,true);
            double value=hit ? 3. : 0.;
            if(rec) value+=rec->color.x*(rec->area-int(rec->contains(a,b)));
            require(std::abs(value-3*area)<1e-11);
        }
    }
    require(std::abs(total-16*.99*1.02)<1e-11);
    cv.build(s,true);
    EmitterControls fast;
    fast.build(s,true,true);
    require(fast.index==cv.index && fast.probes==cv.probes);
    require(cv.probes>0 && cv.records.size()==cv.probes);
    s.materials.push_back({Kind::Diffuse,{.1,.1,.1}});
    s.primitives.push_back({Shape::Quad,1,{-1,-1,-.5},{2,0,0},{0,2,0}});
    cv.build(s,true);
    require(cv.probes>0 && cv.records.empty());
    fast.build(s,true,false,true);
    require(fast.index==cv.index && fast.probes==cv.probes);
    for(int i=0;i<33;i++)
        s.primitives.push_back({Shape::Sphere,1,{10.+i,1,-1},{},{},.5});
    std::swap(s.primitives[1],s.primitives.back());
    fast.build(s,true,false,true);
    require(fast.index==cv.index && fast.probes==cv.probes && fast.treeBytes>0);
    s.primitives.resize(2);
    s.primitives[1]={Shape::Quad,1,{-1,-1,-.5},{.82,0,0},{0,2,0}};
    s.build();
    cv.build(s,true,true,false,true);
    fast.build(s,true,false,true,true);
    require(cv.partial>0 && cv.partial==fast.partial && cv.index==fast.index);
    for(size_t i=0;i<cv.records.size();++i) {
        auto a=cv.records[i],b=fast.records[i];
        require(a.color.x>0 && a.color.x<=3 && a.color.x==b.color.x);
    }
    s.primitives.pop_back();
    // Back faces and mixed-sign camera depths must never create a control.
    std::swap(s.primitives[0].u,s.primitives[0].v);
    cv.build(s);
    require(cv.records.empty());
    s.primitives[0]={Shape::Quad,0,{-.8,-.4,-1},{1,0,0},{0,1,3}};
    cv.build(s);
    require(cv.records.empty());
    // A blocked segment must never be certified. Include the projected
    // edges of the sphere, interior receivers and the upper empty slab.
    Scene t;
    t.materials={{Kind::Light,{1,1,1}},{Kind::Diffuse,{.5,.5,.5}}};
    t.primitives={{Shape::Quad,0,{-1,3,-1},{2,0,0},{0,0,2}},
                  {Shape::Quad,1,{-2,0,2},{4,0,0},{0,0,-4}},
                  {Shape::Sphere,1,{0,.5,0},{},{},.5}};
    t.lights={0};
    t.build(); t.segments.build(t);
    require(!t.segments.clear({0,.01,0},{0,3,0},2.99));
    require(t.segments.clear({1.5,1.6,0},{0,3,0},2.06));
    int accepted=0;
    for(int i=0;i<20000;i++) {
        Vec start{3.8*rng.uniform()-1.9,.001+2.4*rng.uniform(),3.8*rng.uniform()-1.9};
        Vec end{rng.uniform()*2-1,3,rng.uniform()*2-1};
        double dist=length(end-start);
        if(!t.segments.clear(start,end,dist)) continue;
        Hit h;
        require(!t.intersect({start,(end-start)/dist,1e-6,dist-2e-5},h,stats,true,true));
        ++accepted;
    }
    require(accepted>10000);
    t.primitives[0].v.y=.1;
    t.segments.build(t);
    require(t.segments.prefix.empty());
    // At depth two, diffuse-to-emitter transport is exactly the single
    // light-sampling estimator. Keeping the MIS factor would attenuate it.
    t.primitives.resize(2);
    t.primitives[0].v.y=0;
    t.build();
    Options opt; opt.maxDepth=2; opt.terminalNee=true;
    for(int k=0;k<256;k++) {
        Rng source(120+k), copy=source;
        copy.uniform();
        double x=2*copy.uniform()-1,z=2*copy.uniform()-1;
        double d2=9+x*x+z*z;
        Stats counter;
        Vec value=trace(t,Ray{{0,1,0},{0,-1,0}},source,opt,counter);
        require(counter.bounce==0 && counter.shadow==1);
        require(std::abs(value.x-18/(pi*d2*d2))<1e-12);
    }
    {
        Scene roof;
        roof.materials={{Kind::Light,{1,1,1}},{Kind::Diffuse,{.5,.5,.5}}};
        roof.primitives={
            {Shape::Quad,0,{-1,3,-1},{2,0,0},{0,0,2}},
            {Shape::Quad,1,{-2,0,2},{4,0,0},{0,0,-4}},
            {Shape::Quad,1,{-2,4,2},{4,0,0},{0,0,-4}}};
        roof.lights={0};
        roof.build();
        roof.segments.build(roof);
        require(!roof.segments.prefix.empty());
        require(roof.segments.clear({0,.01,0},{0,3,0},2.99));
    }
    std::cout<<"Verified 8192 single-sample estimates against analytic area\n";
}
