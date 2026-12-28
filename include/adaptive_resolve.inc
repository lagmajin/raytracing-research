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
bool bandFilter() {
#ifdef GL_core_profile
    return (params.meta.y&0x10000000u)!=0u;
#else
    return (control.y&0x00100000u)!=0u;
#endif
}
bool sharedWitness() {
#ifdef GL_core_profile
    return (params.meta.y&0x20000000u)!=0u;
#else
    return (control.y&0x00200000u)!=0u;
#endif
}
bool useShadowControl() {
#ifdef GL_core_profile
    return (params.meta.y&0x40000000u)!=0u;
#else
    return (control.y&0x00400000u)!=0u;
#endif
}
float meanNoise(D4 mean, D4 m, D4 signals) {
    float rgb = dot(m.xyz,D3(0.2126,0.7152,0.0722));
    // Avoid counting a glossy bounce twice.
    return max(0.0,max(rgb,max(signals.y,signals.w)))/max(1.0,mean.w*(mean.w-1.0));
}
#ifndef RT_PATH_WAVE
// Filter incident diffuse light, but keep view-dependent radiance in RGB.
// A peak dominating the history is different from a persistent bright edge.
D4 splitResolve(D2 xy,D2 dim,D4 center,D4 guide,float variance,bool feedback,bool pilot,bool iterative,bool detailMode) {
    uint i=xy.y*dim.x+xy.x, size=dim.x*dim.y;
    D4 a=resolveSurface(i,size), s=resolveReflection(i,size);
    D3 floorRGB=D3(0.055,0.055,0.055);
    D3 white=D3(1.0,1.0,1.0);
    D3 zero=D3(0.0,0.0,0.0);
    D3 albedo=clamp(a.xyz,floorRGB,white);
    D3 diffuse=max(center.xyz-s.xyz,zero);
    float y=signalY(center.xyz);
    float peak=s.w/max(1e-8,center.w*y);
    // Small roughness makes view-dependent detail particularly narrow.
    bool sharp=a.w>=0.0 && a.w<0.68;
    // The raster guide has no subpixel temporal averaging. Keep its
    // original rejection of high-variance neighbors for smooth finishes.
#ifdef GL_core_profile
    bool wideWeights=feedback && a.w>=0.60;
#else
    bool wideWeights=feedback;
#endif
    bool controlled=detailMode && !pilot && useShadowControl();
    bool sharedMode=controlled && sharedWitness();
    float rough=a.w*a.w;
    // Relax the specular edge test only where the estimate is uncertain.
    float uncertainty=variance/(variance+0.009*y*y+1e-10);
    float spread=rough+(1.0-rough)*uncertainty;
    D3 lightSum=zero, glossSum=zero;
    // Compare one-pixel and wider albedo differences. A ramp has
    // little fine energy relative to the outer band. Weave persists.
    bool bands=sharedMode && bandFilter();
    D4 energy=D4(0.0,0.0,0.0,0.0);
    float neighborVariance=0.0;
    float dw=0.0, sw=0.0, local=0.0, support=0.0, peers=0.0;
    int radius=iterative && pilot ? 1 : (feedback && !pilot && !sharp ? 3 : 2);
    if(iterative && !pilot && a.w>=0.8 && uncertainty>(detailMode ? 0.48 : 0.70)) radius=4;
    for(int dy=-radius;dy<=radius;++dy) for(int dx=-radius;dx<=radius;++dx) {
        int x=int(xy.x)+dx, row=int(xy.y)+dy;
        if(x<0 || row<0 || x>=int(dim.x) || row>=int(dim.y) || (dx==0 && dy==0)) continue;
        uint j=uint(row)*dim.x+uint(x);
        D4 g=resolveGuide(j,size);
        float cosine=dot(guide.xyz,g.xyz);
        float depth=abs(g.w-guide.w)/guide.w;
        if(g.w<=0.0 || cosine<0.90 || depth>(iterative && cosine>0.99 ? 0.06 : 0.035)) continue;
        D4 b=resolveSurface(j,size);
        D3 otherAlbedo=clamp(b.xyz,floorRGB,white);
        D3 edge=(albedo-otherAlbedo)/(albedo+otherAlbedo);
        float dr=a.w-b.w;
        float contrast=dot(edge,edge)+6.0*dr*dr;
        if(contrast>0.45) continue;
        if(bands) {
            float e=min(0.04,dot(edge,edge));
            if(dx*dx+dy*dy<=2) { energy.x+=e; energy.y+=1.0; }
            else { energy.z+=e; energy.w+=1.0; }
        }
        D4 other=queueMean(j), t=resolveReflection(j,size);
        float l=signalY(other.xyz);
        float v=meanNoise(other,queueMoments(j,size),resolveSignal(j,size));
        bool broad=iterative && a.w>=0.8;
        if(detailMode && pilot) neighborVariance+=min(v,4.0*variance);
        if(broad) v*=0.70;
        float reliability=wideWeights ? 1.5 : (feedback ? 3.7 : 4.0);
        if(iterative && sharp && wideWeights) reliability*=0.75;
        if(detailMode && !pilot && !sharp) reliability*=0.45;
        if(controlled) reliability*=bands ? 0.32 : 0.4;
        float w=max(0.0,10.0*cosine-9.0)/
            ((1.0+0.45*float(dx*dx+dy*dy))*(1.0+(wideWeights ? 1.0 : 2.0)*contrast+(iterative ? 400.0 : 800.0)*depth*depth)*(1.0+reliability*v/(l*l+1e-6)));
        local+=w*l;
        support+=w;
        if(l>0.55*y && t.w<0.42*other.w*l) peers+=w;
        // A low central estimate can otherwise veto every brighter neighbor.
        bool reliable=feedback && v<(controlled ? 0.35 : detailMode ? 0.25 : (iterative ? 0.22 : 0.15))*l*l;
        if(l>2.5*y+0.0005) {
            if(!reliable || l>=(controlled ? 8.0 : detailMode ? 6.0 : 5.0)*y+0.003) continue;
            if(!wideWeights) w*=detailMode ? 1.0 : (iterative ? 0.85 : 0.65);
        }
        D3 ratio=albedo/otherAlbedo;
        // Preserve low-contrast albedo modulation after spatial averaging.
        if(feedback) {
            float gain=wideWeights ? 0.36 : 0.19;
            if(iterative) gain=wideWeights ? (a.w<0.0 ? 0.38 : 0.33) : 0.16;
            if(detailMode && !pilot) {
                // Soft-threshold the pairwise Haar high band in albedo space.
                float amplitude=sqrt(dot(edge,edge));
                float keep=max(0.0,1.0-0.006/max(amplitude,1e-6));
                gain+=keep*(sharedMode ? (sharp ? 2.0 : 1.35) : (sharp ? 1.6 : 0.36))/(1.0+18.0*amplitude);
            }
            ratio*=white+gain*edge;
        }
        D3 d=max(other.xyz-t.xyz,zero)*ratio;
        D3 diff=diffuse-d;
        float dist=dot(diff,diff)/(1e-8+(broad ? 20.0 : 12.0)*(variance+v));
        float wd=w/(1.0+dist*dist);
        lightSum+=wd*d;
        dw+=wd;
        D3 spec=s.xyz-t.xyz;
        float sd=dot(spec,spec)/(1e-8+(2.0+14.0*spread)*(variance+v));
        float ws=w/(1.0+sd*sd+max(0.0,1.0-cosine)*36.0/(spread+0.05));
        glossSum+=ws*t.xyz;
        sw+=ws;
    }
    if(detailMode && pilot) center.w=neighborVariance;
    bool isolated=detailMode && !pilot && (y<0.15 || y>0.75) && peak>0.7 && peers<0.4;
    float rest=isolated ? max(0.0,(center.w*y-s.w)/max(1.0,center.w-1.0)) : y;
    if(isolated && support<0.6 && variance>0.12*y*y) {
        // Subtract the peak pass analytically. This estimate informs
        // only the display resolve, never subsequent sampling statistics.
        float nearby=support>0.1 ? local/support : rest;
        float ceiling=1.8*max(rest,nearby)+0.002;
        if(y>ceiling) center.xyz*=ceiling/y;
    }
    if(support<0.6) return center;
    float cap=(iterative && !sharp ? 2.65 : 3.0)*local/support+0.003;
    if(isolated && peak>0.78) {
        cap=min(cap,1.85*max(rest,local/support)+0.001);
    }
    bool spike=y>cap && variance>0.09*y*y && peak>0.31 && peers<0.4;
    float scale=spike ? cap/y : 1.0;
    if(isolated && peak>0.85 && peers<0.3 && variance>0.2*y*y) {
        scale=min(scale,(2.5*rest+0.001)/max(y,1e-8));
    }
    float k=variance/(variance+0.0004*y*y+1e-9);
    // Jittered weave normals already integrate some of the fiber footprint.
    if(wideWeights && a.w>=0.0) k*=sharp ? 1.08 : 1.35;
    if(a.w<0.0) k*=iterative ? 0.31 : (feedback ? 0.285 : 0.48);
    float ks=k*(0.06+1.55*spread);
    if(iterative && a.w>=0.8) k*=1.85;
    if(detailMode && !pilot) {
        if(a.w<0.0) k*=0.84;
        if(y>0.45 && peak<0.5) { k*=0.7; ks*=0.7; }
        if(a.w>=0.8 && y<0.25) k*=1.5;
        if(y>0.07 && y<1.0 && peak<0.35) scale=1.0;
    }
    if(iterative && sharp) ks*=wideWeights ? 1.2 : 1.0;
    if(detailMode && !pilot && !wideWeights) ks*=0.95;
    if(wideWeights) ks*=1.0+0.25*uncertainty;
    // Preserve the central response on textured diffuse surfaces.
    if(controlled && !sharedMode) { k*=1.65; ks*=1.35; }
    if(bands) {
        float fine=energy.x/max(1.0,energy.y);
        float coarse=energy.z/max(1.0,energy.w);
        float detail=smoothstep(0.0001,0.0015,fine-0.22*coarse);
        if(a.w<0.0) detail=1.0;
        if(peak>0.50 && peers<0.25 && y<0.30)
            scale=min(scale,(1.25*local/support+0.001)/max(y,1e-8));
        k*=3.0-2.2*detail;
        ks*=2.0-1.05*detail;
    }
    // Avoid amplifying isolated positive residuals in dark neighborhoods.
    if(controlled && peak>0.45 && peers<0.25 && variance>0.12*y*y && y<0.20)
        scale=min(scale,cap/max(y,1e-8));
    if(sharedMode && peak>(bands ? 0.4 : 0.55) && peers<0.3 && variance>0.10*y*y && y<0.35)
        scale=min(scale,((bands ? 1.45 : 1.85)*local/support+0.001)/max(y,1e-8));
    if(!spike && peak<0.31 && y>cap) return center;
    D3 result=(scale*diffuse+k*lightSum)/(1.0+k*dw)
             +(scale*s.xyz+ks*glossSum)/(1.0+ks*sw);
    center.xyz=result*min(1.0,((controlled ? (bands ? 2.0 : sharedMode ? 2.0 : 3.0) : 2.0)*scale*y+0.0005)/max(1e-8,signalY(result)));
    return center;
}
#endif
D4 adaptiveResolve(D2 xy,D2 dim,bool smoothNoise,bool splitMode,bool feedback,bool iterative,bool detailMode) {
    uint i=xy.y*dim.x+xy.x, size=dim.x*dim.y;
    D4 center=queueMean(i), guide=resolveGuide(i,size);
    if (guide.w<=0.0) return center;
    float y=signalY(center.xyz);
    float variance=meanNoise(center,queueMoments(i,size),resolveSignal(i,size));
    if (variance<=1e-14) return center;
#ifndef RT_PATH_WAVE
    if (splitMode) return splitResolve(xy,dim,center,guide,variance,feedback,false,iterative,detailMode);
#endif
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
#ifndef RT_PATH_WAVE
// One pilot resolve after six passes. A residual is a correction, not
// ground truth. Blend it with a noise floor to protect isolated edges.
float feedbackBudget(D2 xy,D2 dim,float tolerance) {
    uint i=xy.y*dim.x+xy.x, size=dim.x*dim.y;
    D4 center=queueMean(i), guide=resolveGuide(i,size);
    if(guide.w<=0.0 || center.w<6.0) return 0.0;
    // High-contrast reflection and grazing fiber detail need longer histories.
    D4 surface=resolveSurface(i,size);
    if(signalY(center.xyz)>0.15 || surface.w<0.60 || signalY(resolveReflection(i,size).xyz)>0.3*signalY(center.xyz))
        return 0.0;
    float v=meanNoise(center,queueMoments(i,size),resolveSignal(i,size));
    if(v<=1e-14) return 0.0;
    D4 filtered=splitResolve(xy,dim,center,guide,v,true,true,false,false);
    D3 delta=filtered.xyz-center.xyz;
    float y=signalY(filtered.xyz);
    float scale=max(0.002,y)*tolerance;
    float risk=(0.18*dot(delta,delta)+0.35*v)/(scale*scale);
    // Zero retains the original guard, including its dark-pixel minimum.
    if(risk>4.0) return 0.0;
    return risk<0.135 ? 6.0 : risk<0.40 ? 8.0 : risk<0.90 ? 11.0 : 14.0;
}
// Zero delegates to the guard, negative pauses, positive resumes.
float iterativeBudget(D2 xy,D2 dim,float tolerance,uint passNumber,bool detailMode) {
    uint i=xy.y*dim.x+xy.x, size=dim.x*dim.y;
    D4 center=queueMean(i), guide=resolveGuide(i,size);
    float last=-1.0;
    if(passNumber>5u) last=pilotRead(i,size);
    float v=meanNoise(center,queueMoments(i,size),resolveSignal(i,size));
    if(guide.w<=0.0 || v<=1e-14) {
        pilotWrite(i,size,-1.0);
        return 0.0;
    }
    D4 a=resolveSurface(i,size);
    float raw=signalY(center.xyz);
    bool detail=a.w<0.78 || signalY(resolveReflection(i,size).xyz)>0.30*raw;
    float limit=passNumber==5u ? 0.165 : (passNumber==7u ? 0.40 : 1.35);
    if(raw>0.15) limit*=0.30;
    if(detail) limit*=0.045;
    // Skip the gather on very noisy active pixels. Paused pixels still
    // need a fresh neighborhood estimate before they can be reactivated.
    float bound=tolerance*max(0.003,raw);
    if(detailMode && raw>0.25 && v>0.08*raw*raw && center.w<float(passNumber)) {
        pilotWrite(i,size,-1.0);
        return 1.0;
    }
    if(center.w>=float(passNumber) && v>12.0*limit*bound*bound) {
        pilotWrite(i,size,-1.0);
        return 0.0;
    }
    D4 filtered=splitResolve(xy,dim,center,guide,v,true,true,true,detailMode);
    float y=signalY(filtered.xyz);
    pilotWrite(i,size,y);
    D3 delta=filtered.xyz-center.xyz;
    float scale=max(0.003,y)*tolerance;
    float drift=last<0.0 ? 0.0 : abs(last-y);
    if(detailMode) {
        // Shrink isolated variance estimates toward the neighborhood.
        v=0.92*v+0.08*(filtered.w/8.0);
        limit*=raw>0.15 ? 1.25 : 1.75;
        if(useShadowControl()) limit*=bandFilter() ? (detail ? 2.35 : 2.85) : (sharedWitness() ? 1.7 : 1.25);
    }
    float risk=(0.09*dot(delta,delta)+0.26*v+0.55*drift*drift)/(scale*scale);
    if(last>=0.0 && drift>1.6*scale && risk>1.5 && center.w<float(passNumber)) return 1.0;
    if(detail && passNumber<=(detailMode && a.w>=0.6 ? 5u : 7u)) return 0.0;
    return risk<limit ? -1.0 : 0.0;
}
// The resolved plane is immutable here. Shrink the remaining one-pixel
// band only across consistent material and geometry, before tone mapping.
D4 publishBands(D2 xy,D2 dim) {
    uint size=dim.x*dim.y, i=xy.y*dim.x+xy.x;
    D4 c=resolvedBand(i,size), g=resolveGuide(i,size), a=resolveSurface(i,size);
    if(g.w<=0.0 || a.w<0.0 || xy.x==0u || xy.y==0u ||
       xy.x+1u>=dim.x || xy.y+1u>=dim.y) return c;
    float y=signalY(c.xyz);
    D3 residual=D3(0.0,0.0,0.0);
    float support=0.0;
    for(uint k=0u;k<4u;++k) {
        uint j=k==0u ? i-1u : k==1u ? i+1u : k==2u ? i-dim.x : i+dim.x;
        D4 h=resolveGuide(j,size), b=resolveSurface(j,size);
        if(h.w<=0.0 || abs(g.w-h.w)>0.012*g.w || dot(g.xyz,h.xyz)<0.99 ||
           abs(a.w-b.w)>0.03) continue;
        D3 edge=(a.xyz-b.xyz)/(a.xyz+b.xyz+D3(0.08,0.08,0.08));
        D3 other=resolvedBand(j,size).xyz;
        float l=signalY(other);
        float dy=(y-l)/(y+l+0.001);
        float w=1.0/(1.0+1800.0*dot(edge,edge)+24.0*dy*dy);
        support+=w;
        residual+=w*(other-c.xyz);
    }
    if(support>1.0) c.xyz+=0.12*residual;
    return c;
}
#endif
#undef D2
#undef D3
#undef D4
