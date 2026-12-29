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
// Same-session, cooperating local renderers. Never hold the mutex while
// recording commands, loading scene files or encoding the returned image.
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
