// Classroom: keep light 0 deterministic. The four children of the root
// contain (hall, board) and three rows of two ceiling lights. This is an
// importance proposal only. Incorrect grouping cannot remove a lamp.
float treePower(uint i) {
#ifdef RT_ROOM_POINT
    if(radial(lights[i])) return dot(intensity(lights[i]),vec3(.2126,.7152,.0722));
#endif
    return dot(lights[i].emission.rgb,vec3(.2126,.7152,.0722))*lights[i].positionArea.w;
}

float treeLeaf(uint i,vec3 p,vec3 n) {
#ifdef RT_ROOM_POINT
    if(radial(lights[i])) {
        vec3 to=lights[i].axis.xyz-p;
        float r2=max(dot(to,to),1.e-8);
        return treePower(i)*max(0.,dot(n,to))*inversesqrt(r2)/(r2+lights[i].axis.w);
    }
#endif
    vec3 d=lights[i].positionArea.xyz-p;
    float inv=1./max(dot(d,d),1.e-8);
    return treePower(i)*(max(0.,dot(n,d))*inv)*(max(0.,-dot(lights[i].normal.xyz,d))*inv);
}

uint treeLamp(uint pixel,uint key,vec3 p,vec3 n,out float correction) {
    // Approximate the regular 2x3 array with its opposite corners.
    // Spread receiver cosine and distance over the row's half width.
    vec3 a=lights[3].positionArea.xyz-p;
    vec3 b=lights[8].positionArea.xyz-p;
#ifdef RT_ROOM_POINT
    if(radial(lights[3])) { a=lights[3].axis.xyz-p; b=lights[8].axis.xyz-p; }
#endif
    vec3 center=.5*(a+b);
    float halfWidth=.5*abs(a.x-b.x);
    vec3 y=vec3(a.y,center.y,b.y);
    vec3 inv=1./max(vec3(1.e-8),y*y+dot(center.xz,center.xz)+halfWidth*halfWidth);
    vec3 projected=max(vec3(0),y*n.y+dot(center.xz,n.xz)+.5*halfWidth*abs(n.x));
    vec3 rows=(projected*inv)*(2.*treePower(3)*max(0.,center.z)*inv);
#ifdef RT_ROOM_POINT
    if(radial(lights[3])) rows=2.*treePower(3)*projected*sqrt(inv)*inv/(1.+lights[3].axis.w*inv);
#endif
    float hall=treeLeaf(1u,p,n),board=treeLeaf(2u,p,n);
    vec4 w=vec4(hall+board,rows);
    float sum=dot(w,vec4(1));
    vec4 mass=sum>0. ? vec4(.0625)+.75*(w/sum) : vec4(.25);
    vec3 cdf=vec3(mass.x,mass.x+mass.y,1.-mass.w);
    uint ticket=scramble(pixel^scramble(key+0xd4b893abu)^scramble(uint(params.right.w)))>>9u;
    float u=(float(ticket)+.5)/8388608.;
    uint group=uint(u>=cdf.x)+uint(u>=cdf.y)+uint(u>=cdf.z);
    uint left=1u+2u*group;
    float l=group==0u ? hall : treeLeaf(left,p,n);
    float r=group==0u ? board : treeLeaf(left+1u,p,n);
    float split=l+r>0. ? l/(l+r) : .5;
    // Remap the same ticket within this child. A quarter of total mass
    // is uniform over all leaves. Use the actual discrete interval width
    // for compensation, including CDF rounding on the 23-bit lattice.
    float lo=vec4(0.,cdf)[group],hi=vec4(cdf,1.)[group];
    float mid=lo+.03125+(hi-lo-.0625)*split;
    uint begin=uint(ceil(lo*8388608.-.5));
    uint pivot=uint(ceil(mid*8388608.-.5));
    uint end=uint(ceil(hi*8388608.-.5));
    bool right=ticket>=pivot;
    correction=8388608./float(right ? end-pivot : pivot-begin);
    return left+uint(right);
}
