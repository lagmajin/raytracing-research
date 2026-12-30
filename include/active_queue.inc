// The selection dispatch reads an immutable snapshot of the previous pass.
// No tracing happens until its queue and indirect arguments are visible.
#ifdef GL_core_profile
#define Q4 vec4
#define Q2 uvec2
#define Q_SHARED shared
#define Q_SYNC barrier()
#define Q_LOCAL(dst,stepSize) dst = atomicAdd(queueCount,stepSize)
#else
#define Q4 float4
#define Q2 uint2
#define Q_SHARED groupshared
#define Q_SYNC GroupMemoryBarrierWithGroupSync()
#define Q_LOCAL(dst,stepSize) InterlockedAdd(queueCount,stepSize,dst)
#endif
Q_SHARED uint queueCount, queueBase;

bool noisyNeighbor(uint i, uint size, float tolerance) {
    Q4 mean = queueMean(i);
    Q4 m = queueMoments(i,size);
    float limit2 = tolerance*tolerance*max(dot(mean.xyz,mean.xyz),0.0004);
    return m.x+m.y+m.z > 2.25 * mean.w * (mean.w-1.0) * limit2;
}

bool needsPass(uint i, Q2 dim, float tolerance) {
    uint size = dim.x*dim.y;
    if (queueMoments(i,size).w < 8.0) return true;
    uint x = i%dim.x;
#ifdef RT_GRADIENT_BUDGET
    // The queue pass only reads the previous image. Never relax a center
    // whose own variance still fails the original neighbor threshold.
    float y = signalY(queueMean(i).xyz);
    float g = abs(y-signalY(queueMean(i-(i>=dim.x ? dim.x : 0u)).xyz))
            + abs(y-signalY(queueMean(i+(i<size-dim.x ? dim.x : 0u)).xyz))
            + abs(y-signalY(queueMean(i-(x>0u ? 1u : 0u)).xyz))
            + abs(y-signalY(queueMean(i+(x+1u<dim.x ? 1u : 0u)).xyz));
    float contrast = g / (4.0 * max(abs(y),0.02));
#if RT_GRADIENT_BUDGET == 2
    if (contrast < 0.20) return noisyNeighbor(i,size,tolerance);
#else
    if (contrast < 0.20 && !noisyNeighbor(i,size,tolerance))
        tolerance *= 1.0 + 0.35 * (1.0 - 5.0 * contrast);
#endif
#endif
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
        // Quiet pixels can bypass the split-filter pilot. Keep
        // spike holds and deep shadows on the full path.
        bool settled=false;
        if(giCompactMode() && iterative && feedbackPass>=5u) {
            Q4 m=queueMoments(i,size);
            if(m.w>=9.0 && m.w==floor(m.w)) {
                Q4 avg=queueMean(i);
                float y=signalY(avg.xyz);
                // Keep strict bounds on indirect and view-dependent paths.
                float gate=m.w==9.0 ? 0.20 : 0.035;
                settled=y>0.012 && y<0.18 &&
                    meanNoise(avg,m,resolveSignal(i,size))<gate*tolerance*tolerance*y*y;
            }
        }
        if(settled) {
            pilotWrite(i,size,-1.0);
            feedbackWrite(i,size,-1.0);
        } else if (iterative) {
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
    // One byte per material stream, at most 64 live paths in a tile.
    // The packed atomic returns a unique rank within each stream.
    uint bin=0u;
    if (take) {
        if(materialWaves()) bin=materialBin(i,size);
        else if(giCompactMode() && resolveSurface(i,size).w<0.95) bin=1u;
        Q_LOCAL(offset,1u<<(8u*bin));
    }
    Q_SYNC;
    // Prefix sums in all four bytes without carry.
    uint prefix=queueCount*0x01010101u;
    offset=((offset>>(8u*bin))&255u)+(((prefix<<8u)>>(8u*bin))&255u);
    if (lane==0u && queueCount>0u) queueBase = queueReserve(size,prefix>>24u);
    Q_SYNC;
    if (take) queueWrite(size,queueBase+offset,i);
}
#undef Q4
#undef Q2
#undef Q_SHARED
#undef Q_SYNC
#undef Q_LOCAL
