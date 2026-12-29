// Resident 1920x1080 only. One invocation per 8x8 tile, then 128 stripes.
// Reference, baseline and partial sums are disjoint device memory regions.
void lodReduce(uint task, uint lane) {
    const uint pixels=2073600u, tiles=32400u;
    if(task==0u) {
        if(lane<pixels) LOD_WRITE(lane,LOD_PIXEL(lane));
        return;
    }
    LOD4 sum=LOD4(0.,0.,0.,0.);
    if(task==3u) {
        if(lane>=128u) return;
        for(uint i=lane;i<tiles;i+=128u) sum+=LOD_READ(2u*pixels+i);
        LOD_WRITE(2u*pixels+tiles+lane,sum);
        return;
    }
    if(task==7u) {
        // Task 3 already counted each stripe. Exclusive offsets give every
        // producer a disjoint range without atomics or a CPU count readback.
        if(lane>=128u) return;
        const uint args=2u*pixels+tiles+128u;
        uint dst=0u;
        for(uint k=0u;k<lane;++k) dst+=uint(LOD_READ(args-128u+k).w);
        for(uint i=lane;i<tiles;i+=128u) {
            if(LOD_READ(2u*pixels+i).w>0.) {
                LOD_WRITE(args+1u+dst,LOD4(float(i),0.,0.,0.));
                ++dst;
            }
        }
        if(lane==127u) LOD_ARGS(args,dst);
        return;
    }
    if(lane>=tiles) return;
    uint start=(lane/240u)*15360u+(lane%240u)*8u;
    // Task 5 saves the candidate and classifies tiles. Task 6 bounds
    // candidate SSE - 1.01 * baseline SSE on skipped tiles.
    bool traceTile=false;
    if(task==6u) traceTile=LOD_READ(2u*pixels+lane).w>0.;
    for(uint j=0u;j<64u;++j) {
        uint i=start+(j/8u)*1920u+j%8u;
        // Task 4 consumes the saved two-pass prefix and promotes the live
        // eight-pass mean to reference in-place. Each lane owns its pixels.
        LOD4 live=LOD_PIXEL(i);
        LOD3 saved=LOD_READ(i).xyz;
        if(task==6u) {
            LOD3 candidate=LOD_READ(pixels+i).xyz;
            LOD3 delta=candidate-(traceTile ? live.xyz : saved);
            sum.x+=(traceTile ? 1. : 101.)*dot(delta,delta);
            LOD3 residual=live.xyz-saved;
            if(traceTile) sum.y+=dot(residual,residual);
            continue;
        }
        if(task==5u) LOD_WRITE(pixels+i,live);
        LOD3 x=task==4u ? saved : live.xyz;
        LOD3 e=live.xyz-saved;
        if(task==4u) LOD_WRITE(i,live);
        LOD3 z=max(x,LOD3(0.,0.,0.));
        LOD3 v=round(255.*pow(z/(1.+z),LOD3(1./2.2,1./2.2,1./2.2)));
        LOD3 diff=LOD3(0.,0.,0.);
        if(task==1u || task==4u) {
            LOD4 stored=LOD4(v,0.);
            LOD_WRITE(pixels+i,stored);
        } else if(task==5u) {
            LOD3 b=max(saved,LOD3(0.,0.,0.));
            diff=abs(v-round(255.*pow(b/(1.+b),LOD3(1./2.2,1./2.2,1./2.2))));
        } else diff=abs(v-LOD_READ(pixels+i).xyz);
        sum.x+=dot(e,e);
        sum.y+=diff.x+diff.y+diff.z;
        sum.z+=float(diff.x>8.)+float(diff.y>8.)+float(diff.z>8.);
    }
    if(task==5u) sum.w=sum.x>0.005 ? 1. : 0.;
    if(task==6u) sum.w=traceTile ? 1. : 0.;
    LOD_WRITE(2u*pixels+lane,sum);
}
#undef LOD_ARGS
#undef LOD3
#undef LOD4
#undef LOD_READ
#undef LOD_WRITE
#undef LOD_PIXEL
