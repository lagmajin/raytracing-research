// Separate dispatch: no thread modifies the neighborhood being read.
#ifdef GL_core_profile
#define D4 vec4
#define D3 vec3
#define D2 uvec2
#else
#define D4 float4
#define D3 float3
#define D2 uint2
#endif
float meanNoise(D4 mean, D4 m, D4 signals) {
    float rgb = dot(m.xyz,D3(0.2126,0.7152,0.0722));
    // Avoid counting a glossy bounce twice.
    return max(0.0,max(rgb,max(signals.y,signals.w)))/max(1.0,mean.w*(mean.w-1.0));
}
D4 adaptiveResolve(D2 xy,D2 dim,bool smoothNoise) {
    uint i=xy.y*dim.x+xy.x, size=dim.x*dim.y;
    D4 center=queueMean(i), guide=resolveGuide(i,size);
    if (guide.w<=0.0) return center;
    float y=signalY(center.xyz);
    float variance=meanNoise(center,queueMoments(i,size),resolveSignal(i,size));
    if (variance<=1e-14) return center;
    D3 sum=D3(0.0,0.0,0.0);
    float weight=0.0, local=0.0, support=0.0;
    for (int dy=-2;dy<=2;++dy) for (int dx=-2;dx<=2;++dx) {
        int x=int(xy.x)+dx, row=int(xy.y)+dy;
        if (x<0 || row<0 || x>=int(dim.x) || row>=int(dim.y) || (dx==0 && dy==0)) continue;
        uint j=uint(row)*dim.x+uint(x);
        D4 g=resolveGuide(j,size);
        float cosine=dot(guide.xyz,g.xyz);
        if (g.w<=0.0 || cosine<0.90 || abs(g.w-guide.w)>0.035*guide.w) continue;
        float spatial=max(0.0,10.0*cosine-9.0)/(1.0+0.45*float(dx*dx+dy*dy));
        D4 other=queueMean(j);
        float v=meanNoise(other,queueMoments(j,size),resolveSignal(j,size));
        float l=signalY(other.xyz);
        float reliability=1.0/(1.0+4.0*v/(l*l+1e-6));
        local+=spatial*reliability*l;
        support+=spatial*reliability;
        // A spike's own variance can make any color distance look small.
        if (!smoothNoise || l>2.5*y+0.0005) continue;
        D3 diff=center.xyz-other.xyz;
        float colorDist=dot(diff,diff)/(1e-8+12.0*(variance+v));
        float w=spatial*reliability/(1.0+colorDist*colorDist);
        weight+=w;
        sum+=w*other.xyz;
    }
    if (support<1.0) return center;
    // A stable emitter or a persistent highlight is not an isolated spike.
    float cap=3.0*local/support+0.003;
    if (y>cap && variance>0.09*y*y) center.xyz*=cap/y;
    if (smoothNoise) {
        float ceiling=2.0*signalY(center.xyz)+0.0005;
        float strength=variance/(variance+0.0004*y*y+1e-9);
        center.xyz=(center.xyz+strength*sum)/(1.0+strength*weight);
        float filtered=signalY(center.xyz);
        if (filtered>ceiling) center.xyz*=ceiling/filtered;
    }
    return center;
}
#undef D2
#undef D3
#undef D4
