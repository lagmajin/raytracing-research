#pragma once
#include <cmath>
#include <initializer_list>
#include <cstdint>

namespace rt::transport_budget {
// Marginal costs in ms per sample. Variance proxies are per single sample.
// The calibrated floor is mandatory even if a pilot missed a rare contribution.
struct Profile {
    double directVariance, indirectVariance, directCost, indirectCost;
};
struct Counts { unsigned direct=4, indirect=4; };

inline Counts allocate(const Profile& p) {
    for (double v : {p.directVariance,p.indirectVariance,p.directCost,p.indirectCost})
        if (!(v>0 && std::isfinite(v))) return {};
    Counts best{};
    double score=(p.directVariance+p.indirectVariance)/4;
    for (unsigned i=2;i<=16;++i) for (unsigned j=1;j<=8;++j) {
        if (p.directCost*(double(i)-4)+p.indirectCost*(double(j)-4)>0) continue;
        double candidate=p.directVariance/i+p.indirectVariance/j;
        if (candidate<score) {
            best={i,j};
            score=candidate;
        }
    }
    return best;
}

// Re-evaluate on scene/light/geometry revision and camera state changes.
// Do not spend a noisy pilot's projected gain without independent validation.
struct Evidence {
    std::uint64_t revision;
    double gpuMs, motionMs, mse;
};
inline bool accept(std::uint64_t revision,const Evidence& baseline,const Evidence& candidate) {
    if (revision!=baseline.revision || revision!=candidate.revision) return false;
    for (auto e : {baseline,candidate})
        if (!(e.gpuMs>0 && e.motionMs>0 && e.mse>=0 && std::isfinite(e.gpuMs) &&
              std::isfinite(e.motionMs) && std::isfinite(e.mse))) return false;
    return candidate.mse<=baseline.mse && candidate.gpuMs<baseline.gpuMs &&
           candidate.motionMs<=baseline.motionMs;
}
}
