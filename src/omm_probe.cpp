#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <dxcapi.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <array>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

using Microsoft::WRL::ComPtr;

extern "C" {
__declspec(dllexport) extern const UINT D3D12SDKVersion = D3D12_PREVIEW_SDK_VERSION;
__declspec(dllexport) extern const char* D3D12SDKPath = ".\\D3D12\\";
}

static void check(HRESULT hr, const char* what) {
    if (FAILED(hr)) throw std::runtime_error(what);
}

static ComPtr<ID3D12Resource> buffer(ID3D12Device* device, uint64_t bytes,
                                     D3D12_HEAP_TYPE heap, D3D12_RESOURCE_STATES state,
                                     D3D12_RESOURCE_FLAGS flags = D3D12_RESOURCE_FLAG_NONE) {
    D3D12_HEAP_PROPERTIES hp{};
    hp.Type = heap;
    hp.CreationNodeMask = hp.VisibleNodeMask = 1;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = bytes;
    desc.Height = 1;
    desc.DepthOrArraySize = 1;
    desc.MipLevels = 1;
    desc.SampleDesc.Count = 1;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    desc.Flags = flags;
    ComPtr<ID3D12Resource> out;
    check(device->CreateCommittedResource(&hp, D3D12_HEAP_FLAG_NONE, &desc, state,
        nullptr, IID_PPV_ARGS(&out)), "CreateCommittedResource");
    return out;
}

static void upload(ID3D12Resource* resource, const void* data, size_t size) {
    void* mapped = nullptr;
    D3D12_RANGE range{0, 0};
    check(resource->Map(0, &range, &mapped), "Map upload buffer");
    memcpy(mapped, data, size);
    resource->Unmap(0, nullptr);
}

static uint32_t expectedHit(float x, float y, uint8_t opacityBits) {
    // Triangle vertices are (-1,-1), (1,-1), (0,1). These formulas invert
    // the affine map to barycentrics (w0,w1,w2).
    const float w2 = (y + 1.f) * 0.5f;
    const float w1 = (x + 1.f - w2) * 0.5f;
    const float w0 = 1.f - w1 - w2;
    if (std::abs(w0 - 0.5f) < 1e-5f || std::abs(w1 - 0.5f) < 1e-5f ||
        std::abs(w2 - 0.5f) < 1e-5f)
        throw std::runtime_error("Probe ray lies on a microtriangle boundary");
    const uint32_t cell = w0 > 0.5f ? 0u : w1 > 0.5f ? 2u : w2 > 0.5f ? 3u : 1u;
    return (opacityBits >> cell) & 1u;
}

// OC1 level 1 order is v0, center, v1, v2. Alpha is affine in
// barycentric space, so its extrema on each cell occur at its vertices.
static uint8_t bakeAffineLevel1(const std::array<float, 3>& a, float cutoff) {
    const float m01 = (a[0] + a[1]) * 0.5f;
    const float m12 = (a[1] + a[2]) * 0.5f;
    const float m20 = (a[2] + a[0]) * 0.5f;
    const std::array<std::array<float, 3>, 4> cells = {{
        {{a[0], m01, m20}}, {{m01, m12, m20}},
        {{m01, a[1], m12}}, {{m20, m12, a[2]}}
    }};
    uint8_t packed = 0;
    for (size_t i = 0; i < cells.size(); ++i) {
        const auto& c = cells[i];
        const auto bounds = std::minmax_element(c.begin(), c.end());
        const float mean = (c[0] + c[1] + c[2]) / 3.f;
        // 0 transparent, 1 opaque, 2 unknown-transparent, 3 unknown-opaque.
        const unsigned state = *bounds.first >= cutoff ? 1u :
            *bounds.second < cutoff ? 0u : mean >= cutoff ? 3u : 2u;
        packed |= static_cast<uint8_t>(state << (2 * i));
    }
    return packed;
}

// R32_FLOAT, bilinear filtering, clamp addressing, mip 0. The triangle's
// texture coordinates are (w1,w2). Bound each cell by its UV rectangle.
static std::array<float, 4> textureAlpha = {1.f, 0.f, .25f, .85f};
static float sampleAlpha(float u, float v) {
    const float x=std::clamp(2*u-.5f,0.f,1.f), y=std::clamp(2*v-.5f,0.f,1.f);
    return (1-y)*((1-x)*textureAlpha[0]+x*textureAlpha[1])+
           y*((1-x)*textureAlpha[2]+x*textureAlpha[3]);
}
// The repeat case uses UV = uvScale * barycentrics + offset, with texel-center
// breakpoints extending across both positive and negative periods.
static float sampleWrappedAlpha(float u,float v,unsigned uvScale) {
    float x=2*(float(uvScale)*u+.125f)-.5f, y=2*(float(uvScale)*v-.375f)-.5f;
    int ix=int(std::floor(x)),iy=int(std::floor(y));
    x-=std::floor(x); y-=std::floor(y);
    auto texel=[](int a,int b) { return textureAlpha[((b%2+2)%2)*2+(a%2+2)%2]; };
    return (1-y)*((1-x)*texel(ix,iy)+x*texel(ix+1,iy))+
           y*((1-x)*texel(ix,iy+1)+x*texel(ix+1,iy+1));
}
static uint8_t bakeTextureLevel1(float cutoff) {
    // Bilinear extrema on each rectangle between texel-center breakpoints
    // occur at its corners. Including points outside the triangle is safe.
    const std::array<std::array<float,4>,4> boxes = {{
        {{0, .5f, 0, .5f}}, {{0, .5f, 0, .5f}},
        {{.5f, 1, 0, .5f}}, {{0, .5f, .5f, 1}}
    }};
    uint8_t packed=0;
    for(size_t i=0;i<boxes.size();++i) {
        const auto& b=boxes[i];
        float lo=1,hi=0;
        for(float u : {b[0], b[1], std::clamp(.25f,b[0],b[1]), std::clamp(.75f,b[0],b[1])})
            for(float v : {b[2], b[3], std::clamp(.25f,b[2],b[3]), std::clamp(.75f,b[2],b[3])}) {
                float a=sampleAlpha(u,v); lo=std::min(lo,a); hi=std::max(hi,a);
            }
        // Leave a margin for sampler interpolation precision.
        unsigned state=lo>=cutoff+5e-3f ? 1u : hi<cutoff-5e-3f ? 0u : 2u;
        packed|=uint8_t(state<<(2*i));
    }
    return packed;
}

