// Separate preview process. All model weights and features are supplied by
// linear_model.py. Timings include a UAV barrier, exclude uploads/readback.
#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <d3d12sdklayers.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <array>
#include <fstream>
#include <iostream>
#include <vector>
#include <algorithm>
#include <cmath>
#include <stdexcept>
using Microsoft::WRL::ComPtr;
extern "C" {
__declspec(dllexport) extern const UINT D3D12SDKVersion=D3D12_PREVIEW_SDK_VERSION;
__declspec(dllexport) extern const char* D3D12SDKPath=".\\build\\native\\bin\\x64\\";
}
#define OK(x) do { HRESULT status=(x); if(FAILED(status)) { std::cerr<<#x<<" "<<std::hex<<status<<"\n"; return 1; } } while(0)
constexpr unsigned n=1920*1080, passes=32;
using Resource=ComPtr<ID3D12Resource>;
std::vector<char> read(const char* filename) {
    std::ifstream stream(filename,std::ios::binary|std::ios::ate);
    if(!stream) throw std::runtime_error(filename);
    std::vector<char> v(size_t(stream.tellg()));
    stream.seekg(0);
    if(!stream.read(v.data(),v.size())) throw std::runtime_error(filename);
    return v;
}

int main() {
    OK(D3D12EnableExperimentalFeatures(1,&D3D12ExperimentalShaderModels,nullptr,nullptr));
    ComPtr<ID3D12Debug> debug;
    if(std::getenv("LINEAR_DEBUG")) {
        OK(D3D12GetDebugInterface(IID_PPV_ARGS(&debug)));
        debug->EnableDebugLayer();
    }
    ComPtr<IDXGIFactory6> factory;
    ComPtr<IDXGIAdapter1> adapter;
    ComPtr<ID3D12Device> dev;
    OK(CreateDXGIFactory2(0,IID_PPV_ARGS(&factory)));
    OK(factory->EnumAdapterByGpuPreference(0,DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE,IID_PPV_ARGS(&adapter)));
    OK(D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_12_1,IID_PPV_ARGS(&dev)));
    D3D12_FEATURE_DATA_LINEAR_ALGEBRA_SUPPORT tier{};
    OK(dev->CheckFeatureSupport(D3D12_FEATURE_LINEAR_ALGEBRA_SUPPORT,&tier,sizeof(tier)));
    if(!tier.LinearAlgebraTier) return 77;
    D3D12_FEATURE_DATA_LINEAR_ALGEBRA_MATRIX_OPERATION_SUPPORT support{};
    support.OperationType=D3D12_LINEAR_ALGEBRA_OPERATION_TYPE_THREAD_VECTOR_MATRIX_MULTIPLY;
    auto& op=support.ThreadVectorMatrixMultiply;
    op.VectorInputType=op.MatrixInputType=op.VectorResultType=D3D12_LINEAR_ALGEBRA_DATATYPE_FLOAT16;
    op.BiasInputType=D3D12_LINEAR_ALGEBRA_DATATYPE_FLOAT16;
    OK(dev->CheckFeatureSupport(D3D12_FEATURE_LINEAR_ALGEBRA_MATRIX_OPERATION_SUPPORT,&support,sizeof(support)));
    if(!(op.SupportFlags&D3D12_LINEAR_ALGEBRA_MULTIPLICATION_SUPPORT_FLAG_SUPPORTED)) return 77;
    ComPtr<ID3D12CommandQueue> queue;
    D3D12_COMMAND_QUEUE_DESC q{};
    OK(dev->CreateCommandQueue(&q,IID_PPV_ARGS(&queue)));
    ComPtr<ID3D12CommandAllocator> alloc;
    ComPtr<ID3D12GraphicsCommandList> list;
    OK(dev->CreateCommandAllocator(q.Type,IID_PPV_ARGS(&alloc)));
    OK(dev->CreateCommandList(0,q.Type,alloc.Get(),nullptr,IID_PPV_ARGS(&list)));
    D3D12_ROOT_PARAMETER p[3]{};
    p[0].ParameterType=p[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_SRV;
    p[1].Descriptor.ShaderRegister=1;
    p[2].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV;
    D3D12_ROOT_SIGNATURE_DESC rs{3,p};
    ComPtr<ID3DBlob> blob;
    ComPtr<ID3D12RootSignature> root;
    OK(D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,&blob,nullptr));
    OK(dev->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(&root)));
    list->SetComputeRootSignature(root.Get());
    ComPtr<ID3D12PipelineState> ps[2];
    for(int m=0;m<2;++m) {
        auto dxil=read(m?"model1.dxil":"model0.dxil");
        D3D12_COMPUTE_PIPELINE_STATE_DESC desc{};
        desc.pRootSignature=root.Get(); desc.CS={dxil.data(),dxil.size()};
        HRESULT created=dev->CreateComputePipelineState(&desc,IID_PPV_ARGS(&ps[m]));
        if(FAILED(created)) {
            std::cerr<<"model "<<m<<" ";
            ComPtr<ID3D12InfoQueue> info;
            if(SUCCEEDED(dev.As(&info))) {
                for(UINT64 i=0;i<info->GetNumStoredMessages();++i) {
                    SIZE_T bytes=0;
                    OK(info->GetMessage(i,nullptr,&bytes));
                    std::vector<char> block(bytes);
                    auto msg=reinterpret_cast<D3D12_MESSAGE*>(block.data());
                    OK(info->GetMessage(i,msg,&bytes));
                    std::cerr<<msg->pDescription<<"\n";
                }
            }
            OK(created);
        }
    }
    auto buffer=[&](size_t size,D3D12_HEAP_TYPE heap,bool writable=false) {
        D3D12_HEAP_PROPERTIES props{}; props.Type=heap;
        props.CreationNodeMask=props.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC desc{};
        desc.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER; desc.Width=size; desc.Height=1;
        desc.DepthOrArraySize=desc.MipLevels=desc.SampleDesc.Count=1;
        desc.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        if(writable) desc.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
        auto state=heap==D3D12_HEAP_TYPE_UPLOAD?D3D12_RESOURCE_STATE_GENERIC_READ:
            heap==D3D12_HEAP_TYPE_READBACK?D3D12_RESOURCE_STATE_COPY_DEST:D3D12_RESOURCE_STATE_COMMON;
        Resource r;
        if(FAILED(dev->CreateCommittedResource(&props,D3D12_HEAP_FLAG_NONE,&desc,state,nullptr,IID_PPV_ARGS(&r))))
            throw std::runtime_error("buffer");
        return r;
    };
    Resource upload[2],resident[2],out[2],back[2];
    void* ptr;
    for(int m=0;m<2;++m) {
        auto data=read(m?"features.bin":"network.bin");
        if(data.size()!=(m?n*32:424)) return 2;
        upload[m]=buffer(data.size(),D3D12_HEAP_TYPE_UPLOAD);
        resident[m]=buffer(data.size(),D3D12_HEAP_TYPE_DEFAULT);
        D3D12_RANGE empty{};
        OK(upload[m]->Map(0,&empty,&ptr));
        std::memcpy(ptr,data.data(),data.size());
        upload[m]->Unmap(0,nullptr);
        list->CopyResource(resident[m].Get(),upload[m].Get());
        D3D12_RESOURCE_BARRIER b{};
        b.Transition={resident[m].Get(),0,D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE};
        list->ResourceBarrier(1,&b);
        list->SetComputeRootShaderResourceView(m,resident[m]->GetGPUVirtualAddress());
        out[m]=buffer(n*16,D3D12_HEAP_TYPE_DEFAULT,true);
        back[m]=buffer(n*16,D3D12_HEAP_TYPE_READBACK);
    }
    ComPtr<ID3D12QueryHeap> query;
    D3D12_QUERY_HEAP_DESC desc{D3D12_QUERY_HEAP_TYPE_TIMESTAMP,passes*2};
    OK(dev->CreateQueryHeap(&desc,IID_PPV_ARGS(&query)));
    auto ticks=buffer(passes*16,D3D12_HEAP_TYPE_READBACK);
    for(unsigned i=0;i<passes+4;++i) {
        int m=((i+1)/2)%2;
        list->SetPipelineState(ps[m].Get());
        list->SetComputeRootUnorderedAccessView(2,out[m]->GetGPUVirtualAddress());
        if(i>=4) list->EndQuery(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,2*(i-4));
        list->Dispatch(n/64,1,1);
        D3D12_RESOURCE_BARRIER b{};
        b.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV; b.UAV.pResource=out[m].Get();
        list->ResourceBarrier(1,&b);
        if(i>=4) list->EndQuery(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,2*(i-4)+1);
    }
    list->ResolveQueryData(query.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,2*passes,ticks.Get(),0);
    for(int m=0;m<2;++m) {
        D3D12_RESOURCE_BARRIER b{};
        b.Transition={out[m].Get(),0,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_SOURCE};
        list->ResourceBarrier(1,&b);
        list->CopyResource(back[m].Get(),out[m].Get());
    }
    OK(list->Close());
    ComPtr<ID3D12Fence> fence;
    OK(dev->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)));
    ID3D12CommandList* batch[]={list.Get()};
    queue->ExecuteCommandLists(1,batch);
    OK(queue->Signal(fence.Get(),1));
    OK(fence->SetEventOnCompletion(1,nullptr));
    OK(dev->GetDeviceRemovedReason());
    UINT64 freq;
    OK(queue->GetTimestampFrequency(&freq));
    OK(ticks->Map(0,nullptr,&ptr));
    auto stamp=static_cast<UINT64*>(ptr);
    std::cout<<"{\"abba_ms\":[";
    for(unsigned i=0;i<passes;++i)
        std::cout<<(i?",":"")<<1000.*(stamp[2*i+1]-stamp[2*i])/freq;
    ticks->Unmap(0,nullptr);
    float* values[2];
    for(int m=0;m<2;++m) {
        OK(back[m]->Map(0,nullptr,&ptr));
        values[m]=static_cast<float*>(ptr);
    }
    double mse=0,peak=0;
    for(unsigned i=0;i<n;++i) {
        double sums[2]{};
        for(unsigned j=0;j<3;++j) {
            for(int m=0;m<2;++m) sums[m]+=values[m][i*4+j];
            double delta=double(values[0][i*4+j])-values[1][i*4+j];
            mse+=delta*delta;
            peak=std::max(peak,std::abs(delta));
        }
        for(double sum:sums) if(!(std::abs(sum-1)<1e-5)) return 3;
    }
    std::cout<<"],\"rmse\":"<<std::sqrt(mse/(3*n))<<",\"max\":"<<peak<<"}\n";
    for(auto& r:back) r->Unmap(0,nullptr);
}
