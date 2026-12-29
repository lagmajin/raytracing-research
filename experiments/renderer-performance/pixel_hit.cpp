#include "rt.hpp"
#include <cstdlib>
#include <iostream>

int main(int argc,char** argv) {
    if(argc!=4) return 2;
    rt::Scene scene; scene.load(argv[1]); scene.build();
    int x=std::atoi(argv[2]),y=std::atoi(argv[3]);
    if(x<0 || y<0 || x>=scene.width || y>=scene.height) return 2;
    auto camera=rt::makeCameraFrame(scene);
    for(double dy:{.125,.375,.625,.875}) for(double dx:{.125,.375,.625,.875}) {
        rt::Hit hit; rt::Stats stats{};
        if(scene.intersect(rt::cameraRay(camera,x+dx,y+dy),hit,stats)) {
            const auto& primitive=scene.primitives.at(hit.primitive);
            const auto& material=scene.materials.at(primitive.material);
            std::cout<<dx<<" "<<dy<<" primitive="<<hit.primitive<<" material="<<primitive.material
                     <<" kind="<<int(material.kind)<<" color="<<material.color.x<<","<<material.color.y<<","<<material.color.z
                     <<" distance="<<hit.t<<"\n";
        } else std::cout<<dx<<" "<<dy<<" miss\n";
    }
}
