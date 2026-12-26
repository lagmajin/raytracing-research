// A two-node bounded classifier. Every input index writes exactly one output.
RWStructuredBuffer<uint> outputBuffer : register(u0);

#ifndef WORK_ITERS
#define WORK_ITERS 16
#endif
uint shade(uint i) {
    uint v=i+1;
    [unroll] for(uint k=0;k<WORK_ITERS;k++) v=(v^(v>>13))*1664525u+1013904223u;
    return v;
}

#ifdef WORK_GRAPH
struct Control { uint3 grid : SV_DispatchGrid; uint count; uint mask; };
struct Work { uint index; };

[Shader("node")]
[NodeLaunch("broadcasting")]
[NodeIsProgramEntry]
[NodeMaxDispatchGrid(64,1,1)]
[NumThreads(64,1,1)]
void classify(DispatchNodeInputRecord<Control> input,
              uint3 id:SV_DispatchThreadID,
              [MaxRecords(64)] NodeOutput<Work> consume) {
    uint i=id.x;
    bool selected=i<input.Get().count && ((i & input.Get().mask)==0);
    // Allocation and OutputComplete are group-uniform, including zero count.
    ThreadNodeOutputRecords<Work> records=consume.GetThreadNodeOutputRecords(selected ? 1 : 0);
    if(selected) records.Get().index=i;
    else outputBuffer[i]=0xffffffffu;
    records.OutputComplete();
}

[Shader("node")]
[NodeLaunch("thread")]
void consume(ThreadNodeInputRecord<Work> input) {
    uint i=input.Get().index;
    outputBuffer[i]=shade(i);
}
#elif defined(COMPACT)
RWStructuredBuffer<uint> queueBuffer : register(u1);
RWStructuredBuffer<uint> counterBuffer : register(u2);
RWStructuredBuffer<uint> argumentsBuffer : register(u3);
cbuffer Params : register(b0) { uint count; uint mask; };
[numthreads(1,1,1)]
void resetCS(uint3 id:SV_DispatchThreadID) {
    counterBuffer[0]=0;
}
[numthreads(64,1,1)]
void classifyCS(uint3 id:SV_DispatchThreadID) {
    uint i=id.x;
    outputBuffer[i]=0xffffffffu;
    if(i<count && ((i & mask)==0)) {
        uint slot;
        InterlockedAdd(counterBuffer[0],1,slot);
        queueBuffer[slot]=i;
    }
}
[numthreads(1,1,1)]
void argumentsCS(uint3 id:SV_DispatchThreadID) {
    argumentsBuffer[0]=max(1,(counterBuffer[0]+63)/64);
    argumentsBuffer[1]=1;
    argumentsBuffer[2]=1;
}
[numthreads(64,1,1)]
void shadeCS(uint3 id:SV_DispatchThreadID) {
    if(id.x<counterBuffer[0]) {
        uint i=queueBuffer[id.x];
        outputBuffer[i]=shade(i);
    }
}
#else
cbuffer Params : register(b0) { uint count; uint mask; };
[numthreads(64,1,1)]
void main(uint3 id:SV_DispatchThreadID) {
    uint i=id.x;
    outputBuffer[i]=(i<count && ((i & mask)==0)) ? shade(i) : 0xffffffffu;
}
#endif
