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
    // Back faces and mixed-sign camera depths must never create a control.
    std::swap(s.primitives[0].u,s.primitives[0].v);
    cv.build(s);
    require(cv.records.empty());
    s.primitives[0]={Shape::Quad,0,{-.8,-.4,-1},{1,0,0},{0,1,3}};
    cv.build(s);
    require(cv.records.empty());
    std::cout<<"Verified 8192 single-sample estimates against analytic area\n";
}
