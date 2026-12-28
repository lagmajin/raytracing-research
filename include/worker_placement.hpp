#pragma once
#include <algorithm>
#include <cstdint>
#include <stdexcept>
#include <vector>
#if defined(_WIN64)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#endif

// One logical processor per physical core before any SMT sibling.
// No guesses from CPU number or SMT width on homogeneous machines.
struct WorkerPlacement {
    std::vector<uint64_t> masks;
    std::vector<unsigned> weights;
    int fast=0;
    uint64_t fastMask=0;
    static unsigned currentWeight(uint64_t mask) {
#if defined(_WIN64)
        return (mask & (uint64_t(1)<<GetCurrentProcessorNumber())) ? 2u : 1u;
#else
        return 1u;
#endif
    }
    explicit WorkerPlacement(int workers) {
        if(!workers) return;
#if defined(_WIN64)
        DWORD_PTR allowed=0,system=0;
        if(GetActiveProcessorGroupCount()!=1 ||
           !GetProcessAffinityMask(GetCurrentProcess(),&allowed,&system)) return;
        DWORD bytes=0;
        GetLogicalProcessorInformationEx(RelationProcessorCore,nullptr,&bytes);
        if(!bytes) return;
        std::vector<unsigned char> buffer(bytes);
        using Info=PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX;
        if(!GetLogicalProcessorInformationEx(RelationProcessorCore,
                                            reinterpret_cast<Info>(buffer.data()),&bytes)) return;
        struct Core { DWORD_PTR bits; unsigned rank; };
        std::vector<Core> cores;
        for(DWORD offset=0;offset<bytes;) {
            auto info=reinterpret_cast<Info>(buffer.data()+offset);
            auto& p=info->Processor;
            if(!info->Size || p.GroupCount!=1 || p.GroupMask[0].Group!=0) return;
            auto bits=p.GroupMask[0].Mask & allowed;
            if(bits) cores.push_back({bits,p.EfficiencyClass});
            offset+=info->Size;
        }
        std::stable_sort(cores.begin(),cores.end(),[](Core a,Core b){return a.rank>b.rank;});
        if(cores.empty() || cores.front().rank==cores.back().rank) return;
        for(auto core:cores)
            if(core.rank==cores.front().rank) fastMask|=core.bits;
        for(int round=0;round<64 && int(masks.size())<workers;++round) {
            for(auto& core:cores) {
                if(!core.bits || int(masks.size())==workers) continue;
                masks.push_back(core.bits & (~core.bits+1));
                core.bits &= core.bits-1;
                bool high=core.rank==cores.front().rank;
                fast+=high;
                weights.push_back(high && round==0 ? 2u : 1u);
            }
        }
        if(int(masks.size())!=workers) { masks.clear(); weights.clear(); fast=0; }
#endif
    }
};

class WorkerPin {
#if defined(_WIN64)
    DWORD_PTR original=0;
#endif
public:
    explicit WorkerPin(uint64_t mask) {
#if defined(_WIN64)
        if(mask) {
            original=SetThreadAffinityMask(GetCurrentThread(),mask);
            if(!original) throw std::runtime_error("worker CPU affinity unavailable");
        }
#else
        (void)mask;
#endif
    }
    WorkerPin(const WorkerPin&)=delete;
    WorkerPin& operator=(const WorkerPin&)=delete;
    ~WorkerPin() {
#if defined(_WIN64)
        if(original) SetThreadAffinityMask(GetCurrentThread(),original);
#endif
    }
};
