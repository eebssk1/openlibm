/*
 * Portable, glibc-compatible <fenv.h> for OpenLibm.
 *
 * Forwards to the OpenLibm floating-point environment declarations so
 * programs can include <fenv.h> directly instead of <openlibm_fenv.h>.
 */
#ifndef OPENLIBM_FENV_COMPAT_H
#define OPENLIBM_FENV_COMPAT_H

/*
 * Translate glibc feature-test macros to the BSD-style visibility macro
 * used by the openlibm_* headers (feenableexcept/fedisableexcept/fegetexcept
 * are BSD/GNU extensions gated behind __BSD_VISIBLE).  Existing definitions
 * (e.g. from a platform <sys/cdefs.h>) are preserved.
 */
#ifndef __BSD_VISIBLE
#if defined(_GNU_SOURCE) || defined(_DEFAULT_SOURCE) || defined(_BSD_SOURCE) || \
    defined(__USE_MISC) || \
    (!defined(__STRICT_ANSI__) && !defined(_ANSI_SOURCE) && \
     !defined(_POSIX_SOURCE) && !defined(_POSIX_C_SOURCE) && \
     !defined(_XOPEN_SOURCE))
#define __BSD_VISIBLE 1
#endif
#endif

#include <openlibm_fenv.h>

#endif /* !OPENLIBM_FENV_COMPAT_H */
