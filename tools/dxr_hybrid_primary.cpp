#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <wrl/client.h>

#include "rt.hpp"

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

using Microsoft::WRL::ComPtr;
using namespace rt;

namespace {
constexpr uint32_t missId=UINT32_MAX;
constexpr uint32_t encodedMiss=0;
constexpr uint32_t edgeId=UINT32_MAX-1;
constexpr uint32_t encodedEdge=UINT32_MAX;

void check(HRESULT hr,const char* action) {
    if(FAILED(hr)) throw std::runtime_error(std::string(action)+" failed: "+std::to_string(uint32_t(hr)));
}

std::vector<uint8_t> readBytes(const std::string& path) {
    std::ifstream in(path,std::ios::binary|std::ios::ate);
    if(!in) throw std::runtime_error("cannot open shader: "+path);
    auto size=in.tellg();
    if(size<=0) throw std::runtime_error("empty shader: "+path);
    std::vector<uint8_t> bytes(static_cast<size_t>(size));
    in.seekg(0); in.read(reinterpret_cast<char*>(bytes.data()),size);
    if(!in) throw std::runtime_error("failed reading shader: "+path);
    return bytes;
}

struct Device {
    ComPtr<ID3D12Device5> device;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12GraphicsCommandList4> list;
    ComPtr<ID3D12Fence> fence;
    HANDLE event=nullptr;
    uint64_t fenceValue=0;
    std::string adapterName;
    ~Device() { if(event) CloseHandle(event); }

    Device() {
        ComPtr<IDXGIFactory6> factory;
        check(CreateDXGIFactory2(0,IID_PPV_ARGS(&factory)),"CreateDXGIFactory2");
        for(UINT i=0;;++i) {
            ComPtr<IDXGIAdapter1> adapter;
            if(factory->EnumAdapterByGpuPreference(i,DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE,
                IID_PPV_ARGS(&adapter))==DXGI_ERROR_NOT_FOUND) break;
            DXGI_ADAPTER_DESC1 desc{}; check(adapter->GetDesc1(&desc),"GetDesc1");
            if(desc.Flags&DXGI_ADAPTER_FLAG_SOFTWARE) continue;
            ComPtr<ID3D12Device5> candidate;
            if(FAILED(D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_12_1,IID_PPV_ARGS(&candidate)))) continue;
            D3D12_FEATURE_DATA_D3D12_OPTIONS5 options{};
            if(FAILED(candidate->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS5,&options,sizeof(options))) ||
               options.RaytracingTier<D3D12_RAYTRACING_TIER_1_1) continue;
            device=candidate;
            int n=WideCharToMultiByte(CP_UTF8,0,desc.Description,-1,nullptr,0,nullptr,nullptr);
            std::vector<char> name(std::max(1,n));
            if(n>1) WideCharToMultiByte(CP_UTF8,0,desc.Description,-1,name.data(),n,nullptr,nullptr);
            adapterName=n>1 ? name.data() : "DXR adapter";
            break;
        }
        if(!device) throw std::runtime_error("no hardware adapter with DXR tier 1.1");
        D3D12_COMMAND_QUEUE_DESC q{}; q.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;
        check(device->CreateCommandQueue(&q,IID_PPV_ARGS(&queue)),"CreateCommandQueue");
        check(device->CreateCommandAllocator(q.Type,IID_PPV_ARGS(&allocator)),"CreateCommandAllocator");
        ComPtr<ID3D12GraphicsCommandList> base;
        check(device->CreateCommandList(0,q.Type,allocator.Get(),nullptr,IID_PPV_ARGS(&base)),"CreateCommandList");
        check(base.As(&list),"Query ID3D12GraphicsCommandList4");
        check(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"CreateFence");
        event=CreateEventW(nullptr,FALSE,FALSE,nullptr);
        if(!event) throw std::runtime_error("CreateEvent failed");
    }

    ComPtr<ID3D12Resource> buffer(uint64_t bytes,D3D12_HEAP_TYPE heap,
        D3D12_RESOURCE_STATES state,D3D12_RESOURCE_FLAGS flags=D3D12_RESOURCE_FLAG_NONE) {
        D3D12_HEAP_PROPERTIES hp{}; hp.Type=heap; hp.CreationNodeMask=hp.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC desc{}; desc.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;
        desc.Width=std::max<uint64_t>(bytes,4); desc.Height=1; desc.DepthOrArraySize=1; desc.MipLevels=1;
        desc.SampleDesc.Count=1; desc.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR; desc.Flags=flags;
        ComPtr<ID3D12Resource> out;
        check(device->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&desc,state,nullptr,IID_PPV_ARGS(&out)),
              "Create buffer");
        return out;
    }

    void buildAS(const D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS& inputs,
                 ComPtr<ID3D12Resource>& result,ComPtr<ID3D12Resource>& scratch) {
        D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO info{};
        device->GetRaytracingAccelerationStructurePrebuildInfo(&inputs,&info);
        if(!info.ResultDataMaxSizeInBytes || !info.ScratchDataSizeInBytes)
            throw std::runtime_error("invalid DXR acceleration structure size");
        result=buffer(info.ResultDataMaxSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,
                      D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        scratch=buffer(info.ScratchDataSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,
                       D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_DESC build{};
        build.Inputs=inputs; build.DestAccelerationStructureData=result->GetGPUVirtualAddress();
        build.ScratchAccelerationStructureData=scratch->GetGPUVirtualAddress();
        list->BuildRaytracingAccelerationStructure(&build,0,nullptr);
        D3D12_RESOURCE_BARRIER barrier{}; barrier.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;
        barrier.UAV.pResource=result.Get(); list->ResourceBarrier(1,&barrier);
    }

    void submit() {
        check(list->Close(),"Close command list");
        ID3D12CommandList* lists[]={list.Get()}; queue->ExecuteCommandLists(1,lists);
        check(queue->Signal(fence.Get(),++fenceValue),"Signal fence");
        check(fence->SetEventOnCompletion(fenceValue,event),"SetEventOnCompletion");
        if(WaitForSingleObject(event,120000)!=WAIT_OBJECT_0) {
            check(device->GetDeviceRemovedReason(),"Device removed");
            throw std::runtime_error("GPU wait timed out");
        }
    }
};

struct Vertex {
    float p[3]; uint32_t primitive,material;
    float geometricNormal[3],shadingNormal[3],uv[2];
    float paramP[3],paramU[3],paramV[3],uv0[2],uvU[2],uvV[2],normal0[3],normalU[3],normalV[3];
};
struct alignas(16) TriangleInfo {
    uint32_t ids[4]; float normal[4],a[4],b[4],c[4]; uint32_t neighbors[4];
    float shading[3][4],uv[3][4];
};
struct alignas(16) MaterialData {
    float color[4]; uint32_t kind,textureLayer,textureEnabled,pad;
    float uvTransform[4];
};
struct alignas(16) LightData { float positionArea[4],normal[4],emission[4]; uint32_t ids[4]; };
struct alignas(16) ShadowRecord {
    uint32_t lightPrimitive,sourcePrimitive,visible,blockerPrimitive;
    float blockerT; uint32_t pad[3];
};
struct alignas(16) GBufferRecord {
    uint32_t primitive,material,edge,planeFallback;
    float positionDistance[4],geometricNormal[4],shadingNormal[4],uv[4];
};
static_assert(sizeof(TriangleInfo)==192 && sizeof(Vertex)==148 && sizeof(MaterialData)==48 &&
              sizeof(LightData)==64 && sizeof(ShadowRecord)==32 && sizeof(GBufferRecord)==80);
struct alignas(16) CameraConstants {
    float eye[4],forward[4],right[4],up[4],projection[4],screen[4];
};
static_assert(sizeof(CameraConstants)==96);
struct alignas(16) ShadowConstants {
    float eye[4],forward[4],right[4],up[4],projection[4];
    uint32_t meta[4];
};
static_assert(sizeof(ShadowConstants)==96);

ComPtr<ID3D12Resource> colorTexture(ID3D12Device* device,UINT width,UINT height,DXGI_FORMAT format,
                                    D3D12_RESOURCE_STATES state) {
    D3D12_HEAP_PROPERTIES hp{}; hp.Type=D3D12_HEAP_TYPE_DEFAULT; hp.CreationNodeMask=hp.VisibleNodeMask=1;
    D3D12_RESOURCE_DESC desc{}; desc.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    desc.Width=width; desc.Height=height; desc.DepthOrArraySize=1; desc.MipLevels=1;
    desc.Format=format; desc.SampleDesc.Count=1; desc.Layout=D3D12_TEXTURE_LAYOUT_UNKNOWN;
    desc.Flags=D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET;
    D3D12_CLEAR_VALUE clear{}; clear.Format=format;
    ComPtr<ID3D12Resource> resource;
    check(device->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&desc,state,&clear,IID_PPV_ARGS(&resource)),
          "Create color target");
    return resource;
}