// Map an interior barycentric point to the OC1 space-filling-curve index.
// Work in the integer grid at the requested subdivision level. The two
// index bit planes are interleaved one bit at a time.
static unsigned micromapIndex(float u,float v,unsigned level) {
    const unsigned n=1u<<level;
    unsigned iu=std::min(unsigned(u*n),n-1), iv=std::min(unsigned(v*n),n-1);
    const unsigned sum=iu+iv;
    if(sum>=n) iu-=sum-n+1;
    unsigned iw=~(iu+iv);
    if((u*n-std::floor(u*n))+(v*n-std::floor(v*n))>=1 && sum<n-1) --iw;
    const unsigned mask=n-1, low=~(iu^iw)&mask, diagonal=(iu^iv)&low;
    unsigned parity=diagonal;
    for(unsigned shift=1;shift<level;shift*=2) parity^=parity>>shift;
    const unsigned high=((parity^iu)&~low)|diagonal;
    unsigned index=0;
    for(unsigned bit=0;bit<level;++bit) {
        index|=((low>>bit)&1u)<<(2*bit);
        index|=((high>>bit)&1u)<<(2*bit+1);
    }
    return index;
}

static std::vector<uint8_t> bakeTexture(unsigned level,float cutoff,bool wrap,unsigned uvScale) {
    const unsigned n=1u<<level, count=n*n;
    std::vector<uint8_t> bytes((2*count+7)/8),seen(count);
    auto cell=[&](unsigned x,unsigned y,bool inverted) {
        const float a=float(x)/n,b=float(y)/n,d=1.f/n;
        const float u=a+(inverted ? 2*d/3 : d/3);
        const float v=b+(inverted ? 2*d/3 : d/3);
        unsigned index=micromapIndex(u,v,level);
        if(index>=count || seen[index]++) throw std::runtime_error("Invalid micromap index permutation");
        // Both orientations have the same bounding rectangle.
        float lo=1,hi=0;
        std::vector<float> us={a,a+d},vs={b,b+d};
        if(wrap) {
            for(int k=-2;k<=int(2*uvScale+2);++k) {
                float u=(k+.25f)/(2*float(uvScale));
                float v=(k+1.25f)/(2*float(uvScale));
                if(u>a && u<a+d) us.push_back(u);
                if(v>b && v<b+d) vs.push_back(v);
            }
        } else {
            for(float t : {.25f,.75f}) {
                us.push_back(std::clamp(t,a,a+d));
                vs.push_back(std::clamp(t,b,b+d));
            }
        }
        for(float su : us)
            for(float sv : vs) {
                float value=wrap ? sampleWrappedAlpha(su,sv,uvScale) : sampleAlpha(su,sv);
                lo=std::min(lo,value); hi=std::max(hi,value);
            }
        unsigned state=lo>=cutoff+5e-3f ? 1u : hi<cutoff-5e-3f ? 0u : 2u;
        bytes[index/4]|=uint8_t(state<<(2*(index%4)));
    };
    for(unsigned y=0;y<n;++y) for(unsigned x=0;x<n-y;++x) {
        cell(x,y,false);
        if(x+y+1<n) cell(x,y,true);
    }
    if(std::count(seen.begin(),seen.end(),uint8_t(1))!=count)
        throw std::runtime_error("Incomplete micromap index permutation");
    return bytes;
}

static ComPtr<IDxcBlob> loadShader(bool noOmm, bool anyHit) {
    ComPtr<IDxcUtils> utils;
    check(DxcCreateInstance(CLSID_DxcUtils, IID_PPV_ARGS(&utils)), "Create DXC utils");
    ComPtr<IDxcBlobEncoding> binary;
    const std::wstring shaderPath = [noOmm, anyHit] {
        std::string path = anyHit ? RT_OMM_ANYHIT_SHADER_PATH : RT_OMM_SHADER_PATH;
        if(noOmm && !anyHit) path+=".noomm";
        return std::wstring(path.begin(), path.end());
    }();
    std::ifstream file(shaderPath, std::ios::binary | std::ios::ate);
    if (!file) throw std::runtime_error("Cannot open compiled OMM shader");
    const auto size = file.tellg();
    if (size <= 0) throw std::runtime_error("Compiled OMM shader is empty");
    std::vector<char> bytes(static_cast<size_t>(size));
    file.seekg(0);
    file.read(bytes.data(), size);
    if (!file) throw std::runtime_error("Cannot read compiled OMM shader");
    check(utils->CreateBlob(bytes.data(), static_cast<UINT32>(bytes.size()), DXC_CP_ACP, &binary), "Create OMM shader blob");
    ComPtr<IDxcBlob> result;
    check(binary.As(&result), "Query OMM shader blob");
    return result;
}

