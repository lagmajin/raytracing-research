#pragma once
#include <cmath>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <vector>

namespace wave_studio {
constexpr unsigned bytes=1024*16;
inline std::vector<float> read(std::filesystem::path scene) {
    std::ifstream file(scene.replace_extension(".wfl"));
    unsigned count;
    std::vector<float> data(4);
    if(!(file>>count>>data[1]>>data[2]) || count==0 || count>255 ||
       !(data[1]>=0 && data[2]>0))
        throw std::runtime_error("invalid Wavefront studio light/lens header");
    data[0]=float(count);
    data.resize(4+count*16);
    for(size_t i=4;i<data.size();++i)
        if(!(file>>data[i]) || !std::isfinite(data[i]))
            throw std::runtime_error("invalid Wavefront studio light record");
    return data;
}
}