ComPtr<ID3D12Resource> depthTexture(ID3D12Device* device,UINT width,UINT height) {
    D3D12_HEAP_PROPERTIES hp{}; hp.Type=D3D12_HEAP_TYPE_DEFAULT; hp.CreationNodeMask=hp.VisibleNodeMask=1;
    D3D12_RESOURCE_DESC desc{}; desc.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    desc.Width=width; desc.Height=height; desc.DepthOrArraySize=1; desc.MipLevels=1;
    desc.Format=DXGI_FORMAT_D32_FLOAT; desc.SampleDesc.Count=1; desc.Layout=D3D12_TEXTURE_LAYOUT_UNKNOWN;
    desc.Flags=D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL;
    D3D12_CLEAR_VALUE clear{}; clear.Format=DXGI_FORMAT_D32_FLOAT; clear.DepthStencil.Depth=1;
    ComPtr<ID3D12Resource> resource;
    check(device->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&desc,D3D12_RESOURCE_STATE_DEPTH_WRITE,
          &clear,IID_PPV_ARGS(&resource)),"Create depth target");
    return resource;
}

ComPtr<ID3D12Resource> uavTexture(ID3D12Device* device,UINT width,UINT height,DXGI_FORMAT format) {
    D3D12_HEAP_PROPERTIES hp{}; hp.Type=D3D12_HEAP_TYPE_DEFAULT; hp.CreationNodeMask=hp.VisibleNodeMask=1;
    D3D12_RESOURCE_DESC desc{}; desc.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    desc.Width=width; desc.Height=height; desc.DepthOrArraySize=1; desc.MipLevels=1;
    desc.Format=format; desc.SampleDesc.Count=1; desc.Layout=D3D12_TEXTURE_LAYOUT_UNKNOWN;
    desc.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
    ComPtr<ID3D12Resource> resource;
    check(device->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&desc,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
          nullptr,IID_PPV_ARGS(&resource)),"Create UAV texture");
    return resource;
}

