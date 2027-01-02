#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include "../include/transport_aov.h"
#include "../include/ray_lod.hpp"
#include <windows.h>
#include <d3d12.h>
#include <d3d12sdklayers.h>
#include <dxgi1_6.h>
#ifdef RT_MATERIAL_SER_SDK
extern "C" {
__declspec(dllexport) extern const UINT D3D12SDKVersion=RT_MATERIAL_SER_SDK;
__declspec(dllexport) extern const char* D3D12SDKPath=".\\D3D12\\";
}
#endif
#include <wrl/client.h>
#ifdef RT_PIX_EVENTS
#include <pix3.h>
#endif
#include "rt.hpp"
#include "wave_studio.hpp"
#include "gi_file.hpp"
#include "scene_features.hpp"
#include "pipeline_store.hpp"
#include "scene_upload.hpp"
#include "shadow_eight.hpp"
#include "live_view.hpp"
#include "cloth_slots.hpp"
#include "image_region.hpp"
#include "environment_distribution.hpp"
#include "camera2d.h"
#include "emitter_cv.hpp"
#include "sample_budget.hpp"
#include "spectral_cli.hpp"
#include "dxr_geometry.hpp"
#include <chrono>
#include <random>
#include "../include/room_beams.hpp"
#include "../include/room_connections.hpp"
#include <future>
#ifdef RT_PARALLEL_READBACK
#include <oneapi/tbb/parallel_for.h>
#endif

template<class F> static void forReadbackPixels(size_t count,F f) {
#ifdef RT_PARALLEL_READBACK
    oneapi::tbb::parallel_for(oneapi::tbb::blocked_range<size_t>(0,count,8192),[&](const auto& range) {
        for(size_t i=range.begin();i<range.end();++i) f(i);
    });
#else
    for(size_t i=0;i<count;++i) f(i);
#endif
}
#include <unordered_set>
#include <string_view>
#include <array>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <vector>

using Microsoft::WRL::ComPtr;
#ifdef RT_LIVE_NRD
#include "dxr_relax.hpp"
#endif
using namespace rt;

static void check(HRESULT hr,const char* operation) {
    if(FAILED(hr)) {
        std::ostringstream s; s<<operation<<" failed: 0x"<<std::hex<<uint32_t(hr);
        throw std::runtime_error(s.str());
    }
}
struct GMaterial { float color[3]; uint32_t kind; float ior, alpha, invLoss; uint32_t reduced; float coeff[8]; float uvScale[2],uvOffset[2]; uint32_t textureLayer,spectralColumn,pad[2]; };
struct GSpectralStep { float ratio[3]; uint32_t next; };
struct GSpectralPair { float first[3]; uint32_t next; float second[3]; uint32_t pad; };
static_assert(sizeof(GSpectralStep)==16 && sizeof(GSpectralPair)==32);
struct GQuad { float p[3]; uint32_t material; float u[3]; uint32_t pad0; float v[3]; uint32_t pad1; float uv0[2],uvU[2],uvV[2]; float n0[3],nU[3],nV[3]; };
struct GSphere { float p[3],radius; uint32_t material,pad[3]; };
struct GLinkRecord { uint32_t receive[2],shadow[2],light[2]; };
static_assert(sizeof(GLinkRecord)==24);
// Estimate how much of the scene each sampled cluster spans, before paying for a sort.
static double clusterSpan(const std::vector<float>& vertices) {
    const size_t count=vertices.size()/18, clusters=(count+41)/42;
    const size_t samples=std::min<size_t>(128,clusters);
    Box scene;
    double total=0;
    for(size_t i=0;i<samples;++i) {
        size_t first=(i*clusters/samples)*42;
        Box local;
        for(size_t j=18*first;j<18*std::min(count,first+42);j+=3)
            local.add(Vec{vertices[j],vertices[j+1],vertices[j+2]});
        scene.add(local.lo); scene.add(local.hi);
        total+=length(local.hi-local.lo);
    }
    double span=length(scene.hi-scene.lo);
    return span>0 ? total/(samples*span) : 0;
}

// Move complete two-triangle records, retaining the original light sampling order.
static void mortonOrder(std::vector<float>& vertices,std::vector<uint32_t>& lights,
                        std::vector<GQuad>& quads,std::vector<uint32_t>& sourcePrimitives) {
    std::vector<Vec> centers;
    Box bounds;
    for(size_t j=0;j<quads.size();++j) {
        const float* v=vertices.data()+18*j;
        Box box;
        for(int k=0;k<18;k+=3) box.add(Vec{v[k],v[k+1],v[k+2]});
        Vec center=(box.lo+box.hi)*.5;
        centers.push_back(center);
        bounds.add(center);
    }
    std::vector<std::pair<UINT,UINT>> keys;
    for(UINT j=0;j<centers.size();++j) {
        UINT code=0;
        for(int axis=0;axis<3;++axis) {
            double span=bounds.hi[axis]-bounds.lo[axis];
            UINT q=span>0 ? UINT(1023*(centers[j][axis]-bounds.lo[axis])/span) : 0;
            for(int bit=0;bit<10;++bit) code|=((q>>bit)&1u)<<(3*bit+axis);
        }
        keys.emplace_back(code,j);
    }
    std::sort(keys.begin(),keys.end());
    std::vector<UINT> remap(keys.size());
    auto src=vertices;
    auto records=quads;
    auto sourceRecords=sourcePrimitives;
    for(UINT j=0;j<keys.size();++j) {
        UINT i=keys[j].second;
        remap[i]=j;
        quads[j]=records[i];
        sourcePrimitives[j]=sourceRecords[i];
        std::copy_n(src.data()+18*i,18,vertices.data()+18*j);
    }
    for(auto& id:lights) id=remap[id];
}

struct alignas(16) Params {
    float eye[4],forward[4],right[4],up[4];
    uint32_t dimensions[4];
    float lens[4];
    uint32_t control[4];
    float intensity[4];
    uint32_t group[4], temporal[4];
};
static_assert(sizeof(GMaterial)==96 && sizeof(GQuad)==108 && sizeof(GSphere)==32 && sizeof(Params)==160);
static void store3(float* dest,Vec v) { dest[0]=float(v.x); dest[1]=float(v.y); dest[2]=float(v.z); }
static std::string jsonQuote(const std::string& input) {
    std::ostringstream out; out<<'"';
    for(unsigned char c:input) {
        if(c=='"' || c=='\\') out<<'\\'<<char(c);
        else if(c<0x20) out<<"\\u00"<<std::hex<<std::setw(2)<<std::setfill('0')<<unsigned(c)<<std::dec;
        else out<<char(c);
    }
    out<<'"'; return out.str();
}
static void writeIdsLittleEndian(const std::string& path,const std::vector<uint32_t>& ids) {
    std::ofstream out(path,std::ios::binary);
    if(!out) throw std::runtime_error("cannot write ID AOV "+path);
    std::array<unsigned char,4*4096> bytes{};
    for(size_t first=0;first<ids.size();first+=4096) {
        size_t count=std::min<size_t>(4096,ids.size()-first);
        for(size_t i=0;i<count;++i) {
            uint32_t value=ids[first+i];
            bytes[4*i]=static_cast<unsigned char>(value);
            bytes[4*i+1]=static_cast<unsigned char>(value>>8);
            bytes[4*i+2]=static_cast<unsigned char>(value>>16);
            bytes[4*i+3]=static_cast<unsigned char>(value>>24);
        }
        out.write(reinterpret_cast<const char*>(bytes.data()),std::streamsize(count*4));
    }
    if(!out) throw std::runtime_error("failed writing ID AOV "+path);
}
static uint32_t readFloatBits(const float* value) {
    uint32_t bits=0;
    std::memcpy(&bits,value,sizeof(bits));
    return bits;
}

static const char* tierLabel(int tier) {
    switch(tier) {
    case 10: return "1.0";
    case 11: return "1.1";
    case 12: return "1.2";
    case 20: return "2.0";
    default: return "unsupported";
    }
}

struct Device {
    ComPtr<ID3D12Device5> device;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12GraphicsCommandList4> list;
    std::vector<ComPtr<ID3D12Resource>> resources;
    bool retireBuildScratch=false;
    std::vector<size_t> buildScratchSlots;
    std::string adapterName;
    uint64_t driverVersion=0, adapterId=0;
    bool ommSupported=false;
    int raytracingTier=0;

    ComPtr<ID3D12InfoQueue> debugQueue;
    void reportValidation() {
        if(!debugQueue) return;
        UINT64 warnings=0, errors=0;
        for(UINT64 i=0;i<debugQueue->GetNumStoredMessagesAllowedByRetrievalFilter();++i) {
            SIZE_T length=0;
            check(debugQueue->GetMessage(i,nullptr,&length),"debug message length");
            std::vector<char> bytes(length);
            auto message=reinterpret_cast<D3D12_MESSAGE*>(bytes.data());
            check(debugQueue->GetMessage(i,message,&length),"debug message");
            if(message->Severity>D3D12_MESSAGE_SEVERITY_WARNING) continue;
            if(message->Severity==D3D12_MESSAGE_SEVERITY_WARNING) ++warnings;
            else ++errors;
            std::cerr<<"validation["<<message->ID<<"] "<<message->pDescription<<"\n";
        }
        std::cout<<" warnings="<<warnings<<" errors="<<errors;
        debugQueue->ClearStoredMessages();
    }

    explicit Device(bool requireOmm=false,int requiredTier=0,int adapterIndex=-1) {
        rt::StartupStage stage{"device"};
        ComPtr<ID3D12Debug> debug;
        if(std::getenv("RT_STUDIO_VALIDATE")) {
            check(D3D12GetDebugInterface(IID_PPV_ARGS(&debug)),"D3D12 debug layer");
            debug->EnableDebugLayer();
        }
        ComPtr<IDXGIFactory6> factory;
        check(CreateDXGIFactory2(0,IID_PPV_ARGS(&factory)),"CreateDXGIFactory2");
        for(UINT i=0;;++i) {
            ComPtr<IDXGIAdapter1> adapter;
            if(factory->EnumAdapterByGpuPreference(i,DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE,
                                                   IID_PPV_ARGS(&adapter))==DXGI_ERROR_NOT_FOUND) break;
            if(adapterIndex>=0 && int(i)!=adapterIndex) continue;
            DXGI_ADAPTER_DESC1 desc{}; check(adapter->GetDesc1(&desc),"GetDesc1");
            if(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) continue;
            ComPtr<ID3D12Device5> candidate;
            if(FAILED(D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_12_1,IID_PPV_ARGS(&candidate)))) continue;
            D3D12_FEATURE_DATA_D3D12_OPTIONS5 options{};
            if(FAILED(candidate->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS5,&options,sizeof(options))) ||
               options.RaytracingTier<D3D12_RAYTRACING_TIER_1_1) continue;
            const int minimumTier=std::max(11,requiredTier>=20?12:requiredTier);
            if(static_cast<int>(options.RaytracingTier)<minimumTier) continue;
#ifdef RT_OMM_DXR
            bool candidateOmm=options.RaytracingTier>=D3D12_RAYTRACING_TIER_1_2;
            if(requireOmm && !candidateOmm) continue;
            ommSupported=candidateOmm;
#else
            if(requireOmm) continue;
#endif
            device=candidate;
            if(debug) check(device.As(&debugQueue),"D3D12 info queue");
            if(std::getenv("RT_STUDIO_TIMING") || std::getenv("RT_AS_PACK")) adapter.As(&budgetAdapter);
            LARGE_INTEGER version{};
            if(SUCCEEDED(adapter->CheckInterfaceSupport(__uuidof(IDXGIDevice),&version)))
                driverVersion=uint64_t(version.QuadPart);
            adapterId=(uint64_t(desc.VendorId)<<32)|desc.DeviceId;
            raytracingTier=static_cast<int>(options.RaytracingTier);
            int size=WideCharToMultiByte(CP_UTF8,0,desc.Description,-1,nullptr,0,nullptr,nullptr);
            if(size>1) {
                std::vector<char> name(size);
                WideCharToMultiByte(CP_UTF8,0,desc.Description,-1,name.data(),size,nullptr,nullptr);
                adapterName=name.data();
            }
            break;
        }
        if(!device) {
            if(requireOmm) throw std::runtime_error("No hardware adapter with DXR 1.2 OMM support");
            if(requiredTier>=20) throw std::runtime_error("No hardware adapter with DXR 2.0 support (minimum DXR tier 1.2 required)");
            if(requiredTier>=12) throw std::runtime_error("No hardware adapter with required DXR tier 1.2");
            throw std::runtime_error("No hardware adapter with DXR 1.1");
        }
        D3D12_COMMAND_QUEUE_DESC q{}; q.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;
        check(device->CreateCommandQueue(&q,IID_PPV_ARGS(&queue)),"CreateCommandQueue");
        check(device->CreateCommandAllocator(q.Type,IID_PPV_ARGS(&allocator)),"CreateCommandAllocator");
        ComPtr<ID3D12GraphicsCommandList> base;
        check(device->CreateCommandList(0,q.Type,allocator.Get(),nullptr,IID_PPV_ARGS(&base)),"CreateCommandList");
        check(base.As(&list),"Query ID3D12GraphicsCommandList4");
    }
    ComPtr<ID3D12Resource> buffer(uint64_t bytes,D3D12_HEAP_TYPE heap,
                                  D3D12_RESOURCE_STATES state,D3D12_RESOURCE_FLAGS flags=D3D12_RESOURCE_FLAG_NONE,
                                  D3D12_HEAP_FLAGS heapFlags=D3D12_HEAP_FLAG_NONE) {
        D3D12_HEAP_PROPERTIES hp{}; hp.Type=heap; hp.CreationNodeMask=hp.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC desc{};
        desc.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER; desc.Width=std::max<uint64_t>(bytes,4);
        desc.Height=1; desc.DepthOrArraySize=1; desc.MipLevels=1; desc.SampleDesc.Count=1;
        desc.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR; desc.Flags=flags;
        ComPtr<ID3D12Resource> r;
        // Buffers on default heaps promote from COMMON on first copy/UAV use.
        // Preserve the required creation states for acceleration structures
        // and fixed-state upload and readback heaps.
        if(heap==D3D12_HEAP_TYPE_DEFAULT && (state==D3D12_RESOURCE_STATE_COPY_DEST ||
                                            state==D3D12_RESOURCE_STATE_UNORDERED_ACCESS))
            state=D3D12_RESOURCE_STATE_COMMON;
        check(device->CreateCommittedResource(&hp,heapFlags,&desc,state,nullptr,IID_PPV_ARGS(&r)),
              "CreateCommittedResource");
        resources.push_back(r); return r;
    }
    ComPtr<ID3D12Resource> upload(const void* data,size_t bytes) {
        static const uint8_t zero[64]{};
        if(!bytes) { data=zero; bytes=sizeof(zero); }
        auto r=buffer(bytes,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        void* p=nullptr; D3D12_RANGE noRead{0,0};
        check(r->Map(0,&noRead,&p),"Map upload"); std::memcpy(p,data,bytes); r->Unmap(0,nullptr);
        return r;
    }
    template<class T> ComPtr<ID3D12Resource> upload(const std::vector<T>& v) {
        return upload(v.data(),v.size()*sizeof(T));
    }
    void uavBarrier(ID3D12Resource* resource=nullptr) {
        D3D12_RESOURCE_BARRIER b{}; b.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV; b.UAV.pResource=resource;
        list->ResourceBarrier(1,&b);
    }
    ComPtr<ID3D12Resource> buildAS(const D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS& inputs) {
        D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO info{};
        device->GetRaytracingAccelerationStructurePrebuildInfo(&inputs,&info);
        if(!info.ResultDataMaxSizeInBytes || !info.ScratchDataSizeInBytes) throw std::runtime_error("Invalid AS size");
        auto dst=buffer(info.ResultDataMaxSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto scratch=buffer(info.ScratchDataSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        if(retireBuildScratch) buildScratchSlots.push_back(resources.size()-1);
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_DESC build{};
        build.Inputs=inputs; build.DestAccelerationStructureData=dst->GetGPUVirtualAddress();
        build.ScratchAccelerationStructureData=scratch->GetGPUVirtualAddress();
#ifdef RT_PIX_EVENTS
        PIXBeginEvent(list.Get(),PIX_COLOR_DEFAULT,
            inputs.Type==D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL ? "TLAS build" : "BLAS build");
#endif
        list->BuildRaytracingAccelerationStructure(&build,0,nullptr); uavBarrier(dst.Get());
#ifdef RT_PIX_EVENTS
        PIXEndEvent(list.Get());
#endif
        return dst;
    }
    ComPtr<ID3D12Fence> fence;
    HANDLE event=nullptr;
    ComPtr<IDXGIAdapter3> budgetAdapter;
    void budget(const char* phase) {
        if(!budgetAdapter) return;
        DXGI_QUERY_VIDEO_MEMORY_INFO local{},shared{};
        if(SUCCEEDED(budgetAdapter->QueryVideoMemoryInfo(0,DXGI_MEMORY_SEGMENT_GROUP_LOCAL,&local)) &&
           SUCCEEDED(budgetAdapter->QueryVideoMemoryInfo(0,DXGI_MEMORY_SEGMENT_GROUP_NON_LOCAL,&shared)))
            std::cerr<<"studio_budget="<<phase<<" local="<<local.CurrentUsage<<" limit="<<local.Budget
                     <<" shared="<<shared.CurrentUsage<<" shared_limit="<<shared.Budget<<"\n";
    }
    UINT64 fenceValue=0;
    ~Device() { if(event) CloseHandle(event); }
    void submit(double* waitMs=nullptr,ID3D12CommandQueue* transfer=nullptr,ID3D12CommandList* copy=nullptr,bool defer=false) {
        if(!fence) check(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"CreateFence");
        if(!event) event=CreateEventW(nullptr,FALSE,FALSE,nullptr);
        if(!event) throw std::runtime_error("CreateEvent failed");
        budget("submit");
        check(list->Close(),"Close command list");
        ID3D12CommandList* lists[]={list.Get()}; queue->ExecuteCommandLists(1,lists);
        ++fenceValue;
        check(queue->Signal(fence.Get(),fenceValue),"Signal");
        if(transfer) {
            check(transfer->Wait(fence.Get(),fenceValue),"Copy queue wait");
            transfer->ExecuteCommandLists(1,&copy);
            check(transfer->Signal(fence.Get(),++fenceValue),"Copy queue signal");
        }
        if(!defer) finishBatch(waitMs);
    }
    void finishBatch(double* waitMs=nullptr,UINT64 target=0) {
        if(!target) target=fenceValue;
        check(fence->SetEventOnCompletion(target,event),"SetEventOnCompletion");
        const bool profile=std::getenv("RT_STUDIO_TIMING")!=nullptr;
        auto cpu=[] {
            FILETIME start,end,k,u;
            if(!GetThreadTimes(GetCurrentThread(),&start,&end,&k,&u)) return 0ull;
            auto value=[](FILETIME t){return (uint64_t(t.dwHighDateTime)<<32)|t.dwLowDateTime;};
            return value(k)+value(u);
        };
        auto before=profile ? cpu() : 0;
        auto waitStart=std::chrono::steady_clock::now();
        DWORD wait=WaitForSingleObject(event,profile ? 250 : 120000);
        while(wait==WAIT_TIMEOUT && profile && rt::pso::elapsed(waitStart)<120000) {
            budget("pending");
            wait=WaitForSingleObject(event,250);
        }
        budget("complete");
        if(waitMs) *waitMs=std::chrono::duration<double,std::milli>(
            std::chrono::steady_clock::now()-waitStart).count();
        if(profile) std::cerr<<"studio_wait_ms="<<rt::pso::elapsed(waitStart)
            <<" thread_ms="<<double(cpu()-before)*.0001<<" fence="<<target<<"\n";
        if(wait!=WAIT_OBJECT_0) {
            check(device->GetDeviceRemovedReason(),"Device removed");
            throw std::runtime_error("GPU wait timed out");
        }
    }
};
#ifdef RT_AGILITY_PREVIEW
static std::vector<char> loadComputeBinary(const std::string& file);
#include "dxr2_cluster.hpp"
#include "dxr2_ptlas.hpp"
#endif
#include "dxr_studio_blas.inl"
static std::vector<char> loadComputeBinary(const std::string& file) {
    std::ifstream f(file,std::ios::binary|std::ios::ate);
    if(!f) throw std::runtime_error("Cannot open compiled shader");
    auto size=f.tellg(); if(size<=0) throw std::runtime_error("Empty shader");
    std::vector<char> bytes(static_cast<size_t>(size)); f.seekg(0); f.read(bytes.data(),size);
    if(!f) throw std::runtime_error("Cannot read shader");
    return bytes;
}
#include "studio_graph.hpp"
static bool projectedShadows=false, transportPolicy=false;
static std::vector<char> readShader(bool clustered,bool raygen,bool volume,bool fast,int formula=0,int probe=0,int lanes=1,bool filter=false,bool noStats=false,bool noShadowTraversal=false,bool ris=false,bool spatial=false,bool merge=false,bool temporalEntry=false,bool checker=false,bool omm=false,bool alphaCutout=false,bool ommAlpha=false,const SpectralInput* spectrum=nullptr,bool stochasticAlbedo=false,bool stochasticNormal=false,bool linked=false,bool lightMix=false,bool environmentNee=false,bool denoiseAov=false,bool uniformVolume=false,bool staticGI=false,const char* profile="",bool* localCloth=nullptr) {
    const char* path = volume ? RT_VOLUME_SHADER_PATH : fast ? RT_SPECIAL_SHADER_PATH : RT_DXR_SHADER_PATH;
#ifdef RT_AGILITY_PREVIEW
    if(raygen) path=RT_SER_SHADER_PATH;
    if (clustered) path = RT_CLUSTER_SHADER_PATH;
#else
    (void)clustered; (void)raygen;
#endif
#ifdef RT_OMM_DXR
    if(ommAlpha) path=RT_OMM_ALPHA_SHADER_PATH;
    else if(omm) path=RT_OMM_SHADER_PATH;
#else
    (void)omm; (void)ommAlpha;
#endif
    if(alphaCutout && !linked && !lightMix && !environmentNee && !denoiseAov) path=RT_ALPHA_SHADER_PATH;
    std::string file=filter?RT_FILTER_PATH:path;
#ifdef RT_AGILITY_PREVIEW
    if(clustered && objectPositions) file+=".positions";
    if(clustered && clasTriangles) file+=".tri";
    if(clustered && clasOrder) {
        if(!packetVariant.empty()) file+=packetVariant;
        else if(glassFit) file+=".glass";
        else if(blockerPolicy) file+=blockerPolicy==2 ? ".srdh" : ".recent";
        else if(crossTile) file+=crossTile==1 ? ".cross" : ".predict";
        else file+=materialOrder ? ".material" : ".order";
    }
    if(clustered && clasStf) file+=".stf";
#endif
    if(spatial) file+=temporalEntry ? ".spatial.temporal" : merge ? ".spatial.merge" : ".spatial.nostats";
    else {
        if(ris) file+=".ris";
        if(noStats) file+=".nostats";
    }
    if(noShadowTraversal) file+=".noshadow";
    if(lanes!=1) file+=".lanes"+std::to_string(lanes);
    if(probe) file+=".probe"+std::to_string(probe);
    if(formula) file+="."+std::to_string(formula);
    if(uniformVolume) file+=".uniform";
    if(checker) file+=".checker";
    if(stochasticAlbedo) file+=".stochastic";
    if(stochasticNormal) file+=".stochastic-normal";
    if(alphaCutout && (linked || lightMix || environmentNee || denoiseAov)) file+=".alpha";
    if(linked) file+=".link";
    if(lightMix) file+=".mix";
    if(environmentNee) file+=".envnee";
    if(denoiseAov) file+=".denoise";
    if(spectrum && !spectrum->first.empty())
        file+=spectrum->count ? ".spectraldepths" : !spectrum->second.empty() ? ".spectralpair" : ".spectral";
    // Restrict specialization to the exact binary built by CMake.
    if(localCloth) {
        *localCloth=*localCloth && (file==std::string(RT_DXR_SHADER_PATH)+".checker" ||
                                    file==std::string(RT_VOLUME_SHADER_PATH)+".checker");
        if(*localCloth) file+=".local";
    }
    if(staticGI && (file==RT_DXR_SHADER_PATH || file==std::string(RT_DXR_SHADER_PATH)+".checker" ||
                    file==std::string(RT_DXR_SHADER_PATH)+".nostats" || file==std::string(RT_DXR_SHADER_PATH)+".nostats.checker")) {
        const bool textured=file.size()>=8 && file.compare(file.size()-8,8,".checker")==0;
        file=std::string(RT_DXR_SHADER_PATH)+".nostats"+(textured?".checker":"")+".staticgi"+profile;
    }
    if(projectedShadows || transportPolicy) {
        const std::string base=RT_DXR_SHADER_PATH;
        if(file!=base && file!=base+".checker" && file!=base+".checker.local") {
            std::cerr<<"specialized shader retained, projected shadows disabled\n";
            projectedShadows=false;
        }
        if(transportPolicy && file!=base+".checker.local") {
            std::cerr<<"transport policy disabled for this material shader\n";
            transportPolicy=false;
        }
        if(projectedShadows) file+=".cuts";
        if(transportPolicy) file+=".policy";
    }
    return loadComputeBinary(file);
}
static std::vector<char> readWavefrontShader(bool intersectStage,bool compact=false,bool shadeStage=false,bool bounceStage=false,bool transportStage=false,bool groupedStage=false,bool depth3Shade=false,bool secondShade=false,bool dispatchArgs=false) {
    const char* path=dispatchArgs ? RT_WAVEFRONT_TRANSPORT_DISPATCH_ARGS_SHADER_PATH
                             : secondShade ? RT_WAVEFRONT_TRANSPORT_SECOND_SHADE_SHADER_PATH
                             : depth3Shade ? RT_WAVEFRONT_TRANSPORT_DEPTH3_SHADE_SHADER_PATH
                             : groupedStage && !shadeStage ? RT_WAVEFRONT_TRANSPORT_GROUPED_INTERSECT_SHADER_PATH
                             : transportStage ? (shadeStage ? RT_WAVEFRONT_TRANSPORT_SHADE_SHADER_PATH : RT_WAVEFRONT_TRANSPORT_INTERSECT_SHADER_PATH)
                             : bounceStage ? (shadeStage ? RT_WAVEFRONT_BOUNCE_SHADE_SHADER_PATH : RT_WAVEFRONT_BOUNCE_INTERSECT_SHADER_PATH)
                             : shadeStage ? RT_WAVEFRONT_COMPACT_SHADE_SHADER_PATH
                             : compact ? (intersectStage ? RT_WAVEFRONT_COMPACT_INTERSECT_SHADER_PATH : RT_WAVEFRONT_COMPACT_GENERATE_SHADER_PATH)
                             : (intersectStage ? RT_WAVEFRONT_INTERSECT_SHADER_PATH : RT_WAVEFRONT_GENERATE_SHADER_PATH);
    std::ifstream f(path,std::ios::binary|std::ios::ate);
    if(!f) throw std::runtime_error("Cannot open wavefront shader");
    auto size=f.tellg(); if(size<=0) throw std::runtime_error("Empty wavefront shader");
    std::vector<char> bytes(static_cast<size_t>(size)); f.seekg(0); f.read(bytes.data(),size);
    if(!f) throw std::runtime_error("Cannot read wavefront shader");
    return bytes;
}
static constexpr std::array<float,4> ommAlphaValues={1.f,0.f,.25f,.85f};
static float sampleOmmAlpha(float u,float v) {
    const float x=std::clamp(2*u-.5f,0.f,1.f), y=std::clamp(2*v-.5f,0.f,1.f);
    return (1-y)*((1-x)*ommAlphaValues[0]+x*ommAlphaValues[1])+
           y*((1-x)*ommAlphaValues[2]+x*ommAlphaValues[3]);
}
static uint8_t bakeOmmAlphaLevel1() {
    const std::array<std::array<float,4>,4> boxes={{{{0,.5f,0,.5f}},{{0,.5f,0,.5f}},
                                                      {{.5f,1,0,.5f}},{{0,.5f,.5f,1}}}};
    uint8_t packed=0;
    for(size_t i=0;i<boxes.size();++i) {
        const auto& b=boxes[i]; float lo=1,hi=0;
        for(float u:{b[0],b[1],std::clamp(.25f,b[0],b[1]),std::clamp(.75f,b[0],b[1])})
            for(float v:{b[2],b[3],std::clamp(.25f,b[2],b[3]),std::clamp(.75f,b[2],b[3])}) {
                const float a=sampleOmmAlpha(u,v); lo=std::min(lo,a); hi=std::max(hi,a);
            }
        const unsigned state=lo>=.355f ? 1u : hi<.345f ? 0u : 2u;
        packed|=uint8_t(state<<(2*i));
    }
    return packed;
}
struct OmmAlphaTexture {
    ComPtr<ID3D12Resource> texture;
    ComPtr<ID3D12DescriptorHeap> heap;
    explicit OmmAlphaTexture(Device& d,const Scene& scene) {
        const UINT width=scene.opacityPixels.empty()?2u:UINT(scene.opacityWidth);
        const UINT height=scene.opacityPixels.empty()?2u:UINT(scene.opacityHeight);
        D3D12_HEAP_PROPERTIES hp{}; hp.Type=D3D12_HEAP_TYPE_DEFAULT;
        hp.CreationNodeMask=hp.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC td{}; td.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;
        td.Width=width; td.Height=height; td.DepthOrArraySize=1; td.MipLevels=1;
        td.Format=DXGI_FORMAT_R32_FLOAT; td.SampleDesc.Count=1;
        check(d.device->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&td,D3D12_RESOURCE_STATE_COPY_DEST,
              nullptr,IID_PPV_ARGS(&texture)),"Create OMM alpha texture");
        D3D12_PLACED_SUBRESOURCE_FOOTPRINT fp{}; UINT rows=0; UINT64 rowBytes=0,total=0;
        d.device->GetCopyableFootprints(&td,0,1,0,&fp,&rows,&rowBytes,&total);
        auto upload=d.buffer(total,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        void* mapped=nullptr; D3D12_RANGE empty{0,0};
        check(upload->Map(0,&empty,&mapped),"Map OMM alpha upload");
        std::vector<float> alpha(size_t(width)*height);
        if(scene.opacityPixels.empty()) std::copy(ommAlphaValues.begin(),ommAlphaValues.end(),alpha.begin());
        else alpha=scene.opacityPixels;
        for(UINT y=0;y<height;++y)
            std::memcpy(static_cast<char*>(mapped)+fp.Offset+y*fp.Footprint.RowPitch,
                        alpha.data()+size_t(width)*y,size_t(width)*sizeof(float));
        upload->Unmap(0,nullptr);
        D3D12_TEXTURE_COPY_LOCATION dst{},src{};
        dst.pResource=texture.Get(); dst.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        src.pResource=upload.Get(); src.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT; src.PlacedFootprint=fp;
        d.list->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
        D3D12_RESOURCE_BARRIER b{}; b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        b.Transition.pResource=texture.Get(); b.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        b.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_DEST; b.Transition.StateAfter=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
        d.list->ResourceBarrier(1,&b);
        D3D12_DESCRIPTOR_HEAP_DESC hd{}; hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV; hd.NumDescriptors=1;
        hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        check(d.device->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&heap)),"Create OMM alpha heap");
        D3D12_SHADER_RESOURCE_VIEW_DESC srv{}; srv.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        srv.Format=DXGI_FORMAT_R32_FLOAT; srv.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D; srv.Texture2D.MipLevels=1;
        d.device->CreateShaderResourceView(texture.Get(),&srv,heap->GetCPUDescriptorHandleForHeapStart());
    }
    void bind(Device& d) {
        ID3D12DescriptorHeap* heaps[]={heap.Get()}; d.list->SetDescriptorHeaps(1,heaps);
        d.list->SetComputeRootDescriptorTable(11,heap->GetGPUDescriptorHandleForHeapStart());
    }
};

// Upload either the scene's linear PFM albedo map or the diagnostic checker.
struct CheckerTexture {
    ComPtr<ID3D12Resource> texture,normalTexture,environmentTexture;
    ComPtr<ID3D12DescriptorHeap> heap;
    explicit CheckerTexture(Device& d,const Scene& scene,bool diagnostic,bool ntc) {
        unsigned width=scene.albedoWidth>0?unsigned(scene.albedoWidth):0u;
        unsigned height=scene.albedoHeight>0?unsigned(scene.albedoHeight):0u;
        for(const auto& image:scene.materialAlbedoMaps) { width=std::max(width,unsigned(image.width)); height=std::max(height,unsigned(image.height)); }
        if(!width) width=256; if(!height) height=256;
        if(width>4096 || height>4096) throw std::runtime_error("albedo maps exceed the DXR texture-array size limit (4096)");
        if(scene.materialAlbedoMaps.size()>=256) throw std::runtime_error("DXR supports at most 255 material albedo maps per scene");
        UINT layerCount=UINT(scene.materialAlbedoMaps.size()+1);
        UINT mipCount=1; for(unsigned w=width,h=height;w>1 || h>1;w=std::max(1u,w/2),h=std::max(1u,h/2)) ++mipCount;
        // Compressed Studio kernels fetch level zero exclusively.
        if(ntc) mipCount=1;
        D3D12_HEAP_PROPERTIES hp{}; hp.Type=D3D12_HEAP_TYPE_DEFAULT; hp.CreationNodeMask=hp.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC td{}; td.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;
        td.Width=width; td.Height=height; td.DepthOrArraySize=UINT16(layerCount); td.MipLevels=UINT16(mipCount);
        const bool rgb8=ntc && wave_studio::qualityAtlas();
        td.Format=rgb8 ? DXGI_FORMAT_R8G8B8A8_UNORM : ntc ? DXGI_FORMAT_R16_UNORM : DXGI_FORMAT_R32G32B32A32_FLOAT; td.SampleDesc.Count=1;
        check(d.device->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&td,D3D12_RESOURCE_STATE_COPY_DEST,nullptr,IID_PPV_ARGS(&texture)),"Create albedo texture array");
        const UINT subCount=layerCount*mipCount;
        std::vector<D3D12_PLACED_SUBRESOURCE_FOOTPRINT> footprints(subCount);
        std::vector<UINT> rows(subCount); std::vector<UINT64> rowBytes(subCount); UINT64 total=0;
        d.device->GetCopyableFootprints(&td,0,subCount,0,footprints.data(),rows.data(),rowBytes.data(),&total);
        if(std::getenv("RT_STUDIO_NATIVE")) std::cerr<<"studio_atlas_bytes="<<d.device->GetResourceAllocationInfo(0,1,&td).SizeInBytes<<"\n";
        auto upload=d.buffer(total,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        void* mapped=nullptr; D3D12_RANGE empty{0,0}; check(upload->Map(0,&empty,&mapped),"Map albedo upload");
        for(UINT layer=0;layer<layerCount;++layer) {
            const bool vectorMap=ntc && wave_studio::glassOnly(scene.materials,int(layer)-1);
            if(vectorMap) std::cerr<<"studio_vector_layer=1\n";
            const std::vector<Vec>* source=nullptr; unsigned sw=0,sh=0;
            if(layer==0 && !scene.albedoPixels.empty()) { source=&scene.albedoPixels; sw=unsigned(scene.albedoWidth); sh=unsigned(scene.albedoHeight); }
            else if(layer>0) { const auto& image=scene.materialAlbedoMaps[layer-1]; source=&image.pixels; sw=unsigned(image.width); sh=unsigned(image.height); }
            if(rgb8 && source && sw==width && sh==height) {
                // No resampling or float4 staging for a matching RGB8 layer.
                for(unsigned y=0;y<height;++y) {
                    auto row=reinterpret_cast<uint32_t*>(static_cast<char*>(mapped)+footprints[layer].Offset+y*footprints[layer].Footprint.RowPitch);
                    for(unsigned x=0;x<width;++x) {
                        const auto& c=(*source)[size_t(y)*width+x];
                        row[x]=wave_studio::atlasRGB8(float(c.x),float(c.y),float(c.z));
                    }
                }
                continue;
            }
            std::vector<std::array<float,4>> pixels(size_t(width)*height);
            if(!source) {
                for(unsigned y=0;y<height;++y) for(unsigned x=0;x<width;++x) {
                    float c=diagnostic ? (((x/8+y/8)&1) ? .9f : .1f) : 1.f;
                    pixels[size_t(y)*width+x]={c,c,c,1};
                }
            } else for(unsigned y=0;y<height;++y) for(unsigned x=0;x<width;++x) {
                double u=(x+.5)/width,v=(y+.5)/height,fx=u*sw-.5,fy=v*sh-.5;
                int x0=int(std::floor(fx)),y0=int(std::floor(fy)); double tx=fx-x0,ty=fy-y0;
                auto at=[&](int ix,int iy) { ix=(ix%int(sw)+int(sw))%int(sw); iy=(iy%int(sh)+int(sh))%int(sh); return (*source)[size_t(iy)*sw+ix]; };
                Vec a=at(x0,y0)*(1-tx)+at(x0+1,y0)*tx,b=at(x0,y0+1)*(1-tx)+at(x0+1,y0+1)*tx,c=a*(1-ty)+b*ty;
                pixels[size_t(y)*width+x]={float(c.x),float(c.y),float(c.z),1};
            }
            unsigned w=width,h=height;
            for(UINT mip=0;mip<mipCount;++mip) {
                UINT sub=layer*mipCount+mip;
                for(unsigned y=0;y<h;++y) {
                    auto row=static_cast<char*>(mapped)+footprints[sub].Offset+y*footprints[sub].Footprint.RowPitch;
                    auto sourceRow=pixels.data()+size_t(y)*w;
                    if(!ntc) std::memcpy(row,sourceRow,size_t(w)*sizeof(pixels[0]));
                    else for(unsigned x=0;x<w;++x) {
                        auto& c=sourceRow[x];
                        if(rgb8) reinterpret_cast<uint32_t*>(row)[x]=wave_studio::atlasRGB8(c[0],c[1],c[2]);
                        else reinterpret_cast<uint16_t*>(row)[x]=vectorMap ?
                            wave_studio::glassLatent(c[0],c[1],c[2]) : wave_studio::latent(c[0],c[1],c[2]);
                    }
                }
                if(mip+1==mipCount) break;
                unsigned nw=std::max(1u,w/2),nh=std::max(1u,h/2); std::vector<std::array<float,4>> next(size_t(nw)*nh);
                for(unsigned y=0;y<nh;++y) for(unsigned x=0;x<nw;++x) {
                    std::array<float,4> c{}; unsigned samples=0;
                    unsigned x0=x*w/nw,x1=(x+1)*w/nw,y0=y*h/nh,y1=(y+1)*h/nh;
                    for(unsigned sy=y0;sy<y1;++sy) for(unsigned sx=x0;sx<x1;++sx) { for(int k=0;k<4;++k) c[k]+=pixels[size_t(sy)*w+sx][k]; ++samples; }
                    for(float& c0:c) c0/=samples; next[size_t(y)*nw+x]=c;
                }
                pixels.swap(next); w=nw; h=nh;
            }
        }
        upload->Unmap(0,nullptr);
        for(UINT sub=0;sub<subCount;++sub) {
            D3D12_TEXTURE_COPY_LOCATION dst{},src{}; dst.pResource=texture.Get(); dst.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX; dst.SubresourceIndex=sub;
            src.pResource=upload.Get(); src.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT; src.PlacedFootprint=footprints[sub];
            d.list->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
        }
        D3D12_RESOURCE_BARRIER b{}; b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION; b.Transition.pResource=texture.Get();
        b.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES; b.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_DEST; b.Transition.StateAfter=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
        d.list->ResourceBarrier(1,&b);
        D3D12_DESCRIPTOR_HEAP_DESC hd{}; hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV; hd.NumDescriptors=4; hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        check(d.device->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&heap)),"Create albedo heap");
        D3D12_SHADER_RESOURCE_VIEW_DESC srv{}; srv.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        srv.Format=td.Format; srv.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2DARRAY;
        srv.Texture2DArray.MipLevels=mipCount; srv.Texture2DArray.ArraySize=layerCount;
        auto first=heap->GetCPUDescriptorHandleForHeapStart(); d.device->CreateShaderResourceView(texture.Get(),&srv,first);
        srv.Format=DXGI_FORMAT_R32G32B32A32_FLOAT; // normal and environment retain FP32
        unsigned nw=scene.normalPixels.empty()?1u:unsigned(scene.normalWidth),nh=scene.normalPixels.empty()?1u:unsigned(scene.normalHeight);
        D3D12_RESOURCE_DESC nd{}; nd.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D; nd.Width=nw; nd.Height=nh; nd.DepthOrArraySize=1; nd.MipLevels=1;
        nd.Format=DXGI_FORMAT_R32G32B32A32_FLOAT; nd.SampleDesc.Count=1;
        check(d.device->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&nd,D3D12_RESOURCE_STATE_COPY_DEST,nullptr,IID_PPV_ARGS(&normalTexture)),"Create normal texture");
        D3D12_PLACED_SUBRESOURCE_FOOTPRINT nf{}; UINT nr=0; UINT64 nrb=0,ntotal=0; d.device->GetCopyableFootprints(&nd,0,1,0,&nf,&nr,&nrb,&ntotal);
        auto nupload=d.buffer(ntotal,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ); void* nmapped=nullptr;
        check(nupload->Map(0,&empty,&nmapped),"Map normal upload");
        std::vector<std::array<float,4>> np(size_t(nw)*nh,{.5f,.5f,1.f,1.f});
        for(size_t i=0;i<scene.normalPixels.size();++i) { Vec c=scene.normalPixels[i]; np[i]={float(c.x),float(c.y),float(c.z),1}; }
        for(unsigned y=0;y<nh;++y) std::memcpy(static_cast<char*>(nmapped)+nf.Offset+y*nf.Footprint.RowPitch,np.data()+size_t(y)*nw,size_t(nw)*sizeof(np[0]));
        nupload->Unmap(0,nullptr);
        D3D12_TEXTURE_COPY_LOCATION ndst{},nsrc{}; ndst.pResource=normalTexture.Get(); ndst.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        nsrc.pResource=nupload.Get(); nsrc.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT; nsrc.PlacedFootprint=nf;
        d.list->CopyTextureRegion(&ndst,0,0,0,&nsrc,nullptr);
        D3D12_RESOURCE_BARRIER nb{}; nb.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION; nb.Transition.pResource=normalTexture.Get(); nb.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        nb.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_DEST; nb.Transition.StateAfter=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE; d.list->ResourceBarrier(1,&nb);
        D3D12_CPU_DESCRIPTOR_HANDLE second=first; second.ptr+=d.device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
        srv.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D; srv.Texture2D.MipLevels=1; d.device->CreateShaderResourceView(normalTexture.Get(),&srv,second);
        unsigned ew=scene.envPixels.empty()?1u:unsigned(scene.envWidth),eh=scene.envPixels.empty()?1u:unsigned(scene.envHeight);
        if(ew>16384 || eh>16384) throw std::runtime_error("environment map exceeds the DXR texture size limit (16384)");
        D3D12_RESOURCE_DESC ed{}; ed.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D; ed.Width=ew; ed.Height=eh; ed.DepthOrArraySize=1; ed.MipLevels=1;
        ed.Format=DXGI_FORMAT_R32G32B32A32_FLOAT; ed.SampleDesc.Count=1;
        check(d.device->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&ed,D3D12_RESOURCE_STATE_COPY_DEST,nullptr,IID_PPV_ARGS(&environmentTexture)),"Create environment texture");
        D3D12_PLACED_SUBRESOURCE_FOOTPRINT ef{}; UINT er=0; UINT64 erb=0,etotal=0; d.device->GetCopyableFootprints(&ed,0,1,0,&ef,&er,&erb,&etotal);
        auto eupload=d.buffer(etotal,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ); void* emapped=nullptr;
        check(eupload->Map(0,&empty,&emapped),"Map environment upload");
        std::vector<std::array<float,4>> ep(size_t(ew)*eh,{0,0,0,1});
        for(size_t i=0;i<scene.envPixels.size();++i) {
            Vec c=scene.envPixels[i]*scene.envScale;
            if(!std::isfinite(c.x) || !std::isfinite(c.y) || !std::isfinite(c.z) || maxcomp(c)>std::numeric_limits<float>::max())
                throw std::runtime_error("environment radiance exceeds DXR float range");
            ep[i]={float(c.x),float(c.y),float(c.z),1};
        }
        for(unsigned y=0;y<eh;++y) std::memcpy(static_cast<char*>(emapped)+ef.Offset+y*ef.Footprint.RowPitch,ep.data()+size_t(y)*ew,size_t(ew)*sizeof(ep[0]));
        eupload->Unmap(0,nullptr);
        D3D12_TEXTURE_COPY_LOCATION edst{},esrc{}; edst.pResource=environmentTexture.Get(); edst.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        esrc.pResource=eupload.Get(); esrc.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT; esrc.PlacedFootprint=ef;
        d.list->CopyTextureRegion(&edst,0,0,0,&esrc,nullptr);
        D3D12_RESOURCE_BARRIER eb{}; eb.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION; eb.Transition.pResource=environmentTexture.Get(); eb.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        eb.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_DEST; eb.Transition.StateAfter=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE; d.list->ResourceBarrier(1,&eb);
        D3D12_CPU_DESCRIPTOR_HANDLE third=second; third.ptr+=d.device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
        d.device->CreateShaderResourceView(environmentTexture.Get(),&srv,third);
    }
    void bind(Device& d) {
        ID3D12DescriptorHeap* heaps[]={heap.Get()};
        d.list->SetDescriptorHeaps(1,heaps);
        d.list->SetComputeRootDescriptorTable(11,heap->GetGPUDescriptorHandleForHeapStart());
    }
};
#include "dxr_stream.hpp"
#include "dxr_preview.hpp"
int main(int argc,char** argv) {
    rt::StartupStage untilFrames{"until_frames"};
    if(argc<6) {
        std::cerr<<"Region output: --region X Y WIDTH HEIGHT [--region-output full|crop] (crop writes beauty only).\n";
        std::cerr<<"Experimental texture: --stochastic-albedo | --stochastic-normal (requires --no-stats --static-no-stats); --light-mix writes a new output directory\n";
        std::cerr<<"Setup options: [--pipeline-setup] [--copy-queue] [--async-readback] [--frame-pipeline] [--gpu-mean [--adaptive-error relative [--variance-guard | --compact-active] [--firefly-resample | --adaptive-denoise | --split-denoise | --feedback-denoise | --iterative-denoise | --detail-denoise]]]\n";
        std::cerr<<"Environment: --env-nee [--env-uniform-share P]; AOV: --denoise-aov PREFIX [--emission-aov RAW]\n";
#ifdef RT_AGILITY_PREVIEW
        std::cerr<<"Resident CLAS: --clas-frames 2..32 [--clas-order | --clas-material | --clas-cross | --clas-predict | --clas-recent | --clas-srdh | --clas-glass-fit | --clas-raystage | --clas-raypack | --clas-raylocal | --clas-rayboth | --clas-nilefast | --clas-nilelight | --clas-nilepair | --clas-nileprotect | --clas-nile | --clas-tail | --clas-nileguard | --clas-wavefilter | --clas-dual | --clas-collab | --clas-penumbra | --clas-ranked | --clas-combined] [--clas-stf] [--clas-denoise | --clas-atrous (direct reference)]\n";
#endif
        std::cerr<<"Probe 7 center experiment: --camera-center (reuse center Hit) | --camera-center-no-reuse (same center ray, re-intersect); both require 1 spp and --resident 1\n";
        std::cerr<<"usage: rt_dxr scene.rt output.pfm spp seed max_depth [--require-tier 1.1|1.2|2.0] [--spectral-table file [--spectral-depths 2,4,6,8 | --spectral-tails 6,10,15] | --spectral-pair A B] [--ris-candidates 1..64 | --spatial-ris 1..64 [--ris-neighbors pair|match] | --temporal-ris 1..64 camera_shift] [--terminal-nee] [--prefix-depth 1|2|3] [--digit-shift] [--strata-shadow] [--sample-lanes 1|2|4] [--device-lights] [--emitter-cv | --guard-cv] [--sample-budget raw8] [--grid-scale 1|2|4] [--grid-fit] [--clear-segments | --audit-clear] [--shader-lod] [--texture-lod] [--rr-depth N | --ray-lod off|quality|balanced|fast] [--paired-rr] [--shadow-cv] [--shared-shadow] [--band-shadow | --screen-reuse | --world-gi | --compact-gi [--footprint-gi|--early-footprint-gi] | --hybrid-cache | --radiance-cache | --hybrid-shadow-map | --hierarchical-z] [--previous-camera EX EY EZ TX TY TZ] [--direct-bound EPS | --direct-budget E | --shadow-roulette TAU] [--stream poses.txt slots reuse] [--stream-tlas rebuild|allow|update] [--mirror-filter kind scale] [--resident N] [--checker fixed|cone] [--omm-demo | --alpha-cutout | --omm-alpha (Agility; OMM modes need DXR 1.2)] [--previous-light-scale S] [--previous-light-index I] [--previous-light-geometry-changed] [--previous-sphere-shift DX] [--reproject-moving-sphere] [--probe 1|2|3|4|5|6|7|8|9|10] [--probe-base 2|3|4] [--wavefront-primary | --wavefront-compact | --wavefront-bounce | --wavefront-transport | --wavefront-transport-grouped | --wavefront-transport-2bounce | --wavefront-transport-2bounce-indirect] [--formula 1|2|4|8|15|16|17|32] [--batch-passes N [--wave-stats | --no-stats] [--gpu-sum [--submit-passes 1..4]] [--rr-depth N] [--paired-rr] [--shadow-cv] [--shared-shadow] [--band-shadow | --screen-reuse | --world-gi | --compact-gi | --hybrid-cache | --radiance-cache | --hybrid-shadow-map | --hierarchical-z] [--previous-camera EX EY EZ TX TY TZ] [--half-indirect | --quarter-indirect | --albedo-budget | --indirect-tiles raw8 | --gpu-tiles] [--coherent-pairs] [--cost-shadow [--cost-shadow-tau T] [--shadow-tiles]]] [--paired-resident | --paired-transport full|tree|uniform|clear|cv] [--mirror-edge] [--mirror-weights FP32.raw] [--mirror-history RGB.raw MODE CHANNELS DX_EYE DX_PATTERN DX_BLOCKER] [--light-sampling uniform|power|spatial|grid|tree|visibility|auto|auto-visible] [--path-sobol | --path-mode off|full|first|light|select|auto] [--camera-iid | --camera-strata | --camera-pair | --camera-mj | --camera-cmj | --camera-sobol] [--eager-shadows] [--sequence powers.txt fresh|full|adaptive|partial tau] [--raygen | --ser] [--wave-stats] [--no-stats] [--static-no-stats] [--ablate-no-shadow-traversal] [--specialize] [--compact-mesh | --trace-mesh | --compact-faces] [--object-runs] [--index-vertices] [--blas-policy trace|build|memory] [--move-spheres DX] [--sphere-grid SIDE MOVED_ROWS] [--sphere-projection] [--spread] [--ptlas] [--uniform-volume | --density-grid raw33f] [--grid-flat | --grid-auto | --grid-view] [--clustered | --gpu-cluster-args | --cluster-templates | --clas-combo-auto | --prefer-clustered] [--morton | --cluster-auto]\n"; return 2;
    }
    try {
        Scene scene;
        bool gpuMean=false,varianceGuard=false,compactActive=false;
        uint32_t cacheFlags=0;
        bool lodSession=false;
        unsigned rayLod=0, detailLod=0;
        bool footprintGI=false, earlyGI=false;
        bool resample=false,adaptiveDenoise=false,splitDenoise=false,feedbackDenoise=false,iterativeDenoise=false,detailDenoise=false,pairedRR=false,shadowCV=false,sharedShadow=false,screenReuse=false,bandShadow=false,previousCamera=false;
        Vec oldEye{},oldTarget{};
        std::vector<std::pair<Vec,Vec>> giViews;
        bool specializeScene=true,materialWave=false,materialSer=false,pathWave=false,forceBins=false;
        unsigned pathFlags=0;
        pso::Options cacheOptions;
        const char *giLoad=nullptr,*giSave=nullptr;
        float adaptiveError=0;
        const char* roomShader=nullptr;
        const char* motionHistory=nullptr;
        room_parallax::Path offsets{-.032f,.032f};
        room_parallax::Cache poses;
        bool roomProfile=false, roomStill=false, stereo=false, stereoCache=false, stereoPair=false, beam=false, connections=false, terminalBounds=false;
        bool matchedCenter=false,leanHistory=false,indirectHistory=false,haarHistory=false,liveHistory=false,nrdInput=false,realtimeNrd=false,flatNrd=false;
        int presentFrames=-1,adapterIndex=-1;
        bool pendingMis=false;
        std::vector<std::string> misShaders;
        bool studioService=false,localScene=false,interactive=false,pipelineSetup=false,copyQueue=false,framePipeline=false;

        std::string grid; bool flat=false,autoGrid=false,viewGrid=false;
        double viewEmpty=-1;
        int gridFactor=1; bool gridFit=false;
        std::string budgetPath,indirectTiles;
        SpectralInput spectrum;
        int spp=std::stoi(argv[3]), depth=std::stoi(argv[5]), rr=0;
        std::string sequence,policy,previous;
        std::string trajectory,streamTlas; unsigned slots=1; int recursive=0; unsigned filterKind=0; float filterSigma=0;
        bool strataShadow=false, digitShift=false;
        int sampleLanes=1;
        unsigned risCandidates=0;
        bool spatialRis=false, temporalRis=false;
        std::string risNeighbors;
        float risCameraShift=0;
        float previousLightScale=1;
        bool changePreviousLight=false;
        bool previousLightGeometryChanged=false;
        unsigned previousLightIndex=0;
        float previousSphereShift=0;
        bool changePreviousSphere=false, reprojectMovingSphere=false;
        int prefixDepth=0; bool gpuSum=false,gpuTiles=false,albedoBudget=false,halfIndirect=false,quarterIndirect=false,shadowTiles=false;
        float costShadowTau=.20f;
        bool uniformVolume=false;
        bool costShadow=false,coherentPairs=false,batchRequested=false,batchCompatible=true;
        std::unordered_set<std::string> batchOptions;
        int probe=0,probeBase=0,formula=0; int batchPasses=1,submitPasses=1,measures=0; bool pairedResident=false; std::string pairedTransport;
        unsigned mode=0,channels=3; bool edgeHistory=false; std::string weightFile;
        float motion[3]{};
        std::vector<float> history;
        float tau=0;
        float budget=0,roulette=0;
        std::string emitter="uniform",pathMode="off"; bool terminalNee=false,deviceLights=false,clearSegments=false,auditClear=false,guardTree=false,guardFraction=false,guardCV=false,emitterCV=false,requestFast=false,pathSobol=false; unsigned cameraFlags=0; int centerMode=0; double bound=0; bool eager=false, collect=true, wave=false; bool staticNoStats=false,noShadowTraversal=false;
        int checkerMode=0; bool stochasticAlbedo=false,stochasticNormal=false,lightMix=false,environmentNee=false,environmentShareSpecified=false;
        double environmentUniformShare=.1;
        std::string denoiseAovPath,emissionAovPath;
        bool compactFaces=false,indexVertices=false,compactMesh=false,traceMesh=false,objectRuns=false;
        bool regionEnabled=false;
        int regionX=0,regionY=0,regionWidth=0,regionHeight=0;
        std::string regionOutputMode="full";
        bool regionOutputSpecified=false;
        std::string blasPolicy="trace";
        bool ommDemo=false,alphaCutout=false,ommAlpha=false;
        UINT side=1,rows=1; bool spread=false,sphereProjection=false,pupilInterval=false;
        bool ptlas=false,move=false; float shift=0;
        bool raygen=false,ser=false,wavefrontPrimary=false,wavefrontCompact=false,wavefrontBounce=false,wavefrontTransport=false,wavefrontTransportGrouped=false,wavefrontTransportTwoBounce=false,wavefrontIndirect=false;
        int clasFrames=0,clasAtrous=0;
        bool comboAuto=false,autoCluster=false,morton=false, requireClusters=false, preferClusters=false;
        bool asyncReadback=false;
        int requiredTier=0;
        for(int i=6;i<argc;++i) {
            std::string arg=argv[i];
            if(arg=="--cluster-auto") { autoCluster=true; continue; }
            if(arg=="--morton") { morton=true; continue; }
#ifdef RT_AGILITY_PREVIEW
            if(arg=="--translate-partitions") { ptlas=translatePartitions=true; continue; }
            if(arg=="--vertex-cache" && i+1<argc) { vertexCacheDir=argv[++i]; continue; }
            if(arg=="--clas-raystage" || arg=="--clas-raypack" || arg=="--clas-raylocal" || arg=="--clas-rayboth" ||
               arg=="--clas-nilefast" || arg=="--clas-nilelight" || arg=="--clas-nilepair" || arg=="--clas-nileprotect" || arg=="--clas-nile" || arg=="--clas-tail" || arg=="--clas-nileguard" ||
               arg=="--clas-wavefilter" || arg=="--clas-dual" || arg=="--clas-collab" || arg=="--clas-penumbra" || arg=="--clas-ranked" || arg=="--clas-combined") {
                requireClusters=clasOrder=true;
                packetVariant="."+arg.substr(7);
                continue;
            }
            if(arg=="--clas-glass-fit") { requireClusters=clasOrder=glassFit=true; continue; }
            if(arg=="--clas-recent" || arg=="--clas-srdh") {
                requireClusters=clasOrder=true;
                blockerPolicy=arg=="--clas-recent" ? 1 : 2;
                continue;
            }
            if(arg=="--clas-cross" || arg=="--clas-predict") {
                requireClusters=clasOrder=true;
                crossTile=arg=="--clas-cross" ? 1 : 2;
                continue;
            }
            if(arg=="--clas-material") { requireClusters=clasOrder=materialOrder=true; continue; }
            if(arg=="--clas-order") { requireClusters=clasOrder=true; continue; }
            if(arg=="--clas-stf") { requireClusters=clasTriangles=clasStf=true; continue; }
            if(arg=="--clas-atrous") { clasAtrous=1; continue; }
            if(arg=="--clas-denoise" || arg=="--clas-atrous-tile") { clasAtrous=2; continue; }
            if(arg=="--clas-triangles") { requireClusters=clasTriangles=true; continue; }
            if(arg=="--clas-frames" && i+1<argc) {
                clasFrames=std::stoi(argv[++i]);
                if(clasFrames<2 || clasFrames>32) throw std::runtime_error("Expected 2..32 CLAS frames");
                requireClusters=true;
                continue;
            }
            if(arg=="--clas-combo-auto") { requireClusters=comboAuto=true; continue; }
            if(arg=="--device-clas") { deviceClas=true; continue; }
            if(arg=="--gpu-quant") { gpuQuant=true; continue; }
            if(arg=="--mixed-clas-fine") { requireClusters=mixedClas=fineGrid=true; continue; }
            if(arg=="--mixed-clas") { requireClusters=mixedClas=true; continue; }
            if(arg=="--compressed1") { requireClusters=compressedVertices=true; continue; }
            if(arg=="--move-clas") { requireClusters=relocateClas=true; continue; }
            if(arg=="--object-positions") { requireClusters=objectPositions=true; continue; }
#endif
            if(arg=="--clustered") { requireClusters=true; continue; }
#ifdef RT_AGILITY_PREVIEW
            if(arg=="--gpu-cluster-args") { requireClusters=gpuClusterArgs=true; continue; }
            if(arg=="--cluster-templates") { requireClusters=useClusterTemplates=true; continue; }
#endif
            if(arg=="--prefer-clustered") { preferClusters=true; continue; }
            if(arg.rfind("--roomstereo",0)==0 && arg.find('=')!=std::string::npos) {
                offsets=room_parallax::parse(arg.substr(arg.find('=')+1));
                arg.resize(arg.find('='));
            }
#ifdef RT_LIVE_NRD
            if(arg=="--live-nrd" || arg=="--live-nrd-flat") {
                flatNrd=arg=="--live-nrd-flat";
                realtimeNrd=liveHistory=interactive=pipelineSetup=localScene=true;
                continue;
            }
#endif
            if(arg=="--roomstereo-terminal" || arg=="--roomstereo-terminal-pair" || arg=="--roomstereo-connections" || arg=="--roomstereo-connections-pair" || arg=="--roomstereo-audit" || arg=="--roomstereo-beam" || arg=="--roomstereo-beam-pair" || arg=="--roomstereo-pair" || arg=="--roomstereo" || arg=="--roomstereo-ref" || arg=="--roomstill" || arg=="--roomprofile" || arg=="--roomhq" || arg=="--castref" || arg=="--castcert" || arg=="--castplane") {
                pipelineSetup=true;
                beam=arg=="--roomstereo-audit" || arg=="--roomstereo-beam" || arg=="--roomstereo-beam-pair";
                terminalBounds=arg=="--roomstereo-terminal" || arg=="--roomstereo-terminal-pair";
                connections=terminalBounds || arg=="--roomstereo-connections" || arg=="--roomstereo-connections-pair";
                stereoPair=arg=="--roomstereo-pair" || arg=="--roomstereo-beam-pair" || arg=="--roomstereo-connections-pair" || arg=="--roomstereo-terminal-pair";
                stereoCache=!connections && !beam && (stereoPair || arg=="--roomstereo");
                stereo=connections || beam || stereoCache || arg=="--roomstereo-ref";
                roomStill=stereo || arg=="--roomstill";
                roomProfile=roomStill || arg=="--roomprofile";
                if(roomProfile && (spp!=1 || depth!=3 || transport::selection()))
                    throw std::runtime_error("roomprofile requires one sample, depth 3, beauty");
                roomShader=connections ? RT_DXR_SHADER_PATH ".roomconnections" : arg=="--roomstereo-audit" ? RT_DXR_SHADER_PATH ".roombeamaudit" : beam ? RT_DXR_SHADER_PATH ".roombeam" : stereoCache ? RT_DXR_SHADER_PATH ".roomstereo" : roomStill ? RT_DXR_SHADER_PATH ".roomstill" :
                           arg=="--roomprofile" ? RT_DXR_SHADER_PATH ".roomprofile" :
                           arg=="--roomhq" ? RT_DXR_SHADER_PATH ".roomhq" :
                           arg=="--castref" ? RT_DXR_SHADER_PATH ".castref" :
                           arg=="--castplane" ? RT_DXR_SHADER_PATH ".castplane" : RT_DXR_SHADER_PATH ".castcert";
                continue;
            }
            if(arg=="--matched-center") {
                matchedCenter=true;
                continue;
            }
            if(arg=="--svgf-view" || arg=="--temporal-view" || arg=="--nrd-input" || arg=="--haar-view" || arg=="--gi-view" || arg=="--motion-gi-view" || arg=="--lean-gi-view" ||
               arg=="--cache-gi-view" || arg=="--cache-gi-audit" || arg=="--motion-gi-audit") {
                leanHistory=arg=="--lean-gi-view";
                motionHistory=arg=="--svgf-view" ? RT_DXR_SHADER_PATH ".live.svgf" :
                              arg=="--motion-gi-view" ? RT_DXR_SHADER_PATH ".live.motion" :
                              arg=="--motion-gi-audit" ? RT_DXR_SHADER_PATH ".live.motionaudit" :
                              arg=="--cache-gi-view" ? RT_DXR_SHADER_PATH ".live.cachegi" :
                              arg=="--cache-gi-audit" ? RT_DXR_SHADER_PATH ".live.cacheaudit" : nullptr;
                indirectHistory=arg=="--gi-view";
                haarHistory=arg=="--haar-view";
                liveHistory=interactive=pipelineSetup=localScene=true;
                nrdInput=arg=="--nrd-input";
                continue;
            }
            if(arg=="--adapter-index" && i+1<argc) {
                adapterIndex=std::stoi(argv[++i]);
                if(adapterIndex<0) throw std::runtime_error("invalid DXGI adapter index");
                continue;
            }
            if(arg=="--present" && i+1<argc) {
                presentFrames=std::stoi(argv[++i]);
                if(presentFrames<0) throw std::runtime_error("expected a non-negative frame count");
                interactive=pipelineSetup=localScene=true;
                continue;
            }
            if(arg=="--studio-service") { studioService=interactive=pipelineSetup=localScene=true; continue; }
            if(arg=="--mis-pending") { pendingMis=true; continue; }
            if(arg=="--mis-shader" && i+1<argc) {
                if(misShaders.size()>=4) throw std::runtime_error("at most four MIS shaders");
                misShaders.emplace_back(argv[++i]);
                continue;
            }
            if(arg=="--interactive") { interactive=pipelineSetup=localScene=true; continue; }
            if(arg=="--local-scene") { localScene=true; continue; }
            if(arg=="--path-studio") { pathWave=true; pathFlags|=512u; if(std::getenv("RT_STUDIO_NATIVE")) pathFlags|=2048u; else if(std::getenv("RT_STUDIO_TUBES")) pathFlags|=1024u; continue; }
            if(arg=="--path-stream") { pathWave=true; pathFlags|=258u; continue; }
            if(arg=="--path-guide") { pathWave=true; pathFlags|=136u; continue; }
            if(arg=="--path-split" || arg=="--path-neural") {
                pathWave=true;
                pathFlags|=16u|(arg=="--path-split" ? 32u : 64u);
                continue;
            }
            if(arg=="--path-global" || arg=="--path-half" || arg=="--path-optics" || arg=="--path-adaptive") {
                pathWave=true;
                pathFlags|=arg=="--path-global" ? 2u : arg=="--path-half" ? 4u : arg=="--path-optics" ? 8u : 16u;
                continue;
            }
            if(arg=="--path-wave" || arg=="--path-wave-sort") {
                pathWave=true; forceBins=arg=="--path-wave-sort"; continue;
            }
            if(arg=="--material-wavefront") { materialWave=true; continue; }
            if(arg=="--material-ser") { materialSer=true; continue; }
            if(arg=="--transport-policy") { transportPolicy=true; continue; }
            if(arg=="--projected-shadows") { projectedShadows=true; continue; }
            if(arg=="--no-pipeline-cache") { cacheOptions.enabled=false; continue; }
            if(arg=="--pipeline-cache-dir" && i+1<argc) { cacheOptions.directory=argv[++i]; continue; }
            if(arg=="--no-scene-specialization") { specializeScene=false; continue; }
            if(arg=="--footprint-gi" || arg=="--early-footprint-gi") {
                footprintGI=true; earlyGI=arg=="--early-footprint-gi"; continue;
            }
            if(arg=="--world-gi" || arg=="--compact-gi") {
                cacheFlags=arg=="--compact-gi" ? 0x3000u : 0x2000u;
                arg="--band-shadow";
            }
            if(arg=="--hybrid-cache" || arg=="--radiance-cache" || arg=="--hybrid-shadow-map" || arg=="--hierarchical-z") {
                cacheFlags=arg=="--hybrid-cache" ? 0x1c000u : arg=="--radiance-cache" ? 0x10000u :
                           arg=="--hybrid-shadow-map" ? 0x8000u : 0x4000u;
                arg="--screen-reuse";
            }
            if((arg=="--gi-load" || arg=="--gi-save") && i+1<argc) {
                (arg=="--gi-load"?giLoad:giSave)=argv[++i]; continue;
            }
            bool compatible=arg=="--lod-session" || arg=="--shader-lod" || arg=="--texture-lod" || arg=="--ray-lod" || arg=="--screen-reuse" || arg=="--previous-camera" || arg=="--band-shadow" || arg=="--shared-shadow" || arg=="--shadow-cv" || arg=="--paired-rr" || arg=="--detail-denoise" || arg=="--iterative-denoise" || arg=="--feedback-denoise" || arg=="--split-denoise" || arg=="--firefly-resample" || arg=="--adaptive-denoise" || arg=="--variance-guard" || arg=="--compact-active" || arg=="--gpu-mean" || arg=="--adaptive-error" || arg=="--frame-pipeline" || arg=="--pipeline-setup" || arg=="--copy-queue" || arg=="--async-readback" || arg=="--uniform-volume" || arg=="--batch-passes" || arg=="--rr-depth" || arg=="--wave-stats" || arg=="--no-stats" ||
                arg=="--submit-passes" || arg=="--gpu-sum" || arg=="--gpu-tiles" || arg=="--indirect-tiles" || arg=="--albedo-budget" || arg=="--quarter-indirect" || arg=="--shadow-tiles" ||
                arg=="--half-indirect" || arg=="--coherent-pairs" || arg=="--cost-shadow" || arg=="--cost-shadow-tau" ||
                arg=="--compact-faces" || arg=="--compact-mesh" || arg=="--trace-mesh" || arg=="--object-runs";
            if(!compatible || (arg!="--previous-camera" && !batchOptions.insert(arg).second)) batchCompatible=false;
            if(arg=="--previous-camera" && i+6<argc) {
                oldEye={std::stod(argv[i+1]),std::stod(argv[i+2]),std::stod(argv[i+3])};
                oldTarget={std::stod(argv[i+4]),std::stod(argv[i+5]),std::stod(argv[i+6])};
                giViews.emplace_back(oldEye,oldTarget); previousCamera=true; i+=6; continue;
            }
            if(arg=="--screen-reuse") { screenReuse=true; arg="--band-shadow"; }
            if(arg=="--band-shadow") bandShadow=true;
            if(arg=="--shared-shadow" || arg=="--band-shadow") { sharedShadow=shadowCV=pairedRR=detailDenoise=iterativeDenoise=feedbackDenoise=splitDenoise=adaptiveDenoise=resample=varianceGuard=true; continue; }
            if(arg=="--shadow-cv") { shadowCV=pairedRR=true; continue; }
            if(arg=="--lod-session") { lodSession=true; continue; }
            if(arg=="--shader-lod") { detailLod|=4u; continue; }
            if(arg=="--texture-lod") { detailLod|=8u; continue; }
            if(arg=="--ray-lod") {
                if(++i>=argc) throw std::runtime_error("missing --ray-lod value");
                rayLod=ray_lod::parse(argv[i]); continue;
            }
            if(arg=="--paired-rr") { pairedRR=true; continue; }
            if(arg=="--detail-denoise") { detailDenoise=iterativeDenoise=feedbackDenoise=splitDenoise=adaptiveDenoise=resample=varianceGuard=true; continue; }
            if(arg=="--iterative-denoise") { iterativeDenoise=feedbackDenoise=splitDenoise=adaptiveDenoise=resample=varianceGuard=true; continue; }
            if(arg=="--feedback-denoise") { feedbackDenoise=splitDenoise=adaptiveDenoise=resample=varianceGuard=true; continue; }
            if(arg=="--split-denoise") { splitDenoise=adaptiveDenoise=resample=varianceGuard=true; continue; }
            if(arg=="--firefly-resample") { resample=varianceGuard=true; continue; }
            if(arg=="--adaptive-denoise") { adaptiveDenoise=resample=varianceGuard=true; continue; }
            if(arg=="--variance-guard") { varianceGuard=true; continue; }
            if(arg=="--compact-active") { compactActive=varianceGuard=true; continue; }
            if(spectrum.consume(arg,i,argc,argv)) continue;
            if(arg=="--require-tier" && i+1<argc && requiredTier==0) {
                std::string tier=argv[++i];
                if(tier=="1.1") requiredTier=11;
                else if(tier=="1.2") requiredTier=12;
                else if(tier=="2.0") requiredTier=20;
                else throw std::runtime_error("--require-tier must be 1.1, 1.2, or 2.0");
            }
            else if(arg=="--require-tier") throw std::runtime_error("--require-tier may be specified only once");
            else if(arg=="--region" && i+4<argc && !regionEnabled) {
                regionEnabled=true;
                regionX=std::stoi(argv[++i]); regionY=std::stoi(argv[++i]);
                regionWidth=std::stoi(argv[++i]); regionHeight=std::stoi(argv[++i]);
            }
            else if(arg=="--region-output" && i+1<argc && !regionOutputSpecified) {
                regionOutputSpecified=true;
                regionOutputMode=argv[++i];
                if(regionOutputMode!="full" && regionOutputMode!="crop")
                    throw std::runtime_error("--region-output must be full or crop");
            }
            else if(arg=="--light-mix") { lightMix=true; collect=false; staticNoStats=true; }
            else if(arg=="--denoise-aov" && i+1<argc && denoiseAovPath.empty()) { denoiseAovPath=argv[++i]; if(denoiseAovPath.empty()) throw std::runtime_error("empty denoise AOV path"); collect=false; staticNoStats=true; }
            else if(arg=="--emission-aov" && i+1<argc && emissionAovPath.empty()) { emissionAovPath=argv[++i]; if(emissionAovPath.empty()) throw std::runtime_error("empty emission AOV path"); collect=false; staticNoStats=true; }
            else if(arg=="--env-nee") environmentNee=true;
            else if(arg=="--env-uniform-share" && i+1<argc && !environmentShareSpecified) {
                environmentShareSpecified=true;
                std::string value=argv[++i]; size_t consumed=0;
                environmentUniformShare=std::stod(value,&consumed);
                if(consumed!=value.size() || !std::isfinite(environmentUniformShare) ||
                   environmentUniformShare<1e-6 || environmentUniformShare>1)
                    throw std::runtime_error("--env-uniform-share requires a finite value in [1e-6,1]");
            }
            else if(arg=="--stochastic-albedo") stochasticAlbedo=true;
            else if(arg=="--stochastic-normal") stochasticNormal=true;
            else if(arg=="--checker" && i+1<argc) {
                std::string value=argv[++i];
                if(value!="fixed" && value!="cone") throw std::runtime_error("Checker must be fixed or cone");
                checkerMode=value=="fixed" ? 1 : 2;
            }
            else if(arg=="--omm-demo") {
#ifdef RT_OMM_DXR
                ommDemo=true;
#else
                throw std::runtime_error("--omm-demo requires the Agility build with the OMM DXC path");
#endif
            }
            else if(arg=="--alpha-cutout" || arg=="--omm-alpha") {
#ifdef RT_OMM_DXR
                if(arg=="--alpha-cutout") alphaCutout=true;
                else ommAlpha=true;
#else
                throw std::runtime_error("alpha cutout modes require the Agility build with the OMM DXC path");
#endif
            }
            else if(arg=="--rr-depth" && i+1<argc) { rr=std::stoi(argv[++i]); if(rr<1) throw std::runtime_error("Invalid RR depth"); }
            else if(arg=="--ris-candidates" && i+1<argc) {
                int n=std::stoi(argv[++i]);
                if(n<1 || n>64) throw std::runtime_error("RIS candidates must be 1..64");
                risCandidates=unsigned(n);
            }
            else if(arg=="--ris-neighbors" && i+1<argc) {
                risNeighbors=argv[++i];
                if(risNeighbors!="pair" && risNeighbors!="match")
                    throw std::runtime_error("expected pair or match");
            }
            else if(arg=="--spatial-ris" && i+1<argc) {
                int n=std::stoi(argv[++i]);
                if(n<1 || n>64) throw std::runtime_error("Spatial RIS candidates must be 1..64");
                risCandidates=unsigned(n); spatialRis=true;
            }
            else if(arg=="--reproject-moving-sphere") reprojectMovingSphere=true;
            else if(arg=="--previous-sphere-shift" && i+1<argc) {
                previousSphereShift=std::stof(argv[++i]); changePreviousSphere=true;
                if(!std::isfinite(previousSphereShift)) throw std::runtime_error("Invalid previous sphere shift");
            }
            else if(arg=="--previous-light-index" && i+1<argc) {
                int index=std::stoi(argv[++i]);
                if(index<0) throw std::runtime_error("Previous light index must be nonnegative");
                previousLightIndex=unsigned(index);
            }
            else if(arg=="--previous-light-scale" && i+1<argc) {
                previousLightScale=std::stof(argv[++i]); changePreviousLight=true;
                if(!std::isfinite(previousLightScale) || previousLightScale<0)
                    throw std::runtime_error("Previous light scale must be finite and nonnegative");
            }
            else if(arg=="--previous-light-geometry-changed") previousLightGeometryChanged=true;
            else if(arg=="--temporal-ris" && i+2<argc) {
                int n=std::stoi(argv[++i]);
                if(n<1 || n>64) throw std::runtime_error("Temporal RIS candidates must be 1..64");
                risCameraShift=std::stof(argv[++i]);
                if(!std::isfinite(risCameraShift)) throw std::runtime_error("Invalid RIS camera shift");
                risCandidates=unsigned(n); spatialRis=temporalRis=true;
            }
            else if(arg=="--direct-bound" && i+1<argc) bound=std::stod(argv[++i]);
            else if(arg=="--direct-budget" && i+1<argc) budget=std::stof(argv[++i]);
            else if(arg=="--shadow-roulette" && i+1<argc) roulette=std::stof(argv[++i]);
            else if(arg=="--stream-tlas" && i+1<argc) {
                streamTlas=argv[++i];
                if(streamTlas!="rebuild" && streamTlas!="allow" && streamTlas!="update")
                    throw std::runtime_error("--stream-tlas expects rebuild, allow or update");
            }
            else if(arg=="--stream" && i+3<argc) {
                trajectory=argv[++i]; slots=std::stoi(argv[++i]); recursive=std::stoi(argv[++i]);
            }
            else if(arg=="--mirror-filter" && i+2<argc) {
                filterKind=std::stoul(argv[++i]); filterSigma=std::stof(argv[++i]);
                if((filterKind<1 || filterKind>8) || !(filterSigma>=1e-5f && filterSigma<=1000))
                    throw std::runtime_error("expected filter kind 1..8 and valid scale");
            }
            else if(arg=="--sample-lanes" && i+1<argc) sampleLanes=std::stoi(argv[++i]);
            else if(arg=="--strata-shadow") strataShadow=true;
            else if(arg=="--digit-shift") digitShift=true;
            else if(arg=="--prefix-depth" && i+1<argc) prefixDepth=std::stoi(argv[++i]);
            else if(arg=="--terminal-nee") terminalNee=true;
            else if(arg=="--device-lights") deviceLights=true;
            else if(arg=="--clear-segments") clearSegments=true;
            else if(arg=="--audit-clear") clearSegments=auditClear=true;
            else if(arg=="--grid-scale" && i+1<argc) gridFactor=std::stoi(argv[++i]);
            else if(arg=="--grid-fit") gridFit=true;
            else if(arg=="--sample-budget" && i+1<argc) budgetPath=argv[++i];
            else if(arg=="--guard-tree") guardTree=guardCV=emitterCV=true;
            else if(arg=="--guard-fraction") guardFraction=guardTree=guardCV=emitterCV=true;
            else if(arg=="--guard-cv") guardCV=emitterCV=true;
            else if(arg=="--emitter-cv") emitterCV=true;
            else if(arg=="--probe-base" && i+1<argc) probeBase=std::stoi(argv[++i]);
            else if(arg=="--probe" && i+1<argc) probe=std::stoi(argv[++i]);
            else if(arg=="--formula" && i+1<argc) formula=std::stoi(argv[++i]);
            else if(arg=="--paired-transport" && i+1<argc) pairedTransport=argv[++i];
            else if(arg=="--paired-resident") pairedResident=true;
            else if(arg=="--half-indirect") halfIndirect=true;
            else if(arg=="--pipeline-setup") pipelineSetup=true;
            else if(arg=="--frame-pipeline") framePipeline=copyQueue=asyncReadback=true;
            else if(arg=="--copy-queue") copyQueue=true;
            else if(arg=="--async-readback") asyncReadback=true;
            else if(arg=="--gpu-mean") gpuMean=true;
            else if(arg=="--adaptive-error" && i+1<argc) {
                std::string value=argv[++i]; size_t end=0;
                adaptiveError=std::stof(value,&end);
                if(end!=value.size() || !(adaptiveError>0 && adaptiveError<=1))
                    throw std::runtime_error("--adaptive-error expects (0,1]");
                gpuMean=true;
            }
            else if(arg=="--gpu-sum") gpuSum=true;
            else if(arg=="--submit-passes" && i+1<argc) {
                const std::string count=argv[++i];
                if(count.size()!=1 || count[0]<'1' || count[0]>'4')
                    throw std::runtime_error("--submit-passes expects 1..4");
                submitPasses=count[0]-'0';
            }
            else if(arg=="--gpu-tiles") gpuTiles=true;
            else if(arg=="--indirect-tiles" && i+1<argc) {
                indirectTiles=argv[++i];
                if(indirectTiles.empty()) throw std::runtime_error("empty indirect tile path");
            }
            else if(arg=="--albedo-budget") albedoBudget=true;
            else if(arg=="--quarter-indirect") quarterIndirect=true;
            else if(arg=="--shadow-tiles") shadowTiles=true;
            else if(arg=="--uniform-volume") uniformVolume=true;
            else if(arg=="--cost-shadow") costShadow=true;
            else if(arg=="--cost-shadow-tau" && i+1<argc) {
                std::string value=argv[++i];
                size_t end=0;
                costShadowTau=std::stof(value,&end);
                if(end!=value.size() || !(costShadowTau>=1e-6f && costShadowTau<=1e6f))
                    throw std::runtime_error("--cost-shadow-tau expects a finite value in [1e-6,1e6]");
            }
            else if(arg=="--coherent-pairs") coherentPairs=true;
            else if(arg=="--batch-passes" && i+1<argc) {
                std::string count=argv[++i];
                size_t consumed=0;
                batchPasses=std::stoi(count,&consumed);
                batchRequested=true;
                if(consumed!=count.size() || batchPasses<1 || batchPasses>4096)
                    throw std::runtime_error("--batch-passes expects 1..4096");
            }
            else if(arg=="--resident" && i+1<argc) {
                measures=std::stoi(argv[++i]);
                if(measures<1 || measures>10000) throw std::runtime_error("Invalid resident count");
            } else if(arg=="--mirror-history" && i+6<argc) {
                previous=argv[++i]; mode=std::stoi(argv[++i]); channels=std::stoi(argv[++i]);
                for(float& x:motion) x=std::stof(argv[++i]);
                if(mode<1 || mode>18 || channels<2 || channels>3) throw std::runtime_error("Invalid history mode");
            }
            else if(arg=="--mirror-weights" && i+1<argc) weightFile=argv[++i];
            else if(arg=="--mirror-edge") edgeHistory=true;
            else if(arg=="--light-sampling" && i+1<argc) emitter=argv[++i];
            else if(arg=="--path-sobol") pathMode="full";
            else if(arg=="--path-mode" && i+1<argc) pathMode=argv[++i];
            else if(arg=="--camera-mj") cameraFlags=128|4096;
            else if(arg=="--camera-cmj") cameraFlags=128|8192;
            else if(arg=="--camera-sobol") cameraFlags=128|16384;
            else if(arg=="--camera-iid") cameraFlags=128;
            else if(arg=="--camera-strata") cameraFlags=128|256;
            else if(arg=="--camera-pair") cameraFlags=128|512;
            else if(arg=="--camera-center" && centerMode==0) centerMode=2;
            else if(arg=="--camera-center-no-reuse" && centerMode==0) centerMode=1;
            else if(arg=="--camera-center" || arg=="--camera-center-no-reuse")
                throw std::runtime_error("choose one camera-center mode");
            else if(arg=="--eager-shadows") eager=true;
            else if(arg=="--specialize") requestFast=true;
            else if(arg=="--compact-faces") compactFaces=true;
            else if(arg=="--compact-mesh") compactMesh=true;
            else if(arg=="--trace-mesh") traceMesh=true;
            else if(arg=="--object-runs") objectRuns=true;
            else if(arg=="--blas-policy" && i+1<argc) {
                blasPolicy=argv[++i];
                if(blasPolicy!="trace" && blasPolicy!="build" && blasPolicy!="memory")
                    throw std::runtime_error("Expected BLAS policy trace, build or memory");
            }
            else if(arg=="--index-vertices") indexVertices=true;
            else if(arg=="--no-stats") collect=false;
            else if(arg=="--static-no-stats") staticNoStats=true;
            else if(arg=="--ablate-no-shadow-traversal") noShadowTraversal=true;
            else if(arg=="--sequence" && i+3<argc) {
                sequence=argv[++i]; policy=argv[++i]; tau=std::stof(argv[++i]);
                if((policy!="adaptive" && policy!="partial" && policy!="full" && policy!="fresh") ||
                   !std::isfinite(tau) || tau<0) throw std::runtime_error("Invalid sequence options");
            }
            else if(arg=="--wave-stats") wave=true;
            else if(arg=="--wavefront-primary") { wavefrontPrimary=true; collect=false; staticNoStats=true; }
            else if(arg=="--wavefront-compact") { wavefrontPrimary=wavefrontCompact=true; collect=false; staticNoStats=true; }
            else if(arg=="--wavefront-bounce") { wavefrontPrimary=wavefrontBounce=true; collect=false; staticNoStats=true; }
            else if(arg=="--wavefront-transport") { wavefrontPrimary=wavefrontBounce=wavefrontTransport=true; collect=false; staticNoStats=true; }
            else if(arg=="--wavefront-transport-grouped") { wavefrontPrimary=wavefrontBounce=wavefrontTransport=wavefrontTransportGrouped=true; collect=false; staticNoStats=true; }
            else if(arg=="--wavefront-transport-2bounce") { wavefrontPrimary=wavefrontBounce=wavefrontTransport=wavefrontTransportTwoBounce=true; collect=false; staticNoStats=true; }
            else if(arg=="--wavefront-transport-2bounce-indirect") { wavefrontPrimary=wavefrontBounce=wavefrontTransport=wavefrontTransportTwoBounce=wavefrontIndirect=true; collect=false; staticNoStats=true; }
            else if(arg=="--ser") ser=raygen=true;
            else if(arg=="--raygen") raygen=true;
            else if(arg=="--density-grid" && i+1<argc) grid=argv[++i];
            else if(arg=="--grid-flat") flat=true;
            else if(arg=="--grid-view") viewGrid=true;
            else if(arg=="--grid-auto") autoGrid=true;
            else if(arg=="--spread") spread=true;
            else if(arg=="--pupil-interval") pupilInterval=true;
            else if(arg=="--sphere-projection") sphereProjection=true;
            else if(arg=="--sphere-grid" && i+2<argc) {
                int n=std::stoi(argv[++i]),m=std::stoi(argv[++i]);
                if(n<2 || n>512 || m<1 || m>n) throw std::runtime_error("Invalid grid dimensions");
                side=UINT(n); rows=UINT(m);
            }
            else if(arg=="--ptlas") ptlas=true;
            else if(arg=="--move-spheres" && i+1<argc) { move=true; shift=std::stof(argv[++i]); }

            else throw std::runtime_error("Unknown option: "+arg);
        }
#ifdef RT_AGILITY_PREVIEW
        if((packetVariant==".nilefast" || packetVariant==".nilelight" || packetVariant==".nilepair" || packetVariant==".nileprotect") && spp!=2)
            throw std::runtime_error("NILE pair specialization requires 2 spp");
        if(!packetVariant.empty() && (glassFit || blockerPolicy || materialOrder || crossTile || clasStf ||
                                      compressedVertices || mixedClas || gpuQuant || deviceClas))
            throw std::runtime_error("Packet experiments require standalone FP32 CLAS");
        if(glassFit && (materialOrder || crossTile || clasStf || blockerPolicy))
            throw std::runtime_error("Glass fit requires a standalone CLAS variant");
        if(blockerPolicy && (materialOrder || crossTile || clasStf || compressedVertices || mixedClas || gpuQuant || deviceClas))
            throw std::runtime_error("Shadow witnesses require original FP32 geometry and standalone ordering");
        if(crossTile && (materialOrder || clasStf)) throw std::runtime_error("Cross-tile order excludes material order and STF");
        if(materialOrder && clasStf) throw std::runtime_error("Material order excludes STF");
        if((clasAtrous || clasOrder || clasStf) && (!clasFrames || comboAuto || objectPositions))
            throw std::runtime_error("CLAS experiments require --clas-frames without position fetch or automatic mode");
        if(clasFrames && (measures || batchPasses!=1 || copyQueue || risCandidates || raygen || mode ||
           !trajectory.empty() || !sequence.empty() || pathWave || wavefrontPrimary || gpuSum || gpuMean ||
           !collect || probe || formula || studioService || side>128))
            throw std::runtime_error("--clas-frames requires ordinary inline CLAS with stats and grid <=128");
        if(comboAuto && (objectPositions || compressedVertices || useClusterTemplates || gpuClusterArgs ||
                         relocateClas || gpuQuant || deviceClas || !vertexCacheDir.empty() || autoCluster || morton))
            throw std::runtime_error("--clas-combo-auto accepts only direct or mixed CLAS");
        if(deviceClas && (!mixedClas || gpuQuant || !vertexCacheDir.empty()))
            throw std::runtime_error("--device-clas needs mixed CLAS without CPU cache or --gpu-quant");
        if(!vertexCacheDir.empty() && (!mixedClas || gpuQuant))
            throw std::runtime_error("--vertex-cache needs CPU mixed CLAS");
        if(gpuQuant && !mixedClas) throw std::runtime_error("--gpu-quant needs mixed CLAS");
        if(mixedClas && (compressedVertices || useClusterTemplates || gpuClusterArgs || relocateClas || (objectPositions && !deviceClas)))
            throw std::runtime_error("--mixed-clas requires direct, unmodified CLAS");
        if(translatePartitions && (!move || !trajectory.empty())) throw std::runtime_error("use --move-spheres with translation");
        if(compressedVertices && (gpuClusterArgs || useClusterTemplates))
            throw std::runtime_error("use CPU-generated direct CLAS records");
        if(useClusterTemplates && gpuClusterArgs) throw std::runtime_error("Select one GPU cluster build mode");
#endif
        if(requiredTier==12) {
#ifndef RT_DXR_HAS_TIER_12
            throw std::runtime_error("This build uses Windows SDK headers without DXR tier 1.2; rebuild with a newer Windows SDK");
#endif
        }
        if(requiredTier==20) {
#ifdef RT_AGILITY_PREVIEW
            requireClusters=true;
#else
            throw std::runtime_error("DXR tier 2.0 requires the rt_dxr_agility preview runtime");
#endif
        }
        if(framePipeline && (batchPasses<2 || gpuTiles))
            throw std::runtime_error("--frame-pipeline requires a beauty batch of at least two passes without GPU tiles");
        if(copyQueue && gpuSum) throw std::runtime_error("--copy-queue requires CPU readback");
        if(interactive) {
            if(studioService && (!pathWave || !studioServiceSupported(pathFlags,true) || liveHistory))
                throw std::runtime_error("studio service needs local native adaptive Wavefront");
            if(measures || batchPasses!=1 || (pathWave && !studioService) || copyQueue || probe ||
               formula || mode || !sequence.empty() || gpuMean || gpuSum || pairedResident)
                throw std::runtime_error("--interactive requires a single plain beauty dispatch");
            measures=1;
        }
        bool previewRuntime=false,previewFeaturesEnabled=false,clustersPtlasSupported=false;
#ifdef RT_AGILITY_PREVIEW
        previewRuntime=true;
        const UUID previewFeatures[] = {D3D12ExperimentalShaderModels, D3D12RaytracingPreview};
        HRESULT enable = D3D12EnableExperimentalFeatures(2, previewFeatures, nullptr, nullptr);
        previewFeaturesEnabled=SUCCEEDED(enable);
        if (FAILED(enable) && (requireClusters || ommDemo || ommAlpha)) check(enable, "Enable DXR preview");
#else
        if (requireClusters || ptlas) throw std::runtime_error("Use rt_dxr_agility for DXR 2.0");
#endif
        std::future<std::unique_ptr<Device>> initializing;
        // The preview runtime must enable experimental features before device creation.
        // Large scene loads can outlast the initial device clock boost.
        const bool lateInit=pipelineSetup && pathWave && !interactive && std::getenv("RT_LATE_DEVICE");
        const bool overlapTail=lateInit && std::string(std::getenv("RT_LATE_DEVICE"))=="tail";
        auto startDevice=[=] {
            return std::make_unique<Device>(ommDemo || ommAlpha,requiredTier,adapterIndex);
        };
        if(!lateInit && (pipelineSetup || std::getenv("RT_OVERLAP_INIT")))
            initializing=std::async(std::launch::async,startDevice);
        SceneUpload upload;
        const auto loadStart=std::chrono::steady_clock::now();
        if(overlapTail) {
            // Start the device during a long load, or immediately on completion
            // of a short one. Do not introduce a fixed sleep or GPU warmup.
            auto loading=std::async(std::launch::async,[&]{ upload.load(scene,argv[1],pipelineSetup); });
            loading.wait_for(std::chrono::milliseconds(1500));
            initializing=std::async(std::launch::async,startDevice);
            loading.get();
        } else {
            upload.load(scene,argv[1],pipelineSetup);
        }
        const double sceneLoadMs=std::chrono::duration<double,std::milli>(
            std::chrono::steady_clock::now()-loadStart).count();
        if(lateInit && !overlapTail) initializing=std::async(std::launch::async,startDevice);
        if(!scene.opacityPixels.empty()) {
            if(ommAlpha || ommDemo) throw std::runtime_error("opacity-map currently supports the alpha-cutout path, not OMM modes");
            alphaCutout=true;
        }
        if(!std::isfinite(budget) || !std::isfinite(roulette) || budget<0 || roulette<0 ||
           (budget>0)+(roulette>0)+(bound>0)>1 || ((budget>0 || roulette>0) && !sequence.empty()))
            throw std::runtime_error("Use one shadow policy per single-frame render");
        if(!scene.photometryData.empty() &&
           (emitterCV || guardCV || risCandidates || spatialRis || temporalRis || mode || recursive ||
            !sequence.empty() || wavefrontPrimary || wavefrontCompact ||
            wavefrontBounce || wavefrontTransport || raygen || probe))
            throw std::runtime_error("photometric profiles currently require ordinary path tracing without CV, RIS, wavefront, or reflection-history experiments");
        uint32_t seed=uint32_t(std::stoull(argv[4]));
        if(batchRequested && wave && !collect)
            throw std::runtime_error("batch --wave-stats conflicts with --no-stats");
        if(batchRequested && !batchCompatible)
            throw std::runtime_error("batch requires unique inline beauty, roulette or compact mesh options");
        if(quarterIndirect && (halfIndirect || batchPasses<2 || spp%4))
            throw std::runtime_error("--quarter-indirect needs a batch, spp divisible by four and no --half-indirect");
        if(batchOptions.count("--cost-shadow-tau") && !costShadow)
            throw std::runtime_error("--cost-shadow-tau requires --cost-shadow");
        if(shadowTiles && !costShadow)
            throw std::runtime_error("--shadow-tiles requires --cost-shadow");
        if(albedoBudget && (halfIndirect || quarterIndirect || batchPasses<2 || spp%8))
            throw std::runtime_error("--albedo-budget needs a batch, spp divisible by eight and no fixed indirect budget");
        const bool tileBudget=!indirectTiles.empty();
        if(tileBudget && (albedoBudget || quarterIndirect || halfIndirect || batchPasses<2 || spp%8))
            throw std::runtime_error("--indirect-tiles needs a batch, spp divisible by eight and no other indirect budget");
        if(varianceGuard && !adaptiveError)
            throw std::runtime_error("guarded sampling requires --adaptive-error");
        if(gpuMean && (batchPasses<2 || gpuSum || gpuTiles || asyncReadback || copyQueue ||
                       halfIndirect || quarterIndirect || albedoBudget || tileBudget || costShadow))
            throw std::runtime_error("--gpu-mean requires a plain beauty batch without other accumulation or budget modes");
        if(batchOptions.count("--submit-passes") && !gpuSum && !gpuMean)
            throw std::runtime_error("--submit-passes requires --gpu-sum or --gpu-mean");
        if(asyncReadback && (batchPasses<2 || gpuSum || submitPasses!=1))
            throw std::runtime_error("--async-readback needs --batch-passes >=2 and one CPU-summed pass per submission");
        if(gpuSum && batchPasses<2) throw std::runtime_error("--gpu-sum requires at least two batch passes");
        if(gpuTiles && (tileBudget || albedoBudget || quarterIndirect || halfIndirect || batchPasses<2 || spp%8))
            throw std::runtime_error("--gpu-tiles needs a batch, spp divisible by eight and no other indirect budget");
        if(coherentPairs && !halfIndirect && !quarterIndirect && !albedoBudget && !tileBudget && !gpuTiles)
            throw std::runtime_error("--coherent-pairs needs a reduced indirect budget");
        if(costShadow && batchPasses<2)
            throw std::runtime_error("--cost-shadow requires --batch-passes >= 2");
        if(halfIndirect && (batchPasses<2 || spp%2))
            throw std::runtime_error("--half-indirect requires even spp and a batch of two or more passes");
        if(uint64_t(seed)+batchPasses-1>UINT32_MAX) throw std::runtime_error("pass seed overflow");
        if(lodSession && (!gpuMean || batchPasses!=2 || submitPasses!=2 || rayLod || detailLod ||
                          collect || copyQueue || resample || adaptiveError || seed>UINT32_MAX-7))
            throw std::runtime_error("--lod-session needs two ordinary GPU mean passes per submission");
        if((lodSession || rayLod || detailLod) && (rr || pairedRR || requestFast || wavefrontPrimary || raygen ||
                      transportPolicy || roomProfile || scene.medium.enabled || halfIndirect || quarterIndirect ||
                      albedoBudget || gpuTiles || tileBudget))
            throw std::runtime_error("--ray-lod needs ordinary surface paths without other roulette or indirect budgets");
        if(spp<1 || depth<1 || depth>1024 || rr<0 || rr>=0x01000000 || !std::isfinite(bound) || bound<0) throw std::runtime_error("Invalid render settings");
        const bool spectral=!spectrum.first.empty();
        const bool spectralPair=!spectrum.second.empty();
        const uint64_t mixPixels=uint64_t(scene.width)*uint64_t(scene.height);
        const uint64_t mixLayers=uint64_t(scene.lights.size())+2;
        // HLSL indexes the structured output with uint. Check before multiplying,
        // then include GPU output, readback and the peak host layer vectors.
        const bool mixTooLarge=lightMix && (mixPixels==0 || mixLayers>UINT32_MAX/mixPixels ||
            mixPixels*(mixLayers*32+(mixLayers+3)*sizeof(Vec))>1024ull*1024*1024);
        const bool linkedAlpha=alphaCutout && !scene.opacityPixels.empty();
        const bool denoiseAov=!denoiseAovPath.empty();
        const bool emissionAov=!emissionAovPath.empty();
        const bool guideAov=denoiseAov || emissionAov;
        if(pupilInterval && (!scene.aperture || !scene.pupilShift || guideAov || lightMix || spectral ||
                             wavefrontPrimary || wavefrontCompact || wavefrontBounce || wavefrontTransport ||
                             raygen || probe || !sequence.empty()))
            throw std::runtime_error("--pupil-interval requires clipped inline single-frame beauty");
        if(regionOutputMode=="crop" && !regionEnabled)
            throw std::runtime_error("--region-output crop requires --region");
        if(regionEnabled) {
            const int64_t right=int64_t(regionX)+regionWidth,bottom=int64_t(regionY)+regionHeight;
            if(regionX<0 || regionY<0 || regionWidth<=0 || regionHeight<=0 || right>scene.width || bottom>scene.height)
                throw std::runtime_error("--region must be a positive rectangle inside the scene resolution");
            // The region uses otherwise idle group constants in the inline, single-frame path.
            if(lightMix || environmentNee || spectral || scene.medium.enabled || wavefrontPrimary || wavefrontCompact ||
               wavefrontBounce || wavefrontTransport || raygen || requireClusters || preferClusters || autoCluster || ptlas ||
               requestFast || mode || recursive || pairedResident || !pairedTransport.empty() || !trajectory.empty() ||
               !sequence.empty() || risCandidates || spatialRis || temporalRis || emitterCV || clearSegments || auditClear ||
               formula || (probe && probe!=7) || sampleLanes!=1)
                throw std::runtime_error("--region requires ordinary single-frame inline tracing or probe 7");
            if(regionOutputMode=="crop" && (emissionAov || spectral || spectralPair))
                throw std::runtime_error("--region-output crop supports beauty, denoise AOV, and probe 7; emission and spectral sidecars require full output");
        }
        if(probe==7) {
            if(scene.primitives.size()>UINT32_MAX || scene.materials.size()>UINT32_MAX)
                throw std::runtime_error("probe 7 ID AOV exceeds 32-bit indices");
            if(mixPixels>UINT32_MAX/6u || mixPixels>(1024ull*1024*1024)/(2*96))
                throw std::runtime_error("probe 7 ID AOV exceeds 32-bit indexing or 1 GiB output/readback budget");
            if(wavefrontPrimary || wavefrontCompact || wavefrontBounce || wavefrontTransport ||
               raygen || autoCluster || requireClusters || preferClusters || ptlas || scene.medium.enabled ||
               alphaCutout || ommAlpha || ommDemo || lightMix || environmentNee || checkerMode ||
               stochasticAlbedo || stochasticNormal || spectrum.count || !spectrum.first.empty() ||
               !spectrum.second.empty() || formula || sampleLanes!=1 || noShadowTraversal ||
               risCandidates || spatialRis || temporalRis || scene.hasLinks() ||
               !scene.albedoPixels.empty() || !scene.normalPixels.empty() || !scene.envPixels.empty() ||
               std::any_of(scene.primitives.begin(),scene.primitives.end(),[](const Primitive& p){return p.hasNormals;}))
                throw std::runtime_error("probe 7 ID AOV requires ordinary opaque inline surface tracing without texture, link, spectral, or specialized shader variants");
            const std::string prefix=argv[2];
            if(std::filesystem::exists(prefix+".primitive.u32le") ||
               std::filesystem::exists(prefix+".material.u32le"))
                throw std::runtime_error("probe 7 ID AOV output exists; refusing to overwrite");
        }
        if(roomShader && (argc!=(measures?12:10) || !compactMesh || collect || !localScene ||
                          std::count(argv+6,argv+argc,std::string("--no-stats"))!=1 ||
                          scene.medium.enabled || std::none_of(scene.materials.begin(),scene.materials.end(),
                              [](const auto& m){return m.albedoMap>=0;}) || !scene.normalPixels.empty() ||
                          !scene.envPixels.empty() || scene.hasLinks()))
            throw std::runtime_error("room benchmark requires mapped interiors, --compact-mesh --no-stats --local-scene with optional --resident N");
        if(matchedCenter && (argc!=10 || spp!=1 || !compactMesh || collect || !localScene ||
                             scene.medium.enabled || !scene.albedoPixels.empty() || !scene.normalPixels.empty() ||
                             !scene.envPixels.empty() || scene.hasLinks()))
            throw std::runtime_error("--matched-center requires an untextured comparison scene, 1 spp, --compact-mesh --no-stats --local-scene only");
        if(centerMode && (probe!=7 || spp!=1 || cameraFlags || measures!=1))
            throw std::runtime_error("camera-center modes require probe 7, exactly 1 spp, no other camera sampler, and --resident 1");
        if(guideAov) {
            const auto beauty=std::filesystem::absolute(argv[2]).lexically_normal();
            const auto statsPath=std::filesystem::absolute(std::string(argv[2])+".json").lexically_normal();
            const auto albedo=std::filesystem::absolute(denoiseAovPath+".albedo.pfm").lexically_normal();
            const auto normal=std::filesystem::absolute(denoiseAovPath+".normal.pfm").lexically_normal();
            const auto emission=emissionAov ? std::filesystem::absolute(emissionAovPath).lexically_normal() : std::filesystem::path{};
            if((denoiseAov && (beauty==albedo || beauty==normal || statsPath==albedo || statsPath==normal || std::filesystem::exists(albedo) || std::filesystem::exists(normal))) ||
               (emissionAov && (beauty==emission || statsPath==emission || std::filesystem::exists(emission) || (denoiseAov && (emission==albedo || emission==normal)))))
                throw std::runtime_error("AOV output exists or conflicts with another output");
            if(mixPixels==0 || mixPixels>UINT32_MAX/4u || mixPixels>(1024ull*1024*1024)/(4*32+4*sizeof(Vec)))
                throw std::runtime_error("denoise AOV exceeds 32-bit indices or 1 GiB working set");
            if(lightMix || scene.medium.enabled || spectral || checkerMode ||
               (alphaCutout && !linkedAlpha) || ommAlpha || ommDemo || requestFast || risCandidates || spatialRis || temporalRis ||
               wavefrontPrimary || wavefrontCompact || wavefrontBounce || wavefrontTransport || raygen || requireClusters || preferClusters || ptlas ||
               formula || probe || mode || recursive || pairedResident || !pairedTransport.empty() || !trajectory.empty() ||
               move || side!=1 || autoCluster || morton || noShadowTraversal || emitter!="uniform" || pathMode!="off" ||
               !budgetPath.empty() || emitterCV || guardCV || clearSegments || auditClear || deviceLights ||
               bound || budget || roulette || eager || prefixDepth || digitShift || strataShadow || sampleLanes!=1 ||
               stochasticAlbedo || stochasticNormal || !sequence.empty() || measures || terminalNee || rr || wave)
                throw std::runtime_error("denoise AOV requires ordinary inline RGB surface tracing without Light Mix");
        }
        if(environmentShareSpecified && !environmentNee)
            throw std::runtime_error("--env-uniform-share requires --env-nee");
        if(environmentNee && (!scene.hasEnv() || scene.medium.enabled || spectral ||
           checkerMode || (alphaCutout && !linkedAlpha) || ommAlpha || ommDemo || requestFast ||
           risCandidates || spatialRis || temporalRis || wavefrontPrimary || wavefrontCompact ||
           wavefrontBounce || wavefrontTransport || raygen || requireClusters || preferClusters || ptlas ||
           formula || probe || mode || recursive || pairedResident || !pairedTransport.empty() || !trajectory.empty() ||
           move || side!=1 || autoCluster || morton || noShadowTraversal || emitter!="uniform" || pathMode!="off" ||
           !budgetPath.empty() || emitterCV || guardCV || clearSegments || auditClear || deviceLights ||
           bound || budget || roulette || eager || prefixDepth || digitShift || strataShadow || sampleLanes!=1 ||
           stochasticAlbedo || stochasticNormal || !sequence.empty() || measures || terminalNee || wave))
            throw std::runtime_error("--env-nee requires an environment and ordinary inline RGB surface tracing");
        if(lightMix && (scene.medium.enabled || spectral ||
           mixTooLarge || std::filesystem::exists(argv[2]) ||
           checkerMode || (alphaCutout && !linkedAlpha) || ommAlpha || ommDemo || requestFast || risCandidates || spatialRis || temporalRis ||
           wavefrontPrimary || wavefrontCompact || wavefrontBounce || wavefrontTransport || raygen || requireClusters || preferClusters || ptlas ||
           formula || probe || mode || recursive || pairedResident || !pairedTransport.empty() || !trajectory.empty() ||
           move || side!=1 || autoCluster || morton || noShadowTraversal || emitter!="uniform" || pathMode!="off" ||
           !budgetPath.empty() || emitterCV || guardCV || clearSegments || auditClear || deviceLights ||
           bound || budget || roulette || eager || prefixDepth || digitShift || strataShadow || sampleLanes!=1 ||
           stochasticAlbedo || stochasticNormal || !sequence.empty() || measures || terminalNee || rr || wave))
            throw std::runtime_error("--light-mix needs a new output directory, 32-bit layer indices, <=1 GiB working set and ordinary inline RGB surfaces");
        if(scene.hasLinks() && (spectral || scene.medium.enabled ||
           checkerMode || (alphaCutout && !linkedAlpha) || ommAlpha || ommDemo || requestFast || risCandidates || spatialRis || temporalRis ||
           wavefrontPrimary || wavefrontCompact || wavefrontBounce || wavefrontTransport || raygen || requireClusters || preferClusters || ptlas ||
           formula || probe || mode || recursive || pairedResident || !pairedTransport.empty() || !trajectory.empty() ||
           move || side!=1 || autoCluster || morton || noShadowTraversal || emitter!="uniform" || pathMode!="off" ||
           !budgetPath.empty() || emitterCV || guardCV || clearSegments || auditClear || deviceLights ||
           bound || budget || roulette || eager || prefixDepth || digitShift || strataShadow || sampleLanes!=1 ||
           stochasticAlbedo || stochasticNormal || (!sequence.empty() && policy!="full" && policy!="fresh")))
            throw std::runtime_error("light/shadow links require ordinary inline RGB surface tracing; sequence supports full or fresh");
        spectrum.validate(depth,terminalNee,prefixDepth);
        if(spectrum.count && !cameraFlags) cameraFlags=128; // reseed at each sample to match a separate render
        if((spectralPair || spectrum.count) && (rr || budget || bound || roulette || !budgetPath.empty()))
            throw std::runtime_error("multiple spectral outputs require fixed sampling without roulette");
        if(spectral) {
            if(wavefrontPrimary || wavefrontCompact || wavefrontBounce || wavefrontTransport ||
               probe || formula || checkerMode || ommDemo || alphaCutout || ommAlpha || risCandidates ||
               spatialRis || temporalRis || raygen || requireClusters || preferClusters || requestFast ||
               staticNoStats || noShadowTraversal || sampleLanes!=1 || mode || !trajectory.empty() ||
               !sequence.empty() || pairedResident || !pairedTransport.empty() || emitterCV || guardCV ||
               !grid.empty() || std::any_of(scene.primitives.begin(),scene.primitives.end(),
                                             [](const Primitive& p){return p.hasNormals;}))
                throw std::runtime_error("spectral transport requires the standard inline surface shader");
            scene.prepareSpectral(spectrum.first,depth,spectrum.second);
        }
        if(collect && double(scene.width)*scene.height*spp*depth>double(UINT32_MAX))
            throw std::runtime_error("GPU counters may overflow; reduce image size or samples, or use --no-stats");
        if(int(ommDemo)+int(alphaCutout)+int(ommAlpha)>1)
            throw std::runtime_error("Choose only one OMM or alpha-cutout mode");
        if(sphereProjection && raygen)
            throw std::runtime_error("--sphere-projection requires inline ray queries");
        if(wavefrontPrimary && (spp!=1 || depth!=(wavefrontTransportTwoBounce?3:wavefrontBounce?2:1) || probe || formula || checkerMode || ommDemo || alphaCutout || ommAlpha ||
           risCandidates || spatialRis || temporalRis || scene.medium.enabled || raygen || requireClusters || preferClusters || requestFast ||
           noShadowTraversal || sampleLanes!=1 || move || ptlas || !sequence.empty() || !trajectory.empty() || mode ||
           recursive || bound || budget || roulette || emitterCV || guardCV || deviceLights || pathMode!="off" || eager))
            throw std::runtime_error("Wavefront modes require 1 spp, supported depth and ordinary static surface rendering");
        auto deviceOwner=initializing.valid() ? initializing.get() : std::make_unique<Device>(ommDemo || ommAlpha,requiredTier,adapterIndex);
        Device& d=*deviceOwner;
        d.retireBuildScratch=pipelineSetup && pathWave && !interactive &&
            !std::getenv("RT_CONTIGUOUS_AS") && std::getenv("RT_RETIRE_SCRATCH");
        bool clustered=false;
#ifdef RT_AGILITY_PREVIEW
        clustersPtlasSupported=previewFeaturesEnabled && supportsClusters(d.device.Get());
        if (requireClusters || preferClusters) {
            clustered = clustersPtlasSupported;
            if (!clustered && requireClusters) throw std::runtime_error("DXR 2.0 CLAS/PTLAS not supported by the selected adapter and driver");
            if (!clustered) std::cerr << "DXR 2.0 unavailable; using traditional BLAS/TLAS\n";
        }
        if(ptlas && !clustersPtlasSupported)
            throw std::runtime_error("PTLAS not supported");
        ClusterBuildStats clusterStats;
#else
        if (preferClusters) std::cerr << "DXR 2.0 unavailable; using traditional BLAS/TLAS\n";
#endif
        if((ommDemo || alphaCutout || ommAlpha) && (checkerMode || risCandidates || spatialRis || temporalRis || scene.medium.enabled || raygen ||
           clustered || requestFast || (staticNoStats && !(linkedAlpha && (lightMix || scene.hasLinks() || environmentNee || guideAov))) || noShadowTraversal || formula || probe || sampleLanes!=1 || move ||
           ptlas || !sequence.empty() || !trajectory.empty() || mode || recursive || bound || budget || roulette ||
           emitterCV || guardCV || deviceLights || pathMode!="off" || eager))
            throw std::runtime_error("alpha cutout demos currently support ordinary static inline surface rendering only");
        const auto& med=scene.medium;
        if(uniformVolume && (!med.enabled || !grid.empty()))
            throw std::runtime_error("--uniform-volume requires a homogeneous medium without --density-grid");
        ComPtr<ID3D12Resource> gridBuf;
        if(med.enabled || !grid.empty() || flat || autoGrid || viewGrid) {
            if((int(flat)+int(autoGrid)+int(viewGrid)>1) || !med.enabled || (grid.empty() && (flat || autoGrid || viewGrid)) || med.extinction()<=0 || clustered || raygen ||
               !sequence.empty() || (rr && !grid.empty()) || bound || roulette || budget || eager)
                throw std::runtime_error("Volume needs positive extinction and inline default transport; grid options require --density-grid");
            auto& rho=scene.medium.density;
            if(!grid.empty()) {
                rho.resize(33*33*33);
                std::ifstream file(grid,std::ios::binary);
                if(!file.read(reinterpret_cast<char*>(rho.data()),rho.size()*sizeof(float)) || file.peek()!=EOF)
                    throw std::runtime_error("expected 33^3 float32 density nodes");
                scene.medium.buildGrid(!flat,autoGrid);
                if(viewGrid) viewEmpty=chooseGridForView(scene);
                flat=med.occupied[0].empty();
            }
            std::vector<float> values={float(med.lo.x),float(med.lo.y),float(med.lo.z),
                float(med.hi.x),float(med.hi.y),float(med.hi.z),float(med.extinction()),
                float(med.scattering/med.extinction()),float(med.g),grid.empty() ? -1.f : (flat?0.f:1.f)};
            values.insert(values.end(),rho.begin(),rho.end());
            for(const auto& level:med.occupied) values.insert(values.end(),level.begin(),level.end());
            gridBuf=d.buffer(values.size()*sizeof(float),D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COPY_DEST);
            auto staging=d.upload(values);
            d.list->CopyResource(gridBuf.Get(),staging.Get());
            D3D12_RESOURCE_BARRIER transfer{};
            transfer.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            transfer.Transition.pResource=gridBuf.Get();
            transfer.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_DEST;
            transfer.Transition.StateAfter=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
            d.list->ResourceBarrier(1,&transfer);
        }
        std::vector<GMaterial> mats; std::vector<GQuad> quads; std::vector<GSphere> spheres;
        if(compactMesh || traceMesh) {
            if((compactMesh && traceMesh) || blasPolicy!="trace" || compactFaces || indexVertices)
                throw std::runtime_error("Use --compact-mesh or --trace-mesh alone or select individual geometry options");
            compactFaces=true;
        }
        if((compactFaces || indexVertices || blasPolicy!="trace") && (clustered || ptlas || ommAlpha || ommDemo))
            throw std::runtime_error("Geometry experiments require conventional BLAS without OMM");
        std::vector<uint32_t> lights;
        std::vector<D3D12_RAYTRACING_AABB> boxes;
        std::ostringstream fits;
        fits.precision(10);
        for(const auto& m:scene.materials) {
            if(m.invLoss>0) {
                if(fits.tellp()>0) fits<<",";
                fits<<"["<<m.alpha<<","<<m.invLoss<<","<<m.reduced;
                for(double c:m.coeff) fits<<","<<c;
                fits<<"]";
            }
            GMaterial g{}; store3(g.color,lightMix && m.kind==Kind::Light ? Vec{1,1,1} : m.color); g.kind=uint32_t(m.kind); g.ior=float(m.kind==Kind::GGX ? m.visible : m.ior); g.alpha=float(m.alpha);
            if(m.alpha<.25 && g.alpha==.25f) g.alpha=std::nextafter(.25f,0.f);
            if((pathFlags&2048u) && m.kind==Kind::Glass && std::getenv("RT_STUDIO_NORMAL"))
                g.alpha=wave_studio::glassOnly(scene.materials,m.albedoMap) ? -2.f : -1.f;
            g.invLoss=float(m.invLoss);
            g.reduced=m.photometryOffset==UINT32_MAX ? uint32_t(m.reduced) : m.photometryOffset+1;
            for(int i=0;i<8;++i) g.coeff[i]=float(m.coeff[i]);
            for(int k=0;k<2;k++) { g.uvScale[k]=float(m.uvScale[k]); g.uvOffset[k]=float(m.uvOffset[k]); }
            if(m.clothUvAxes) g.reduced|=0x80000000u;
            g.spectralColumn=m.spectralColumn;
            // Fabric uses only the low GGX reduction bit, never a photometry offset.
            if(m.finish==Finish::Fabric && (m.clothUvAxes || m.clothCrossSigmaUm!=m.clothSigmaUm))
                g.reduced|=uint32_t(m.clothCrossSigmaUm)<<16;
            // Finish (8 bits), walk budget (9), sigma in micrometres (15).
            // Zero fields preserve the legacy 48 crossings and 2 mm spread.
            g.pad[0]=(m.strand && (pathFlags&512u)) ? 132u : uint32_t(m.finish) | (m.surfaceOptics ? 128u : 0u);
            if(m.clothSigmaUm!=2000) g.pad[0]|=uint32_t(m.clothSigmaUm)<<17;
            if(m.detail==18) {
                // Fabric reduction uses bit 0, cross sigma starts at bit 16.
                g.reduced|=uint32_t(m.clothTurnDegrees)<<8;
                if(m.clothFollowFrame) g.reduced|=2u;
                if(m.clothPairedAlbedo) g.reduced|=4u;
                unsigned limit=scene.clothWalkLimit(mats.size());
                if(limit!=48) g.pad[0]|=limit<<8;
            }
            g.pad[1]=m.detail | (m.contact ? 256u : 0u) | (m.geometricContact ? 512u : 0u);
            g.textureLayer=m.albedoMap>=0 ? uint32_t(m.albedoMap+1) : 0;
            // The sign of diffuse IOR is unused. Keep the GPU record size.
            if((pathFlags&512u) && (g.textureLayer || (m.kind==Kind::Unlit &&
                wave_studio::atlasMaterial(scene.materialNames,mats.size(),"emitNoCast")))) {
                if(m.kind==Kind::Diffuse && wave_studio::atlasMaterial(scene.materialNames,mats.size()))
                    g.ior=-g.ior;
                if(m.kind==Kind::Unlit)
                    g.ior=wave_studio::portalCode(scene.materialNames,mats.size(),g.ior);
            }
            if((pathFlags&512u) && m.kind==Kind::Diffuse && m.albedoMap<0 &&
               wave_studio::atlasMaterial(scene.materialNames,mats.size(),"matteNoCast"))
                g.ior=-6.f;
            if(roomStill && (g.pad[0]>1 || g.pad[1] || (m.kind==Kind::Light && g.reduced)))
                throw std::runtime_error("roomstill requires plain emitters and basic or varnished surfaces");
            mats.push_back(g);
        }
        auto faceStart=std::chrono::steady_clock::now();
        DxrFaces faces(scene.primitives,compactFaces);
        auto& vertices=faces.positions;
        quads.resize(faces.pairs+faces.singles);
        // Only ID export and Morton reordering need the inverse face map.
        const bool clothObjects=!scene.clothRearMM.empty() || std::any_of(scene.clothMultipleObjects.begin(),scene.clothMultipleObjects.end(),
                                            [](bool multi){ return multi; });
        const bool mapFaces=(connections && !terminalBounds) || probe==7 || morton || autoCluster || clothObjects;
        ClothSlots clothSlots(scene.clothEdges.empty() ? 0 : scene.primitives.size());
        std::vector<uint32_t> quadSourcePrimitives(mapFaces ? quads.size() : 0),sphereSourcePrimitives;
        if(probe==7) sphereSourcePrimitives.reserve(scene.primitives.size()-quads.size());
        const size_t linkPrimitives=scene.primitives.size();
        if(scene.hasLinks() && (linkPrimitives>UINT32_MAX || scene.linkWordCount>UINT32_MAX/linkPrimitives ||
           uint64_t(linkPrimitives)*scene.linkWordCount>uint64_t(512)*1024*1024/sizeof(GLinkRecord)))
            throw std::runtime_error("DXR link table exceeds 32-bit indices or 512 MiB");
        std::vector<GLinkRecord> linkRecords(scene.hasLinks()?linkPrimitives*scene.linkWordCount:0);
        auto fillLink=[&](size_t target,size_t source) {
            if(!scene.hasLinks()) return;
            auto pack=[](uint32_t (&dst)[2],uint64_t value) { dst[0]=uint32_t(value); dst[1]=uint32_t(value>>32); };
            for(size_t word=0;word<scene.linkWordCount;++word) {
                auto& record=linkRecords.at(word*linkPrimitives+target);
                pack(record.receive,scene.lightLinkWords.at(source*scene.linkWordCount+word));
                pack(record.shadow,scene.shadowLinkWords.at(source*scene.linkWordCount+word));
            }
            auto& record=linkRecords.at(target);
            const uint32_t group=scene.lightLinkGroup.at(source);
            record.light[0]=group==UINT32_MAX ? 0 : group+1;
            record.light[1]=uint32_t(linkPrimitives);
        };
        PackedRecords packed;
        packed.read(scene,"faces-dx-1",compactFaces,quads,quads.size());
        ShadowCandidates candidates;
        size_t originalPrimitive=0;
        for(const auto& p:scene.primitives) {
            if(candidates.fused) candidates.visit(scene,unsigned(originalPrimitive));
            if(p.shape!=Shape::Sphere) {
                auto id=faces.append(p);
                if(!packed.hit) {
                GQuad g{}; store3(g.p,p.p); store3(g.u,p.u); store3(g.v,p.v);
                g.material=uint32_t(p.material);
                if(scene.materials[p.material].detail==18 && p.shape==Shape::Triangle) g.pad1=0x80000000u;
                if((scene.materials[p.material].detail==14 || scene.materials[p.material].detail==15) && p.shape==Shape::Triangle) g.pad1=1;
                for(int k=0;k<2;k++) { g.uv0[k]=float(p.uv0[k]); g.uvU[k]=float(p.uvU[k]); g.uvV[k]=float(p.uvV[k]); }
                Vec gn=unit(cross(p.u,p.v));
                store3(g.n0,p.hasNormals?p.normal0:gn);
                store3(g.nU,p.hasNormals?p.normalU:Vec{}); store3(g.nV,p.hasNormals?p.normalV:Vec{});
                quads[id]=g;
                }
                if(mapFaces) quadSourcePrimitives.at(id)=static_cast<uint32_t>(originalPrimitive);
                if(!scene.clothEdges.empty() && scene.materials[p.material].detail==18)
                    clothSlots.set(originalPrimitive,uint32_t(id));
                fillLink(id,originalPrimitive);
                if(scene.materials[p.material].kind==Kind::Light) lights.push_back(id);
            } else {
                GSphere g{}; store3(g.p,p.p); g.radius=float(p.radius); g.material=uint32_t(p.material);
                if(scene.hasLinks()) { g.pad[0]=uint32_t(quads.size()+spheres.size()); fillLink(g.pad[0],originalPrimitive); }
                spheres.push_back(g);
                if(probe==7) sphereSourcePrimitives.push_back(static_cast<uint32_t>(originalPrimitive));
                boxes.push_back({float(p.p.x-p.radius),float(p.p.y-p.radius),float(p.p.z-p.radius),
                                 float(p.p.x+p.radius),float(p.p.y+p.radius),float(p.p.z+p.radius)});
            }
            ++originalPrimitive;
        }
        packed.save(quads);
        std::vector<float> connectionRecords;
        if(terminalBounds) {
            auto start=std::chrono::steady_clock::now();
            room_connections::validate(scene,lights.size());
            if(!spheres.empty() || lights.size()!=scene.lights.size())
                throw std::runtime_error("terminal profile requires triangle emitters");
            for(int id:scene.lights)
                room_connections::appendRecord(connectionRecords,room_connections::bounds(scene.primitives.at(id)),{});
            std::cout<<"connection_walls=0 tubes=0 rejected_pairs=0 total_pairs=0 fully_blocked=0 connection_ms="
                     <<std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count()<<'\n';
        } else if(connections) {
            std::vector<int> order;
            for(auto id:lights) order.push_back(int(quadSourcePrimitives.at(id)));
            if(order.size()!=scene.lights.size()) throw std::runtime_error("incomplete emitter list");
            auto masks=room_connections::build(scene,order,&connectionRecords);
            for(size_t i=0;i<quads.size();++i)
                quads[i].pad0=masks[quadSourcePrimitives[i]];
        }
        std::vector<uint32_t> beamData;
        if(beam) {
            if(!compactFaces || !spheres.empty()) throw std::runtime_error("beam needs compact triangles");
            auto ids=room_beams::build(scene,offsets,faces.triangles(),[&](size_t k) {
                return Vec{vertices[3*k],vertices[3*k+1],vertices[3*k+2]};
            });
            // Store the original FP32 AS input vertices, before indexing.
            beamData.resize(ids.size()*10);
            for(size_t k=0;k<ids.size();++k) {
                const uint32_t i=ids[k];
                beamData[k*10]=i;
                if(i==room_beams::miss) continue;
                if(i>=2*faces.pairs) beamData[k*10]=2*(i-faces.pairs);
                std::memcpy(&beamData[k*10+1],vertices.data()+9ull*i,36);
            }
        }
        std::vector<D3D12_RAYTRACING_AABB> hairBounds;
        std::vector<unsigned> strandSizes;
        std::vector<wave_studio::FiberFrame> fiberFrames;
        UINT hairBase=UINT(quads.size());
        if((pathFlags&2048u) && wave_studio::hasStrandSuffix(quads,scene.materials,
            [](const auto& m){return m.strand;},[](const auto& q){return q.material;})) {
            if(!compactFaces || !spheres.empty() || scene.hasLinks() || faces.pairs)
                throw std::runtime_error("native strand export needs compact triangle mesh");
            while(hairBase && scene.materials[quads[hairBase-1].material].strand) --hairBase;
            if(!hairBase || hairBase>=0xffffffu || hairBase==quads.size())
                throw std::runtime_error("expected native hair suffix");
            // Native strands have no triangle UVs. Keep a stable source ordinal
            // in the second component across all permutations of the suffix.
            for(UINT i=hairBase;i<quads.size();++i)
                std::memcpy(&quads[i].uv0[1],&i,sizeof(i));
            strandSizes=wave_studio::strandBatches(quads.begin()+hairBase,quads.end(),
                [](const GQuad& f,int k){return double(f.p[k])+.5*f.v[k];});
            fiberFrames=wave_studio::orientStrands(quads.begin()+hairBase,strandSizes,
                [](const GQuad& f){return wave_studio::FiberVec{f.v[0],f.v[1],f.v[2]};},
                [](const GQuad& f,int k){return double(f.p[k])+.5*f.v[k];});
            size_t frameIndex=0;
            const bool cachedAxis=wave_studio::fastFiber();
            const bool cacheRadius=std::getenv("RT_STUDIO_FIBER")!=nullptr;
            for(size_t i=hairBase;i<quads.size();++i) {
                auto& q=quads[i];
                if(cachedAxis) q.nU[0]=wave_studio::fiberAxis(q.v,q.n0);
                if(cacheRadius) q.uv0[0]=wave_studio::fiberRadius2(q.u);
                if(!fiberFrames.empty() && i-hairBase>=fiberFrames[frameIndex].end) ++frameIndex;
                auto b=fiberFrames.empty()?rt::fiberBounds(q.p,q.u,q.v):fiberFrames[frameIndex].bounds(q.p,q.u,q.v);
                hairBounds.push_back({b[0],b[1],b[2],b[3],b[4],b[5]});
            }
            faces.singles=hairBase;
            vertices.resize(size_t(hairBase)*9);
        }
        const bool meshPolicy=(compactMesh || traceMesh) && faces.singles;
        // Retain per-geometry build flags when isolating the effect of vertex indexing.
        const bool expandMesh=pathWave && meshPolicy && std::getenv("RT_NONINDEXED");
        if((meshPolicy && !expandMesh) || indexVertices) {
            faces.indexVertices(meshPolicy);
            indexVertices=faces.indexBytes()!=0;
        }
        const double geometryMs=std::chrono::duration<double,std::milli>(
            std::chrono::steady_clock::now()-faceStart).count();
        if((ommDemo || ommAlpha) && quads.empty()) throw std::runtime_error("OMM modes need at least one quad or triangle");
#ifdef RT_AGILITY_PREVIEW
        if(clasTriangles && (!spheres.empty() || move || ptlas || objectPositions || comboAuto))
            throw std::runtime_error("--clas-triangles requires triangle-only CLAS without position fetch");
        if(comboAuto && clustered) {
            // Limit the alternative normal reconstruction to the small moving-grid workload.
            const bool smallGrid=move && side>=128 && !spheres.empty() && quads.size()<=42u*145u;
            objectPositions=smallGrid;
            deviceClas=mixedClas && smallGrid;
            // PTLAS has a larger allocation and setup cost. Only specialize when
            // requested and the moving prefix covers whole 64-instance partitions.
            if(ptlas && smallGrid && !spread && trajectory.empty() && (side*rows)%64==0)
                translatePartitions=true;
        }
        if (clustered && quads.empty()) {
            if (requireClusters || ptlas) throw std::runtime_error("DXR 2.0 clustering requires at least one triangle or quad");
            clustered = false;
            std::cerr << "No triangles to cluster; using traditional BLAS/TLAS\n";
        }
#endif
#ifdef RT_AGILITY_PREVIEW
        if(compressedVertices) {
            if(vertices.size()!=quads.size()*18 )
                throw std::runtime_error("COMPRESSED1 requires expanded CPU face records");
            // Sample the same emitter plane that the quantized acceleration structure sees.
            const int e=positionExponent(vertices);
            auto snap=[e](float v) {return std::ldexp(std::round(std::ldexp(v,-e)),e);};
            for(UINT id:lights) {
                auto& q=quads[id];
                const auto* p=vertices.data()+size_t(id)*18;
                for(int c=0;c<3;++c) {
                    q.p[c]=snap(p[c]);
                    q.u[c]=snap(p[c+3])-q.p[c];
                    q.v[c]=snap(p[c+6])-q.p[c];
                }
            }
        }
#endif
        double sortingMs=0,span=-1;
        if(autoCluster && morton) throw std::runtime_error("Choose one cluster ordering");
        if(morton || autoCluster) {
            if(!clustered) throw std::runtime_error("--morton needs active CLAS");
            auto start=std::chrono::steady_clock::now();
            if(autoCluster) {
                span=clusterSpan(vertices);
                morton=span>.75 && quads.size()>42;
            }
            if(morton) mortonOrder(vertices,lights,quads,quadSourcePrimitives);
            sortingMs=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();
        }
        // After final face ordering, reuse the two non-emitter payload words.
        // Three signed 21-bit relative indices plus a triangle marker. A
        // missing or out-of-range edge leaves the sample at the original hit.
        if(!scene.clothEdges.empty()) {
            if(morton) for(size_t i=0;i<quads.size();++i)
                if(scene.materials[quads[i].material].detail==18)
                    clothSlots.set(quadSourcePrimitives[i],uint32_t(i));
            for(const auto& [primitive,edges]:scene.clothEdges) {
                int slot=int(clothSlots.at(primitive));
                uint64_t payload=uint64_t(1)<<63;
                for(int j=0;j<3;++j) if(edges[j]) {
                    int delta=int(clothSlots.at(edges[j]-1))-slot;
                    if(delta > -1048576 && delta < 1048576)
                        payload|=(uint64_t(delta)&0x1fffff)<<(21*j);
                }
                quads[slot].pad0=uint32_t(payload);
                quads[slot].pad1=uint32_t(payload>>32);
            }
        }
        const auto clothSlotBytes=clothSlots.bytes();
        clothSlots=ClothSlots(0);
        auto policyStart=std::chrono::steady_clock::now();
        // Small sets favour near-field accuracy. Keep the expensive proxy opt-in.
        if(emitter=="auto" || emitter=="auto-visible") {
            if(lights.size()<=8) emitter="spatial";
            else if(lights.size()<=64) emitter="power";
            else emitter=emitter=="auto-visible" ? "visibility" : "tree";
        }
        if(pathMode=="auto") pathMode=lights.size()<=8 ? "first" : lights.size()<=64 ? "select" : "light";
        if(pathMode=="first") cameraFlags|=1048576;
        else if(pathMode=="light") cameraFlags|=2097152;
        else if(pathMode=="select") cameraFlags|=4194304;
        else if(pathMode!="off" && pathMode!="full") throw std::runtime_error("Invalid path mode");
        pathSobol=pathMode!="off";
        double policyUs=std::chrono::duration<double,std::micro>(std::chrono::steady_clock::now()-policyStart).count();
        if(pathSobol) {
            if(!(cameraFlags&16384) || spp>256 || med.enabled)
                throw std::runtime_error("--path-sobol requires --camera-sobol, <=256 spp, surfaces only");
            cameraFlags|=32768;
        }
        const bool temporal=!sequence.empty();
        if(terminalNee) {
            if(temporal || med.enabled || lights.empty() || probe || mode || !trajectory.empty())
                throw std::runtime_error("terminal NEE requires ordinary surface transport with emitters");
            cameraFlags|=67108864u;
        }
        if(temporal && cameraFlags) throw std::runtime_error("camera experiments require a single frame");
        if(temporal && (lights.size()!=4 || spp!=4 || bound!=0 || eager))
            throw std::runtime_error("Sequence needs four lights, 4 spp, no direct bound or eager mode");
        if(filterKind && trajectory.empty()) throw std::runtime_error("mirror filter requires a stream");
        bool blendStream=(recursive==5 || recursive==6 || recursive==7 ||
                          (recursive>=12 && recursive<=16)) && spp==4;
        bool edgeStream=recursive>=19 && recursive<=31 && cameraFlags==(128|256) && (spp==4 || spp==9 || spp==16 || spp==25);
        if(!streamTlas.empty() && trajectory.empty()) throw std::runtime_error("--stream-tlas requires --stream");
        if(streamTlas.empty()) streamTlas="rebuild";
        if(!trajectory.empty() && (mode || measures || (side!=1 && recursive) || (recursive!=0 && recursive!=1 && !blendStream && !edgeStream) ||
               (recursive && (spheres.size()!=1 || depth<2))))
            throw std::runtime_error("Invalid stream configuration");
        if((!trajectory.empty() || measures || mode) && (temporal || raygen || med.enabled || clustered || ptlas || move))
            throw std::runtime_error("Resident benchmark requires static inline DXR");
        if(pairedResident && (!mode || measures%2==0))
            throw std::runtime_error("Paired history requires an odd resident count");
        unsigned baselineMask=0;
        if(!pairedTransport.empty()) {
            if(pairedResident || mode || !pathSobol || measures%2==0)
                throw std::runtime_error("Paired transport requires path Sobol and odd resident count");
            if(pairedTransport=="full") baselineMask=1048576u|2097152u|4194304u;
            else if(pairedTransport=="tree" && emitter=="visibility") baselineMask=524288u;
            else if(pairedTransport=="clear" && clearSegments && !auditClear) baselineMask=33554432u;
            else if(pairedTransport=="cv" && emitterCV) baselineMask=16777216u;
            else if(pairedTransport=="uniform") baselineMask=65536u|131072u|262144u|524288u|8388608u;
            else throw std::runtime_error("Unknown or incompatible paired transport baseline");
        }
        auto packedLights=lights;
        // Uniform sampling leaves pad0 unused. Encode the light index plus one
        // so a camera/delta emitter hit can find its layer in constant time.
        const bool lobeMix=transport::selection()==transport::mix;
        if(lobeMix && (emitter!="uniform" || scene.medium.enabled))
            throw std::runtime_error("light/lobe capture requires uniform emitter sampling and surface transport");
        if(lightMix || lobeMix) for(size_t j=0;j<lights.size();++j) quads[lights[j]].pad0=uint32_t(j+1);
        using Timer=std::chrono::steady_clock;
        auto startTree=Timer::now();
        if(emitter!="uniform") {
            if(temporal || mode || med.enabled || clustered || morton || lights.empty())
                throw std::runtime_error("Nonuniform light sampling requires unsorted static surface lights");
            scene.prepareLights();
            if(emitter=="grid") {
                cameraFlags|=8388608u;
                scene.buildEmitterGrid(gridFactor,gridFit);
                cameraFlags|=uint32_t(gridFactor==4 ? 2 : gridFactor==2 ? 1 : 0)<<29;
                float header[6];
                store3(header,scene.gridOrigin);
                store3(header+3,scene.gridScale);
                packedLights.resize(lights.size()+6);
                std::memcpy(packedLights.data()+lights.size(),header,sizeof(header));
                packedLights.insert(packedLights.end(),scene.emitterCdf.begin(),scene.emitterCdf.end());
                for(size_t j=0;j<lights.size();j++) quads[lights[j]].pad0=uint32_t(j);
            } else if(emitter=="tree" || emitter=="visibility" || emitter=="learned") {
                if(emitter=="visibility") cameraFlags|=524288;
                cameraFlags|=65536;
                scene.buildLightTree();
                std::vector<double> trained(scene.lightTree.size()), minimum(trained.size()), maximum(trained.size());
                if(emitter=="learned") {
                    std::vector<double> pilot(scene.lights.size(),.001);
                    auto camera=makeCameraFrame(scene);
                    Stats pilotStats{};
                    for(int y=4;y<scene.height;y+=8) for(int x=4;x<scene.width;x+=8) {
                        Hit hit;
                        if(!scene.intersect(cameraRay(camera,x+.5,y+.5),hit,pilotStats)) continue;
                        for(size_t j=0;j<pilot.size();++j) {
                            const auto& source=scene.lightInfo[j];
                            Vec delta=source.center-hit.p;
                            double distance=length(delta);
                            if(distance<=1e-5) continue;
                            Vec direction=delta/distance;
                            double receive=std::max(0.,dot(hit.n,direction));
                            double emit=std::max(0.,-dot(source.normal,direction));
                            if(receive==0 || emit==0) continue;
                            Hit blocker;
                            if(scene.intersect(Ray{hit.p,direction,1e-5,distance-1e-5},blocker,pilotStats,false,true)) continue;
                            pilot[j]+=source.power*receive*emit/(distance*distance);
                        }
                    }
                    for(size_t k=trained.size();k--;) {
                        const auto& node=scene.lightTree[k];
                        trained[k]=node.index>=0 ? pilot.at(node.index) : trained.at(node.left)+trained.at(node.right);
                        minimum[k]=node.index>=0 ? trained[k] : std::min(minimum.at(node.left),minimum.at(node.right));
                        maximum[k]=node.index>=0 ? trained[k] : std::max(maximum.at(node.left),maximum.at(node.right));
                    }
                }
                for(size_t j=0;j<lights.size();j++) quads[lights[j]].pad0=scene.leafPosition[j];
                size_t treeIndex=0;
                for(const auto& node:scene.lightTree) {
                    float terms[8];
                    store3(terms,node.center); terms[3]=emitter=="learned" ? -float(trained[treeIndex]) : float(node.power);
                    ++treeIndex;
                    store3(terms+4,node.normal); terms[7]=float(node.radius2);
                    if(emitter=="learned") { terms[4]=float(minimum[treeIndex-1]); terms[5]=float(maximum[treeIndex-1]); }
                    size_t k=packedLights.size(); packedLights.resize(k+12);
                    std::memcpy(packedLights.data()+k,terms,sizeof(terms));
                    packedLights[k+8]=node.left; packedLights[k+9]=node.right;
                    packedLights[k+10]=node.split; packedLights[k+11]=node.index;
                }
                if(emitter=="learned") {
                    size_t start=packedLights.size();
                    packedLights.resize(start+lights.size());
                    for(size_t j=0;j<lights.size();++j) packedLights[start+scene.leafPosition[j]]=uint32_t(j);
                }
            } else if(emitter=="power" || emitter=="spatial") {
                cameraFlags|=emitter=="power" ? 131072 : 262144;
                for(size_t j=0;j<lights.size();j++) {
                    float c=float(scene.lightCdf[j]);
                    float p=float(emitter=="power" ? scene.lightPowers[j] : scene.lightInfo[j].power);
                    std::memcpy(&quads[lights[j]].pad0,&c,4);
                    std::memcpy(&quads[lights[j]].pad1,&p,4);
                }
            } else throw std::runtime_error("Invalid light sampling");
        }
        double treeMs=std::chrono::duration<double,std::milli>(Timer::now()-startTree).count();
        uint32_t segmentStart=0;
        auto segmentBegin=Timer::now();
        if(clearSegments) {
            if(mode || temporal || med.enabled || !trajectory.empty() || move || side!=1 ||
               probe || clustered || raygen || ptlas)
                throw std::runtime_error("clear segments require static inline surface transport");
            scene.segments.build(scene);
            if(!scene.segments.prefix.empty()) {
                segmentStart=uint32_t(packedLights.size());
                cameraFlags|=33554432u;
                float data[8];
                for(int i=0;i<8;i++) data[i]=float(scene.segments.data[i]);
                packedLights.resize(segmentStart+8);
                std::memcpy(packedLights.data()+segmentStart,data,sizeof(data));
                const auto& table=scene.segments.prefix;
                packedLights.insert(packedLights.end(),table.begin(),table.end());
            }
        }
        double segmentMs=std::chrono::duration<double,std::milli>(Timer::now()-segmentBegin).count();
        if((gridFit || gridFactor!=1) && emitter!="grid")
            throw std::runtime_error("grid settings need grid light sampling");
        if(!budgetPath.empty() && (!guardCV || !pathSobol || !pairedTransport.empty()))
            throw std::runtime_error("sample budget requires guard CV and path Sobol in single mode");
        const auto pixelBudget=readBudget(budgetPath,size_t(scene.width)*scene.height,spp);
        if(strataShadow && !(roulette>0))
            throw std::runtime_error("strata shadow requires a positive shadow roulette threshold");
        if((digitShift || strataShadow) && (!pathSobol || spp>16 ||
           std::any_of(pixelBudget.begin(),pixelBudget.end(),[](auto n){return n>16;})))
            throw std::runtime_error("short strata require path Sobol and at most 16 spp per pixel");
        if(prefixDepth && (prefixDepth<1 || prefixDepth>3 || prefixDepth>=depth ||
           !pathSobol || spp%2 || bound || budget || probe || mode || !trajectory.empty() ||
           std::any_of(pixelBudget.begin(),pixelBudget.end(),[](auto n){return n%2;})))
            throw std::runtime_error("prefix requires even path Sobol counts and depth 1..3 below max");
        cameraFlags|=uint32_t(prefixDepth)<<27;
        if(digitShift) cameraFlags|=0x80000000u;
        const uint32_t cvStart=uint32_t(packedLights.size());
        size_t cvCount=0,cvProbes=0,cvTreeBytes=0,cvPartial=0;
        Stats cvStats{};
        auto beginCV=Timer::now();
        if(emitterCV) {
            if(mode || temporal || med.enabled || !trajectory.empty() || move || side!=1 ||
               probe || clustered || raygen || ptlas)
                throw std::runtime_error("emitter CV requires a static inline surface scene");
            EmitterControls cv;
            cv.build(scene,guardCV,false,guardTree,guardFraction);
            cvPartial=cv.partial;
            cvStats=cv.probeStats; cvTreeBytes=cv.treeBytes;
            cvProbes=cv.probes;
            cvCount=cv.records.size();
            if(packedLights.size()+cv.index.size()+16*cvCount>UINT32_MAX/4)
                throw std::runtime_error("emitter CV buffer too large");
            cameraFlags|=16777216u;
            size_t offset=packedLights.size()+cv.index.size();
            packedLights.resize(offset+16*cvCount);
            if(!pixelBudget.empty() && packedLights.size()>(1u<<24))
                throw std::runtime_error("sample budget needs 24-bit CV offsets");
            for(size_t i=0;i<cv.index.size();i++) {
                uint32_t ptr=cv.index[i] ? uint32_t(offset+16*(cv.index[i]-1)) : 0;
                packedLights[cvStart+i]=pixelBudget.empty()?ptr:ptr|(uint32_t(pixelBudget[i])<<24);
            }
            for(const auto& rec:cv.records) {
                float v[16]{};
                store3(v,rec.color);
                v[3]=float(rec.area);
                for(int j=0;j<4;j++) store3(v+4+j*3,rec.edge[j]);
                std::memcpy(packedLights.data()+offset,v,sizeof(v));
                offset+=16;
            }
        }
        double cvMs=std::chrono::duration<double,std::milli>(Timer::now()-beginCV).count();
        std::vector<float> blendWeights;
        if((mode==9)!=!weightFile.empty()) throw std::runtime_error("Mirror mode 9 requires --mirror-weights");
        if(mode==9) {
            blendWeights.resize(size_t(scene.width)*scene.height);
            std::ifstream input(weightFile,std::ios::binary);
            if(!input.read(reinterpret_cast<char*>(blendWeights.data()),blendWeights.size()*sizeof(float)) || input.peek()!=EOF)
                throw std::runtime_error("Invalid weight image");
            for(float w:blendWeights) if(!(w>=0 && w<=1)) throw std::runtime_error("Invalid blend weight");
        }
        if(mode) {
            if(!measures || spheres.size()!=1 || depth<2) throw std::runtime_error("Expected resident reflection benchmark");
            history.resize(size_t(scene.width)*scene.height*3);
            std::ifstream old(previous,std::ios::binary);
            if(!old.read(reinterpret_cast<char*>(history.data()),history.size()*sizeof(float)) || old.peek()!=EOF)
                throw std::runtime_error("Invalid float RGB history");
            packedLights.resize(lights.size()+history.size()/3*channels+blendWeights.size());
            // Activate reuse only after the initial full submission.
        }
        if((changePreviousLight || previousLightIndex) &&
           (!temporalRis || previousLightIndex>=lights.size()))
            throw std::runtime_error("Previous light scale requires temporal RIS and a valid area-light index");
        if(previousLightGeometryChanged && !temporalRis)
            throw std::runtime_error("Previous light geometry invalidation requires temporal RIS");
        if(changePreviousSphere && (!temporalRis || side!=1 || move || ptlas || clustered || raygen))
            throw std::runtime_error("Previous sphere shift requires ordinary temporal RIS");
        if(reprojectMovingSphere && (!changePreviousSphere || previousSphereShift==0))
            throw std::runtime_error("Moving sphere reprojection requires a nonzero previous sphere shift");
        // Emission probability/power is nonnegative. Store shape in its sign
        // bit after the selected light policy fills in the per-face payload.
        // lights[] follows scene.lights even after face reordering.
        for(size_t j=0;j<lights.size();++j) {
            const auto& primitive=scene.primitives[scene.lights[j]];
            if(primitive.shape==Shape::Triangle)
                quads[lights[j]].pad1|=0x80000000u;
            const auto& color=scene.materials.at(size_t(quads[lights[j]].material)).color;
            // pad0's high bit tags zero-radiance lights after their CDF/index payloads are written.
            // Light Mix and temporal groups keep pad0 or unit-white intensity semantics.
            if(!lightMix && !temporal && color.x==0 && color.y==0 && color.z==0)
                quads[lights[j]].pad0|=0x80000000u;
        }
        if(tileBudget) {
            if(packedLights.size()!=lights.size())
                throw std::runtime_error("indirect tile table requires plain light indices");
            const size_t count=((size_t(scene.width)+15)/16)*((size_t(scene.height)+15)/16);
            std::vector<uint8_t> tiles;
            try {
                tiles=readBudget(indirectTiles,count,2);
            } catch(const std::runtime_error&) {
                throw std::runtime_error("--indirect-tiles requires one byte per 16x16 tile, values 1..8 with mean two");
            }
            for(auto slots:tiles) {
                if(slots>8) throw std::runtime_error("--indirect-tiles budget exceeds eight");
                packedLights.push_back(slots);
            }
        }
        if(connections) {
            if(packedLights.size()!=lights.size()) throw std::runtime_error("connections require plain lights");
            packedLights.resize(lights.size()+connectionRecords.size());
            std::memcpy(packedLights.data()+lights.size(),connectionRecords.data(),connectionRecords.size()*4);
        }
        if(beam) {
            if(packedLights.size()!=lights.size()) throw std::runtime_error("beam needs plain lights");
            packedLights.insert(packedLights.end(),beamData.begin(),beamData.end());
        }
        ComPtr<ID3D12Resource> quadBuf;
        std::future<void> streamJob;
        const auto quadStart=Timer::now();
        bool gpuFaces=false;
#ifdef __ID3D12Device14_INTERFACE_DEFINED__
        if(studioService && std::getenv("RT_STUDIO_UPLOAD") && !quads.empty() && !std::getenv("RT_STUDIO_STREAM")) {
            D3D12_FEATURE_DATA_D3D12_OPTIONS16 feature{};
            if(SUCCEEDED(d.device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS16,&feature,sizeof(feature))) &&
               feature.GPUUploadHeapSupported) {
                // One forward write. Never read the write-combined mapping on CPU.
                size_t bytes=quads.size()*sizeof(GQuad);
                quadBuf=d.buffer(bytes,D3D12_HEAP_TYPE_GPU_UPLOAD,D3D12_RESOURCE_STATE_COMMON);
                void* mapping=nullptr;
                D3D12_RANGE noRead{0,0};
                check(quadBuf->Map(0,&noRead,&mapping),"GPU upload geometry");
                std::memcpy(mapping,quads.data(),bytes);
                quadBuf->Unmap(0,nullptr);
                gpuFaces=true;
            }
        }
#endif
#if __has_include(<dstorage.h>)
        if(!gpuFaces && packed.hit && std::getenv("RT_DIRECT_VRAM") &&
           packed.file.length==quads.size()*sizeof(GQuad) &&
           !std::memcmp(quads.data(),packed.file.payload,packed.file.length)) {
            auto target=d.buffer(packed.file.length,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COMMON);
            gpuFaces=rt::studioStorage(packed.file.entry.path,nullptr,packed.file.length,d.device.Get(),target.Get());
            if(gpuFaces) quadBuf=target;
            std::cerr<<"direct_vram="<<gpuFaces<<"\n";
        }
#endif
        if(!gpuFaces && ((pathFlags&512u) || std::getenv("RT_GPU_BINARY")) && std::getenv("RT_STUDIO_STREAM") && !quads.empty()) {
            size_t bytes=quads.size()*sizeof(GQuad);
            quadBuf=d.buffer(bytes,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
            void* dst=nullptr; D3D12_RANGE empty{};
            check(quadBuf->Map(0,&empty,&dst),"Map streaming face buffer");
            streamJob=rt::streamRecords("dxr-faces-v1",dst,quads.data(),bytes);
        } else if(!gpuFaces) quadBuf=d.upload(quads);
        const double faceWriteMs=std::chrono::duration<double,std::milli>(Timer::now()-quadStart).count();
        auto sphereBuf=d.upload(spheres), lightBuf=d.upload(packedLights);
        ComPtr<ID3D12Resource> linkBuf;
        if(scene.hasLinks()) linkBuf=d.upload(linkRecords);
        // Sharing this buffer keeps the root constants at 40 DWORDs.
        // The first four floats are constant environment RGB and the map flag.
        if(scene.photometryData.size()>UINT32_MAX-4u)
            throw std::runtime_error("Photometry table is too large for the DXR header");
        std::vector<float> profileData(4);
        store3(profileData.data(),scene.envPixels.empty()?scene.envColor:Vec{});
        profileData[3]=scene.envPixels.empty()?0.f:1.f;
        profileData.insert(profileData.end(),scene.photometryData.begin(),scene.photometryData.end());
        uint32_t environmentCdfOffset=0,environmentWidth=0,environmentHeight=0,environmentCount=0;
        if(environmentNee) {
            // Bound the importance table while retaining the full-resolution
            // image for radiance lookup. A uniform mixture preserves support
            // even if downsampling misses a tiny feature.
            environmentWidth=scene.envPixels.empty()?1u:std::min(uint32_t(scene.envWidth),1024u);
            environmentHeight=scene.envPixels.empty()?1u:std::min(uint32_t(scene.envHeight),512u);
            const uint64_t cells=uint64_t(environmentWidth)*environmentHeight;
            if(cells==0 || profileData.size()>UINT32_MAX-cells-1)
                throw std::runtime_error("--env-nee environment exceeds 32-bit indices");
            std::vector<double> rgb;
            if(scene.envPixels.empty()) rgb={scene.envColor.x,scene.envColor.y,scene.envColor.z};
            else {
                rgb.assign(size_t(cells)*3,0.);
                std::vector<uint32_t> counts(size_t(cells),0);
                for(uint32_t y=0;y<uint32_t(scene.envHeight);++y) for(uint32_t x=0;x<uint32_t(scene.envWidth);++x) {
                    const size_t target=size_t(uint64_t(y)*environmentHeight/uint32_t(scene.envHeight))*environmentWidth+
                                        size_t(uint64_t(x)*environmentWidth/uint32_t(scene.envWidth));
                    const Vec pixel=scene.envPixels[size_t(y)*scene.envWidth+x];
                    rgb[3*target]+=pixel.x; rgb[3*target+1]+=pixel.y; rgb[3*target+2]+=pixel.z;
                    ++counts[target];
                }
                for(size_t i=0;i<size_t(cells);++i) for(unsigned c=0;c<3;++c) rgb[3*i+c]/=counts[i];
            }
            EnvironmentDistribution distribution(int(environmentWidth),int(environmentHeight),rgb,environmentUniformShare);
            profileData.push_back(float(environmentUniformShare));
            environmentCdfOffset=uint32_t(profileData.size());
            environmentCount=uint32_t(cells);
            for(double value:distribution.cdf()) profileData.push_back(float(value));
            profileData.back()=1.f;
        }
        // Sparse pages share a directory for object IDs and rear-distance bounds.
        // Append after any CDF so existing photometry offsets remain valid.
        // The upper 21 bits of pad[1] encode a base in 2048-word units.
        uint32_t clothBase=0;
        if(clothObjects) {
            const size_t base=(profileData.size()+2047u)&~size_t(2047u);
            const size_t pages=(quads.size()+255)/256;
            if(base+pages>=0x80000000ull) throw std::runtime_error("cloth page directory too large");
            clothBase=uint32_t(base);
            profileData.resize(base+pages);
            std::unordered_map<std::string_view,uint32_t> ids;
            for(size_t page=0;page<pages;++page) {
                uint32_t records[256]{}, combined=0;
                for(size_t j=0;j<256 && page*256+j<quads.size();++j) {
                    size_t i=page*256+j;
                    const auto source=quadSourcePrimitives[i];
                    uint32_t word=scene.clothRearMM.empty() ? 0u : scene.clothRearMM.at(source);
                    if(scene.clothMultipleObjects.at(quads[i].material)) {
                        const auto& name=scene.primitiveObjects.at(source);
                        auto id=ids.emplace(name,uint32_t(ids.size())).first->second;
                        if(id>(UINT32_MAX>>5)) throw std::runtime_error("too many cloth objects");
                        word|=id<<5;
                    }
                    records[j]=word;
                    combined|=word;
                }
                if(!combined) continue;
                const bool packed=combined<32;
                const size_t offset=profileData.size(), count=packed ? 64 : 256;
                if(offset+count>=0x80000000ull) throw std::runtime_error("cloth page table too large");
                uint32_t header=uint32_t(offset)|(packed ? 0x80000000u : 0u);
                std::memcpy(&profileData[base+page],&header,sizeof(header));
                if(packed) for(size_t j=0;j<count;++j) {
                    const auto* r=records+4*j;
                    records[j]=r[0]|(r[1]<<8)|(r[2]<<16)|(r[3]<<24);
                }
                profileData.resize(offset+count);
                std::memcpy(&profileData[offset],records,count*sizeof(uint32_t));
            }
        }
        for(size_t i=0;i<mats.size();++i) {
            if(scene.clothNormalMask.at(i)) mats[i].pad[1]|=1024u;
            auto detail=scene.materials[i].detail;
            if(scene.clothMultipleObjects.at(i) || (!scene.clothRearMM.empty() && (detail==15 || detail==18)))
                mats[i].pad[1]|=clothBase;
        }
        auto matBuf=d.upload(mats);
        ComPtr<ID3D12Resource> binBuf;
        if(pathWave && std::getenv("RT_BIN_LAYOUT")) {
            if(med.enabled || spectral || scene.hasLinks()) throw std::runtime_error("Material bins require free t5");
            std::vector<uint32_t> bins((mats.size()+3)&~size_t(3));
            for(size_t i=0;i<mats.size();++i) {
                const auto& m=mats[i];
                bins[i]=m.kind==4u ? ((m.pad[0]&127u)==2u ? 2u : 1u) : m.kind==0u ? 0u : 3u;
            }
            binBuf=d.upload(bins);
        }
        auto editUpload=studioService ? matBuf : ComPtr<ID3D12Resource>{};
        StudioDelta delta;
        std::vector<float> originalLights;
        auto photometryBuf=d.upload(profileData);
        ComPtr<ID3D12Resource> spectralBuf;
        if(spectralPair) {
            const auto& table=scene.spectral;
            // Entry 0 precedes the transition array and covers direct lamp hits.
            std::vector<GSpectralPair> packed(1+table.steps.size());
            for(size_t i=0;i<packed.size();++i) {
                const auto next=i ? table.steps[i-1].next : 0;
                const auto& colors=table.responses[next/table.columns];
                store3(packed[i].first,colors.first);
                store3(packed[i].second,colors.second);
                packed[i].next=next;
            }
            spectralBuf=d.upload(packed);
        } else if(spectral) {
            const auto& steps=scene.spectral.steps;
            std::vector<GSpectralStep> packed(std::max<size_t>(steps.size(),1));
            for(size_t i=0;i<steps.size();++i) {
                store3(packed[i].ratio,steps[i].ratio);
                packed[i].next=steps[i].next;
            }
            spectralBuf=d.upload(packed);
        }
        ComPtr<ID3D12Resource> previousMatBuf;
        if(changePreviousLight && previousLightScale>0 && previousLightScale!=1) {
            auto previousMats=mats;
            auto& light=previousMats[quads[lights[previousLightIndex]].material];
            for(float& channel:light.color) {
                float scaled=channel*previousLightScale;
                if(!std::isfinite(scaled) || (channel>0 && previousLightScale>0 && scaled==0))
                    throw std::runtime_error("Previous light scale exceeds representable range");
                channel=scaled;
            }
            previousMatBuf=d.upload(previousMats);
        }
        if(streamJob.valid()) { streamJob.get(); quadBuf->Unmap(0,nullptr); }
        ComPtr<ID3D12QueryHeap> faceQuery;
        ComPtr<ID3D12Resource> faceTicks;
        ComPtr<ID3D12Heap> sceneHeap;
        std::vector<size_t> stagedSlots;
        if(localScene) {
            UINT64 offset=0;
            auto aligned=[](UINT64 n){return (n+65535ull)&~65535ull;};
            const bool stageLight=!deviceLights && !mode && !temporal && trajectory.empty();
            if(std::getenv("RT_SCENE_POOL")) {
                D3D12_HEAP_DESC h{};
                h.Properties.Type=D3D12_HEAP_TYPE_DEFAULT;
                h.Properties.CreationNodeMask=h.Properties.VisibleNodeMask=1;
                h.Flags=D3D12_HEAP_FLAG_ALLOW_ONLY_BUFFERS;
                for(auto src:{gpuFaces ? nullptr : quadBuf.Get(),matBuf.Get(),binBuf.Get(),sphereBuf.Get(),
                              photometryBuf.Get(),stageLight ? lightBuf.Get() : nullptr})
                    if(src) h.SizeInBytes+=aligned(src->GetDesc().Width);
                if(SUCCEEDED(d.device->CreateHeap(&h,IID_PPV_ARGS(&sceneHeap))))
                    std::cerr<<"scene_pool="<<h.SizeInBytes<<"\n";
            }
            // Device::buffer retains both resources through the initial fence.
            auto promote=[&](ComPtr<ID3D12Resource>& src) {
                auto desc=src->GetDesc();
                ComPtr<ID3D12Resource> target;
                if(sceneHeap) {
                    check(d.device->CreatePlacedResource(sceneHeap.Get(),offset,&desc,D3D12_RESOURCE_STATE_COMMON,
                        nullptr,IID_PPV_ARGS(&target)),"place scene buffer");
                    offset+=aligned(desc.Width);
                    d.resources.push_back(target);
                } else target=d.buffer(desc.Width,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COPY_DEST);
                if(std::getenv("RT_STAGE_RELEASE") && pipelineSetup && !std::getenv("RT_CONTIGUOUS_AS"))
                    for(size_t k=0;k<d.resources.size();++k)
                        if(d.resources[k].Get()==src.Get()) { stagedSlots.push_back(k); break; }
                d.list->CopyResource(target.Get(),src.Get());
                D3D12_RESOURCE_BARRIER b{};
                b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                b.Transition.pResource=target.Get();
                b.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_DEST;
                b.Transition.StateAfter=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
                d.list->ResourceBarrier(1,&b);
                src=std::move(target);
            };
            if(studioService && std::getenv("RT_STUDIO_TIMING")) {
                D3D12_QUERY_HEAP_DESC q{};
                q.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP; q.Count=2;
                check(d.device->CreateQueryHeap(&q,IID_PPV_ARGS(&faceQuery)),"geometry copy timestamps");
                faceTicks=d.buffer(16,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
                d.list->EndQuery(faceQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
            }
            if(!gpuFaces) promote(quadBuf);
            if(faceQuery) {
                d.list->EndQuery(faceQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
                d.list->ResolveQueryData(faceQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,2,faceTicks.Get(),0);
            }
            promote(matBuf);
            if(binBuf) promote(binBuf);
            promote(sphereBuf);
            promote(photometryBuf);
            if(!deviceLights && !mode && !temporal && trajectory.empty()) promote(lightBuf);
        }
        ComPtr<ID3D12Resource> stagedLights;
        if(deviceLights) {
            if(mode || temporal || !trajectory.empty() || packedLights.empty())
                throw std::runtime_error("device lights require static light data");
            stagedLights=lightBuf;
            lightBuf=d.buffer(packedLights.size()*4,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COPY_DEST);
            d.list->CopyBufferRegion(lightBuf.Get(),0,stagedLights.Get(),0,packedLights.size()*4);
            D3D12_RESOURCE_BARRIER t{};
            t.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            t.Transition.pResource=lightBuf.Get();
            t.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_DEST;
            t.Transition.StateAfter=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
            d.list->ResourceBarrier(1,&t);
        }
        std::vector<D3D12_RAYTRACING_INSTANCE_DESC> instances;
        D3D12_QUERY_HEAP_DESC asQh{}; asQh.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP; asQh.Count=3;
        ComPtr<ID3D12QueryHeap> asQuery;
        check(d.device->CreateQueryHeap(&asQh,IID_PPV_ARGS(&asQuery)),"Create AS timestamp heap");
        auto asTicks=d.buffer(24,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        d.list->EndQuery(asQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
#ifdef RT_PIX_EVENTS
        PIXBeginEvent(d.list.Get(),PIX_COLOR_DEFAULT,"Acceleration structure build");
#endif
        auto addInstance=[&](ComPtr<ID3D12Resource> as,UINT id) {
            D3D12_RAYTRACING_INSTANCE_DESC inst{};
            inst.Transform[0][0]=inst.Transform[1][1]=inst.Transform[2][2]=1;
            inst.InstanceID=id; inst.InstanceMask=0xff; inst.AccelerationStructure=as->GetGPUVirtualAddress();
            instances.push_back(inst);
        };
        // Static triangles only. Resolve the destination before writing TLAS addresses.
        auto packedBlas=[&](D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS in) {
            in.Flags|=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_ALLOW_COMPACTION;
            const auto slot=d.resources.size();
            auto original=d.buildAS(in);
            const auto before=original->GetDesc().Width;
            auto flush=[&] {
                d.submit();
                check(d.allocator->Reset(),"compact allocator");
                check(d.list->Reset(d.allocator.Get(),nullptr),"compact list");
            };
            const auto tmp=d.resources.size();
            auto result=d.buffer(8,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                                 D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
            auto read=d.buffer(8,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
            D3D12_RAYTRACING_ACCELERATION_STRUCTURE_POSTBUILD_INFO_DESC info{};
            info.InfoType=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_POSTBUILD_INFO_COMPACTED_SIZE;
            info.DestBuffer=result->GetGPUVirtualAddress();
            auto address=original->GetGPUVirtualAddress();
            d.list->EmitRaytracingAccelerationStructurePostbuildInfo(&info,1,&address);
            D3D12_RESOURCE_BARRIER b{};
            b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            b.Transition.pResource=result.Get();
            b.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
            b.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE;
            d.list->ResourceBarrier(1,&b);
            d.list->CopyResource(read.Get(),result.Get());
            flush();
            void* ptr=nullptr;
            check(read->Map(0,nullptr,&ptr),"compact size");
            UINT64 bytes=0;
            std::memcpy(&bytes,ptr,8);
            read->Unmap(0,nullptr);
            d.resources.resize(tmp);
            DXGI_QUERY_VIDEO_MEMORY_INFO mem{};
            if(!bytes || bytes>=before || (d.budgetAdapter &&
                SUCCEEDED(d.budgetAdapter->QueryVideoMemoryInfo(0,DXGI_MEMORY_SEGMENT_GROUP_LOCAL,&mem)) &&
                mem.CurrentUsage+bytes+(32ull<<20)>mem.Budget)) return original;
            auto dst=d.buffer(bytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE,
                              D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
            d.list->CopyRaytracingAccelerationStructure(dst->GetGPUVirtualAddress(),address,
                D3D12_RAYTRACING_ACCELERATION_STRUCTURE_COPY_MODE_COMPACT);
            d.uavBarrier(dst.Get());
            flush();
            d.resources[slot].Reset();
            std::cerr<<"blas_pack="<<before<<"/"<<bytes<<"\n";
            return dst;
        };
        auto blas=[&](const D3D12_RAYTRACING_GEOMETRY_DESC& geom) {
            D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS in{};
            in.Type=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL;
            in.DescsLayout=D3D12_ELEMENTS_LAYOUT_ARRAY; in.NumDescs=1; in.pGeometryDescs=&geom;
            // MINIMIZE_MEMORY on the separate procedural sphere BLAS can
            // cost more per ray even when the triangle data shrinks.
            bool faceMemory=meshPolicy && !traceMesh && geom.Type==D3D12_RAYTRACING_GEOMETRY_TYPE_TRIANGLES;
            in.Flags=blasPolicy=="build" ? D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_BUILD :
                     (faceMemory || blasPolicy=="memory") ? D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_MINIMIZE_MEMORY :
                                            D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_TRACE;
            if(std::getenv("RT_AS_PACK") && geom.Type==D3D12_RAYTRACING_GEOMETRY_TYPE_TRIANGLES &&
               !interactive && trajectory.empty() && !std::getenv("RT_STUDIO_CACHE")) return packedBlas(in);
            if((pathFlags&512u) && geom.Type==D3D12_RAYTRACING_GEOMETRY_TYPE_TRIANGLES)
                return studioBlas(d,in,vertices.data(),vertices.size()*sizeof(vertices[0]),faces);
            return d.buildAS(in);
        };
        uint64_t ommArrayBytes=0,triangleBlasBytes=0,sphereBlasBytes=0;
        double triangleUploadMs=0;
#ifdef RT_OMM_DXR
        ComPtr<ID3D12Resource> ommArray;
        if(ommDemo || ommAlpha) {
            std::vector<uint8_t> packed(128,0);
            const auto format=ommAlpha ? D3D12_RAYTRACING_OPACITY_MICROMAP_FORMAT_OC1_4_STATE :
                                         D3D12_RAYTRACING_OPACITY_MICROMAP_FORMAT_OC1_2_STATE;
            packed[0]=ommAlpha ? bakeOmmAlphaLevel1() : 0x05;
            D3D12_RAYTRACING_OPACITY_MICROMAP_DESC ommDesc{};
            ommDesc.ByteOffset=0;
            ommDesc.SubdivisionLevel=1;
            ommDesc.Format=format;
            D3D12_RAYTRACING_OPACITY_MICROMAP_HISTOGRAM_ENTRY histogram{};
            histogram.Count=1;
            histogram.SubdivisionLevel=ommDesc.SubdivisionLevel;
            histogram.Format=ommDesc.Format;
            auto raw=d.upload(packed);
            auto descs=d.upload(&ommDesc,sizeof(ommDesc));
            D3D12_RAYTRACING_OPACITY_MICROMAP_ARRAY_DESC arrayDesc{};
            arrayDesc.NumOmmHistogramEntries=1;
            arrayDesc.pOmmHistogram=&histogram;
            arrayDesc.InputBuffer=raw->GetGPUVirtualAddress();
            arrayDesc.PerOmmDescs.StartAddress=descs->GetGPUVirtualAddress();
            arrayDesc.PerOmmDescs.StrideInBytes=sizeof(ommDesc);
            D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS arrayInputs{};
            arrayInputs.Type=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_OPACITY_MICROMAP_ARRAY;
            arrayInputs.DescsLayout=D3D12_ELEMENTS_LAYOUT_ARRAY;
            arrayInputs.NumDescs=1;
            arrayInputs.pOpacityMicromapArrayDesc=&arrayDesc;
            ommArray=d.buildAS(arrayInputs);
            ommArrayBytes=ommArray->GetDesc().Width;
        }
#endif
        if(!quads.empty()) {
            auto uploadStart=Timer::now();
#ifdef RT_AGILITY_PREVIEW
            if(mixedClas && vertices.size()!=quads.size()*18) throw std::runtime_error("mixed face count");
            auto vb=mixedClas ? clusterStats.mixed.upload(d,vertices,lights) : compressedVertices ? packPositions(d,vertices) : d.upload(vertices);
#else
            auto vb=d.upload(vertices);
#endif
#ifdef RT_AGILITY_PREVIEW
            if (clustered) {
                triangleUploadMs=std::chrono::duration<double,std::milli>(Timer::now()-uploadStart).count();
                addInstance(buildClustered(d,vb.Get(),UINT(quads.size()),clusterStats),0);
            } else
#endif
            {
            D3D12_RAYTRACING_GEOMETRY_DESC g{}; g.Type=D3D12_RAYTRACING_GEOMETRY_TYPE_TRIANGLES;
            // Inline alpha tests need candidates even when the SDK has no OMM support.
            g.Flags=(alphaCutout || ommAlpha || scene.hasLinks()) ? D3D12_RAYTRACING_GEOMETRY_FLAG_NONE : D3D12_RAYTRACING_GEOMETRY_FLAG_OPAQUE;
            g.Triangles.VertexFormat=DXGI_FORMAT_R32G32B32_FLOAT;
            g.Triangles.VertexCount=UINT(vertices.size()/3);
            if(indexVertices) {
                const bool shortIndex=!faces.indices16.empty();
                auto ib=shortIndex ? d.upload(faces.indices16) : d.upload(faces.indices32);
                g.Triangles.IndexFormat=shortIndex ? DXGI_FORMAT_R16_UINT : DXGI_FORMAT_R32_UINT;
                g.Triangles.IndexCount=3*faces.triangles();
                g.Triangles.IndexBuffer=ib->GetGPUVirtualAddress();
            }
            triangleUploadMs=std::chrono::duration<double,std::milli>(Timer::now()-uploadStart).count();
            g.Triangles.VertexBuffer.StartAddress=vb->GetGPUVirtualAddress(); g.Triangles.VertexBuffer.StrideInBytes=12;
#ifdef RT_OMM_DXR
            if(ommDemo || ommAlpha) {
                std::vector<uint32_t> indices(vertices.size()/9,0);
                auto indexBuffer=d.upload(indices);
                D3D12_RAYTRACING_GEOMETRY_OMM_LINKAGE_DESC linkage{};
                linkage.OpacityMicromapArray=ommArray->GetGPUVirtualAddress();
                linkage.OpacityMicromapIndexFormat=DXGI_FORMAT_R32_UINT;
                linkage.OpacityMicromapIndexBuffer.StartAddress=indexBuffer->GetGPUVirtualAddress();
                linkage.OpacityMicromapIndexBuffer.StrideInBytes=sizeof(uint32_t);
                D3D12_RAYTRACING_GEOMETRY_DESC ommGeometry{};
                ommGeometry.Type=D3D12_RAYTRACING_GEOMETRY_TYPE_OMM_TRIANGLES;
                ommGeometry.Flags=D3D12_RAYTRACING_GEOMETRY_FLAG_NONE;
                ommGeometry.OmmTriangles.pTriangles=&g.Triangles;
                ommGeometry.OmmTriangles.pOmmLinkage=&linkage;
                addInstance(blas(ommGeometry),0);
            } else
#endif
            {
                auto as=blas(g);
                triangleBlasBytes=as->GetDesc().Width;
                addInstance(as,faces.instanceId);
            }
            }
        }
        if(!hairBounds.empty()) {
            auto hb=d.upload(hairBounds);
            D3D12_RAYTRACING_GEOMETRY_DESC hg{};
            hg.Type=D3D12_RAYTRACING_GEOMETRY_TYPE_PROCEDURAL_PRIMITIVE_AABBS;
            hg.Flags=D3D12_RAYTRACING_GEOMETRY_FLAG_OPAQUE | D3D12_RAYTRACING_GEOMETRY_FLAG_NO_DUPLICATE_ANYHIT_INVOCATION;
            hg.AABBs.AABBCount=hairBounds.size();
            hg.AABBs.AABBs={hb->GetGPUVirtualAddress(),sizeof(hairBounds[0])};
            if(wave_studio::compareFibers()) {
                addInstance(blas(hg),hairBase);
                instances.back().InstanceMask=1;
            }
            UINT j=0;
            size_t frameIndex=0;
            std::cerr<<"fiber_instance_base="<<instances.size()<<"\n";
            for(UINT batch:strandSizes) {
                hg.AABBs.AABBCount=batch;
                hg.AABBs.AABBs.StartAddress=hb->GetGPUVirtualAddress()+j*sizeof(hairBounds[0]);
                addInstance(blas(hg),hairBase+j);
                if(!fiberFrames.empty()) std::memcpy(instances.back().Transform,fiberFrames[frameIndex++].m,sizeof(fiberFrames.front().m));
                j+=batch;
                if(wave_studio::compareFibers()) instances.back().InstanceMask=2;
                if(wave_studio::diagnostic("hair")) instances.back().InstanceMask=0;
            }
            std::cerr<<"fiber_rotations="<<fiberFrames.size()<<"\n";
            std::cerr<<"fiber_blas="<<strandSizes.size()<<"\n";
            std::cerr<<"studio_aabbs="<<hairBounds.size()<<"\n";
        }
        if(!spheres.empty()) {
            auto ab=d.upload(boxes);
            D3D12_RAYTRACING_GEOMETRY_DESC g{}; g.Type=D3D12_RAYTRACING_GEOMETRY_TYPE_PROCEDURAL_PRIMITIVE_AABBS;
            g.Flags=D3D12_RAYTRACING_GEOMETRY_FLAG_OPAQUE; g.AABBs.AABBCount=boxes.size();
            g.AABBs.AABBs.StartAddress=ab->GetGPUVirtualAddress(); g.AABBs.AABBs.StrideInBytes=sizeof(D3D12_RAYTRACING_AABB);
            auto prototype=blas(g);
            sphereBlasBytes=prototype->GetDesc().Width;
            for(UINT j=0;j<side*side;++j) {
                addInstance(prototype,1);
                instances.back().Transform[0][3]=((j%side+.5f)/side-.5f)*1.75f;
                instances.back().Transform[1][3]=((j/side+.5f)/side-.5f)*1.75f;
            }
        }
        if(side>1 && (spheres.size()!=1 || instances.size()!=1+side*side))
            throw std::runtime_error("Grid requires one sphere prototype and static surfaces");
        auto ib=d.upload(instances);
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS ti{};
        ti.Type=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL;
        ti.DescsLayout=D3D12_ELEMENTS_LAYOUT_ARRAY; ti.NumDescs=UINT(instances.size());
        ti.InstanceDescs=ib->GetGPUVirtualAddress();
        ti.Flags=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_TRACE;
        if(streamTlas!="rebuild") ti.Flags|=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_ALLOW_UPDATE;
        if((move || ptlas) && (instances.size()!=1+side*side || !std::isfinite(shift)))
            throw std::runtime_error("Expected surfaces and spheres with finite translation");
        if(spread && ((!move && trajectory.empty()) || side<2 || (side&(side-1))))
            throw std::runtime_error("--spread needs a moving power-of-two grid");
        std::vector<UINT> changes;
        UINT partitionsTouched=0,lastPartition=UINT_MAX;
        if(move || (!trajectory.empty() && !spheres.empty())) for(UINT j=0;j<side*side;++j) {
            // An odd multiplier permutes the columns for power-of-two grids.
            if((spread ? ((j%side)*97)%side : j/side)>=rows) continue;
            changes.push_back(UINT(instances.size())-side*side+j);
            if(lastPartition!=j/64) { ++partitionsTouched; lastPartition=j/64; }
        }
        auto top=[&](ComPtr<ID3D12Resource> previous) {
#ifdef RT_AGILITY_PREVIEW
            if(ptlas) return partitioned(d,instances,previous,changes,shift);
#endif
            return d.buildAS(ti);
        };
        auto tlas=top({});
#ifdef RT_PIX_EVENTS
        PIXEndEvent(d.list.Get());
#endif
        d.list->EndQuery(asQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
        ComPtr<ID3D12Resource> previousTlas, previousSphereBuf;
        uint64_t previousAsBytes=0;
        UINT movingSphere=UINT_MAX;
        if(changePreviousSphere && previousSphereShift!=0) {
            for(UINT i=0;i<spheres.size();++i)
                if(mats[spheres[i].material].kind==uint32_t(Kind::Diffuse)) { movingSphere=i; break; }
            if(movingSphere==UINT_MAX) throw std::runtime_error("No diffuse sphere to move");
            auto oldSpheres=spheres;
            auto oldBoxes=boxes;
            auto& sphere=oldSpheres[movingSphere];
            sphere.p[0]+=previousSphereShift;
            if(!std::isfinite(sphere.p[0])) throw std::runtime_error("Previous sphere position overflow");
            auto& box=oldBoxes[movingSphere];
            const float inf=std::numeric_limits<float>::infinity();
            box.MinX=std::nextafter(sphere.p[0]-sphere.radius,-inf);
            box.MaxX=std::nextafter(sphere.p[0]+sphere.radius,inf);
            previousSphereBuf=d.upload(oldSpheres);
            auto ab=d.upload(oldBoxes);
            D3D12_RAYTRACING_GEOMETRY_DESC g{};
            g.Type=D3D12_RAYTRACING_GEOMETRY_TYPE_PROCEDURAL_PRIMITIVE_AABBS;
            g.Flags=D3D12_RAYTRACING_GEOMETRY_FLAG_OPAQUE; g.AABBs.AABBCount=oldBoxes.size();
            g.AABBs.AABBs.StartAddress=ab->GetGPUVirtualAddress();
            g.AABBs.AABBs.StrideInBytes=sizeof(D3D12_RAYTRACING_AABB);
            auto oldBlas=blas(g);
            previousAsBytes=oldBlas->GetDesc().Width;
            auto oldInstances=instances;
            bool found=false;
            for(auto& inst:oldInstances) if(inst.InstanceID==1) {
                inst.AccelerationStructure=oldBlas->GetGPUVirtualAddress(); found=true;
            }
            if(!found) throw std::runtime_error("Missing sphere instance");
            auto oldIb=d.upload(oldInstances);
            auto oldTi=ti; oldTi.InstanceDescs=oldIb->GetGPUVirtualAddress();
            previousTlas=d.buildAS(oldTi);
            previousAsBytes+=previousTlas->GetDesc().Width;
        }
#ifdef RT_AGILITY_PREVIEW
        std::vector<D3D12_RAYTRACING_INSTANCE_DESC> frameOriginal;
        if(clasFrames && move) frameOriginal=instances;
#endif
        if(move) {
            for(UINT j:changes) instances[j].Transform[0][3]+=shift;
            if(!ptlas) ti.InstanceDescs=d.upload(instances)->GetGPUVirtualAddress();
            tlas=top(tlas);
        }
        d.list->EndQuery(asQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,2);
        d.list->ResolveQueryData(asQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,3,asTicks.Get(),0);

        // Retain the build allocator until its fence completes, including on
        // exceptions while preparing texture uploads or creating the PSO.
        struct BuildSubmission {
            ComPtr<ID3D12CommandAllocator> allocator;
            ComPtr<ID3D12GraphicsCommandList4> list;
            ComPtr<ID3D12Fence> done;
            HANDLE event=nullptr;
            ~BuildSubmission() {
                if(event) {
                    if(done->GetCompletedValue()<1) WaitForSingleObject(event,INFINITE);
                    CloseHandle(event);
                }
            }
        } build;
        // Keep scene decoding and device creation asynchronous. On a cold
        // offline launch, submit AS construction adjacent to the first trace
        // so shader setup cannot leave an idle interval between GPU jobs.
        const bool contiguousAS=pipelineSetup && pathWave && !interactive && std::getenv("RT_CONTIGUOUS_AS");
        if(pipelineSetup && !contiguousAS) {
            check(d.device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&build.done)),"AS fence");
            check(d.list->Close(),"Close AS commands");
            build.list.Swap(d.list);
            build.allocator.Swap(d.allocator);
            check(d.device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&d.allocator)),"Render allocator");
            check(d.device->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,d.allocator.Get(),nullptr,IID_PPV_ARGS(&d.list)),"Render list");
            ID3D12CommandList* lists[]={build.list.Get()};
            d.queue->ExecuteCommandLists(1,lists);
            check(d.queue->Signal(build.done.Get(),1),"AS completion");
            build.event=CreateEventW(nullptr,FALSE,FALSE,nullptr);
            if(!build.event || FAILED(build.done->SetEventOnCompletion(1,build.event))) {
                if(build.event) CloseHandle(build.event);
                build.event=nullptr;
                check(build.done->SetEventOnCompletion(1,nullptr),"Wait AS");
            }
        }
        upload.finish(scene);
        std::unique_ptr<CheckerTexture> checker;
        const bool imageAlbedo=!scene.albedoPixels.empty() || !scene.materialAlbedoMaps.empty();
        const bool normalMapped=!scene.normalPixels.empty();
#ifdef RT_AGILITY_PREVIEW
        if(clasStf && !imageAlbedo) throw std::runtime_error("CLAS STF requires mapped albedo");
#endif
        // The fallback layers are a neutral normal and a white albedo.
        if((detailLod&4u) && !normalMapped) detailLod|=16u;
        if((detailLod&8u) && !checkerMode && scene.albedoPixels.empty()) detailLod|=32u;
        const bool environmentMapped=!scene.envPixels.empty();
        const bool smoothNormals=std::any_of(scene.primitives.begin(),scene.primitives.end(),[](const Primitive& p){return p.hasNormals;}) &&
            !(alphaCutout || ommAlpha || ommDemo || wavefrontPrimary || wavefrontCompact || wavefrontBounce || wavefrontTransport || raygen || clustered || formula || probe || mode || temporal || recursive || pairedResident || risCandidates || spatialRis || temporalRis || requestFast);
        if(checkerMode || imageAlbedo || normalMapped || environmentMapped || smoothNormals) checker=std::make_unique<CheckerTexture>(d,scene,checkerMode!=0,wave_studio::compressedAtlas(pathFlags));
        std::unique_ptr<OmmAlphaTexture> alphaTexture;
        if(alphaCutout || ommAlpha) alphaTexture=std::make_unique<OmmAlphaTexture>(d,scene);
        if(checker && alphaCutout) {
            D3D12_SHADER_RESOURCE_VIEW_DESC srv{}; srv.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
            srv.Format=DXGI_FORMAT_R32_FLOAT; srv.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D; srv.Texture2D.MipLevels=1;
            auto slot=checker->heap->GetCPUDescriptorHandleForHeapStart();
            slot.ptr+=3*d.device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
            d.device->CreateShaderResourceView(alphaTexture->texture.Get(),&srv,slot);
        }
        const bool textureBinding=checkerMode || imageAlbedo || normalMapped || environmentMapped || smoothNormals || alphaCutout || ommAlpha;
        D3D12_ROOT_PARAMETER root[13]{};
        D3D12_DESCRIPTOR_RANGE checkerRange[2]{}; checkerRange[0].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_SRV;
        checkerRange[0].NumDescriptors=checker ? 3 : 1; checkerRange[0].BaseShaderRegister=6;
        checkerRange[1].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_SRV; checkerRange[1].NumDescriptors=1;
        checkerRange[1].BaseShaderRegister=10; checkerRange[1].OffsetInDescriptorsFromTableStart=3;
        root[11].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        root[11].DescriptorTable.NumDescriptorRanges=checker && alphaCutout ? 2 : 1; root[11].DescriptorTable.pDescriptorRanges=checkerRange;
        root[12].ParameterType=D3D12_ROOT_PARAMETER_TYPE_SRV; root[12].Descriptor.ShaderRegister=9;
        root[9].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV; root[9].Descriptor.ShaderRegister=2;
        root[10].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV; root[10].Descriptor.ShaderRegister=3;
        root[8].ParameterType=D3D12_ROOT_PARAMETER_TYPE_SRV; root[8].Descriptor.ShaderRegister=5;
        for(UINT i=0;i<5;++i) {
            root[i].ParameterType=D3D12_ROOT_PARAMETER_TYPE_SRV; root[i].Descriptor.ShaderRegister=i;
            root[i].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        }
        root[5].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV; root[5].Descriptor.ShaderRegister=0;
        root[6].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV; root[6].Descriptor.ShaderRegister=1;
        root[7].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        root[7].Constants.ShaderRegister=0; root[7].Constants.Num32BitValues=sizeof(Params)/4;
        D3D12_STATIC_SAMPLER_DESC checkerSampler{};
        checkerSampler.Filter=D3D12_FILTER_MIN_MAG_MIP_LINEAR;
        checkerSampler.AddressU=checkerSampler.AddressV=D3D12_TEXTURE_ADDRESS_MODE_WRAP;
        checkerSampler.AddressW=D3D12_TEXTURE_ADDRESS_MODE_WRAP;
        if((alphaCutout || ommAlpha) && scene.opacityPixels.empty()) checkerSampler.AddressU=checkerSampler.AddressV=D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
        checkerSampler.MaxLOD=D3D12_FLOAT32_MAX; checkerSampler.ComparisonFunc=D3D12_COMPARISON_FUNC_ALWAYS;
        if(wavefrontCompact || wavefrontBounce || wavefrontTransport) {
            root[10].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV; root[10].Descriptor.ShaderRegister=3;
        }
        if(wavefrontIndirect) { root[11].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV; root[11].Descriptor.ShaderRegister=4; }
        D3D12_ROOT_SIGNATURE_DESC rs{}; rs.NumParameters=13; rs.pParameters=root;
        if(textureBinding) { rs.NumStaticSamplers=1; rs.pStaticSamplers=&checkerSampler; }
        ComPtr<ID3DBlob> signature,error;
        HRESULT hr=D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,&signature,&error);
        if(FAILED(hr) && error) throw std::runtime_error(static_cast<const char*>(error->GetBufferPointer()));
        check(hr,"Serialize root signature");
        ComPtr<ID3D12RootSignature> rootSig;
        check(d.device->CreateRootSignature(0,signature->GetBufferPointer(),signature->GetBufferSize(),
              IID_PPV_ARGS(&rootSig)),"CreateRootSignature");
        if(raygen) {
#ifdef RT_AGILITY_PREVIEW
            D3D12_FEATURE_DATA_D3D12_OPTIONS5 caps{};
            D3D12_FEATURE_DATA_D3D12_OPTIONS22 opts{};
            check(d.device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS5,&caps,sizeof(caps)),"Tier");
            check(d.device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS22,&opts,sizeof(opts)),"SER");
            std::cout<<"SER hardware="<<opts.ShaderExecutionReorderingActuallyReorders<<"\n";
            if(clustered || caps.RaytracingTier<D3D12_RAYTRACING_TIER_1_2 ||
               (ser && !opts.ShaderExecutionReorderingActuallyReorders))
                throw std::runtime_error("Need DXR 1.2, traditional AS and hardware SER for --ser");
#else
            throw std::runtime_error("Use rt_dxr_agility for DXR 1.2");
#endif
        }
        if(noShadowTraversal && !staticNoStats)
            throw std::runtime_error("Shadow traversal ablation requires --no-stats --static-no-stats");
        if(checkerMode && (!staticNoStats || risCandidates || noShadowTraversal || move || ptlas ||
           terminalNee || mode || temporal || recursive || emitter!="uniform" || bound || budget || roulette ||
           eager || clearSegments || auditClear || emitterCV || guardCV || deviceLights || pathMode!="off"))
            throw std::runtime_error("Checker requires ordinary inline surface and --no-stats --static-no-stats");
        if((imageAlbedo || normalMapped || environmentMapped) && (checkerMode || ommAlpha || ommDemo || requestFast || risCandidates || spatialRis || temporalRis || wavefrontPrimary || wavefrontCompact || wavefrontBounce || wavefrontTransport || raygen || (clustered && (normalMapped || environmentMapped || staticNoStats || stochasticAlbedo)) || formula || (probe && probe<11) || mode || temporal || recursive || pairedResident))
            throw std::runtime_error("texture maps require standard inline transport");
        if((stochasticAlbedo || stochasticNormal) && ((!imageAlbedo && stochasticAlbedo) || (!normalMapped && stochasticNormal) || !staticNoStats || collect || checkerMode || alphaCutout || ommAlpha || ommDemo ||
           requestFast || risCandidates || spatialRis || temporalRis || wavefrontPrimary || raygen || clustered || med.enabled ||
           formula || probe || mode || temporal || recursive || pairedResident || pathMode!="off" || !budgetPath.empty() ||
           !spectrum.first.empty() || emitterCV || guardCV || clearSegments || auditClear || noShadowTraversal || sampleLanes!=1 ||
           prefixDepth || digitShift || strataShadow || !sequence.empty() || !trajectory.empty()))
            throw std::runtime_error("--stochastic-albedo / --stochastic-normal require their texture map, --no-stats --static-no-stats and ordinary RGB surface tracing");
        if(risCandidates && (temporal || mode || recursive || med.enabled || raygen || clustered ||
           formula || probe || requestFast || sampleLanes!=1 || pairedResident ||
           baselineMask || !trajectory.empty() || emitter!="uniform" || bound || budget || roulette ||
           emitterCV || guardCV || clearSegments || noShadowTraversal || ser || lights.empty()))
            throw std::runtime_error("RIS requires ordinary inline surface rendering, uniform lights and no shadow policies");
        if(!risNeighbors.empty() && (!spatialRis || temporalRis))
            throw std::runtime_error("--ris-neighbors requires spatial RIS without temporal reuse");
        if(spatialRis && (!staticNoStats || spp!=1 || depth<2 || terminalNee || move || ptlas ||
                          pathMode!="off" || eager))
            throw std::runtime_error("Spatial RIS requires 1 spp, depth >= 2, static no-stats and ordinary surface paths");
        if(staticNoStats && (collect || wave || requestFast || temporal || mode || recursive ||
           med.enabled || raygen || clustered || formula || probe || sampleLanes!=1 ||
           pairedResident || baselineMask || !trajectory.empty()))
            throw std::runtime_error("Static no-stats requires --no-stats and ordinary inline surface rendering");
        bool fast=requestFast && !collect && !temporal && !mode && !recursive && !med.enabled &&
                  !raygen && !clustered && !eager && !bound && !budget && !roulette;
        if(formula && ((formula!=1 && formula!=2 && formula!=4 && formula!=8 && formula!=15 && formula!=16 && formula!=17 && formula!=32) ||
            requestFast || temporal || mode || scene.medium.enabled || raygen || clustered ||
            !trajectory.empty() || baselineMask || measures%2==0))
            throw std::runtime_error("Formula comparison requires ordinary inline surface and odd resident count");
        if(probe>=11 && (!spheres.empty() || spp!=1 || sampleLanes!=1 || probeBase || pathWave ||
                         lightMix || scene.hasLinks() || alphaCutout || roomShader || liveHistory ||
                         staticNoStats || wavefrontPrimary || risCandidates || guideAov || matchedCenter))
            throw std::runtime_error("Multi-hit probe needs ordinary triangle-only 1 spp, --no-stats --resident N");
        if(probeBase && (probe<2 || probeBase<2 || probeBase>4 || measures%2==0))
            throw std::runtime_error("Use primary probes 2..4 and odd resident count for paired diagnostics");
        if(probe && (probe<1 || probe>15 || formula || !measures || requestFast || collect ||
                     mode || temporal || scene.medium.enabled || raygen || clustered || baselineMask ||
                     pairedResident || !trajectory.empty() || spp>1024))
            throw std::runtime_error("Probe requires resident inline surface, --no-stats and spp <=1024");
        // The group barrier requires complete tiles, no early reuse exits,
        // and no stateful shadow sequence carried from one sample to the next.
        if(sampleLanes!=1 && ((sampleLanes!=2 && sampleLanes!=4) || !pathSobol ||
           scene.width%8 || scene.height%8 || (roulette && !strataShadow) || budget || bound || requestFast ||
           probe || temporal || mode || recursive || raygen || clustered || formula ||
           baselineMask || !trajectory.empty() || pairedResident))
            throw std::runtime_error("sample lanes require 2 or 4, complete 8x8 tiles, single Sobol surface and no stateful shadow thinning");
        bool localCloth=!wavefrontPrimary && std::none_of(scene.materials.begin(),scene.materials.end(),
            [](const Material& m){return m.clothPairedAlbedo && m.albedoMap>=0;});
        if((materialWave || materialSer) && (!compactActive || cacheFlags!=0x3000u || !splitDenoise ||
            previousCamera || giLoad || giSave || collect || scene.medium.enabled || scene.hasLinks() ||
            alphaCutout || checkerMode || environmentNee || wavefrontPrimary || raygen || clustered ||
            lightMix || guideAov || stochasticAlbedo || stochasticNormal || spectral || ommAlpha || ommDemo))
            throw std::runtime_error("Material scheduling needs static --compact-gi --compact-active --detail-denoise --no-stats");
        const bool globalPath=(pathFlags&2u)!=0;
        const unsigned pathPlanes=((pathFlags&32u) ? 2 : 0)+((pathFlags&16u) ? 3 : 0)+((pathFlags&4u) ? 7 : 8);
        unsigned queueMode=0;
        if(globalPath && studioService) {
            if(auto mode=std::getenv("RT_STUDIO_DISPATCH")) {
                if(std::string(mode)=="zero") queueMode=1;
                else if(std::string(mode)=="full") queueMode=2;
                else if(std::string(mode)!="count") throw std::runtime_error("Invalid RT_STUDIO_DISPATCH");
            }
        }
        if(globalPath && (uint64_t(scene.width)*scene.height>65535ull*64 || (measures && !studioService)))
            throw std::runtime_error("Global path queues require a single draw of at most 4194240 pixels");
        if(pathWave && (collect || batchPasses!=1 || temporal || probe || scene.medium.enabled ||
            regionEnabled || transport::selection() || emitterCV || environmentNee ||
            scene.hasLinks() || alphaCutout || checkerMode || wavefrontPrimary || raygen || clustered ||
            lightMix || guideAov || spectral || ommAlpha || ommDemo || sampleLanes!=1 || risCandidates ||
            scene.aperture!=0 || spp>64 || depth>16 || materialWave || materialSer || emitter!="uniform"))
            throw std::runtime_error("Path wave needs a static pinhole beauty pass, uniform emitters, --no-stats, <=64 spp and <=16 vertices");
        const SceneFeatures sceneFeatures(scene);
        const bool staticGI=cacheFlags==0x3000u && !collect && !previousCamera && !giLoad && !giSave;
        const char* profile=staticGI && specializeScene && emitter=="uniform" && cameraFlags==0
            ? sceneFeatures.uniformProfile() : "";
        if(liveHistory && (spp!=1 || collect || scene.aperture!=0 || scene.hasLinks() ||
           regionEnabled || scene.medium.enabled || alphaCutout || lightMix || guideAov ||
           spectrum.count || spectralPair || materialWave || materialSer || environmentNee ||
           sampleLanes!=1 || risCandidates || cacheFlags || transport::selection() ||
           (nrdInput && presentFrames>=0) || !(checkerMode || imageAlbedo || normalMapped || environmentMapped || smoothNormals)))
            throw std::runtime_error("live history requires textured pinhole beauty, 1 spp and --no-stats");
        if((lodSession || rayLod || detailLod) && clustered) throw std::runtime_error("--ray-lod requires inline traversal");
        if((projectedShadows || transportPolicy) && (liveHistory || wavefrontPrimary || raygen || clustered)) {
            std::cerr<<"retaining existing traversal for this shader family\n";
            projectedShadows=transportPolicy=false;
        }
        auto shader=probe>=11 ? loadComputeBinary(std::string(RT_DXR_SHADER_PATH)+".probe"+std::to_string(probe)) :
                    roomShader ? loadComputeBinary(roomShader) : matchedCenter ? loadComputeBinary(RT_DXR_SHADER_PATH ".matched") : liveHistory ? loadComputeBinary(leanHistory ? RT_DXR_SHADER_PATH ".live.lean" : motionHistory ? motionHistory : indirectHistory ? RT_DXR_SHADER_PATH ".live.gi" : haarHistory ? RT_DXR_SHADER_PATH ".live.haar" : RT_DXR_SHADER_PATH ".live") : wavefrontPrimary ? readWavefrontShader(false,wavefrontCompact || wavefrontBounce) : readShader(clustered,raygen,scene.medium.enabled,fast,formula,probe,sampleLanes,false,staticNoStats,noShadowTraversal,risCandidates!=0,spatialRis,false,false,checkerMode!=0 || imageAlbedo || normalMapped || environmentMapped || smoothNormals,ommDemo,alphaCutout,ommAlpha,&spectrum,stochasticAlbedo,stochasticNormal,scene.hasLinks(),lightMix,environmentNee,guideAov,uniformVolume,staticGI,profile,&localCloth); D3D12_COMPUTE_PIPELINE_STATE_DESC ps{};
        if(!misShaders.empty()) {
            const bool profileSingle=measures>0 && misShaders.size()==1 && !pendingMis && !probe && batchPasses==1 && !lodSession;
            if((!interactive && !profileSingle) || !transportPolicy || !localCloth || pathWave || studioService ||
               liveHistory || wavefrontPrimary || raygen || clustered || projectedShadows)
                throw std::runtime_error("MIS shaders require interactive or single resident local transport policy");
            if(pendingMis) rt::waitForMisShaders();
            shader=loadComputeBinary(misShaders.front());
        }
        if(pathWave && (pathFlags&2048u)) pathFlags|=wave_studio::experiments(pathFlags);
        if((pathFlags&2048u) && std::getenv("RT_STUDIO_NAS")) pathFlags|=1024u;
        const char* study=pathWave ? std::getenv("RT_GRID_WAVE") : nullptr;
        if(study && pathFlags!=2u) throw std::runtime_error("RT_GRID_WAVE requires plain --path-global");
        const std::string pathPrefix=std::string(study ? study : RT_DXR_SHADER_PATH)+
            wave_studio::suffix(pathFlags)+
            ((pathFlags&8192u) && std::string_view(wave_studio::suffix(pathFlags))==".wave.qualityglass" ? ".counts" : "")+
            (imageAlbedo || normalMapped || environmentMapped || smoothNormals ? ".checker." : ".");
        const bool standardStudio=pathWave && (pathFlags&2048u) && std::string(wave_studio::suffix(pathFlags))==".wave";
        const bool qualityStudio=pathWave && (pathFlags&2048u) && std::string(wave_studio::suffix(pathFlags))==".wave.qualityglass";
        const bool preFiber=(standardStudio || qualityStudio) && std::getenv("RT_STUDIO_FIBER");
        const bool treeLinks=(standardStudio || qualityStudio) && std::getenv("RT_STUDIO_LINKS");
        const bool byDepth=standardStudio && depth>1 && std::getenv("RT_STUDIO_BOUNCE");
        wave_studio::LocalStudy localStudy;
        localStudy.configure((standardStudio || qualityStudio) && !(pathFlags&2u));
        if(qualityStudio && localStudy.route && localStudy.route!=3 && localStudy.route<19 && (localStudy.route<6 || localStudy.route>8))
            throw std::runtime_error("Unsupported quality Studio shader route");
        if(localStudy.route>=19 && !qualityStudio) throw std::runtime_error("Expected quality glass");
        if(qualityStudio && (localStudy.route==3 || localStudy.route>=19)) localStudy.rows=4;
        const std::string depthMode=byDepth ? std::getenv("RT_STUDIO_BOUNCE") : "";
        if(standardStudio || qualityStudio) std::cerr<<"studio_variants="<<preFiber<<","<<treeLinks<<","<<byDepth<<"\n";
        std::string lanePrefix;
        unsigned laneMode=0;
        if(pathWave && std::getenv("RT_STUDIO_LANES")) {
            std::string mode=std::getenv("RT_STUDIO_LANES");
            if(mode=="prefix") laneMode=1;
            else if(mode=="match") laneMode=2;
            else if(mode=="multi") laneMode=3;
            else if(mode=="counts") laneMode=4;
            else if(mode=="half") laneMode=5;
            else throw std::runtime_error("Unknown RT_STUDIO_LANES variant");
            if(!standardStudio || pathFlags!=(2048u|512u|16u) || !std::getenv("RT_STUDIO_INDIRECT") ||
               !(imageAlbedo || normalMapped || environmentMapped || smoothNormals) || preFiber || treeLinks ||
               byDepth || std::getenv("RT_STUDIO_LOCAL") || std::getenv("RT_STUDIO_FRAMES"))
                throw std::runtime_error("Lane study requires a local native adaptive textured studio run");
            D3D12_FEATURE_DATA_D3D12_OPTIONS1 caps{};
            D3D12_FEATURE_DATA_SHADER_MODEL model{D3D_SHADER_MODEL_6_5};
            if(SUCCEEDED(d.device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS1,&caps,sizeof(caps))) &&
               caps.WaveOps && SUCCEEDED(d.device->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL,&model,sizeof(model))) &&
               model.HighestShaderModel>=D3D_SHADER_MODEL_6_5)
                lanePrefix="lanes"+std::to_string(laneMode)+".";
            else if(laneMode==4) throw std::runtime_error("Wave diagnostics unavailable");
            else laneMode=0;
            if(laneMode==5) {
                D3D12_FEATURE_DATA_D3D12_OPTIONS4 native{};
                if(FAILED(d.device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS4,&native,sizeof(native))) ||
                   !native.Native16BitShaderOpsSupported) {
                    laneMode=0;
                    lanePrefix.clear();
                }
            }
            std::cerr<<"studio_lanes="<<laneMode<<"\n";
        }
        const bool splitMaterial=pathWave && std::getenv("RT_STUDIO_SPLIT_MATERIAL");
        if(splitMaterial && (!qualityStudio || (pathFlags&(2u|8192u)) || localStudy.route || localStudy.mask ||
            byDepth || preFiber || treeLinks || laneMode || study))
            throw std::runtime_error("Split materials require local qualityglass base");
        const bool primaryOnly=localStudy.route==11 || localStudy.route==12 || localStudy.route==18;
        if(pathWave) shader=loadComputeBinary(pathPrefix+(laneMode==5 ? "" : lanePrefix)+
            ((primaryOnly || localStudy.tiledRays() || localStudy.route==32 || localStudy.route==33 || localStudy.route>=36) ? "d"+std::to_string(localStudy.route) : std::string(preFiber?"h0":"0"))+(splitMaterial?".split":""));
        pso::Entry cacheEntry;
        auto psoStart=Timer::now();
        ps.pRootSignature=rootSig.Get(); ps.CS={shader.data(),shader.size()};
        size_t wavefrontTraceShaderBytes=0;
        ComPtr<ID3D12PipelineState> pipeline;
        ComPtr<ID3D12PipelineState> wavefrontTracePipeline;
        ComPtr<ID3D12PipelineState> wavefrontShadePipeline;
        ComPtr<ID3D12PipelineState> wavefrontSecondShadePipeline;
        ComPtr<ID3D12PipelineState> wavefrontDispatchArgsPipeline;
        ComPtr<ID3D12CommandSignature> wavefrontDispatchSignature;
        ComPtr<ID3D12PipelineState> spatialPipeline;
        ComPtr<ID3D12StateObject> state;
        ComPtr<ID3D12Resource> table;
        D3D12_DISPATCH_RAYS_DESC rays{};
        if(wavefrontPrimary) {
            check(d.device->CreateComputePipelineState(&ps,IID_PPV_ARGS(&pipeline)),"Create wavefront ray-generation PSO");
            auto traceShader=readWavefrontShader(true,wavefrontCompact || wavefrontBounce,false,wavefrontBounce,wavefrontTransport,wavefrontTransportGrouped);
            wavefrontTraceShaderBytes=traceShader.size();
            ps.CS={traceShader.data(),traceShader.size()};
            check(d.device->CreateComputePipelineState(&ps,IID_PPV_ARGS(&wavefrontTracePipeline)),"Create wavefront intersection PSO");
            if(wavefrontCompact || wavefrontBounce || wavefrontTransport) {
                auto shadeShader=readWavefrontShader(false,true,true,wavefrontBounce,wavefrontTransport,wavefrontTransportGrouped,wavefrontTransportTwoBounce);
                ps.CS={shadeShader.data(),shadeShader.size()};
                check(d.device->CreateComputePipelineState(&ps,IID_PPV_ARGS(&wavefrontShadePipeline)),"Create wavefront shade PSO");
                if(wavefrontTransportTwoBounce) {
                    auto secondShader=readWavefrontShader(false,true,true,true,true,false,false,true);
                    ps.CS={secondShader.data(),secondShader.size()};
                    check(d.device->CreateComputePipelineState(&ps,IID_PPV_ARGS(&wavefrontSecondShadePipeline)),"Create second wavefront shade PSO");
                    if(wavefrontIndirect) {
                        auto argsShader=readWavefrontShader(false,true,false,true,true,false,false,false,true);
                        ps.CS={argsShader.data(),argsShader.size()};
                        check(d.device->CreateComputePipelineState(&ps,IID_PPV_ARGS(&wavefrontDispatchArgsPipeline)),"Create wavefront dispatch-args PSO");
                        D3D12_INDIRECT_ARGUMENT_DESC argument{}; argument.Type=D3D12_INDIRECT_ARGUMENT_TYPE_DISPATCH;
                        D3D12_COMMAND_SIGNATURE_DESC signature{}; signature.ByteStride=sizeof(D3D12_DISPATCH_ARGUMENTS);
                        signature.NumArgumentDescs=1; signature.pArgumentDescs=&argument;
                        check(d.device->CreateCommandSignature(&signature,nullptr,IID_PPV_ARGS(&wavefrontDispatchSignature)),"Create wavefront dispatch signature");
                    }
                }
            }
        }
        if(raygen || materialSer) {
            std::vector<char> materialLibrary;
            if(materialSer) {
                // OPTIONS22 ABI for builds using Windows SDKs predating SM 6.9.
                struct { BOOL reorders, byteViews; UINT maxDispatch, maxMesh; } options{};
                HRESULT support=d.device->CheckFeatureSupport(static_cast<D3D12_FEATURE>(65),&options,sizeof(options));
                std::cout<<"SER support="<<support<<" reorders="<<options.reorders<<" tier="<<d.raytracingTier<<"\n";
                if(FAILED(support) || !options.reorders || d.raytracingTier<12)
                    throw std::runtime_error("Hardware SER needs DXR 1.2 with invocation reordering");
                materialLibrary=loadComputeBinary(std::string(RT_DXR_SHADER_PATH)+".ser"+
                    (imageAlbedo || normalMapped || environmentMapped || smoothNormals ? ".checker" : ""));
            }
            D3D12_DXIL_LIBRARY_DESC lib{};
            lib.DXILLibrary=ps.CS;
            if(materialSer) lib.DXILLibrary={materialLibrary.data(),materialLibrary.size()};
            D3D12_RAYTRACING_SHADER_CONFIG config{4,8};
            D3D12_RAYTRACING_PIPELINE_CONFIG recursion{1};
            auto global=rootSig.Get();
            D3D12_STATE_SUBOBJECT objects[]={
                {D3D12_STATE_SUBOBJECT_TYPE_DXIL_LIBRARY,&lib},
                {D3D12_STATE_SUBOBJECT_TYPE_GLOBAL_ROOT_SIGNATURE,&global},
                {D3D12_STATE_SUBOBJECT_TYPE_RAYTRACING_SHADER_CONFIG,&config},
                {D3D12_STATE_SUBOBJECT_TYPE_RAYTRACING_PIPELINE_CONFIG,&recursion}};
            D3D12_STATE_OBJECT_DESC desc{D3D12_STATE_OBJECT_TYPE_RAYTRACING_PIPELINE,4,objects};
            check(d.device->CreateStateObject(&desc,IID_PPV_ARGS(&state)),"Create raygen pipeline");
            ComPtr<ID3D12StateObjectProperties> props;
            check(state.As(&props),"State properties");
            auto id=props->GetShaderIdentifier(L"RayGen");
            if(!id) throw std::runtime_error("RayGen export missing");
            table=d.upload(id,D3D12_SHADER_IDENTIFIER_SIZE_IN_BYTES);
            rays.RayGenerationShaderRecord={table->GetGPUVirtualAddress(),D3D12_SHADER_IDENTIFIER_SIZE_IN_BYTES};
            rays.Width=scene.width; rays.Height=scene.height; rays.Depth=1;
        }
        if(!wavefrontPrimary && !raygen) {
            // Only seed the primary inline pipeline. Later descriptors copy
            // ps, so the cached pointer must stay on a separate descriptor.
            if(cacheOptions.active()) {
                cacheEntry.word(d.adapterId);
                cacheEntry.word(d.driverVersion);
                cacheEntry.add(signature->GetBufferPointer(),signature->GetBufferSize());
                cacheEntry.add(shader.data(),shader.size());
            }
            auto blob=cacheEntry.read(cacheOptions,"dxr");
            if(!blob.empty()) {
                auto seeded=ps;
                seeded.CachedPSO={blob.data(),blob.size()};
                if(FAILED(d.device->CreateComputePipelineState(&seeded,IID_PPV_ARGS(&pipeline)))) {
                    pipeline.Reset();
                    cacheEntry.status="rejected";
                }
            }
            if(!pipeline) {
                check(d.device->CreateComputePipelineState(&ps,IID_PPV_ARGS(&pipeline)),"CreateComputePipelineState");
                if(!cacheEntry.path.empty()) {
                    ComPtr<ID3DBlob> compiled;
                    if(SUCCEEDED(pipeline->GetCachedBlob(&compiled)) && compiled)
                        cacheEntry.write(compiled->GetBufferPointer(),compiled->GetBufferSize());
                }
            }
        }
        ComPtr<ID3D12PipelineState> pathStages[4];
        if(pathWave) for(unsigned j=0;j<(byDepth?4u:(splitMaterial || localStudy.mask)?3u:2u);++j) {
            std::string key=std::to_string(j+1);
            if(j==2 && localStudy.mask) key="r7";
            if(j==1 && preFiber) key="h2";
            if(j!=1 && (treeLinks || byDepth))
                key=std::string(treeLinks?"t":"b")+std::to_string(j==0 ? unsigned(byDepth) : j);
            if(j!=1 && byDepth && (depthMode=="clone" ||
               (depthMode=="first" && j!=0) || (depthMode=="last" && j!=3) ||
               (depthMode=="middle" && j!=2))) key=treeLinks ? "t0" : "1";
            if(j==1 && localStudy.route>=6 && localStudy.route<=8) key="l6";
            if(j==0 && !primaryOnly && localStudy.route && localStudy.route!=6) key="r"+std::to_string(localStudy.route);
            if(j==1 && localStudy.rows!=8) key="s"+std::to_string(localStudy.rows);
            if(localStudy.route>=19) {
                if(j==1) key="a"+std::to_string(localStudy.route);
                else if(localStudy.route==21 || localStudy.route==22 || localStudy.route==24 || localStudy.route==27 || localStudy.route==28 || localStudy.route==30 || localStudy.route==34 || localStudy.route==35 || localStudy.route>=36) key="1";
            }
            if(localStudy.route>=51 && j==0) key="r"+std::to_string(localStudy.route);
            auto code=loadComputeBinary(pathPrefix+(j==0 ? lanePrefix : "")+key+(splitMaterial?".split":""));
            D3D12_COMPUTE_PIPELINE_STATE_DESC desc{};
            desc.pRootSignature=rootSig.Get();
            desc.CS={code.data(),code.size()};
            const auto stageStart=rt::pso::Clock::now();
            check(d.device->CreateComputePipelineState(&desc,IID_PPV_ARGS(&pathStages[j])),"Wavefront stage PSO");
            const double stageMs=rt::pso::elapsed(stageStart);
            if(std::getenv("RT_STUDIO_STAGES")) std::cerr<<"studio_pso_ms="<<j<<","<<stageMs<<"\n";
        }
        if(spatialRis) {
            auto mergeShader=!risNeighbors.empty() ? loadComputeBinary(std::string(RT_DXR_SHADER_PATH ".spatial.")+risNeighbors) : readShader(false,false,false,false,0,0,1,false,true,false,true,true,true,temporalRis);
            D3D12_COMPUTE_PIPELINE_STATE_DESC merge=ps;
            merge.CS={mergeShader.data(),mergeShader.size()};
            check(d.device->CreateComputePipelineState(&merge,IID_PPV_ARGS(&spatialPipeline)),"Spatial RIS merge PSO");
        }
        ComPtr<ID3D12PipelineState> sumPipeline;
        if(gpuSum) {
            D3D12_FEATURE_DATA_D3D12_OPTIONS features{};
            check(d.device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS,&features,sizeof(features)),"FP64 support");
            if(!features.DoublePrecisionFloatShaderOps)
                throw std::runtime_error("--gpu-sum requires shader FP64 support");
            const auto code=loadComputeBinary(RT_DXR_SHADER_PATH ".sum");
            auto desc=ps;
            desc.CS={code.data(),code.size()};
            check(d.device->CreateComputePipelineState(&desc,IID_PPV_ARGS(&sumPipeline)),"Batch sum PSO");
        }
        ComPtr<ID3D12PipelineState> tilePipeline;
        if(gpuTiles) {
            const auto code=loadComputeBinary(RT_DXR_SHADER_PATH ".tiles");
            auto desc=ps;
            desc.CS={code.data(),code.size()};
            check(d.device->CreateComputePipelineState(&desc,IID_PPV_ARGS(&tilePipeline)),"Indirect tile PSO");
        }
        ComPtr<ID3D12PipelineState> referencePSO;
        if(formula || probeBase || stereoPair) {
            auto ref=stereoPair ? loadComputeBinary(RT_DXR_SHADER_PATH ".roomstill") : readShader(false,false,false,false,0,probeBase);
            ps.CS={ref.data(),ref.size()};
            check(d.device->CreateComputePipelineState(&ps,IID_PPV_ARGS(&referencePSO)),"Reference PSO");
        }
        double psoMs=std::chrono::duration<double,std::milli>(Timer::now()-psoStart).count();
        uint64_t bytes=uint64_t(scene.width)*scene.height*16;
        const uint64_t wavefrontRayBytes=uint64_t(scene.width)*scene.height*32;
        const uint64_t wavefrontQueueRecordBytes=wavefrontTransport ? 44 : wavefrontBounce ? 28 : wavefrontCompact ? 20 : 0;
        const uint64_t wavefrontQueueBytes=wavefrontQueueRecordBytes ? uint64_t(scene.width)*scene.height*wavefrontQueueRecordBytes*(wavefrontTransportTwoBounce?2:1) : 0;
        const unsigned frames=temporal ? 6 : 1;
        const unsigned capacity=lightMix ? 0 : (policy=="adaptive" || policy=="partial") ? 3 : policy=="full" ? 4 : 0;
        const bool capture=mode==18;
        if(capture && (!edgeHistory || pairedResident || measures>256 || bytes/16>(1u<<24)))
            throw std::runtime_error("capture needs edge mode, <=256 unpaired draws and <=2^24 pixels");
        const unsigned transportCount=transport::layerCount(lights.size());
        if(transportCount && (lightMix || guideAov || spectral || temporal || gpuSum || gpuTiles || probe ||
            sampleLanes!=1 || regionEnabled || wavefrontPrimary || risCandidates || raygen || fast ||
            emitterCV || batchPasses!=1 || submitPasses!=1 || mixPixels>UINT32_MAX/(transportCount+1)))
            throw std::runtime_error("transport layers require standard full-frame RGB inline DXR");
        const uint64_t extraAovBytes=transportCount ? bytes*transportCount : lightMix ? bytes*(scene.lights.size()+1) : guideAov ? bytes*3 : spectrum.count ? bytes*spectrum.count : spectralPair ? bytes : probe==7 ? uint64_t(scene.width)*scene.height*80 : 0;
        const uint64_t imageBytes=bytes*(frames+2*unsigned(capture))+extraAovBytes;
        bytes*=frames+capacity+2*unsigned(capture);
        const uint64_t tileBytes=gpuTiles ? ((uint64_t(scene.width)+15)/16)*((uint64_t(scene.height)+15)/16)*16 : 0;
        if(gpuTiles && (bytes+tileBytes)/16>UINT32_MAX)
            throw std::runtime_error("--gpu-tiles exceeds shader indexing range");
        // RGB mean, RGB M2, two signal moments, normal/depth and resolved RGB.
        if(previousCamera && (!bandShadow || !gpuMean || scene.aperture!=0 ||
                !(length(cross(oldTarget-oldEye,scene.up))>1e-8) || !std::isfinite(length(oldTarget-oldEye))))
            throw std::runtime_error("--previous-camera requires --band-shadow, pinhole GPU mean and a valid pose");
        if((giLoad || giSave) && (cacheFlags!=0x3000u || !gpuMean || scene.aperture!=0 || (giLoad && previousCamera)))
            throw std::runtime_error("GI files require compact GI and pinhole GPU mean. Do not combine load with prior poses");
        if(footprintGI && (cacheFlags!=0x3000u || giViews.empty() || giLoad))
            throw std::runtime_error("--footprint-gi requires --compact-gi with --previous-camera");
        if(giLoad) previousCamera=true;
        if(giViews.size()>1 && cacheFlags!=0x3000u) throw std::runtime_error("Multiple prior poses require --compact-gi");
        for(const auto& view:giViews)
            if(!(length(cross(view.second-view.first,scene.up))>1e-8) || !std::isfinite(length(view.second-view.first)))
                throw std::runtime_error("Invalid GI camera");
        if((cacheFlags&0x2000u) && (screenReuse || !gpuMean || scene.aperture!=0))
            throw std::runtime_error("--world-gi needs pinhole GPU mean without screen reuse");
        if(screenReuse && (previousCamera || !gpuMean || scene.aperture!=0 || !splitDenoise))
            throw std::runtime_error("--screen-reuse needs a fixed pinhole view and GPU mean");
        const unsigned planes=cacheFlags==0x3000u ? ((previousCamera || giSave) ? 15 : 9) : cacheFlags==0x2000u ? (previousCamera ? 13 : 10) : (cacheFlags&0x10000u) ? 9 : (previousCamera || screenReuse) ? 8 : splitDenoise ? 7 : resample ? 5 : adaptiveError ? 2 : 1;
        if(adaptiveError && mixPixels>UINT32_MAX/planes) throw std::runtime_error("moment plane exceeds shader indexing");
        uint64_t hierarchyBytes=(cacheFlags&0x4000u) ? 16ull*((scene.width+3ull)/4)*((scene.height+3ull)/4) : 0;
        if(hierarchyBytes && mixPixels*planes+hierarchyBytes/16>UINT32_MAX)
            throw std::runtime_error("Hi-Z index overflow");
        if(liveHistory && mixPixels>(UINT32_MAX-8u)/5u)
            throw std::runtime_error("history exceeds shader indexing");
        const uint64_t historyBytes=liveHistory ? 4*imageBytes+128 : 0;
        if(stereo && (!measures || scene.aperture!=0 || !spheres.empty() || imageBytes!=bytes))
            throw std::runtime_error("stereo requires resident pinhole triangle rooms");
        const bool lodHD=lodSession && scene.width==1920 && scene.height==1080;
        const uint64_t lodScratch=lodHD ? ray_lod::Request::scratchBytes : 0;
        StudioGraph shadowGraph;
        if(pathWave && (pathFlags&512u) && std::getenv("RT_STUDIO_GRAPH")) {
            if(!globalPath && uint64_t(scene.width)*scene.height<=65535ull*4096 &&
               std::string(wave_studio::suffix(pathFlags))==".wave")
                shadowGraph.init(d,rootSig.Get(),pathPrefix+"graph");
            std::cerr<<"studio_graph="<<shadowGraph.ready<<"\n";
        }
        unsigned liveSample=0;
        wave_studio::Sequence studioSequence(pathFlags);
        localStudy.hairProfile(qualityStudio,4,studioSequence.planes,true);
        if(laneMode==4) {
            if(studioSequence.planes!=1 || (studioSequence.tag&65536u) || uint64_t(spp)*depth>255)
                throw std::runtime_error("Lane counts require exclusive diagnostic storage");
            ++studioSequence.planes;
        }
        wave_studio::Slice slice(standardStudio && !(pathFlags&2u) && batchPasses==1);
        ComPtr<ID3D12GraphicsCommandList7> enhanced;
        if(pathWave && (pathFlags&512u)) {
            if(std::getenv("RT_STUDIO_WAVE")) {
                D3D12_FEATURE_DATA_D3D12_OPTIONS1 caps{};
                if(SUCCEEDED(d.device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS1,&caps,sizeof(caps))) && caps.WaveOps)
                    studioSequence.tag|=16384u;
                std::cerr<<"studio_wave="<<bool(studioSequence.tag&16384u)<<"\n";
            }
            if(!globalPath && std::getenv("RT_STUDIO_SYNC")) {
                D3D12_FEATURE_DATA_D3D12_OPTIONS12 caps{};
                if(SUCCEEDED(d.device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS12,&caps,sizeof(caps))) && caps.EnhancedBarriersSupported)
                    d.list.As(&enhanced);
                std::cerr<<"studio_enhanced="<<bool(enhanced)<<"\n";
            }
        }
        const uint64_t studioLayerBytes=studioSequence.layerBytes(pathFlags,uint64_t(scene.width)*scene.height,
            std::getenv("RT_STUDIO_LIGHT_LAYERS") ? unsigned(wave_studio::read(argv[1])[0]) : 0u,interactive);
        // AS construction is on the same queue but a separate submission.
        // Retire only its temporary UAVs before allocating the film and queues.
        if(!stagedSlots.empty() && build.done) {
            check(build.done->SetEventOnCompletion(1,nullptr),"scene upload retirement");
            for(auto k:stagedSlots) d.resources[k].Reset();
            std::cerr<<"stage_release="<<stagedSlots.size()<<"\n";
        }
        if(d.retireBuildScratch && !d.buildScratchSlots.empty()) {
            if(build.done->GetCompletedValue()<1)
                check(build.done->SetEventOnCompletion(1,nullptr),"Wait for AS scratch");
            check(d.device->GetDeviceRemovedReason(),"AS scratch retirement");
            uint64_t retired=0;
            for(size_t slot:d.buildScratchSlots) {
                retired+=d.resources[slot]->GetDesc().Width;
                d.resources[slot].Reset();
            }
            d.retireBuildScratch=false;
            if(std::getenv("RT_STUDIO_TIMING")) std::cerr<<"studio_retired_scratch="<<retired<<"\n";
        }
        auto output=d.buffer(studioSequence.sparseBytes(bytes/16)+studioLayerBytes+(studioSequence.planes+unsigned(clasAtrous!=0))*uint64_t(bytes)+((pathFlags&512u) ? wave_studio::bytes : 0)+lodScratch+(stereoCache?4*bytes:0)+historyBytes+(pathWave?pathPlanes:1)*bytes+extraAovBytes+tileBytes+(planes-1)*imageBytes+hierarchyBytes+((previousCamera || giSave)?(cacheFlags==0x3000u?128:64):0),D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                             D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        ComPtr<ID3D12Resource> studioUpload;
        if(pathFlags&512u) {
            auto data=wave_studio::read(argv[1]);
            wave_studio::profileTree(data);
            if(std::getenv("RT_STUDIO_TIMING")) std::cerr<<"studio_sources="<<unsigned(data[0])<<" aperture="<<data[1]<<" focus="<<data[2]<<"\n";
            if(pathFlags&2048u) pathFlags|=wave_studio::fiberTable(scene,data);
            wave_studio::meshProposal(scene,data);
            if(studioService) originalLights=data;
            studioUpload=d.upload(data.data(),data.size()*sizeof(float));
            D3D12_RESOURCE_BARRIER b{};
            b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            b.Transition={output.Get(),0,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_DEST};
            d.list->ResourceBarrier(1,&b);
            d.list->CopyBufferRegion(output.Get(),pathPlanes*bytes,studioUpload.Get(),0,data.size()*sizeof(float));
            std::swap(b.Transition.StateBefore,b.Transition.StateAfter);
            d.list->ResourceBarrier(1,&b);
        }
        ComPtr<ID3D12Resource> giUpload,giRead;
        gi_file::Header giIdentity{};
        const auto giBytes=gi_file::bytes(mixPixels);
        if(giLoad || giSave) giIdentity=gi_file::identity(argv[1],1,scene.width,scene.height,quads.size(),spp);
        if(giLoad) {
            giUpload=d.upload(gi_file::read(giLoad,giIdentity));
            D3D12_RESOURCE_BARRIER b{};
            b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            b.Transition={output.Get(),0,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_DEST};
            d.list->ResourceBarrier(1,&b);
            d.list->CopyBufferRegion(output.Get(),112*mixPixels,giUpload.Get(),0,giBytes);
            std::swap(b.Transition.StateBefore,b.Transition.StateAfter);
            d.list->ResourceBarrier(1,&b);
        }
        if(giSave) giRead=d.buffer(giBytes,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        ComPtr<ID3D12Resource> alternate;
        if(framePipeline) alternate=d.buffer(imageBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COMMON,
                                             D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        ComPtr<ID3D12Resource> wavefrontRays;
        if(wavefrontPrimary) wavefrontRays=d.buffer(wavefrontRayBytes,D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        ComPtr<ID3D12Resource> wavefrontQueue;
        if(wavefrontCompact || wavefrontBounce || wavefrontTransport) wavefrontQueue=d.buffer(wavefrontQueueBytes,D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        ComPtr<ID3D12Resource> wavefrontDispatchArgs;
        if(wavefrontIndirect) wavefrontDispatchArgs=d.buffer(sizeof(D3D12_DISPATCH_ARGUMENTS),D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        ComPtr<ID3D12Resource> spatialRecords;
        const uint64_t spatialBytes=spatialRis ? uint64_t(scene.width)*scene.height*96 : 0;
        if(spatialRis) spatialRecords=d.buffer(spatialBytes,D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        ComPtr<ID3D12Resource> risHistory;
        const bool invalidateTemporalHistory=temporalRis &&
            ((changePreviousLight && previousLightScale==0) || previousLightGeometryChanged);
        if(temporalRis && !invalidateTemporalHistory) risHistory=d.buffer(spatialBytes,D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        const uint64_t readBytes=gpuSum ? uint64_t(scene.width)*scene.height*24 : imageBytes;
        ComPtr<ID3D12Resource> sumBuffer;
        if(gpuSum) sumBuffer=d.buffer(readBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                                     D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        ComPtr<ID3D12Resource> cudaFilm;
        struct FilmHandle {
            HANDLE value=nullptr;
            ~FilmHandle(){ if(value) CloseHandle(value); }
        } cudaHandle,cudaReady,meanHandle;
        ComPtr<ID3D12Resource> sharedMean;
        UINT nativeSlot=0;
        ComPtr<ID3D12Fence> filmFence;
        UINT64 filmSerial=0;
        ComPtr<ID3D12CommandAllocator> spareFilmAllocator;
        uint64_t cudaBytes=0;
        if(interactive && !liveHistory && presentFrames<0 && std::getenv("RT_STUDIO_CUDA_FILM")) {
            if(std::getenv("RT_STUDIO_CUDA_RING")) {
                check(d.device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&spareFilmAllocator)),"film allocator");
                check(d.device->CreateFence(0,D3D12_FENCE_FLAG_SHARED,IID_PPV_ARGS(&filmFence)),"film fence");
                check(d.device->CreateSharedHandle(filmFence.Get(),nullptr,GENERIC_ALL,nullptr,&cudaReady.value),"export film fence");
            }
            const bool computeFilm=std::getenv("RT_STUDIO_COMPUTE")!=nullptr;
            cudaFilm=d.buffer(imageBytes*(filmFence || computeFilm ? 2 : 1),D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COMMON,
                              computeFilm ? D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS : D3D12_RESOURCE_FLAG_NONE,D3D12_HEAP_FLAG_SHARED);
            if(computeFilm) {
                sharedMean=d.buffer(imageBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COMMON,
                                    D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,D3D12_HEAP_FLAG_SHARED);
                check(d.device->CreateSharedHandle(sharedMean.Get(),nullptr,GENERIC_ALL,nullptr,&meanHandle.value),
                      "export progressive mean");
            }
            auto desc=cudaFilm->GetDesc();
            cudaBytes=d.device->GetResourceAllocationInfo(0,1,&desc).SizeInBytes;
            check(d.device->CreateSharedHandle(cudaFilm.Get(),nullptr,GENERIC_ALL,nullptr,&cudaHandle.value),
                  "export CUDA film");
        }
        auto readback=d.buffer(studioLayerBytes+readBytes+(nrdInput ? imageBytes : 0),D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        ComPtr<ID3D12Resource> spare;
        if(asyncReadback) spare=d.buffer(readBytes,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        ComPtr<ID3D12CommandQueue> transfer;
        ComPtr<ID3D12CommandAllocator> copyAllocator;
        ComPtr<ID3D12GraphicsCommandList> copies[2];
        std::future<void> recording;
        if(copyQueue) recording=std::async(std::launch::async,[&] {
            D3D12_COMMAND_QUEUE_DESC desc{};
            desc.Type=D3D12_COMMAND_LIST_TYPE_COPY;
            check(d.device->CreateCommandQueue(&desc,IID_PPV_ARGS(&transfer)),"Copy queue");
            check(d.device->CreateCommandAllocator(desc.Type,IID_PPV_ARGS(&copyAllocator)),"Copy allocator");
            for(int i=0;i<(asyncReadback?2:1);++i) {
                check(d.device->CreateCommandList(0,desc.Type,copyAllocator.Get(),nullptr,IID_PPV_ARGS(&copies[i])),"Copy list");
                auto* src=i && framePipeline ? alternate.Get() : output.Get();
                copies[i]->CopyBufferRegion(i?spare.Get():readback.Get(),0,src,0,imageBytes);
                check(copies[i]->Close(),"Close copy");
            }
        });
        // Seven statistics words, then live count, Dispatch(x,y,z), and pixel IDs.
        if(varianceGuard && mixPixels>65535ull*8192)
            throw std::runtime_error("active queue exceeds indirect dispatch limits");
        const UINT headerBytes=globalPath ? 32+16*3*spp*depth+(study ? 20480 : 0) : varianceGuard ? 44 : 28;
        ComPtr<ID3D12Resource> activeArgs;
        ComPtr<ID3D12CommandSignature> activeSignature;
        if(compactActive || globalPath || lodHD) {
            activeArgs=d.buffer(16,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COPY_DEST);
            D3D12_INDIRECT_ARGUMENT_DESC arg{};
            arg.Type=D3D12_INDIRECT_ARGUMENT_TYPE_DISPATCH;
            D3D12_COMMAND_SIGNATURE_DESC sig{};
            sig.ByteStride=12; sig.NumArgumentDescs=1; sig.pArgumentDescs=&arg;
            check(d.device->CreateCommandSignature(&sig,nullptr,IID_PPV_ARGS(&activeSignature)),"Active dispatch signature");
        }
        const uint64_t mapBytes=(cacheFlags&0x8000u) ? 4*std::min<uint64_t>(mixPixels,65536) : 0;
        // Native local studio queues leave the global queue headers unused.
        const uint64_t studioIndex=(localStudy.route==49 || localStudy.route==50 || localStudy.sharedHair() || (pathFlags&1572864u) || (studioSequence.tag&1117184u)==1114112u) ? 32ull+8ull*scene.width*scene.height : 0;
        const uint64_t shadowHistoryBytes=shadowHistoryEnabled(study) ? 8ull*scene.width*scene.height : 0;
        auto counter=d.buffer(shadowHistoryBytes+studioIndex+headerBytes+mapBytes+(varianceGuard ? 4*mixPixels : 0),D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto counterRead=d.buffer((globalPath && studioService ? headerBytes : 28)*submitPasses+(lodHD ? ray_lod::Request::resultBytes : 0),D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        std::vector<uint32_t> zero(headerBytes/4);
        if(globalPath) {
            for(size_t j=8;j<8+12*spp*depth;j+=4) zero[j+2]=zero[j+3]=1;
        } else if(varianceGuard) { zero[8]=128; zero[10]=1; }
        if(study && std::getenv("RT_SHADOW8")) {
            if(spp*depth>128) throw std::runtime_error("shadow8 cursor overlap");
            auto words=shadowEight(scene,false,&candidates);
            std::copy(words.begin(),words.end(),zero.begin()+8+12*spp*depth+256);
        }
        auto counterInit=d.upload(zero.data(),headerBytes);
        d.list->CopyBufferRegion(counter.Get(),0,counterInit.Get(),0,headerBytes);
        D3D12_RESOURCE_BARRIER counterBarrier{}; counterBarrier.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        counterBarrier.Transition.pResource=counter.Get(); counterBarrier.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        counterBarrier.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_DEST;
        counterBarrier.Transition.StateAfter=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
        d.list->ResourceBarrier(1,&counterBarrier);
        D3D12_QUERY_HEAP_DESC qh{}; qh.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP; qh.Count=3;
        ComPtr<ID3D12QueryHeap> query;
        check(d.device->CreateQueryHeap(&qh,IID_PPV_ARGS(&query)),"CreateQueryHeap");
        auto ticks=d.buffer(24*submitPasses,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        const unsigned strideTiming=pathWave && std::getenv("RT_STUDIO_STAGES") ? (localStudy.route==53?5u:3u)*depth : 1u;
        ComPtr<ID3D12QueryHeap> sampleQuery;
        ComPtr<ID3D12Resource> sampleTicks;
        // In profiler mode reuse the single-frame query layout on the last resident frame.
        const bool timingFrames=studioSequence.count>1 && !(strideTiming>1 && std::getenv("RT_WFL_LAST"));
        const unsigned studioQueries=timingFrames ? studioSequence.count : UINT(spp)*strideTiming;
        if(pathWave && (studioSequence.count>1 || std::getenv("RT_STUDIO_TIMING")) && spp<=4096 && (!measures || studioService) && batchPasses==1) {
            auto desc=qh;
            desc.Count=studioQueries+1;
            check(d.device->CreateQueryHeap(&desc,IID_PPV_ARGS(&sampleQuery)),"Studio timing heap");
            sampleTicks=d.buffer(8ull*desc.Count,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        }
        const UINT wfStageCount=wavefrontTransportTwoBounce ? 4u : (wavefrontCompact || wavefrontBounce || wavefrontTransport) ? 3u : wavefrontPrimary ? 2u : 0u;
        ComPtr<ID3D12QueryHeap> wfQuery;
        ComPtr<ID3D12Resource> wfTicks;
        if(wfStageCount) {
            D3D12_QUERY_HEAP_DESC wq{}; wq.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP; wq.Count=wfStageCount*2;
            check(d.device->CreateQueryHeap(&wq,IID_PPV_ARGS(&wfQuery)),"Wavefront timestamp heap");
            wfTicks=d.buffer(UINT64(wfStageCount)*16,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        }
        ComPtr<ID3D12QueryHeap> spatialQuery;
        ComPtr<ID3D12Resource> spatialTicks;
        if(spatialRis) {
            D3D12_QUERY_HEAP_DESC sq{}; sq.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP; sq.Count=2;
            check(d.device->CreateQueryHeap(&sq,IID_PPV_ARGS(&spatialQuery)),"Spatial timestamp heap");
            spatialTicks=d.buffer(16,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        }
        auto dispatchSpatial=[&]() {
            d.uavBarrier();
            d.list->SetPipelineState(spatialPipeline.Get());
            d.list->EndQuery(spatialQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
            const unsigned sx=risNeighbors.empty()?8:16, sy=risNeighbors=="match"?16:8;
            d.list->Dispatch((scene.width+sx-1)/sx,(scene.height+sy-1)/sy,1);
            d.list->EndQuery(spatialQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
            d.list->ResolveQueryData(spatialQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,2,spatialTicks.Get(),0);
        };
        Params params{}; Vec f=unit(scene.target-scene.eye), r=unit(cross(f,scene.up)), u=cross(r,f);
        if(checkerMode) params.intensity[1]=checkerMode==2 ? 1.f : 0.f;
        else if(imageAlbedo) params.intensity[1]=-1.f;
        params.temporal[3]=spectrum.count ? spectrum.packedDepths() : risCandidates;
        if(temporalRis) {
            params.intensity[0]=risCameraShift;
            params.intensity[1]=invalidateTemporalHistory ? -1.f : 0.f;
            if(movingSphere!=UINT_MAX) params.intensity[2]=float(movingSphere+1);
            if(reprojectMovingSphere) params.intensity[3]=previousSphereShift;
        }
        params.eye[3]=sphereProjection?1.f:0.f;
        params.forward[3]=float(scene.aperture);
        params.right[3]=float(scene.focusDistance>0 ? scene.focusDistance : length(scene.target-scene.eye));
        // Exact 24-bit integer in the existing root constants (6 + 9 + 9 bits).
        int pupilShift=int(std::round(scene.pupilShift*511));
        int spherical=int(std::round(scene.spherical*255));
        params.up[3]=float(scene.apertureBlades+64*pupilShift+32768*(spherical+255));
        if(pupilInterval) params.up[3]=-1.f-params.up[3];
        if(stereoCache) params.right[3]=0.f; // setup dispatch bypasses the cache
        // The setup dispatch must also lie inside a one-sided beam interval.
        store3(params.eye,beam ? scene.eye+r*offsets.front() : scene.eye); store3(params.forward,f); store3(params.right,r); store3(params.up,u);
        // Compact GI requires pinhole. Fractional tag is outside the packed integer pupil codes.
        if(footprintGI) params.up[3]=earlyGI ? -0.5f : -0.25f;
        params.dimensions[0]=scene.width; params.dimensions[1]=scene.height;
        params.dimensions[2]=spp;
        if(depth>0xffffff) throw std::invalid_argument("depth exceeds packed range");
        params.dimensions[3]=depth | (transport::selection()<<24);
        params.lens[0]=float(std::tan(scene.fov*pi/360)); params.lens[1]=float(scene.width)/scene.height; params.lens[2]=float(bound);
        params.intensity[2]=centerMode ? 1.f : 0.f;
        params.intensity[3]=centerMode==2 ? 1.f : 0.f;
        params.control[0]=seed;
        params.control[1]=((rayLod|detailLod) ? 1025u+(rayLod|detailLod) : uint32_t(std::min(rr,1025)))|cacheFlags|(screenReuse?0x00020000u:0u)|(previousCamera?0x00080000u:0u)|(bandShadow?0x00100000u:0u)|(sharedShadow?0x00200000u:0u)|(shadowCV?0x00400000u:0u)|(pairedRR?0x00800000u:0u)|(gpuTiles?0x01000000u:0u)|(tileBudget?0x02000000u:0u)|(albedoBudget?0x04000000u:0u)|((halfIndirect || quarterIndirect || albedoBudget || tileBudget || gpuTiles)?0x80000000u:0u)|
            (costShadow?0x40000000u:0u)|(coherentPairs?0x20000000u:0u)|
            (quarterIndirect?0x10000000u:0u)|(shadowTiles?0x08000000u:0u);
        params.control[2]=cameraFlags|(eager?1:0)|(collect?2:0)|(wave?4:0); params.control[3]=uint32_t(lights.size());
        if(raygen) d.list->SetPipelineState1(state.Get());
        else d.list->SetPipelineState(pipeline.Get());
        if(budget>0) { params.control[2]|=64; params.lens[2]=budget; }
        // Negative signed threshold selects the stateless shadow strata.
        params.lens[3]=costShadow ? costShadowTau : (strataShadow ? -roulette : roulette);
        if(ser || materialSer) params.control[2]|=16;
        if(materialWave) params.control[2]|=32;
        if(roomProfile && (params.control[1] || params.control[2] || params.lens[2]!=0 ||
                           params.lens[3]!=0 || params.dimensions[2]!=1 || params.dimensions[3]!=3))
            throw std::runtime_error("roomprofile requires default sampling and shadow controls");
        ID3D12Resource* inputs[]={tlas.Get(),matBuf.Get(),quadBuf.Get(),sphereBuf.Get(),lightBuf.Get()};
        // Reset clears all root bindings, including the spectral SRV at t5.
        auto bindTraceResources=[&]() {
            d.list->SetComputeRootSignature(rootSig.Get());
            if(checker) checker->bind(d);
            else if(alphaTexture) alphaTexture->bind(d);
            for(UINT i=0;i<5;++i) d.list->SetComputeRootShaderResourceView(i,inputs[i]->GetGPUVirtualAddress());
            if(binBuf) d.list->SetComputeRootShaderResourceView(8,binBuf->GetGPUVirtualAddress());
            if(med.enabled) d.list->SetComputeRootShaderResourceView(8,gridBuf->GetGPUVirtualAddress());
            d.list->SetComputeRootShaderResourceView(12,photometryBuf->GetGPUVirtualAddress());
            if(spectral) d.list->SetComputeRootShaderResourceView(8,spectralBuf->GetGPUVirtualAddress());
            if(scene.hasLinks()) d.list->SetComputeRootShaderResourceView(8,linkBuf->GetGPUVirtualAddress());
            d.list->SetComputeRootUnorderedAccessView(5,output->GetGPUVirtualAddress());
            d.list->SetComputeRootUnorderedAccessView(6,counter->GetGPUVirtualAddress());
            if(wavefrontPrimary) d.list->SetComputeRootUnorderedAccessView(9,wavefrontRays->GetGPUVirtualAddress());
            if(wavefrontCompact || wavefrontBounce || wavefrontTransport) d.list->SetComputeRootUnorderedAccessView(10,wavefrontQueue->GetGPUVirtualAddress());
            if(spatialRis) d.list->SetComputeRootUnorderedAccessView(9,spatialRecords->GetGPUVirtualAddress());
            if(temporalRis) d.list->SetComputeRootUnorderedAccessView(10,
                (risHistory ? risHistory : spatialRecords)->GetGPUVirtualAddress());
        };
        bindTraceResources();
        std::ifstream levels;
        if(temporal) levels.open(sequence);
        std::ostringstream ranks,priors;
        unsigned rank=policy=="full" ? 4 : capacity ? 1 : 0, prior=0;
        for(unsigned j=0;j<4;++j) params.group[j]=(lightMix || policy=="full") ? j : 0;
        if(environmentNee) { params.group[0]=environmentWidth; params.group[1]=environmentHeight; params.group[2]=environmentCdfOffset; params.group[3]=environmentCount; }
        std::vector<Params> commands;
        if(emitterCV) params.group[2]=cvStart | (pixelBudget.empty()?0u:0x80000000u);
        if(segmentStart) { params.group[3]=segmentStart; params.group[1]=auditClear; }
        if(regionEnabled) {
            params.group[0]=uint32_t(regionX); params.group[1]=uint32_t(regionY);
            params.group[2]=uint32_t(regionX+regionWidth); params.group[3]=uint32_t(regionY+regionHeight);
            params.temporal[3]=UINT32_MAX;
        }
        if(roomStill && (params.temporal[0] || params.temporal[1] || params.temporal[2] ||
                         params.temporal[3] || params.group[0] || params.group[1] || params.group[2] || params.group[3]))
            throw std::runtime_error("roomstill requires default temporal and group controls");
        if(roomStill && (params.intensity[1]!=-1.f || params.intensity[2] || params.intensity[3] || temporal))
            throw std::runtime_error("roomstill requires a static textured room");
        for(unsigned frame=0;frame<frames;++frame) {
            if(temporal) {
                for(float& a:params.intensity)
                    if(!(levels>>a) || !std::isfinite(a) || a<=0)
                        throw std::runtime_error("Expected six rows of four positive intensities");
                // Refine only on observed differences. Never reconstruct lost components.
                if(policy=="adaptive" || policy=="partial") {
                    unsigned next[4]={}, count=0;
                    for(unsigned j=0;j<4;++j) {
                        unsigned k=0;
                        while(k<j && (params.group[k]!=params.group[j] ||
                                      params.intensity[k]!=params.intensity[j])) ++k;
                        next[j]=k<j ? next[k] : count++;
                    }
                    if(policy=="partial") {
                        params.control[2]|=32;
                        params.temporal[3]=0xffff;
                        if(frame && count<=capacity) {
                            for(unsigned j=0;j<4;++j) {
                                bool split=false;
                                for(unsigned k=0;k<4;++k)
                                    if(params.group[j]==params.group[k] && next[j]!=next[k]) split=true;
                                if(!split) {
                                    unsigned shift=4*next[j];
                                    params.temporal[3]=(params.temporal[3]&~(15u<<shift))|(params.group[j]<<shift);
                                }
                            }
                        }
                    }
                    if(count!=rank) prior=0;
                    // Once all four histories diverge, fall back to fresh frames.
                    rank=count<=capacity ? count : 0;
                    for(unsigned j=0;j<4;++j) params.group[j]=next[j];
                }
                params.control[0]=seed*16+frame;
                params.control[2]|=8;
                params.lens[3]=tau;
                params.temporal[0]=frame;
                params.temporal[1]=rank;
                params.temporal[2]=prior;
                params.dimensions[2]=prior ? 2 : 4;
            }
            ranks<<(frame?",":"")<<rank;
            priors<<(frame?",":"")<<prior;
            if(gpuMean) {
                params.temporal[2]=splitDenoise ? (compactActive ? 0xacd80000u : 0xacd70000u) :
                    resample ? (compactActive ? 0xacc80000u : 0xacc70000u) :
                    compactActive ? 0xacc20000u : varianceGuard ? 0xacc10000u : 0xacc00000u;
                std::memcpy(&params.temporal[1],&adaptiveError,sizeof(adaptiveError));
            }
            commands.push_back(params);
            if(rank) prior+=params.dimensions[2];
        }
        if(edgeHistory && (mode<3 || mode==4))
            throw std::runtime_error("Edge experiment requires mirror mode 3 or 5-18");
        if(mode>=5 && (spp!=4 || channels!=3))
            throw std::runtime_error("Blend benchmark requires 4 current spp and RGB history");
        if(mode) {
            params.control[2]|=1024;
            params.group[0]=mode; params.group[1]=channels; params.group[3]=edgeHistory;
            std::copy(motion,motion+3,params.intensity);
        }
        // Time a batch for tiny test scenes. Frame zero always overwrites history.
        unsigned repeats=temporal && scene.width==64 && scene.height==64 && depth==8 ? 32 : 1;
        bool wavefrontDispatchArgsInIndirectState=false;
        auto dispatchRender=[&](const Params& cmd, bool recordWf=false) {
            if(temporalRis && !invalidateTemporalHistory) {
                Params previous=cmd;
                for(unsigned i=0;i<3;++i) previous.eye[i]+=cmd.right[i]*risCameraShift;
                previous.control[0]^=0x9e3779b9u;
                previous.temporal[1]=1;
                if(previousMatBuf) d.list->SetComputeRootShaderResourceView(1,previousMatBuf->GetGPUVirtualAddress());
                if(previousTlas) {
                    d.list->SetComputeRootShaderResourceView(0,previousTlas->GetGPUVirtualAddress());
                    d.list->SetComputeRootShaderResourceView(3,previousSphereBuf->GetGPUVirtualAddress());
                }
                d.list->SetComputeRootUnorderedAccessView(9,risHistory->GetGPUVirtualAddress());
                d.list->SetComputeRoot32BitConstants(7,sizeof(Params)/4,&previous,0);
                d.list->Dispatch((scene.width+7)/8,(scene.height+7)/8,1);
                d.uavBarrier();
                if(previousMatBuf) d.list->SetComputeRootShaderResourceView(1,matBuf->GetGPUVirtualAddress());
                if(previousTlas) {
                    d.list->SetComputeRootShaderResourceView(0,tlas->GetGPUVirtualAddress());
                    d.list->SetComputeRootShaderResourceView(3,sphereBuf->GetGPUVirtualAddress());
                }
                d.list->SetComputeRootUnorderedAccessView(9,spatialRecords->GetGPUVirtualAddress());
            }
            d.list->SetComputeRoot32BitConstants(7,sizeof(Params)/4,&cmd,0);
            if(pathWave) {
                wave_studio::Flow flow(spp);
                const bool lookahead=std::getenv("RT_STUDIO_LOOKAHEAD")!=nullptr;
                const bool asyncFlow=standardStudio && std::getenv("RT_STUDIO_FLOW") && !measures &&
                    batchPasses==1 && !globalPath && !copyQueue && !gpuSum && !shadowGraph.ready;
                if(asyncFlow) flow.tune(spp);
                for(unsigned frame=0;frame<studioSequence.count;++frame) {
                    if(slice.frames && frame && frame%slice.frames==0) {
                        slice.submit([&]{ d.submit(); });
                        check(d.allocator->Reset(),"studio slice allocator");
                        check(d.list->Reset(d.allocator.Get(),nullptr),"studio slice reset");
                        bindTraceResources();
                        d.list->SetComputeRoot32BitConstants(7,sizeof(Params)/4,&cmd,0);
                    }
                    if(timingFrames && sampleQuery) d.list->EndQuery(sampleQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,frame);
                    if(studioSequence.repeatStatic && frame) {
                        // Reset append cursors and indirect arguments, preserving the tree.
                        auto reset=counterBarrier;
                        reset.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
                        reset.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_DEST;
                        d.list->ResourceBarrier(1,&reset);
                        d.list->CopyBufferRegion(counter.Get(),0,counterInit.Get(),0,32+16*3*spp*depth+1024);
                        std::swap(reset.Transition.StateBefore,reset.Transition.StateAfter);
                        d.list->ResourceBarrier(1,&reset);
                    }
                    wave_studio::Batches batches;
                    const bool paced=(pathFlags&512u) && std::getenv("RT_STUDIO_PACE") && !measures &&
                        batchPasses==1 && !globalPath && !copyQueue && !gpuSum;
                    for(unsigned s=0;s<unsigned(spp);++s) for(unsigned step=0;step<3u*unsigned(depth);++step) {
                        if(asyncFlow && !step && flow.boundary()) {
                            // Queue the successor before waiting for the previous fence.
                            // Same queue, same allocator, no reset of allocator memory until drain.
                            const auto previous=d.fenceValue;
                            if(flow.pending && !lookahead) { d.finishBatch(); flow.completed(); }
                            d.submit(nullptr,nullptr,nullptr,true);
                            if(flow.pending && lookahead) { d.finishBatch(nullptr,previous); flow.completed(); }
                            flow.submitted();
                            // Reset the list but retain the allocator until the final fence.
                            check(d.list->Reset(d.allocator.Get(),nullptr),"studio async reset");
                            bindTraceResources();
                            d.list->SetComputeRoot32BitConstants(7,sizeof(Params)/4,&cmd,0);
                        } else if(!asyncFlow && paced && !step && s==batches.next) {
                            d.submit();
                            batches.complete();
                            check(d.allocator->Reset(),"studio allocator");
                            check(d.list->Reset(d.allocator.Get(),nullptr),"studio batch reset");
                            bindTraceResources();
                            d.list->SetComputeRoot32BitConstants(7,sizeof(Params)/4,&cmd,0);
                        }
                        if(sampleQuery && !timingFrames && frame+1==studioSequence.count && (!step || strideTiming>1)) d.list->EndQuery(sampleQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,s*strideTiming+(localStudy.route==53?5*(step/3)+2*(step%3):step));
                        if(step%3==2 && localStudy.inlineShadow(step/3,step/3+1==unsigned(depth))) continue;
                        if(step%3==1 && localStudy.fused(step/3)) d.list->SetPipelineState(pathStages[2].Get());
                        else if(byDepth && step%3==1 && step>=3)
                            d.list->SetPipelineState(pathStages[step/3+1==unsigned(depth)?3:2].Get());
                        else d.list->SetPipelineState(step%3 ? pathStages[step%3-1].Get() : pipeline.Get());
                        const unsigned phase[]={step,s+studioSequence.word(frame+liveSample),pathFlags|unsigned(forceBins)};
                        d.list->SetComputeRoot32BitConstants(7,3,phase,offsetof(Params,group)/4);
                        const bool retryPrimary=step==0 && s%3==2 && study && std::getenv("RT_DI_QUEUE");
                        const bool packedPrimary=(pathFlags&272u)==272u && s>=5 && step==0;
                        if(packedPrimary) {
                            const unsigned select[]={3u*unsigned(depth),s,pathFlags|unsigned(forceBins)};
                            d.list->SetComputeRoot32BitConstants(7,3,select,offsetof(Params,group)/4);
                            d.list->Dispatch((scene.width+7)/8,(scene.height+7)/8,1);
                            d.uavBarrier();
                            d.list->SetComputeRoot32BitConstants(7,3,phase,offsetof(Params,group)/4);
                        }
                        if(shadowGraph.ready && step%3==2)
                            shadowGraph.dispatch(scene.width*scene.height);
                        else if(globalPath && queueMode!=2 && (step || packedPrimary || retryPrimary)) {
                            auto moveState=[&](ID3D12Resource* r,D3D12_RESOURCE_STATES before,D3D12_RESOURCE_STATES after) {
                                auto barrier=counterBarrier;
                                barrier.Transition.pResource=r;
                                barrier.Transition.StateBefore=before;
                                barrier.Transition.StateAfter=after;
                                d.list->ResourceBarrier(1,&barrier);
                            };
                            moveState(counter.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_SOURCE);
                            d.list->CopyBufferRegion(activeArgs.Get(),0,counter.Get(),32+16*(s*3*depth+step-1),16);
                            moveState(counter.Get(),D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                            moveState(activeArgs.Get(),D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT);
                            // Count is clamped to one command, so empty queues execute no dispatch.
                            d.list->ExecuteIndirect(activeSignature.Get(),1,activeArgs.Get(),4,queueMode==1 ? nullptr : activeArgs.Get(),0);
                            moveState(activeArgs.Get(),D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT,D3D12_RESOURCE_STATE_COPY_DEST);
                        } else {
                            const unsigned rows=step%3==2 ? localStudy.rows : 8;
                            d.list->Dispatch((scene.width+7)/8,(scene.height+rows-1)/rows,1);
                        }
                        if(enhanced) {
                            D3D12_GLOBAL_BARRIER dependency{D3D12_BARRIER_SYNC_COMPUTE_SHADING,
                                D3D12_BARRIER_SYNC_COMPUTE_SHADING,D3D12_BARRIER_ACCESS_UNORDERED_ACCESS,
                                D3D12_BARRIER_ACCESS_UNORDERED_ACCESS};
                            D3D12_BARRIER_GROUP group{};
                            group.Type=D3D12_BARRIER_TYPE_GLOBAL;
                            group.NumBarriers=1;
                            group.pGlobalBarriers=&dependency;
                            enhanced->Barrier(1,&group);
                        } else d.uavBarrier();
                        if(splitMaterial && step%3==1) {
                            d.list->SetPipelineState(pathStages[2].Get());
                            d.list->Dispatch((scene.width+7)/8,(scene.height+7)/8,1);
                            d.uavBarrier();
                        }
                        if(localStudy.route==53 && step%3!=2) {
                            if(sampleQuery && !timingFrames && frame+1==studioSequence.count && strideTiming>1)
                                d.list->EndQuery(sampleQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,s*strideTiming+5*(step/3)+2*(step%3)+1);
                            d.list->SetComputeRoot32BitConstant(7,step+65536u,offsetof(Params,group)/4);
                            d.list->Dispatch((scene.width+7)/8,(scene.height+7)/8,1);
                            d.uavBarrier();
                        }
                    }
                    if(sampleQuery && !timingFrames && frame+1==studioSequence.count) {
                        d.list->EndQuery(sampleQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,UINT(spp)*strideTiming);
                        d.list->ResolveQueryData(sampleQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,UINT(spp)*strideTiming+1,sampleTicks.Get(),0);
                    }
                    if(pathFlags&16u) {
                        d.list->SetPipelineState(pipeline.Get());
                        for(unsigned pass=0;pass<studioSequence.resolvePasses(frame);++pass) {
                            const unsigned phase[]={0u,unsigned(spp)+pass+studioSequence.word(frame+liveSample),pathFlags};
                            d.list->SetComputeRoot32BitConstants(7,3,phase,offsetof(Params,group)/4);
                            d.list->Dispatch((scene.width+7)/8,(scene.height+7)/8,1);
                            d.uavBarrier();
                        }
                    }
                }
                if(timingFrames && sampleQuery) {
                    d.list->EndQuery(sampleQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,studioQueries);
                    d.list->ResolveQueryData(sampleQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,studioQueries+1,sampleTicks.Get(),0);
                }
            } else if(wavefrontPrimary) {
                const bool wfTiming=recordWf && wfQuery;
#ifdef RT_PIX_EVENTS
                PIXBeginEvent(d.list.Get(),PIX_COLOR_DEFAULT,"wf generate");
#endif
                d.list->SetPipelineState(pipeline.Get());
                d.list->SetComputeRootUnorderedAccessView(9,wavefrontRays->GetGPUVirtualAddress());
                if(wavefrontCompact || wavefrontBounce || wavefrontTransport) d.list->SetComputeRootUnorderedAccessView(10,wavefrontQueue->GetGPUVirtualAddress());
                if(wfTiming) d.list->EndQuery(wfQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
                d.list->Dispatch((scene.width+7)/8,(scene.height+7)/8,1);
                if(wfTiming) d.list->EndQuery(wfQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
                d.uavBarrier();
#ifdef RT_PIX_EVENTS
                PIXEndEvent(d.list.Get());
                PIXBeginEvent(d.list.Get(),PIX_COLOR_DEFAULT,"wf intersect");
#endif
                d.list->SetPipelineState(wavefrontTracePipeline.Get());
                if(wfTiming) d.list->EndQuery(wfQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,2);
                d.list->Dispatch((scene.width+7)/8,(scene.height+7)/8,1);
                if(wfTiming) d.list->EndQuery(wfQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,3);
#ifdef RT_PIX_EVENTS
                PIXEndEvent(d.list.Get());
#endif
                if(wavefrontCompact || wavefrontBounce || wavefrontTransport) {
                    d.uavBarrier();
#ifdef RT_PIX_EVENTS
                    PIXBeginEvent(d.list.Get(),PIX_COLOR_DEFAULT,"wf shade");
#endif
                    d.list->SetPipelineState(wavefrontShadePipeline.Get());
                    d.list->SetComputeRootUnorderedAccessView(10,wavefrontQueue->GetGPUVirtualAddress());
                    if(wfTiming) d.list->EndQuery(wfQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,4);
                    d.list->Dispatch(UINT((uint64_t(scene.width)*scene.height+63)/64),1,1);
                    if(wfTiming) d.list->EndQuery(wfQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,5);
                    d.uavBarrier(counter.Get());
#ifdef RT_PIX_EVENTS
                    PIXEndEvent(d.list.Get());
#endif
                    if(wavefrontTransportTwoBounce) {
                        d.uavBarrier(wavefrontQueue.Get());
                        d.uavBarrier(output.Get());
                        d.uavBarrier(counter.Get());
                        d.list->SetPipelineState(wavefrontSecondShadePipeline.Get());
                        if(wavefrontIndirect) {
                            if(wavefrontDispatchArgsInIndirectState) {
                                D3D12_RESOURCE_BARRIER argsBarrier{}; argsBarrier.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                                argsBarrier.Transition.pResource=wavefrontDispatchArgs.Get();
                                argsBarrier.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                                argsBarrier.Transition.StateBefore=D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT;
                                argsBarrier.Transition.StateAfter=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
                                d.list->ResourceBarrier(1,&argsBarrier);
                            }
                            d.list->SetPipelineState(wavefrontDispatchArgsPipeline.Get());
                            d.list->SetComputeRootUnorderedAccessView(11,wavefrontDispatchArgs->GetGPUVirtualAddress());
                            d.list->Dispatch(1,1,1);
                            d.uavBarrier(wavefrontDispatchArgs.Get());
                            D3D12_RESOURCE_BARRIER argsBarrier{}; argsBarrier.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                            argsBarrier.Transition.pResource=wavefrontDispatchArgs.Get();
                            argsBarrier.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                            argsBarrier.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
                            argsBarrier.Transition.StateAfter=D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT;
                            d.list->ResourceBarrier(1,&argsBarrier);
                            d.list->SetPipelineState(wavefrontSecondShadePipeline.Get());
                            d.list->SetComputeRootUnorderedAccessView(10,wavefrontQueue->GetGPUVirtualAddress());
                            if(wfTiming) d.list->EndQuery(wfQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,6);
                            d.list->ExecuteIndirect(wavefrontDispatchSignature.Get(),1,wavefrontDispatchArgs.Get(),0,nullptr,0);
                            if(wfTiming) d.list->EndQuery(wfQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,7);
                            wavefrontDispatchArgsInIndirectState=true;
                        } else {
                            if(wfTiming) d.list->EndQuery(wfQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,6);
                            d.list->Dispatch(UINT((uint64_t(scene.width)*scene.height+63)/64),1,1);
                            if(wfTiming) d.list->EndQuery(wfQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,7);
                        }
                        d.uavBarrier(counter.Get());
                    }
                }
                if(wfTiming) d.list->ResolveQueryData(wfQuery.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,wfStageCount*2,wfTicks.Get(),0);
            } else if(materialSer) {
                d.list->SetPipelineState1(state.Get());
                d.list->DispatchRays(&rays);
                d.list->SetPipelineState(pipeline.Get());
            } else if(raygen) d.list->DispatchRays(&rays);
            else if(compactActive && (cmd.temporal[2]&65535u)>=5u)
                d.list->ExecuteIndirect(activeSignature.Get(),1,activeArgs.Get(),0,nullptr,0);
            else d.list->Dispatch((scene.width+7)/8,(scene.height+7)/8,1);
            if(spatialRis) dispatchSpatial();
        };
        d.list->EndQuery(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
#ifdef RT_PIX_EVENTS
        PIXBeginEvent(d.list.Get(),PIX_COLOR_DEFAULT,"Ray tracing dispatch");
#endif
        auto sumPass=[&](bool first) {
            if(!gpuSum) return;
            d.uavBarrier();
            d.list->SetPipelineState(sumPipeline.Get());
            // The next pass restores the trace pipeline and UAV bindings.
            d.list->SetComputeRootUnorderedAccessView(6,sumBuffer->GetGPUVirtualAddress());
            const uint32_t info[]={uint32_t(scene.width),uint32_t(scene.height),uint32_t(first)};
            d.list->SetComputeRoot32BitConstants(7,3,info,0);
            d.list->Dispatch((scene.width+7)/8,(scene.height+7)/8,1);
        };
        if(gpuTiles) {
            // One independent 16 spp pilot. Only its slot table survives the
            // first beauty dispatch. Both passes are inside the GPU timer.
            Params pilot=commands.front();
            pilot.dimensions[2]=16;
            pilot.control[0]^=0x80000000u;
            pilot.control[1]=(pilot.control[1]&0x00ffffffu)|0xb0000000u;
            pilot.control[2]&=~2u;
            dispatchRender(pilot);
            d.uavBarrier();
            d.list->SetPipelineState(tilePipeline.Get());
            d.list->Dispatch((scene.width+63)/64,(scene.height+63)/64,1);
            d.uavBarrier();
            d.list->SetPipelineState(pipeline.Get());
        }
        for(unsigned pass=0;pass<repeats;++pass) {
            for(const auto& cmd:commands) {
                if(previousCamera && pass==0) for(size_t k=0;k<giViews.size();++k) {
                    oldEye=giViews[k].first;
                    oldTarget=giViews[k].second;
                    Params prior=cmd;
                    if(cacheFlags==0x3000u) {
                        if(!k) prior.control[1]&=~0x80000u;
                        if((giViews.size()-1-k)&1u) prior.control[1]|=0x800u;
                    }
                    Vec pf=unit(oldTarget-oldEye), pr=unit(cross(pf,scene.up));
                    store3(prior.eye,oldEye); store3(prior.forward,pf);
                    store3(prior.right,pr); store3(prior.up,cross(pr, pf));
                    prior.control[1]|=0x00040000u;
                    dispatchRender(prior);
                    d.uavBarrier();
                }
                if(giSave && pass==0) {
                    auto snapshot=cmd;
                    snapshot.control[1]|=0x800u;
                    dispatchRender(snapshot);
                } else dispatchRender(cmd);
                sumPass(true);
                if(temporal) d.uavBarrier();
            }
        }
#ifdef RT_PIX_EVENTS
        PIXEndEvent(d.list.Get());
#endif
        d.list->EndQuery(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
        d.list->ResolveQueryData(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,2,ticks.Get(),0);
        D3D12_RESOURCE_BARRIER barrier{}; barrier.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        barrier.Transition.pResource=output.Get(); barrier.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        barrier.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
        barrier.Transition.StateAfter=copyQueue ? D3D12_RESOURCE_STATE_COMMON : D3D12_RESOURCE_STATE_COPY_SOURCE;
        d.list->ResourceBarrier(1,&barrier);
#ifdef RT_PIX_EVENTS
        PIXBeginEvent(d.list.Get(),PIX_COLOR_DEFAULT,"Output readback copies");
#endif
        if(giSave) d.list->CopyBufferRegion(giRead.Get(),0,output.Get(),112*mixPixels+giBytes,giBytes);
        if(!cudaFilm && !gpuMean && !gpuSum && !copyQueue) d.list->CopyBufferRegion(readback.Get(),0,output.Get(),0,imageBytes);
        if(studioLayerBytes) d.list->CopyBufferRegion(readback.Get(),readBytes,output.Get(),
            (pathPlanes+1)*imageBytes+wave_studio::bytes,studioLayerBytes);
        counterBarrier.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
        counterBarrier.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE;
        d.list->ResourceBarrier(1,&counterBarrier); d.list->CopyBufferRegion(counterRead.Get(),0,counter.Get(),0,globalPath && studioService ? headerBytes : 28);
#ifdef RT_PIX_EVENTS
        PIXEndEvent(d.list.Get());
#endif
        if(recording.valid()) recording.get();
        // The graphics fence protects the allocator, counters and timestamps.
        // A separate monotonically increasing fence owns the copy slots.
        struct CopyProgress {
            ComPtr<ID3D12Fence> done;
            UINT64 submitted=0;
            void wait(UINT64 value) {
                if(done->GetCompletedValue()<value)
                    check(done->SetEventOnCompletion(value,nullptr),"Wait for image copy");
            }
            ~CopyProgress() {
                if(submitted && done->GetCompletedValue()<submitted)
                    done->SetEventOnCompletion(submitted,nullptr);
            }
        } progress;
        if(framePipeline) check(d.device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&progress.done)),"Image fence");
        slice.submit([&]{ d.submit(nullptr,framePipeline ? nullptr : transfer.Get(),copies[0].Get()); });
        if(giSave) {
            void* data=nullptr;
            if(FAILED(giRead->Map(0,nullptr,&data))) throw std::runtime_error("GI map failed");
            gi_file::write(giSave,giIdentity,data);
            giRead->Unmap(0,nullptr);
        }
        UINT64 frequency=0; check(d.queue->GetTimestampFrequency(&frequency),"GetTimestampFrequency");
        void* ptr=nullptr;
        D3D12_RANGE asRange{0,24};
        check(asTicks->Map(0,&asRange,&ptr),"Map AS timestamps");
        auto ats=static_cast<const uint64_t*>(ptr);
        double asMs=1000.0*double(ats[1]-ats[0])/double(frequency);
        double updateMs=1000.0*double(ats[2]-ats[1])/double(frequency);
        asTicks->Unmap(0,nullptr);
        if(!trajectory.empty()) {
            ComPtr<ID3D12PipelineState> spatial;
            if(filterKind) {
                auto filterCode=readShader(false,false,false,false,0,0,1,true);
                D3D12_COMPUTE_PIPELINE_STATE_DESC desc{};
                desc.pRootSignature=rootSig.Get();
                desc.CS={filterCode.data(),filterCode.size()};
                check(d.device->CreateComputePipelineState(&desc,IID_PPV_ARGS(&spatial)),"mirror filter");
            }
            streamFrames(d,pipeline.Get(),rootSig.Get(),inputs,params,trajectory,argv[2],slots,
                         recursive,spatial.Get(),filterKind,filterSigma,instances,ti,frequency,
                         streamTlas,changes,asMs,photometryBuf.Get(),checker ? checker->heap.Get() : nullptr);
            return 0;
        }
        D3D12_RANGE tickRange{0,16};
        check(ticks->Map(0,&tickRange,&ptr),"Map timestamps");
        auto ts=static_cast<const uint64_t*>(ptr); double gpuMs=1000.0*double(ts[1]-ts[0])/double(frequency);
        ticks->Unmap(0,nullptr);
        if(studioService || cudaFilm) {
            const auto stateDesc=output->GetDesc();
            const auto stateInfo=d.device->GetResourceAllocationInfo(0,1,&stateDesc);
            std::cout<<"studio_ready as_ms="<<asMs<<" warm_gpu_ms="<<gpuMs<<" state_bytes="<<stateInfo.SizeInBytes<<" filter_bits="<<(pathFlags&96u)
                     <<" lanes="<<laneMode<<" graph="<<shadowGraph.ready<<" graph_bytes="<<shadowGraph.backingBytes
                     <<" enhanced="<<bool(enhanced)<<" wave_ops="<<bool(studioSequence.tag&16384u);
            if(cudaFilm) std::cout<<" cuda_handle="<<uintptr_t(cudaHandle.value)<<" cuda_bytes="<<cudaBytes
                                  <<" cuda_width="<<scene.width<<" cuda_height="<<scene.height;
            if(cudaFilm && std::getenv("RT_STUDIO_COMPUTE")) {
                std::cout<<" cuda_mean="<<uintptr_t(meanHandle.value);
                const LUID id=d.device->GetAdapterLuid();
                std::cout<<" cuda_luid="<<((uint64_t(uint32_t(id.HighPart))<<32)|id.LowPart);
            }
            if(filmFence) std::cout<<" cuda_sync0="<<uintptr_t(cudaReady.value);
            if(globalPath) {
                void* data=nullptr;
                D3D12_RANGE range{0,headerBytes};
                check(counterRead->Map(0,&range,&data),"Map warm queue counts");
                auto words=static_cast<const uint32_t*>(data);
                unsigned attempts=0, empty=0;
                uint64_t entries=0;
                for(int s=0;s<spp;++s) for(int step=0;step<3*depth;++step) {
                    if(!step && !((pathFlags&256u) && s>=5)) continue;
                    auto count=words[8+4*(s*3*depth+step-1)];
                    ++attempts;
                    empty+=count==0;
                    entries+=count;
                }
                counterRead->Unmap(0,nullptr);
                std::cout<<" dispatch_mode="<<queueMode<<" attempts="<<attempts<<" empty_queues="<<empty<<" entries="<<entries;
            }
            std::cout<<" gpu_upload="<<gpuFaces<<" face_bytes="<<quadBuf->GetDesc().Width<<" write_ms="<<faceWriteMs;
            if(faceQuery) {
                void* data=nullptr;
                D3D12_RANGE range{0,16};
                check(faceTicks->Map(0,&range,&data),"geometry copy times");
                auto times=static_cast<const uint64_t*>(data);
                std::cout<<" face_copy_ms="<<1000.*double(times[1]-times[0])/frequency;
                faceTicks->Unmap(0,nullptr);
            }
            d.reportValidation();
            std::cout<<"\n";
        }
        if(sampleQuery) {
            D3D12_RANGE range{0,8ull*(studioQueries+1)};
            check(sampleTicks->Map(0,&range,&ptr),"Studio samples");
            auto t=static_cast<const uint64_t*>(ptr);
            if(timingFrames) wave_studio::frameTimes(t,studioSequence.count,1000./frequency);
            else {
                if(strideTiming>1 && localStudy.route==53)
                    wave_studio::queueTimes(t,spp*strideTiming,depth,1000./frequency);
                else if(strideTiming>1) {
                    wave_studio::stages(t,spp*strideTiming,1000./frequency);
                    wave_studio::bounceTimes(t,spp*strideTiming,depth,1000./frequency);
                }
                std::cerr<<"studio_samples_ms=";
                for(int i=0;i<spp;++i) std::cerr<<(i?",":"")<<1000.*double(t[(i+1)*strideTiming]-t[i*strideTiming])/frequency;
                std::cerr<<"\n";
            }
            sampleTicks->Unmap(0,nullptr);
        }
        // Repeat after the initial complete submission. AS and pipeline remain resident.
        std::ofstream features;
        if(capture) {
            std::filesystem::path file=argv[2];
            if(file.has_parent_path()) std::filesystem::create_directories(file.parent_path());
            features.exceptions(std::ios::failbit|std::ios::badbit);
            features.open(file.string()+".features",std::ios::binary);
        }
        std::ostringstream samples,baseline,stages,spatialTimes,wfStageSeries;
#ifdef RT_AGILITY_PREVIEW
        double clasWallMs=0;
        std::ostringstream clasUpdates,clasFilters;
        untilFrames.finish();
        if(clasFrames) {
#include "dxr2_frames.inl"
        }
#endif
        std::vector<std::vector<double>> wfStageMs(wfStageCount);
        tickRange.End=24;
        // First pass includes setup. Later GPU-summed passes may share a
        // command list. Keep one per submission by default for watchdog safety.
        auto tailStart=Timer::now();
        int tailSubmits=0;
        std::vector<Vec> passSum;
        uint64_t batchTotals[4]{};
        // Only the device thread submits work. The CPU worker owns the previous
        // completed image until its future is joined before buffer reuse.
        auto sumImage=[&](ComPtr<ID3D12Resource> image) {
            D3D12_RANGE readRange{0,SIZE_T(imageBytes)};
            void* mapped=nullptr;
            check(image->Map(0,&readRange,&mapped),"Map batch image");
            const auto* rgb=static_cast<const float*>(mapped);
            forReadbackPixels(passSum.size(),[&](size_t i) {
                passSum[i]=passSum[i]+Vec{rgb[4*i],rgb[4*i+1],rgb[4*i+2]};
            });
            D3D12_RANGE noWrites{0,0};
            image->Unmap(0,&noWrites);
        };
        std::future<void> pendingSum;
        int completedImages=0;
        auto accumulatePass=[&](int slot) {
            void* source=nullptr;
            if(framePipeline) {
                // Rendering n is fenced. CPU n-2 must release its staging slot
                // before copying n. Wait for n-1 before reusing its GPU image.
                if(pendingSum.valid()) pendingSum.get();
                ID3D12CommandList* list=copies[completedImages%2].Get();
                transfer->ExecuteCommandLists(1,&list);
                check(transfer->Signal(progress.done.Get(),completedImages+1),"Signal image copy");
                progress.submitted=completedImages+1;
                if(completedImages) {
                    progress.wait(completedImages);
                    pendingSum=std::async(std::launch::async,sumImage,spare);
                }
                ++completedImages;
                if(completedImages==batchPasses) {
                    progress.wait(completedImages);
                    pendingSum.get();
                    sumImage(readback);
                } else {
                    readback.Swap(spare);
                    output.Swap(alternate);
                    barrier.Transition.pResource=output.Get();
                }
            } else if(!gpuSum && !gpuMean) {
                if(pendingSum.valid()) pendingSum.get();
                if(asyncReadback && ++completedImages<batchPasses) {
                    pendingSum=std::async(std::launch::async,sumImage,readback);
                    readback.Swap(spare);
                } else sumImage(readback);
            }
            D3D12_RANGE checked{SIZE_T(slot)*28,SIZE_T(slot+1)*28};
            check(counterRead->Map(0,&checked,&source),"Map batch counters");
            const auto* passCounts=static_cast<const uint32_t*>(source)+7*slot;
            bool failed=passCounts[5]!=0;
            for(int k=0;k<4;++k) batchTotals[k]+=passCounts[k];
            counterRead->Unmap(0,nullptr);
            if(failed) throw std::runtime_error("batch traversal failed");
        };
        if(batchPasses>1) {
            if(imageBytes!=bytes || commands.size()!=1 || frames!=1 || temporal || measures)
                throw std::runtime_error("expected a single beauty frame");
            if(!gpuSum && !gpuMean) passSum.resize(size_t(scene.width)*scene.height);
            accumulatePass(0);
        }

        LiveView live;
        std::vector<ComPtr<ID3D12PipelineState>> misPipelines;
        if(!misShaders.empty()) {
            live.variantCount=unsigned(misShaders.size());
            misPipelines.push_back(pipeline);
            for(size_t i=1;i<misShaders.size();++i) {
                auto binary=loadComputeBinary(misShaders[i]);
                D3D12_COMPUTE_PIPELINE_STATE_DESC variant{};
                variant.pRootSignature=ps.pRootSignature;
                variant.CS={binary.data(),binary.size()};
                ComPtr<ID3D12PipelineState> state;
                check(d.device->CreateComputePipelineState(&variant,IID_PPV_ARGS(&state)),"MIS variant");
                misPipelines.push_back(state);
            }
        }
        if(interactive && (commands.size()!=1 || imageBytes!=bytes || frames!=1 || baselineMask))
            throw std::runtime_error("interactive mode requires one full image");
        std::unique_ptr<PreviewWindow> preview;
#ifdef RT_LIVE_NRD
        std::unique_ptr<DxrRelax> relax;
        if(realtimeNrd) {
            if(nrdInput) throw std::runtime_error("choose external or live NRD");
            if(copyQueue) throw std::runtime_error("live NRD requires direct queue");
            relax=std::make_unique<DxrRelax>(d.device.Get(),d.queue.Get(),scene.width,scene.height);
        }
#endif
        if(presentFrames>=0) preview=std::make_unique<PreviewWindow>(d,scene.width,scene.height);
        std::mt19937 stereoOrder(114);
        int displayed=0;
        const auto displayStart=Timer::now();
        ray_lod::Request request;
        while(!lodSession || request.next()) {
        if((request.metric || request.preview) && !lodHD)
            throw std::runtime_error("LOD probes require full HD");
        const int extra=lodSession ? int(request.passes) : batchPasses-1;
        const int iterations=extra ? extra : measures;
        double lodMs=0;
        for(int iteration=interactive || extra ? 0 : -3;
            preview ? ((!presentFrames || displayed<presentFrames) && preview->poll(live,f,r,u)) :
            interactive ? live.next(studioService ? &scene : nullptr,studioService ? int(originalLights[0]) : 0) : (iterations && iteration<iterations); ++iteration) {
          if(!misPipelines.empty()) pipeline=misPipelines.at(live.variant);
          const bool paired=pairedResident || baselineMask || formula || probeBase || stereoPair;
          const int refPart=stereoPair ? int(stereoOrder()&1u) : ((iteration+4)%2);
          for(int part=0;part<(paired?2:1);++part) {
            bool compare=paired && part==refPart;
            Params dispatch=extra ? commands.front() : params;
            if(stereo) {
                const auto n=static_cast<int>(offsets.size());
                const float offset=offsets[(iteration%n+n)%n];
                store3(dispatch.eye,scene.eye+r*offset);
                if(stereoCache && !compare) {
                    const auto pose=poses.visit(offset);
                    dispatch.right[3]=(pose.fill ? -1.f : 1.f)*float(pose.slot+1);
                }
            }
            if(interactive) {
                liveSample=studioService ? live.sampleFrame : 0;
                if(!studioService) dispatch.control[0]+=live.sampleFrame;
                store3(dispatch.eye,scene.eye+live.offset);
                Vec front=live.direction(f,r,u), right=unit(cross(front,u));
                store3(dispatch.forward,front); store3(dispatch.right,right);
                store3(dispatch.up,cross(right,front));
            }
            if(liveHistory) {
                dispatch.group[3]=uint32_t(iteration);
                dispatch.group[2]=realtimeNrd ? (flatNrd?2u:3u) : uint32_t(nrdInput);
                dispatch.control[0]+=uint32_t(iteration);
            }
            const unsigned sampleOffset=unsigned(iteration)+(lodSession ? request.start : 1u);
            if(extra) dispatch.control[0]+=sampleOffset;
            if(gpuMean) dispatch.temporal[2]+=sampleOffset;
            if(lodSession) {
                if(request.metric==7) dispatch.temporal[2]=(request.compact ? 0xad0c0000u : 0xad0b0000u)|sampleOffset;
                if(request.preview) {
                    dispatch.dimensions[0]=640;
                    dispatch.dimensions[1]=360;
                }
                unsigned code=(request.detail<<2u)|request.ray;
                if((code&4u) && !normalMapped) code|=16u;
                if((code&8u) && !checkerMode && scene.albedoPixels.empty()) code|=32u;
                dispatch.control[1]=(dispatch.control[1]&~2047u)|(code ? 1025u+code : 0u);
            }
            if(capture && iteration>=0) dispatch.control[0]+=unsigned(iteration);
            if(compare) dispatch.control[2]&=~(pairedResident ? 1024u : baselineMask);
            auto begin=std::chrono::steady_clock::now();
            if(mode && !compare) {
                void* mapped=nullptr;
                D3D12_RANGE empty{0,0};
                check(lightBuf->Map(0,&empty,&mapped),"Map mirror history");
                auto dst=static_cast<float*>(mapped)+lights.size();
                for(size_t i=0;i<history.size()/3;++i)
                    for(unsigned c=0;c<channels;++c) dst[channels*i+c]=history[3*i+c];
                if(mode==9) std::copy(blendWeights.begin(),blendWeights.end(),dst+history.size());
                lightBuf->Unmap(0,nullptr);
            }
            const int slot=extra ? iteration%submitPasses : 0;
            if(preview) preview->acquire();
            if(slot==0) {
                if(filmFence) {
                    if(!live.accumulating) throw std::runtime_error("CUDA ring requires camera accumulation");
                    // CUDA has already consumed this slot before the client sends its reuse request.
                    if(filmSerial>1 && d.fence->GetCompletedValue()<d.fenceValue-1)
                        d.finishBatch(nullptr,d.fenceValue-1);
                    d.allocator.Swap(spareFilmAllocator);
                }
                check(d.allocator->Reset(),"Reset allocator");
                check(d.list->Reset(d.allocator.Get(),compare && (formula || probeBase || stereoPair) ? referencePSO.Get() : pipeline.Get()),"Reset list");
            } else {
                d.list->SetPipelineState(pipeline.Get());
            }
            if(studioService) {
                auto patch=[&](ID3D12Resource* dst,ID3D12Resource* upload,D3D12_RESOURCE_STATES state,
                               size_t offset,size_t src,const void* data,size_t n) {
                    void* ptr=nullptr;
                    D3D12_RANGE empty{0,0};
                    check(upload->Map(0,&empty,&ptr),"map edit");
                    std::memcpy(static_cast<char*>(ptr)+src,data,n);
                    upload->Unmap(0,nullptr);
                    D3D12_RESOURCE_BARRIER b{};
                    b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                    b.Transition={dst,0,state,D3D12_RESOURCE_STATE_COPY_DEST};
                    d.list->ResourceBarrier(1,&b);
                    d.list->CopyBufferRegion(dst,offset,upload,src,n);
                    std::swap(b.Transition.StateBefore,b.Transition.StateAfter);
                    d.list->ResourceBarrier(1,&b);
                };
                delta.update(live.edit,scene,originalLights,[&](unsigned id,const auto& rgb) {
                    size_t off=id*sizeof(GMaterial)+offsetof(GMaterial,color);
                    patch(matBuf.Get(),editUpload.Get(),D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,
                          off,off,rgb.data(),12);
                });
                if(!delta.lights.empty()) patch(output.Get(),studioUpload.Get(),D3D12_RESOURCE_STATE_COPY_SOURCE,
                    pathPlanes*bytes,0,delta.lights.data(),delta.lights.size()*sizeof(float));
            }
            bindTraceResources();
            d.list->SetComputeRoot32BitConstants(7,sizeof(Params)/4,&dispatch,0);
            std::swap(barrier.Transition.StateBefore,barrier.Transition.StateAfter);
            d.list->ResourceBarrier(1,&barrier);
            counterBarrier.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_SOURCE;
            counterBarrier.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_DEST;
            d.list->ResourceBarrier(1,&counterBarrier);
            d.list->CopyBufferRegion(counter.Get(),0,counterInit.Get(),0,headerBytes);
            counterBarrier.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_DEST;
            counterBarrier.Transition.StateAfter=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
            d.list->ResourceBarrier(1,&counterBarrier);
            d.list->EndQuery(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
#ifdef RT_PIX_EVENTS
            PIXBeginEvent(d.list.Get(),PIX_COLOR_DEFAULT,"Ray tracing dispatch");
#endif
            if(varianceGuard && iteration>=4) {
                Params select=dispatch;
                select.temporal[2]=compactActive ? 0xacc40000u : 0xacc30000u;
                if(feedbackDenoise)
                    select.temporal[2]|=(detailDenoise ? 0x00300000u : iterativeDenoise ? 0x00200000u : 0x00100000u) | (dispatch.temporal[2]&65535u);
                d.list->SetComputeRoot32BitConstants(7,sizeof(Params)/4,&select,0);
                d.list->Dispatch((scene.width+7)/8,(scene.height+7)/8,1);
                d.uavBarrier();
                if(compactActive) {
                    // The list remains a UAV. Only the three argument words
                    // transition to indirect state in a separate resource.
                    auto transition=[&](ID3D12Resource* resource,D3D12_RESOURCE_STATES from,D3D12_RESOURCE_STATES to) {
                        auto b=counterBarrier;
                        b.Transition.pResource=resource;
                        b.Transition.StateBefore=from; b.Transition.StateAfter=to;
                        d.list->ResourceBarrier(1,&b);
                    };
                    if(iteration>4) transition(activeArgs.Get(),D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT,D3D12_RESOURCE_STATE_COPY_DEST);
                    transition(counter.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_SOURCE);
                    d.list->CopyBufferRegion(activeArgs.Get(),0,counter.Get(),32,12);
                    transition(counter.Get(),D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                    transition(activeArgs.Get(),D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT);
                }
            }
            if(request.compact && request.metric==7) {
                auto args=counterBarrier;
                args.Transition.pResource=activeArgs.Get();
                args.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_DEST;
                args.Transition.StateAfter=D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT;
                d.list->ResourceBarrier(1,&args);
                d.list->ExecuteIndirect(activeSignature.Get(),1,activeArgs.Get(),0,nullptr,0);
                std::swap(args.Transition.StateBefore,args.Transition.StateAfter);
                d.list->ResourceBarrier(1,&args);
            } else if(request.preview) d.list->Dispatch(80,45,1);
            else dispatchRender(dispatch, wfStageCount && iteration>=0 && !compare);
            sumPass(false);
            if(resample && iteration+1==extra) {
                d.uavBarrier();
                Params resolve=dispatch;
                resolve.temporal[2]=detailDenoise ? 0xad060000u : iterativeDenoise ? 0xacf60000u : feedbackDenoise ? 0xace60000u : splitDenoise ? 0xacd60000u : adaptiveDenoise ? 0xacc60000u : 0xacc50000u;
                d.list->SetComputeRoot32BitConstants(7,sizeof(Params)/4,&resolve,0);
                d.list->Dispatch((scene.width+7)/8,(scene.height+7)/8,1);
                if(bandShadow) {
                    d.uavBarrier();
                    resolve.temporal[2]=0xad090000u;
                    d.list->SetComputeRoot32BitConstants(7,sizeof(Params)/4,&resolve,0);
                    d.list->Dispatch((scene.width+7)/8,(scene.height+7)/8,1);
                }
            }
#ifdef RT_PIX_EVENTS
            PIXEndEvent(d.list.Get());
#endif
            std::swap(barrier.Transition.StateBefore,barrier.Transition.StateAfter);
            d.list->ResourceBarrier(1,&barrier);
#ifdef RT_LIVE_NRD
            if(relax) {
                Vec front=live.direction(f,r,u), right=unit(cross(front,u));
                relax->begin(scene.eye+live.offset,front,right,cross(right,front),scene.fov);
                relax->record(d.list.Get(),d.allocator.Get(),output.Get());
            }
#endif
            d.list->EndQuery(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
#ifdef RT_PIX_EVENTS
            PIXBeginEvent(d.list.Get(),PIX_COLOR_DEFAULT,"Output readback copies");
#endif
            if(request.metric && iteration+1==extra) {
                // Timestamp excludes the error reduction, included in wall time.
                auto metricBarrier=barrier;
                std::swap(metricBarrier.Transition.StateBefore,metricBarrier.Transition.StateAfter);
                d.list->ResourceBarrier(1,&metricBarrier);
                Params stats=dispatch;
                auto reduce=[&](unsigned task,unsigned x,unsigned y) {
                    stats.temporal[2]=0xad0a0000u|task;
                    d.list->SetComputeRoot32BitConstants(7,sizeof(Params)/4,&stats,0);
                    d.list->Dispatch(x,y,1);
                };
                if(request.metric==1) reduce(0,240,135);
                else {
                    reduce(request.metric-1,240,3);
                    d.uavBarrier();
                    reduce(3,16,1);
                    if(request.compact && request.metric==6) {
                        d.uavBarrier();
                        reduce(7,16,1);
                    }
                }
                d.list->ResourceBarrier(1,&barrier);
                if(request.compact && request.metric==6)
                    d.list->CopyBufferRegion(activeArgs.Get(),0,output.Get(),imageBytes+request.argsOffset,12);
                if(request.metric>1)
                    d.list->CopyBufferRegion(counterRead.Get(),28*submitPasses,output.Get(),imageBytes+request.resultOffset,request.resultBytes);
            }
            if(nrdInput && live.save) {
                const uint64_t offset=2*imageBytes+(iteration&1)*(2*imageBytes+64);
                d.list->CopyBufferRegion(readback.Get(),imageBytes,output.Get(),offset,imageBytes);
            }
            if(preview) preview->draw(d.list.Get(),output.Get());
            if((!stereo || (!compare && iteration+1==iterations)) && (!interactive || live.readback) && !gpuSum && !copyQueue && (!gpuMean || iteration+1==extra) && (!lodSession || request.save))
                d.list->CopyBufferRegion(cudaFilm ? cudaFilm.Get() : readback.Get(),filmFence ? (filmSerial&1)*imageBytes : (sharedMean ? (nativeSlot++&1)*imageBytes : 0),output.Get(),resample && !bandShadow ? 4*imageBytes : 0,imageBytes);
            else if(gpuSum && iteration+1==extra) {
                auto sumBarrier=barrier;
                sumBarrier.Transition.pResource=sumBuffer.Get();
                d.list->ResourceBarrier(1,&sumBarrier);
                d.list->CopyBufferRegion(readback.Get(),0,sumBuffer.Get(),0,readBytes);
            }
            counterBarrier.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
            counterBarrier.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE;
            d.list->ResourceBarrier(1,&counterBarrier);
            d.list->CopyBufferRegion(counterRead.Get(),28*slot,counter.Get(),0,28);
#ifdef RT_PIX_EVENTS
            PIXEndEvent(d.list.Get());
#endif
            d.list->EndQuery(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,2);
            d.list->ResolveQueryData(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,3,ticks.Get(),24*slot);
            if(preview) {
                preview->present();
                ++displayed;
                continue;
            }
            if(extra && slot+1<submitPasses && iteration+1<extra) continue;
            if(extra) ++tailSubmits;
            double waitMs=0;
#ifdef RT_PIX_EVENTS
            PIXBeginEvent(PIX_COLOR_DEFAULT,"Queue submit and fence wait");
#endif
            d.submit(&waitMs,framePipeline ? nullptr : transfer.Get(),copies[asyncReadback ? completedImages%2 : 0].Get(),filmFence!=nullptr);
            if(filmFence) {
                check(d.queue->Signal(filmFence.Get(),++filmSerial),"signal CUDA film");
                std::cout<<"film_submitted "<<filmSerial<<std::endl;
                // Reading per-frame timestamps here would serialize both slots.
                continue;
            }
#ifdef RT_PIX_EVENTS
            PIXEndEvent();
#endif
            double wall=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-begin).count();
            tickRange.End=24*(slot+1);
            check(ticks->Map(0,&tickRange,&ptr),"Map resident timestamps");
            ts=static_cast<const uint64_t*>(ptr);
            double elapsed=1000.*double(ts[1]-ts[0])/double(frequency);
            double copyMs=1000.*double(ts[2]-ts[1])/double(frequency);
            for(int i=1;i<=slot;++i)
                elapsed+=1000.*double(ts[3*i+1]-ts[3*i])/double(frequency);
            ticks->Unmap(0,nullptr);
            if(lodSession) { lodMs+=elapsed; continue; }
            if(extra) {
                for(int i=0;i<=slot;++i) accumulatePass(i);
                gpuMs+=elapsed;
                continue;
            }
            if(wfStageCount && iteration>=0 && !compare) {
                D3D12_RANGE range{0,SIZE_T(wfStageCount)*16}; void* data=nullptr;
                check(wfTicks->Map(0,&range,&data),"Map wavefront timestamps");
                const auto* wt=static_cast<const uint64_t*>(data);
                wfStageSeries<<(wfStageSeries.tellp()>0?",":"")<<"[";
                for(UINT i=0;i<wfStageCount;++i) {
                    double ms=1000.*double(wt[2*i+1]-wt[2*i])/double(frequency);
                    wfStageMs[i].push_back(ms);
                    wfStageSeries<<(i?",":"")<<ms;
                }
                wfStageSeries<<"]";
                wfTicks->Unmap(0,nullptr);
            }
            if(spatialRis && iteration>=0) {
                D3D12_RANGE range{0,16}; void* data=nullptr;
                check(spatialTicks->Map(0,&range,&data),"Map spatial timestamps");
                const auto* t=static_cast<const uint64_t*>(data);
                spatialTimes<<(iteration?",":"")<<1000.*double(t[1]-t[0])/double(frequency);
                spatialTicks->Unmap(0,nullptr);
            }
            if(capture && iteration>=0) {
                D3D12_RANGE readRange{0,SIZE_T(imageBytes)};
                void* record=nullptr;
                check(readback->Map(0,&readRange,&record),"Map diagnostic features");
                features.write(static_cast<const char*>(record),std::streamsize(imageBytes));
                readback->Unmap(0,nullptr);
            }
            if(interactive) {
                const auto saveStart=Timer::now();
                if(live.save && !cudaFilm && (studioService || (!liveHistory && std::getenv("RT_STUDIO_RGBA_MAP")))) {
                    void* raw=nullptr;
                    D3D12_RANGE range{0,SIZE_T(imageBytes)};
                    check(readback->Map(0,&range,&raw),"Map studio frame");
                    saveStudio(argv[2],scene.width,scene.height,static_cast<const float*>(raw));
                    readback->Unmap(0,nullptr);
                } else if(live.save && !cudaFilm) {
                    std::vector<Vec> frame(size_t(scene.width)*scene.height);
                    D3D12_RANGE readRange{0,SIZE_T(imageBytes*(nrdInput?2:1))};
                    void* raw=nullptr;
                    check(readback->Map(0,&readRange,&raw),"Map interactive view");
                    auto values=static_cast<const float*>(raw);
                    for(size_t i=0;i<frame.size();++i)
                        frame[i]={values[4*i],values[4*i+1],values[4*i+2]};
                    if(nrdInput) {
                        std::ofstream file(std::string(argv[2])+".guide",std::ios::binary);
                        file.write(static_cast<const char*>(raw)+imageBytes,imageBytes);
                        if(!file) throw std::runtime_error("write NRD guides");
                    }
                    readback->Unmap(0,nullptr);
                    writePfm(argv[2],scene.width,scene.height,frame);
                }
                std::cout<<"view_done gpu_ms="<<elapsed<<" wall_ms="<<wall;
                if(studioService && studioSequence.tuneShadow) {
                    std::cout<<" shadow_fast="<<studioSequence.fastShadow(liveSample);
                    studioSequence.observeShadow(liveSample,elapsed);
                }
                if(studioService && sampleQuery && studioSequence.count==1 && strideTiming>1) {
                    D3D12_RANGE range{0,8ull*(studioQueries+1)};
                    void* mapped=nullptr;
                    check(sampleTicks->Map(0,&range,&mapped),"Studio resident stages");
                    auto t=static_cast<const uint64_t*>(mapped);
                    double ms[3]{};
                    for(unsigned i=0;i<studioQueries;++i)
                        ms[i%3]+=double(t[i+1]-t[i])*1000./frequency;
                    sampleTicks->Unmap(0,nullptr);
                    std::cout<<" intersect_ms="<<ms[0]<<" material_ms="<<ms[1]<<" shadow_ms="<<ms[2];
                }
                if(studioService) d.reportValidation();
                if(studioService) std::cout<<" copy_ms="<<copyMs<<" fence_ms="<<waitMs<<" update_bytes="<<delta.bytes
                    <<" save_ms="<<std::chrono::duration<double,std::milli>(Timer::now()-saveStart).count();
                std::cout<<std::endl;
                continue;
            }
            if(iteration>=0 && !compare)
                stages<<(iteration?",":"")<<"["<<copyMs<<","<<waitMs<<"]";
            if(iteration>=0) (compare?baseline:samples)<<(iteration?",":"")<<"["<<elapsed<<","<<wall<<"]";
        }
          }
        if(filmSerial) d.finishBatch();
        if(!lodSession) break;
        if(request.save) {
            D3D12_RANGE range{0,SIZE_T(imageBytes)};
            check(readback->Map(0,&range,&ptr),"Map LOD image");
            const auto* data=static_cast<const float*>(ptr);
            std::vector<Vec> pixels(size_t(scene.width)*scene.height);
            for(size_t i=0;i<pixels.size();++i)
                pixels[i]={data[4*i],data[4*i+1],data[4*i+2]};
            readback->Unmap(0,nullptr);
            writePfm(argv[2],scene.width,scene.height,pixels);
        }
        if(request.metric>1) {
            D3D12_RANGE range{28*SIZE_T(submitPasses),28*SIZE_T(submitPasses)+request.resultBytes};
            check(counterRead->Map(0,&range,&ptr),"Map LOD reduction");
            request.report(static_cast<const char*>(ptr)+range.Begin);
            counterRead->Unmap(0,nullptr);
        }
        request.done(lodMs);
        }
        if(lodSession) return 0;
        const int extra=batchPasses-1;
        if(preview) {
            preview->drain();
            const double seconds=std::chrono::duration<double>(Timer::now()-displayStart).count();
            std::cout<<"present_calls="<<displayed<<" seconds="<<seconds<<" present_fps="<<displayed/seconds<<std::endl;
        }
        if(interactive) return 0;
        if(capture) features.close();
        double tailMs=extra ? std::chrono::duration<double,std::milli>(Timer::now()-tailStart).count() : 0;
        size_t lastOffset=extra ? size_t((extra-1)%submitPasses)*28 : 0;
        D3D12_RANGE counterRange{lastOffset,lastOffset+28};
        check(counterRead->Map(0,&counterRange,&ptr),"Map counters");
        uint32_t counts[7]; std::memcpy(counts,static_cast<const char*>(ptr)+lastOffset,sizeof(counts)); counterRead->Unmap(0,nullptr);
        if(counts[5]) throw std::runtime_error(auditClear ? "clear segment occluded" : "volume cell traversal failed");
        if(centerMode) {
            const uint64_t expected=mixPixels*uint64_t(centerMode==2 ? 1 : 2);
            if(counts[6]!=expected) throw std::runtime_error("camera-center primary query counter mismatch");
        }
        float maxBound=0; if(!temporalRis) std::memcpy(&maxBound,&counts[4],sizeof(maxBound));
        D3D12_RANGE range{0,SIZE_T(readBytes+studioLayerBytes)}; check(readback->Map(0,&range,&ptr),"Map image");
        if(studioLayerBytes) wave_studio::saveLayers(argv[2],static_cast<const char*>(ptr)+readBytes,studioLayerBytes);
        auto data=static_cast<const float*>(ptr); std::vector<Vec> pixels(size_t(scene.width)*scene.height);
        uint64_t evaluated=0;
        if(gpuMean) for(size_t i=0;i<pixels.size();++i) {
            float count=std::abs(data[4*i+3]);
            if(!(count>=1 && count<=batchPasses)) throw std::runtime_error("invalid GPU pass count");
            evaluated+=uint64_t(count);
        }
        std::filesystem::path out(argv[2]);
        if(out.has_parent_path()) std::filesystem::create_directories(out.parent_path());
        if(transportCount) {
            std::vector<Vec> layer(pixels.size());
            for(unsigned k=0;k<transportCount;++k) {
                forReadbackPixels(layer.size(),[&](size_t i) {
                    const float* rgb=data+4*((k+1)*layer.size()+i);
                    layer[i]={rgb[0],rgb[1],rgb[2]};
                });
                writePfm(transport::layerPath(argv[2],k),scene.width,scene.height,layer);
            }
        }
        if(lightMix) {
            constexpr double maxFloat=std::numeric_limits<float>::max();
            auto valid=[&](Vec v) {
                return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z) &&
                       std::abs(v.x)<=maxFloat && std::abs(v.y)<=maxFloat && std::abs(v.z)<=maxFloat;
            };
            const size_t n=pixels.size();
            std::vector<Vec> remainder(n),environment(n),beauty(n);
            std::vector<std::vector<Vec>> layers(scene.lights.size(),std::vector<Vec>(n));
            for(size_t i=0;i<n;++i) {
                remainder[i]={data[4*i],data[4*i+1],data[4*i+2]};
                if(!valid(remainder[i])) throw std::runtime_error("non-finite Light Mix remainder");
                const float* env=data+4*((layers.size()+1)*n+i);
                environment[i]={env[0],env[1],env[2]};
                if(!valid(environment[i])) throw std::runtime_error("non-finite Light Mix environment");
                beauty[i]=remainder[i]+environment[i];
                for(size_t l=0;l<layers.size();++l) {
                    const float* src=data+4*((l+1)*n+i);
                    Vec value{src[0],src[1],src[2]};
                    if(!valid(value)) throw std::runtime_error("non-finite Light Mix layer");
                    layers[l][i]=value;
                    const auto& light=scene.primitives.at(size_t(scene.lights[l]));
                    beauty[i]=beauty[i]+value*scene.materials.at(size_t(light.material)).color;
                }
                if(!valid(beauty[i])) throw std::runtime_error("Light Mix beauty exceeds finite float32");
            }
            const std::filesystem::path dir=argv[2];
            if(!std::filesystem::create_directories(dir)) throw std::runtime_error("Light Mix output directory already exists");
            writePfm((dir/"beauty.pfm").string(),scene.width,scene.height,beauty);
            writePfm((dir/"remainder.pfm").string(),scene.width,scene.height,remainder);
            writePfm((dir/"environment.pfm").string(),scene.width,scene.height,environment);
            std::ofstream manifest(dir/"manifest.json");
            if(!manifest) throw std::runtime_error("cannot write Light Mix manifest");
            manifest<<std::setprecision(17)<<"{\n  \"format\": \"rt-light-mix-v2\",\n  \"width\": "<<scene.width
                    <<", \"height\": "<<scene.height<<", \"spp\": "<<spp<<", \"seed\": "<<seed
                    <<", \"max_depth\": "<<depth<<", \"environment_nee\": "<<(environmentNee?"true":"false")
                    <<", \"environment_uniform_share\": "<<environmentUniformShare
                    <<",\n  \"remainder\": \"remainder.pfm\",\n  \"environment\": \"environment.pfm\",\n  \"lights\": [\n";
            for(size_t l=0;l<layers.size();++l) {
                std::ostringstream filename;
                filename<<"light_"<<std::setw(4)<<std::setfill('0')<<l<<".pfm";
                writePfm((dir/filename.str()).string(),scene.width,scene.height,layers[l]);
                const int primitive=scene.lights[l];
                const auto& light=scene.primitives.at(size_t(primitive));
                const Vec original=scene.materials.at(size_t(light.material)).color;
                const std::string name=size_t(primitive)<scene.primitiveObjects.size()?scene.primitiveObjects[primitive]:"";
                manifest<<"    {\"index\": "<<l<<", \"primitive\": "<<primitive<<", \"object\": "<<jsonQuote(name)<<", \"file\": \""<<filename.str()
                        <<"\", \"rgb\": ["<<original.x<<", "<<original.y<<", "<<original.z<<"]}"
                        <<(l+1<layers.size()?",":"")<<'\n';
            }
            manifest<<"  ]\n}\n";
            if(!manifest) throw std::runtime_error("failed writing Light Mix manifest");
        } else for(unsigned frame=0;frame<frames;++frame) {
            auto values=data+frame*pixels.size()*4;
            if(gpuSum) {
                const auto* sums=static_cast<const double*>(ptr);
                for(size_t i=0;i<pixels.size();++i)
                    pixels[i]=Vec{sums[3*i],sums[3*i+1],sums[3*i+2]}/batchPasses;
            } else if(!passSum.empty()) {
                for(size_t i=0;i<pixels.size();++i) pixels[i]=passSum[i]/batchPasses;
            } else for(size_t i=0;i<pixels.size();++i) pixels[i]={values[4*i],values[4*i+1],values[4*i+2]};
            rt::StartupStage outputStage{"output"};
            const std::string outputPath=temporal ? std::string(argv[2])+std::to_string(frame)+".pfm" : std::string(argv[2]);
            if(regionOutputMode=="crop") {
                auto cropped=cropImageRegion(pixels,size_t(scene.width),size_t(scene.height),
                    size_t(regionX),size_t(regionY),size_t(regionWidth),size_t(regionHeight));
                writePfm(outputPath,regionWidth,regionHeight,cropped);
            } else writePfm(outputPath,scene.width,scene.height,pixels);
        }
        if(denoiseAov) {
            const size_t n=pixels.size();
            std::vector<Vec> albedo(n),normal(n);
            for(size_t i=0;i<n;++i) {
                const float* a=data+4*(n+i); const float* b=data+4*(2*n+i);
                albedo[i]={a[0],a[1],a[2]}; normal[i]={b[0],b[1],b[2]};
                for(double v:{albedo[i].x,albedo[i].y,albedo[i].z,normal[i].x,normal[i].y,normal[i].z})
                    if(!std::isfinite(v)) throw std::runtime_error("non-finite denoise AOV");
            }
            const std::filesystem::path prefix(denoiseAovPath);
            if(prefix.has_parent_path()) std::filesystem::create_directories(prefix.parent_path());
            if(regionOutputMode=="crop") {
                auto croppedAlbedo=cropImageRegion(albedo,size_t(scene.width),size_t(scene.height),
                    size_t(regionX),size_t(regionY),size_t(regionWidth),size_t(regionHeight));
                auto croppedNormal=cropImageRegion(normal,size_t(scene.width),size_t(scene.height),
                    size_t(regionX),size_t(regionY),size_t(regionWidth),size_t(regionHeight));
                writePfm(denoiseAovPath+".albedo.pfm",regionWidth,regionHeight,croppedAlbedo);
                writePfm(denoiseAovPath+".normal.pfm",regionWidth,regionHeight,croppedNormal);
            } else {
                writePfm(denoiseAovPath+".albedo.pfm",scene.width,scene.height,albedo);
                writePfm(denoiseAovPath+".normal.pfm",scene.width,scene.height,normal);
            }
        }
        if(emissionAov) {
            const size_t n=pixels.size();
            std::vector<float> emission(n*3);
            for(size_t i=0;i<n;++i) for(size_t c=0;c<3;++c) {
                float value=data[4*(3*n+i)+c];
                if(!std::isfinite(value) || value<0) throw std::runtime_error("invalid emission AOV");
                emission[3*i+c]=value;
            }
            const std::filesystem::path path(emissionAovPath);
            if(path.has_parent_path()) std::filesystem::create_directories(path.parent_path());
            // DXR is Windows-only; little-endian RGB float32, top-down,
            // matches the existing CPU --emission-aov output contract.
            std::ofstream out(path,std::ios::binary);
            if(!out) throw std::runtime_error("cannot open emission AOV");
            out.write(reinterpret_cast<const char*>(emission.data()),std::streamsize(emission.size()*sizeof(float)));
            if(!out) throw std::runtime_error("failed writing emission AOV");
        }
        for(unsigned j=0;j<(spectralPair ? 1u : spectrum.count);++j) {
            auto values=data+(j+1)*pixels.size()*4;
            for(size_t i=0;i<pixels.size();++i) pixels[i]={values[4*i],values[4*i+1],values[4*i+2]};
            auto path=spectralPair ? std::string(argv[2])+".second.pfm" : spectrum.outputPath(argv[2],j);
            writePfm(path,scene.width,scene.height,pixels);
        }
        if(wavefrontPrimary || probe==5 || probe==6 || probe==7 || probe==8 || probe==9 || probe==10) {
            std::ofstream aov(std::string(argv[2])+".aov.raw",std::ios::binary);
            aov.exceptions(std::ios::failbit|std::ios::badbit);
            if(probe==7 && regionOutputMode=="crop") {
                const auto* raw=reinterpret_cast<const char*>(data+pixels.size()*4);
                constexpr size_t bytesPerFloat4=16;
                const size_t canvasPixels=pixels.size();
                for(size_t plane=0;plane<4;++plane) {
                    for(int row=0;row<regionHeight;++row) {
                        const size_t first=(plane*canvasPixels+size_t(regionY+row)*size_t(scene.width)+
                                            size_t(regionX))*bytesPerFloat4;
                        aov.write(raw+first,std::streamsize(size_t(regionWidth)*bytesPerFloat4));
                    }
                }
            } else if(probe==7) aov.write(reinterpret_cast<const char*>(data+pixels.size()*4),std::streamsize(pixels.size()*64));
            else aov.write(reinterpret_cast<const char*>(data),std::streamsize(imageBytes));
            if(probe==7) {
                std::vector<uint32_t> primitiveIds(pixels.size(),UINT32_MAX),materialIds(pixels.size(),UINT32_MAX);
                const float* guide=data+20*pixels.size();
                for(size_t i=0;i<pixels.size();++i) {
                    const uint32_t internal=readFloatBits(guide+4*i);
                    const uint32_t material=readFloatBits(guide+4*i+1);
                    if(internal==UINT32_MAX) {
                        if(material!=UINT32_MAX) throw std::runtime_error("DXR ID AOV has material without a primary hit");
                        continue;
                    }
                    uint32_t source=UINT32_MAX;
                    if(internal&0x80000000u) {
                        const uint32_t sphere=internal&0x7fffffffu;
                        if(sphere>=sphereSourcePrimitives.size()) throw std::runtime_error("DXR sphere ID AOV is out of range");
                        source=sphereSourcePrimitives[sphere];
                    } else {
                        if(internal>=quadSourcePrimitives.size()) throw std::runtime_error("DXR quad ID AOV is out of range");
                        source=quadSourcePrimitives[internal];
                    }
                    if(material>=scene.materials.size()) throw std::runtime_error("DXR material ID AOV is out of range");
                    primitiveIds[i]=source;
                    materialIds[i]=material;
                }
                if(regionOutputMode=="crop") {
                    primitiveIds=cropImageRegion(primitiveIds,size_t(scene.width),size_t(scene.height),
                        size_t(regionX),size_t(regionY),size_t(regionWidth),size_t(regionHeight));
                    materialIds=cropImageRegion(materialIds,size_t(scene.width),size_t(scene.height),
                        size_t(regionX),size_t(regionY),size_t(regionWidth),size_t(regionHeight));
                }
                writeIdsLittleEndian(std::string(argv[2])+".primitive.u32le",primitiveIds);
                writeIdsLittleEndian(std::string(argv[2])+".material.u32le",materialIds);
            }
        }
        unsigned reused=0;
        if(mode && !capture) {
            std::ofstream mask(std::string(argv[2])+".mask",std::ios::binary);
            for(size_t i=0;i<pixels.size();++i) {
                bool hit=data[4*i+3]==2; reused+=hit; mask.put(hit?1:0);
            }
        }
        readback->Unmap(0,nullptr);
        std::ofstream stats(lightMix ? (std::filesystem::path(argv[2])/"render.json").string() : std::string(argv[2])+".json");
        stats<<std::setprecision(9)<<"{\n  \"backend\": \""<<(wavefrontIndirect?"DXR wavefront depth-3 indirect terminal emission":wavefrontTransportTwoBounce?"DXR wavefront depth-3 terminal emission":wavefrontTransport?"DXR wavefront two-bounce emission transport":wavefrontBounce?"DXR wavefront two-bounce mirror probe":wavefrontCompact?"DXR wavefront compact primary AOV":wavefrontPrimary?"DXR wavefront primary AOV":ommAlpha?"DXR 1.2 OMM alpha cutout":ommDemo?"DXR 1.2 OMM demo":alphaCutout?"DXR alpha-cutout baseline":raygen?(ser?"DXR 1.2 SER":"DXR 1.2 raygen"):(clustered?"DXR 2.0 clustered":ptlas?"DXR 2.0 PTLAS":"DXR 1.1 inline"))<<"\", \"adapter\": \""<<d.adapterName
             <<"\", \"raytracing_tier\": \""<<tierLabel(d.raytracingTier)
             <<"\", \"requested_tier\": \""<<(requiredTier?tierLabel(requiredTier):"none")
             <<"\", \"preview_runtime\": "<<(previewRuntime?"true":"false")
             <<", \"experimental_features_enabled\": "<<(previewFeaturesEnabled?"true":"false")
             <<", \"clusters_ptlas_supported\": "<<(clustersPtlasSupported?"true":"false")
             <<", \"clustered_backend_selected\": "<<(clustered?"true":"false");
        if(regionEnabled) stats<<", \"region\": {\"x\": "<<regionX<<", \"y\": "<<regionY<<", \"width\": "<<regionWidth<<", \"height\": "<<regionHeight<<"}";
        if(regionOutputMode=="crop") stats<<", \"width\": "<<regionWidth<<", \"height\": "<<regionHeight
            <<", \"region_output\": \"crop\""
            <<", \"canvas_width\": "<<scene.width<<", \"canvas_height\": "<<scene.height;
        stats<<", \"primitive_count\": "<<scene.primitives.size()
             <<(objectRuns ? ", \"primitive_object_runs\": [" : ", \"primitive_objects\": [");
        auto objectName=[&](size_t id)->std::string_view {
            return id<scene.primitiveObjects.size() ? std::string_view(scene.primitiveObjects[id]) : std::string_view{};
        };
        for(size_t i=0;i<scene.primitives.size();++i) {
            if(!objectRuns && objectName(i).empty()) {
                // Preserve the per-primitive array and its exact separators.
                // Avoid millions of formatted writes for unnamed OBJ faces.
                static const std::string blanks=[] {
                    std::string block;
                    for(int n=0;n<4096;++n) block+=", \"\"";
                    return block;
                }();
                size_t end=i+1;
                while(end<scene.primitives.size() && end-i<4096 &&
                      (end>=scene.primitiveObjects.size() || scene.primitiveObjects[end].empty())) ++end;
                const size_t skip=i==0 ? 2 : 0;
                stats.write(blanks.data()+skip,std::streamsize(4*(end-i)-skip));
                i=end-1;
                continue;
            }
            if(i) stats<<", ";
            const auto name=objectName(i);
            if(objectRuns) {
                size_t end=i+1;
                while(end<scene.primitives.size() && objectName(end)==name) ++end;
                stats<<'['<<end-i<<',';
                i=end-1;
            }
            stats<<'"';
            for(unsigned char c:name) {
                switch(c) {
                case '"': stats<<"\\\""; break;
                case '\\': stats<<"\\\\"; break;
                case '\n': stats<<"\\n"; break;
                case '\r': stats<<"\\r"; break;
                case '\t': stats<<"\\t"; break;
                default:
                    if(c<0x20) { static constexpr char hex[]="0123456789abcdef"; stats<<"\\u00"<<hex[c>>4]<<hex[c&15]; }
                    else stats<<static_cast<char>(c);
                }
            }
            stats<<'"';
            if(objectRuns) stats<<']';
        }
        stats<<"]";
        if(probe==7) {
            stats<<", \"width\": "<<(regionOutputMode=="crop"?regionWidth:scene.width)
                 <<", \"height\": "<<(regionOutputMode=="crop"?regionHeight:scene.height)
                 <<", \"miss_id\": 4294967295, \"id_format\": \"uint32 little-endian, headerless, row-major top-to-bottom\""
                 <<", \"primitive_materials\": [";
            for(size_t i=0;i<scene.primitives.size();++i) stats<<(i?", ":"")<<scene.primitives[i].material;
            stats<<"], \"materials\": [";
            for(size_t i=0;i<scene.materialNames.size();++i) stats<<(i?", ":"")<<jsonQuote(scene.materialNames[i]);
            stats<<"], \"files\": {\"primitive_id\": \"<prefix>.primitive.u32le\", \"material_id\": \"<prefix>.material.u32le\"}";
        }
        if(centerMode) stats<<", \"camera_center\": true, \"center_hit_reused\": "<<(centerMode==2?"true":"false")
                            <<", \"primary_intersection_queries\": "<<counts[6];
        stats<<", \"variable_spp\": "<<(!pixelBudget.empty()?"true":"false")<<", \"spp\": "<<spp<<", \"strata_requested\": "<<((cameraFlags&256u)?"true":"false")
             <<", \"camera_sampler\": \"" <<(centerMode?"center":cameraName(temporal?512:cameraFlags,spp))<<"\""
             <<", \"light_shadow_linking\": "<<(scene.hasLinks()?"true":"false")
             <<", \"light_mix\": "<<(lightMix?"true":"false")
             <<", \"environment_nee\": "<<(environmentNee?"true":"false")
             <<", \"environment_uniform_share\": "<<std::setprecision(17)<<environmentUniformShare<<std::setprecision(9)
             <<", \"environment_cdf_bytes\": "<<(uint64_t(environmentCount)*sizeof(float))
             <<", \"stochastic_albedo\": "<<(stochasticAlbedo?"true":"false")
             <<", \"stochastic_normal\": "<<(stochasticNormal?"true":"false")
             <<", \"seed\": "<<seed<<", \"max_depth\": "<<depth<<scene.spectral.jsonFields()<<spectrum.jsonFields()
             <<", \"probe_effective_spp\": "<<((wavefrontPrimary || probe==5 || probe==6 || probe==8 || probe==9 || probe==10)?1:spp)
             <<", \"sphere_projection\": "<<(sphereProjection?"true":"false")
             <<", \"compact_mesh\": "<<(compactMesh?"true":"false")<<", \"trace_mesh\": "<<(traceMesh?"true":"false")<<", \"triangle_blas_policy\": \""<<(meshPolicy && !traceMesh?"memory":blasPolicy)<<"\""
             <<", \"compact_faces\": "<<(compactFaces?"true":"false")<<", \"index_vertices\": "<<(indexVertices?"true":"false")
             <<", \"face_records\": "<<quads.size()<<", \"input_triangles\": "<<faces.triangles()
             <<", \"input_vertices\": "<<vertices.size()/3<<", \"vertex_bytes\": "<<vertices.size()*sizeof(float)
             <<", \"index_bytes\": "<<faces.indexBytes()<<", \"scene_load_ms\": "<<sceneLoadMs
             <<", \"cloth_slot_bytes\": "<<clothSlotBytes
             <<", \"geometry_ms\": "<<geometryMs
             <<", \"triangle_blas_alloc_bytes\": "<<triangleBlasBytes<<", \"triangle_upload_ms\": "<<triangleUploadMs
             <<", \"sphere_blas_alloc_bytes\": "<<sphereBlasBytes<<", \"blas_policy\": \""<<blasPolicy<<"\""
             <<", \"span\": "<<span<<", \"ggx_fits\": ["<<fits.str()<<"]"<<", \"sorted\": "<<(morton?"true":"false")
             <<", \"morton_ms\": "<<sortingMs
             <<", \"view_empty\": "<<viewEmpty<<", \"empty_bricks\": "<<med.emptyBricks
             <<", \"uniform_volume_shader\": "<<(uniformVolume?"true":"false")
             <<", \"grid\": "<<(!grid.empty()?"true":"false")<<", \"homogeneous_medium\": "<<(med.enabled && grid.empty()?"true":"false")<<", \"grid_skip\": "<<(!grid.empty() && !flat?"true":"false")
             <<", \"ptlas\": "<<(ptlas?"true":"false")<<", \"sphere_dx\": "<<shift
             <<", \"instances\": "<<instances.size()<<", \"changed\": "<<changes.size()
             <<", \"spread\": "<<(spread?"true":"false")<<", \"partitions_touched\": "<<partitionsTouched
             <<", \"gpu_update_ms\": "<<(move?updateMs:0)
             <<", \"sequence_repeats\": "<<repeats<<", \"ranks\": ["<<ranks.str()<<"], \"prior_paths\": ["<<priors.str()<<"]"
             <<", \"history_reserved_bytes\": "<<(uint64_t(capacity)*16+(mode?4*channels:0))*scene.width*scene.height
             <<", \"gpu_tiles\": "<<(gpuTiles?"true":"false")<<", \"gpu_tile_bytes\": "<<tileBytes
             <<", \"indirect_tiles\": "<<(tileBudget?"true":"false")
             <<", \"albedo_budget\": "<<(albedoBudget?"true":"false")
             <<", \"shadow_tiles\": "<<(shadowTiles?"true":"false")<<", \"quarter_indirect\": "<<(quarterIndirect?"true":"false")
             <<", \"cost_shadow_tau\": "<<(costShadow ? costShadowTau : 0.f)
             <<", \"coherent_pairs\": "<<(coherentPairs?"true":"false")<<", \"cost_shadow\": "<<(costShadow?"true":"false")<<", \"half_indirect\": "<<(halfIndirect?"true":"false")<<", \"rr_depth\": "<<rr<<", \"light_sampling\": \""<<emitter<<"\", \"light_tree_ms\": "<<treeMs
             <<", \"ris_candidates\": "<<risCandidates
             <<", \"spatial_ris\": "<<(spatialRis && !temporalRis?"true":"false")<<", \"spatial_record_bytes\": "<<spatialBytes
             <<", \"temporal_ris\": "<<(temporalRis?"true":"false")<<", \"ris_camera_shift\": "<<risCameraShift
             <<", \"previous_light_scale\": "<<previousLightScale
             <<", \"previous_light_index\": "<<previousLightIndex
             <<", \"previous_light_geometry_changed\": "<<(previousLightGeometryChanged?"true":"false")
             <<", \"previous_sphere_shift\": "<<previousSphereShift
             <<", \"reproject_moving_sphere\": "<<(reprojectMovingSphere?"true":"false")
             <<", \"previous_as_bytes\": "<<previousAsBytes
             <<", \"gpu_previous_as_ms\": "<<(previousTlas?updateMs:0)
             <<", \"history_moving_rejected\": "<<(temporalRis?counts[2]:0)
             <<", \"history_moving_accepted\": "<<(temporalRis?counts[4]:0)
             <<", \"history_primitive_mismatch\": "<<(temporalRis?counts[3]:0)
            <<", \"history_record_bytes\": "<<(temporalRis && !invalidateTemporalHistory?spatialBytes:0)
             <<", \"history_accepted\": "<<(temporalRis?counts[0]:0)<<", \"history_rejected\": "<<(temporalRis?counts[1]:0)
             <<", \"ris_neighbors\": \""<<risNeighbors<<"\""
             <<", \"spatial_merge_ms\": ["<<spatialTimes.str()<<"]"
             <<", \"checker_mode\": \""<<(checkerMode==2 ? "cone" : checkerMode==1 ? "fixed" : "off")<<"\", \"checker_mip_bytes\": "<<(checkerMode ? 349524 : 0)
             <<", \"alpha_cutout_mode\": \""<<(ommAlpha?"omm":alphaCutout?"texture":"off")<<"\", \"omm_demo\": "<<(ommDemo?"true":"false")<<", \"omm_array_resource_width_bytes\": "<<ommArrayBytes
             <<", \"ray_lod_level\": "<<rayLod
             <<", \"detail_lod_flags\": "<<detailLod
             <<", \"transport_policy\": "<<(transportPolicy?"true":"false")
             <<", \"projected_shadows\": "<<(projectedShadows?"true":"false")
             <<", \"local_cloth_shader\": "<<(localCloth?"true":"false")
             <<", \"path_flags\": "<<pathFlags<<", \"path_wave\": "<<(pathWave?"true":"false")<<", \"path_wave_forced_sort\": "<<(forceBins?"true":"false")
             <<", \"material_wavefront\": "<<(materialWave?"true":"false")<<", \"material_ser\": "<<(materialSer?"true":"false")
             <<", \"scene_features\": "<<sceneFeatures.flags<<", \"scene_profile\": \""<<profile<<"\""
             <<", \"static_no_stats\": "<<(staticNoStats?"true":"false")<<", \"ablate_no_shadow_traversal\": "<<(noShadowTraversal?"true":"false")<<", \"sample_lanes\": "<<sampleLanes<<", \"specialized\": "<<(fast?"true":"false")<<", \"shader_bytes\": "<<shader.size()
             <<", \"wavefront_primary\": "<<(wavefrontPrimary?"true":"false")<<", \"wavefront_ray_bytes\": "<<(wavefrontPrimary?wavefrontRayBytes:0)
             <<", \"wavefront_generate_shader_bytes\": "<<(wavefrontPrimary?shader.size():0)<<", \"wavefront_intersect_shader_bytes\": "<<wavefrontTraceShaderBytes
             <<", \"wavefront_bounce\": "<<(wavefrontBounce?"true":"false")<<", \"wavefront_transport\": "<<(wavefrontTransport?"true":"false")<<", \"wavefront_transport_grouped\": "<<(wavefrontTransportGrouped?"true":"false")<<", \"wavefront_transport_2bounce\": "<<(wavefrontTransportTwoBounce?"true":"false")<<", \"wavefront_stages\": "<<(wavefrontTransportTwoBounce?4:(wavefrontCompact || wavefrontBounce || wavefrontTransport)?3:wavefrontPrimary?2:0)<<", \"wavefront_queue_capacity_rays\": "<<(wavefrontPrimary?uint64_t(scene.width)*scene.height:0)<<", \"wavefront_queue_record_bytes\": "<<wavefrontQueueRecordBytes<<", \"wavefront_queue_compacted\": "<<((wavefrontCompact || wavefrontBounce || wavefrontTransport)?"true":"false")<<", \"wavefront_queue_bytes\": "<<wavefrontQueueBytes<<", \"wavefront_queue_count\": "<<((wavefrontCompact || wavefrontBounce || wavefrontTransport)?counts[0]:0)<<", \"wavefront_queue_count_secondary\": "<<(wavefrontTransportTwoBounce?counts[1]:0)
             <<", \"wavefront_stage_names\": ["<<(wavefrontTransportTwoBounce?"\"generate\",\"intersect\",\"shade\",\"secondary\"":(wavefrontCompact||wavefrontBounce||wavefrontTransport)?"\"generate\",\"intersect\",\"shade\"":wavefrontPrimary?"\"generate\",\"intersect\"":"")<<"]"
             <<", \"wavefront_stage_dispatch_ms\": [";
        for(UINT i=0;i<wfStageCount;++i) {
            std::vector<double> v=wfStageMs[i];
            std::sort(v.begin(),v.end());
            double med=v.empty()?0.0:(v.size()%2?v[v.size()/2]:(v[v.size()/2-1]+v[v.size()/2])*0.5);
            stats<<(i?",":"")<<med;
        }
        stats<<"], \"wavefront_stage_dispatch_samples_ms\": ["<<wfStageSeries.str()<<"]"
             <<", \"probe\": "<<probe<<", \"probe_base\": "<<probeBase
             <<", \"formula\": "<<formula<<", \"paired_transport\": \""<<pairedTransport<<"\", \"path_mode\": \""<<pathMode<<"\", \"policy_us\": "<<policyUs
             <<", \"pipeline_cache\": \""<<cacheEntry.status<<"\", \"pipeline_cache_bytes\": "<<cacheEntry.bytes
             <<", \"path_sobol\": "<<(pathSobol?"true":"false")<<", \"pso_ms\": "<<psoMs
             <<", \"strata_shadow\": "<<strataShadow<<", \"digit_shift\": "<<digitShift<<", \"prefix_depth\": "<<prefixDepth<<", \"terminal_nee\": "<<terminalNee
             <<", \"device_light_bytes\": "<<(deviceLights ? packedLights.size()*4 : 0)
             <<", \"clear_bytes\": "<<(segmentStart ? 4*(cvStart-segmentStart) : 0)<<", \"clear_ms\": "<<segmentMs
             <<", \"cv_partial\": "<<cvPartial<<", \"cv_tree_bytes\": "<<cvTreeBytes<<", \"cv_boxes\": "<<cvStats.boxTests
             <<", \"cv_prims\": "<<cvStats.primitiveTests
             <<", \"cv_probes\": "<<cvProbes<<", \"cv_pixels\": "<<cvCount<<", \"cv_ms\": "<<cvMs
             <<", \"cv_bytes\": "<<(emitterCV ? (packedLights.size()-cvStart)*4 : 0)
             <<", \"grid_scale\": "<<gridFactor<<", \"grid_fit\": "<<gridFit<<", \"emitter_grid_bytes\": "<<(scene.emitterCdf.empty()?0:(6+scene.emitterCdf.size())*4)
             <<", \"light_tree_bytes\": "<<scene.lightTree.size()*48
             <<", \"copy_wait_ms\": ["<<stages.str()<<"], \"image_bytes\": "<<imageBytes
             <<", \"cloth_rear_bounded_faces\": "<<std::count_if(scene.clothRearMM.begin(),scene.clothRearMM.end(),[](uint8_t x){return x!=0;})
             <<", \"cloth_rear_table_bytes\": "<<(clothBase ? (profileData.size()-clothBase)*4 : 0)
             <<", \"cloth_walk_cache_hit\": "<<(scene.clothWalkCacheHit?"true":"false")
             <<", \"cloth_walk_auto\": "<<(scene.autoClothWalk?"true":"false")
             <<", \"cloth_walk_edges\": "<<scene.clothWalkEdges<<", \"cloth_rear_cache_hit\": "<<(scene.clothRearCacheHit?"true":"false")
             <<", \"batch_tail_submissions\": "<<tailSubmits<<", \"batch_tail_ms\": "<<tailMs
             <<", \"submit_passes\": "<<submitPasses
             <<", \"firefly_resample\": "<<(resample?"true":"false")
             <<", \"adaptive_denoise\": "<<(adaptiveDenoise?"true":"false")
             <<", \"split_denoise\": "<<(splitDenoise?"true":"false")
             <<", \"feedback_denoise\": "<<(feedbackDenoise?"true":"false")
             <<", \"iterative_denoise\": "<<(iterativeDenoise?"true":"false")
             <<", \"band_shadow\": "<<(bandShadow?"true":"false")<<", \"previous_camera\": "<<(previousCamera?"true":"false")
             <<", \"shared_shadow\": "<<(sharedShadow?"true":"false")
             <<", \"shadow_cv\": "<<(shadowCV?"true":"false")
             <<", \"paired_rr\": "<<(pairedRR?"true":"false")
             <<", \"detail_denoise\": "<<(detailDenoise?"true":"false")
             <<", \"variance_guard\": "<<(varianceGuard?"true":"false")
             <<", \"compact_active\": "<<(compactActive?"true":"false")
             <<", \"gpu_mean\": "<<(gpuMean?"true":"false")
             <<", \"adaptive_error\": "<<adaptiveError<<", \"evaluated_pixel_passes\": "<<evaluated
             <<", \"gpu_sum\": "<<(gpuSum?"true":"false")
             <<", \"local_scene\": "<<localScene
             <<", \"device_start\": \""<<(overlapTail?"tail":lateInit?"after-load":pipelineSetup?"early":"standard")<<"\""
             <<", \"contiguous_as\": "<<(contiguousAS?"true":"false")
             <<", \"pipeline_setup\": "<<(pipelineSetup?"true":"false")
             <<", \"frame_pipeline\": "<<(framePipeline?"true":"false")
             <<", \"copy_queue\": "<<(copyQueue?"true":"false")
             <<", \"async_readback\": "<<(asyncReadback?"true":"false")
#ifdef RT_PARALLEL_READBACK
             <<", \"tbb_readback\": true"
#else
             <<", \"tbb_readback\": false"
#endif
             <<", \"batch_readback_bytes\": "<<(batchPasses>1 ? ((gpuSum || gpuMean) ? readBytes : imageBytes*batchPasses) : 0)
             <<", \"batch_shadow_rays\": "<<batchTotals[0]<<", \"batch_zero_skipped\": "<<batchTotals[1]
             <<", \"batch_bounded_skipped\": "<<batchTotals[2]<<", \"batch_bounce_rays\": "<<batchTotals[3]
             <<", \"batch_totals_valid\": "<<(batchPasses>1 && collect?"true":"false")
             <<", \"batch_passes\": "<<batchPasses<<", \"counters_last_pass_only\": "<<(batchPasses>1?"true":"false")
             <<", \"gpu_dispatch_ms\": "<<gpuMs<<", \"resident_ms\": ["<<samples.str()<<"], \"baseline_ms\": ["<<baseline.str()<<"], \"reused\": "<<reused<<", \"gpu_as_build_ms\": "<<asMs
#ifdef RT_AGILITY_PREVIEW
             <<", \"packet_variant\": \""<<packetVariant<<"\""
             <<", \"blocker_policy\": "<<blockerPolicy<<", \"glass_fit\": "<<glassFit
             <<", \"material_order\": "<<materialOrder
             <<", \"clas_filter_ms\": ["<<clasFilters.str()<<"], \"clas_order\": "<<clasOrder
             <<", \"clas_stf\": "<<clasStf<<", \"clas_atrous\": "<<clasAtrous
             <<", \"clas_wall_ms\": "<<clasWallMs
             <<", \"clas_triangles\": "<<clasTriangles
             <<", \"clas_update_ms\": ["<<clasUpdates.str()<<"]"
             <<", \"clas_combo_auto\": "<<comboAuto<<", \"object_positions\": "<<objectPositions
             <<", \"cluster_templates\": "<<(useClusterTemplates?"true":"false")
             <<", \"gpu_cluster_args\": "<<(gpuClusterArgs || useClusterTemplates?"true":"false")
             <<", \"partition_bytes\": "<<partitionBytes<<", \"update_bytes\": "<<updateBytes
             <<", \"vertex_cache_hit\": "<<clusterStats.mixed.cache.hit<<", \"vertex_cache_written\": "<<clusterStats.mixed.cache.written
             <<", \"gpu_classify_ms\": "<<clusterStats.mixed.gpu.classifyMs
             <<", \"device_clas\": "<<deviceClas
             <<", \"mixed_clusters\": "<<(deviceClas ? -1 : int(clusterStats.mixed.compactCount))
             <<", \"packed_bytes\": "<<packedBytes<<", \"relocation_bytes\": "<<relocationBytes
             <<", \"cluster_count\": "<<clusterStats.count<<", \"clas_alloc_bytes\": "<<clusterStats.clasBytes
             <<", \"cluster_blas_alloc_bytes\": "<<clusterStats.blasBytes<<", \"cluster_scratch_alloc_bytes\": "<<clusterStats.scratchBytes
#endif
             <<", \"direct_budget\": "<<budget<<", \"shadow_roulette\": "<<roulette
             <<", \"direct_bound\": "<<bound<<", \"eager_shadows\": "<<(eager?"true":"false")
             <<", \"stats_enabled\": "<<(collect?"true":"false")<<", \"wave_stats\": "<<(wave?"true":"false")
             <<",\n  \"shadow_rays\": "<<(temporalRis?0:counts[0])
             <<", \"zero_skipped\": "<<(temporalRis?0:counts[1])<<", \"bounded_skipped\": "<<(temporalRis?0:counts[2])
             <<", \"bounce_rays\": "<<(temporalRis?0:counts[3])<<", \"max_pixel_omitted_bound\": "<<maxBound<<"\n}\n";
        std::cout<<"adapter="<<d.adapterName<<" raytracing_tier="<<tierLabel(d.raytracingTier)
                 <<" requested_tier="<<(requiredTier?tierLabel(requiredTier):"none")
                 <<" preview_runtime="<<(previewRuntime?1:0)
                 <<" preview_features_enabled="<<(previewFeaturesEnabled?1:0)
                 <<" clusters_ptlas_supported="<<(clustersPtlasSupported?1:0)
                 <<" gpu_dispatch_ms="<<gpuMs<<" gpu_as_build_ms="<<asMs<<" reused="<<reused<<"\n";
    } catch(const std::exception& e) { std::cerr<<e.what()<<"\n"; return 1; }
}
