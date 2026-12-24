#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <NRI.h>
#include <Extensions/NRIWrapperD3D12.h>
#include <Extensions/NRIHelper.h>
#include <NRD.h>
#include <NRDIntegration.h>
#include <NRDIntegration.hpp>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iostream>
#include <limits>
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
static void require(bool ok, const char* what) {
    if (!ok) throw std::runtime_error(what);
}

static float halfToFloat(uint16_t h) {
    const float sign = (h & 0x8000u) ? -1.0f : 1.0f;
    const uint32_t exponent = (h >> 10) & 0x1fu;
    const uint32_t mantissa = h & 0x3ffu;
    if (exponent == 0) return sign * std::ldexp(static_cast<float>(mantissa), -24);
    if (exponent == 31) return mantissa ? std::numeric_limits<float>::quiet_NaN() : sign * INFINITY;
    return sign * std::ldexp(1.0f + static_cast<float>(mantissa) / 1024.0f,
                             static_cast<int>(exponent) - 15);
}

static ComPtr<ID3D12Resource> texture(ID3D12Device* device, UINT width, UINT height, DXGI_FORMAT format,
                                      D3D12_RESOURCE_STATES state, bool uav = false) {
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_DEFAULT;
    heap.CreationNodeMask = heap.VisibleNodeMask = 1;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    desc.Width = width;
    desc.Height = height;
    desc.DepthOrArraySize = 1;
    desc.MipLevels = 1;
    desc.Format = format;
    desc.SampleDesc.Count = 1;
    desc.Layout = D3D12_TEXTURE_LAYOUT_UNKNOWN;
    desc.Flags = uav ? D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS : D3D12_RESOURCE_FLAG_NONE;
    ComPtr<ID3D12Resource> out;
    check(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, state,
        nullptr, IID_PPV_ARGS(&out)), "Create NRD probe texture");
    return out;
}

static ComPtr<ID3D12Resource> buffer(ID3D12Device* device, UINT64 bytes, D3D12_HEAP_TYPE type,
                                     D3D12_RESOURCE_STATES state) {
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = type;
    heap.CreationNodeMask = heap.VisibleNodeMask = 1;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = bytes;
    desc.Height = 1;
    desc.DepthOrArraySize = 1;
    desc.MipLevels = 1;
    desc.SampleDesc.Count = 1;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    ComPtr<ID3D12Resource> out;
    check(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, state,
        nullptr, IID_PPV_ARGS(&out)), "Create AOV upload buffer");
    return out;
}

static std::vector<float> loadAov(const std::string& path, UINT width, UINT height) {
    const size_t floatCount = size_t(width) * height * 16;
    std::vector<float> values(floatCount);
    std::ifstream file(path, std::ios::binary | std::ios::ate);
    if (!file || file.tellg() != std::streamoff(floatCount * sizeof(float)))
        throw std::runtime_error("AOV file size must be width * height * 64 bytes");
    file.seekg(0);
    file.read(reinterpret_cast<char*>(values.data()), std::streamsize(floatCount * sizeof(float)));
    if (!file) throw std::runtime_error("Cannot read probe 7 AOV file");
    return values;
}

static std::vector<char> loadShader(const char* path) {
    std::ifstream file(path, std::ios::binary | std::ios::ate);
    if (!file || file.tellg() <= 0) throw std::runtime_error("Cannot open compiled NRD pack shader");
    const size_t size = static_cast<size_t>(file.tellg());
    std::vector<char> bytes(size);
    file.seekg(0);
    file.read(bytes.data(), std::streamsize(size));
    if (!file) throw std::runtime_error("Cannot read compiled NRD pack shader");
    return bytes;
}

static nrd::Resource wrap(ID3D12Resource* resource, DXGI_FORMAT format,
                          nrd::ResourceType slot, nrd::ResourceSnapshot& snapshot,
                          nri::AccessLayoutStage state) {
    nrd::Resource r{};
    r.d3d12.resource = resource;
    r.d3d12.format = static_cast<DXGIFormat>(format);
    r.state = state;
    snapshot.SetResource(slot, r);
    return r;
}