ComPtr<ID3D12Resource> uavBuffer(Device& device,uint64_t bytes) {
    return device.buffer(bytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                         D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
}

struct Readback {
    ComPtr<ID3D12Resource> buffer;
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT footprint{};
    UINT rows=0; UINT64 rowBytes=0,totalBytes=0;
};

Readback readbackFor(Device& d,ID3D12Resource* texture) {
    Readback out;
    auto desc=texture->GetDesc();
    d.device->GetCopyableFootprints(&desc,0,1,0,&out.footprint,&out.rows,&out.rowBytes,&out.totalBytes);
    out.buffer=d.buffer(out.totalBytes,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
    D3D12_TEXTURE_COPY_LOCATION src{}; src.pResource=texture; src.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    src.SubresourceIndex=0;
    D3D12_TEXTURE_COPY_LOCATION dst{}; dst.pResource=out.buffer.Get(); dst.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
    dst.PlacedFootprint=out.footprint;
    d.list->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
    return out;
}

Readback readbackBufferFor(Device& d,ID3D12Resource* source,uint64_t bytes) {
    Readback out; out.totalBytes=bytes;
    out.buffer=d.buffer(bytes,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
    d.list->CopyBufferRegion(out.buffer.Get(),0,source,0,bytes);
    return out;
}

struct UploadedAlbedo {
    ComPtr<ID3D12Resource> texture,upload;
    UINT width=1,height=1,layers=1;
};

UploadedAlbedo uploadAlbedo(Device& d,const Scene& scene) {
    UploadedAlbedo out;
    if(scene.materialAlbedoMaps.size()>=256)
        throw std::runtime_error("DXR probe supports at most 255 material albedo maps");
    out.width=scene.albedoWidth>0?UINT(scene.albedoWidth):1u;
    out.height=scene.albedoHeight>0?UINT(scene.albedoHeight):1u;
    for(const auto& image:scene.materialAlbedoMaps) {
        out.width=std::max(out.width,UINT(image.width));
        out.height=std::max(out.height,UINT(image.height));
    }
    if(out.width>4096 || out.height>4096)
        throw std::runtime_error("albedo maps exceed the DXR probe texture limit (4096)");
    out.layers=UINT(scene.materialAlbedoMaps.size()+1);
    D3D12_HEAP_PROPERTIES hp{}; hp.Type=D3D12_HEAP_TYPE_DEFAULT; hp.CreationNodeMask=hp.VisibleNodeMask=1;
    D3D12_RESOURCE_DESC desc{}; desc.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    desc.Width=out.width; desc.Height=out.height; desc.DepthOrArraySize=UINT16(out.layers); desc.MipLevels=1;
    desc.Format=DXGI_FORMAT_R32G32B32A32_FLOAT; desc.SampleDesc.Count=1; desc.Layout=D3D12_TEXTURE_LAYOUT_UNKNOWN;
    check(d.device->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&desc,D3D12_RESOURCE_STATE_COPY_DEST,
          nullptr,IID_PPV_ARGS(&out.texture)),"Create probe albedo texture array");
    std::vector<D3D12_PLACED_SUBRESOURCE_FOOTPRINT> footprints(out.layers);
    std::vector<UINT> rows(out.layers); std::vector<UINT64> rowBytes(out.layers); UINT64 total=0;
    d.device->GetCopyableFootprints(&desc,0,out.layers,0,footprints.data(),rows.data(),rowBytes.data(),&total);
    out.upload=d.buffer(total,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
    void* mapped=nullptr; D3D12_RANGE empty{0,0}; check(out.upload->Map(0,&empty,&mapped),"Map probe albedo upload");
    for(UINT layer=0;layer<out.layers;++layer) {
        const std::vector<Vec>* source=nullptr; UINT sourceWidth=0,sourceHeight=0;
        if(layer==0 && !scene.albedoPixels.empty()) {
            source=&scene.albedoPixels; sourceWidth=UINT(scene.albedoWidth); sourceHeight=UINT(scene.albedoHeight);
        } else if(layer>0) {
            const auto& image=scene.materialAlbedoMaps[layer-1];
            source=&image.pixels; sourceWidth=UINT(image.width); sourceHeight=UINT(image.height);
        }
        std::vector<std::array<float,4>> pixels(size_t(out.width)*out.height);
        if(!source || !sourceWidth || !sourceHeight) {
            std::fill(pixels.begin(),pixels.end(),std::array<float,4>{1,1,1,1});
        } else {
            auto wrap=[](int index,int size) { index%=size; if(index<0) index+=size; return index; };
            for(UINT y=0;y<out.height;++y) for(UINT x=0;x<out.width;++x) {
                const double u=(double(x)+.5)/out.width,v=(double(y)+.5)/out.height;
                const double fx=u*sourceWidth-.5,fy=v*sourceHeight-.5;
                const int x0=int(std::floor(fx)),y0=int(std::floor(fy));
                const double tx=fx-x0,ty=fy-y0;
                auto at=[&](int ix,int iy) -> Vec {
                    return (*source)[size_t(wrap(iy,int(sourceHeight)))*sourceWidth+size_t(wrap(ix,int(sourceWidth)))];
                };
                const Vec a=at(x0,y0)*(1-tx)+at(x0+1,y0)*tx;
                const Vec b=at(x0,y0+1)*(1-tx)+at(x0+1,y0+1)*tx;
                const Vec c=a*(1-ty)+b*ty;
                pixels[size_t(y)*out.width+x]={float(c.x),float(c.y),float(c.z),1};
            }
        }
        for(UINT y=0;y<out.height;++y)
            std::memcpy(static_cast<char*>(mapped)+footprints[layer].Offset+
                        size_t(y)*footprints[layer].Footprint.RowPitch,
                        pixels.data()+size_t(y)*out.width,size_t(out.width)*sizeof(pixels[0]));
    }
    out.upload->Unmap(0,nullptr);
    for(UINT layer=0;layer<out.layers;++layer) {
        D3D12_TEXTURE_COPY_LOCATION destination{},source{};
        destination.pResource=out.texture.Get(); destination.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        destination.SubresourceIndex=layer;
        source.pResource=out.upload.Get(); source.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
        source.PlacedFootprint=footprints[layer];
        d.list->CopyTextureRegion(&destination,0,0,0,&source,nullptr);
    }
    D3D12_RESOURCE_BARRIER barrier{}; barrier.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    barrier.Transition.pResource=out.texture.Get(); barrier.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    barrier.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_DEST;
    barrier.Transition.StateAfter=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
    d.list->ResourceBarrier(1,&barrier);
    return out;
}

} // namespace

int main(int argc,char** argv) {
    try {
        bool fullPrimary=false,noVisibility=false; std::string outputPrefix,drawOrder="scene",shadowSegment="original",gbufferPath;
        for(int i=5;i<argc;++i) {
            const std::string option=argv[i];
            if(option=="--full-primary") fullPrimary=true;
            else if(option=="--no-visibility") noVisibility=true;
            else if(option=="--dump-gbuffer-reference" && i+1<argc) gbufferPath=argv[++i];
            else if(option=="--output-prefix" && i+1<argc) outputPrefix=argv[++i];
            else if(option=="--draw-order" && i+1<argc) drawOrder=argv[++i];
            else if(option=="--shadow-segment" && i+1<argc) shadowSegment=argv[++i];
            else {
                std::cerr<<"usage: rt_dxr_hybrid_primary scene.rt primary_vs.dxil primary_ps.dxil hybrid_shadow.cs.dxil [--full-primary] [--draw-order scene|front-to-back|back-to-front] [--shadow-segment original|offset-origin] [--no-visibility] [--dump-gbuffer-reference path.tsv] [--output-prefix prefix]\n";
                return 2;
            }
        }
        if(drawOrder!="scene" && drawOrder!="front-to-back" && drawOrder!="back-to-front") {
            std::cerr<<"draw order must be scene, front-to-back, or back-to-front\n";
            return 2;
        }
        if(shadowSegment!="original" && shadowSegment!="offset-origin") {
            std::cerr<<"shadow segment must be original or offset-origin\n";
            return 2;
        }
        if(argc<5) {
            std::cerr<<"usage: rt_dxr_hybrid_primary scene.rt primary_vs.dxil primary_ps.dxil hybrid_shadow.cs.dxil [--full-primary] [--draw-order scene|front-to-back|back-to-front] [--shadow-segment original|offset-origin] [--no-visibility] [--dump-gbuffer-reference path.tsv] [--output-prefix prefix]\n";
            return 2;
        }
        const bool visibilityEnabled=!noVisibility;
        Scene scene; scene.load(argv[1]); scene.build();
        if(scene.width<=0 || scene.height<=0) throw std::runtime_error("invalid scene dimensions");
        if(scene.aperture!=0 || scene.medium.enabled || scene.hasEnv() || !scene.opacityPixels.empty() || !scene.normalPixels.empty())
            throw std::runtime_error("hybrid direct probe does not support aperture, media, environment, opacity maps, or normal maps");
        std::vector<Vertex> vertices;
        std::vector<TriangleInfo> triangleInfos;
        for(size_t id=0;id<scene.primitives.size();++id) {
            const auto& primitive=scene.primitives[id];
            if(primitive.shape==Shape::Sphere) throw std::runtime_error("hybrid primary probe currently accepts triangles and quads only");
            Vec normal=unit(cross(primitive.u,primitive.v));
            auto makeVertex=[&](Vec point,Vec shading) {
                Vertex vertex{};
                vertex.p[0]=float(point.x); vertex.p[1]=float(point.y); vertex.p[2]=float(point.z);
                vertex.primitive=uint32_t(id); vertex.material=uint32_t(primitive.material);
                vertex.geometricNormal[0]=float(normal.x); vertex.geometricNormal[1]=float(normal.y); vertex.geometricNormal[2]=float(normal.z);
                vertex.shadingNormal[0]=float(shading.x); vertex.shadingNormal[1]=float(shading.y); vertex.shadingNormal[2]=float(shading.z);
                const auto uv=primitive.texcoordAt(point,normal);
                vertex.uv[0]=float(uv[0]); vertex.uv[1]=float(uv[1]);
                auto storePoint=[](float* dst,Vec p) { dst[0]=float(p.x); dst[1]=float(p.y); dst[2]=float(p.z); };
                storePoint(vertex.paramP,primitive.p); storePoint(vertex.paramU,primitive.u); storePoint(vertex.paramV,primitive.v);
                vertex.uv0[0]=float(primitive.uv0[0]); vertex.uv0[1]=float(primitive.uv0[1]);
                vertex.uvU[0]=float(primitive.uvU[0]); vertex.uvU[1]=float(primitive.uvU[1]);
                vertex.uvV[0]=float(primitive.uvV[0]); vertex.uvV[1]=float(primitive.uvV[1]);
                const Vec baseNormal=primitive.hasNormals?primitive.normal0:normal;
                const Vec normalU=primitive.hasNormals?primitive.normalU:Vec{};
                const Vec normalV=primitive.hasNormals?primitive.normalV:Vec{};
                storePoint(vertex.normal0,baseNormal); storePoint(vertex.normalU,normalU); storePoint(vertex.normalV,normalV);
                return vertex;
            };
            auto triangle=[&](Vec a,Vec b,Vec c,Vec na,Vec nb,Vec nc) {
                const Vertex triVertices[3]={makeVertex(a,na),makeVertex(b,nb),makeVertex(c,nc)};
                vertices.insert(vertices.end(),std::begin(triVertices),std::end(triVertices));
                TriangleInfo info{}; info.ids[0]=uint32_t(id); info.ids[1]=uint32_t(primitive.material);
                info.normal[0]=float(normal.x); info.normal[1]=float(normal.y); info.normal[2]=float(normal.z);
                auto storePoint=[](float* dst,Vec p) { dst[0]=float(p.x); dst[1]=float(p.y); dst[2]=float(p.z); };
                storePoint(info.a,a); storePoint(info.b,b); storePoint(info.c,c);
                for(size_t corner=0;corner<3;++corner) {
                    std::copy_n(triVertices[corner].shadingNormal,3,info.shading[corner]);
                    std::copy_n(triVertices[corner].uv,2,info.uv[corner]);
                }
                std::fill(std::begin(info.neighbors),std::end(info.neighbors),missId);
                triangleInfos.push_back(info);
            };
            const Vec n0=primitive.hasNormals?primitive.normal0:normal;
            const Vec n1=primitive.hasNormals?primitive.normal0+primitive.normalU:normal;
            const Vec n2=primitive.hasNormals?primitive.normal0+primitive.normalV:normal;
            const Vec n3=primitive.hasNormals?primitive.normal0+primitive.normalU+primitive.normalV:normal;
            triangle(primitive.p,primitive.p+primitive.u,primitive.p+primitive.v,n0,n1,n2);
            if(primitive.shape==Shape::Quad)
                triangle(primitive.p+primitive.u,primitive.p+primitive.u+primitive.v,primitive.p+primitive.v,n1,n3,n2);
        }
        struct EdgeOwner { size_t triangle,edge; };
        std::map<std::array<uint32_t,6>,EdgeOwner> edgeOwners;
        constexpr size_t edgeCorners[3][2]={{1,2},{2,0},{0,1}};
        auto vertexKey=[](const float* p) {
            std::array<uint32_t,3> key{};
            for(size_t axis=0;axis<3;++axis) {
                float value=p[axis]==0.f ? 0.f : p[axis];
                std::memcpy(&key[axis],&value,sizeof(value));
            }
            return key;
        };
        for(size_t triangle=0;triangle<triangleInfos.size();++triangle) {
            auto& info=triangleInfos[triangle];
            const float* points[3]={info.a,info.b,info.c};
            for(size_t edge=0;edge<3;++edge) {
                auto a=vertexKey(points[edgeCorners[edge][0]]);
                auto b=vertexKey(points[edgeCorners[edge][1]]);
                if(b<a) std::swap(a,b);
                std::array<uint32_t,6> key{a[0],a[1],a[2],b[0],b[1],b[2]};
                auto [owner,inserted]=edgeOwners.emplace(key,EdgeOwner{triangle,edge});
                if(!inserted) {
                    auto& other=triangleInfos[owner->second.triangle];
                    if(other.neighbors[owner->second.edge]!=missId || info.neighbors[edge]!=missId)
                        throw std::runtime_error("hybrid primary edge fallback requires manifold triangle edges");
                    other.neighbors[owner->second.edge]=uint32_t(triangle);
                    info.neighbors[edge]=uint32_t(owner->second.triangle);
                }
            }
        }
        if(vertices.empty()) throw std::runtime_error("scene has no rasterizable triangles");
        if(scene.hasLinks()) throw std::runtime_error("hybrid direct probe does not support light linking");
        auto store=[&](float* dst,Vec v) { dst[0]=float(v.x); dst[1]=float(v.y); dst[2]=float(v.z); dst[3]=0; };
        if(scene.lights.empty()) throw std::runtime_error("hybrid direct probe requires at least one area light");
        std::vector<LightData> lights; lights.reserve(scene.lights.size());
        for(int lightPrimitive:scene.lights) {
            const auto& light=scene.primitives.at(size_t(lightPrimitive));
            if(light.shape!=Shape::Quad) throw std::runtime_error("hybrid direct probe requires quad area lights");
            LightData data{};
            const Vec center=light.p+(light.u+light.v)*.5;
            store(data.positionArea,center); data.positionArea[3]=float(light.area());
            store(data.normal,unit(cross(light.u,light.v)));
            store(data.emission,scene.materials[size_t(light.material)].color);
            data.ids[0]=uint32_t(lightPrimitive); data.ids[1]=uint32_t(light.material);
            lights.push_back(data);
        }
        if(scene.width<=0 || scene.height<=0) throw std::runtime_error("invalid hybrid probe image dimensions");
        if(lights.size()>std::numeric_limits<uint32_t>::max()) throw std::runtime_error("too many area lights for hybrid probe");
        const UINT width=UINT(scene.width),height=UINT(scene.height);
        const uint64_t pixelCount=uint64_t(width)*height;
        if(pixelCount>std::numeric_limits<uint64_t>::max()/lights.size()) throw std::runtime_error("visibility record count overflow");
        const uint64_t visibilityRecordCount=pixelCount*lights.size();
        constexpr uint64_t visibilityByteLimit=128ull*1024ull*1024ull;
        if(!noVisibility && visibilityRecordCount>visibilityByteLimit/sizeof(ShadowRecord))
            throw std::runtime_error("visibility table exceeds 128 MiB; use --no-visibility for image-only output");
        const uint64_t visibilityBytes=noVisibility?sizeof(ShadowRecord):visibilityRecordCount*sizeof(ShadowRecord);
        if(!gbufferPath.empty() && pixelCount>std::numeric_limits<uint64_t>::max()/sizeof(GBufferRecord))
            throw std::runtime_error("G-buffer output size overflow");
        const uint64_t gbufferBytes=gbufferPath.empty()?sizeof(GBufferRecord):pixelCount*sizeof(GBufferRecord);
        for(const auto& material:scene.materials)
            if(material.kind!=Kind::Diffuse && material.kind!=Kind::Light && material.kind!=Kind::Unlit)
                throw std::runtime_error("hybrid direct probe supports diffuse, light, and unlit materials only");
        Device d;
        const auto frame=makeCameraFrame(scene);
        CameraConstants camera{};
        store(camera.eye,frame.eye); store(camera.forward,frame.forward); store(camera.right,frame.right); store(camera.up,frame.up);
        camera.projection[0]=float(frame.scale); camera.projection[1]=float(width)/height;
        camera.projection[2]=0.01f; camera.projection[3]=10000.f;
        camera.screen[0]=float(width); camera.screen[1]=float(height);

        std::vector<Vertex> rasterVertices=vertices;
        if(drawOrder!="scene") {
            struct RasterTriangle { std::array<Vertex,3> vertices; double depth; size_t original; };
            std::vector<RasterTriangle> triangles;
            triangles.reserve(vertices.size()/3);
            for(size_t base=0;base<vertices.size();base+=3) {
                Vec center{};
                for(size_t corner=0;corner<3;++corner)
                    center=center+Vec{vertices[base+corner].p[0],vertices[base+corner].p[1],vertices[base+corner].p[2]}/3.0;
                RasterTriangle triangle{};
                std::copy_n(vertices.begin()+static_cast<std::ptrdiff_t>(base),3,triangle.vertices.begin());
                triangle.depth=dot(center-frame.eye,frame.forward);
                triangle.original=base/3;
                triangles.push_back(triangle);
            }
            std::stable_sort(triangles.begin(),triangles.end(),[&](const RasterTriangle& a,const RasterTriangle& b) {
                if(a.depth==b.depth) return a.original<b.original;
                return drawOrder=="front-to-back" ? a.depth<b.depth : a.depth>b.depth;
            });
            rasterVertices.clear(); rasterVertices.reserve(vertices.size());
            for(const auto& triangle:triangles)
                rasterVertices.insert(rasterVertices.end(),triangle.vertices.begin(),triangle.vertices.end());
        }

        auto vb=d.buffer(vertices.size()*sizeof(Vertex),D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        void* mapped=nullptr; D3D12_RANGE noRead{0,0};
        check(vb->Map(0,&noRead,&mapped),"Map vertex buffer");
        std::memcpy(mapped,vertices.data(),vertices.size()*sizeof(Vertex)); vb->Unmap(0,nullptr);
        auto rasterVb=drawOrder=="scene"?vb:d.buffer(rasterVertices.size()*sizeof(Vertex),D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        if(drawOrder!="scene") {
            mapped=nullptr; check(rasterVb->Map(0,&noRead,&mapped),"Map raster vertex buffer");
            std::memcpy(mapped,rasterVertices.data(),rasterVertices.size()*sizeof(Vertex)); rasterVb->Unmap(0,nullptr);
        }

        auto triangleBuffer=d.buffer(triangleInfos.size()*sizeof(TriangleInfo),D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        mapped=nullptr; check(triangleBuffer->Map(0,&noRead,&mapped),"Map triangle info buffer");
        std::memcpy(mapped,triangleInfos.data(),triangleInfos.size()*sizeof(TriangleInfo)); triangleBuffer->Unmap(0,nullptr);
        std::vector<MaterialData> materialData(scene.materials.size());
        for(size_t i=0;i<scene.materials.size();++i) {
            const auto& source=scene.materials[i]; auto& dst=materialData[i];
            dst.color[0]=float(source.color.x); dst.color[1]=float(source.color.y); dst.color[2]=float(source.color.z);
            dst.color[3]=1; dst.kind=uint32_t(source.kind);
            dst.textureLayer=source.albedoMap>=0?uint32_t(source.albedoMap+1):0u;
            dst.textureEnabled=(source.albedoMap>=0 || !scene.albedoPixels.empty())?1u:0u;
            dst.uvTransform[0]=float(source.uvScale[0]); dst.uvTransform[1]=float(source.uvScale[1]);
            dst.uvTransform[2]=float(source.uvOffset[0]); dst.uvTransform[3]=float(source.uvOffset[1]);
        }
        auto uploadedAlbedo=uploadAlbedo(d,scene);
        auto materialBuffer=d.buffer(materialData.size()*sizeof(MaterialData),D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        mapped=nullptr; check(materialBuffer->Map(0,&noRead,&mapped),"Map material buffer");
        std::memcpy(mapped,materialData.data(),materialData.size()*sizeof(MaterialData)); materialBuffer->Unmap(0,nullptr);
        auto lightBuffer=d.buffer(lights.size()*sizeof(LightData),D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        mapped=nullptr; check(lightBuffer->Map(0,&noRead,&mapped),"Map light buffer");
        std::memcpy(mapped,lights.data(),lights.size()*sizeof(LightData)); lightBuffer->Unmap(0,nullptr);

        D3D12_RAYTRACING_GEOMETRY_DESC geometry{}; geometry.Type=D3D12_RAYTRACING_GEOMETRY_TYPE_TRIANGLES;
        geometry.Flags=D3D12_RAYTRACING_GEOMETRY_FLAG_NONE;
        geometry.Triangles.VertexBuffer.StartAddress=vb->GetGPUVirtualAddress();
        geometry.Triangles.VertexBuffer.StrideInBytes=sizeof(Vertex);
        geometry.Triangles.VertexCount=UINT(vertices.size());
        geometry.Triangles.VertexFormat=DXGI_FORMAT_R32G32B32_FLOAT;
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS blasInputs{};
        blasInputs.Type=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL;
        blasInputs.DescsLayout=D3D12_ELEMENTS_LAYOUT_ARRAY; blasInputs.Flags=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_TRACE;
        blasInputs.NumDescs=1; blasInputs.pGeometryDescs=&geometry;
        ComPtr<ID3D12Resource> blas,blasScratch; d.buildAS(blasInputs,blas,blasScratch);
        D3D12_RAYTRACING_INSTANCE_DESC instance{};
        instance.Transform[0][0]=instance.Transform[1][1]=instance.Transform[2][2]=1.f;
        instance.InstanceMask=0xff; instance.AccelerationStructure=blas->GetGPUVirtualAddress();
        auto instanceBuffer=d.buffer(sizeof(instance),D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        mapped=nullptr; check(instanceBuffer->Map(0,&noRead,&mapped),"Map TLAS instance");
        std::memcpy(mapped,&instance,sizeof(instance)); instanceBuffer->Unmap(0,nullptr);
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS tlasInputs{};
        tlasInputs.Type=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL;
        tlasInputs.DescsLayout=D3D12_ELEMENTS_LAYOUT_ARRAY; tlasInputs.Flags=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_TRACE;
        tlasInputs.NumDescs=1; tlasInputs.InstanceDescs=instanceBuffer->GetGPUVirtualAddress();
        ComPtr<ID3D12Resource> tlas,tlasScratch; d.buildAS(tlasInputs,tlas,tlasScratch);

        auto primitiveTarget=colorTexture(d.device.Get(),width,height,DXGI_FORMAT_R32_UINT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        auto depthOutput=colorTexture(d.device.Get(),width,height,DXGI_FORMAT_R32_FLOAT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        auto positionTarget=colorTexture(d.device.Get(),width,height,DXGI_FORMAT_R32G32B32A32_FLOAT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        auto normalTarget=colorTexture(d.device.Get(),width,height,DXGI_FORMAT_R32G32B32A32_FLOAT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        auto materialTarget=colorTexture(d.device.Get(),width,height,DXGI_FORMAT_R32_UINT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        auto geometricTarget=colorTexture(d.device.Get(),width,height,DXGI_FORMAT_R32G32B32A32_FLOAT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        auto uvTarget=colorTexture(d.device.Get(),width,height,DXGI_FORMAT_R32G32_FLOAT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        auto hybridOutput=uavTexture(d.device.Get(),width,height,DXGI_FORMAT_R32G32B32A32_FLOAT);
        auto visibilityOutput=uavBuffer(d,visibilityBytes);
        auto gbufferOutput=uavBuffer(d,gbufferBytes);
        auto depthBuffer=depthTexture(d.device.Get(),width,height);
        D3D12_DESCRIPTOR_HEAP_DESC rtvDesc{}; rtvDesc.Type=D3D12_DESCRIPTOR_HEAP_TYPE_RTV; rtvDesc.NumDescriptors=7;
        ComPtr<ID3D12DescriptorHeap> rtvHeap; check(d.device->CreateDescriptorHeap(&rtvDesc,IID_PPV_ARGS(&rtvHeap)),"Create RTV heap");
        const UINT rtvStride=d.device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
        auto rtv=rtvHeap->GetCPUDescriptorHandleForHeapStart();
        d.device->CreateRenderTargetView(primitiveTarget.Get(),nullptr,rtv);
        rtv.ptr+=rtvStride; d.device->CreateRenderTargetView(depthOutput.Get(),nullptr,rtv);
        rtv.ptr+=rtvStride; d.device->CreateRenderTargetView(positionTarget.Get(),nullptr,rtv);
        rtv.ptr+=rtvStride; d.device->CreateRenderTargetView(normalTarget.Get(),nullptr,rtv);
        rtv.ptr+=rtvStride; d.device->CreateRenderTargetView(materialTarget.Get(),nullptr,rtv);
        rtv.ptr+=rtvStride; d.device->CreateRenderTargetView(geometricTarget.Get(),nullptr,rtv);
        rtv.ptr+=rtvStride; d.device->CreateRenderTargetView(uvTarget.Get(),nullptr,rtv);
        D3D12_DESCRIPTOR_HEAP_DESC dsvDesc{}; dsvDesc.Type=D3D12_DESCRIPTOR_HEAP_TYPE_DSV; dsvDesc.NumDescriptors=1;
        ComPtr<ID3D12DescriptorHeap> dsvHeap; check(d.device->CreateDescriptorHeap(&dsvDesc,IID_PPV_ARGS(&dsvHeap)),"Create DSV heap");
        d.device->CreateDepthStencilView(depthBuffer.Get(),nullptr,dsvHeap->GetCPUDescriptorHandleForHeapStart());

        D3D12_ROOT_PARAMETER rootParam{}; rootParam.ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        rootParam.Constants.ShaderRegister=0; rootParam.Constants.RegisterSpace=0; rootParam.Constants.Num32BitValues=24;
        rootParam.ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        D3D12_ROOT_SIGNATURE_DESC rootDesc{}; rootDesc.NumParameters=1; rootDesc.pParameters=&rootParam;
        rootDesc.Flags=D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT;
        ComPtr<ID3DBlob> rootBlob,errors;
        check(D3D12SerializeRootSignature(&rootDesc,D3D_ROOT_SIGNATURE_VERSION_1,&rootBlob,&errors),"Serialize root signature");
        ComPtr<ID3D12RootSignature> root; check(d.device->CreateRootSignature(0,rootBlob->GetBufferPointer(),rootBlob->GetBufferSize(),IID_PPV_ARGS(&root)),"Create root signature");
        const auto vs=readBytes(argv[2]),ps=readBytes(argv[3]),cs=readBytes(argv[4]);
        D3D12_INPUT_ELEMENT_DESC elements[]={{"POSITION",0,DXGI_FORMAT_R32G32B32_FLOAT,0,0,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
                                              {"PRIMITIVE",0,DXGI_FORMAT_R32_UINT,0,12,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
                                              {"MATERIAL",0,DXGI_FORMAT_R32_UINT,0,16,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
                                              {"NORMAL",0,DXGI_FORMAT_R32G32B32_FLOAT,0,20,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
                                              {"PARAMP",0,DXGI_FORMAT_R32G32B32_FLOAT,0,52,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
                                              {"PARAMU",0,DXGI_FORMAT_R32G32B32_FLOAT,0,64,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
                                              {"PARAMV",0,DXGI_FORMAT_R32G32B32_FLOAT,0,76,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
                                              {"UVBASE",0,DXGI_FORMAT_R32G32_FLOAT,0,88,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
                                              {"UVU",0,DXGI_FORMAT_R32G32_FLOAT,0,96,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
                                              {"UVV",0,DXGI_FORMAT_R32G32_FLOAT,0,104,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
                                              {"NORMALBASE",0,DXGI_FORMAT_R32G32B32_FLOAT,0,112,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
                                              {"NORMALU",0,DXGI_FORMAT_R32G32B32_FLOAT,0,124,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
                                              {"NORMALV",0,DXGI_FORMAT_R32G32B32_FLOAT,0,136,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0}};
        D3D12_GRAPHICS_PIPELINE_STATE_DESC pso{}; pso.pRootSignature=root.Get();
        pso.VS={vs.data(),vs.size()}; pso.PS={ps.data(),ps.size()};
        pso.BlendState.AlphaToCoverageEnable=FALSE; pso.BlendState.IndependentBlendEnable=FALSE;
        for(auto& target:pso.BlendState.RenderTarget) { target.RenderTargetWriteMask=D3D12_COLOR_WRITE_ENABLE_ALL; }
        pso.SampleMask=UINT_MAX; pso.RasterizerState.FillMode=D3D12_FILL_MODE_SOLID;
        pso.RasterizerState.CullMode=D3D12_CULL_MODE_NONE; pso.RasterizerState.DepthClipEnable=TRUE;
        pso.DepthStencilState.DepthEnable=TRUE; pso.DepthStencilState.DepthWriteMask=D3D12_DEPTH_WRITE_MASK_ALL;
        pso.DepthStencilState.DepthFunc=D3D12_COMPARISON_FUNC_LESS;
        pso.InputLayout={elements,UINT(std::size(elements))}; pso.PrimitiveTopologyType=D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
        pso.NumRenderTargets=7; pso.RTVFormats[0]=DXGI_FORMAT_R32_UINT; pso.RTVFormats[1]=DXGI_FORMAT_R32_FLOAT;
        pso.RTVFormats[2]=DXGI_FORMAT_R32G32B32A32_FLOAT; pso.RTVFormats[3]=DXGI_FORMAT_R32G32B32A32_FLOAT;
        pso.RTVFormats[4]=DXGI_FORMAT_R32_UINT;
        pso.RTVFormats[5]=DXGI_FORMAT_R32G32B32A32_FLOAT; pso.RTVFormats[6]=DXGI_FORMAT_R32G32_FLOAT;
        pso.DSVFormat=DXGI_FORMAT_D32_FLOAT; pso.SampleDesc.Count=1;
        ComPtr<ID3D12PipelineState> pipeline; check(d.device->CreateGraphicsPipelineState(&pso,IID_PPV_ARGS(&pipeline)),"Create raster PSO");

        D3D12_DESCRIPTOR_HEAP_DESC shaderHeapDesc{}; shaderHeapDesc.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
        shaderHeapDesc.NumDescriptors=14; shaderHeapDesc.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        ComPtr<ID3D12DescriptorHeap> shaderHeap;
        check(d.device->CreateDescriptorHeap(&shaderHeapDesc,IID_PPV_ARGS(&shaderHeap)),"Create hybrid descriptor heap");
        const UINT shaderStride=d.device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
        auto shaderCpu=shaderHeap->GetCPUDescriptorHandleForHeapStart();
        D3D12_SHADER_RESOURCE_VIEW_DESC asView{}; asView.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        asView.ViewDimension=D3D12_SRV_DIMENSION_RAYTRACING_ACCELERATION_STRUCTURE;
        asView.RaytracingAccelerationStructure.Location=tlas->GetGPUVirtualAddress();
        d.device->CreateShaderResourceView(nullptr,&asView,shaderCpu); shaderCpu.ptr+=shaderStride;
        auto textureView=[&](ID3D12Resource* resource,DXGI_FORMAT format) {
            D3D12_SHADER_RESOURCE_VIEW_DESC view{}; view.Format=format; view.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D;
            view.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
            view.Texture2D.MipLevels=1; d.device->CreateShaderResourceView(resource,&view,shaderCpu); shaderCpu.ptr+=shaderStride;
        };
        textureView(positionTarget.Get(),DXGI_FORMAT_R32G32B32A32_FLOAT);
        textureView(normalTarget.Get(),DXGI_FORMAT_R32G32B32A32_FLOAT);
        textureView(primitiveTarget.Get(),DXGI_FORMAT_R32_UINT);
        textureView(materialTarget.Get(),DXGI_FORMAT_R32_UINT);
        auto bufferView=[&](ID3D12Resource* resource,UINT count,UINT stride) {
            D3D12_SHADER_RESOURCE_VIEW_DESC view{}; view.Format=DXGI_FORMAT_UNKNOWN;
            view.ViewDimension=D3D12_SRV_DIMENSION_BUFFER; view.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
            view.Buffer.NumElements=count; view.Buffer.StructureByteStride=stride;
            d.device->CreateShaderResourceView(resource,&view,shaderCpu); shaderCpu.ptr+=shaderStride;
        };
        bufferView(triangleBuffer.Get(),UINT(triangleInfos.size()),sizeof(TriangleInfo));
        bufferView(materialBuffer.Get(),UINT(materialData.size()),sizeof(MaterialData));
        bufferView(lightBuffer.Get(),UINT(lights.size()),sizeof(LightData));
        textureView(geometricTarget.Get(),DXGI_FORMAT_R32G32B32A32_FLOAT);
        textureView(uvTarget.Get(),DXGI_FORMAT_R32G32_FLOAT);
        D3D12_SHADER_RESOURCE_VIEW_DESC albedoView{};
        albedoView.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        albedoView.Format=DXGI_FORMAT_R32G32B32A32_FLOAT;
        albedoView.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2DARRAY;
        albedoView.Texture2DArray.MipLevels=1; albedoView.Texture2DArray.ArraySize=uploadedAlbedo.layers;
        d.device->CreateShaderResourceView(uploadedAlbedo.texture.Get(),&albedoView,shaderCpu); shaderCpu.ptr+=shaderStride;
        D3D12_UNORDERED_ACCESS_VIEW_DESC uav{}; uav.ViewDimension=D3D12_UAV_DIMENSION_TEXTURE2D;
        uav.Format=DXGI_FORMAT_R32G32B32A32_FLOAT; d.device->CreateUnorderedAccessView(hybridOutput.Get(),nullptr,&uav,shaderCpu);
        shaderCpu.ptr+=shaderStride;
        D3D12_UNORDERED_ACCESS_VIEW_DESC visibilityUav{}; visibilityUav.ViewDimension=D3D12_UAV_DIMENSION_BUFFER;
        visibilityUav.Format=DXGI_FORMAT_UNKNOWN; visibilityUav.Buffer.NumElements=UINT(visibilityBytes/sizeof(ShadowRecord));
        visibilityUav.Buffer.StructureByteStride=sizeof(ShadowRecord);
        d.device->CreateUnorderedAccessView(visibilityOutput.Get(),nullptr,&visibilityUav,shaderCpu);
        shaderCpu.ptr+=shaderStride;
        D3D12_UNORDERED_ACCESS_VIEW_DESC gbufferUav{}; gbufferUav.ViewDimension=D3D12_UAV_DIMENSION_BUFFER;
        gbufferUav.Format=DXGI_FORMAT_UNKNOWN; gbufferUav.Buffer.NumElements=UINT(gbufferBytes/sizeof(GBufferRecord));
        gbufferUav.Buffer.StructureByteStride=sizeof(GBufferRecord);
        d.device->CreateUnorderedAccessView(gbufferOutput.Get(),nullptr,&gbufferUav,shaderCpu);

        D3D12_DESCRIPTOR_RANGE ranges[2]{};
        ranges[0].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_SRV; ranges[0].NumDescriptors=11;
        ranges[0].BaseShaderRegister=0; ranges[0].RegisterSpace=0; ranges[0].OffsetInDescriptorsFromTableStart=D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND;
        ranges[1].RangeType=D3D12_DESCRIPTOR_RANGE_TYPE_UAV; ranges[1].NumDescriptors=3;
        ranges[1].BaseShaderRegister=0; ranges[1].RegisterSpace=0; ranges[1].OffsetInDescriptorsFromTableStart=D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND;
        D3D12_ROOT_PARAMETER computeParams[3]{};
        computeParams[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        computeParams[0].DescriptorTable={1,&ranges[0]}; computeParams[0].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        computeParams[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        computeParams[1].DescriptorTable={1,&ranges[1]}; computeParams[1].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        computeParams[2].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        computeParams[2].Constants.ShaderRegister=0; computeParams[2].Constants.Num32BitValues=24;
        computeParams[2].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        D3D12_ROOT_SIGNATURE_DESC computeRootDesc{}; computeRootDesc.NumParameters=3; computeRootDesc.pParameters=computeParams;
        ComPtr<ID3DBlob> computeRootBlob,computeErrors;
        check(D3D12SerializeRootSignature(&computeRootDesc,D3D_ROOT_SIGNATURE_VERSION_1,&computeRootBlob,&computeErrors),"Serialize hybrid root signature");
        ComPtr<ID3D12RootSignature> computeRoot;
        check(d.device->CreateRootSignature(0,computeRootBlob->GetBufferPointer(),computeRootBlob->GetBufferSize(),IID_PPV_ARGS(&computeRoot)),"Create hybrid root signature");
        D3D12_COMPUTE_PIPELINE_STATE_DESC computeDesc{}; computeDesc.pRootSignature=computeRoot.Get();
        computeDesc.CS={cs.data(),cs.size()};
        ComPtr<ID3D12PipelineState> computePipeline;
        check(d.device->CreateComputePipelineState(&computeDesc,IID_PPV_ARGS(&computePipeline)),"Create hybrid compute PSO");
        D3D12_QUERY_HEAP_DESC timestampDesc{}; timestampDesc.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP; timestampDesc.Count=2;
        ComPtr<ID3D12QueryHeap> timestampHeap;
        check(d.device->CreateQueryHeap(&timestampDesc,IID_PPV_ARGS(&timestampHeap)),"Create timestamp query heap");
        auto timestampReadback=d.buffer(2*sizeof(uint64_t),D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        uint64_t timestampFrequency=0; check(d.queue->GetTimestampFrequency(&timestampFrequency),"GetTimestampFrequency");
        if(!timestampFrequency) throw std::runtime_error("timestamp frequency is zero");

        ShadowConstants shadow{};
        std::copy_n(camera.eye,4,shadow.eye); std::copy_n(camera.forward,4,shadow.forward);
        std::copy_n(camera.right,4,shadow.right); std::copy_n(camera.up,4,shadow.up);
        shadow.projection[0]=float(frame.scale); shadow.projection[1]=float(width)/height;
        shadow.projection[2]=float(width); shadow.projection[3]=float(height);
        shadow.meta[0]=uint32_t(lights.size()); shadow.meta[1]=width; shadow.meta[2]=height;
        shadow.meta[3]=(fullPrimary?1u:0u)|(shadowSegment=="offset-origin"?2u:0u)|
                       (noVisibility?4u:0u)|(!gbufferPath.empty()?8u:0u);

        const float clearDepth=0.f;
        float clearMiss[4]{};
        if(!fullPrimary) d.list->EndQuery(timestampHeap.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
        if(!fullPrimary) {
            rtv=rtvHeap->GetCPUDescriptorHandleForHeapStart();
            for(int i=0;i<7;++i) { d.list->ClearRenderTargetView(rtv,clearMiss,0,nullptr); rtv.ptr+=rtvStride; }
            d.list->ClearDepthStencilView(dsvHeap->GetCPUDescriptorHandleForHeapStart(),D3D12_CLEAR_FLAG_DEPTH,1.f,0,0,nullptr);
            rtv=rtvHeap->GetCPUDescriptorHandleForHeapStart(); D3D12_CPU_DESCRIPTOR_HANDLE rtvs[7];
            for(auto& handle:rtvs) { handle=rtv; rtv.ptr+=rtvStride; }
            auto dsvHandle=dsvHeap->GetCPUDescriptorHandleForHeapStart();
            d.list->OMSetRenderTargets(7,rtvs,FALSE,&dsvHandle);
            D3D12_VIEWPORT viewport{0,0,float(width),float(height),0,1}; D3D12_RECT scissor{0,0,LONG(width),LONG(height)};
            d.list->RSSetViewports(1,&viewport); d.list->RSSetScissorRects(1,&scissor);
            d.list->SetPipelineState(pipeline.Get()); d.list->SetGraphicsRootSignature(root.Get());
            d.list->SetGraphicsRoot32BitConstants(0,24,&camera,0);
            D3D12_VERTEX_BUFFER_VIEW view{rasterVb->GetGPUVirtualAddress(),UINT(rasterVertices.size()*sizeof(Vertex)),sizeof(Vertex)};
            d.list->IASetVertexBuffers(0,1,&view); d.list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
            d.list->DrawInstanced(UINT(vertices.size()),1,0,0);
        }

        ID3D12Resource* targets[]={primitiveTarget.Get(),depthOutput.Get(),positionTarget.Get(),normalTarget.Get(),
                                   materialTarget.Get(),geometricTarget.Get(),uvTarget.Get()};
        D3D12_RESOURCE_BARRIER barriers[7]{};
        for(int i=0;i<7;++i) { barriers[i].Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            barriers[i].Transition.pResource=targets[i];
            barriers[i].Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
            barriers[i].Transition.StateBefore=D3D12_RESOURCE_STATE_RENDER_TARGET;
            barriers[i].Transition.StateAfter=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE; }
        d.list->ResourceBarrier(7,barriers);

        if(fullPrimary) d.list->EndQuery(timestampHeap.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
        ID3D12DescriptorHeap* computeHeaps[]={shaderHeap.Get()};
        d.list->SetDescriptorHeaps(1,computeHeaps); d.list->SetPipelineState(computePipeline.Get());
        d.list->SetComputeRootSignature(computeRoot.Get());
        auto heapGpu=shaderHeap->GetGPUDescriptorHandleForHeapStart();
        d.list->SetComputeRootDescriptorTable(0,heapGpu);
        heapGpu.ptr+=size_t(shaderStride)*11;
        d.list->SetComputeRootDescriptorTable(1,heapGpu);
        d.list->SetComputeRoot32BitConstants(2,24,&shadow,0);
        d.list->Dispatch((width+7)/8,(height+7)/8,1);
        d.list->EndQuery(timestampHeap.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
        d.list->ResolveQueryData(timestampHeap.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,2,timestampReadback.Get(),0);
        D3D12_RESOURCE_BARRIER uavBarriers[3]{}; UINT uavBarrierCount=0;
        uavBarriers[uavBarrierCount].Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;
        uavBarriers[uavBarrierCount++].UAV.pResource=hybridOutput.Get();
        if(visibilityEnabled) {
            uavBarriers[uavBarrierCount].Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;
            uavBarriers[uavBarrierCount++].UAV.pResource=visibilityOutput.Get();
        }
        if(!gbufferPath.empty()) {
            uavBarriers[uavBarrierCount].Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;
            uavBarriers[uavBarrierCount++].UAV.pResource=gbufferOutput.Get();
        }
        d.list->ResourceBarrier(uavBarrierCount,uavBarriers);
        D3D12_RESOURCE_BARRIER copyBarriers[10]{}; UINT copyBarrierCount=0;
        for(int i=0;i<7;++i) {
            auto& barrier=copyBarriers[copyBarrierCount++]; barrier.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            barrier.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
            barrier.Transition.pResource=targets[i];
            barrier.Transition.StateBefore=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
            barrier.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE;
        }
        auto& outputBarrier=copyBarriers[copyBarrierCount++]; outputBarrier.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        outputBarrier.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        outputBarrier.Transition.pResource=hybridOutput.Get();
        outputBarrier.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
        outputBarrier.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE;
        if(visibilityEnabled) {
            auto& visibilityBarrier=copyBarriers[copyBarrierCount++]; visibilityBarrier.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            visibilityBarrier.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
            visibilityBarrier.Transition.pResource=visibilityOutput.Get();
            visibilityBarrier.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
            visibilityBarrier.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE;
        }
        if(!gbufferPath.empty()) {
            auto& gbufferBarrier=copyBarriers[copyBarrierCount++]; gbufferBarrier.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            gbufferBarrier.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
            gbufferBarrier.Transition.pResource=gbufferOutput.Get();
            gbufferBarrier.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
            gbufferBarrier.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE;
        }
        d.list->ResourceBarrier(copyBarrierCount,copyBarriers);
        auto idsRead=readbackFor(d,primitiveTarget.Get()); auto depthRead=readbackFor(d,depthOutput.Get());
        auto positionRead=readbackFor(d,positionTarget.Get()); auto normalRead=readbackFor(d,normalTarget.Get());
        auto materialRead=readbackFor(d,materialTarget.Get());
        auto outputRead=readbackFor(d,hybridOutput.Get());
        Readback visibilityRead;
        if(visibilityEnabled) visibilityRead=readbackBufferFor(d,visibilityOutput.Get(),visibilityBytes);
        Readback gbufferRead;
        if(!gbufferPath.empty()) gbufferRead=readbackBufferFor(d,gbufferOutput.Get(),gbufferBytes);
        d.submit();
        D3D12_RANGE timestampRange{0,2*sizeof(uint64_t)}; void* timestampMapped=nullptr;
        check(timestampReadback->Map(0,&timestampRange,&timestampMapped),"Map timestamp readback");
        const auto* timestamps=static_cast<const uint64_t*>(timestampMapped);
        const double gpuMilliseconds=double(timestamps[1]-timestamps[0])*1000.0/double(timestampFrequency);
        timestampReadback->Unmap(0,nullptr);
        D3D12_RANGE readRange{0,SIZE_T(idsRead.totalBytes)}; void* idMapped=nullptr;
        check(idsRead.buffer->Map(0,&readRange,&idMapped),"Map ID readback");
        const auto* idPixels=static_cast<const uint8_t*>(idMapped);
        D3D12_RANGE depthRange{0,SIZE_T(depthRead.totalBytes)}; void* depthMapped=nullptr;
        check(depthRead.buffer->Map(0,&depthRange,&depthMapped),"Map depth readback");
        const auto* depthPixels=static_cast<const uint8_t*>(depthMapped);
        D3D12_RANGE positionRange{0,SIZE_T(positionRead.totalBytes)}; void* positionMapped=nullptr;
        check(positionRead.buffer->Map(0,&positionRange,&positionMapped),"Map position readback");
        const auto* positionPixels=static_cast<const uint8_t*>(positionMapped);
        D3D12_RANGE normalRange{0,SIZE_T(normalRead.totalBytes)}; void* normalMapped=nullptr;
        check(normalRead.buffer->Map(0,&normalRange,&normalMapped),"Map normal readback");
        const auto* normalPixels=static_cast<const uint8_t*>(normalMapped);
        D3D12_RANGE materialRange{0,SIZE_T(materialRead.totalBytes)}; void* materialMapped=nullptr;
        check(materialRead.buffer->Map(0,&materialRange,&materialMapped),"Map material readback");
        const auto* materialPixels=static_cast<const uint8_t*>(materialMapped);
        D3D12_RANGE outputRange{0,SIZE_T(outputRead.totalBytes)}; void* outputMapped=nullptr;
        check(outputRead.buffer->Map(0,&outputRange,&outputMapped),"Map hybrid output readback");
        const auto* outputPixels=static_cast<const uint8_t*>(outputMapped);
        void* gbufferMapped=nullptr;
        if(!gbufferPath.empty()) {
            D3D12_RANGE gbufferRange{0,SIZE_T(gbufferRead.totalBytes)};
            check(gbufferRead.buffer->Map(0,&gbufferRange,&gbufferMapped),"Map G-buffer reference readback");
        }
        void* visibilityMapped=nullptr;
        if(visibilityEnabled) {
            D3D12_RANGE visibilityRange{0,SIZE_T(visibilityRead.totalBytes)};
            check(visibilityRead.buffer->Map(0,&visibilityRange,&visibilityMapped),"Map visibility readback");
        }
        const auto* visibilityRecords=static_cast<const ShadowRecord*>(visibilityMapped);

        if(gbufferMapped) {
            std::ofstream gbuffer(gbufferPath);
            if(!gbuffer) throw std::runtime_error("cannot create G-buffer reference TSV");
            gbuffer<<"RT_GBUFFER_REFERENCE 3\nsize "<<width<<' '<<height
                   <<"\npixel_center 0.5 0.5\nrow_order top_down\ndepth_convention unit_camera_ray_distance\nmiss_id "<<missId
                   <<"\ncolumns x y primitive_id edge plane_fallback position_x position_y position_z ray_distance material_id "
                     "geometric_nx geometric_ny geometric_nz shading_nx shading_ny shading_nz uv_u uv_v\n"
                   <<std::setprecision(std::numeric_limits<float>::max_digits10);
            const auto* records=static_cast<const GBufferRecord*>(gbufferMapped);
            for(UINT y=0;y<height;++y) for(UINT x=0;x<width;++x) {
                const auto& record=records[size_t(y)*width+x];
                gbuffer<<x<<' '<<y<<' '<<record.primitive<<' '<<record.edge<<' '<<record.planeFallback<<' '
                       <<record.positionDistance[0]<<' '<<record.positionDistance[1]<<' '<<record.positionDistance[2]<<' '
                       <<record.positionDistance[3]<<' '<<record.material<<' '
                       <<record.geometricNormal[0]<<' '<<record.geometricNormal[1]<<' '<<record.geometricNormal[2]<<' '
                       <<record.shadingNormal[0]<<' '<<record.shadingNormal[1]<<' '<<record.shadingNormal[2]<<' '
                       <<record.uv[0]<<' '<<record.uv[1]<<'\n';
            }
            if(!gbuffer) throw std::runtime_error("failed writing G-buffer reference TSV");
        }

        if(!outputPrefix.empty()) {
            std::ofstream pfm(outputPrefix+".pfm",std::ios::binary);
            if(!pfm) throw std::runtime_error("cannot create output PFM");
            pfm<<"PF\n"<<width<<' '<<height<<"\n-1.0\n";
            for(UINT row=height;row>0;--row) for(UINT x=0;x<width;++x) {
                float color[4];
                std::memcpy(color,outputPixels+outputRead.footprint.Offset+size_t(row-1)*outputRead.footprint.Footprint.RowPitch+size_t(x)*16,16);
                pfm.write(reinterpret_cast<const char*>(color),3*sizeof(float));
            }
            if(!pfm) throw std::runtime_error("failed writing output PFM");
            if(visibilityEnabled) {
                std::ofstream visibility(outputPrefix+".visibility.tsv");
                if(!visibility) throw std::runtime_error("cannot create visibility TSV");
                visibility<<"RT_SHADOW_VISIBILITY 1\nsize "<<width<<' '<<height
                          <<"\nsample_area 0.5 0.5\ncolumns x y light_primitive_id visible blocker_primitive_id blocker_t source_primitive_id\n"
                          <<std::setprecision(std::numeric_limits<float>::max_digits10);
                for(UINT y=0;y<height;++y) for(UINT x=0;x<width;++x) {
                    const size_t pixelIndex=size_t(y)*width+x;
                    for(size_t lightIndex=0;lightIndex<lights.size();++lightIndex) {
                        const auto& record=visibilityRecords[lightIndex*pixelCount+pixelIndex];
                        if(record.visible==0) continue;
                        visibility<<x<<'\t'<<y<<'\t'<<record.lightPrimitive<<'\t'<<(record.visible==1?1:0)<<'\t'
                                  <<record.blockerPrimitive<<'\t'<<record.blockerT<<'\t'<<record.sourcePrimitive<<'\n';
                    }
                }
                if(!visibility) throw std::runtime_error("failed writing visibility TSV");
            }
        }

        uint64_t cpuHits=0,gpuHits=0,edgePixels=0,idMismatches=0,depthOverTolerance=0,positionOverTolerance=0,normalOverTolerance=0,materialMismatches=0;
        uint64_t visibilityRows=0,visibilityMismatches=0,blockerIdMismatches=0,blockerTOverTolerance=0;
        uint64_t colorOverTolerance=0,cpuVisible=0,cpuBlocked=0,gpuVisible=0,gpuBlocked=0;
        double maxDepthError=0,maxPositionError=0,maxNormalError=0,maxColorError=0,maxBlockerTError=0;
        Stats stats;
        for(UINT y=0;y<height;++y) for(UINT x=0;x<width;++x) {
            const size_t index=size_t(y)*width+x;
            uint32_t encodedGpuId; float gpuViewDepth;
            std::memcpy(&encodedGpuId,idPixels+idsRead.footprint.Offset+size_t(y)*idsRead.footprint.Footprint.RowPitch+size_t(x)*4,4);
            const uint32_t gpuId=encodedGpuId==encodedEdge ? edgeId : (encodedGpuId==encodedMiss ? missId : encodedGpuId-1);
            std::memcpy(&gpuViewDepth,depthPixels+depthRead.footprint.Offset+size_t(y)*depthRead.footprint.Footprint.RowPitch+size_t(x)*4,4);
            Ray ray=cameraRay(frame,double(x)+.5,double(y)+.5);
            Hit hit; const bool cpuHit=scene.intersect(ray,hit,stats,false);
            const uint32_t cpuId=cpuHit?uint32_t(hit.primitive):missId;
            cpuHits+=cpuHit; gpuHits+=gpuId!=missId && gpuId!=edgeId;
            float gpuColor[4];
            std::memcpy(gpuColor,outputPixels+outputRead.footprint.Offset+size_t(y)*outputRead.footprint.Footprint.RowPitch+size_t(x)*16,16);
            Vec expectedColor{};
            if(cpuHit) {
                const auto& receiver=scene.materials[size_t(scene.primitives[size_t(hit.primitive)].material)];
                Vec receiverColor=receiver.color;
                if((receiver.kind==Kind::Diffuse || receiver.kind==Kind::Unlit) &&
                   (receiver.albedoMap>=0 || !scene.albedoPixels.empty())) {
                    const double u=hit.uv[0]*receiver.uvScale[0]+receiver.uvOffset[0];
                    const double v=hit.uv[1]*receiver.uvScale[1]+receiver.uvOffset[1];
                    receiverColor=receiverColor*scene.sampleAlbedo(receiver.albedoMap,u,v,0);
                }
                if(receiver.kind==Kind::Light || receiver.kind==Kind::Unlit) expectedColor=receiverColor;
                else for(size_t lightIndex=0;lightIndex<scene.lights.size();++lightIndex) {
                    const int lightPrimitive=scene.lights[lightIndex];
                    const auto& light=scene.primitives[size_t(lightPrimitive)];
                    const Vec lightCenter=light.p+(light.u+light.v)*.5;
                    const Vec toLight=lightCenter-hit.p;
                    const double distanceToLight=length(toLight);
                    if(!(distanceToLight>1e-7)) continue;
                    const Vec wi=toLight/distanceToLight;
                    const auto& receiverPrimitive=scene.primitives[size_t(hit.primitive)];
                    const Vec geometricNormal=unit(cross(receiverPrimitive.u,receiverPrimitive.v));
                    const Vec shadingNormal=dot(hit.n,geometricNormal)<0?-hit.n:hit.n;
                    const double cosineSurface=std::max(0.0,dot(shadingNormal,wi));
                    const double cosineLight=std::max(0.0,dot(unit(cross(light.u,light.v)),-wi));
                    if(cosineSurface==0 || cosineLight==0) continue;

                    ++visibilityRows;
                    const double selfTolerance=1e-5;
                    const double originSign=dot(geometricNormal,wi)>=0?1.0:-1.0;
                    const Vec shadowOrigin=hit.p+geometricNormal*(originSign*1e-7);
                    const Vec queryDelta=shadowSegment=="offset-origin"?lightCenter-shadowOrigin:toLight;
                    const double queryDistance=length(queryDelta);
                    const Vec queryDirection=shadowSegment=="offset-origin"?queryDelta/queryDistance:wi;
                    const double endpointTolerance=std::max(1e-5,queryDistance*1e-6);
                    Ray shadow{shadowOrigin,queryDirection,1e-7,queryDistance-2e-7};
                    bool blocked=false; uint32_t blockerPrimitive=missId;
                    double blockerT=std::numeric_limits<double>::infinity();
                    for(size_t primitiveId=0;primitiveId<scene.primitives.size();++primitiveId) {
                        double t=shadow.hi; Vec n;
                        if(!scene.primitives[primitiveId].intersect(shadow,t,n)) continue;
                        if(int(primitiveId)==hit.primitive && t<selfTolerance) continue;
                        if(int(primitiveId)==lightPrimitive && queryDistance-t<=endpointTolerance) continue;
                        if(t<blockerT) { blocked=true; blockerT=t; blockerPrimitive=uint32_t(primitiveId); }
                    }
                    const uint32_t expectedVisibility=blocked?2u:1u;
                    if(blocked) ++cpuBlocked;
                    else {
                        ++cpuVisible;
                        expectedColor=expectedColor+receiverColor*scene.materials[size_t(light.material)].color
                            *(cosineSurface*cosineLight*light.area()/(pi*distanceToLight*distanceToLight));
                    }
                    if(visibilityEnabled) {
                        const auto& gpuRecord=visibilityRecords[lightIndex*pixelCount+index];
                        gpuVisible+=gpuRecord.visible==1; gpuBlocked+=gpuRecord.visible==2;
                        if(gpuRecord.lightPrimitive!=uint32_t(lightPrimitive) ||
                           gpuRecord.sourcePrimitive!=uint32_t(hit.primitive) || gpuRecord.visible!=expectedVisibility)
                            ++visibilityMismatches;
                        const uint32_t expectedBlocker=blocked?blockerPrimitive:missId;
                        if(gpuRecord.blockerPrimitive!=expectedBlocker) ++blockerIdMismatches;
                        if(blocked) {
                            const double blockerTError=std::abs(double(gpuRecord.blockerT)-blockerT);
                            maxBlockerTError=std::max(maxBlockerTError,blockerTError);
                            if(blockerTError>3e-5) ++blockerTOverTolerance;
                        }
                    }
                }
            }
            Vec gpuRgb{gpuColor[0],gpuColor[1],gpuColor[2]};
            double colorError=std::max({std::abs(gpuRgb.x-expectedColor.x),std::abs(gpuRgb.y-expectedColor.y),std::abs(gpuRgb.z-expectedColor.z)});
            maxColorError=std::max(maxColorError,colorError);
            if(colorError>5e-5) ++colorOverTolerance;
            if(fullPrimary) continue;
            if(gpuId==edgeId) { ++edgePixels; continue; }
            if(gpuId!=cpuId) { ++idMismatches; continue; }
            if(!cpuHit) continue;
            float gpuPosition[4],gpuNormal[4]; uint32_t encodedMaterial;
            std::memcpy(gpuPosition,positionPixels+positionRead.footprint.Offset+size_t(y)*positionRead.footprint.Footprint.RowPitch+size_t(x)*16,16);
            std::memcpy(gpuNormal,normalPixels+normalRead.footprint.Offset+size_t(y)*normalRead.footprint.Footprint.RowPitch+size_t(x)*16,16);
            std::memcpy(&encodedMaterial,materialPixels+materialRead.footprint.Offset+size_t(y)*materialRead.footprint.Footprint.RowPitch+size_t(x)*4,4);
            double error=std::abs(double(gpuViewDepth)-hit.t);
            maxDepthError=std::max(maxDepthError,error);
            if(error>3e-5) ++depthOverTolerance;
            Vec gpuP{gpuPosition[0],gpuPosition[1],gpuPosition[2]};
            double positionError=length(gpuP-hit.p);
            maxPositionError=std::max(maxPositionError,positionError);
            if(positionError>3e-5) ++positionOverTolerance;
            Vec gpuN{gpuNormal[0],gpuNormal[1],gpuNormal[2]};
            double normalError=length(gpuN-hit.n);
            maxNormalError=std::max(maxNormalError,normalError);
            if(normalError>3e-5) ++normalOverTolerance;
            if(encodedMaterial==0 || encodedMaterial-1!=uint32_t(scene.primitives[size_t(hit.primitive)].material)) ++materialMismatches;
        }
        idsRead.buffer->Unmap(0,nullptr); depthRead.buffer->Unmap(0,nullptr);
        positionRead.buffer->Unmap(0,nullptr); normalRead.buffer->Unmap(0,nullptr); materialRead.buffer->Unmap(0,nullptr);
        if(visibilityEnabled) visibilityRead.buffer->Unmap(0,nullptr);
        if(gbufferMapped) gbufferRead.buffer->Unmap(0,nullptr);
        std::cout<<"adapter="<<d.adapterName<<" size="<<width<<'x'<<height
                 <<" primary_mode="<<(fullPrimary?"full-dxr":"raster-hybrid")<<" draw_order="<<drawOrder
                 <<" shadow_segment="<<shadowSegment
                 <<" lights="<<lights.size()
                 <<" gpu_primary_shadow_ms="<<gpuMilliseconds;
        if(fullPrimary) std::cout<<" cpu_reference_hits="<<cpuHits;
        else std::cout<<" cpu_hits="<<cpuHits<<" gpu_hits="<<gpuHits<<" edge_fallback="<<edgePixels
                      <<" id_mismatches="<<idMismatches<<" material_mismatches="<<materialMismatches
                      <<" max_ray_distance_error="<<maxDepthError<<" distance_over_3e-5="<<depthOverTolerance
                      <<" max_position_error="<<maxPositionError<<" position_over_3e-5="<<positionOverTolerance
                      <<" max_normal_error="<<maxNormalError<<" normal_over_3e-5="<<normalOverTolerance;
        if(visibilityEnabled) std::cout<<" shadow_rows="<<visibilityRows
                 <<" visibility(cpu/gpu)="<<cpuVisible<<'/'<<gpuVisible
                 <<" visible_blocked="<<cpuBlocked<<'/'<<gpuBlocked
                 <<" visibility_mismatches="<<visibilityMismatches
                 <<" blocker_id_mismatches="<<blockerIdMismatches
                 <<" max_blocker_t_error="<<maxBlockerTError<<" blocker_t_over_3e-5="<<blockerTOverTolerance;
        else std::cout<<" visibility=disabled expected_shadow_rows="<<visibilityRows;
        std::cout<<" max_direct_color_error="<<maxColorError<<" color_over_5e-5="<<colorOverTolerance<<"\n";
        outputRead.buffer->Unmap(0,nullptr);
        if(idMismatches || materialMismatches || depthOverTolerance || positionOverTolerance || normalOverTolerance ||
           (visibilityEnabled && (visibilityMismatches || blockerIdMismatches || blockerTOverTolerance)) || colorOverTolerance) return 1;
        return 0;
    } catch(const std::exception& e) { std::cerr<<"error: "<<e.what()<<'\n'; return 1; }
}
