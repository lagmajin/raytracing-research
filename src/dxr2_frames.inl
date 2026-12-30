// The initial render is the warm-up. Limit outstanding PTLAS commands to two.
// Resolve all timestamps together, with one final image transfer.
// Alternate original/moved poses, ending on the same pose as the warm-up.
ComPtr<ID3D12RootSignature> filterRoot;
ComPtr<ID3D12PipelineState> filterPso;
if(clasAtrous) {
    if(imageBytes!=bytes || bytes/16>UINT_MAX/2) throw std::runtime_error("Expected single beauty image");
    auto code=loadComputeBinary(std::string(RT_CLUSTER_SHADER_PATH)+(clasAtrous==2?".atrous.tile":".atrous"));
    check(d.device->CreateRootSignature(0,code.data(),code.size(),IID_PPV_ARGS(&filterRoot)),"atrous root");
    D3D12_COMPUTE_PIPELINE_STATE_DESC ps{};
    ps.pRootSignature=filterRoot.Get();
    ps.CS={code.data(),code.size()};
    check(d.device->CreateComputePipelineState(&ps,IID_PPV_ARGS(&filterPso)),"atrous PSO");
}
auto replayStart=Timer::now();
D3D12_RTAS_PARTITIONED_TLAS_OPERATION_DATA recorded[2]{};
const UINT count=UINT(clasFrames);
// Nsight Graphics needs distinct submits to isolate steady-state dispatches.
const bool traceSubmits=std::getenv("RT_CLAS_TRACE_SUBMITS")!=nullptr;
D3D12_QUERY_HEAP_DESC fq{};
fq.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP;
fq.Count=count*4;
ComPtr<ID3D12QueryHeap> times;
check(d.device->CreateQueryHeap(&fq,IID_PPV_ARGS(&times)),"CLAS frame timestamps");
auto results=d.buffer(count*32,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
check(d.allocator->Reset(),"CLAS allocator");
check(d.list->Reset(d.allocator.Get(),pipeline.Get()),"CLAS list");
ComPtr<ID3D12Resource> work;
const auto& original=frameOriginal;
ComPtr<ID3D12Resource> pose[2];
if(move && !ptlas) {
    D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO size{};
    d.device->GetRaytracingAccelerationStructurePrebuildInfo(&ti,&size);
    work=d.buffer(size.ScratchDataSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,
        D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    pose[0]=d.upload(original);
    pose[1]=d.upload(instances);
}
auto stamp=[&](UINT n){ d.list->EndQuery(times.Get(),D3D12_QUERY_TYPE_TIMESTAMP,n); };
for(UINT f=0;f<count;++f) {
    bool moved=(count-f)%2!=0;
    stamp(f*4);
    if(move) {
        d.uavBarrier();
        if(ptlas) {
            // WRL operator& releases the existing scratch reference before the call.
            auto prior=work.Get();
            partitioned(d,moved ? instances : original,tlas,changes,moved ? shift : 0.f,std::addressof(work),&recorded[moved]);
            if(prior && prior!=work.Get()) throw std::runtime_error("PTLAS scratch changed during replay");
        } else {
            D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_DESC build{};
            build.Inputs=ti;
            build.Inputs.InstanceDescs=pose[moved]->GetGPUVirtualAddress();
            build.DestAccelerationStructureData=tlas->GetGPUVirtualAddress();
            build.ScratchAccelerationStructureData=work->GetGPUVirtualAddress();
            d.list->BuildRaytracingAccelerationStructure(&build,0,nullptr);
            d.uavBarrier(tlas.Get());
        }
    }
    stamp(f*4+1);
    d.list->SetPipelineState(pipeline.Get());
    bindTraceResources();
    d.list->SetComputeRoot32BitConstants(7,sizeof(Params)/4,&params,0);
    std::swap(barrier.Transition.StateBefore,barrier.Transition.StateAfter);
    d.list->ResourceBarrier(1,&barrier);
    counterBarrier.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_SOURCE;
    counterBarrier.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_DEST;
    d.list->ResourceBarrier(1,&counterBarrier);
    d.list->CopyBufferRegion(counter.Get(),0,counterInit.Get(),0,headerBytes);
    counterBarrier.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_DEST;
    counterBarrier.Transition.StateAfter=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    d.list->ResourceBarrier(1,&counterBarrier);
    dispatchRender(params);
    stamp(f*4+2);
    if(clasAtrous) {
        d.list->SetPipelineState(filterPso.Get());
        d.list->SetComputeRootSignature(filterRoot.Get());
        d.list->SetComputeRootUnorderedAccessView(1,output->GetGPUVirtualAddress());
        for(UINT pass=0;pass<2;++pass) {
            d.uavBarrier(output.Get());
            UINT cfg[]={UINT(scene.width),UINT(scene.height),1u<<pass,pass*UINT(bytes/16)};
            d.list->SetComputeRoot32BitConstants(0,4,cfg,0);
            d.list->Dispatch((scene.width+15)/16,(scene.height+15)/16,1);
        }
    }
    std::swap(barrier.Transition.StateBefore,barrier.Transition.StateAfter);
    d.list->ResourceBarrier(1,&barrier);
    counterBarrier.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    counterBarrier.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE;
    d.list->ResourceBarrier(1,&counterBarrier);
    stamp(f*4+3);
    if((traceSubmits || (move && ptlas && (f%2)==1)) && f+1<count) {
        d.submit();
        check(d.allocator->Reset(),"PTLAS allocator");
        check(d.list->Reset(d.allocator.Get(),pipeline.Get()),"PTLAS list");
    }
}
d.list->CopyBufferRegion(readback.Get(),0,output.Get(),0,imageBytes);
d.list->CopyBufferRegion(counterRead.Get(),0,counter.Get(),0,28);
d.list->ResolveQueryData(times.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,fq.Count,results.Get(),0);
d.submit();
clasWallMs=std::chrono::duration<double,std::milli>(Timer::now()-replayStart).count();
D3D12_RANGE range{0,count*32u};
void* mapped=nullptr;
check(results->Map(0,&range,&mapped),"CLAS frame timings");
auto t=static_cast<const UINT64*>(mapped);
for(UINT f=0;f<count;++f,t+=4) {
    clasUpdates<<(f?",":"")<<1000.*(t[1]-t[0])/frequency;
    clasFilters<<(f?",":"")<<1000.*(t[3]-t[2])/frequency;
    samples<<(f?",":"")<<1000.*(t[3]-t[1])/frequency;
}
results->Unmap(0,nullptr);
