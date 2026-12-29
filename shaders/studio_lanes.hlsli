// Isolated SM 6.5 experiments. WaveMatch can return up to 128 bits.
uint wfLeader(uint4 mask) {
    if(mask.x!=0u) return firstbitlow(mask.x);
    if(mask.y!=0u) return 32u+firstbitlow(mask.y);
    if(mask.z!=0u) return 64u+firstbitlow(mask.z);
    return 96u+firstbitlow(mask.w);
}

Material wfSharedMaterial(uint id) {
    uint leader=wfLeader(WaveMatch(id));
    Material m=(Material)0;
    if(WaveGetLaneIndex()==leader) m=materials[id];
    // Only material constants. Surface coordinates and texture samples vary
    // between lanes even for a uniform material ID.
    m.color=WaveReadLaneAt(m.color,leader);
    m.kind=WaveReadLaneAt(m.kind,leader);
    m.ior=WaveReadLaneAt(m.ior,leader);
    m.alpha=WaveReadLaneAt(m.alpha,leader);
    m.lo.xyz=WaveReadLaneAt(m.lo.xyz,leader);
    m.texturePad.x=WaveReadLaneAt(m.texturePad.x,leader);
    m.uvScale=WaveReadLaneAt(m.uvScale,leader);
    m.uvOffset=WaveReadLaneAt(m.uvOffset,leader);
    m.textureLayer=WaveReadLaneAt(m.textureLayer,leader);
    return m;
}
