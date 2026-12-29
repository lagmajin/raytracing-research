#pragma once
#include <chrono>
#include <cstdlib>
#include <iostream>
#include <stdexcept>
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

namespace wave_studio {
// Read immediately before recording, after host scene setup. The optional
// Windows NVML C ABI is resolved from System32 only, with no SDK dependency.
inline int studioLoad() {
#ifdef _WIN32
    HMODULE lib=LoadLibraryExW(L"nvml.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
    if(!lib) return -1;
    struct Rates { unsigned gpu,memory; } rates{};
    auto init=reinterpret_cast<int(*)()>(GetProcAddress(lib,"nvmlInit_v2"));
    auto stop=reinterpret_cast<int(*)()>(GetProcAddress(lib,"nvmlShutdown"));
    auto count=reinterpret_cast<int(*)(unsigned*)>(GetProcAddress(lib,"nvmlDeviceGetCount_v2"));
    auto get=reinterpret_cast<int(*)(unsigned,void**)>(GetProcAddress(lib,"nvmlDeviceGetHandleByIndex_v2"));
    auto read=reinterpret_cast<int(*)(void*,Rates*)>(GetProcAddress(lib,"nvmlDeviceGetUtilizationRates"));
    int load=-1;
    if(init && stop && count && get && read && init()==0) {
        unsigned n=0;
        void* device=nullptr;
        if(count(&n)==0 && n==1 && get(0,&device)==0 && read(device,&rates)==0 && rates.gpu<=100)
            load=int(rates.gpu);
        stop();
    }
    FreeLibrary(lib);
    return load;
#else
    return -1;
#endif
}

// Only hold the mutex around submission and completion.
struct Slice {
    unsigned frames=0;
#ifdef _WIN32
    HANDLE mutex=nullptr;
#endif
    explicit Slice(bool eligible) {
        auto value=std::getenv("RT_STUDIO_SLICE");
        if(!value || !eligible) return;
        char* end=nullptr;
        auto n=std::strtol(value,&end,10);
        if(*end || n<1 || n>64 || std::getenv("RT_STUDIO_FLOW") || std::getenv("RT_STUDIO_PACE"))
            throw std::runtime_error("RT_STUDIO_SLICE requires 1..64 frames without FLOW or PACE");
#ifdef _WIN32
        mutex=CreateMutexW(nullptr,FALSE,L"Local\\RaytracingResearch.Studio.Submit.v1");
        if(!mutex) throw std::runtime_error("studio mutex creation failed");
        frames=unsigned(n);
#else
        throw std::runtime_error("studio slice requires Windows");
#endif
    }
    Slice(const Slice&)=delete;
    ~Slice() {
#ifdef _WIN32
        if(mutex) CloseHandle(mutex);
#endif
    }
    template<class F> void submit(F execute) {
#ifdef _WIN32
        if(mutex) {
            auto start=std::chrono::steady_clock::now();
            auto state=WaitForSingleObject(mutex,90000);
            if(state!=WAIT_OBJECT_0 && state!=WAIT_ABANDONED)
                throw std::runtime_error("studio submission gate unavailable");
            auto wait=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();
            try { execute(); }
            catch(...) { ReleaseMutex(mutex); throw; }
            ReleaseMutex(mutex);
            std::cerr<<"studio_slice_wait_ms="<<wait<<" frames="<<frames<<"\n";
            return;
        }
#endif
        execute();
    }
};
}
