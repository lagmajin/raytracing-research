#pragma once
#include "rt.hpp"
#include <iostream>
#include <sstream>

namespace rt {
// Commands use absolute offsets from the loaded pose, avoiding drift.
struct LiveView {
    Vec offset{};
    double yaw=0,pitch=0;
    Vec direction(Vec f,Vec r,Vec u) const {
        return (f*std::cos(yaw)+r*std::sin(yaw))*std::cos(pitch)+u*std::sin(pitch);
    }
    bool save=false,readback=true;
    bool next() {
        std::cout<<"view_ready"<<std::endl;
        std::string line;
        while(std::getline(std::cin,line)) {
            std::istringstream input(line);
            std::string op,extra;
            input>>op;
            if(op=="quit") return false;
            Vec v{};
            double y=0,p=0;
            bool pose=op=="rotate" || op=="rotate-step" || op=="rotate-trace";
            if(pose) {
                if(!(input>>y>>p) || !std::isfinite(y) || !std::isfinite(p) || std::abs(p)>=1.55) {
                    std::cout<<"view_error invalid yaw/pitch in radians"<<std::endl;
                    continue;
                }
                op=op=="rotate"?"view":op=="rotate-step"?"step":"trace";
            }
            if((op=="view" || op=="step" || op=="trace") && input>>v.x>>v.y>>v.z &&
               !(input>>extra) && std::max({std::abs(v.x),std::abs(v.y),std::abs(v.z)})<1e12 &&
               std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z)) {
                offset=v; yaw=y; pitch=p;
                save=op=="view";
                readback=op!="trace";
                return true;
            }
            std::cout<<"view_error expected view|step|trace x y z or quit"<<std::endl;
        }
        return false;
    }
};
}
