// One neighbourhood traversal for the MLP features and the two lobe filters.
// The unassisted MLP uses the identical three log-RGB bases as the CUDA model.
#include "path_model.inc"
// Reuse the retired ray origin plane. The existing dispatch barrier
// publishes the log features before any neighbouring pixel reads them.
void wfPrepareFilter(uint i,uint size,uint samples) {
    F avg=queueMean(i);
    V rgb=max(avg.xyz,V(0,0,0));
    V spec=min(rgb,wfLoad(wfSpec(size,i)).xyz*(float(samples)/max(1.0,avg.w)));
    wfStore(size+i,F(log(1.0+10.0*spec),signalY(log(1.0+10.0*rgb))));
    wfStore(wfSpec(size,i),F(rgb-spec,0));
}
// 8x8 output with a two-pixel halo. Only final resolve accesses this
// storage. No group may write plane zero before the separate retire pass.
WF_SHARED F wfTileLog[144];
WF_SHARED F wfTileBody[144];
WF_SHARED F wfTileGuide[144];
WF_SHARED F wfTileSurface[144];
bool wfTiled(WF_DIM dim) {
#if defined(WF_PRECOMPUTE_LOG) || defined(WF_LINEAR_FILTER)
    return false;
#else
    return wfSplit() && ((dim.x|dim.y)&7u)==0u;
#endif
}
uint wfFillTile(uint base,uint lane,uint size,WF_DIM dim,uint samples) {
    uint tilesX=dim.x/8u;
    uint x=((base/64u)%tilesX)*8u, y=((base/64u)/tilesX)*8u;
    for(uint k=lane;k<144u;k+=64u) {
        uint col=uint(clamp(int(x+k%12u)-2,0,int(dim.x)-1));
        uint row=uint(clamp(int(y+k/12u)-2,0,int(dim.y)-1));
        uint j=row*dim.x+col;
        F avg=queueMean(j);
        V rgb=max(avg.xyz,V(0,0,0));
        V spec=min(rgb,wfLoad(wfSpec(size,j)).xyz*(float(samples)/avg.w));
        wfTileLog[k]=F(log(1.0+10.0*spec),signalY(log(1.0+10.0*rgb)));
        wfTileBody[k]=F(rgb-spec,0);
        wfTileGuide[k]=resolveGuide(j,size);
        wfTileSurface[k]=wfLoad(wfAlbedo(size,j));
    }
    WF_SYNC;
    return (y+lane/8u)*dim.x+x+lane%8u;
}
F wfFilter(uint i,uint size,WF_DIM dim,uint samples,bool tiled) {
    uint tileBase=((i/dim.x)&7u)*12u+(i&7u);
#ifdef WF_PRECOMPUTE_LOG
    bool cached=wfSplit();
#else
    bool cached=false;
#endif
    F center=queueMean(i), guide;
    if(tiled) guide=wfTileGuide[tileBase+26u]; else guide=resolveGuide(i,size);
    bool split=tiled || wfSplit();
    bool neural=(wfFlags()&64u)!=0u;
    if(split && guide.w<=0.0) return center;
    F a=F(1,1,1,1);
    if(tiled) a=wfTileSurface[tileBase+26u];
    else if(split) a=wfLoad(wfAlbedo(size,i));
    float uncertainty=0.0;
    if(split) {
        float y=signalY(center.xyz);
        float varY=meanNoise(center,queueMoments(i,size),F(0,0,0,0));
        uncertainty=varY/(varY+0.035*y*y+1e-9);
    }
    V floorColor=V(.055,.055,.055), zero=V(0,0,0);
    V albedo=max(a.xyz,floorColor);
    V d0=zero,d1=zero,d2=zero,s0=zero,s1=zero,s2=zero;
    float dw1=0.0,dw2=0.0,sw1=0.0,sw2=0.0;
    float y0=0.0,y1=0.0,y2=0.0,q1=0.0,q2=0.0,gx=0.0,gy=0.0;
    for(int dy=-2;dy<=2;dy++) for(int dx=-2;dx<=2;dx++) {
        int col=clamp(int(i%dim.x)+dx,0,int(dim.x)-1);
        int row=clamp(int(i/dim.x)+dy,0,int(dim.y)-1);
        uint j=uint(row)*dim.x+uint(col);
        uint k=tileBase+uint((dy+2)*12+dx+2);
        F features;
        if(tiled) features=wfTileLog[k];
        else if(cached) features=wfLoad(size+j);
        else {
            V rgbLog=log(1.0+10.0*max(queueMean(j).xyz,zero));
            features=F(rgbLog,signalY(rgbLog));
        }
        int ring=max(abs(dx),abs(dy));
        V encoded=features.xyz;
        float y=features.w;
        gx+=float(dx)*y;
        gy+=float(dy)*y;
        if(ring==0) y0=y;
        if(ring<=1) { y1+=y; q1+=y*y; }
        y2+=y; q2+=y*y;
        float wd=1.0,ws=1.0;
        V reflected=zero;
        if(split) {
            F g;
            if(tiled) g=wfTileGuide[k]; else g=resolveGuide(j,size);
            float cosine=dot(guide.xyz,g.xyz);
            float depth=abs(g.w-guide.w)/max(guide.w,1e-6);
            if(j!=i && (g.w<=0.0 || cosine<0.9 || depth>0.04)) continue;
            F b;
            if(tiled) b=wfTileSurface[k]; else b=wfLoad(wfAlbedo(size,j));
            V edge=a.xyz-b.xyz;
            float similarity=1.0/(1.0+800.0*depth*depth+24.0*abs(a.w-b.w));
            wd=similarity/(1.0+5.0*dot(edge,edge));
            ws=similarity/(1.0+36.0*max(0.0,1.0-cosine)/(a.w*a.w+0.05)
                +float(dx*dx+dy*dy)*0.24/(a.w*a.w+0.08+0.55*uncertainty));
            V body;
            if(tiled) {
                reflected=features.xyz;
                body=wfTileBody[k].xyz;
            } else if(cached) {
                reflected=features.xyz;
                body=wfLoad(wfSpec(size,j)).xyz;
            } else {
                F avg=queueMean(j);
                V color=max(avg.xyz,zero);
                V spec=min(color,wfLoad(wfSpec(size,j)).xyz*(float(samples)/avg.w));
                body=color-spec;
                reflected=log(1.0+10.0*spec);
            }
            // Reapply the center albedo to incident diffuse illumination only.
            V ratio=albedo/max(b.xyz,floorColor);
            // Recover the small albedo band attenuated by log-domain
            // averaging on matte finishes. Bound the gain at material edges.
            if(a.w>0.95 && b.w>0.95) {
                V limit=V(.04,.04,.04);
                ratio*=1.0+clamp(0.24*(ratio-1.0),-limit,limit);
            }
            encoded=log(1.0+10.0*body*ratio);
        }
        if(ring==0) { d0=encoded; s0=reflected; }
        if(ring<=1) { d1+=wd*encoded; s1+=ws*reflected; dw1+=wd; sw1+=ws; }
        d2+=wd*encoded; s2+=ws*reflected; dw2+=wd; sw2+=ws;
    }
    V weights=V(.08,.42,.50);
    if(neural) {
        float f[8];
        f[0]=y0; f[1]=y1/9.0; f[2]=y2/25.0;
        f[3]=abs(y0-f[1]); f[4]=abs(f[1]-f[2]);
        f[5]=sqrt(max(0.0,q1/9.0-f[1]*f[1]));
        f[6]=sqrt(max(0.0,q2/25.0-f[2]*f[2]));
        f[7]=sqrt(gx*gx+gy*gy)/50.0;
        weights=wfModel(f);
        if(split) {
            // High variance may look like an edge to a color-only model.
            // Trust compatible neighbours when the guide also supports it.
            float trust=uncertainty*sfClamp((dw2-4.0)/12.0);
            weights+=0.80*trust*(V(.02,.25,.73)-weights);
        }
    }
    V diffuse=d0*weights.x+d1*(weights.y/dw1)+d2*(weights.z/dw2);
    V gloss=s0*weights.x+s1*(weights.y/sw1)+s2*(weights.z/sw2);
    // Delta surfaces retain their original specular sample.
    gloss=s0+sfClamp(a.w*4.0)*(gloss-s0);
    return F(max(zero,(exp(diffuse)+exp(gloss)-2.0)*0.1),center.w);
}
