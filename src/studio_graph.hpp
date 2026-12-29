#pragma once

// Local Wavefront queue only. The preceding shade dispatch and its UAV
// barrier publish the packed tile headers before any graph entry reads.
#ifndef __ID3D12GraphicsCommandList10_INTERFACE_DEFINED__
struct StudioGraph {
    bool ready=false;
    UINT64 backingBytes=0;
    void init(Device&,ID3D12RootSignature*,const std::string&) {}
    void dispatch(UINT) {}
};
#else
struct StudioGraph {
    ComPtr<ID3D12GraphicsCommandList10> list;
    ComPtr<ID3D12StateObject> state;
    ComPtr<ID3D12Resource> scratch;
    D3D12_SET_PROGRAM_DESC program{};
    UINT entry=0;
    bool ready=false;
    UINT64 backingBytes=0;

    void init(Device& d,ID3D12RootSignature* root,const std::string& file) {
        D3D12_FEATURE_DATA_D3D12_OPTIONS21 caps{};
        D3D12_FEATURE_DATA_SHADER_MODEL sm{D3D_SHADER_MODEL_6_8};
        if(FAILED(d.device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS21,&caps,sizeof(caps))) ||
           caps.WorkGraphsTier==D3D12_WORK_GRAPHS_TIER_NOT_SUPPORTED ||
           FAILED(d.device->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL,&sm,sizeof(sm))) ||
           sm.HighestShaderModel<D3D_SHADER_MODEL_6_8 || FAILED(d.list.As(&list))) return;
        if(!std::ifstream(file,std::ios::binary)) return;
        auto bytes=loadComputeBinary(file);
        D3D12_DXIL_LIBRARY_DESC lib{};
        lib.DXILLibrary={bytes.data(),bytes.size()};
        D3D12_WORK_GRAPH_DESC graph{};
        graph.ProgramName=L"StudioShadow";
        graph.Flags=D3D12_WORK_GRAPH_FLAG_INCLUDE_ALL_AVAILABLE_NODES;
        D3D12_STATE_SUBOBJECT objects[]={
            {D3D12_STATE_SUBOBJECT_TYPE_GLOBAL_ROOT_SIGNATURE,&root},
            {D3D12_STATE_SUBOBJECT_TYPE_DXIL_LIBRARY,&lib},
            {D3D12_STATE_SUBOBJECT_TYPE_WORK_GRAPH,&graph}};
        D3D12_STATE_OBJECT_DESC desc{D3D12_STATE_OBJECT_TYPE_EXECUTABLE,3,objects};
        check(d.device->CreateStateObject(&desc,IID_PPV_ARGS(&state)),"Studio shadow graph");
        ComPtr<ID3D12WorkGraphProperties> props;
        ComPtr<ID3D12StateObjectProperties1> ids;
        check(state.As(&props),"graph properties");
        check(state.As(&ids),"program properties");
        UINT index=props->GetWorkGraphIndex(graph.ProgramName);
        if(index==UINT_MAX) throw std::runtime_error("Studio shadow graph unavailable");
        entry=props->GetEntrypointIndex(index,{L"QueueShadow",0});
        if(entry==UINT_MAX || props->GetEntrypointRecordSizeInBytes(index,entry)!=12)
            throw std::runtime_error("Unexpected shadow graph input layout");
        D3D12_WORK_GRAPH_MEMORY_REQUIREMENTS req{};
        props->GetWorkGraphMemoryRequirements(index,&req);
        program.Type=D3D12_PROGRAM_TYPE_WORK_GRAPH;
        program.WorkGraph.ProgramIdentifier=ids->GetProgramIdentifier(graph.ProgramName);
        program.WorkGraph.Flags=D3D12_SET_WORK_GRAPH_FLAG_INITIALIZE;
        backingBytes=req.MaxSizeInBytes;
        if(req.MaxSizeInBytes) {
            scratch=d.buffer(req.MaxSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COMMON,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
            program.WorkGraph.BackingMemory={scratch->GetGPUVirtualAddress(),req.MaxSizeInBytes};
        }
        std::cerr<<"studio_graph_bytes="<<req.MaxSizeInBytes<<"\n";
        ready=true;
    }
    void dispatch(UINT pixels) {
        UINT grid[]={(pixels+4095u)/4096u,1,1};
        D3D12_DISPATCH_GRAPH_DESC dispatch{};
        dispatch.Mode=D3D12_DISPATCH_MODE_NODE_CPU_INPUT;
        dispatch.NodeCPUInput={entry,1,grid,sizeof(grid)};
        list->SetProgram(&program);
        list->DispatchGraph(&dispatch);
        program.WorkGraph.Flags=D3D12_SET_WORK_GRAPH_FLAG_NONE;
    }
};
#endif