int main(int argc, char** argv) {
    try {
        const std::string mode=argc>1 ? argv[1] : "";
        bool bench=false,dense=false;
        std::string dumpPath;
        unsigned level=1;
        unsigned tiles=1;
        unsigned uvScale=2;
        bool wrap=false;
        std::string alphaPattern="mixed";
        const bool textureBaseline=mode=="--texture-baseline";
        const bool textureAnyHit=mode=="--texture-anyhit";
        const bool noOmm=mode=="--texture-no-omm" || textureAnyHit;
        const bool texture=textureBaseline || noOmm || mode=="--texture";
        const bool affine=mode=="--affine";
        for(int i=2;i<argc;++i) {
            std::string option=argv[i];
            if(option=="--bench" && texture) bench=true;
            else if(option=="--wrap" && texture) wrap=true;
            else if(option=="--uv-scale" && texture && i+1<argc) {
                int n=std::stoi(argv[++i]);
                if(n<1 || n>16) throw std::runtime_error("UV scale must be 1..16");
                uvScale=unsigned(n);
            }
            else if(option=="--dense" && texture) dense=true;
            else if(option=="--dump" && texture && i+1<argc) dumpPath=argv[++i];
            else if(option=="--tiles" && texture && i+1<argc) {
                int n=std::stoi(argv[++i]);
                if(n<1 || n>16) throw std::runtime_error("Tiles must be 1..16");
                tiles=unsigned(n);
            }
            else if(option=="--level" && texture && i+1<argc) {
                int n=std::stoi(argv[++i]);
                if(n<0 || n>5) throw std::runtime_error("Level must be 0..5");
                level=unsigned(n);
            } else if(option=="--alpha-pattern" && texture && i+1<argc) {
                alphaPattern=argv[++i];
                if(alphaPattern=="mixed") textureAlpha={1.f,0.f,.25f,.85f};
                else if(alphaPattern=="checker") textureAlpha={1.f,0.f,0.f,1.f};
                else if(alphaPattern=="threshold") textureAlpha={.349f,.351f,.351f,.349f};
                else if(alphaPattern=="opaque") textureAlpha={1.f,1.f,1.f,1.f};
                else if(alphaPattern=="transparent") textureAlpha={0.f,0.f,0.f,0.f};
                else throw std::runtime_error("Alpha pattern must be mixed, checker, threshold, opaque, or transparent");
            } else throw std::runtime_error("Invalid OMM probe option");
        }
        if(argc>1 && !affine && !texture)
            throw std::runtime_error("Usage: rt_omm_probe [--affine|--texture|--texture-baseline|--texture-no-omm|--texture-anyhit] [--level 0..5] [--alpha-pattern mixed|checker|threshold|opaque|transparent] [--tiles 1..16] [--wrap --uv-scale 1..16] [--dense] [--bench]");
        if(dense && tiles>4) throw std::runtime_error("Dense mode supports up to 4x4 tiles");
        if(dense && bench) throw std::runtime_error("Dense validation and benchmarking are separate");
        ComPtr<IDXGIFactory6> factory;
        check(CreateDXGIFactory2(0, IID_PPV_ARGS(&factory)), "CreateDXGIFactory2");
        ComPtr<ID3D12Device5> device;
        D3D12_FEATURE_DATA_D3D12_OPTIONS5 options{};
        for (UINT i = 0;; ++i) {
            ComPtr<IDXGIAdapter1> adapter;
            HRESULT hr = factory->EnumAdapterByGpuPreference(i, DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE,
                                                              IID_PPV_ARGS(&adapter));
            if (hr == DXGI_ERROR_NOT_FOUND) break;
            check(hr, "EnumAdapterByGpuPreference");
            DXGI_ADAPTER_DESC1 desc{};
            adapter->GetDesc1(&desc);
            if (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) continue;
            ComPtr<ID3D12Device> base;
            hr = D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_12_1, IID_PPV_ARGS(&base));
            if (FAILED(hr)) continue;
            check(base.As(&device), "Query ID3D12Device5");
            check(device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS5, &options, sizeof(options)),
                  "Check raytracing tier");
            break;
        }
        if (!device) throw std::runtime_error("No hardware D3D12 device");
        if (options.RaytracingTier < D3D12_RAYTRACING_TIER_1_2) {
            std::cout << "omm_supported=0 reason=DXR_tier_below_1.2\n";
            return 0;
        }

        ComPtr<ID3D12Device8> device8;
        check(device.As(&device8), "Query ID3D12Device8");
        ComPtr<ID3D12GraphicsCommandList4> list;
        // Device creation details below use a direct queue and allocator.
        ComPtr<ID3D12CommandQueue> queue;
        D3D12_COMMAND_QUEUE_DESC queueDesc{};
        queueDesc.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
        check(device->CreateCommandQueue(&queueDesc, IID_PPV_ARGS(&queue)), "CreateCommandQueue");
        ComPtr<ID3D12CommandAllocator> allocator;
        check(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&allocator)),
              "CreateCommandAllocator");
        check(device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, allocator.Get(), nullptr,
                                        IID_PPV_ARGS(&list)), "CreateCommandList");

        auto shader = loadShader(noOmm, textureAnyHit);
        D3D12_DESCRIPTOR_RANGE range{};
        range.RangeType = D3D12_DESCRIPTOR_RANGE_TYPE_SRV;
        range.NumDescriptors = 2;
        range.BaseShaderRegister = 0;
        range.RegisterSpace = 0;
        range.OffsetInDescriptorsFromTableStart = D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND;
        D3D12_ROOT_PARAMETER parameters[3]{};
        parameters[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        parameters[0].DescriptorTable.NumDescriptorRanges = 1;
        parameters[0].DescriptorTable.pDescriptorRanges = &range;
        parameters[0].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
        parameters[1].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;
        parameters[1].Descriptor.ShaderRegister = 0;
        parameters[1].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
        parameters[2].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        parameters[2].Constants.ShaderRegister = 0;
        parameters[2].Constants.Num32BitValues = 5;
        parameters[2].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
        D3D12_ROOT_SIGNATURE_DESC rootDesc{};
        rootDesc.NumParameters = 3;
        rootDesc.pParameters = parameters;
        rootDesc.Flags = D3D12_ROOT_SIGNATURE_FLAG_NONE;
        D3D12_STATIC_SAMPLER_DESC sampler{};
        sampler.Filter=D3D12_FILTER_MIN_MAG_LINEAR_MIP_POINT;
        sampler.AddressU=sampler.AddressV=sampler.AddressW=wrap ? D3D12_TEXTURE_ADDRESS_MODE_WRAP : D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
        sampler.MaxLOD=D3D12_FLOAT32_MAX;
        sampler.ComparisonFunc=D3D12_COMPARISON_FUNC_ALWAYS;
        sampler.ShaderRegister=0;
        sampler.ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        rootDesc.NumStaticSamplers=1; rootDesc.pStaticSamplers=&sampler;
        ComPtr<ID3DBlob> rootBytes, rootErrors;
        check(D3D12SerializeRootSignature(&rootDesc, D3D_ROOT_SIGNATURE_VERSION_1, &rootBytes, &rootErrors),
              "Serialize probe root signature");
        ComPtr<ID3D12RootSignature> root;
        check(device->CreateRootSignature(0, rootBytes->GetBufferPointer(), rootBytes->GetBufferSize(),
                                          IID_PPV_ARGS(&root)), "Create probe root signature");
        ComPtr<ID3D12PipelineState> pso;
        ComPtr<ID3D12StateObject> anyHitState;
        ComPtr<ID3D12Resource> raygenRecord, missRecord, hitRecord;
        D3D12_DISPATCH_RAYS_DESC anyHitDispatch{};
        if(textureAnyHit) {
            D3D12_DXIL_LIBRARY_DESC library{};
            library.DXILLibrary={shader->GetBufferPointer(),shader->GetBufferSize()};
            D3D12_HIT_GROUP_DESC hit{};
            hit.HitGroupExport=L"HitGroup";
            hit.Type=D3D12_HIT_GROUP_TYPE_TRIANGLES;
            hit.AnyHitShaderImport=L"AnyHit";
            hit.ClosestHitShaderImport=L"ClosestHit";
            D3D12_GLOBAL_ROOT_SIGNATURE globalRoot{root.Get()};
            D3D12_RAYTRACING_SHADER_CONFIG shaderConfig{sizeof(uint32_t)*2,sizeof(float)*2};
            D3D12_RAYTRACING_PIPELINE_CONFIG pipelineConfig{1};
            D3D12_STATE_SUBOBJECT subobjects[]={
                {D3D12_STATE_SUBOBJECT_TYPE_DXIL_LIBRARY,&library},
                {D3D12_STATE_SUBOBJECT_TYPE_HIT_GROUP,&hit},
                {D3D12_STATE_SUBOBJECT_TYPE_GLOBAL_ROOT_SIGNATURE,&globalRoot},
                {D3D12_STATE_SUBOBJECT_TYPE_RAYTRACING_SHADER_CONFIG,&shaderConfig},
                {D3D12_STATE_SUBOBJECT_TYPE_RAYTRACING_PIPELINE_CONFIG,&pipelineConfig}};
            D3D12_STATE_OBJECT_DESC stateDesc{D3D12_STATE_OBJECT_TYPE_RAYTRACING_PIPELINE,
                UINT(std::size(subobjects)),subobjects};
            check(device->CreateStateObject(&stateDesc,IID_PPV_ARGS(&anyHitState)),"Create AnyHit RTPSO");
            ComPtr<ID3D12StateObjectProperties> properties;
            check(anyHitState.As(&properties),"AnyHit state properties");
            const void* raygenId=properties->GetShaderIdentifier(L"RayGen");
            const void* missId=properties->GetShaderIdentifier(L"Miss");
            const void* hitId=properties->GetShaderIdentifier(L"HitGroup");
            if(!raygenId || !missId || !hitId) throw std::runtime_error("AnyHit shader identifier missing");
            constexpr UINT recordBytes=D3D12_SHADER_IDENTIFIER_SIZE_IN_BYTES;
            raygenRecord=buffer(device.Get(),D3D12_RAYTRACING_SHADER_TABLE_BYTE_ALIGNMENT,
                D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
            missRecord=buffer(device.Get(),D3D12_RAYTRACING_SHADER_TABLE_BYTE_ALIGNMENT,
                D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
            hitRecord=buffer(device.Get(),D3D12_RAYTRACING_SHADER_TABLE_BYTE_ALIGNMENT,
                D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
            upload(raygenRecord.Get(),raygenId,recordBytes);
            upload(missRecord.Get(),missId,recordBytes);
            upload(hitRecord.Get(),hitId,recordBytes);
            anyHitDispatch.RayGenerationShaderRecord={raygenRecord->GetGPUVirtualAddress(),recordBytes};
            anyHitDispatch.MissShaderTable={missRecord->GetGPUVirtualAddress(),recordBytes,recordBytes};
            anyHitDispatch.HitGroupTable={hitRecord->GetGPUVirtualAddress(),recordBytes,recordBytes};
        } else {
            D3D12_COMPUTE_PIPELINE_STATE_DESC psoDesc{};
            psoDesc.pRootSignature = root.Get();
            psoDesc.CS = {shader->GetBufferPointer(), shader->GetBufferSize()};
            check(device->CreateComputePipelineState(&psoDesc, IID_PPV_ARGS(&pso)), "Create probe PSO");
        }
        D3D12_DESCRIPTOR_HEAP_DESC heapDesc{};
        heapDesc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
        heapDesc.NumDescriptors = 2;
        heapDesc.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        ComPtr<ID3D12DescriptorHeap> heap;
        check(device->CreateDescriptorHeap(&heapDesc, IID_PPV_ARGS(&heap)), "Create probe descriptor heap");

        // Level 1 has four microtriangles. OC1_2_STATE uses one bit per microtriangle.
        // At level 1 the curve visits the v0, center, v1, then v2 subtriangles.
        // Bits 0 and 2 are opaque; the center and v2 cells are transparent.
        const uint8_t opaqueLevel1 = textureBaseline ? 0xaa : texture ? bakeTextureLevel1(.35f) :
            affine ? bakeAffineLevel1({0.f, 1.f, 0.f}, 0.35f) : 0x05;
        std::vector<uint8_t> packed(1,opaqueLevel1);
        if(texture) {
            packed=bakeTexture(level,.35f,wrap,uvScale);
            if(!wrap && level==1 && packed[0]!=bakeTextureLevel1(.35f))
                throw std::runtime_error("Level 1 bake mismatch");
            if(textureBaseline) std::fill(packed.begin(),packed.end(),uint8_t(0xaa));
        }
        const auto format = (affine || texture) ? D3D12_RAYTRACING_OPACITY_MICROMAP_FORMAT_OC1_4_STATE :
                                     D3D12_RAYTRACING_OPACITY_MICROMAP_FORMAT_OC1_2_STATE;
        D3D12_RAYTRACING_OPACITY_MICROMAP_DESC ommDesc{};
        ommDesc.ByteOffset = 0;
        ommDesc.SubdivisionLevel = level;
        ommDesc.Format = format;
        D3D12_RAYTRACING_OPACITY_MICROMAP_HISTOGRAM_ENTRY histogram{};
        histogram.Count = 1;
        histogram.SubdivisionLevel = level;
        histogram.Format = format;
        ComPtr<ID3D12Resource> raw,descs,ommArray,arrayScratch;
        D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO arraySizes{};
        D3D12_RESOURCE_BARRIER barrier{};
        barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
        ComPtr<ID3D12QueryHeap> buildTiming;
        ComPtr<ID3D12Resource> buildTimestamps;
        if(bench) {
            D3D12_QUERY_HEAP_DESC q{}; q.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP; q.Count=4;
            check(device->CreateQueryHeap(&q,IID_PPV_ARGS(&buildTiming)),"Create build timestamp heap");
            buildTimestamps=buffer(device.Get(),32,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        }
        D3D12_RESOURCE_BARRIER globalUav{}; globalUav.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;
        if(!noOmm) {
            raw = buffer(device.Get(), (packed.size()+127)&~size_t(127), D3D12_HEAP_TYPE_UPLOAD,
                              D3D12_RESOURCE_STATE_GENERIC_READ);
            upload(raw.Get(), packed.data(), packed.size());
            descs = buffer(device.Get(), sizeof(ommDesc), D3D12_HEAP_TYPE_UPLOAD,
                                D3D12_RESOURCE_STATE_GENERIC_READ);
            upload(descs.Get(), &ommDesc, sizeof(ommDesc));

            D3D12_RAYTRACING_OPACITY_MICROMAP_ARRAY_DESC arrayDesc{};
            arrayDesc.NumOmmHistogramEntries = 1;
            arrayDesc.pOmmHistogram = &histogram;
            arrayDesc.InputBuffer = raw->GetGPUVirtualAddress();
            arrayDesc.PerOmmDescs.StartAddress = descs->GetGPUVirtualAddress();
            arrayDesc.PerOmmDescs.StrideInBytes = sizeof(ommDesc);
            D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS arrayInputs{};
            arrayInputs.Type = D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_OPACITY_MICROMAP_ARRAY;
            arrayInputs.DescsLayout = D3D12_ELEMENTS_LAYOUT_ARRAY;
            arrayInputs.NumDescs = 1;
            arrayInputs.pOpacityMicromapArrayDesc = &arrayDesc;
            D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_DESC arrayBuild{};
            arrayBuild.Inputs = arrayInputs;
            device->GetRaytracingAccelerationStructurePrebuildInfo(&arrayInputs, &arraySizes);
            if (!arraySizes.ResultDataMaxSizeInBytes) throw std::runtime_error("Invalid OMM array prebuild size");
            ommArray = buffer(device.Get(), arraySizes.ResultDataMaxSizeInBytes,
                D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE,
                D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
            arrayScratch = buffer(device.Get(), arraySizes.ScratchDataSizeInBytes,
                D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
            arrayBuild.DestAccelerationStructureData = ommArray->GetGPUVirtualAddress();
            arrayBuild.ScratchAccelerationStructureData = arrayScratch->GetGPUVirtualAddress();
            list->BuildRaytracingAccelerationStructure(&arrayBuild, 0, nullptr);
            barrier.UAV.pResource = ommArray.Get();
            list->ResourceBarrier(1, &barrier);
            if(bench) {
                list->EndQuery(buildTiming.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
                for(unsigned i=0;i<64;++i) {
                    list->BuildRaytracingAccelerationStructure(&arrayBuild,0,nullptr);
                    list->ResourceBarrier(1,&globalUav);
                }
                list->EndQuery(buildTiming.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
            }
        } else if(bench) {
            list->EndQuery(buildTiming.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
            list->EndQuery(buildTiming.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
        }

        ComPtr<ID3D12Resource> alphaTexture, alphaUpload;
        if(texture) {
            D3D12_HEAP_PROPERTIES hp{}; hp.Type=D3D12_HEAP_TYPE_DEFAULT;
            hp.CreationNodeMask=hp.VisibleNodeMask=1;
            D3D12_RESOURCE_DESC td{}; td.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;
            td.Width=2; td.Height=2; td.DepthOrArraySize=1; td.MipLevels=1;
            td.Format=DXGI_FORMAT_R32_FLOAT; td.SampleDesc.Count=1;
            check(device->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&td,
                D3D12_RESOURCE_STATE_COPY_DEST,nullptr,IID_PPV_ARGS(&alphaTexture)), "Create alpha texture");
            D3D12_PLACED_SUBRESOURCE_FOOTPRINT footprint{};
            UINT rows=0; UINT64 rowBytes=0,totalBytes=0;
            device->GetCopyableFootprints(&td,0,1,0,&footprint,&rows,&rowBytes,&totalBytes);
            alphaUpload=buffer(device.Get(),totalBytes,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
            void* data=nullptr; D3D12_RANGE empty{0,0};
            check(alphaUpload->Map(0,&empty,&data),"Map alpha upload");
            for(unsigned y=0;y<2;++y)
                memcpy(static_cast<char*>(data)+footprint.Offset+y*footprint.Footprint.RowPitch,
                       textureAlpha.data()+2*y,2*sizeof(float));
            alphaUpload->Unmap(0,nullptr);
            D3D12_TEXTURE_COPY_LOCATION dst{},src{};
            dst.pResource=alphaTexture.Get(); dst.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
            src.pResource=alphaUpload.Get(); src.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
            src.PlacedFootprint=footprint;
            list->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
            D3D12_RESOURCE_BARRIER transition{}; transition.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            transition.Transition.pResource=alphaTexture.Get();
            transition.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
            transition.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_DEST;
            transition.Transition.StateAfter=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
            list->ResourceBarrier(1,&transition);
        }

        std::vector<float> vertices;
        const std::array<float,9> baseVertices={-1,-1,0, 1,-1,0, 0,1,0};
        for(unsigned y=0;y<tiles;++y) for(unsigned x=0;x<tiles;++x)
            for(unsigned i=0;i<9;++i)
                vertices.push_back(baseVertices[i]+(i%3==0 ? 3.f*x : i%3==1 ? 3.f*y : 0.f));
        auto vertexBuffer = buffer(device.Get(), vertices.size()*sizeof(float), D3D12_HEAP_TYPE_UPLOAD,
                                   D3D12_RESOURCE_STATE_GENERIC_READ);
        upload(vertexBuffer.Get(), vertices.data(), vertices.size()*sizeof(float));
        D3D12_RAYTRACING_GEOMETRY_TRIANGLES_DESC triangles{};
        triangles.VertexBuffer.StartAddress = vertexBuffer->GetGPUVirtualAddress();
        triangles.VertexBuffer.StrideInBytes = sizeof(float) * 3;
        triangles.VertexCount = 3*tiles*tiles;
        triangles.VertexFormat = DXGI_FORMAT_R32G32B32_FLOAT;
        triangles.IndexFormat = DXGI_FORMAT_UNKNOWN;
        triangles.Transform3x4 = 0;
        D3D12_RAYTRACING_GEOMETRY_OMM_LINKAGE_DESC linkage{};
        linkage.OpacityMicromapIndexFormat = DXGI_FORMAT_UNKNOWN;
        linkage.OpacityMicromapArray = noOmm ? 0 : ommArray->GetGPUVirtualAddress();
        ComPtr<ID3D12Resource> ommIndices;
        if(!noOmm && tiles>1) {
            std::vector<uint32_t> indices(tiles*tiles,0);
            ommIndices=buffer(device.Get(),indices.size()*sizeof(uint32_t),D3D12_HEAP_TYPE_UPLOAD,
                              D3D12_RESOURCE_STATE_GENERIC_READ);
            upload(ommIndices.Get(),indices.data(),indices.size()*sizeof(uint32_t));
            linkage.OpacityMicromapIndexFormat=DXGI_FORMAT_R32_UINT;
            linkage.OpacityMicromapIndexBuffer.StartAddress=ommIndices->GetGPUVirtualAddress();
            linkage.OpacityMicromapIndexBuffer.StrideInBytes=sizeof(uint32_t);
        }
        D3D12_RAYTRACING_GEOMETRY_DESC geometry{};
        geometry.Type = noOmm ? D3D12_RAYTRACING_GEOMETRY_TYPE_TRIANGLES : D3D12_RAYTRACING_GEOMETRY_TYPE_OMM_TRIANGLES;
        geometry.Flags = D3D12_RAYTRACING_GEOMETRY_FLAG_NONE;
        if(noOmm) geometry.Triangles=triangles;
        else {
            geometry.OmmTriangles.pTriangles = &triangles;
            geometry.OmmTriangles.pOmmLinkage = &linkage;
        }
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS blasInputs{};
        blasInputs.Type = D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL;
        blasInputs.Flags = D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_TRACE;
        blasInputs.DescsLayout = D3D12_ELEMENTS_LAYOUT_ARRAY;
        blasInputs.NumDescs = 1;
        blasInputs.pGeometryDescs = &geometry;
        D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO blasSizes{};
        device->GetRaytracingAccelerationStructurePrebuildInfo(&blasInputs, &blasSizes);
        if (!blasSizes.ResultDataMaxSizeInBytes) throw std::runtime_error("Invalid BLAS prebuild size");
        auto blas = buffer(device.Get(), blasSizes.ResultDataMaxSizeInBytes,
            D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE,
            D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto blasScratch = buffer(device.Get(), blasSizes.ScratchDataSizeInBytes,
            D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
            D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_DESC blasBuild{};
        blasBuild.Inputs = blasInputs;
        blasBuild.DestAccelerationStructureData = blas->GetGPUVirtualAddress();
        blasBuild.ScratchAccelerationStructureData = blasScratch->GetGPUVirtualAddress();
        list->BuildRaytracingAccelerationStructure(&blasBuild, 0, nullptr);
        barrier.UAV.pResource = blas.Get();
        list->ResourceBarrier(1, &barrier);
        if(bench) {
            list->EndQuery(buildTiming.Get(),D3D12_QUERY_TYPE_TIMESTAMP,2);
            for(unsigned i=0;i<64;++i) {
                list->BuildRaytracingAccelerationStructure(&blasBuild,0,nullptr);
                list->ResourceBarrier(1,&globalUav);
            }
            list->EndQuery(buildTiming.Get(),D3D12_QUERY_TYPE_TIMESTAMP,3);
            list->ResolveQueryData(buildTiming.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,4,buildTimestamps.Get(),0);
        }

        auto tlasInput = buffer(device.Get(), sizeof(D3D12_RAYTRACING_INSTANCE_DESC),
                                D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
        D3D12_RAYTRACING_INSTANCE_DESC instance{};
        instance.Transform[0][0] = instance.Transform[1][1] = instance.Transform[2][2] = 1.f;
        instance.InstanceMask = 0xff;
        instance.AccelerationStructure = blas->GetGPUVirtualAddress();
        upload(tlasInput.Get(), &instance, sizeof(instance));
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS tlasInputs{};
        tlasInputs.Type = D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL;
        tlasInputs.Flags = D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_TRACE;
        tlasInputs.DescsLayout = D3D12_ELEMENTS_LAYOUT_ARRAY;
        tlasInputs.NumDescs = 1;
        tlasInputs.InstanceDescs = tlasInput->GetGPUVirtualAddress();
        D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO tlasSizes{};
        device->GetRaytracingAccelerationStructurePrebuildInfo(&tlasInputs, &tlasSizes);
        auto tlas = buffer(device.Get(), tlasSizes.ResultDataMaxSizeInBytes,
            D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE,
            D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto tlasScratch = buffer(device.Get(), tlasSizes.ScratchDataSizeInBytes,
            D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
            D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_DESC tlasBuild{};
        tlasBuild.Inputs = tlasInputs;
        tlasBuild.DestAccelerationStructureData = tlas->GetGPUVirtualAddress();
        tlasBuild.ScratchAccelerationStructureData = tlasScratch->GetGPUVirtualAddress();
        list->BuildRaytracingAccelerationStructure(&tlasBuild, 0, nullptr);
        barrier.UAV.pResource = tlas.Get();
        list->ResourceBarrier(1, &barrier);

        const UINT side=dense ? 128u : 16u;
        const UINT perTile=texture ? side*side : 8u;
        const UINT rayCount=perTile*tiles*tiles;
        const UINT workCount=bench ? std::max(65536u,rayCount) : rayCount;
        auto resultBuffer = buffer(device.Get(), sizeof(uint32_t) * workCount, D3D12_HEAP_TYPE_DEFAULT,
            D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        auto readback = buffer(device.Get(), sizeof(uint32_t) * workCount, D3D12_HEAP_TYPE_READBACK,
            D3D12_RESOURCE_STATE_COPY_DEST);
        D3D12_SHADER_RESOURCE_VIEW_DESC srv{};
        srv.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        srv.ViewDimension = D3D12_SRV_DIMENSION_RAYTRACING_ACCELERATION_STRUCTURE;
        srv.RaytracingAccelerationStructure.Location = tlas->GetGPUVirtualAddress();
        auto cpu = heap->GetCPUDescriptorHandleForHeapStart();
        device->CreateShaderResourceView(nullptr, &srv, cpu);
        cpu.ptr += device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
        {
            D3D12_SHADER_RESOURCE_VIEW_DESC alphaSrv{};
            alphaSrv.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
            alphaSrv.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D;
            alphaSrv.Format=DXGI_FORMAT_R32_FLOAT;
            alphaSrv.Texture2D.MipLevels=1;
            device->CreateShaderResourceView(alphaTexture.Get(),&alphaSrv,cpu);
        }
        if(textureAnyHit) list->SetPipelineState1(anyHitState.Get());
        else list->SetPipelineState(pso.Get());
        list->SetComputeRootSignature(root.Get());
        ID3D12DescriptorHeap* heaps[] = {heap.Get()};
        list->SetDescriptorHeaps(1, heaps);
        list->SetComputeRootDescriptorTable(0, heap->GetGPUDescriptorHandleForHeapStart());
        list->SetComputeRootUnorderedAccessView(1, resultBuffer->GetGPUVirtualAddress());
        const UINT constants[]={texture ? 2u : affine ? 1u : 0u,dense ? 1u : 0u,tiles,wrap ? 1u : 0u,uvScale};
        list->SetComputeRoot32BitConstants(2,5,constants,0);
        anyHitDispatch.Width=workCount;
        anyHitDispatch.Height=1;
        anyHitDispatch.Depth=1;
        auto dispatch=[&]() {
            if(textureAnyHit) list->DispatchRays(&anyHitDispatch);
            else list->Dispatch(workCount/8,1,1);
        };
        ComPtr<ID3D12QueryHeap> timing;
        ComPtr<ID3D12Resource> timestamps;
        if(bench) {
            D3D12_QUERY_HEAP_DESC q{}; q.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP; q.Count=2;
            check(device->CreateQueryHeap(&q,IID_PPV_ARGS(&timing)),"Create timestamp heap");
            timestamps=buffer(device.Get(),16,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
            dispatch();
            barrier.UAV.pResource=resultBuffer.Get();
            list->ResourceBarrier(1,&barrier);
            list->EndQuery(timing.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
            for(unsigned i=0;i<64;++i) {
                dispatch();
                list->ResourceBarrier(1,&barrier);
            }
            list->EndQuery(timing.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
            list->ResolveQueryData(timing.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,2,timestamps.Get(),0);
        } else dispatch();
        barrier.UAV.pResource = resultBuffer.Get();
        list->ResourceBarrier(1, &barrier);
        D3D12_RESOURCE_BARRIER toCopy{};
        toCopy.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        toCopy.Transition.pResource = resultBuffer.Get();
        toCopy.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        toCopy.Transition.StateBefore = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
        toCopy.Transition.StateAfter = D3D12_RESOURCE_STATE_COPY_SOURCE;
        list->ResourceBarrier(1, &toCopy);
        list->CopyResource(readback.Get(), resultBuffer.Get());
        check(list->Close(), "Close command list");
        ID3D12CommandList* lists[] = {list.Get()};
        queue->ExecuteCommandLists(1, lists);
        ComPtr<ID3D12Fence> fence;
        check(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence)), "CreateFence");
        check(queue->Signal(fence.Get(), 1), "Signal fence");
        HANDLE event = CreateEventW(nullptr, FALSE, FALSE, nullptr);
        if (!event) throw std::runtime_error("CreateEvent");
        if (fence->GetCompletedValue() < 1) {
            check(fence->SetEventOnCompletion(1, event), "SetEventOnCompletion");
            WaitForSingleObject(event, INFINITE);
        }
        CloseHandle(event);
        double gpuMs=0,ommBuildMs=0,blasBuildMs=0;
        if(bench) {
            UINT64 frequency=0;
            check(queue->GetTimestampFrequency(&frequency),"Get timestamp frequency");
            void* data=nullptr; D3D12_RANGE range{0,16};
            check(timestamps->Map(0,&range,&data),"Map timestamps");
            const auto* t=static_cast<const uint64_t*>(data);
            gpuMs=1000.*double(t[1]-t[0])/double(frequency)/64.;
            timestamps->Unmap(0,nullptr);
            D3D12_RANGE buildRange{0,32};
            check(buildTimestamps->Map(0,&buildRange,&data),"Map build timestamps");
            t=static_cast<const uint64_t*>(data);
            if(!noOmm) ommBuildMs=1000.*double(t[1]-t[0])/double(frequency)/64.;
            blasBuildMs=1000.*double(t[3]-t[2])/double(frequency)/64.;
            buildTimestamps->Unmap(0,nullptr);
        }
        struct Point { float x, y; };
        const Point points[8] = {{-0.6f,-0.6f}, {0.6f,-0.6f}, {0.f,0.6f}, {-0.4f,-0.4f},
                                 {0.4f,-0.4f}, {0.f,0.4f}, {0.f,-0.34f}, {0.f,0.8f}};
        std::vector<uint32_t> expected(rayCount);
        for (size_t i = 0; i < rayCount; ++i) {
            if (texture) {
                size_t probe=i%perTile;
                float w1=(float(probe%side)+.37f)/side, w2=(float(probe/side)+.61f)/side;
                if(w1+w2>1) { w1=1-w1; w2=1-w2; }
                expected[i]=(wrap ? sampleWrappedAlpha(w1,w2,uvScale) : sampleAlpha(w1,w2))>=.35f ? 1u : 0u;
            } else if (affine) {
                const float w2 = (points[i].y + 1.f) * 0.5f;
                const float w1 = (points[i].x + 1.f - w2) * 0.5f;
                expected[i] = w1 >= 0.35f ? 1u : 0u;
            } else expected[i] = expectedHit(points[i].x, points[i].y, opaqueLevel1);
        }
        void* mapped = nullptr;
        D3D12_RANGE readRange{0, sizeof(uint32_t)*rayCount};
        check(readback->Map(0, &readRange, &mapped), "Map ray results");
        const auto* actual = static_cast<const uint32_t*>(mapped);
        bool passed = true;
        unsigned candidateCount = 0;
        unsigned nearCutoff=0;
        for (size_t i = 0; i < rayCount; ++i) {
            if((actual[i]&1u)!=expected[i]) {
                size_t probe=i%perTile;
                float u=(float(probe%side)+.37f)/side,v=(float(probe/side)+.61f)/side;
                if(u+v>1) { u=1-u; v=1-v; }
                // Texture filtering has implementation-dependent precision.
                // Dense probes also compare against a GPU non-OMM dump.
                if(texture && (dense || tiles>1) && std::abs((wrap ? sampleWrappedAlpha(u,v,uvScale) : sampleAlpha(u,v))-.35f)<.006f) ++nearCutoff;
                else passed=false;
            }
            candidateCount += actual[i] >> 8;
        }
        passed = passed && (affine ? candidateCount > 0 : texture || candidateCount == 0);
        if(texture) passed=passed && ((textureBaseline || noOmm) ? candidateCount==rayCount : candidateCount<=rayCount);
        if (!passed) {
            unsigned mismatches=0;
            float maxGap=0;
            for(size_t i=0;i<rayCount;++i) if((actual[i]&1u)!=expected[i]) {
                size_t probe=i%perTile;
                float u=(float(probe%side)+.37f)/side,v=(float(probe/side)+.61f)/side;
                if(u+v>1) { u=1-u; v=1-v; }
                if(texture) maxGap=std::max(maxGap,std::abs((wrap ? sampleWrappedAlpha(u,v,uvScale) : sampleAlpha(u,v))-.35f));
                if(mismatches<12) std::cerr<<"ray="<<i<<" actual="<<actual[i]<<" expected="<<expected[i]<<"\n";
                ++mismatches;
            }
            std::cerr<<"mismatches="<<mismatches<<" max_alpha_gap="<<maxGap<<" candidates="<<candidateCount<<"\n";
        }
        D3D12_RANGE written{0, 0};
        if(!dumpPath.empty()) {
            std::ofstream out(dumpPath,std::ios::binary);
            out.exceptions(std::ios::badbit|std::ios::failbit);
            for(size_t i=0;i<rayCount;++i) out.put(char(actual[i]&1u));
        }
        readback->Unmap(0, &written);
        if (!passed) throw std::runtime_error("OMM ray results differ from expected mask");
        std::cout << "omm_supported=1 array_bytes=" << arraySizes.ResultDataMaxSizeInBytes
                  << " blas_bytes=" << blasSizes.ResultDataMaxSizeInBytes
                  << " alpha_pattern=" << alphaPattern
                  << " subdivision=" << level << " tiles=" << tiles << " triangles=" << tiles*tiles
                  << " uv_scale=" << uvScale
                  << " states=" << ((affine || texture) ? 4 : 2)
                  << " packed=" << unsigned(packed[0]) << " input_bytes=" << packed.size()
                  << " rays=" << rayCount << " hits="
                  << std::count(std::begin(expected), std::end(expected), 1u)
                  << " candidates=" << candidateCount
                  << " cpu_mask=independent cpu_near_cutoff=" << nearCutoff << " verify=ok";
        if(bench) std::cout << " bench_rays="<<workCount<<" repeats=64 gpu_ms=" << gpuMs
                            << " omm_build_ms=" << ommBuildMs << " blas_build_ms=" << blasBuildMs;
        std::cout << "\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "OMM probe failed: " << e.what() << "\n";
        return 1;
    }
}
