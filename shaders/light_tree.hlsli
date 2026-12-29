// Packed 48-byte nodes after the original light index list.
// Quad.pad0 bit 31 is a zero-radiance flag; the remaining bits hold an index or CDF.
float treeScore(uint i,float3 p,uint level) {
    uint k=control.w+12*i;
    float3 center=asfloat(uint3(lights[k],lights[k+1],lights[k+2]));
    float3 normal=asfloat(uint3(lights[k+4],lights[k+5],lights[k+6]));
    float power=asfloat(lights[k+3]);
    // Negative power marks an experimentally trained, position-independent mass.
    if(power<0) return -power;
    float3 delta=p-center;
    float d2=max(1e-12,dot(delta,delta));
    // Proxy only. NEE and hit MIS query the same segment from the same vertex.
    float visibility=1;
    [branch] if((control.z & 524288u) && level<2 && d2>1e-8) {
        float margin=min(.25,1e-4*rsqrt(d2));
        if(intersect(p,-delta,margin,1-margin,true).found) visibility=.12;
    }
    return visibility*power*(.05+max(0.,dot(normal,delta)*rsqrt(d2)))/(d2+asfloat(lights[k+7]));
}
float spatialScore(uint qi,float3 p) {
    Quad q=quads[qi];
    float3 d=p-q.p-emitterOffset(q);
    float d2=dot(d,d);
    return d2>0 ? asfloat(q.pad1&0x7fffffffu)*max(0.,dot(normalize(cross(q.u,q.v)),d))/(d2*sqrt(d2)) : 0;
}
// target=~0 draws; a real quad index requests its MIS probability.
uint selectEmitter(float3 p,float3 receiver,uint target,float u,out float pdf) {
    bool sampleLight=target==0xffffffffu;
    pdf=1;
    [branch] if(control.z & 8388608u) {
        uint k=control.w;
        float3 origin=asfloat(uint3(lights[k],lights[k+1],lights[k+2]));
        float3 scale=asfloat(uint3(lights[k+3],lights[k+4],lights[k+5]));
        uint factor=1u<<((control.z>>29)&3u);
        uint nx=8*factor,ny=4*factor;
        uint3 cell=uint3(clamp((p-origin)*scale,0,float3(nx-1,ny-1,nx-1)));
        uint axis=abs(receiver.y)>abs(receiver.x) ? 1 : 0;
        if(abs(receiver.z)>abs(receiver[axis])) axis=2;
        uint side=axis*2+uint(receiver[axis]<0);
        uint row=k+6+(((cell.z*ny+cell.y)*nx+cell.x)*6+side)*k;
        uint index=0;
        if(sampleLight) {
            uint bin=min(uint(u*8388608.),8388607u);
            uint hi=k-1;
            while(index<hi) {
                uint mid=(index+hi)/2;
                if(bin<lights[row+mid]) hi=mid;
                else index=mid+1;
            }
            target=lights[index];
        } else index=quads[target].pad0&0x7fffffffu;
        uint prev=index>0 ? lights[row+index-1] : 0;
        pdf=float(lights[row+index]-prev)/8388608.;
        return target;
    }
    if(control.z & 65536u) {
        uint id=0, pos=0, level=0, first=0, end=control.w;
        if(!sampleLight) pos=quads[target].pad0&0x7fffffffu;
        [loop] while(true) {
            uint k=control.w+id*12;
            uint leaf=lights[k+11];
            if(leaf!=0xffffffffu) return lights[leaf];
            float learned=asfloat(lights[k+3]);
            if(learned<0 && asfloat(lights[k+4])>=.8*asfloat(lights[k+5])) {
                uint count=end-first;
                uint selected=sampleLight ? first+min(uint(u*count),count-1) : pos;
                pdf/=count;
                uint ordered=control.w+12*(2*control.w-1);
                return lights[lights[ordered+selected]];
            }
            uint l=lights[k+8],r=lights[k+9];
            float a=treeScore(l,p,level),b=treeScore(r,p,level);
            level++;
            float q=a+b>0 && isfinite(a+b) ? .05+.90*a/(a+b) : .5;
            bool left=sampleLight ? u<q : pos<lights[k+10];
            u=left ? u/q : (u-q)/(1-q);
            pdf*=left ? q : 1-q;
            if(left) end=lights[k+10]; else first=lights[k+10];
            id=left ? l : r;
        }
    }
    if(control.z & 131072u) {
        if(sampleLight) {
            uint lo=0,hi=control.w-1;
            while(lo<hi) {
                uint mid=(lo+hi)/2;
                if(u<asfloat(quads[lights[mid]].pad0&0x7fffffffu)) hi=mid;
                else lo=mid+1;
            }
            target=lights[lo];
        }
        pdf=asfloat(quads[target].pad1&0x7fffffffu);
        return target;
    }
    if(control.z & 262144u) {
        float sum=0;
        for(uint j=0;j<control.w;j++) sum+=spatialScore(lights[j],p);
        if(sum>0 && isfinite(sum)) {
            float acc=0;
            for(uint j=0;j<control.w;j++) {
                uint qi=lights[j];
                pdf=.1/control.w+.9*spatialScore(qi,p)/sum;
                acc+=pdf;
                if(sampleLight ? (u<acc || j+1==control.w) : qi==target) return qi;
            }
        }
    }
    pdf=1./control.w;
    return sampleLight ? lights[min(uint(u*control.w),control.w-1)] : target;
}
