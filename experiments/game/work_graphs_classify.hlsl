// A two-node bounded classifier. Every input index writes exactly one output.
RWStructuredBuffer<uint> outputBuffer : register(u0);

uint shade(uint i) {
    uint v=i+1;
    [unroll] for(uint k=0;k<16;k++) v=(v^(v>>13))*1664525u+1013904223u;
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
#elif defined(TWO_PASS)
RWStructuredBuffer<uint> flagsBuffer : register(u1);
cbuffer Params : register(b0) { uint count; uint mask; };
[numthreads(64,1,1)]
void classifyCS(uint3 id:SV_DispatchThreadID) {
    uint i=id.x;
    flagsBuffer[i]=(i<count && ((i & mask)==0)) ? 1 : 0;
}
[numthreads(64,1,1)]
void shadeCS(uint3 id:SV_DispatchThreadID) {
    uint i=id.x;
    outputBuffer[i]=flagsBuffer[i] ? shade(i) : 0xffffffffu;
}
#else
cbuffer Params : register(b0) { uint count; uint mask; };
[numthreads(64,1,1)]
void main(uint3 id:SV_DispatchThreadID) {
    uint i=id.x;
    outputBuffer[i]=(i<count && ((i & mask)==0)) ? shade(i) : 0xffffffffu;
}
#endif
