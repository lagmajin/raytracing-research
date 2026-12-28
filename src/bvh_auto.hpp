#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <vector>

namespace rt {
struct BranchTrial {
    std::array<double,4> simd{},masked{};
    int tiles=0,wins=0;
    bool equal=true;
    double ratio=1, elapsed=0,build=0;

    bool choose() {
        std::array<double,4> ratios{};
        wins=0;
        for(int i=0;i<4;++i) {
            if(!(simd[i]>0 && masked[i]>0 && std::isfinite(simd[i]) && std::isfinite(masked[i])))
                return false;
            wins+=masked[i]<simd[i];
            ratios[i]=masked[i]/simd[i];
        }
        std::sort(ratios.begin(),ratios.end());
        ratio=(ratios[1]+ratios[2])*.5;
        return equal && wins>=3 && ratio<.97;
    }
};

// Deterministic stratification over the flattened tile list. Different
// positions within the strata avoid picking the same columns on each row.
inline std::vector<int> branchProbes(int count,int tileArea) {
    int n=std::min(count/8,std::max(1,24576/tileArea));
    std::vector<int> ids;
    for(int i=0;i<n;++i) {
        int begin=int(int64_t(i)*count/n),end=int(int64_t(i+1)*count/n);
        ids.push_back(begin+int((uint64_t(uint32_t(i+1)*2654435761u)*(end-begin))>>32));
    }
    return ids;
}
} // namespace rt
