#pragma once
#include <d3dcompiler.h>
#pragma comment(lib,"d3dcompiler.lib")
#pragma comment(lib,"user32.lib")

// Direct queue, one completed rendering per Present. Display conversion never
// touches the linear float4 buffer used for the renderer's PFM output.
class PreviewWindow {
    Device& device;
    ComPtr<ID3D12CommandAllocator> spareAllocator;
    ComPtr<ID3D12GraphicsCommandList4> spareList;
    UINT64 complete[2]{};
    unsigned slot=0;
    void wait(UINT64 value) {
        if(value<=device.fence->GetCompletedValue()) return;
        check(device.fence->SetEventOnCompletion(value,device.event),"preview completion");
        if(WaitForSingleObject(device.event,120000)!=WAIT_OBJECT_0)
            throw std::runtime_error("preview GPU timeout");
    }
    HWND window{};
    UINT width,height;
    ComPtr<IDXGISwapChain3> chain;
    ComPtr<ID3D12DescriptorHeap> heap;
    ComPtr<ID3D12Resource> images[2];
    D3D12_CPU_DESCRIPTOR_HANDLE views[2]{};
    ComPtr<ID3D12RootSignature> root;
    ComPtr<ID3D12PipelineState> pipeline;
    static LRESULT CALLBACK process(HWND w,UINT msg,WPARAM wp,LPARAM lp) {
        if(msg==WM_CLOSE) { ShowWindow(w,SW_HIDE); return 0; }
        return DefWindowProcW(w,msg,wp,lp);
    }
public:
    ~PreviewWindow() {
        try { drain(); } catch(...) {}
        if(window) DestroyWindow(window);
    }
    void drain() { wait(std::max(complete[0],complete[1])); }
    void acquire() {
        wait(complete[slot]);
        device.list.Swap(spareList);
        device.allocator.Swap(spareAllocator);
    }
    PreviewWindow(Device& d,UINT w,UINT h):device(d),width(w),height(h) {
        check(d.device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,
              IID_PPV_ARGS(&spareAllocator)),"preview allocator");
        check(d.device->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,spareAllocator.Get(),
              nullptr,IID_PPV_ARGS(&spareList)),"preview commands");
        check(spareList->Close(),"initial preview close");
        WNDCLASSW wc{};
        wc.lpfnWndProc=process;
        wc.hInstance=GetModuleHandleW(nullptr);
        wc.lpszClassName=L"RtLivePreview";
        wc.hCursor=LoadCursor(nullptr,IDC_ARROW);
        if(!RegisterClassW(&wc)) throw std::runtime_error("Cannot register preview window");
        window=CreateWindowW(wc.lpszClassName,L"DXR preview   |   WASD move   Q/E height   R reset   Esc close",
            WS_OVERLAPPEDWINDOW,CW_USEDEFAULT,CW_USEDEFAULT,int(std::min(w,1280u)),int(std::min(h,720u)),
            nullptr,nullptr,wc.hInstance,nullptr);
        if(!window) throw std::runtime_error("Cannot open preview window");
        ComPtr<IDXGIFactory4> factory;
        check(CreateDXGIFactory1(IID_PPV_ARGS(&factory)),"preview factory");
        DXGI_SWAP_CHAIN_DESC1 desc{};
        desc.Width=w; desc.Height=h; desc.BufferCount=2;
        desc.Format=DXGI_FORMAT_R8G8B8A8_UNORM;
        desc.SampleDesc.Count=1;
        desc.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;
        desc.SwapEffect=DXGI_SWAP_EFFECT_FLIP_DISCARD;
        ComPtr<IDXGISwapChain1> base;
        check(factory->CreateSwapChainForHwnd(d.queue.Get(),window,&desc,nullptr,nullptr,&base),"preview chain");
        check(base.As(&chain),"preview chain interface");
        factory->MakeWindowAssociation(window,DXGI_MWA_NO_ALT_ENTER);
        D3D12_DESCRIPTOR_HEAP_DESC hd{};
        hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_RTV; hd.NumDescriptors=2;
        check(d.device->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&heap)),"preview heap");
        for(UINT i=0;i<2;++i) {
            check(chain->GetBuffer(i,IID_PPV_ARGS(&images[i])),"preview backbuffer");
            views[i]=heap->GetCPUDescriptorHandleForHeapStart();
            views[i].ptr+=i*d.device->GetDescriptorHandleIncrementSize(hd.Type);
            d.device->CreateRenderTargetView(images[i].Get(),nullptr,views[i]);
        }
        D3D12_ROOT_PARAMETER params[2]{};
        params[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_SRV;
        params[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        params[1].Constants.Num32BitValues=1;
        D3D12_ROOT_SIGNATURE_DESC rs{2,params};
        ComPtr<ID3DBlob> signature;
        check(D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,&signature,nullptr),"preview signature");
        check(d.device->CreateRootSignature(0,signature->GetBufferPointer(),signature->GetBufferSize(),
            IID_PPV_ARGS(&root)),"preview root");
        static const char shader[]=R"(
            StructuredBuffer<float4> film : register(t0);
            cbuffer Size : register(b0) { uint width; };
            float4 vs(uint id : SV_VertexID) : SV_Position {
                return float4(id==1?3:-1,id==2?3:-1,0,1);
            }
            float4 ps(float4 p : SV_Position) : SV_Target {
                float3 c=max(film[uint(p.y)*width+uint(p.x)].rgb,0);
                c=c/(1+c);
                return float4(c<=0.0031308 ? c*12.92 : 1.055*pow(c,1.0/2.4)-0.055,1);
            })";
        ComPtr<ID3DBlob> vs,ps;
        check(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,"vs","vs_5_0",0,0,&vs,nullptr),"preview VS");
        check(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,"ps","ps_5_0",0,0,&ps,nullptr),"preview PS");
        D3D12_GRAPHICS_PIPELINE_STATE_DESC p{};
        p.pRootSignature=root.Get();
        p.VS={vs->GetBufferPointer(),vs->GetBufferSize()};
        p.PS={ps->GetBufferPointer(),ps->GetBufferSize()};
        p.RasterizerState.FillMode=D3D12_FILL_MODE_SOLID;
        p.RasterizerState.CullMode=D3D12_CULL_MODE_NONE;
        p.RasterizerState.DepthClipEnable=TRUE;
        p.BlendState.RenderTarget[0].RenderTargetWriteMask=D3D12_COLOR_WRITE_ENABLE_ALL;
        p.SampleMask=UINT_MAX; p.SampleDesc.Count=1;
        p.PrimitiveTopologyType=D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
        p.NumRenderTargets=1; p.RTVFormats[0]=desc.Format;
        check(d.device->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&pipeline)),"preview pipeline");
        ShowWindow(window,SW_SHOWNOACTIVATE);
    }
    bool poll(LiveView& live,Vec forward,Vec right,Vec up) {
        MSG m{};
        while(PeekMessageW(&m,nullptr,0,0,PM_REMOVE)) {
            TranslateMessage(&m);
            DispatchMessageW(&m);
        }
        if(!IsWindowVisible(window)) return false;
        if(GetForegroundWindow()==window) {
            auto key=[](int k){ return int((GetAsyncKeyState(k)&0x8000)!=0); };
            if(key(VK_ESCAPE)) return false;
            live.yaw+=0.004*(key(VK_RIGHT)-key(VK_LEFT));
            live.pitch=std::clamp(live.pitch+0.004*(key(VK_UP)-key(VK_DOWN)),-1.54,1.54);
            forward=live.direction(forward,right,up);
            right=unit(cross(forward,up));
            live.offset=live.offset+(forward*(key('W')-key('S'))+right*(key('D')-key('A'))+
                        up*(key('E')-key('Q')))*0.005;
            if(key('R')) { live.offset={}; live.yaw=live.pitch=0; }
        }
        live.readback=false;
        return true;
    }
    void draw(ID3D12GraphicsCommandList* list,ID3D12Resource* film) {
        UINT i=chain->GetCurrentBackBufferIndex();
        D3D12_RESOURCE_BARRIER b[2]{};
        b[0].Transition={film,0,D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE};
        b[1].Transition={images[i].Get(),0,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET};
        list->ResourceBarrier(2,b);
        list->SetGraphicsRootSignature(root.Get());
        list->SetPipelineState(pipeline.Get());
        list->SetGraphicsRootShaderResourceView(0,film->GetGPUVirtualAddress());
        list->SetGraphicsRoot32BitConstant(1,width,0);
        D3D12_VIEWPORT viewport{0,0,float(width),float(height),0,1};
        D3D12_RECT scissor{0,0,LONG(width),LONG(height)};
        list->RSSetViewports(1,&viewport);
        list->RSSetScissorRects(1,&scissor);
        list->OMSetRenderTargets(1,&views[i],FALSE,nullptr);
        list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        list->DrawInstanced(3,1,0,0);
        for(auto& barrier:b) std::swap(barrier.Transition.StateBefore,barrier.Transition.StateAfter);
        list->ResourceBarrier(2,b);
    }
    void present() {
        check(device.list->Close(),"preview close");
        ID3D12CommandList* lists[]={device.list.Get()};
        device.queue->ExecuteCommandLists(1,lists);
        check(device.queue->Signal(device.fence.Get(),++device.fenceValue),"preview signal");
        complete[slot]=device.fenceValue;
        slot^=1;
        auto result=chain->Present(0,0);
        if(result==DXGI_STATUS_OCCLUDED) throw std::runtime_error("preview occluded");
        check(result,"preview present");
    }
};
