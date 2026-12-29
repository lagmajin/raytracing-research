// Welford over RGB pass means. The sum of channel variances estimates
// squared Euclidean error. A negative count marks a frozen pixel.
#ifdef GL_core_profile
#define MOM_RGB vec3
#define MOM_RGBA vec4
#else
#define MOM_RGB float3
#define MOM_RGBA float4
#endif
MOM_RGBA updateMoments(MOM_RGB value, MOM_RGBA previous, inout MOM_RGBA moments, float tolerance) {
    float n = previous.w + 1.0;
    MOM_RGB delta = value - previous.xyz;
    MOM_RGB mean = previous.xyz + delta / n;
    if (tolerance > 0.0) {
        moments.xyz += delta * (value - mean);
        if (n >= 4.0) {
            float limit = tolerance * max(length(mean), 0.02);
            float total = moments.x + moments.y + moments.z;
            bool quiet = total <= n * (n - 1.0) * limit * limit;
            // Require two consecutive checks. Keep early dark paths alive
            // until eight samples because rare emitters may arrive late.
            if (quiet && moments.w > 0.0 && (length(mean) > 0.0 || n >= 8.0)) n = -n;
            moments.w = quiet ? 1.0 : 0.0;
        }
    }
    return MOM_RGBA(mean,n);
}
// Guarded mode keeps counts positive. Pack the quiet streak, the observed
// primary material and a local convergence candidate into the spare channel.
MOM_RGBA guardedMoments(MOM_RGB value, MOM_RGBA previous, inout MOM_RGBA moments,
                        float tolerance, bool glossy, float indirect) {
    uint flags = uint(moments.w);
    glossy = glossy || (flags & 2u) != 0u;
    bool bounced = indirect > 0.35 * length(value) || (flags & 4u) != 0u;
    moments.w = float(flags & 1u);
    float scale = glossy ? 0.65 : 1.0;
    if (bounced) scale = min(scale, 0.8);
    if (length(previous.xyz) < 0.035) scale = min(scale, 0.7);
    MOM_RGBA mean = updateMoments(value, previous, moments, tolerance * scale);
    float minimum = glossy || bounced || length(mean.xyz) < 0.035 ? 8.0 : 5.0;
    bool candidate = mean.w < 0.0 && -mean.w >= minimum;
    mean.w = abs(mean.w);
    moments.w += (glossy ? 2.0 : 0.0) + (bounced ? 4.0 : 0.0) + (candidate ? 8.0 : 0.0);
    return mean;
}
// One pair (mean,M2) per scalar signal. Glossy-primary and indirect
// radiance can overlap. They are stopping tests, not additive AOVs.
float signalY(MOM_RGB rgb) { return dot(rgb,MOM_RGB(0.2126,0.7152,0.0722)); }
bool noisySignal(float value, float n, float budget, inout float avg, inout float m2) {
    float delta = value - avg;
    avg += delta/n;
    m2 += delta*(value-avg);
    return m2 > n*(n-1.0)*budget*budget;
}
void refineStop(MOM_RGBA previous, MOM_RGB value, float glossy, float indirect,
                float tolerance, inout MOM_RGBA moments, inout MOM_RGBA signals,
                float oldFlags, float oldVariance) {
    float n = previous.w + 1.0;
    float avg = signalY(previous.xyz);
    float y = signalY(value);
    float budget = tolerance*max(avg,0.012);
    bool noisyGloss = noisySignal(glossy,n,0.72*budget,signals.x,signals.y);
    bool noisyBounce = noisySignal(indirect,n,0.82*budget,signals.z,signals.w);
    // Low four fractional bits are a countdown. The triggering observation
    // stays unmodified in the running mean and both variance estimators.
    float remaining = max(0.0,(oldFlags-floor(oldFlags))*16.0-1.0);
    float spike = y-avg;
    if (n>=4.0 && spike>max(0.02,4.0*avg) &&
        spike*spike*(n-2.0)>9.0*oldVariance) remaining=4.0;
    if (remaining>0.0 || noisyGloss || noisyBounce)
        moments.w = float(uint(moments.w)&6u);
    moments.w += remaining/16.0;
}
// RGB running reflection mean and the brightest unfiltered pass.
MOM_RGBA reflectionHistory(MOM_RGBA h,float n,MOM_RGB reflection,MOM_RGB value) {
    MOM_RGB sampleRGB=clamp(reflection,MOM_RGB(0.0,0.0,0.0),value);
    return MOM_RGBA(h.xyz+(sampleRGB-h.xyz)/(n+1.0),max(h.w,signalY(value)));
}
// Compact two radiance records into one 16-byte plane. Positions, IDs,
// variance and reconnect data stay full precision. On overflow return
// an empty record so the next pass traces new paths.
#ifdef GL_core_profile
#define GPACK(v) packHalf2x16(v)
#define GUNPACK(v) unpackHalf2x16(v)
#define G4U uvec4
#else
#define G4U uint4
uint packGiPair(float2 xy) { uint2 u=f32tof16(xy); return u.x|(u.y<<16); }
float2 unpackGiPair(uint u) { return f16tof32(uint2(u&65535u,u>>16)); }
#define GPACK(v) packGiPair(v)
#define GUNPACK(v) unpackGiPair(v)
#endif
G4U giPack(MOM_RGBA avg,MOM_RGBA pool) {
    MOM_RGBA peak=max(abs(avg),abs(pool));
    if(!(max(max(peak.x,peak.y),max(peak.z,peak.w))<=65504.0 && avg.w<=2048.0))
        return G4U(0u,0u,0u,0u);
    return G4U(GPACK(avg.xy),GPACK(avg.zw),GPACK(pool.xy),GPACK(pool.zw));
}
void giUnpack(G4U bits,out MOM_RGBA avg,out MOM_RGBA pool) {
    avg=MOM_RGBA(GUNPACK(bits.x),GUNPACK(bits.y));
    pool=MOM_RGBA(GUNPACK(bits.z),GUNPACK(bits.w));
}
#undef G4U
#undef GPACK
#undef GUNPACK