int main(int argc, char** argv) {
    try {
        std::string aovPath;
        UINT width = 64, height = 64;
        if ((argc == 4 || argc == 5) && std::string(argv[1]) == "--aov") {
            aovPath = argv[2];
            width = static_cast<UINT>(std::stoul(argv[3]));
            if (argc > 4) height = static_cast<UINT>(std::stoul(argv[4]));
            else height = width;
            if (width == 0 || height == 0 || width > 4096 || height > 4096)
                throw std::runtime_error("AOV dimensions must be in 1..4096");
        } else if (argc != 1) {
            throw std::runtime_error("Usage: rt_nrd_probe [--aov probe7.aov.raw width [height]]");
        }
        const bool useAov = !aovPath.empty();
        const std::vector<float> rawValues = useAov ? loadAov(aovPath, width, height) : std::vector<float>{};
        ComPtr<IDXGIFactory6> factory;
        check(CreateDXGIFactory2(0, IID_PPV_ARGS(&factory)), "CreateDXGIFactory2");
        ComPtr<ID3D12Device> device;
        for (UINT i = 0;; ++i) {
            ComPtr<IDXGIAdapter1> adapter;
            HRESULT hr = factory->EnumAdapterByGpuPreference(i, DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE,
                                                              IID_PPV_ARGS(&adapter));
            if (hr == DXGI_ERROR_NOT_FOUND) break;
            check(hr, "EnumAdapterByGpuPreference");
            DXGI_ADAPTER_DESC1 desc{};
            adapter->GetDesc1(&desc);
            if (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) continue;
            hr = D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_12_0, IID_PPV_ARGS(&device));
            if (SUCCEEDED(hr)) break;
        }
        require(device != nullptr, "No hardware D3D12 device");

        D3D12_COMMAND_QUEUE_DESC queueDesc{};
        queueDesc.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
        ComPtr<ID3D12CommandQueue> queue;
        check(device->CreateCommandQueue(&queueDesc, IID_PPV_ARGS(&queue)), "Create direct queue");
        ComPtr<ID3D12CommandAllocator> allocator;
        check(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&allocator)),
              "Create command allocator");
        ComPtr<ID3D12GraphicsCommandList> list;
        check(device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, allocator.Get(), nullptr,
                                        IID_PPV_ARGS(&list)), "Create command list");

        nri::QueueFamilyD3D12Desc family{};
        ID3D12CommandQueue* queues[] = {queue.Get()};
        family.d3d12Queues = queues;
        family.queueNum = 1;
        family.queueType = nri::QueueType::GRAPHICS;
        nri::DeviceCreationD3D12Desc wrapped{};
        wrapped.d3d12Device = device.Get();
        wrapped.queueFamilies = &family;
        wrapped.queueFamilyNum = 1;
        wrapped.disableNVAPIInitialization = true;

        nrd::DenoiserDesc denoiser{0, nrd::Denoiser::RELAX_DIFFUSE_SPECULAR};
        nrd::InstanceCreationDesc instance{};
        instance.denoisers = &denoiser;
        instance.denoisersNum = 1;
        nrd::IntegrationCreationDesc integrationDesc{};
        strcpy_s(integrationDesc.name, useAov ? "probe7-relax-input" : "synthetic-relax-probe");
        integrationDesc.resourceWidth = static_cast<uint16_t>(width);
        integrationDesc.resourceHeight = static_cast<uint16_t>(height);
        integrationDesc.queuedFrameNum = 1;
        integrationDesc.autoWaitForIdle = false;
        nrd::Integration integration;
        require(integration.RecreateD3D12(integrationDesc, instance, wrapped) == nrd::Result::SUCCESS,
                "NRD/NRI RecreateD3D12 failed");

        const nrd::NormalEncoding normalEncoding = nrd::GetLibraryDesc()->normalEncoding;
        DXGI_FORMAT normalFormat = DXGI_FORMAT_R10G10B10A2_UNORM;
        if (normalEncoding == nrd::NormalEncoding::RGBA8_UNORM) normalFormat = DXGI_FORMAT_R8G8B8A8_UNORM;
        else if (normalEncoding == nrd::NormalEncoding::RGBA8_SNORM) normalFormat = DXGI_FORMAT_R8G8B8A8_SNORM;
        else if (normalEncoding == nrd::NormalEncoding::RGBA16_UNORM) normalFormat = DXGI_FORMAT_R16G16B16A16_UNORM;
        else if (normalEncoding == nrd::NormalEncoding::RGBA16_SNORM) normalFormat = DXGI_FORMAT_R16G16B16A16_SNORM;

        auto noisyDiffuse = texture(device.Get(), width, height, DXGI_FORMAT_R16G16B16A16_FLOAT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, true);
        auto noisySpecular = texture(device.Get(), width, height, DXGI_FORMAT_R16G16B16A16_FLOAT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, true);
        auto normal = texture(device.Get(), width, height, normalFormat, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, true);
        auto viewZ = texture(device.Get(), width, height, DXGI_FORMAT_R16_FLOAT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, true);
        auto motion = texture(device.Get(), width, height, DXGI_FORMAT_R16G16_FLOAT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, true);
        auto diffuseOut = texture(device.Get(), width, height, DXGI_FORMAT_R16G16B16A16_FLOAT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, true);
        auto specularOut = texture(device.Get(), width, height, DXGI_FORMAT_R16G16B16A16_FLOAT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, true);
        ComPtr<ID3D12Resource> rawTexture, uploadTexture;
        D3D12_PLACED_SUBRESOURCE_FOOTPRINT rawFootprint{};
        UINT rawRows = 0;
        UINT64 rawRowBytes = 0, rawUploadBytes = 0;
        if (useAov) {
            D3D12_RESOURCE_DESC rawDesc{};
            rawDesc.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
            rawDesc.Width = width;
            rawDesc.Height = height * 4;
            rawDesc.DepthOrArraySize = 1;
            rawDesc.MipLevels = 1;
            rawDesc.Format = DXGI_FORMAT_R32G32B32A32_FLOAT;
            rawDesc.SampleDesc.Count = 1;
            rawDesc.Layout = D3D12_TEXTURE_LAYOUT_UNKNOWN;
            D3D12_HEAP_PROPERTIES defaultHeap{};
            defaultHeap.Type = D3D12_HEAP_TYPE_DEFAULT;
            defaultHeap.CreationNodeMask = defaultHeap.VisibleNodeMask = 1;
            check(device->CreateCommittedResource(&defaultHeap, D3D12_HEAP_FLAG_NONE, &rawDesc,
                D3D12_RESOURCE_STATE_COPY_DEST, nullptr, IID_PPV_ARGS(&rawTexture)), "Create packed AOV source texture");
            device->GetCopyableFootprints(&rawDesc, 0, 1, 0, &rawFootprint, &rawRows, &rawRowBytes, &rawUploadBytes);
            uploadTexture = buffer(device.Get(), rawUploadBytes, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ);
            void* mapped = nullptr;
            D3D12_RANGE noRead{0, 0};
            check(uploadTexture->Map(0, &noRead, &mapped), "Map AOV upload buffer");
            std::memset(mapped, 0, static_cast<size_t>(rawUploadBytes));
            const size_t planeFloats = size_t(width) * height * 4;
            for (UINT row = 0; row < height * 4; ++row) {
                const size_t sourceOffset = size_t(row / height) * planeFloats + size_t(row % height) * width * 4;
                std::memcpy(static_cast<char*>(mapped) + rawFootprint.Offset + size_t(row) * rawFootprint.Footprint.RowPitch,
                    rawValues.data() + sourceOffset, size_t(width) * 4 * sizeof(float));
            }
            uploadTexture->Unmap(0, nullptr);
        }
        D3D12_DESCRIPTOR_HEAP_DESC heapDesc{};
        heapDesc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
        heapDesc.NumDescriptors = 6;
        heapDesc.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        ComPtr<ID3D12DescriptorHeap> heap;
        check(device->CreateDescriptorHeap(&heapDesc, IID_PPV_ARGS(&heap)), "Create synthetic input UAV heap");
        const UINT descriptorSize = device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
        auto cpu = heap->GetCPUDescriptorHandleForHeapStart();
        auto gpu = heap->GetGPUDescriptorHandleForHeapStart();
        if (useAov) {
            D3D12_SHADER_RESOURCE_VIEW_DESC srv{};
            srv.Format = DXGI_FORMAT_R32G32B32A32_FLOAT;
            srv.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2D;
            srv.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
            srv.Texture2D.MipLevels = 1;
            device->CreateShaderResourceView(rawTexture.Get(), &srv, cpu);
            cpu.ptr += descriptorSize;
        }
        ID3D12Resource* inputs[] = {noisyDiffuse.Get(), noisySpecular.Get(), normal.Get(), viewZ.Get(), motion.Get()};
        for (UINT i = 0; i < 5; ++i) {
            D3D12_UNORDERED_ACCESS_VIEW_DESC uav{};
            uav.ViewDimension = D3D12_UAV_DIMENSION_TEXTURE2D;
            uav.Format = i == 2 ? normalFormat : i == 3 ? DXGI_FORMAT_R16_FLOAT : i == 4 ? DXGI_FORMAT_R16G16_FLOAT : DXGI_FORMAT_R16G16B16A16_FLOAT;
            device->CreateUnorderedAccessView(inputs[i], nullptr, &uav, cpu);
            cpu.ptr += descriptorSize;
        }
        const float diffuseClear[4] = {0.25f, 0.18f, 0.1f, 1.0f};
        const float specularClear[4] = {0.05f, 0.06f, 0.08f, 1.0f};
        const float normalClear[4] = {0.5f, 0.5f, 0.0f, 0.25f};
        const float depthClear[4] = {2.0f, 0, 0, 0};
        const float motionClear[4] = {0, 0, 0, 0};
        ID3D12DescriptorHeap* heaps[] = {heap.Get()};
        list->SetDescriptorHeaps(1, heaps);
        if (useAov) {
            D3D12_TEXTURE_COPY_LOCATION source{};
            source.pResource = uploadTexture.Get();
            source.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
            source.PlacedFootprint = rawFootprint;
            D3D12_TEXTURE_COPY_LOCATION destination{};
            destination.pResource = rawTexture.Get();
            destination.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
            destination.SubresourceIndex = 0;
            list->CopyTextureRegion(&destination, 0, 0, 0, &source, nullptr);
            D3D12_RESOURCE_BARRIER rawBarrier{};
            rawBarrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            rawBarrier.Transition.pResource = rawTexture.Get();
            rawBarrier.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
            rawBarrier.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_DEST;
            rawBarrier.Transition.StateAfter = D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
            list->ResourceBarrier(1, &rawBarrier);

            D3D12_DESCRIPTOR_RANGE ranges[2]{};
            ranges[0].RangeType = D3D12_DESCRIPTOR_RANGE_TYPE_SRV;
            ranges[0].NumDescriptors = 1;
            ranges[0].BaseShaderRegister = 0;
            ranges[0].OffsetInDescriptorsFromTableStart = D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND;
            ranges[1].RangeType = D3D12_DESCRIPTOR_RANGE_TYPE_UAV;
            ranges[1].NumDescriptors = 5;
            ranges[1].BaseShaderRegister = 0;
            ranges[1].OffsetInDescriptorsFromTableStart = D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND;
            D3D12_ROOT_PARAMETER parameter{};
            parameter.ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
            parameter.DescriptorTable.NumDescriptorRanges = 2;
            parameter.DescriptorTable.pDescriptorRanges = ranges;
            parameter.ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
            D3D12_ROOT_SIGNATURE_DESC rootDesc{};
            rootDesc.NumParameters = 1;
            rootDesc.pParameters = &parameter;
            ComPtr<ID3DBlob> rootBytes, rootErrors;
            check(D3D12SerializeRootSignature(&rootDesc, D3D_ROOT_SIGNATURE_VERSION_1, &rootBytes, &rootErrors),
                  "Serialize NRD pack root signature");
            ComPtr<ID3D12RootSignature> root;
            check(device->CreateRootSignature(0, rootBytes->GetBufferPointer(), rootBytes->GetBufferSize(),
                                               IID_PPV_ARGS(&root)), "Create NRD pack root signature");
            const auto packShader = loadShader(RT_NRD_PACK_SHADER_PATH);
            D3D12_COMPUTE_PIPELINE_STATE_DESC psoDesc{};
            psoDesc.pRootSignature = root.Get();
            psoDesc.CS = {packShader.data(), packShader.size()};
            ComPtr<ID3D12PipelineState> pso;
            check(device->CreateComputePipelineState(&psoDesc, IID_PPV_ARGS(&pso)), "Create NRD pack pipeline");
            list->SetComputeRootSignature(root.Get());
            list->SetPipelineState(pso.Get());
            list->SetComputeRootDescriptorTable(0, gpu);
            list->Dispatch((width + 7) / 8, (height + 7) / 8, 1);
        } else {
            cpu = heap->GetCPUDescriptorHandleForHeapStart();
            for (UINT i = 0; i < 5; ++i) {
                D3D12_GPU_DESCRIPTOR_HANDLE gpuHandle = gpu;
                gpuHandle.ptr += static_cast<UINT64>(i + 1) * descriptorSize;
                D3D12_CPU_DESCRIPTOR_HANDLE cpuHandle = cpu;
                cpuHandle.ptr += static_cast<SIZE_T>(i + 1) * descriptorSize;
                const float* value = i == 0 ? diffuseClear : i == 1 ? specularClear : i == 2 ? normalClear : i == 3 ? depthClear : motionClear;
                list->ClearUnorderedAccessViewFloat(gpuHandle, cpuHandle, inputs[i], value, 0, nullptr);
            }
        }
        D3D12_RESOURCE_BARRIER toRead[5]{};
        for (UINT i = 0; i < 5; ++i) {
            toRead[i].Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            toRead[i].Transition.pResource = inputs[i];
            toRead[i].Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
            toRead[i].Transition.StateBefore = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
            toRead[i].Transition.StateAfter = D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
        }
        list->ResourceBarrier(5, toRead);
        check(list->Close(), "Close synthetic input command list");

        ComPtr<ID3D12Fence> fence;
        check(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence)), "Create fence");
        HANDLE eventHandle = CreateEventW(nullptr, FALSE, FALSE, nullptr);
        require(eventHandle != nullptr, "Create fence event");
        ID3D12CommandList* lists[] = {list.Get()};
        queue->ExecuteCommandLists(1, lists);
        check(queue->Signal(fence.Get(), 1), "Signal fence");
        if (fence->GetCompletedValue() < 1) {
            check(fence->SetEventOnCompletion(1, eventHandle), "Set fence event");
            WaitForSingleObject(eventHandle, INFINITE);
        }
        check(allocator->Reset(), "Reset allocator");
        check(list->Reset(allocator.Get(), nullptr), "Reset command list");

        nrd::CommonSettings common{};
        common.resourceSize[0] = common.rectSize[0] = static_cast<uint16_t>(width);
        common.resourceSize[1] = common.rectSize[1] = static_cast<uint16_t>(height);
        common.denoisingRange = 10.0f;
        common.accumulationMode = nrd::AccumulationMode::RESTART;
        common.viewToClipMatrix[0] = common.viewToClipMatrix[5] = 1.0f;
        common.viewToClipMatrix[10] = common.viewToClipMatrix[11] = 1.0f;
        common.viewToClipMatrix[15] = 1.0f;
        common.viewToClipMatrixPrev[0] = common.viewToClipMatrixPrev[5] = 1.0f;
        common.viewToClipMatrixPrev[10] = common.viewToClipMatrixPrev[11] = 1.0f;
        common.viewToClipMatrixPrev[15] = 1.0f;
        common.worldToViewMatrix[0] = common.worldToViewMatrix[5] = common.worldToViewMatrix[10] = common.worldToViewMatrix[15] = 1.0f;
        common.worldToViewMatrixPrev[0] = common.worldToViewMatrixPrev[5] = common.worldToViewMatrixPrev[10] = common.worldToViewMatrixPrev[15] = 1.0f;
        integration.NewFrame();
        require(integration.SetCommonSettings(common) == nrd::Result::SUCCESS, "SetCommonSettings failed");

        nrd::ResourceSnapshot snapshot{};
        snapshot.restoreInitialState = true;
        const nri::AccessLayoutStage readState{nri::AccessBits::SHADER_RESOURCE,
            nri::Layout::SHADER_RESOURCE, nri::StageBits::COMPUTE_SHADER};
        const nri::AccessLayoutStage writeState{nri::AccessBits::SHADER_RESOURCE_STORAGE,
            nri::Layout::SHADER_RESOURCE_STORAGE, nri::StageBits::COMPUTE_SHADER};
        wrap(noisyDiffuse.Get(), DXGI_FORMAT_R16G16B16A16_FLOAT, nrd::ResourceType::IN_DIFF_RADIANCE_HITDIST, snapshot, readState);
        wrap(noisySpecular.Get(), DXGI_FORMAT_R16G16B16A16_FLOAT, nrd::ResourceType::IN_SPEC_RADIANCE_HITDIST, snapshot, readState);
        wrap(normal.Get(), normalFormat, nrd::ResourceType::IN_NORMAL_ROUGHNESS, snapshot, readState);
        wrap(viewZ.Get(), DXGI_FORMAT_R16_FLOAT, nrd::ResourceType::IN_VIEWZ, snapshot, readState);
        wrap(motion.Get(), DXGI_FORMAT_R16G16_FLOAT, nrd::ResourceType::IN_MV, snapshot, readState);
        wrap(diffuseOut.Get(), DXGI_FORMAT_R16G16B16A16_FLOAT, nrd::ResourceType::OUT_DIFF_RADIANCE_HITDIST, snapshot, writeState);
        wrap(specularOut.Get(), DXGI_FORMAT_R16G16B16A16_FLOAT, nrd::ResourceType::OUT_SPEC_RADIANCE_HITDIST, snapshot, writeState);
        const nrd::Identifier id = 0;
        nri::CommandBufferD3D12Desc commandBuffer{};
        commandBuffer.d3d12CommandList = list.Get();
        commandBuffer.d3d12CommandAllocator = allocator.Get();
        integration.DenoiseD3D12(&id, 1, commandBuffer, snapshot);
        D3D12_RESOURCE_BARRIER outputBarriers[2]{};
        ID3D12Resource* outputs[] = {diffuseOut.Get(), specularOut.Get()};
        D3D12_PLACED_SUBRESOURCE_FOOTPRINT outputFootprints[2]{};
        UINT outputRows[2]{};
        UINT64 outputRowBytes[2]{}, outputSizes[2]{};
        ComPtr<ID3D12Resource> outputReadbacks[2];
        for (UINT i = 0; i < 2; ++i) {
            const D3D12_RESOURCE_DESC outputDesc = outputs[i]->GetDesc();
            device->GetCopyableFootprints(&outputDesc, 0, 1, 0, &outputFootprints[i], &outputRows[i],
                                          &outputRowBytes[i], &outputSizes[i]);
            outputReadbacks[i] = buffer(device.Get(), outputSizes[i], D3D12_HEAP_TYPE_READBACK,
                                        D3D12_RESOURCE_STATE_COPY_DEST);
            outputBarriers[i].Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            outputBarriers[i].Transition.pResource = outputs[i];
            outputBarriers[i].Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
            outputBarriers[i].Transition.StateBefore = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
            outputBarriers[i].Transition.StateAfter = D3D12_RESOURCE_STATE_COPY_SOURCE;
        }
        list->ResourceBarrier(2, outputBarriers);
        for (UINT i = 0; i < 2; ++i) {
            D3D12_TEXTURE_COPY_LOCATION source{};
            source.pResource = outputs[i];
            source.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
            source.SubresourceIndex = 0;
            D3D12_TEXTURE_COPY_LOCATION destination{};
            destination.pResource = outputReadbacks[i].Get();
            destination.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
            destination.PlacedFootprint = outputFootprints[i];
            list->CopyTextureRegion(&destination, 0, 0, 0, &source, nullptr);
        }
        check(list->Close(), "Close NRD command list");
        lists[0] = list.Get();
        queue->ExecuteCommandLists(1, lists);
        check(queue->Signal(fence.Get(), 2), "Signal NRD fence");
        if (fence->GetCompletedValue() < 2) {
            check(fence->SetEventOnCompletion(2, eventHandle), "Set NRD fence event");
            WaitForSingleObject(eventHandle, INFINITE);
        }
        CloseHandle(eventHandle);
        double outputSum = 0.0;
        size_t outputFinite = 0, outputNonzero = 0;
        for (UINT i = 0; i < 2; ++i) {
            void* mapped = nullptr;
            D3D12_RANGE range{0, static_cast<SIZE_T>(outputSizes[i])};
            check(outputReadbacks[i]->Map(0, &range, &mapped), "Map NRD output readback");
            for (UINT y = 0; y < height; ++y) {
                const auto* row = reinterpret_cast<const uint16_t*>(static_cast<const char*>(mapped) +
                    outputFootprints[i].Offset + size_t(y) * outputFootprints[i].Footprint.RowPitch);
                for (UINT x = 0; x < width; ++x) {
                    for (UINT c = 0; c < 4; ++c) {
                        const float value = halfToFloat(row[x * 4 + c]);
                        if (std::isfinite(value)) {
                            ++outputFinite;
                            outputSum += std::abs(value);
                            outputNonzero += value != 0.0f;
                        }
                    }
                }
            }
            outputReadbacks[i]->Unmap(0, nullptr);
        }
        require(outputFinite == size_t(width) * height * 8, "NRD output contains non-finite half values");
        require(outputNonzero != 0, "NRD output is entirely zero");
        std::cout << "nrd_probe=ok denoiser=RELAX_DIFFUSE_SPECULAR size=" << width << 'x' << height
                  << " input=" << (useAov ? "probe7" : "synthetic")
                  << " output_finite=" << outputFinite << " output_nonzero=" << outputNonzero
                  << " output_abs_sum=" << outputSum
                  << " same_device=1 same_queue=1 quality_claim=0\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "nrd_probe=failed reason=" << e.what() << "\n";
        return 1;
    }
}
