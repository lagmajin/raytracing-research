RWStructuredBuffer<uint> outputBuffer : register(u0);

#ifdef WORK_GRAPH
[Shader("node")]
[NodeLaunch("broadcasting")]
[NodeIsProgramEntry]
[NodeDispatchGrid(1,1,1)]
#endif
[NumThreads(64,1,1)]
void main(uint3 id : SV_DispatchThreadID) {
    outputBuffer[id.x] = id.x * 17 + 3;
}
