/*
 * Regression test: openlibm's amd64 fenv.c did not export the standard C99
 * fenv functions.  __fenv_static was left undefined outside Windows, so the
 * header defaulted it to `static`, which disabled the `extern inline`
 * definitions in amd64/fenv.c.  fegetexcept() had no external definition at
 * all (only a header inline).  A program compiled against glibc's <fenv.h>
 * (plain extern declarations, no inlines) and linked against openlibm as a
 * drop-in libm then failed with undefined references.
 *
 * Simulate that program here: declare every fenv symbol openlibm is expected
 * to provide as a plain `extern` (deliberately NOT including <fenv.h>, which
 * would pull in the header inlines and hide the missing symbols), then call
 * them so the link fails unless the symbols really exist.
 *
 * Restricted to x86 because feenableexcept()/fedisableexcept()/fegetexcept()
 * are only provided as external symbols on i387/amd64; other architectures
 * keep them as header inlines and cannot satisfy the extern references.
 */
#include "regress-util.h"

#if defined(__x86_64__) || defined(__i386__)

/*
 * Opaque stand-in for fenv_t.  The real type is 28 bytes on i387 and 32 on
 * amd64 (both 4-byte aligned); this buffer is large and aligned enough for
 * either, and the test only ever passes it by pointer.
 */
typedef struct {
	unsigned int __opaque[8];
} fenv_t;

typedef unsigned short fexcept_t;

#define	FE_DIVBYZERO	0x04
#define	FE_ALL_EXCEPT	0x3f
#define	FE_TONEAREST	0x0000

extern const fenv_t __fe_dfl_env;
#define	FE_DFL_ENV	(&__fe_dfl_env)

/* glibc-style plain extern declarations (no inline bodies). */
int feclearexcept(int);
int fegetexceptflag(fexcept_t *, int);
int fesetexceptflag(const fexcept_t *, int);
int feraiseexcept(int);
int fetestexcept(int);
int fegetround(void);
int fesetround(int);
int fegetenv(fenv_t *);
int feholdexcept(fenv_t *);
int fesetenv(const fenv_t *);
int feupdateenv(const fenv_t *);
int feenableexcept(int);
int fedisableexcept(int);
int fegetexcept(void);

int
main(void)
{
	fexcept_t flags;
	fenv_t env;

	/* Every call here must resolve to an external symbol in openlibm. */
	CHECK(feclearexcept(FE_ALL_EXCEPT) == 0);
	CHECK(fegetexceptflag(&flags, FE_ALL_EXCEPT) == 0);
	CHECK(fesetexceptflag(&flags, 0) == 0);
	CHECK(feraiseexcept(0) == 0);
	CHECK(fetestexcept(FE_ALL_EXCEPT) == 0);
	CHECK(fegetround() == FE_TONEAREST);
	CHECK(fesetround(FE_TONEAREST) == 0);
	CHECK(fegetenv(&env) == 0);
	CHECK(feholdexcept(&env) == 0);
	CHECK(fesetenv(&env) == 0);
	CHECK(fesetenv(FE_DFL_ENV) == 0);
	CHECK(feupdateenv(&env) == 0);

	/* GNU extensions (external on x86). */
	CHECK(fegetexcept() == 0);
	CHECK(feenableexcept(FE_DIVBYZERO) == 0);
	CHECK(fegetexcept() == FE_DIVBYZERO);
	CHECK(fedisableexcept(FE_DIVBYZERO) == FE_DIVBYZERO);
	CHECK(fegetexcept() == 0);

	return 0;
}

#else

int
main(void)
{
	return REGRESS_SKIP;
}

#endif
