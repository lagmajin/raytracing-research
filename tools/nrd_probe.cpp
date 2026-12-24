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
#include <cstdint>
#include <iostream>
#include <stdexcept>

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

static ComPtr<ID3D12Resource> texture(ID3D12Device* device, DXGI_FORMAT format,
                                      D3D12_RESOURCE_STATES state, bool uav = false) {
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_DEFAULT;
    heap.CreationNodeMask = heap.VisibleNodeMask = 1;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    desc.Width = 64;
    desc.Height = 64;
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

int main() {
    try {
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
        strcpy_s(integrationDesc.name, "synthetic-relax-probe");
        integrationDesc.resourceWidth = integrationDesc.resourceHeight = 64;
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

        auto noisyDiffuse = texture(device.Get(), DXGI_FORMAT_R16G16B16A16_FLOAT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, true);
        auto noisySpecular = texture(device.Get(), DXGI_FORMAT_R16G16B16A16_FLOAT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, true);
        auto normal = texture(device.Get(), normalFormat, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, true);
        auto viewZ = texture(device.Get(), DXGI_FORMAT_R16_FLOAT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, true);
        auto motion = texture(device.Get(), DXGI_FORMAT_R16G16_FLOAT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, true);
        auto diffuseOut = texture(device.Get(), DXGI_FORMAT_R16G16B16A16_FLOAT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, true);
        auto specularOut = texture(device.Get(), DXGI_FORMAT_R16G16B16A16_FLOAT, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, true);
        D3D12_DESCRIPTOR_HEAP_DESC heapDesc{};
        heapDesc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
        heapDesc.NumDescriptors = 5;
        heapDesc.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        ComPtr<ID3D12DescriptorHeap> heap;
        check(device->CreateDescriptorHeap(&heapDesc, IID_PPV_ARGS(&heap)), "Create synthetic input UAV heap");
        const UINT descriptorSize = device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
        auto cpu = heap->GetCPUDescriptorHandleForHeapStart();
        auto gpu = heap->GetGPUDescriptorHandleForHeapStart();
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
        list->SetDescriptorHeaps(1, heap.GetAddressOf());
        cpu = heap->GetCPUDescriptorHandleForHeapStart();
        for (UINT i = 0; i < 5; ++i) {
            D3D12_GPU_DESCRIPTOR_HANDLE gpuHandle = gpu;
            gpuHandle.ptr += static_cast<UINT64>(i) * descriptorSize;
            D3D12_CPU_DESCRIPTOR_HANDLE cpuHandle = cpu;
            cpuHandle.ptr += static_cast<SIZE_T>(i) * descriptorSize;
            const float* value = i == 0 ? diffuseClear : i == 1 ? specularClear : i == 2 ? normalClear : i == 3 ? depthClear : motionClear;
            list->ClearUnorderedAccessViewFloat(gpuHandle, cpuHandle, inputs[i], value, 0, nullptr);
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
        common.resourceSize[0] = common.resourceSize[1] = 64;
        common.rectSize[0] = common.rectSize[1] = 64;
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
        check(list->Close(), "Close NRD command list");
        lists[0] = list.Get();
        queue->ExecuteCommandLists(1, lists);
        check(queue->Signal(fence.Get(), 2), "Signal NRD fence");
        if (fence->GetCompletedValue() < 2) {
            check(fence->SetEventOnCompletion(2, eventHandle), "Set NRD fence event");
            WaitForSingleObject(eventHandle, INFINITE);
        }
        CloseHandle(eventHandle);
        std::cout << "nrd_probe=ok denoiser=RELAX_DIFFUSE_SPECULAR size=64x64 synthetic=1 same_device=1 same_queue=1 quality_claim=0\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "nrd_probe=failed reason=" << e.what() << "\n";
        return 1;
    }
}
