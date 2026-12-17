/* DSO only. Use the native glibc declarations and the OpenLibm math kernels. */
#define _GNU_SOURCE
#include <fenv.h>
#include <float.h>
#include <math.h>
#pragma STDC FENV_ACCESS ON

#if defined(__aarch64__)
_Static_assert(LDBL_MANT_DIG == 113 && sizeof(fenv_t) == 8 && FE_UPWARD == 0x400000,
               "wrong arm64 headers");
#elif defined(__x86_64__)
_Static_assert(LDBL_MANT_DIG == 64 && sizeof(fenv_t) == 32 && FE_UPWARD == 0x800,
               "wrong amd64 headers");
#else
#error unsupported target
#endif

/* BFD may emit a COPY relocation for __signgam even for source that
 * references only signgam. These are two public ABI names for one int. */
int __signgam;
extern int signgam __attribute__((weak, alias("__signgam")));

/* Historical gamma is log |Gamma|, not tgamma. Commit the sign last:
 * the ld128 negative branch of lgammal_r itself calls lgammal. */
#define HISTORIC_GAMMA(type, name, kernel) \
    __attribute__((weak)) type name(type x) \
    {                                      \
        int sign;                          \
        type y = kernel(x, &sign);         \
        __signgam = signgam = sign;        \
        return y;                          \
    }
HISTORIC_GAMMA(double, gamma, lgamma_r)
HISTORIC_GAMMA(float, gammaf, lgammaf_r)
HISTORIC_GAMMA(long double, gammal, lgammal_r)

#if defined(__x86_64__)
long double nearbyintl(long double x)
{
    fenv_t saved;
    feholdexcept(&saved);
    long double y = rintl(x);
    feclearexcept(FE_INEXACT);
    feupdateenv(&saved);
    return y;
}
#endif

/* Only the compatibility references get a single @. The version script
 * assigns the actual kernel its native default (double @) version. */
#define OLD1(type, name, target, version)             \
    type old_##name(type x) { return target(x); }    \
    __asm__(".symver old_" #name "," #name "@" version);
#define OLD2(type, name, target, version)                        \
    type old_##name(type x, type y) { return target(x, y); }   \
    __asm__(".symver old_" #name "," #name "@" version);
#include "legacy.h"
