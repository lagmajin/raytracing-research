float auto_area(float3 c, float3 d) {
    float t2=dot(c,d);
    return t2;
}
float auto_mis(float p, float q) {
    float t1=p*p;
    float t3=q*q;
    float t4=t1+t3;
    float t5=p/t4;
    return t5;
}
float auto_weight(float G) {
    return G;
}
float safeMIS(float p,float q,float originalWeight) {
    if(p>=1e-12 && p<=1e12 && q>=0 && q<=1e12) return auto_mis(p,q);
    return originalWeight/p;
}
