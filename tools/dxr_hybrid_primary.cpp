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
#include <iostream>
#include <limits>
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

struct Vertex { float p[3]; uint32_t primitive,material; float n[3]; };
struct alignas(16) CameraConstants {
    float eye[4],forward[4],right[4],up[4],projection[4],screen[4];
};
static_assert(sizeof(CameraConstants)==96);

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

} // namespace

int main(int argc,char** argv) {
    try {
        if(argc!=4) {
            std::cerr<<"usage: rt_dxr_hybrid_primary scene.rt primary_vs.dxil primary_ps.dxil\n";
            return 2;
        }
        Scene scene; scene.load(argv[1]); scene.build();
        if(scene.width<=0 || scene.height<=0) throw std::runtime_error("invalid scene dimensions");
        std::vector<Vertex> vertices;
        for(size_t id=0;id<scene.primitives.size();++id) {
            const auto& primitive=scene.primitives[id];
            if(primitive.shape==Shape::Sphere) throw std::runtime_error("hybrid primary probe currently accepts triangles and quads only");
            Vec normal=unit(cross(primitive.u,primitive.v));
            auto vertex=[&](Vec p) {
                vertices.push_back({{float(p.x),float(p.y),float(p.z)},uint32_t(id),uint32_t(primitive.material),
                                     {float(normal.x),float(normal.y),float(normal.z)}});
            };
            vertex(primitive.p); vertex(primitive.p+primitive.u); vertex(primitive.p+primitive.v);
            if(primitive.shape==Shape::Quad) {
                vertex(primitive.p+primitive.u); vertex(primitive.p+primitive.u+primitive.v); vertex(primitive.p+primitive.v);
            }
        }
        if(vertices.empty()) throw std::runtime_error("scene has no rasterizable triangles");
        Device d;
        const UINT width=UINT(scene.width),height=UINT(scene.height);
        const auto frame=makeCameraFrame(scene);
        CameraConstants camera{};
        auto store=[&](float* dst,Vec v) { dst[0]=float(v.x); dst[1]=float(v.y); dst[2]=float(v.z); dst[3]=0; };
        store(camera.eye,frame.eye); store(camera.forward,frame.forward); store(camera.right,frame.right); store(camera.up,frame.up);
        camera.projection[0]=float(frame.scale); camera.projection[1]=float(width)/height;
        camera.projection[2]=0.01f; camera.projection[3]=10000.f;
        camera.screen[0]=float(width); camera.screen[1]=float(height);

        auto vb=d.buffer(vertices.size()*sizeof(Vertex),D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        void* mapped=nullptr; D3D12_RANGE noRead{0,0};
        check(vb->Map(0,&noRead,&mapped),"Map vertex buffer");
        std::memcpy(mapped,vertices.data(),vertices.size()*sizeof(Vertex)); vb->Unmap(0,nullptr);

        auto primitiveTarget=colorTexture(d.device.Get(),width,height,DXGI_FORMAT_R32_UINT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        auto depthOutput=colorTexture(d.device.Get(),width,height,DXGI_FORMAT_R32_FLOAT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        auto positionTarget=colorTexture(d.device.Get(),width,height,DXGI_FORMAT_R32G32B32A32_FLOAT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        auto normalTarget=colorTexture(d.device.Get(),width,height,DXGI_FORMAT_R32G32B32A32_FLOAT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        auto materialTarget=colorTexture(d.device.Get(),width,height,DXGI_FORMAT_R32_UINT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        auto depthBuffer=depthTexture(d.device.Get(),width,height);
        D3D12_DESCRIPTOR_HEAP_DESC rtvDesc{}; rtvDesc.Type=D3D12_DESCRIPTOR_HEAP_TYPE_RTV; rtvDesc.NumDescriptors=5;
        ComPtr<ID3D12DescriptorHeap> rtvHeap; check(d.device->CreateDescriptorHeap(&rtvDesc,IID_PPV_ARGS(&rtvHeap)),"Create RTV heap");
        const UINT rtvStride=d.device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
        auto rtv=rtvHeap->GetCPUDescriptorHandleForHeapStart();
        d.device->CreateRenderTargetView(primitiveTarget.Get(),nullptr,rtv);
        rtv.ptr+=rtvStride; d.device->CreateRenderTargetView(depthOutput.Get(),nullptr,rtv);
        rtv.ptr+=rtvStride; d.device->CreateRenderTargetView(positionTarget.Get(),nullptr,rtv);
        rtv.ptr+=rtvStride; d.device->CreateRenderTargetView(normalTarget.Get(),nullptr,rtv);
        rtv.ptr+=rtvStride; d.device->CreateRenderTargetView(materialTarget.Get(),nullptr,rtv);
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
        const auto vs=readBytes(argv[2]),ps=readBytes(argv[3]);
        D3D12_INPUT_ELEMENT_DESC elements[]={{"POSITION",0,DXGI_FORMAT_R32G32B32_FLOAT,0,0,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
                                              {"PRIMITIVE",0,DXGI_FORMAT_R32_UINT,0,12,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
                                              {"MATERIAL",0,DXGI_FORMAT_R32_UINT,0,16,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
                                              {"NORMAL",0,DXGI_FORMAT_R32G32B32_FLOAT,0,20,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0}};
        D3D12_GRAPHICS_PIPELINE_STATE_DESC pso{}; pso.pRootSignature=root.Get();
        pso.VS={vs.data(),vs.size()}; pso.PS={ps.data(),ps.size()};
        pso.BlendState.AlphaToCoverageEnable=FALSE; pso.BlendState.IndependentBlendEnable=FALSE;
        for(auto& target:pso.BlendState.RenderTarget) { target.RenderTargetWriteMask=D3D12_COLOR_WRITE_ENABLE_ALL; }
        pso.SampleMask=UINT_MAX; pso.RasterizerState.FillMode=D3D12_FILL_MODE_SOLID;
        pso.RasterizerState.CullMode=D3D12_CULL_MODE_NONE; pso.RasterizerState.DepthClipEnable=TRUE;
        pso.DepthStencilState.DepthEnable=TRUE; pso.DepthStencilState.DepthWriteMask=D3D12_DEPTH_WRITE_MASK_ALL;
        pso.DepthStencilState.DepthFunc=D3D12_COMPARISON_FUNC_LESS;
        pso.InputLayout={elements,UINT(std::size(elements))}; pso.PrimitiveTopologyType=D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
        pso.NumRenderTargets=5; pso.RTVFormats[0]=DXGI_FORMAT_R32_UINT; pso.RTVFormats[1]=DXGI_FORMAT_R32_FLOAT;
        pso.RTVFormats[2]=DXGI_FORMAT_R32G32B32A32_FLOAT; pso.RTVFormats[3]=DXGI_FORMAT_R32G32B32A32_FLOAT;
        pso.RTVFormats[4]=DXGI_FORMAT_R32_UINT;
        pso.DSVFormat=DXGI_FORMAT_D32_FLOAT; pso.SampleDesc.Count=1;
        ComPtr<ID3D12PipelineState> pipeline; check(d.device->CreateGraphicsPipelineState(&pso,IID_PPV_ARGS(&pipeline)),"Create raster PSO");

        const float clearDepth=0.f;
        float clearMiss[4]{};
        rtv=rtvHeap->GetCPUDescriptorHandleForHeapStart();
        for(int i=0;i<5;++i) { d.list->ClearRenderTargetView(rtv,clearMiss,0,nullptr); rtv.ptr+=rtvStride; }
        d.list->ClearDepthStencilView(dsvHeap->GetCPUDescriptorHandleForHeapStart(),D3D12_CLEAR_FLAG_DEPTH,1.f,0,0,nullptr);
        rtv=rtvHeap->GetCPUDescriptorHandleForHeapStart(); D3D12_CPU_DESCRIPTOR_HANDLE rtvs[5];
        for(auto& handle:rtvs) { handle=rtv; rtv.ptr+=rtvStride; }
        auto dsvHandle=dsvHeap->GetCPUDescriptorHandleForHeapStart();
        d.list->OMSetRenderTargets(5,rtvs,FALSE,&dsvHandle);
        D3D12_VIEWPORT viewport{0,0,float(width),float(height),0,1}; D3D12_RECT scissor{0,0,LONG(width),LONG(height)};
        d.list->RSSetViewports(1,&viewport); d.list->RSSetScissorRects(1,&scissor);
        d.list->SetPipelineState(pipeline.Get()); d.list->SetGraphicsRootSignature(root.Get());
        d.list->SetGraphicsRoot32BitConstants(0,24,&camera,0);
        D3D12_VERTEX_BUFFER_VIEW view{vb->GetGPUVirtualAddress(),UINT(vertices.size()*sizeof(Vertex)),sizeof(Vertex)};
        d.list->IASetVertexBuffers(0,1,&view); d.list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        d.list->DrawInstanced(UINT(vertices.size()),1,0,0);

        ID3D12Resource* targets[]={primitiveTarget.Get(),depthOutput.Get(),positionTarget.Get(),normalTarget.Get(),materialTarget.Get()};
        D3D12_RESOURCE_BARRIER barriers[5]{};
        for(int i=0;i<5;++i) { barriers[i].Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            barriers[i].Transition.pResource=targets[i];
            barriers[i].Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
            barriers[i].Transition.StateBefore=D3D12_RESOURCE_STATE_RENDER_TARGET;
            barriers[i].Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE; }
        d.list->ResourceBarrier(5,barriers);
        auto idsRead=readbackFor(d,primitiveTarget.Get()); auto depthRead=readbackFor(d,depthOutput.Get());
        auto positionRead=readbackFor(d,positionTarget.Get()); auto normalRead=readbackFor(d,normalTarget.Get());
        auto materialRead=readbackFor(d,materialTarget.Get());
        d.submit();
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

        uint64_t cpuHits=0,gpuHits=0,edgePixels=0,idMismatches=0,depthOverTolerance=0,positionOverTolerance=0,normalOverTolerance=0,materialMismatches=0;
        double maxDepthError=0,maxPositionError=0,maxNormalError=0;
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
        std::cout<<"adapter="<<d.adapterName<<" size="<<width<<'x'<<height<<" cpu_hits="<<cpuHits
                 <<" gpu_hits="<<gpuHits<<" edge_fallback="<<edgePixels<<" id_mismatches="<<idMismatches
                 <<" material_mismatches="<<materialMismatches<<" max_ray_distance_error="<<maxDepthError
                 <<" distance_over_3e-5="<<depthOverTolerance<<" max_position_error="<<maxPositionError
                 <<" position_over_3e-5="<<positionOverTolerance<<" max_normal_error="<<maxNormalError
                 <<" normal_over_3e-5="<<normalOverTolerance<<"\n";
        if(idMismatches || materialMismatches || depthOverTolerance || positionOverTolerance || normalOverTolerance) return 1;
        return 0;
    } catch(const std::exception& e) { std::cerr<<"error: "<<e.what()<<'\n'; return 1; }
}
