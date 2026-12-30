// Kitchen #109 uses actual integer sample counts. A second density
// multiplier would double-count the allocation in both MIS directions.
#ifdef RT_MARS109
#if (RT_MARS109 != 1 && RT_MARS109 != 2 && RT_MARS109 != 4) || defined(RT_NEE_FACTOR) || !defined(RT_MIS_BALANCE_256) || RT_MIS_BALANCE_256 != 256
#error Expected one, two or four primary draws with balance MIS
#endif
#endif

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

// #124: one frozen relative variance factor for the light technique.
// Apply to the same density for both directions of MIS evaluation.
#ifdef RT_NEE_FACTOR
#if RT_NEE_FACTOR < 1 || RT_NEE_FACTOR > 4 || !defined(RT_MIS_BALANCE_256) || RT_MIS_BALANCE_256 != 256
#error Expected balance MIS and NEE factor in [1,4]
#endif
#define MIS_LIGHT_DENSITY(x) (float(RT_NEE_FACTOR)*(x))
#else
#define MIS_LIGHT_DENSITY(x) (x)
#endif
