// The selection dispatch reads an immutable snapshot of the previous pass.
// No tracing happens until its queue and indirect arguments are visible.
#ifdef GL_core_profile
#define Q4 vec4
#define Q2 uvec2
#define Q_SHARED shared
#define Q_SYNC barrier()
#define Q_LOCAL(dst) dst = atomicAdd(queueCount,1u)
#else
#define Q4 float4
#define Q2 uint2
#define Q_SHARED groupshared
#define Q_SYNC GroupMemoryBarrierWithGroupSync()
#define Q_LOCAL(dst) InterlockedAdd(queueCount,1u,dst)
#endif
Q_SHARED uint queueCount, queueBase;

bool noisyNeighbor(uint i, uint size, float tolerance) {
    Q4 mean = queueMean(i);
    Q4 m = queueMoments(i,size);
    float limit = tolerance * max(length(mean.xyz),0.02);
    return m.x+m.y+m.z > 2.25 * mean.w * (mean.w-1.0) * limit * limit;
}

bool needsPass(uint i, Q2 dim, float tolerance) {
    uint size = dim.x*dim.y;
    if (queueMoments(i,size).w < 8.0) return true;
    uint x = i%dim.x;
    // Four-connected stencil, bounded at row and image edges.
    return noisyNeighbor(i-(i>=dim.x ? dim.x : 0u),size,tolerance)
        || noisyNeighbor(i+(i<size-dim.x ? dim.x : 0u),size,tolerance)
        || noisyNeighbor(i-(x>0u ? 1u : 0u),size,tolerance)
        || noisyNeighbor(i+(x+1u<dim.x ? 1u : 0u),size,tolerance);
}

// Reserve a contiguous segment once per 8x8 group. Pixel IDs, not queue
// positions, remain the RNG keys. A padded 2D dispatch supports large films.
void selectPixels(Q2 xy, Q2 dim, float tolerance, bool pack, uint feedbackPass, bool iterative, bool detailMode) {
    uint lane = (xy.y%8u)*8u+xy.x%8u;
    bool valid = xy.x<dim.x && xy.y<dim.y;
    uint i = xy.y*dim.x+xy.x, size=dim.x*dim.y;
    bool take = false;
    if (valid) {
        if (iterative) {
            // Revisit inactive pixels too: new neighbors can invalidate a stop.
            float decision;
            if (feedbackPass==5u || feedbackPass==7u || feedbackPass==10u || feedbackPass==13u) {
                decision=iterativeBudget(xy,dim,tolerance,feedbackPass,detailMode);
                feedbackWrite(i,size,decision);
            } else decision=feedbackRead(i,size);
            float flags=queueMoments(i,size).w;
            if (flags==floor(flags) && decision!=0.0)
                take=decision>0.0;
            else take=needsPass(i,dim,tolerance);
        } else take=needsPass(i,dim,tolerance);
        if (!iterative && feedbackPass>=6u) {
            // All lanes see immutable history. No filtered color enters Welford.
            float target;
            if (feedbackPass==6u) {
                target=feedbackBudget(xy,dim,tolerance);
                feedbackWrite(i,size,target);
            } else target=feedbackRead(i,size);
            Q4 m=queueMoments(i,size);
            bool spikeHold=m.w!=floor(m.w);
            if (target>0.0 && !spikeHold)
                take=float(feedbackPass)<target && (take || target>=14.0);
        }
    }
    if (!pack) {
        if (valid) queueWrite(size,i,take ? 1u : 0u);
        return;
    }
    if (lane==0u) queueCount=0u;
    Q_SYNC;
    uint offset=0u;
    if (take) { Q_LOCAL(offset); }
    Q_SYNC;
    if (lane==0u && queueCount>0u) queueBase = queueReserve(size,queueCount);
    Q_SYNC;
    if (take) queueWrite(size,queueBase+offset,i);
}
#undef Q4
#undef Q2
#undef Q_SHARED
#undef Q_SYNC
#undef Q_LOCAL