// Balance the old and local cosine proposals in the same measure.
// shift = J * cosNew / cosOld. Old density in new solid angle is
// cosOld/(pi*J). Store twice its balance weight as effective mass.
MOM_RGB giDiffuseMIS(MOM_RGB estimate,MOM_RGBA oldSurface,MOM_RGB tint,
                     float shift,float oldCosApprox,out float mass) {
    mass=0.0;
    if(oldSurface.w<0.1 || min(oldSurface.x,min(oldSurface.y,oldSurface.z))<0.001)
        return MOM_RGB(0.0,0.0,0.0);
    float densityRatio=shift*oldCosApprox/oldSurface.w;
    if(densityRatio<0.75 || densityRatio>1.33334) return MOM_RGB(0.0,0.0,0.0);
    mass=2.0/(1.0+densityRatio);
    return estimate*(tint/oldSurface.xyz)*(densityRatio*mass);
}
// Glossy records hold f*cos and negative proposal PDF. Transform
// the old density to the new solid angle before balancing proposals.
MOM_RGB giGlossMIS(MOM_RGB value,MOM_RGBA prior,MOM_RGBA current,float jac,out float mass) {
    mass=0.0;
    if(prior.w>=-0.0001 || current.w>=-0.0001 ||
       min(prior.x,min(prior.y,prior.z))<0.0001) return MOM_RGB(0.0,0.0,0.0);
    float ratio=jac*current.w/prior.w;
    MOM_RGB gain=jac*current.xyz/prior.xyz;
    if(!(ratio>0.8 && ratio<1.25 && min(gain.x,min(gain.y,gain.z))>0.8 &&
         max(gain.x,max(gain.y,gain.z))<1.25)) return MOM_RGB(0.0,0.0,0.0);
    mass=2.0/(1.0+ratio);
    return value*gain*mass;
}
// Delta paths have discrete support. Only reuse the same view ray and
// receiver. The sampled Fresnel branch and eta weight are already in RGB.
bool giSameRay(MOM_RGB offset,MOM_RGB view,MOM_RGB incident) {
    MOM_RGB error=normalize(view)-incident;
    return dot(offset,offset)<1e-12 && dot(error,error)<1e-12;
}
// Diffuse path reservoir. Each candidate is already divided by its
// sampling PDF. Keep the weighted winner and fresh-only RGB moments.
// Reconnect a locally Lambertian segment. Convert the solid angle
// at the old receiver to the new one, then update the receiver cosine.
// The local albedo and incident radiance are assumed constant.
// #84: compare the area of a pixel projected onto the receiver with
// the area covered by one cosine-weighted sample at the next diffuse vertex.
// Distance squared / (PDF * projected cosine) is in world area units.
// This is a local eligibility heuristic, not a visibility certificate.
bool giFootprint(MOM_RGB oldLink, MOM_RGB link, MOM_RGB n, MOM_RGB source,
                 MOM_RGB eyeRay, float pixelAngle, float samples) {
    float d2=dot(eyeRay,eyeRay);
    float a2=dot(oldLink,oldLink), b2=dot(link,link);
    if(min(d2,min(a2,b2))<1e-6) return false;
    float incidence=abs(dot(n,eyeRay))/sqrt(d2);
    if(incidence<0.1) return false;
    float pixelArea=d2*pixelAngle*pixelAngle/incidence;
    MOM_RGB u=oldLink/sqrt(a2), v=link/sqrt(b2);
    float oldProj=dot(n,u)*abs(dot(source,u));
    float newProj=dot(n,v)*abs(dot(source,v));
    if(min(oldProj,newProj)<0.02) return false;
    float proposalArea=3.14159265*min(a2/oldProj,b2/newProj)/max(1.0,samples);
    MOM_RGB displacement=oldLink-link;
    return pixelArea<=proposalArea && dot(displacement,displacement)<=pixelArea;
}
float giShift(MOM_RGB oldSegment,MOM_RGB segment,MOM_RGB receiver,MOM_RGB source) {
    float a=length(oldSegment), b=length(segment);
    if(min(a,b)<0.001) return 0.0;
    MOM_RGB u=oldSegment/a, v=segment/b;
    float cu=dot(source,u), cv=dot(source,v);
    float ru=dot(receiver,u), rv=dot(receiver,v);
    if(cu*cv<=0.0 || min(abs(cu),abs(cv))<0.1 || min(ru,rv)<0.1) return 0.0;
    float ratio=(cv/cu)*(a/b)*(a/b)*(rv/ru);
    return ratio>=0.8 && ratio<=1.25 ? ratio : 0.0;
}
bool giOffer(inout MOM_RGBA pool,MOM_RGB value,float u) {
    float w=max(0.0,signalY(value));
    pool.w+=w;
    if(u*pool.w>=w) return false;
    pool.xyz=value;
    return true;
}
MOM_RGB giEstimate(MOM_RGBA pool,float count) {
    return pool.xyz*(pool.w/max(1e-20,count*signalY(pool.xyz)));
}
void giFresh(inout MOM_RGBA avg,inout MOM_RGBA stats,MOM_RGB value) {
    MOM_RGB delta=value-avg.xyz;
    avg.w+=1.0;
    avg.xyz+=delta/avg.w;
    stats.x+=dot(delta,value-avg.xyz);
}
// Only count real observations toward the variance guard. A prior link
// permits one earlier replay; odd passes still refresh the local estimate.
bool giLinkedReady(MOM_RGBA avg,MOM_RGBA stats,uint passId) {
    return stats.z>0.0 && passId>0u && (passId&1u)==0u && avg.w>=4.0 &&
        signalY(avg.xyz)<0.12 &&
        stats.x<0.03*avg.w*(avg.w-1.0)*max(0.0009,dot(avg.xyz,avg.xyz));
}
bool giReady(MOM_RGBA avg,MOM_RGBA stats,uint passId,bool adaptiveGI) {
    if(passId<5u || avg.w<6.0 || signalY(avg.xyz)>0.15) return false;
    // Compare estimated squared standard error with a scene-linear floor.
    float norm2=max(0.0009,dot(avg.xyz,avg.xyz));
    float denom=avg.w*(avg.w-1.0)*norm2;
    float e=stats.x;
    // Low-error diffuse tails can go longer between refreshes.
    // At least one of every six passes still follows a new path.
    if(adaptiveGI && avg.w>=8.0 && e<0.030*denom && norm2<0.018)
        return passId%6u!=5u;
#ifdef GL_core_profile
    // Keep path counts coherent on even passes. Refresh low-variance paths and
    // outliers at different rates between these shared replay passes.
    if(e<0.065*denom) return (passId%4u)!=3u;
    if(e<0.65*denom) return (passId&1u)==0u;
#else
    if(e<0.065*denom) return (passId%4u)!=1u;
    if(e<0.22*denom) return (passId&1u)==0u;
#endif
    return false;
}
// Do not freeze rare Fresnel branches or sharp highlights on a short prefix.
bool giDirectionalReady(MOM_RGBA avg,MOM_RGBA stats,uint passId) {
    if(avg.w<12.0 || (passId&1u)!=0u || signalY(avg.xyz)>0.12) return false;
    return stats.x<0.012*avg.w*(avg.w-1.0)*max(0.0001,dot(avg.xyz,avg.xyz));
}
MOM_RGB giReplay(MOM_RGBA avg,MOM_RGBA stats,MOM_RGBA pool) {
    // Each validated temporal reservoir counts as one proposal, never
    // as an independent observation in the error estimate.
    return avg.xyz*0.875+giEstimate(pool,avg.w+stats.z)*0.125;
}
#undef MOM_RGB
#undef MOM_RGBA
