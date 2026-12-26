// Resident sequence benchmark. All copies share the direct queue; CPU consumes
// completed slots without blocking submission of the next independent frame.
static void streamFrames(Device& d,ID3D12PipelineState* pso,ID3D12RootSignature* root,
    ID3D12Resource** inputs,Params base,const std::string& path,const std::string& out,
    unsigned depth,int reuse,ID3D12PipelineState* spatial,unsigned filterKind,float sigma,
    const std::vector<D3D12_RAYTRACING_INSTANCE_DESC>& instances,
    D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS ti,UINT64 frequency,
    const std::string& policy,const std::vector<UINT>& changes,double initialAsMs,
    ID3D12Resource* profile,ID3D12DescriptorHeap* textures) {
    using Clock=std::chrono::steady_clock;
    struct Pose { float eye, sphere; };
    std::ifstream poses(path);
    std::vector<Pose> frame;
    Pose pose;
    std::string line;
    while(std::getline(poses,line)) {
        std::istringstream row(line);
        std::string extra;
        if(!(row>>pose.eye>>pose.sphere) || row>>extra || frame.size()>=512)
            throw std::runtime_error("Expected one camera x and sphere offset per row");
        if(!std::isfinite(pose.eye)||!std::isfinite(pose.sphere)) throw std::runtime_error("Invalid pose");
        frame.push_back(pose);
    }
    if(!poses.eof() || frame.empty() || frame.size()>512 || (depth!=1 && depth!=3))
        throw std::runtime_error("Expected 1..512 poses and 1 or 3 slots");
    unsigned w=base.dimensions[0],h=base.dimensions[1],n=unsigned(frame.size());
    size_t bytes=size_t(w)*h*16;
    if(bytes*n>1024ull*1024*1024) throw std::runtime_error("Stream output exceeds 1 GiB");
    bool moving=false;
    for(auto f:frame) moving|=f.sphere!=0;
    if(moving && changes.empty()) throw std::runtime_error("Motion requires sphere instances");
    for(unsigned id:changes)
        if(id>=instances.size() || instances[id].InstanceID!=1)
            throw std::runtime_error("Invalid sphere motion index");
    const bool update=policy=="update";
    auto buf=[&](size_t size) {
        return d.buffer(size,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                        D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    };
    const bool adaptive=reuse>=19;
    unsigned passes=filterKind==6 ? 2u : (filterKind>=3 ? 1u : filterKind);
    auto image=buf(bytes*(passes?2:1)), history=buf(reuse?bytes:24);
    UINT queries=passes?5:4;
    D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO info{};
    d.device->GetRaytracingAccelerationStructurePrebuildInfo(&ti,&info);
    const auto scratchBytes=update?info.UpdateScratchDataSizeInBytes:info.ScratchDataSizeInBytes;
    if(moving && !scratchBytes) throw std::runtime_error("Invalid stream acceleration structure scratch size");
    ComPtr<ID3D12Resource> scratch;
    if(moving) scratch=buf(scratchBytes);
    struct Slot {
        ComPtr<ID3D12CommandAllocator> alloc;
        ComPtr<ID3D12GraphicsCommandList4> cmd;
        ComPtr<ID3D12Resource> read,times,desc;
        ComPtr<ID3D12QueryHeap> queries;
        UINT64 value=0;
        float storedShift=0;
        unsigned index=0;
        Clock::time_point start;
    };
    std::vector<Slot> slots(depth);
    for(auto& s:slots) {
        check(d.device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&s.alloc)),"stream allocator");
        check(d.device->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,s.alloc.Get(),pso,IID_PPV_ARGS(&s.cmd)),"stream list");
        check(s.cmd->Close(),"close");
        s.read=d.buffer(bytes,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        s.times=d.buffer(queries*8,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        if(moving) s.desc=d.upload(instances);
        D3D12_QUERY_HEAP_DESC q{}; q.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP; q.Count=queries;
        check(d.device->CreateQueryHeap(&q,IID_PPV_ARGS(&s.queries)),"stream queries");
    }
    std::vector<float> result(bytes*n/4);
    struct Timing {double as,dispatch,copy,latency,filter;};
    std::vector<Timing> stats(n);
    auto consume=[&](Slot& s) {
        if(!s.value) return;
        if(d.fence->GetCompletedValue()<s.value) {
            check(d.fence->SetEventOnCompletion(s.value,d.event),"stream fence");
            if(WaitForSingleObject(d.event,120000)!=WAIT_OBJECT_0) throw std::runtime_error("Stream timeout");
        }
        void* ptr=nullptr;
        check(s.read->Map(0,nullptr,&ptr),"stream read");
        std::memcpy(result.data()+s.index*bytes/4,ptr,bytes);
        s.read->Unmap(0,nullptr);
        check(s.times->Map(0,nullptr,&ptr),"stream ticks");
        auto t=static_cast<const UINT64*>(ptr);
        auto ms=[&](int i){return 1000.*double(t[i+1]-t[i])/frequency;};
        stats[s.index]={ms(0),ms(1),ms(passes?3:2),
                        std::chrono::duration<double,std::milli>(Clock::now()-s.start).count(),
                        passes?ms(2):0.};
        s.times->Unmap(0,nullptr);
        s.value=0;
    };
    // Slots hold independent upload buffers, but the direct queue sees one
    // shared TLAS. Neither state resets when warm-up rolls into measurement.
    float currentShift=0;
    std::vector<unsigned> changed(n),written(n);
    auto run=[&](unsigned count) {
        auto start=Clock::now();
        for(unsigned i=0;i<count;++i) {
            auto& s=slots[i%depth];
            consume(s);
            s.start=Clock::now(); s.index=i;
            check(s.alloc->Reset(),"slot reset");
            auto l=s.cmd.Get();
            check(l->Reset(s.alloc.Get(),pso),"list reset");
            Params p=base;
            p.eye[0]=frame[i].eye;
            p.control[0]+=i;
            p.control[2]&=~2u;
            p.group[0]=reuse>1 ? unsigned(reuse) : 4u;
            p.group[1]=2; p.group[2]=i%2; p.group[3]=reuse>1 ? 1u : 0u;
            if(reuse) p.control[2]|=2048u;
            if(adaptive) p.group[3]=0;
            if(reuse && !adaptive && i>0 && i%8!=0) p.control[2]|=1024u;
            p.intensity[0]=frame[i?i-1:0].eye-frame[i].eye;
            if(reuse) p.intensity[1]=p.intensity[2]=0;
            p.intensity[3]=frame[i?i-1:0].sphere;
            auto stamp=[&](unsigned j){l->EndQuery(s.queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,j);};
            auto order=[&](ID3D12Resource* res) {
                D3D12_RESOURCE_BARRIER b{}; b.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;
                b.UAV.pResource=res; l->ResourceBarrier(1,&b);
            };
            stamp(0);
            changed[i]=written[i]=0;
            float shift=frame[i].sphere;
            if(shift!=currentShift) {
                if(s.storedShift!=shift) {
                    D3D12_RANGE empty{0,0}; void* ptr=nullptr;
                    check(s.desc->Map(0,&empty,&ptr),"stream instance");
                    auto dst=static_cast<D3D12_RAYTRACING_INSTANCE_DESC*>(ptr);
                    for(unsigned id:changes)
                        dst[id].Transform[0][3]=instances[id].Transform[0][3]+shift;
                    s.desc->Unmap(0,nullptr);
                    s.storedShift=shift;
                    written[i]=unsigned(changes.size());
                }
                D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_DESC build{};
                build.Inputs=ti; build.Inputs.InstanceDescs=s.desc->GetGPUVirtualAddress();
                build.DestAccelerationStructureData=inputs[0]->GetGPUVirtualAddress();
                if(update) {
                    build.Inputs.Flags|=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PERFORM_UPDATE;
                    build.SourceAccelerationStructureData=build.DestAccelerationStructureData;
                }
                build.ScratchAccelerationStructureData=scratch->GetGPUVirtualAddress();
                order(inputs[0]); order(scratch.Get());
                l->BuildRaytracingAccelerationStructure(&build,0,nullptr);
                order(inputs[0]);
                currentShift=shift;
                changed[i]=1;
            }
            stamp(1);
            l->SetComputeRootSignature(root);
            if(textures) {
                l->SetDescriptorHeaps(1,&textures);
                l->SetComputeRootDescriptorTable(11,textures->GetGPUDescriptorHandleForHeapStart());
            }
            for(UINT j=0;j<5;++j) l->SetComputeRootShaderResourceView(j,inputs[j]->GetGPUVirtualAddress());
            l->SetComputeRootShaderResourceView(12,profile->GetGPUVirtualAddress());
            l->SetComputeRootUnorderedAccessView(5,image->GetGPUVirtualAddress());
            l->SetComputeRootUnorderedAccessView(6,history->GetGPUVirtualAddress());
            l->SetComputeRoot32BitConstants(7,sizeof(p)/4,&p,0);
            if(reuse) order(history.Get());
            l->Dispatch((w+7)/8,(h+7)/8,1);
            if(adaptive) {
                // Barrier separates an immutable full RGB pilot from its consumers.
                order(history.Get());
                p.group[3]=1;
                l->SetComputeRoot32BitConstants(7,sizeof(p)/4,&p,0);
                l->Dispatch((w+7)/8,(h+7)/8,1);
            }
            stamp(2);
            if(passes) {
                // Keep the pre-filter estimate in the history ping-pong UAV.
                l->SetPipelineState(spatial);
                for(unsigned pass=0;pass<passes;pass++) {
                    order(image.Get());
                    struct FilterConstants { unsigned x,y,axis; float inverse; };
                    FilterConstants f{w,h,filterKind>=7?filterKind+1:filterKind>=3?filterKind+pass:(passes==1?0u:pass+1),
                                      filterKind>=3 && filterKind<=6?sigma:.5f/(sigma*sigma)};
                    l->SetComputeRoot32BitConstants(7,4,&f,0);
                    l->Dispatch((w+7)/8,(h+7)/8,1);
                }
                stamp(3);
            }
            D3D12_RESOURCE_BARRIER b{}; b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            b.Transition.pResource=image.Get(); b.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
            b.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE;
            l->ResourceBarrier(1,&b); l->CopyBufferRegion(s.read.Get(),0,image.Get(),passes==1?bytes:0,bytes);
            std::swap(b.Transition.StateBefore,b.Transition.StateAfter); l->ResourceBarrier(1,&b);
            stamp(queries-1);
            l->ResolveQueryData(s.queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,queries,s.times.Get(),0);
            check(l->Close(),"slot close");
            ID3D12CommandList* lists[]={l};
            d.queue->ExecuteCommandLists(1,lists);
            s.value=++d.fenceValue;
            check(d.queue->Signal(d.fence.Get(),s.value),"slot signal");
        }
        for(unsigned j=count>depth?count-depth:0;j<count;++j) consume(slots[j%depth]);
        return std::chrono::duration<double,std::milli>(Clock::now()-start).count();
    };
    run(std::min(6u,n));
    double total=run(n);
    if(std::filesystem::path(out).has_parent_path())
        std::filesystem::create_directories(std::filesystem::path(out).parent_path());
    std::ofstream raw(out,std::ios::binary);
    if(!raw.write(reinterpret_cast<char*>(result.data()),result.size()*4)) throw std::runtime_error("Stream write failed");
    std::ofstream report(out+".json");
    report<<std::setprecision(10)<<"{\"slots\":"<<depth<<",\"camera_sampler\":\""<<cameraName(base.control[2],base.dimensions[2])<<"\",\"frames\":"<<n<<",\"wall_ms\":"<<total
          <<",\"adapter\":\""<<d.adapterName<<"\",\"tlas_policy\":\""<<policy<<"\""
          <<",\"sphere_projection\":"<<(base.eye[3]!=0?"true":"false")
          <<",\"instances\":"<<instances.size()<<",\"moving_instances\":"<<(moving?changes.size():0)
          <<",\"initial_as_ms\":"<<initialAsMs<<",\"tlas_bytes\":"<<inputs[0]->GetDesc().Width
          <<",\"stream_scratch_bytes\":"<<(moving?scratchBytes:0)
          <<",\"descriptor_bytes\":"<<(moving?depth*instances.size()*sizeof(instances[0]):0)
          <<",\"history_bytes\":"<<(reuse&&!adaptive?bytes:0)
          <<",\"pilot_bytes\":"<<(adaptive?bytes:0)<<",\"readback_bytes\":"<<depth*(bytes+queries*8)
          <<",\"reuse_mode\":"<<reuse<<",\"filter_kind\":"<<filterKind<<",\"filter_passes\":"<<passes
          <<",\"filter_sigma\":"<<sigma<<",\"filter_scratch_bytes\":"<<(passes?bytes:0)
          <<",\"filter_ms\":[";
    for(unsigned i=0;i<n;++i) report<<(i?",":"")<<stats[i].filter;
    report<<"],\"tlas_changed\":[";
    for(unsigned i=0;i<n;++i) report<<(i?",":"")<<changed[i];
    report<<"],\"translations_written\":[";
    for(unsigned i=0;i<n;++i) report<<(i?",":"")<<written[i];
    report<<"],\"timings\":[";
    for(unsigned i=0;i<n;++i) {
        auto t=stats[i];
        report<<(i?",":"")<<"["<<t.as<<","<<t.dispatch<<","<<t.copy<<","<<t.latency<<"]";
    }
    report<<"]}\n";
    if(!report) throw std::runtime_error("Stream timing report failed");
}
