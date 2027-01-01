#include <OpenImageDenoise/oidn.h>
#include <windows.h>
#include <psapi.h>
#include <algorithm>
#include <chrono>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

using Clock=std::chrono::steady_clock;
static double ms(Clock::time_point t) {
    return std::chrono::duration<double,std::milli>(Clock::now()-t).count();
}
static void check(OIDNDevice device) {
    const char* message=nullptr;
    if(oidnGetDeviceError(device,&message)!=OIDN_ERROR_NONE)
        throw std::runtime_error(message ? message : "OIDN error");
}
int main(int argc,char** argv) try {
    const bool balanced=argc==8 && std::string(argv[7])=="balanced";
    if(argc!=7 && argc!=10 && !balanced)
        throw std::runtime_error("usage: oidn_probe input.raw output.raw width height threads|cuda repeats [balanced | albedo.raw normal.raw cleanAux]");
    const bool gpu=std::string(argv[5])=="cuda";
    if(gpu && argc==10) throw std::runtime_error("CUDA probe accepts color only");
    int w=std::stoi(argv[3]), h=std::stoi(argv[4]), threads=gpu ? 1 : std::stoi(argv[5]), repeats=std::stoi(argv[6]);
    if(w<1 || h<1 || threads<1 || repeats<1) throw std::runtime_error("invalid dimensions or repeats");
    std::vector<float> input(size_t(w)*h*3), output(input.size());
    std::ifstream in(argv[1],std::ios::binary);
    in.read(reinterpret_cast<char*>(input.data()),std::streamsize(input.size()*sizeof(float)));
    if(in.gcount()!=std::streamsize(input.size()*sizeof(float))) throw std::runtime_error("bad input");
    std::vector<float> albedo,normal;
    if(argc==10) {
        auto read=[&](const char* path,std::vector<float>& dst) {
            dst.resize(input.size());
            std::ifstream f(path,std::ios::binary);
            f.read(reinterpret_cast<char*>(dst.data()),std::streamsize(dst.size()*sizeof(float)));
            if(f.gcount()!=std::streamsize(dst.size()*sizeof(float))) throw std::runtime_error("bad guide");
        };
        read(argv[7],albedo); read(argv[8],normal);
    }
    auto t=Clock::now();
    OIDNDevice device=oidnNewDevice(gpu ? OIDN_DEVICE_TYPE_CUDA : OIDN_DEVICE_TYPE_CPU);
    if(!device) { check(nullptr); throw std::runtime_error("no OIDN device"); }
    if(!gpu) {
        oidnSetDeviceInt(device,"numThreads",threads);
        oidnSetDeviceBool(device,"setAffinity",false);
    }
    oidnCommitDevice(device); check(device);
    double deviceMs=ms(t);
    t=Clock::now();
    OIDNFilter filter=oidnNewFilter(device,"RT"); check(device);
    const size_t bytes=input.size()*sizeof(float);
    OIDNBuffer source=nullptr, target=nullptr;
    if(gpu) {
        source=oidnNewBufferWithStorage(device,bytes,OIDN_STORAGE_DEVICE); check(device);
        target=oidnNewBufferWithStorage(device,bytes,OIDN_STORAGE_DEVICE); check(device);
        oidnSetFilterImage(filter,"color",source,OIDN_FORMAT_FLOAT3,w,h,0,0,0);
        oidnSetFilterImage(filter,"output",target,OIDN_FORMAT_FLOAT3,w,h,0,0,0);
    } else {
        oidnSetSharedFilterImage(filter,"color",input.data(),OIDN_FORMAT_FLOAT3,w,h,0,0,0);
        oidnSetSharedFilterImage(filter,"output",output.data(),OIDN_FORMAT_FLOAT3,w,h,0,0,0);
    }
    oidnSetFilterBool(filter,"hdr",true);
    if(balanced) oidnSetFilterInt(filter,"quality",OIDN_QUALITY_BALANCED);
    if(argc==10) {
        oidnSetSharedFilterImage(filter,"albedo",albedo.data(),OIDN_FORMAT_FLOAT3,w,h,0,0,0);
        oidnSetSharedFilterImage(filter,"normal",normal.data(),OIDN_FORMAT_FLOAT3,w,h,0,0,0);
        oidnSetFilterBool(filter,"cleanAux",std::stoi(argv[9])!=0);
    }
    oidnCommitFilter(filter); check(device);
    double filterMs=ms(t);
    auto execute=[&]() {
        auto start=Clock::now();
        if(gpu) oidnWriteBuffer(source,0,bytes,input.data());
        oidnExecuteFilter(filter);
        if(gpu) oidnReadBuffer(target,0,bytes,output.data());
        check(device);
        return ms(start);
    };
    double firstMs=execute();
    std::vector<double> times;
    for(int i=0;i<repeats;++i) times.push_back(execute());
    PROCESS_MEMORY_COUNTERS mem{};
    GetProcessMemoryInfo(GetCurrentProcess(),&mem,sizeof(mem));
    oidnReleaseFilter(filter);
    if(source) oidnReleaseBuffer(source);
    if(target) oidnReleaseBuffer(target);
    oidnReleaseDevice(device);
    std::ofstream out(argv[2],std::ios::binary);
    out.write(reinterpret_cast<const char*>(output.data()),std::streamsize(output.size()*sizeof(float)));
    if(!out) throw std::runtime_error("output failed");
    std::cout<<"{\"device_ms\":"<<deviceMs<<",\"filter_ms\":"<<filterMs
             <<",\"first_ms\":"<<firstMs<<",\"peak_working_set_bytes\":"<<mem.PeakWorkingSetSize
             <<",\"resident_ms\":[";
    for(size_t i=0;i<times.size();++i) std::cout<<(i ? "," : "")<<times[i];
    std::cout<<"]}\n";
    return 0;
} catch(const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }
