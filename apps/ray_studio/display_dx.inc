    ComPtr<ID3D12Resource> film,mean;
    ComPtr<ID3D12RootSignature> root;
    ComPtr<ID3D12PipelineState> pipeline;

    void setupCompute() {
        TRY(device->OpenSharedHandle(input,IID_PPV_ARGS(&film)));
        if(film->GetDesc().Width!=filmSize()) throw std::runtime_error("Bad DXR film size");
        TRY(device->OpenSharedHandle(meanHandle,IID_PPV_ARGS(&mean)));
        D3D12_ROOT_PARAMETER p[4]{};
        p[3].ParameterType=D3D12_ROOT_PARAMETER_TYPE_SRV;
        p[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        p[0].Constants={0,0,sizeof(pc)/4};
        for(UINT i=1;i<3;i++) {
            p[i].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV;
            p[i].Descriptor.ShaderRegister=i-1;
        }
        D3D12_ROOT_SIGNATURE_DESC desc{};
        desc.NumParameters=4;
        desc.pParameters=p;
        ComPtr<ID3DBlob> blob;
        TRY(D3D12SerializeRootSignature(&desc,D3D_ROOT_SIGNATURE_VERSION_1,&blob,nullptr));
        TRY(device->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(&root)));
        D3D12_COMPUTE_PIPELINE_STATE_DESC cs{};
        cs.pRootSignature=root.Get();
        cs.CS={display_dxil,sizeof(display_dxil)};
        TRY(device->CreateComputePipelineState(&cs,IID_PPV_ARGS(&pipeline)));
    }
    void compute() {
        auto transition=[&](ID3D12Resource* resource,bool start){
            D3D12_RESOURCE_BARRIER b{};
            b.Transition={resource,0,D3D12_RESOURCE_STATE_COMMON,D3D12_RESOURCE_STATE_UNORDERED_ACCESS};
            if(!start) std::swap(b.Transition.StateBefore,b.Transition.StateAfter);
            list->ResourceBarrier(1,&b);
        };
        transition(mean.Get(),true);
        transition(buffer.Get(),true);
        list->SetPipelineState(pipeline.Get());
        list->SetComputeRootSignature(root.Get());
        list->SetComputeRootUnorderedAccessView(1,mean->GetGPUVirtualAddress());
        list->SetComputeRootShaderResourceView(3,film->GetGPUVirtualAddress()+pc.slot*(filmSize()/2));
        list->SetComputeRootUnorderedAccessView(2,buffer->GetGPUVirtualAddress());
        dispatch([&](UINT x,UINT y){
            list->SetComputeRoot32BitConstants(0,sizeof(pc)/4,&pc,0);
            list->Dispatch(x,y,1);
            if(pc.stage==1) {
                D3D12_RESOURCE_BARRIER b{};
                b.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;
                b.UAV.pResource=mean.Get();
                list->ResourceBarrier(1,&b);
            }
        });
        transition(mean.Get(),false);
        transition(buffer.Get(),false);
    }
    void download(bool packed,void* data) override {
        auto n=packed?UINT64(pitch)*h:filmSize()/2;
        auto src=packed?buffer.Get():pc.batch==UINT_MAX?film.Get():mean.Get();
        D3D12_HEAP_PROPERTIES heap{};
        heap.Type=D3D12_HEAP_TYPE_READBACK;
        auto desc=src->GetDesc();
        desc.Width=n;
        desc.Flags=D3D12_RESOURCE_FLAG_NONE;
        ComPtr<ID3D12Resource> staging;
        TRY(device->CreateCommittedResource(&heap,D3D12_HEAP_FLAG_NONE,&desc,D3D12_RESOURCE_STATE_COPY_DEST,
                                            nullptr,IID_PPV_ARGS(&staging)));
        TRY(allocator->Reset());
        TRY(list->Reset(allocator.Get(),nullptr));
        list->CopyBufferRegion(staging.Get(),0,src,(!packed && pc.batch==UINT_MAX)?pc.slot*n:0,n);
        TRY(list->Close());
        ID3D12CommandList* work[]={list.Get()};
        queue->ExecuteCommandLists(1,work);
        TRY(queue->Signal(fence.Get(),++serial));
        TRY(fence->SetEventOnCompletion(serial,nullptr));
        void* ptr{};
        TRY(staging->Map(0,nullptr,&ptr));
        memcpy(data,ptr,n);
        staging->Unmap(0,nullptr);
    }
