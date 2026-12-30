// The initial render is the warm-up. Queue all following frames together.
// Alternate original/moved poses, ending on the same pose as the warm-up.
const UINT count=UINT(clasFrames);
D3D12_QUERY_HEAP_DESC fq{};
fq.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP;
fq.Count=count*3;
ComPtr<ID3D12QueryHeap> times;
check(d.device->CreateQueryHeap(&fq,IID_PPV_ARGS(&times)),"CLAS frame timestamps");
auto results=d.buffer(count*24,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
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
    stamp(f*3);
    if(move) {
        d.uavBarrier();
        if(ptlas) {
            partitioned(d,moved ? instances : original,tlas,changes,moved ? shift : 0.f,&work);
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
    stamp(f*3+1);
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
    std::swap(barrier.Transition.StateBefore,barrier.Transition.StateAfter);
    d.list->ResourceBarrier(1,&barrier);
    counterBarrier.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    counterBarrier.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE;
    d.list->ResourceBarrier(1,&counterBarrier);
    stamp(f*3+2);
}
d.list->CopyBufferRegion(readback.Get(),0,output.Get(),0,imageBytes);
d.list->CopyBufferRegion(counterRead.Get(),0,counter.Get(),0,28);
d.list->ResolveQueryData(times.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,fq.Count,results.Get(),0);
d.submit();
D3D12_RANGE range{0,count*24u};
void* mapped=nullptr;
check(results->Map(0,&range,&mapped),"CLAS frame timings");
auto t=static_cast<const UINT64*>(mapped);
for(UINT f=0;f<count;++f,t+=3) {
    clasUpdates<<(f?",":"")<<1000.*(t[1]-t[0])/frequency;
    samples<<(f?",":"")<<1000.*(t[2]-t[1])/frequency;
}
results->Unmap(0,nullptr);
