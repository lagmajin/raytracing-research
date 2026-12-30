// Fixed before the evaluation dispatch. Swapping technique PDFs gives
// complementary weights for positive total density, including unequal counts.
#ifdef RT_MIS_BALANCE_256
#if RT_MIS_BALANCE_256 < 0 || RT_MIS_BALANCE_256 > 256
#error Invalid MIS coefficient
#endif
float areaMis130(float a,float b) {
    if (a<=0.0) return 0.0;
    if (b<=0.0) return 1.0;
    float scale=max(a,b);
    float x=a/scale, y=b/scale;
    float balance=x/(x+y);
    const float t=float(RT_MIS_BALANCE_256)/256.0;
    return (1.0-t)*powerWeight(a,b)+t*balance;
}
#else
#define areaMis130 powerWeight
#endif
