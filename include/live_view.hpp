#pragma once
#include "rt.hpp"
#include <iostream>
#include <sstream>

namespace rt {
// Commands use absolute offsets from the loaded pose, avoiding drift.
struct LiveView {
    Vec offset{};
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
            if((op=="view" || op=="step" || op=="trace") && input>>v.x>>v.y>>v.z &&
               !(input>>extra) && std::max({std::abs(v.x),std::abs(v.y),std::abs(v.z)})<1e12 &&
               std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z)) {
                offset=v;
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
