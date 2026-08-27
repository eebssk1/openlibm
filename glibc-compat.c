/*
 * glibc symbol-version compatibility shim.
 *
 * openlibm exports its functions unversioned.  glibc's libm re-versioned a
 * small set of functions over time (see glibc-fake.map); binaries linked
 * against those newer glibc versions reference the bumped version (e.g.
 * pow@GLIBC_2.29) and won't resolve against a plain 2.2.5-only export.
 *
 * These wrappers re-expose those functions under their bumped versions via
 * .symver aliases.  The wrappers are named __glibc_* and hidden by the
 * `local: __glibc_*;` rule in glibc-fake.map, so only the versioned aliases
 * are visible.  glibc-fake.map assigns every other openlibm symbol to
 * GLIBC_2.2.5, so each function below is provided at both its old 2.2.5
 * version and its newer bumped version.
 */

double pow(double, double);
double exp(double);
double exp2(double);
double log(double);
double log2(double);
double fmod(double, double);
double hypot(double, double);
double lgamma(double);
float  powf(float, float);
float  expf(float);
float  exp2f(float);
float  logf(float);
float  log2f(float);
float  fmodf(float, float);
float  hypotf(float, float);
float  lgammaf(float);
long double lgammal(long double);

/* GLIBC_2.29 */
double __glibc_pow(double x, double y) { return pow(x, y); }
__asm__(".symver __glibc_pow,pow@GLIBC_2.29");
double __glibc_exp(double x) { return exp(x); }
__asm__(".symver __glibc_exp,exp@GLIBC_2.29");
double __glibc_exp2(double x) { return exp2(x); }
__asm__(".symver __glibc_exp2,exp2@GLIBC_2.29");
double __glibc_log(double x) { return log(x); }
__asm__(".symver __glibc_log,log@GLIBC_2.29");
double __glibc_log2(double x) { return log2(x); }
__asm__(".symver __glibc_log2,log2@GLIBC_2.29");

/* GLIBC_2.27 */
float __glibc_powf(float x, float y) { return powf(x, y); }
__asm__(".symver __glibc_powf,powf@GLIBC_2.27");
float __glibc_expf(float x) { return expf(x); }
__asm__(".symver __glibc_expf,expf@GLIBC_2.27");
float __glibc_exp2f(float x) { return exp2f(x); }
__asm__(".symver __glibc_exp2f,exp2f@GLIBC_2.27");
float __glibc_logf(float x) { return logf(x); }
__asm__(".symver __glibc_logf,logf@GLIBC_2.27");
float __glibc_log2f(float x) { return log2f(x); }
__asm__(".symver __glibc_log2f,log2f@GLIBC_2.27");

/* GLIBC_2.23 */
double __glibc_lgamma(double x) { return lgamma(x); }
__asm__(".symver __glibc_lgamma,lgamma@GLIBC_2.23");
float __glibc_lgammaf(float x) { return lgammaf(x); }
__asm__(".symver __glibc_lgammaf,lgammaf@GLIBC_2.23");
long double __glibc_lgammal(long double x) { return lgammal(x); }
__asm__(".symver __glibc_lgammal,lgammal@GLIBC_2.23");

/* GLIBC_2.35 */
double __glibc_hypot(double x, double y) { return hypot(x, y); }
__asm__(".symver __glibc_hypot,hypot@GLIBC_2.35");
float __glibc_hypotf(float x, float y) { return hypotf(x, y); }
__asm__(".symver __glibc_hypotf,hypotf@GLIBC_2.35");

/* GLIBC_2.38 */
double __glibc_fmod(double x, double y) { return fmod(x, y); }
__asm__(".symver __glibc_fmod,fmod@GLIBC_2.38");
float __glibc_fmodf(float x, float y) { return fmodf(x, y); }
__asm__(".symver __glibc_fmodf,fmodf@GLIBC_2.38");
