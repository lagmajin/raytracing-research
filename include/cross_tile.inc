// A workgroup owns sixteen 2x2 packets. Use a sparse guide only as a
// scheduling key. Recompute actual rays with their original pixel seeds.
#ifdef CROSS_HLSL
groupshared uint tileKeys[16], tileSource[16];
#define TILE_SYNC GroupMemoryBarrierWithGroupSync
#else
shared uint tileKeys[16], tileSource[16];
#define TILE_SYNC barrier
#endif
uint packetSource(uint lane, uint key) {
    if(lane<16u) tileKeys[lane]=key;
    TILE_SYNC();
    if(lane<16u) {
        uint rankIndex=0u;
        for(uint i=0u;i<16u;i++)
            rankIndex+=uint(tileKeys[i]<key || (tileKeys[i]==key && i<lane));
        tileSource[rankIndex]=lane;
    }
    TILE_SYNC();
    uint packet=tileSource[lane>>2u];
    return (packet&3u)*2u+(packet>>2u)*16u+(lane&1u)+(lane&2u)*4u;
}
#undef TILE_SYNC
